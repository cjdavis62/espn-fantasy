"""Weekly fantasy football report for an ESPN league.

Usage:
    python -m fantasy_report app             # open the control page in your browser
    python -m fantasy_report                 # weekly report through the last completed week
    python -m fantasy_report --week 6        # through week 6
    python -m fantasy_report --skip-positions  # faster: skips the per-position breakdown
    python -m fantasy_report suggestions     # waiver suggestions for every team

The weekly report goes to <output_dir>/report-week<N>/:
    report.png       the shareable image: luck, points per game, strength by position
    schedules.png    the schedule randomizer chart
    swap.png         each team's record with every other team's schedule
    strength.png     strength of schedule
    consistency.png  every weekly score, steadiest team first
    lineups.png      points left on the bench vs. the best possible lineup
    *.csv            the same numbers as tables
    summary.txt      the same tables as plain text

Suggestions (waiver pickups and three trade ideas) go to <output_dir>/suggestions-week<N>/.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent

if not __package__:
    # Run as a file (e.g. VS Code's Run button) rather than `python -m fantasy_report`:
    # make the package importable.
    sys.path.insert(0, str(PROJECT_DIR))

from fantasy_report import charts, nfl, output
from fantasy_report.config import DEFAULT_CONFIG, Config, ConfigError, load_config
from fantasy_report.espn import EspnClient, EspnError, RosterSpot, Season, to_starters
from fantasy_report.lineups import best_unrostered, injury_points, lineup_calls, replacement_needs, starter_injuries
from fantasy_report.schedules import randomize
from fantasy_report.stats import (
    PositionTable,
    add_lineups,
    assign_positions,
    consistency,
    position_table,
    schedule_strength,
    schedule_swap,
    summarize,
    weekly_scores,
)
from fantasy_report.suggestions import waiver_suggestions
from fantasy_report.text import announce
from fantasy_report.trades import suggest_trades

TASKS = ("report", "suggestions", "app")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m fantasy_report",
                                     description="Weekly luck and scoring report for an ESPN league.")
    parser.add_argument("task", nargs="?", default="report", choices=TASKS,
                        help="report (default), suggestions, or app (the control page)")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG,
                        help="TOML settings file (default: league.toml)")
    parser.add_argument("--league-id", type=int, help="overrides league_id in the config")
    parser.add_argument("--season", type=int, help="overrides season in the config")
    parser.add_argument("--week", type=int, help="last week to include (default: last completed week)")
    parser.add_argument("--refresh", action="store_true",
                        help="read every week from ESPN again instead of the saved copies "
                             "(e.g. after stat corrections)")
    parser.add_argument("--skip-positions", action="store_true",
                        help="leave out strength by position and lineup calls (one request instead of one per week)")
    parser.add_argument("--simulations", type=int, default=10000,
                        help="random schedules to try in the schedule randomizer (default 10000; 0 skips it)")
    parser.add_argument("--seed", type=int, help="random seed, to repeat a randomizer run exactly")
    parser.add_argument("--port", type=int, default=8765, help="app: port to serve on (default 8765)")
    parser.add_argument("--no-browser", action="store_true", help="app: don't open a browser tab")
    return parser.parse_args(argv)


def _config(args: argparse.Namespace) -> Config:
    config_path = args.config
    if config_path == DEFAULT_CONFIG and not config_path.exists():
        config_path = PROJECT_DIR / DEFAULT_CONFIG  # started from another folder
    return load_config(config_path, league_id=args.league_id, season=args.season)


def _weeks(season: Season, week: int | None) -> list[int]:
    completed = season.completed_weeks()
    if not completed:
        raise ConfigError("No completed weeks yet.")
    last = week or completed[-1]
    if last not in completed:
        raise ConfigError(f"Week {last} is not finished. Completed weeks: {completed[0]}-{completed[-1]}.")
    return [w for w in completed if w <= last]


Rosters = dict[int, dict[int, list[list[RosterSpot]]]]  # week -> team -> one roster per scoring period


def _rosters(client: EspnClient, season: Season, weeks: list[int]) -> Rosters:
    """Every team's whole roster (starters, bench, IR) in each scoring period of each week."""
    weekly: Rosters = {}
    for week in weeks:
        print(f"Reading lineups for week {week}...", flush=True)
        weekly[week] = {}
        for period in season.scoring_periods.get(week, [week]):
            final = period < season.current_period  # finished and not the current period: safe to cache
            for team_id, spots in client.lineups(week, period, final=final).items():
                weekly[week].setdefault(team_id, []).append(spots)
    return weekly


def _positions(season: Season, weekly: Rosters) -> PositionTable:
    """Starter points by position, with the flex counted as the worst extra player."""
    totals: dict[int, dict[int, dict[str, float]]] = {}
    for week, teams in weekly.items():
        totals[week] = {}
        for team_id, periods in teams.items():
            for spots in periods:
                lineup = assign_positions(to_starters({team_id: spots})[team_id], season.lineup_slots)
                totals[week][team_id] = add_lineups(totals[week].get(team_id, {}), lineup)
    return position_table(totals)


def _client(config: Config, args: argparse.Namespace) -> EspnClient:
    """An ESPN client that keeps finished weeks in out/.cache/espn, unless --refresh."""
    return EspnClient(config, cache=None if args.refresh else config.output_dir / ".cache" / "espn")


