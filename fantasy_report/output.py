"""Write the report's tables: CSVs for spreadsheets, and a plain-text summary."""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from .backtest import Backtest
from .espn import Player, Team
from .lineups import InjuryCost, LineupCalls, StarterInjury, describe
from .myteam import MyTeam
from .outlook import SHRINK, Outlook, TeamOutlook
from .schedules import ExampleSeason, ScheduleOdds, StandingsFit
from .stats import Consistency, PositionTable, Record, ScheduleStrength, TeamSummary
from .storylines import CLOSE_MARGIN, GameNote, Storylines
from .suggestions import Suggestion
from .text import example_headline, example_runner_up, percent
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
        line: list[str | float] = [r.team.label, r.team.name]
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
    return None if p is None else _player_dict(p)


def _player_dict(p: Player) -> dict:
    return {"name": p.name, "position": p.position, "slot": p.slot,
            "projected": None if p.projected is None else round(p.projected, 2),
            "average": None if p.average is None else round(p.average, 2),
            "percent_owned": p.percent_owned, "injury": p.injury}


def write_suggestions(folder: Path, league_name: str, period: int,
                      suggestions: dict[int, list[Suggestion]], teams: dict[int, Team],
                      trades: list[Trade] | None = None, periods_left: int = 1, trade_note: str = "") -> str:
    """suggestions.json (for the web page), suggestions.csv and summary.txt. Returns the text."""
    labels = {tid: t.label for tid, t in teams.items()}
    data: dict[str, Any] = {
        "league": league_name, "week": period, "periods_left": periods_left, "trade_note": trade_note,
        "trades": trades_json(trades or [], labels),
        "teams": [{
            "team_id": tid, "team": teams[tid].label, "team_name": teams[tid].name,
            "suggestions": [{
                "add": _player_json(s.add), "drop": _player_json(s.drop), "gain": s.gain,
                "week_gain": s.week_gain, "season_gain": s.season_gain, "note": s.note,
            } for s in items],
        } for tid, items in sorted(((tid, items) for tid, items in suggestions.items() if tid in teams),
                                   key=lambda kv: teams[kv[0]].label)],
    }
    (folder / "suggestions.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    _write_csv(folder / "suggestions.csv", [
        "team", "add", "add_position", "add_projected", "add_average", "add_owned_pct",
        "drop", "drop_position", "gain_per_week", "week_gain", "season_gain", "note",
    ], [
        [t["team"], s["add"]["name"], s["add"]["position"], s["add"]["projected"],
         s["add"]["average"], s["add"]["percent_owned"],
         (s["drop"] or {}).get("name", ""), (s["drop"] or {}).get("position", ""),
         s["gain"], s["week_gain"], s["season_gain"], s["note"]]
        for t in data["teams"] for s in t["suggestions"]
    ])
    weeks = "this week only (the season's last)" if periods_left == 1 else f"the {periods_left} weeks left"
    lines = [f"{league_name}: suggestions for week {period}", "", trades_text(trades or [], labels, trade_note),
             "Waiver pickups",
             f"Gain = points per week added to the team's best lineup over {weeks}: this week by projection, "
             "later weeks by rest-of-season value.", ""]
    for t in data["teams"]:
        lines.append(f"{t['team']} ({t['team_name']})")
        if not t["suggestions"]:
            lines.append("  No free agent improves this lineup.")
        for s in t["suggestions"]:
            drop = f", drop {s['drop']['name']}" if s["drop"] else ""
            lines.append(f"  + {s['add']['name']} ({s['add']['position']}){drop}: {s['gain']:+.1f}/wk "
                         f"(this week {s['week_gain']:+.1f}, rest of season {s['season_gain']:+.1f}/game)"
                         + (f"  [{s['note']}]" if s["note"] else ""))
        lines.append("")
    text = "\n".join(lines)
    (folder / "summary.txt").write_text(text, encoding="utf-8")
    return text


# -- lineup calls, schedule swap, strength of schedule, consistency --------------------------


def _hurt_list(items: list[StarterInjury], cost: InjuryCost | None = None) -> str:
    """e.g. 'Wk 3: De'Von Achane RB (out, 4.2 pts; best replacement Cam Ward (free agent) 26.3, lost 22.1)'."""
    losses = {(loss.injury.week, loss.injury.name): loss for loss in cost.losses} if cost else {}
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
    def wins(r: Record) -> float:
        return r.wins + 0.5 * r.ties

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
        "gets": [{**_player_dict(p), "value": round(trade_value(p), 1)} for p in side.gets],
        "gives": [{**_player_dict(p), "value": round(trade_value(p), 1)} for p in side.gives],
        "gain": side.gain,
        "by_position": {k: v for k, v in sorted(side.by_position.items(), key=lambda kv: -kv[1])},
        "drop": _player_json(side.drop),
        "open_spot": side.open_spot,
    }


