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
import getpass
import json
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent

if not __package__:
    # Run as a file (e.g. VS Code's Run button) rather than `python -m fantasy_report`:
    # make the package importable.
    sys.path.insert(0, str(PROJECT_DIR))

from fantasy_report import __version__, output
from fantasy_report.backtest import backtest
from fantasy_report.config import (
    COOKIE_NAMES,
    DEFAULT_CONFIG,
    KEYRING_SERVICE,
    Config,
    ConfigError,
    load_config,
    read_cookie_file,
    save_keyring_cookies,
)
from fantasy_report.espn import EspnClient, EspnError, Season, current_season
from fantasy_report.myteam import build_my_team, find_team
from fantasy_report.outlook import playoff_outlook, score_model
from fantasy_report.report import build_report, positions, read_rosters, write_report
from fantasy_report.stats import weekly_scores
from fantasy_report.suggestions import waiver_suggestions
from fantasy_report.text import announce
from fantasy_report.trades import suggest_trades

TASKS = ("report", "suggestions", "myteam", "app", "cookies", "backtest")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m fantasy_report",
                                     description="Weekly luck and scoring report for an ESPN league.")
    parser.add_argument("task", nargs="?", default="report", choices=TASKS,
                        help="report (default), suggestions, myteam (your week), app (the control page), "
                             "cookies (save your ESPN login in the system's password store), "
                             "or backtest (how well the win probabilities predicted this season)")
    parser.add_argument("--delete-cookie-file", action="store_true",
                        help="cookies: delete the cookie file once its cookies are safely in the password store")
    parser.add_argument("--manager", help="myteam: your ESPN display name or first and last name "
                                          "(default: manager in the config)")
    parser.add_argument("--version", action="version", version=f"fantasy-report {__version__}")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG,
                        help="TOML settings file (default: league.toml)")
    parser.add_argument("--league-id", type=int, help="overrides league_id in the config")
    parser.add_argument("--season", type=int, help="overrides season in the config (default: ESPN's current season)")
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


def _config_path(args: argparse.Namespace) -> Path:
    if args.config == DEFAULT_CONFIG and not args.config.exists():
        return PROJECT_DIR / DEFAULT_CONFIG  # started from another folder
    return args.config


def _config(args: argparse.Namespace) -> Config:
    return load_config(_config_path(args), season_lookup=current_season, league_id=args.league_id,
                       season=args.season)


def _weeks(season: Season, week: int | None) -> list[int]:
    completed = season.completed_weeks()
    if not completed:
        raise ConfigError("No completed weeks yet.")
    last = week or completed[-1]
    if last not in completed:
        raise ConfigError(f"Week {last} is not finished. Completed weeks: {completed[0]}-{completed[-1]}.")
    return [w for w in completed if w <= last]


def _client(config: Config, args: argparse.Namespace) -> EspnClient:
    """An ESPN client that keeps finished weeks in out/.cache/espn, unless --refresh."""
    return EspnClient(config, cache=None if args.refresh else config.output_dir / ".cache" / "espn")


def run_report(args: argparse.Namespace) -> Path:
    config = _config(args)
    client = _client(config, args)
    print("Reading the league from ESPN...", flush=True)
    season = client.season()
    weeks = _weeks(season, args.week)
    report = build_report(client, season, weeks, with_rosters=not args.skip_positions,
                          simulations=args.simulations, seed=args.seed,
                          nfl_cache=config.output_dir / ".cache" / "nfl",
                          progress=lambda message: print(message, flush=True))
    out = config.output_dir / f"report-week{report.last_week}"
    text = write_report(report, out)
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
        table = positions(season, read_rosters(client, season, weeks))
    print("Reading rosters and free agents...", flush=True)
    rosters = client.rosters(period)
    free_agents = client.free_agents(period)
    print(f"Comparing {len(free_agents)} free agents against {len(rosters)} rosters...", flush=True)
    suggestions = waiver_suggestions(rosters, free_agents, season.lineup_slots, table,
                                     periods_left=season.periods_left)
    print("Looking for trades that help both sides...", flush=True)
    trade_note = season.trade_note()
    trades = [] if trade_note else suggest_trades(rosters, free_agents, season.lineup_slots)

    out = config.output_dir / f"suggestions-week{period}"
    out.mkdir(parents=True, exist_ok=True)
    text = output.write_suggestions(out, season.league_name, period, suggestions, season.teams, trades,
                                    season.periods_left, trade_note)
    print(f"\n{text}")
    announce(out)
    return out


