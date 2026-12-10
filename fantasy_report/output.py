"""Write the report's tables: CSVs for spreadsheets, and a plain-text summary."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from .espn import Player, Team
from .lineups import InjuryCost, LineupCalls, StarterInjury, describe
from .schedules import ExampleSeason, ScheduleOdds, StandingsFit
from .stats import Consistency, PositionTable, Record, ScheduleStrength, TeamSummary
from .suggestions import Suggestion
from .trades import Side, Trade
from .trades import reason as trade_reason
from .trades import value as trade_value


def _write_csv(path: Path, header: list[str], rows: list[list]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def write_luck_csv(path: Path, rows: list[TeamSummary]) -> None:
    """The weekly luck table, one row per team, luckiest first."""
    _write_csv(path, [
        "team", "team_name", "all_play_record", "all_play_pct", "actual_record",
        "actual_pct", "win_pct_diff", "win_diff", "avg_points", "points_vs_league",
    ], [
        [r.team.label, r.team.name, str(r.all_play), round(r.all_play.pct, 3),
         str(r.actual), round(r.actual.pct, 3), round(r.luck_pct, 3),
         round(r.luck_wins, 2), round(r.avg_points, 2), round(r.points_vs_league, 2)]
        for r in rows
    ])


def write_positions_csv(path: Path, table: PositionTable, rows: list[TeamSummary]) -> None:
    """Average starter points and league rank at each position."""
    header = ["team", "team_name"]
    for p in table.positions:
        header += [f"{p}_avg", f"{p}_vs_league", f"{p}_rank"]
    out = []
    for r in rows:
        tid = r.team.team_id
        if tid not in table.averages:
            continue
        line = [r.team.label, r.team.name]
        for p in table.positions:
            line += [round(table.averages[tid][p], 2), round(table.vs_league(tid, p), 2),
                     table.rank(tid, p)]
        out.append(line)
    _write_csv(path, header, out)


def summary_text(league_name: str, last_week: int, rows: list[TeamSummary],
                 table: PositionTable | None) -> str:
    """The luck table and per-position leaders as plain text, ready to paste."""
    width = max(len(r.team.label) for r in rows) + 2
    lines = [
        f"{league_name}: through week {last_week}",
        "",
        f"{'Team':<{width}}{'All-play':>9}{'Win%':>6}{'Actual':>8}{'Win%':>6}"
        f"{'Diff':>6}{'Wins':>7}{'Avg pts':>9}{'vs avg':>8}",
    ]
    for r in rows:
        lines.append(
            f"{r.team.label:<{width}}{str(r.all_play):>9}{r.all_play.pct:>6.0%}"
            f"{str(r.actual):>8}{r.actual.pct:>6.0%}{r.luck_pct:>+6.0%}{r.luck_wins:>+7.2f}"
            f"{r.avg_points:>9.2f}{r.points_vs_league:>+8.2f}"
        )
    lines += ["", "All-play: each team's score vs. every other team, every week.",
              "Wins: actual wins minus the wins a neutral schedule would give."]

    if table:
        labels = {r.team.team_id: r.team.label for r in rows}
        lines += ["", "Best and worst at each position (starter points per week):"]
        for p in table.positions:
            ordered = sorted(table.averages, key=lambda t: -table.averages[t][p])
            best, worst = ordered[0], ordered[-1]
            lines.append(
                f"  {p:<5} best {labels[best]} {table.averages[best][p]:.1f}, "
                f"worst {labels[worst]} {table.averages[worst][p]:.1f} "
                f"(league avg {table.league[p]:.1f})"
            )
    return "\n".join(lines)


def write_schedules_csv(path: Path, odds: list[ScheduleOdds], labels: dict[int, str]) -> None:
    """Schedule randomizer results: one row per team, in actual standings order."""
    n = len(odds)
    _write_csv(path, [
        "team", "actual_position", "best_possible", "best_proven", "worst_possible",
        "worst_proven", "actual_or_better_pct", "playoff_pct", "average_position",
    ] + [f"finish_{k}_pct" for k in range(1, n + 1)], [
        [labels[o.team_id], o.actual_rank, o.best_rank, o.best_proven, o.worst_rank,
         o.worst_proven, round(100 * o.at_or_better, 1), round(100 * o.playoff_odds, 1),
         round(o.average_rank, 2)] + [round(100 * p, 2) for p in o.distribution]
        for o in odds
    ])


def fit_lines(fit: StandingsFit, labels: dict[int, str]) -> list[str]:
    """Plain-language summary of how likely the real standings are."""
    share = fit.most_surprising_share
    share_text = f"{share:.0%}" if share >= 0.0095 else "under 1%"
    return [
        f"How likely are these standings? Log-likelihood {fit.log_likelihood:.1f} "
        f"(a typical random schedule: {fit.typical:.1f}); p = {fit.p_value:.3f}, {fit.verdict}.",
        f"{fit.p_value:.1%} of random schedules give standings this unlikely or more. "
        f"Least likely finish: {labels[fit.most_surprising]} ({share_text} of schedules).",
    ]


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def example_headline(example: ExampleSeason, labels: dict[int, str]) -> str:
    """One sentence: who has the least likely path to first place, and how likely it is."""
    share = example.share
    odds = ("never came up in the random schedules; the search found it" if share == 0
            else f"{share:.2%} of random schedules" if share < 0.0095
            else f"{share:.0%} of random schedules")
    return (f"Least likely first place: {labels[example.team_id]} "
            f"({_ordinal(example.actual_rank)} for real, {example.actual_record}) "
            f"goes {example.record} and finishes first ({odds}).")


def example_games(example: ExampleSeason, labels: dict[int, str]) -> str:
    """The example schedule as one line: week, result, score, opponent."""
    parts = []
    for w in example.weeks:
        if w.opponent_id is None:
            parts.append(f"Wk{w.week} bye")
        else:
            parts.append(f"Wk{w.week} {w.result} {w.points:.1f}-{w.opponent_points:.1f} "
                         f"v {labels[w.opponent_id]}")
    return ", ".join(parts)


def example_runner_up(example: ExampleSeason, labels: dict[int, str]) -> str:
    tie = " (same record; first place goes on total points)" if example.record == example.runner_up_record else ""
    return f"Second in that schedule: {labels[example.runner_up_id]} at {example.runner_up_record}{tie}."


def example_lines(example: ExampleSeason, labels: dict[int, str]) -> list[str]:
    """The example season as plain-text lines for summary.txt."""
    name = labels[example.team_id]
    lines = [example_headline(example, labels),
             "Same weekly scores, different opponents; one schedule that does it:", ""]
    for w in example.weeks:
        if w.opponent_id is None:
            lines.append(f"  Week {w.week:>2}  bye ({w.points:.1f} pts)")
        else:
            lines.append(f"  Week {w.week:>2}  {w.result}  {name} {w.points:6.1f}  "
                         f"{labels[w.opponent_id]} {w.opponent_points:6.1f}")
    lines += ["", example_runner_up(example, labels)]
    return lines


def schedules_text(odds: list[ScheduleOdds], labels: dict[int, str], simulations: int,
                   playoff_teams: int, fit: StandingsFit | None = None,
                   example: ExampleSeason | None = None) -> str:
    width = max(len(v) for v in labels.values()) + 2
    lines = [
        f"Schedule randomizer ({simulations:,} random schedules: the real schedule with teams shuffled in;",
        "same scores, different opponents)",
        "",
        f"{'Team':<{width}}{'Actual':>7}{'Best':>6}{'Worst':>7}{'At/better':>11}"
        + (f"{'Playoffs':>10}" if playoff_teams else "") + f"{'Avg pos':>9}",
    ]
    for o in odds:
        lines.append(
            f"{labels[o.team_id]:<{width}}{o.actual_rank:>7}"
            f"{str(o.best_rank) + ('' if o.best_proven else '?'):>6}"
            f"{str(o.worst_rank) + ('' if o.worst_proven else '?'):>7}{o.at_or_better:>11.1%}"
            + (f"{o.playoff_odds:>10.1%}" if playoff_teams else "") + f"{o.average_rank:>9.1f}"
        )
    lines += ["", "Best/Worst: the highest and lowest position any shuffled schedule could give.",
              "At/better: share of random schedules finishing at the actual position or higher."]
    if any(not (o.best_proven and o.worst_proven) for o in odds):
        lines.append("?: found by search, not proven to be the limit.")
    if fit:
        lines += [""] + fit_lines(fit, labels) + [
            "Log-likelihood: the sum, over teams, of the log of how often random schedules gave",
            "each team its actual spot. Lower means less likely standings. p: share of random",
            "schedules scoring as low or lower."]
    if example:
        lines += [""] + example_lines(example, labels)
    return "\n".join(lines)


def _player_json(p: Player | None) -> dict | None:
    if p is None:
        return None
    return {"name": p.name, "position": p.position, "slot": p.slot,
            "projected": p.projected, "average": None if p.average is None else round(p.average, 2),
            "percent_owned": p.percent_owned, "injury": p.injury}


def write_suggestions(folder: Path, league_name: str, period: int,
                      suggestions: dict[int, list[Suggestion]], teams: dict[int, Team],
                      trades: list[Trade] | None = None) -> str:
    """suggestions.json (for the web page), suggestions.csv and summary.txt. Returns the text."""
    labels = {tid: t.label for tid, t in teams.items()}
    data = {
        "league": league_name, "week": period,
        "trades": trades_json(trades or [], labels),
        "teams": [{
            "team": teams[tid].label, "team_name": teams[tid].name,
            "suggestions": [{
                "add": _player_json(s.add), "drop": _player_json(s.drop),
                "week_gain": s.week_gain, "season_gain": s.season_gain, "note": s.note,
            } for s in items],
        } for tid, items in sorted(((tid, items) for tid, items in suggestions.items() if tid in teams),
                                   key=lambda kv: teams[kv[0]].label)],
    }
    (folder / "suggestions.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    _write_csv(folder / "suggestions.csv", [
        "team", "add", "add_position", "add_projected", "add_average", "add_owned_pct",
        "drop", "drop_position", "week_gain", "season_gain", "note",
    ], [
        [t["team"], s["add"]["name"], s["add"]["position"], s["add"]["projected"],
         s["add"]["average"], s["add"]["percent_owned"],
         (s["drop"] or {}).get("name", ""), (s["drop"] or {}).get("position", ""),
         s["week_gain"], s["season_gain"], s["note"]]
        for t in data["teams"] for s in t["suggestions"]
    ])
    lines = [f"{league_name}: suggestions for week {period}", "", trades_text(trades or [], labels),
             "Waiver pickups",
             "Gain = points added to the team's best lineup (this week's projection / season average).", ""]
    for t in data["teams"]:
        lines.append(f"{t['team']} ({t['team_name']})")
        if not t["suggestions"]:
            lines.append("  No free agent improves this lineup.")
        for s in t["suggestions"]:
            drop = f", drop {s['drop']['name']}" if s["drop"] else ""
            lines.append(f"  + {s['add']['name']} ({s['add']['position']}){drop}: "
                         f"{s['week_gain']:+.1f} this week, {s['season_gain']:+.1f}/game season"
                         + (f"  [{s['note']}]" if s["note"] else ""))
        lines.append("")
    text = "\n".join(lines)
    (folder / "summary.txt").write_text(text, encoding="utf-8")
    return text


# -- lineup calls, schedule swap, strength of schedule, consistency --------------------------


def _hurt_list(items: list[StarterInjury], cost: InjuryCost | None = None) -> str:
    """e.g. 'Wk 3: De'Von Achane RB (out, 4.2 pts; best replacement Cam Ward (free agent) 26.3, lost 22.1)'."""
    losses = {(l.injury.week, l.injury.name): l for l in cost.losses} if cost else {}
    parts = []
    for h in items:
        text = f"Wk {h.week}: {h.name} {h.position} ({'returned' if h.returned else 'out'}, {h.points:.1f} pts"
        loss = losses.get((h.week, h.name))
        if loss and loss.replacement:
            text += f"; best replacement {loss.replacement} {loss.replacement_points:.1f}, lost {loss.lost:.1f}"
        parts.append(text + ")")
    return "; ".join(parts)