def run_report(args: argparse.Namespace) -> Path:
    config = _config(args)
    client = _client(config, args)
    print("Reading the league from ESPN...", flush=True)
    season = client.season()
    weeks = _weeks(season, args.week)
    last = weeks[-1]

    rows = summarize(season.teams, season.games, weeks)
    labels = {t.team_id: t.label for t in season.teams.values()}
    rosters = None if args.skip_positions else _rosters(client, season, weeks)
    table = _positions(season, rosters) if rosters else None

    out = config.output_dir / f"report-week{last}"
    out.mkdir(parents=True, exist_ok=True)
    # Remove parts an earlier run made that this run won't replace, so the folder never mixes runs.
    for name, skipped in (("positions.csv", table is None), ("lineups.csv", rosters is None),
                          ("lineups.png", rosters is None),
                          ("schedules.csv", args.simulations <= 0), ("schedules.png", args.simulations <= 0)):
        if skipped:
            (out / name).unlink(missing_ok=True)
    output.write_luck_csv(out / "luck.csv", rows)
    if table:
        output.write_positions_csv(out / "positions.csv", table, rows)
    sections = [output.summary_text(season.league_name, last, rows, table)]

    if args.simulations > 0:
        print(f"Trying {args.simulations:,} random schedules...", flush=True)
        if season.seeding_rule != "TOTAL_POINTS_SCORED":
            print(f"Note: the league breaks ties by {season.seeding_rule}; the randomizer "
                  "uses total points scored.", flush=True)
        result = randomize(weekly_scores(season.games, weeks), season.games, weeks,
                           simulations=args.simulations,
                           playoff_teams=season.playoff_teams, seed=args.seed)
        odds = result.odds
        output.write_schedules_csv(out / "schedules.csv", odds, labels)
        charts.schedule_chart(out / "schedules.png", season.league_name, last, odds, labels,
                              args.simulations, season.playoff_teams, result.fit, result.example)
        sections.append(output.schedules_text(odds, labels, args.simulations, season.playoff_teams,
                                              result.fit, result.example))

    order = output.standings_order(rows)
    grid = schedule_swap(season.games, weeks)
    output.write_swap_csv(out / "swap.csv", grid, order, labels)
    charts.swap_chart(out / "swap.png", season.league_name, last, grid, order, labels)
    sections.append(output.swap_text(grid, order, labels))

    strength = schedule_strength(season.games, weeks)
    output.write_strength_csv(out / "strength.csv", strength, labels)
    charts.strength_chart(out / "strength.png", season.league_name, last, strength, labels)
    sections.append(output.strength_text(strength, labels))

    steady = consistency(season.games, weeks)
    output.write_consistency_csv(out / "consistency.csv", steady, labels)
    charts.consistency_chart(out / "consistency.png", season.league_name, last, steady, labels)
    sections.append(output.consistency_text(steady, labels))

    if rosters:
        calls = lineup_calls(rosters, season.games, season.lineup_slots)
        print("Reading NFL play-by-play for in-game injuries...", flush=True)
        periods = sorted({p for w in weeks for p in season.scoring_periods.get(w, [w])})
        injuries = nfl.season_injuries(config.season, periods, config.output_dir / ".cache" / "nfl")
        hurt = injury_cost = None
        if injuries is not None:
            hurt = starter_injuries(rosters, season.scoring_periods, injuries, season.lineup_slots)
            print("Reading free agents' scores for weeks with injured starters...", flush=True)
            top = {(period, pos): client.top_scorers(period, pos) for period, pos in sorted(replacement_needs(hurt))}
            free_agents = best_unrostered(rosters, season.scoring_periods, top)
            injury_cost = injury_points(calls, hurt, season.lineup_slots, free_agents)
        output.write_lineup_calls_csv(out / "lineups.csv", calls, labels, hurt, injury_cost)
        charts.lineup_calls_chart(out / "lineups.png", season.league_name, last, calls, labels, hurt, injury_cost)
        sections.append(output.lineup_calls_text(calls, labels, hurt, injury_cost))

    text = "\n\n".join(sections)
    (out / "summary.txt").write_text(text, encoding="utf-8")
    charts.weekly_report(out / "report.png", season.league_name, last, rows, table)
    print(f"\n{text}\n")
    announce(out)
    return out


def run_suggestions(args: argparse.Namespace) -> Path:
    config = _config(args)
    client = _client(config, args)
    print("Reading the league from ESPN...", flush=True)
    season = client.season()
    period = season.current_period
    table = None
    if not args.skip_positions and season.completed_weeks():
        weeks = _weeks(season, args.week)
        table = _positions(season, _rosters(client, season, weeks))
    print("Reading rosters and free agents...", flush=True)
    rosters = client.rosters(period)
    free_agents = client.free_agents(period)
    print(f"Comparing {len(free_agents)} free agents against {len(rosters)} rosters...", flush=True)
    suggestions = waiver_suggestions(rosters, free_agents, season.lineup_slots, table)
    print("Looking for trades that help both sides...", flush=True)
    trades = suggest_trades(rosters, free_agents, season.lineup_slots)

    out = config.output_dir / f"suggestions-week{period}"
    out.mkdir(parents=True, exist_ok=True)
    text = output.write_suggestions(out, season.league_name, period, suggestions, season.teams, trades)
    print(f"\n{text}")
    announce(out)
    return out


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    try:
        if args.task == "app":
            from fantasy_report.app import serve
            serve(_config(args), port=args.port, open_browser=not args.no_browser)
        elif args.task == "suggestions":
            run_suggestions(args)
        else:
            run_report(args)
    except (ConfigError, EspnError) as err:
        sys.exit(f"Error: {err}")


if __name__ == "__main__":
    main()