def run_my_team(args: argparse.Namespace) -> Path:
    config = _config(args)
    client = _client(config, args)
    print("Reading the league from ESPN...", flush=True)
    season = client.season()
    team = find_team(season.teams, args.manager or config.manager)
    period = season.current_period
    print(f"Reading rosters and free agents for {team.label}'s week {period}...", flush=True)
    rosters = client.rosters(period)
    free_agents = client.free_agents(period)
    played = season.completed_weeks()
    scores: dict[int, list[float]] = {t: [] for t in season.teams}
    for week in weekly_scores(season.games, played).values():
        for t, points in week.items():
            scores.setdefault(t, []).append(points)
    _, spread = score_model(scores)
    outlook = playoff_outlook(season.games, played, season.regular_season_weeks, season.playoff_teams, seed=args.seed)
    print("Looking for pickups and trades...", flush=True)
    pickups = waiver_suggestions({team.team_id: rosters.get(team.team_id, [])}, free_agents, season.lineup_slots,
                                 periods_left=season.periods_left)[team.team_id]
    trades = [] if season.trade_note() else suggest_trades(rosters, free_agents, season.lineup_slots, count=2,
                                                           team=team.team_id)
    mine = build_my_team(team, season, rosters, spread, outlook.team(team.team_id), pickups, trades)

    labels = {t.team_id: t.label for t in season.teams.values()}
    out = config.output_dir / f"myteam-week{period}"
    out.mkdir(parents=True, exist_ok=True)
    text = output.myteam_text(mine, labels)
    (out / "summary.txt").write_text(text, encoding="utf-8")
    (out / "myteam.json").write_text(json.dumps(output.myteam_json(mine, labels), indent=2), encoding="utf-8")
    print(f"\n{text}")
    announce(out)
    return out


def run_backtest(args: argparse.Namespace) -> None:
    """Print how well the scoring model and ESPN's projections predicted this season's finished weeks."""
    config = _config(args)
    client = _client(config, args)
    print("Reading the league from ESPN...", flush=True)
    season = client.season()
    weeks = season.completed_weeks()
    lineups = None
    if not args.skip_positions and weeks:
        rosters = read_rosters(client, season, weeks, progress=lambda message: print(message, flush=True))
        lineups = {w: {t: periods[0] for t, periods in teams.items() if periods} for w, teams in rosters.items()}
    result = backtest(season.games, weeks, season.lineup_slots, lineups)
    print("\nNot enough finished weeks to test yet." if result is None else f"\n{output.backtest_text(result)}")


def run_cookies(args: argparse.Namespace) -> None:
    """Move the ESPN cookies into the system's password store (from the cookie file, or typed in)."""
    config = _config(args)
    path = config.cookie_file
    if path.exists():
        cookies, source = read_cookie_file(path), str(path)
    else:
        print("Paste each cookie from espn.com (Application/Storage > Cookies in your browser's developer tools).")
        cookies = {name: getpass.getpass(f"{name} (hidden): ").strip().strip('"') for name in COOKIE_NAMES}
        source = "what you typed"
        if not all(cookies.values()):
            raise ConfigError("Both cookies are needed; nothing was saved.")
    save_keyring_cookies(cookies)
    print(f"Saved espn_s2 and SWID from {source} in the system's password store (entry \"{KEYRING_SERVICE}\").")
    if path.exists():
        if args.delete_cookie_file:
            path.unlink()
            print(f"Deleted {path}: reports now read the cookies from the password store.")
        else:
            print(f"Reports now read them from the password store. You can delete {path}, "
                  "or run this again with --delete-cookie-file.")


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    try:
        if args.task == "app":
            from fantasy_report.app import serve
            try:
                config: Config | None = _config(args)
            except ConfigError:  # no league yet: the page opens on its setup form
                config = None
            serve(config, port=args.port, open_browser=not args.no_browser, config_path=_config_path(args))
        elif args.task == "suggestions":
            run_suggestions(args)
        elif args.task == "myteam":
            run_my_team(args)
        elif args.task == "cookies":
            run_cookies(args)
        elif args.task == "backtest":
            run_backtest(args)
        else:
            run_report(args)
    except (ConfigError, EspnError) as err:
        sys.exit(f"Error: {err}")


if __name__ == "__main__":
    main()