def write_lineup_calls_csv(path: Path, calls: list[LineupCalls], labels: dict[int, str],
                           hurt: dict[int, list[StarterInjury]] | None = None,
                           injuries: dict[int, InjuryCost] | None = None) -> None:
    """Points left on the bench vs. the best possible lineup, fewest first, and starters hurt in game."""
    header = ["team", "points_left_on_bench", "per_week", "efficiency_pct", "perfect_weeks", "weeks",
              "wins_cost", "costliest_week"]
    if injuries is not None:
        header[2:2] = ["left_from_lineup_calls", "left_from_injuries", "lost_to_injuries"]
    if hurt is not None:
        header += ["starters_hurt_in_game", "starters_hurt_did_not_return", "hurt_starters"]
    rows = []
    for c in calls:
        row = [labels[c.team_id], round(c.left, 1), round(c.per_week, 2), round(100 * c.efficiency, 1),
               c.perfect_weeks, len(c.weeks), c.wins_cost, describe(c.worst) if c.worst else ""]
        cost = (injuries or {}).get(c.team_id)
        if injuries is not None:
            bench, lost = (cost.from_bench, cost.lost) if cost else (0.0, 0.0)
            row[2:2] = [round(c.left - bench, 1), round(bench, 1), round(lost, 1)]
        if hurt is not None:
            team = hurt.get(c.team_id, [])
            row += [len(team), sum(not h.returned for h in team), _hurt_list(team, cost)]
        rows.append(row)
    _write_csv(path, header, rows)


