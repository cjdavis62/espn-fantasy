"""The playoff outlook and each team's path to the playoffs."""
from __future__ import annotations

from pathlib import Path

from ..outlook import SHRINK, Outlook, TeamOutlook
from ..text import percent
from .common import _label, _write_csv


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
