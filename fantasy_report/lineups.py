"""Lineup calls: how each manager's start/sit choices compared with the best lineup they could have set.

Each week, the "optimal lineup" is the best lineup the team could have started
from its whole roster (bench included, IR left out), knowing what every player
actually scored:

    points left = optimal lineup's points - the points the manager started

Zero means a perfect week. A week also counts as a win cost when the optimal
lineup would have won a game the team lost.

Alongside: starters hurt during their NFL game (from the play-by-play, see
nfl.py), and how many didn't return. An early injury usually shows up as
points left on the bench, though it wasn't a bad call. Each injury is also
priced against a replacement: a bench player who could fill the spot, or, only
when the bench had none, the top scorer at the position who wasn't on any
roster that week (a QB hurt on the first play, with no backup QB on the
bench, is compared with the best free-agent QB).

Pure functions: no network, no files.
"""
from __future__ import annotations

from dataclasses import dataclass

from .espn import Game, RosterSpot, WeekScore
from .nfl import InGameInjury, matches
from .stats import FLEX_SLOTS
from .suggestions import pick_lineup


@dataclass(frozen=True)
class WeekCall:
    week: int
    actual: float                  # points the manager started
    optimal: float                 # the best lineup's points
    started: list[RosterSpot]      # started, but not in the best lineup
    benched: list[RosterSpot]      # on the bench, but in the best lineup
    cost_a_win: bool = False       # lost, but the best lineup would have won

    @property
    def left(self) -> float:
        return self.optimal - self.actual


@dataclass(frozen=True)
class LineupCalls:
    team_id: int
    weeks: list[WeekCall]

    @property
    def left(self) -> float:
        """Points left on the bench, all season."""
        return sum(w.left for w in self.weeks)

    @property
    def per_week(self) -> float:
        return self.left / len(self.weeks) if self.weeks else 0.0

    @property
    def efficiency(self) -> float:
        """Points started as a share of the best possible (1.0 = perfect every week)."""
        optimal = sum(w.optimal for w in self.weeks)
        return sum(w.actual for w in self.weeks) / optimal if optimal else 1.0

    @property
    def perfect_weeks(self) -> int:
        return sum(w.left < 0.05 for w in self.weeks)

    @property
    def wins_cost(self) -> int:
        return sum(w.cost_a_win for w in self.weeks)

    @property
    def worst(self) -> WeekCall | None:
        """The week the most points were left on the bench (None if every week was perfect)."""
        week = max(self.weeks, key=lambda w: w.left, default=None)
        return week if week and week.left >= 0.05 else None


def period_call(spots: list[RosterSpot], slot_counts: dict[str, int]) -> tuple[float, float, list, list]:
    """For one scoring period: points started, the best lineup's points, and who it would have swapped."""
    # On equal points the manager's starter stays, so ties never count as a swap.
    optimal, best = pick_lineup(spots, slot_counts, lambda s: s.points, prefer=lambda s: s.started)
    actual = sum(s.points for s in spots if s.started)
    started = [s for s in spots if s.started and s.player_id not in best]
    benched = [s for s in spots if not s.started and s.player_id in best]
    return actual, optimal, started, benched


def lineup_calls(weekly: dict[int, dict[int, list[list[RosterSpot]]]], games: list[Game],
                 slot_counts: dict[str, int]) -> list[LineupCalls]:
    """One row per team, from {week: {team_id: [rosters, one per scoring period]}}.

    Sorted fewest points left on the bench first."""
    results: dict[tuple[int, int], tuple[float, float]] = {}  # (week, team) -> (own score, opponent's)
    for g in games:
        if g.away_id is not None and g.winner != "UNDECIDED":
            results[(g.week, g.home_id)] = (g.home_points, g.away_points)
            results[(g.week, g.away_id)] = (g.away_points, g.home_points)

    by_team: dict[int, list[WeekCall]] = {}
    for week, teams in sorted(weekly.items()):
        for team_id, periods in teams.items():
            actual = optimal = 0.0
            started: list[RosterSpot] = []
            benched: list[RosterSpot] = []
            for spots in periods:
                a, o, s, b = period_call(spots, slot_counts)
                actual, optimal, started, benched = actual + a, optimal + o, started + s, benched + b
            cost = False
            if (week, team_id) in results:
                own, opp = results[(week, team_id)]
                cost = own < opp < own + (optimal - actual)
            by_team.setdefault(team_id, []).append(
                WeekCall(week, round(actual, 2), round(optimal, 2), started, benched, cost))
    rows = [LineupCalls(team_id, weeks) for team_id, weeks in by_team.items()]
    return sorted(rows, key=lambda r: r.left)