def lineup_calls_text(calls: list[LineupCalls], labels: dict[int, str],
                      hurt: dict[int, list[StarterInjury]] | None = None,
                      injuries: dict[int, InjuryCost] | None = None) -> str:
    width = max(len(v) for v in labels.values()) + 2
    lines = ["Lineup calls: points left on the bench (vs. the best lineup each team could have started)", "",
             f"{'Team':<{width}}{'Left':>8}" + (f"{'Start/sit':>11}{'Injuries':>10}" if injuries is not None else "")
             + f"{'Efficiency':>12}{'Perfect wks':>13}{'Wins cost':>11}"
             + (f"{'Hurt (out)':>12}" if hurt is not None else "")]
    for c in calls:
        line = f"{labels[c.team_id]:<{width}}{c.left:>8.1f}"
        if injuries is not None:
            cost = injuries.get(c.team_id)
            bench, lost = (cost.from_bench, cost.lost) if cost else (0.0, 0.0)
            line += f"{c.left - bench:>11.1f}{lost:>10.1f}"
        line += (f"{c.efficiency:>12.1%}"
                 f"{f'{c.perfect_weeks} of {len(c.weeks)}':>13}{c.wins_cost:>11}")
        if hurt is not None:
            team = hurt.get(c.team_id, [])
            line += f"{f'{len(team)} ({sum(not h.returned for h in team)})':>12}"
        lines.append(line)
    worst = max(((c, c.worst) for c in calls if c.worst), key=lambda cw: cw[1].left, default=None)
    if worst:
        lines += ["", f"Costliest call: {labels[worst[0].team_id]}, {describe(worst[1])}"]
    if injuries is not None:
        lines += ["", "Start/sit: points left on the bench, less what injured starters account for. "
                      "Injuries: points lost to starters hurt in game, vs. a bench player who could "
                      "fill the spot or, only if the bench had none, the top scorer at the position "
                      "on no roster that week."]
    if hurt is not None:
        lines += ["", "Starters hurt during their NFL game (ESPN play-by-play; out = didn't return):"]
        for c in calls:
            if hurt.get(c.team_id):
                lines.append(f"  {labels[c.team_id]}: {_hurt_list(hurt[c.team_id], (injuries or {}).get(c.team_id))}")
    return "\n".join(lines)