def trades_json(trades: list[Trade], labels: dict[int, str]) -> list[dict]:
    return [{"sides": [_trade_side_json(t.a, labels), _trade_side_json(t.b, labels)]} for t in trades]


def trades_text(trades: list[Trade], labels: dict[int, str], note: str = "") -> str:
    """The trade ideas as text; `note` (e.g. the deadline has passed) replaces them when set."""
    lines = ["Suggested trades (both lineups improve; fair on value over a waiver pickup)", ""]
    if note:
        lines += [f"  {note}", ""]
    elif not trades:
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


# -- playoff outlook -----------------------------------------------------------------------


def outlook_status(t: TeamOutlook) -> str:
    """'clinched', 'eliminated', 'win and in', 'needs help' or '' (still open)."""
    if t.playoff_odds == 1:
        return "clinched"
    if t.playoff_odds == 0:
        return "eliminated"
    if t.if_win == 1 and t.if_lose is not None and t.if_lose < 1:
        return "win and in"
    if t.if_lose == 0 and t.if_win is not None and t.if_win < 1:
        return "needs a win and help"
    return ""


def _label(labels: dict[int, str], team_id: int | None) -> str:
    return "-" if team_id is None else labels[team_id]


def write_outlook_csv(path: Path, outlook: Outlook, labels: dict[int, str]) -> None:
    n = len(outlook.teams)
    _write_csv(path, ["team", "wins", "points", "projected_wins", "playoff_pct", "first_pct", "next_opponent",
                      "playoff_pct_if_win", "playoff_pct_if_lose", "status"]
               + [f"finish_{k}_pct" for k in range(1, n + 1)], [
        [labels[t.team_id], t.wins, t.points, t.projected_wins, round(100 * t.playoff_odds, 1),
         round(100 * t.first_odds, 1), "" if t.next_opponent is None else labels[t.next_opponent],
         "" if t.if_win is None else round(100 * t.if_win, 1), "" if t.if_lose is None else round(100 * t.if_lose, 1),
         outlook_status(t)] + [round(100 * p, 2) for p in t.finish]
        for t in outlook.teams
    ])


def outlook_text(outlook: Outlook, labels: dict[int, str]) -> str:
    width = max(len(v) for v in labels.values()) + 2
    if not outlook.weeks_left:
        lines = ["Playoff outlook: the regular season is over.", ""]
    else:
        weeks = outlook.weeks_left
        span = f"week {weeks[0]}" if len(weeks) == 1 else f"weeks {weeks[0]}-{weeks[-1]}"
        lines = [f"Playoff outlook ({outlook.simulations:,} simulations of {span}; "
                 f"top {outlook.playoff_teams or len(outlook.teams)} make the playoffs)", ""]
    lines.append(f"{'Team':<{width}}{'Wins':>6}{'Proj':>7}{'Playoffs':>10}{'First':>7}   "
                 f"{'Next':<{width}}{'If win':>7}{'If lose':>9}   Status")
    for t in outlook.teams:
        lines.append(f"{labels[t.team_id]:<{width}}{t.wins:>6g}{t.projected_wins:>7.1f}{percent(t.playoff_odds):>10}"
                     f"{percent(t.first_odds):>7}   {_label(labels, t.next_opponent):<{width}}"
                     f"{percent(t.if_win):>7}{percent(t.if_lose):>9}   {outlook_status(t)}")
    lines += ["", "Each simulation plays the real remaining schedule. Scores are drawn around each team's average "
                  f"so far, pulled {SHRINK:.0%} toward the league average. Standings: wins, then points scored.",
              "If win / If lose: playoff odds in the simulations where the team wins (or loses) its next game."]
    lines += paths_text(outlook, labels)
    return "\n".join(lines)


def path_text(t: TeamOutlook, labels: dict[int, str]) -> str:
    """One team's path to the playoffs in a sentence or two, e.g.
    'In with a win; 60% with a loss. Root for Casey over Drew (57% -> 100%).'"""
    status = outlook_status(t)
    if status in ("clinched", "eliminated"):
        return status.capitalize() + "."
    if t.if_win is None or t.if_lose is None:
        text = f"{percent(t.playoff_odds)} to make the playoffs."
    elif t.if_win == 1:
        text = f"In with a win; {percent(t.if_lose)} with a loss." if t.if_lose else "Win and in; out with a loss."
    elif t.if_lose == 0:
        text = f"Must win: {percent(t.if_win)} with a win, out with a loss."
    else:
        text = f"{percent(t.if_win)} with a win, {percent(t.if_lose)} with a loss."
    if t.rooting:
        text += " Root for " + ", ".join(
            f"{labels[r.root_for]} over {labels[r.against]} ({percent(r.odds_otherwise)} -> {percent(r.odds_if)})"
            for r in t.rooting) + "."
    return text


