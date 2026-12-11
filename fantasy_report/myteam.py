"""One manager's week: start/sit, the matchup, the playoff path, pickups and trades.

Pure functions: no network, no files. The command-line task reads ESPN and
hands everything here.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .config import ConfigError
from .espn import Player, Season, Team
from .outlook import TeamOutlook, win_probability
from .suggestions import Suggestion, lineup_slots
from .trades import Trade

UNAVAILABLE = {"OUT", "INJURY_RESERVE", "SUSPENSION", "DOUBTFUL"}


@dataclass(frozen=True)
class LineupChange:
    start: Player   # on the bench now, in the best lineup
    sit: Player     # starting now, not in the best lineup
    gain: float     # projected points the swap adds


@dataclass(frozen=True)
class Matchup:
    opponent_id: int
    my_projection: float      # this week, with each side's best lineup
    their_projection: float
    win_probability: float


@dataclass
class MyTeam:
    team: Team
    week: int                                 # ESPN scoring period
    lineup: list[tuple[str, Player]]          # the best lineup by projection: (slot, player)
    projection: float                         # its projected points
    current_projection: float                 # projected points of the lineup set in ESPN now
    changes: list[LineupChange]
    warnings: list[str]                       # starters who are out, doubtful or have no projection
    matchup: Matchup | None = None
    outlook: TeamOutlook | None = None
    pickups: list[Suggestion] = field(default_factory=list)
    trades: list[Trade] = field(default_factory=list)
    trade_note: str = ""                      # why there are no trade ideas (e.g. past the deadline)


def find_team(teams: dict[int, Team], manager: str) -> Team:
    """The team `manager` owns, matched by ESPN display name or first and last name."""
    for team in teams.values():
        if team.is_managed_by(manager):
            return team
    owners = ", ".join(sorted(f"{t.owner_name or t.owner} ({t.owner})" for t in teams.values()))
    hint = f"No team belongs to {manager!r}." if manager.strip() else "No manager is set."
    raise ConfigError(f"{hint} Set manager in league.toml (or pass --manager) to one of: {owners}")


def _projected(p: Player) -> float:
    return p.projected or 0.0


def start_sit(roster: list[Player], slot_counts: dict[str, int]) -> tuple[list[tuple[str, Player]], list[LineupChange],
                                                                          list[str]]:
    """The best lineup by this week's projections, the swaps from the lineup set now, and warnings."""
    best = lineup_slots(roster, slot_counts, _projected, prefer=lambda p: p.slot not in ("BENCH", "IR", None))
    in_best = {p.player_id for _, p in best}
    starters = [p for p in roster if p.slot not in ("BENCH", "IR", None)]
    starts = sorted((p for p in roster if p.player_id in in_best and p.slot in ("BENCH", None)),
                    key=lambda p: -_projected(p))
    sits = sorted((p for p in starters if p.player_id not in in_best), key=_projected)
    changes = []
    for start in starts:
        if not sits:
            break
        sit = next((s for s in sits if s.position == start.position), sits[0])  # same position first
        sits.remove(sit)
        changes.append(LineupChange(start, sit, round(_projected(start) - _projected(sit), 2)))
    warnings = [f"{p.name} ({p.position}) is {p.injury.replace('_', ' ').lower()}" for p in starters
                if p.injury in UNAVAILABLE]
    warnings += [f"{p.name} ({p.position}) has no projection this week (bye?)" for p in starters
                 if not p.projected and p.injury not in UNAVAILABLE]
    return best, changes, warnings


def matchup_week(season: Season) -> int | None:
    """The matchup week the current scoring period belongs to."""
    for week, periods in season.scoring_periods.items():
        if season.current_period in periods:
            return week
    return season.current_period or None


def opponent(season: Season, team_id: int) -> int | None:
    week = matchup_week(season)
    for g in season.games:
        if g.week == week and g.away_id is not None and team_id in (g.home_id, g.away_id):
            return g.away_id if g.home_id == team_id else g.home_id
    return None


def build_my_team(team: Team, season: Season, rosters: dict[int, list[Player]], spread: float,
                  outlook: TeamOutlook | None = None, pickups: list[Suggestion] | None = None,
                  trades: list[Trade] | None = None) -> MyTeam:
    roster = rosters.get(team.team_id, [])
    best, changes, warnings = start_sit(roster, season.lineup_slots)
    projection = sum(_projected(p) for _, p in best)
    current = sum(_projected(p) for p in roster if p.slot not in ("BENCH", "IR", None))
    result = MyTeam(team, season.current_period, best, round(projection, 2), round(current, 2), changes, warnings,
                    outlook=outlook, pickups=pickups or [], trades=trades or [], trade_note=season.trade_note())
    opp = opponent(season, team.team_id)
    if opp is not None:
        theirs = sum(_projected(p) for _, p in start_sit(rosters.get(opp, []), season.lineup_slots)[0])
        result.matchup = Matchup(opp, round(projection, 2), round(theirs, 2),
                                 round(win_probability(projection, theirs, spread), 4))
    return result