def standings_order(rows: list[TeamSummary]) -> list[int]:
    """Team ids by wins, then points (this league's tiebreaker)."""
    ordered = sorted(rows, key=lambda r: (-(r.actual.wins + 0.5 * r.actual.ties), -r.avg_points))
    return [r.team.team_id for r in ordered]


def write_swap_csv(path: Path, grid: dict[int, dict[int, Record]], order: list[int],
                   labels: dict[int, str]) -> None:
    """Rows: the team. Columns: whose schedule it plays."""
    _write_csv(path, ["team"] + [f"with_{labels[b]}" for b in order],
               [[labels[a]] + [str(grid[a][b]) for b in order] for a in order])


def swap_text(grid: dict[int, dict[int, Record]], order: list[int], labels: dict[int, str]) -> str:
    """Each team's best and worst schedule to have had."""
    width = max(len(v) for v in labels.values()) + 2
    wins = lambda r: r.wins + 0.5 * r.ties
    lines = ["Schedule swap (each team's record with another team's schedule)", "",
             f"{'Team':<{width}}{'Actual':>8}   Best schedule        Worst schedule"]
    for a in order:
        others = [b for b in order if b != a]
        best = max(others, key=lambda b: (wins(grid[a][b]), b == a))
        worst = min(others, key=lambda b: wins(grid[a][b]))
        lines.append(f"{labels[a]:<{width}}{str(grid[a][a]):>8}   "
                     f"{labels[best] + ' ' + str(grid[a][best]):<21}{labels[worst]} {grid[a][worst]}")
    return "\n".join(lines)