def paths_text(outlook: Outlook, labels: dict[int, str]) -> list[str]:
    """'Path to the playoffs' lines for every team still in the race."""
    open_teams = [t for t in outlook.teams if 0 < t.playoff_odds < 1]
    if not open_teams:
        return []
    width = max(len(labels[t.team_id]) for t in open_teams) + 2
    return (["", f"Path to the playoffs (week {outlook.weeks_left[0]}):"]
            + [f"  {labels[t.team_id] + ':':<{width}}{path_text(t, labels)}" for t in open_teams])


# -- my team ------------------------------------------------------------------------------


def _proj(p: Player) -> str:
    return "-" if p.projected is None else f"{p.projected:.1f}"


def myteam_json(mt: MyTeam, labels: dict[int, str]) -> dict:
    """Everything on the My team page, as plain JSON."""
    o = mt.outlook
    return {
        "team_id": mt.team.team_id, "team": mt.team.label, "team_name": mt.team.name, "week": mt.week,
        "projection": mt.projection, "current_projection": mt.current_projection,
        # slot: where the best lineup puts the player; current_slot: where ESPN has them now
        "lineup": [{**_player_dict(p), "slot": slot, "current_slot": p.slot} for slot, p in mt.lineup],
        "changes": [{"start": _player_json(c.start), "sit": _player_json(c.sit), "gain": c.gain} for c in mt.changes],
        "warnings": mt.warnings,
        "matchup": None if mt.matchup is None else {
            "opponent": labels[mt.matchup.opponent_id], "my_projection": mt.matchup.my_projection,
            "their_projection": mt.matchup.their_projection, "win_probability": mt.matchup.win_probability,
        },
        "outlook": None if o is None else {
            "playoff_odds": o.playoff_odds, "first_odds": o.first_odds, "projected_wins": o.projected_wins,
            "if_win": o.if_win, "if_lose": o.if_lose, "status": outlook_status(o), "path": path_text(o, labels),
        },
        "pickups": [{"add": _player_json(s.add), "drop": _player_json(s.drop), "gain": s.gain,
                     "week_gain": s.week_gain, "season_gain": s.season_gain} for s in mt.pickups],
        "trades": trades_json(mt.trades, labels),
        "trade_note": mt.trade_note,
    }


def myteam_text(mt: MyTeam, labels: dict[int, str]) -> str:
    lines = [f"{mt.team.label} ({mt.team.name}): week {mt.week}", ""]
    if mt.matchup:
        m = mt.matchup
        lines.append(f"Matchup: v {labels[m.opponent_id]}, projected {m.my_projection:.1f} to "
                     f"{m.their_projection:.1f} with both best lineups: {percent(m.win_probability)} to win.")
    if mt.changes:
        lines.append(f"Lineup: {mt.current_projection:.1f} projected as set now; "
                     f"{mt.projection:.1f} with these changes:")
        lines += [f"  Start {c.start.name} ({c.start.position}, {_proj(c.start)}) instead of "
                  f"{c.sit.name} ({c.sit.position}, {_proj(c.sit)}): {c.gain:+.1f}" for c in mt.changes]
    else:
        lines.append(f"Lineup: already the best by projection ({mt.projection:.1f}).")
    lines += [f"  Check: {w}." for w in mt.warnings]
    lines += ["", "Best lineup by projection:"]
    lines += [f"  {slot:<6}{p.name:<26}{p.position:<6}{_proj(p):>6}" for slot, p in mt.lineup]
    if mt.outlook:
        o = mt.outlook
        lines += ["", f"Playoffs: {percent(o.playoff_odds)} (first place {percent(o.first_odds)}, "
                      f"projected {o.projected_wins:.1f} wins). {path_text(o, labels)}"]
    lines += ["", "Waiver pickups (gain per week over the rest of the season):"]
    if not mt.pickups:
        lines.append("  No free agent improves this lineup.")
    for s in mt.pickups:
        drop = f", drop {s.drop.name}" if s.drop else ""
        lines.append(f"  + {s.add.name} ({s.add.position}){drop}: {s.gain:+.1f}/wk")
    lines += ["", trades_text(mt.trades, labels, mt.trade_note).replace("Suggested trades", "Trade ideas", 1)]
    return "\n".join(lines)