@dataclass(frozen=True)
class StarterInjury:
    week: int
    name: str
    position: str
    points: float
    returned: bool   # came back into the same game
    period: int = 0  # the ESPN scoring period it happened in (0: same as week)
    # bench players (not IR, not on a bye) who could have filled his spot
    bench: tuple[RosterSpot, ...] = ()

    @property
    def scoring_period(self) -> int:
        return self.period or self.week


def starter_injuries(weekly: dict[int, dict[int, list[list[RosterSpot]]]],
                     scoring_periods: dict[int, list[int]],
                     injuries: list[InGameInjury],
                     slot_counts: dict[str, int] | None = None) -> dict[int, list[StarterInjury]]:
    """{team_id: starters who were hurt during their NFL game}, from the same rosters as lineup_calls.

    A starter matches an injury when his NFL team played in that game and the
    play-by-play name ("D.Achane") fits his name. D/ST is left out. Each comes
    with the bench players who could have filled his spot (same position or a
    shared flex in slot_counts), leaving out IR and players with no game that
    week (no projection and no points)."""
    by_period: dict[int, list[InGameInjury]] = {}
    for injury in injuries:
        by_period.setdefault(injury.week, []).append(injury)
    out: dict[int, list[StarterInjury]] = {}
    for week, teams in sorted(weekly.items()):
        periods = scoring_periods.get(week, [week])
        for team_id, rosters in teams.items():
            hurt = out.setdefault(team_id, [])
            for period, spots in zip(periods, rosters, strict=False):  # periods not read yet are skipped
                for s in spots:
                    if not s.started or s.position == "D/ST":
                        continue
                    match = next((i for i in by_period.get(period, [])
                                  if s.pro_team_id in i.team_ids and matches(i.name, s.name)), None)
                    if match:
                        bench = tuple(b for b in spots if b.slot == "BENCH" and (b.projected or b.points)
                                      and _can_replace(b, s, slot_counts or {}))
                        hurt.append(StarterInjury(week, s.name, s.position, s.points, match.returned,
                                                  period, bench))
    return out


def _can_replace(bench: RosterSpot, hurt: RosterSpot, slot_counts: dict[str, int]) -> bool:
    """Could this bench player take the injured starter's spot (same position, or a shared flex)?"""
    if bench.position == hurt.position:
        return True
    return any(slot_counts.get(slot) and {bench.position, hurt.position} <= positions
               for slot, positions in FLEX_SLOTS.items())


def replacement_needs(hurt: dict[int, list[StarterInjury]]) -> set[tuple[int, str]]:
    """(scoring period, position) pairs that need a free-agent comparison: injured
    starters with no bench player who could have filled the spot."""
    return {(h.scoring_period, h.position) for team in hurt.values() for h in team if not h.bench}


def best_unrostered(weekly: dict[int, dict[int, list[list[RosterSpot]]]],
                    scoring_periods: dict[int, list[int]],
                    top: dict[tuple[int, str], list[WeekScore]]) -> dict[tuple[int, str], WeekScore]:
    """{(period, position): the top scorer who was on no fantasy roster (IR included) that period}.

    top holds each period's highest scorers at a position, best first, rostered or not."""
    rostered: dict[int, set[int]] = {}
    for week, teams in weekly.items():
        periods = scoring_periods.get(week, [week])
        for rosters in teams.values():
            for period, spots in zip(periods, rosters, strict=False):  # periods not read yet are skipped
                rostered.setdefault(period, set()).update(s.player_id for s in spots)
    out = {}
    for (period, position), scores in top.items():
        free = next((s for s in scores if s.player_id not in rostered.get(period, set())), None)
        if free:
            out[(period, position)] = free
    return out


