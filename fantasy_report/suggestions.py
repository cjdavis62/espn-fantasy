"""Waiver suggestions: which free agents would improve each team's best lineup.

For every team, each free agent is tried on the roster and the team's best
possible starting lineup is rebuilt. A pickup is worth suggesting when that
lineup gets better. Its gain is measured two ways and combined into one:

- this week: using ESPN's projections for the current scoring period
- rest of season: using each player's rest-of-season value (ESPN's rest-of-season
  projection averaged with points per game so far)
- gain: points per week added over the rest of the season, this week by its
  projection and the weeks after it by rest-of-season value. Early on the
  long-term value dominates; in the last week only this week counts.

The suggested drop is the rostered player who adds least to either lineup.
Pure functions: no network, no files.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .espn import Player
from .stats import FLEX_SLOTS, PositionTable

LINEUP_POSITIONS = ("QB", "RB", "WR", "TE", "K", "D/ST")


@dataclass(frozen=True)
class Suggestion:
    team_id: int
    add: Player
    drop: Player | None
    week_gain: float      # projected points added to the best lineup this week
    season_gain: float    # points per game added to the best lineup, on rest-of-season value
    note: str             # e.g. "TE rank 11 of 12 (-2.0/wk vs league)"
    gain: float = 0.0     # points per week added over the rest of the season (the ranking)

    @property
    def score(self) -> float:
        return self.gain


def rest_of_season(p: Player) -> float:
    """Rest-of-season points per game: ESPN's rest-of-season projection averaged with
    points per game so far (so neither a stale projection nor a hot streak decides alone)."""
    known = [v for v in (p.ros_average, p.average) if v is not None]
    return sum(known) / len(known) if known else 0.0


def _value(p: Player, basis: str) -> float:
    return (p.projected or 0.0) if basis == "week" else rest_of_season(p)


def blended_gain(week_gain: float, season_gain: float, periods_left: int) -> float:
    """Points per week over the rest of the season: this week's gain, then the rest-of-season gain."""
    periods_left = max(periods_left, 1)
    return (week_gain + season_gain * (periods_left - 1)) / periods_left


def lineup_slots(players: list, slot_counts: dict[str, int], value: Callable[[Any], float],
                 prefer: Callable[[Any], bool] | None = None) -> list[tuple[str, Any]]:
    """The best lineup these players can field by `value`, as (slot, player) pairs in slot order.

    Works on anything with player_id, position and slot. IR players are left out.
    On equal value, players for whom `prefer` is true go first.
    """
    pool = sorted((p for p in players if p.slot != "IR"),
                  key=lambda p: (-value(p), not (prefer and prefer(p))))
    lineup: list[tuple[str, Any]] = []
    used: set[int] = set()
    for position in LINEUP_POSITIONS:
        for p in [p for p in pool if p.position == position][: slot_counts.get(position, 0)]:
            used.add(p.player_id)
            lineup.append((position, p))
    # flex slots, most restrictive first
    for slot in sorted((s for s in FLEX_SLOTS if slot_counts.get(s)), key=lambda s: len(FLEX_SLOTS[s])):
        for _ in range(slot_counts[slot]):
            p = next((p for p in pool if p.player_id not in used and p.position in FLEX_SLOTS[slot]), None)
            if p is None:
                break
            used.add(p.player_id)
            lineup.append((slot, p))
    return lineup


def pick_lineup(players: list, slot_counts: dict[str, int], value: Callable[[Any], float],
                prefer: Callable[[Any], bool] | None = None) -> tuple[float, set[int]]:
    """The best lineup these players can field by `value`: its total and who's in it."""
    lineup = lineup_slots(players, slot_counts, value, prefer)
    return sum(value(p) for _, p in lineup), {p.player_id for _, p in lineup}


def best_lineup(players: list[Player], slot_counts: dict[str, int], basis: str) -> tuple[float, set[int]]:
    """Total value of the best lineup these players can field, and who's in it."""
    return pick_lineup(players, slot_counts, lambda p: _value(p, basis))


def waiver_suggestions(rosters: dict[int, list[Player]], free_agents: list[Player],
                       slot_counts: dict[str, int], table: PositionTable | None = None,
                       per_team: int = 6, per_position: int = 2, min_gain: float = 0.5,
                       periods_left: int = 1) -> dict[int, list[Suggestion]]:
    """The best few pickups for each team, by gain per week over the `periods_left` weeks left."""
    candidates = [p for p in free_agents if p.position in LINEUP_POSITIONS
                  and (_value(p, "week") > 0 or _value(p, "season") > 0)
                  and p.injury not in ("OUT", "INJURY_RESERVE")]
    out = {}
    for team_id, roster in rosters.items():
        base_week, week_lineup = best_lineup(roster, slot_counts, "week")
        base_season, season_lineup = best_lineup(roster, slot_counts, "season")
        found = []
        for fa in candidates:
            with_fa = roster + [fa]
            week_gain = best_lineup(with_fa, slot_counts, "week")[0] - base_week
            season_gain = best_lineup(with_fa, slot_counts, "season")[0] - base_season
            gain = blended_gain(week_gain, season_gain, periods_left)
            if gain < min_gain:
                continue
            found.append(Suggestion(team_id, fa, _drop(roster, fa, week_lineup, season_lineup),
                                    round(week_gain, 2), round(season_gain, 2),
                                    _note(table, team_id, fa.position), round(gain, 2)))
        found.sort(key=lambda s: -s.score)
        picked: list[Suggestion] = []
        for s in found:  # at most `per_position` per position, so one weak spot can't fill the list
            if sum(p.add.position == s.add.position for p in picked) < per_position:
                picked.append(s)
        out[team_id] = picked[:per_team]
    return out


def _drop(roster: list[Player], add: Player, week_lineup: set[int], season_lineup: set[int]) -> Player | None:
    """The bench player who matters least: in neither best lineup, and the least owned
    across ESPN (a proxy for how much other managers value them, so a star in a slump
    isn't suggested). Prefers someone at the same position as the pickup."""
    bench = [p for p in roster if p.slot != "IR"
             and p.player_id not in week_lineup and p.player_id not in season_lineup]
    if not bench:
        return None
    same = [p for p in bench if p.position == add.position]
    return min(same or bench, key=lambda p: (p.percent_owned, _value(p, "season")))


def _note(table: PositionTable | None, team_id: int, position: str) -> str:
    if not table or team_id not in table.averages or position not in table.positions:
        return ""
    rank = table.rank(team_id, position)
    diff = table.vs_league(team_id, position)
    return f"{position} rank {rank} of {len(table.averages)} ({diff:+.1f}/wk vs league)"