# -- storylines ----------------------------------------------------------------------------


def _game_note(n: GameNote, labels: dict[int, str]) -> str:
    against = f" v {labels[n.opponent_id]} ({n.opponent_points:.1f})" if n.opponent_id is not None else " (bye)"
    return f"{labels[n.team_id]} {n.points:.1f}{against}, week {n.week}"


def write_power_csv(path: Path, story: Storylines, labels: dict[int, str]) -> None:
    weeks = sorted(story.history)
    _write_csv(path, ["rank", "team", "score", "move", "all_play_pct", "recent_all_play_pct", "actual_pct"]
               + [f"rank_week_{w}" for w in weeks], [
        [r.rank, labels[r.team_id], r.score, r.move, round(100 * r.all_play, 1), round(100 * r.recent, 1),
         round(100 * r.actual, 1)] + [story.history[w].get(r.team_id, "") for w in weeks]
        for r in story.power
    ])


def storylines_text(story: Storylines, labels: dict[int, str]) -> str:
    width = max(len(v) for v in labels.values()) + 2
    lines = ["Storylines", "",
             "Power rankings (50% season all-play, 30% all-play over the last 3 weeks, 20% record)",
             f"{'':>4}{'Team':<{width}}{'Score':>7}{'Move':>6}{'All-play':>10}{'Last 3':>8}{'Record':>8}"]
    for r in story.power:
        move = "-" if r.move == 0 else f"{r.move:+d}"
        lines.append(f"{r.rank:>3} {labels[r.team_id]:<{width}}{r.score:>7.3f}{move:>6}{r.all_play:>10.0%}"
                     f"{r.recent:>8.0%}{r.actual:>8.0%}")
    if story.records:
        rec = story.records
        lines += ["", "Records this season:",
                  f"  Highest score:    {_game_note(rec.highest, labels)}",
                  f"  Lowest score:     {_game_note(rec.lowest, labels)}"]
        for label, note in (("Biggest win:      ", rec.biggest_win), ("Closest game:     ", rec.closest),
                            ("Most in a loss:   ", rec.most_in_loss), ("Fewest in a win:  ", rec.fewest_in_win)):
            if note:
                extra = f" (by {note.margin:.1f})" if label.startswith(("Biggest", "Closest")) else ""
                lines.append(f"  {label}{_game_note(note, labels)}{extra}")
    if story.close:
        lines += ["", f"Close games (decided by under {CLOSE_MARGIN:g} points): "
                  + ", ".join(f"{labels[c.team_id]} {c.wins}-{c.losses}" for c in story.close)]
    if story.players_of_week:
        lines += ["", "Player of the week (top-scoring starter):"]
        lines += [f"  Week {p.week:>2}: {p.name} ({p.position}, {labels[p.team_id]}) {p.points:.1f}"
                  for p in story.players_of_week]
    for heading, notes in (("Heating up", story.hot), ("Cooling off", story.cold)):
        if notes:
            lines += ["", f"{heading} (points per week, last 3 weeks vs. before):"]
            lines += [f"  {p.name} ({p.position}, {labels[p.team_id]}): {p.points:.1f}, was {p.before:.1f}"
                      for p in notes]
    return "\n".join(lines)


# -- backtest ------------------------------------------------------------------------------


def backtest_text(bt: Backtest) -> str:
    weeks = f"week {bt.weeks[0]}" if len(bt.weeks) == 1 else f"weeks {bt.weeks[0]}-{bt.weeks[-1]}"
    lines = [f"How well the win probabilities predicted {weeks}, each week from only the weeks before it",
             "(Brier score: lower is better; calling every game 50/50 scores 0.250)", ""]
    width = max(len(s.name) for s in bt.scored) + 2
    lines.append(f"{'Predictor':<{width}}{'Brier':>7}{'Favourite won':>15}{'Games':>7}")
    lines += [f"{s.name:<{width}}{s.brier:>7.3f}{s.favourite_won:>15.0%}{s.games:>7}" for s in bt.scored]
    lines += ["", "Calibration of the outlook's scoring model (when the favourite was given ..., it won ...):"]
    lines += [f"  {c.low:.0%}-{c.low + 0.1:.0%}: given {c.predicted:.0%}, won {c.won:.0%}  ({c.games} games)"
              for c in bt.calibration]
    lines += ["", "One season is a small sample: a few games either way move these numbers."]
    return "\n".join(lines)
