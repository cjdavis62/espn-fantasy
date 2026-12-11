"""The weekly report in two steps: build the analysis, then write it out.

build_report() reads ESPN through a client and runs every analysis, returning a
WeeklyReport. It writes no files, so a notebook, a test or another front end can
use it directly. write_report() turns a WeeklyReport into the report folder: CSV
tables, charts, summary.txt, and analysis.json, a machine-readable copy that
later runs read to follow trends across weeks.
"""
from __future__ import annotations

import datetime
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from . import charts, nfl, output
from .espn import EspnClient, RosterSpot, Season, to_starters
from .lineups import (
    InjuryCost,
    LineupCalls,
    StarterInjury,
    best_unrostered,
    injury_points,
    lineup_calls,
    replacement_needs,
    starter_injuries,
)
from .outlook import Outlook, playoff_outlook
from .schedules import Randomizer, randomize
from .stats import (
    Consistency,
    PositionTable,
    Record,
    ScheduleStrength,
    TeamSummary,
    add_lineups,
    assign_positions,
    consistency,
    position_table,
    schedule_strength,
    schedule_swap,
    summarize,
    weekly_scores,
)
from .storylines import Storylines, storylines

ANALYSIS_VERSION = 1

Rosters = dict[int, dict[int, list[list[RosterSpot]]]]  # week -> team -> one roster per scoring period


@dataclass
class WeeklyReport:
    season: Season
    weeks: list[int]
    rows: list[TeamSummary]
    table: PositionTable | None
    randomizer: Randomizer | None
    simulations: int
    swap: dict[int, dict[int, Record]]
    order: list[int]
    strength: list[ScheduleStrength]
    steady: list[Consistency]
    outlook: Outlook
    story: Storylines
    calls: list[LineupCalls] | None = None
    hurt: dict[int, list[StarterInjury]] | None = None
    injury_cost: dict[int, InjuryCost] | None = None

    @property
    def last_week(self) -> int:
        return self.weeks[-1]

    @property
    def labels(self) -> dict[int, str]:
        return {t.team_id: t.label for t in self.season.teams.values()}


def read_rosters(client: EspnClient, season: Season, weeks: list[int],
                 progress: Callable[[str], None] = print) -> Rosters:
    """Every team's whole roster (starters, bench, IR) in each scoring period of each week."""
    weekly: Rosters = {}
    for week in weeks:
        progress(f"Reading lineups for week {week}...")
        weekly[week] = {}
        for period in season.scoring_periods.get(week, [week]):
            # Saved only once it's two periods old: ESPN corrects stats for several days after a game.
            final = period < season.current_period - 1
            for team_id, spots in client.lineups(week, period, final=final).items():
                weekly[week].setdefault(team_id, []).append(spots)
    return weekly


def positions(season: Season, weekly: Rosters) -> PositionTable:
    """Starter points by position, with the flex counted as the worst extra player."""
    totals: dict[int, dict[int, dict[str, float]]] = {}
    for week, teams in weekly.items():
        totals[week] = {}
        for team_id, periods in teams.items():
            for spots in periods:
                lineup = assign_positions(to_starters({team_id: spots})[team_id], season.lineup_slots)
                totals[week][team_id] = add_lineups(totals[week].get(team_id, {}), lineup)
    return position_table(totals)