def write_strength_csv(path: Path, rows: list[ScheduleStrength], labels: dict[int, str]) -> None:
    _write_csv(path, ["team", "faced_per_game", "faced_vs_league", "opponents_avg",
                      "opponents_vs_league", "faced_minus_opponents_avg"], [
        [labels[r.team_id], round(r.faced, 2), round(r.faced_vs_league, 2), round(r.opponents_avg, 2),
         round(r.opponents_vs_league, 2), round(r.timing, 2)] for r in rows
    ])


def strength_text(rows: list[ScheduleStrength], labels: dict[int, str]) -> str:
    width = max(len(v) for v in labels.values()) + 2
    lines = [f"Strength of schedule (league average {rows[0].league_avg:.1f} per game; toughest first)", "",
             f"{'Team':<{width}}{'Faced':>8}{'vs avg':>8}{'Opp. usual':>12}"]
    for r in rows:
        lines.append(f"{labels[r.team_id]:<{width}}{r.faced:>8.1f}{r.faced_vs_league:>+8.1f}"
                     f"{r.opponents_avg:>12.1f}")
    lines += ["", "Faced: points opponents scored against the team, per game.",
              "Opp. usual: those opponents' season average."]
    return "\n".join(lines)


def write_consistency_csv(path: Path, rows: list[Consistency], labels: dict[int, str]) -> None:
    weeks = len(rows[0].scores) if rows else 0
    _write_csv(path, ["team", "average", "spread", "low", "high"] + [f"game_{k}" for k in range(1, weeks + 1)], [
        [labels[r.team_id], round(r.average, 2), round(r.spread, 2), round(r.low, 2), round(r.high, 2)]
        + [round(s, 2) for s in r.scores] for r in rows
    ])


def consistency_text(rows: list[Consistency], labels: dict[int, str]) -> str:
    width = max(len(v) for v in labels.values()) + 2
    lines = ["Consistency (steadiest first; spread = standard deviation of weekly scores)", "",
             f"{'Team':<{width}}{'Average':>9}{'Spread':>8}{'Low':>8}{'High':>8}"]
    for r in rows:
        lines.append(f"{labels[r.team_id]:<{width}}{r.average:>9.1f}{r.spread:>8.1f}{r.low:>8.1f}{r.high:>8.1f}")
    return "\n".join(lines)


# -- trades --------------------------------------------------------------------------------


def _trade_side_json(side: Side, labels: dict[int, str]) -> dict:
    return {
        "team": labels[side.team_id],
        "gets": [{**_player_json(p), "value": round(trade_value(p), 1)} for p in side.gets],
        "gives": [{**_player_json(p), "value": round(trade_value(p), 1)} for p in side.gives],
        "gain": side.gain,
        "by_position": {k: v for k, v in sorted(side.by_position.items(), key=lambda kv: -kv[1])},
        "drop": _player_json(side.drop),
        "open_spot": side.open_spot,
    }


def trades_json(trades: list[Trade], labels: dict[int, str]) -> list[dict]:
    return [{"sides": [_trade_side_json(t.a, labels), _trade_side_json(t.b, labels)]} for t in trades]


def trades_text(trades: list[Trade], labels: dict[int, str]) -> str:
    lines = ["Suggested trades (both lineups improve; fair on value over a waiver pickup)", ""]
    if not trades:
        lines.append("  No trade passes every check this week.")
    for k, t in enumerate(trades, 1):
        lines.append(f"{k}. {labels[t.a.team_id]} and {labels[t.b.team_id]}")
        for side in (t.a, t.b):
            gets = " + ".join(f"{p.name} ({p.position})" for p in side.gets)
            extra = f"; drops {side.drop.name}" if side.drop else "; frees a roster spot" if side.open_spot else ""
            lines.append(f"   {labels[side.team_id]} gets {gets}{extra}")
            lines.append(f"     {trade_reason(side, labels[side.team_id])}")
        lines.append("")
    return "\n".join(lines)