@dataclass(frozen=True)
class InjuryLoss:
    """One injured starter, priced against the best replacement he could have had."""
    injury: StarterInjury
    replacement: str      # e.g. "Cam Ward (free agent)" or "Bench Ten (bench)"; "" if none
    replacement_points: float
    lost: float           # replacement points - the injured starter's points (never below 0)


@dataclass(frozen=True)
class InjuryCost:
    lost: float           # points lost to starters hurt in game, vs. the best replacement
    from_bench: float     # the part of the points left on the bench that came from injuries
    losses: list[InjuryLoss]


def injury_points(calls: list[LineupCalls], hurt: dict[int, list[StarterInjury]],
                  slot_counts: dict[str, int],
                  free_agents: dict[tuple[int, str], WeekScore] | None = None) -> dict[int, InjuryCost]:
    """{team_id: what its starters hurt in game cost it}.

    from_bench: for each injured starter the best lineup would have benched, the
    points a bench player would have added in his place (bench points minus the
    injured starter's). The bench player is any the best lineup brings in who
    could fill his spot (same position or a shared flex); if there are several,
    their average is used. A week's from_bench never exceeds what was left on
    the bench that week, so it splits the points left on the bench in two.

    lost: points lost to each injured starter vs. one replacement, picked in order:
      1. the bench players above, when the best lineup benched him;
      2. else, if a bench player could have filled the spot, nothing is lost: the
         best lineup kept him, so no bench player would have added points;
      3. only when no bench player could, the top scorer at his position who
         wasn't on any roster that period (free_agents, from best_unrostered).
    It counts injuries the bench couldn't cover, such as a QB with no backup,
    so it can be larger than the points left on the bench."""
    free_agents = free_agents or {}
    out: dict[int, InjuryCost] = {}
    for c in calls:
        team = hurt.get(c.team_id, [])
        lost = from_bench = 0.0
        losses: list[InjuryLoss] = []
        for w in c.weeks:
            bench_week = extra_week = 0.0
            for h in (h for h in team if h.week == w.week):
                swapped = next((s for s in w.started if s.name == h.name), None)
                bench_gain, best_name, best_points = 0.0, "", None
                if swapped:
                    fits = [b for b in w.benched if _can_replace(b, swapped, slot_counts)] or w.benched
                    if fits:
                        best_points = sum(b.points for b in fits) / len(fits)
                        best_name = f"{', '.join(b.name for b in fits)} (bench)"
                        bench_gain = max(0.0, best_points - h.points)
                kept = best_points is None and bool(h.bench)
                if kept:
                    # The best lineup kept him: no bench player would have added points in his place
                    # (any who would were already used elsewhere). Show the best one left over.
                    used = {b.player_id for b in w.benched}
                    top = max((b for b in h.bench if b.player_id not in used), key=lambda b: b.points,
                              default=max(h.bench, key=lambda b: b.points))
                    best_name, best_points = f"{top.name} (bench)", top.points
                fa = None if h.bench else free_agents.get((h.scoring_period, h.position))
                if best_points is None and fa:
                    best_name, best_points = f"{fa.name} (free agent)", fa.points
                gain = 0.0 if kept else max(0.0, (best_points or 0.0) - h.points)
                bench_week += bench_gain
                extra_week += gain - bench_gain
                losses.append(InjuryLoss(h, best_name, round(best_points or 0.0, 2), round(gain, 2)))
            capped = min(bench_week, w.left)
            from_bench += capped
            lost += capped + extra_week
        out[c.team_id] = InjuryCost(round(lost, 2), round(from_bench, 2), losses)
    return out


def describe(call: WeekCall) -> str:
    """e.g. 'Wk 5: started Evans (3.1) over Nabers (18.1), left 15.0'."""
    def names(spots: list[RosterSpot]) -> str:
        return ", ".join(f"{s.name} ({s.points:.1f})" for s in spots)
    text = f"Wk {call.week}: "
    if call.started and call.benched:
        text += f"started {names(call.started)} over {names(call.benched)}"
    elif call.benched:
        text += f"left {names(call.benched)} on the bench"
    else:
        text += f"started {names(call.started)}"
    return text + f", left {call.left:.1f}" + (" and the game" if call.cost_a_win else "")