def build_report(client: EspnClient, season: Season, weeks: list[int], *, with_rosters: bool = True,
                 simulations: int = 10000, outlook_simulations: int = 10000, seed: int | None = None,
                 nfl_cache: Path | None = None,
                 progress: Callable[[str], None] = print) -> WeeklyReport:
    """Every analysis for the given finished weeks. Reads ESPN (and the NFL site) but writes nothing
    except the NFL play-by-play cache."""
    rows = summarize(season.teams, season.games, weeks)
    rosters = read_rosters(client, season, weeks, progress) if with_rosters else None

    randomizer = None
    if simulations > 0:
        progress(f"Trying {simulations:,} random schedules...")
        if season.seeding_rule != "TOTAL_POINTS_SCORED":
            progress(f"Note: the league breaks ties by {season.seeding_rule}; the randomizer "
                     "uses total points scored.")
        randomizer = randomize(weekly_scores(season.games, weeks), season.games, weeks, simulations=simulations,
                               playoff_teams=season.playoff_teams, seed=seed)

    report = WeeklyReport(
        season=season, weeks=weeks, rows=rows, table=positions(season, rosters) if rosters else None,
        randomizer=randomizer, simulations=simulations,
        swap=schedule_swap(season.games, weeks), order=output.standings_order(rows),
        strength=schedule_strength(season.games, weeks), steady=consistency(season.games, weeks),
        outlook=playoff_outlook(season.games, weeks, season.regular_season_weeks, season.playoff_teams,
                                simulations=outlook_simulations, seed=seed),
        story=storylines(season.games, weeks, rosters),
    )
    if rosters:
        report.calls = lineup_calls(rosters, season.games, season.lineup_slots)
        progress("Reading NFL play-by-play for in-game injuries...")
        periods = sorted({p for w in weeks for p in season.scoring_periods.get(w, [w])})
        injuries = nfl.season_injuries(client.season_year, periods, nfl_cache)
        if injuries is not None:
            report.hurt = starter_injuries(rosters, season.scoring_periods, injuries, season.lineup_slots)
            progress("Reading free agents' scores for weeks with injured starters...")
            top = {(period, pos): client.top_scorers(period, pos)
                   for period, pos in sorted(replacement_needs(report.hurt))}
            free_agents = best_unrostered(rosters, season.scoring_periods, top)
            report.injury_cost = injury_points(report.calls, report.hurt, season.lineup_slots, free_agents)
    return report


def write_report(report: WeeklyReport, out: Path) -> str:
    """Write the report folder and return the plain-text summary."""
    season, labels, last = report.season, report.labels, report.last_week
    name = season.league_name
    out.mkdir(parents=True, exist_ok=True)
    # Remove parts an earlier run made that this run won't replace, so the folder never mixes runs.
    for file, skipped in (("positions.csv", report.table is None), ("lineups.csv", report.calls is None),
                          ("lineups.png", report.calls is None), ("schedules.csv", report.randomizer is None),
                          ("schedules.png", report.randomizer is None)):
        if skipped:
            (out / file).unlink(missing_ok=True)

    output.write_luck_csv(out / "luck.csv", report.rows)
    if report.table:
        output.write_positions_csv(out / "positions.csv", report.table, report.rows)
    sections = [output.summary_text(name, last, report.rows, report.table)]

    if report.randomizer:
        r = report.randomizer
        output.write_schedules_csv(out / "schedules.csv", r.odds, labels)
        charts.schedule_chart(out / "schedules.png", name, last, r.odds, labels, report.simulations,
                              season.playoff_teams, r.fit, r.example)
        sections.append(output.schedules_text(r.odds, labels, report.simulations, season.playoff_teams,
                                              r.fit, r.example))

    output.write_outlook_csv(out / "outlook.csv", report.outlook, labels)
    charts.outlook_chart(out / "outlook.png", name, last, report.outlook, labels)
    sections.append(output.outlook_text(report.outlook, labels))

    output.write_power_csv(out / "power.csv", report.story, labels)
    charts.power_chart(out / "power.png", name, last, report.story, labels)
    sections.append(output.storylines_text(report.story, labels))

    output.write_swap_csv(out / "swap.csv", report.swap, report.order, labels)
    charts.swap_chart(out / "swap.png", name, last, report.swap, report.order, labels)
    sections.append(output.swap_text(report.swap, report.order, labels))

    output.write_strength_csv(out / "strength.csv", report.strength, labels)
    charts.strength_chart(out / "strength.png", name, last, report.strength, labels)
    sections.append(output.strength_text(report.strength, labels))

    output.write_consistency_csv(out / "consistency.csv", report.steady, labels)
    charts.consistency_chart(out / "consistency.png", name, last, report.steady, labels)
    sections.append(output.consistency_text(report.steady, labels))

    if report.calls is not None:
        output.write_lineup_calls_csv(out / "lineups.csv", report.calls, labels, report.hurt, report.injury_cost)
        charts.lineup_calls_chart(out / "lineups.png", name, last, report.calls, labels, report.hurt,
                                  report.injury_cost)
        sections.append(output.lineup_calls_text(report.calls, labels, report.hurt, report.injury_cost))

    text = "\n\n".join(sections)
    (out / "summary.txt").write_text(text, encoding="utf-8")
    charts.weekly_report(out / "report.png", name, last, report.rows, report.table)
    (out / "analysis.json").write_text(json.dumps(analysis_json(report), indent=1), encoding="utf-8")
    return text


# -- analysis.json ---------------------------------------------------------------------------


def _record(r: Record) -> dict:
    return {"wins": r.wins, "losses": r.losses, "ties": r.ties}


def analysis_json(report: WeeklyReport) -> dict:
    """Everything the report found, as plain JSON. Team ids are strings (JSON keys)."""
    season = report.season
    scores = weekly_scores(season.games, report.weeks)
    data = {
        "version": ANALYSIS_VERSION,
        "generated": datetime.datetime.now().isoformat(timespec="seconds"),
        "league": season.league_name,
        "through_week": report.last_week,
        "weeks": report.weeks,
        "playoff_teams": season.playoff_teams,
        "teams": [{"id": t.team_id, "label": t.label, "name": t.name, "owner": t.owner}
                  for t in season.teams.values()],
        "standings": [report.order.index(r.team.team_id) + 1 for r in report.rows],
        "summary": [{
            "team_id": r.team.team_id, "standing": report.order.index(r.team.team_id) + 1,
            "actual": _record(r.actual), "all_play": _record(r.all_play),
            "expected_wins": round(r.expected_wins, 3), "luck_wins": round(r.luck_wins, 3),
            "avg_points": round(r.avg_points, 2), "points_vs_league": round(r.points_vs_league, 2),
        } for r in report.rows],
        "games": [asdict(g) for g in season.games if g.week in report.weeks],
        "weekly_scores": {str(w): {str(t): p for t, p in s.items()} for w, s in scores.items()},
        "positions": None if report.table is None else {
            "positions": report.table.positions,
            "averages": {str(t): v for t, v in report.table.averages.items()},
            "league": report.table.league,
        },
        "randomizer": None,
        "outlook": {
            "weeks_left": report.outlook.weeks_left, "simulations": report.outlook.simulations,
            "playoff_teams": report.outlook.playoff_teams,
            "teams": [{**asdict(t), "status": output.outlook_status(t), "path": output.path_text(t, report.labels)}
                      for t in report.outlook.teams],
        },
        "storylines": {
            "power": [{**asdict(r), "move": r.move} for r in report.story.power],
            "history": {str(w): {str(t): r for t, r in ranks.items()} for w, ranks in report.story.history.items()},
            "records": None if report.story.records is None else asdict(report.story.records),
            "close_games": [asdict(c) for c in report.story.close],
            "players_of_week": [asdict(p) for p in report.story.players_of_week],
            "hot": [asdict(p) for p in report.story.hot],
            "cold": [asdict(p) for p in report.story.cold],
        },
        "swap": {str(a): {str(b): _record(r) for b, r in row.items()} for a, row in report.swap.items()},
        "strength": [{**asdict(s), "faced_vs_league": round(s.faced_vs_league, 2)} for s in report.strength],
        "consistency": [{**asdict(c), "average": round(c.average, 2), "spread": round(c.spread, 2)}
                        for c in report.steady],
        "lineups": None if report.calls is None else [{
            "team_id": c.team_id, "left": round(c.left, 2), "efficiency": round(c.efficiency, 4),
            "perfect_weeks": c.perfect_weeks, "weeks": len(c.weeks), "wins_cost": c.wins_cost,
        } for c in report.calls],
        "injuries": None if report.hurt is None else {
            str(t): [{"week": h.week, "name": h.name, "position": h.position, "points": h.points,
                      "returned": h.returned} for h in items]
            for t, items in report.hurt.items()},
    }
    if report.randomizer:
        r = report.randomizer
        data["randomizer"] = {
            "simulations": report.simulations,
            "odds": [asdict(o) for o in r.odds],
            "fit": None if r.fit is None else {**asdict(r.fit), "verdict": r.fit.verdict},
            "example": None if r.example is None else asdict(r.example),
        }
    return data
