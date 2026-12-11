"""Playoff outlook: play out the rest of the regular season many times.

The remaining schedule is the league's real one. In each simulated season every
team scores a random amount each week, drawn from a normal distribution around
its average so far, pulled part of the way toward the league average (a dozen
weeks is a small sample: hot and cold starts partly fade). The spread is the
league's typical week-to-week spread. Final standings use wins, then total
points scored, the same order as the schedule randomizer.

For each team this gives its playoff odds, its odds of finishing first, its
average final wins, its playoff odds if it wins or loses its next game, and a
rooting guide: the other games next week whose result moves its odds most.
Pure functions: no network, no files.
"""
from __future__ import annotations

import math
import random
from collections import defaultdict
from dataclasses import dataclass, field
from statistics import mean, pstdev

from .espn import Game

# Share of the way a team's average is pulled toward the league average. Season-to-date scoring
# predicts later weeks only weakly (see `python -m fantasy_report backtest`), so the pull is strong:
# at 30% the odds were overconfident and did worse than calling every game 50/50.
SHRINK = 0.85
MIN_SPREAD = 10.0   # floor for the weekly spread, in points, for leagues with few games played
MIN_SWING = 0.02    # a game counts for a team's rooting guide if it moves its odds this much
MAX_ROOTING = 4     # games listed per team


@dataclass(frozen=True)
class TeamOutlook:
    team_id: int
    wins: float                 # wins so far (ties count half)
    points: float               # points scored so far
    projected_wins: float       # average final wins across simulations
    playoff_odds: float         # share of simulations finishing inside the playoff spots
    first_odds: float           # share finishing first
    finish: list[float]         # finish[k]: share finishing in position k + 1
    next_opponent: int | None   # next game's opponent (None: bye or no games left)
    if_win: float | None        # playoff odds in the simulations where the team wins its next game
    if_lose: float | None       # ... and where it loses it
    rooting: list[RootFor] = field(default_factory=list)  # other games next week that move its odds most


@dataclass(frozen=True)
class RootFor:
    """One of next week's other games, from one team's point of view: who to root for, and why."""
    week: int
    root_for: int          # the team whose win helps
    against: int
    odds_if: float         # the rooting team's playoff odds if root_for wins
    odds_otherwise: float  # ... and if root_for loses

    @property
    def swing(self) -> float:
        return self.odds_if - self.odds_otherwise


@dataclass(frozen=True)
class Outlook:
    weeks_left: list[int]       # regular-season weeks still to play
    simulations: int
    playoff_teams: int
    teams: list[TeamOutlook]    # current standings order

    def team(self, team_id: int) -> TeamOutlook:
        return next(t for t in self.teams if t.team_id == team_id)


def score_model(scores: dict[int, list[float]], shrink: float = SHRINK) -> tuple[dict[int, float], float]:
    """Each team's expected weekly score (its average pulled `shrink` of the way to the league's)
    and the league's typical week-to-week spread (at least MIN_SPREAD)."""
    all_scores = [s for team in scores.values() for s in team]
    league_avg = mean(all_scores) if all_scores else 100.0
    spreads = [pstdev(team) for team in scores.values() if len(team) > 1]
    spread = max(mean(spreads) if spreads else 0.0, MIN_SPREAD)
    expected = {t: (1 - shrink) * (mean(s) if s else league_avg) + shrink * league_avg for t, s in scores.items()}
    return expected, spread


def win_probability(mine: float, theirs: float, spread: float) -> float:
    """Chance of outscoring an opponent when both scores vary by `spread` around these projections."""
    return 0.5 * (1 + math.erf((mine - theirs) / (2 * spread)))  # difference of two normals: sd = spread * sqrt 2


def _standings(wins: dict[int, float], points: dict[int, float]) -> list[int]:
    """Team ids by wins, then points scored."""
    return sorted(wins, key=lambda t: (-wins[t], -points[t], t))


def playoff_outlook(games: list[Game], played: list[int], last_regular_week: int, playoff_teams: int,
                    simulations: int = 10000, seed: int | None = None) -> Outlook:
    """Odds from the games in `played` weeks onward, through the end of the regular season."""
    rng = random.Random(seed)
    last_played = max(played, default=0)
    wins: dict[int, float] = defaultdict(float)
    points: dict[int, float] = defaultdict(float)
    scores: dict[int, list[float]] = defaultdict(list)
    remaining: dict[int, list[tuple[int, int | None]]] = defaultdict(list)
    for g in games:
        for t in (g.home_id, g.away_id):
            if t is not None:
                wins[t] += 0.0
                points[t] += 0.0
        if g.week in played:
            sides = [(g.home_id, g.home_points, g.away_points)]
            if g.away_id is not None:
                sides.append((g.away_id, g.away_points, g.home_points))
            for t, mine, theirs in sides:
                points[t] += mine
                scores[t].append(mine)
                if g.away_id is not None:
                    wins[t] += 1.0 if mine > theirs else 0.5 if mine == theirs else 0.0
        elif last_played < g.week <= last_regular_week:
            remaining[g.week].append((g.home_id, g.away_id))

    teams = sorted(wins)
    expected, spread = score_model({t: scores[t] for t in teams})

    weeks_left = sorted(remaining)
    # Next week's head-to-head games: each team's own game and the ones it roots in.
    next_games: list[tuple[int, int]] = ([(h, a) for h, a in remaining[weeks_left[0]] if a is not None]
                                         if weeks_left else [])
    next_game: dict[int, int | None] = {t: None for t in teams}
    for h, a in next_games:
        next_game[h], next_game[a] = a, h

    n = len(teams)
    finish = {t: [0] * n for t in teams}
    final_wins = {t: 0.0 for t in teams}
    made = {t: 0 for t in teams}
    # by_game[t][g] = [home won, t made it when home won, away won, t made it when away won]
    by_game = {t: [[0, 0, 0, 0] for _ in next_games] for t in teams}
    cut = playoff_teams or n
    runs = simulations if weeks_left else 1  # nothing left to play: one pass gives the final standings
    for _ in range(runs):
        w, p = dict(wins), dict(points)
        home_won: dict[tuple[int, int], bool] = {}
        for week in weeks_left:
            for home, away in remaining[week]:
                hs = rng.gauss(expected[home], spread)
                p[home] += hs
                if away is None:
                    continue
                aws = rng.gauss(expected[away], spread)
                p[away] += aws
                w[home] += 1.0 if hs > aws else 0.0
                w[away] += 1.0 if aws > hs else 0.0
                if week == weeks_left[0]:
                    home_won[(home, away)] = hs > aws
        order = _standings(w, p)
        results = [home_won[g] for g in next_games]
        for rank, t in enumerate(order):
            finish[t][rank] += 1
            final_wins[t] += w[t]
            inside = rank < cut
            made[t] += inside
            for counts, won in zip(by_game[t], results, strict=True):
                k = 0 if won else 2
                counts[k] += 1
                counts[k + 1] += inside

    def odds_when(counts: list[int], home_wins: bool) -> float | None:
        k = 0 if home_wins else 2
        return counts[k + 1] / counts[k] if counts[k] else None

    def own_game(t: int) -> tuple[float | None, float | None]:
        for (home, away), counts in zip(next_games, by_game[t], strict=True):
            if t in (home, away):
                return odds_when(counts, t == home), odds_when(counts, t != home)
        return None, None

    def rooting(t: int) -> list[RootFor]:
        found = []
        for (home, away), counts in zip(next_games, by_game[t], strict=True):
            if t in (home, away):
                continue
            if_home, if_away = odds_when(counts, True), odds_when(counts, False)
            if if_home is None or if_away is None or abs(if_home - if_away) < MIN_SWING:
                continue
            root_for, against = (home, away) if if_home >= if_away else (away, home)
            found.append(RootFor(weeks_left[0], root_for, against, max(if_home, if_away), min(if_home, if_away)))
        return sorted(found, key=lambda r: -r.swing)[:MAX_ROOTING]

    total = max(runs, 1)
    current = _standings(wins, points)
    return Outlook(weeks_left, runs, playoff_teams, [TeamOutlook(
        team_id=t, wins=wins[t], points=round(points[t], 2),
        projected_wins=round(final_wins[t] / total, 2),
        playoff_odds=made[t] / total, first_odds=finish[t][0] / total,
        finish=[c / total for c in finish[t]],
        next_opponent=next_game[t],
        if_win=own_game(t)[0], if_lose=own_game(t)[1],
        rooting=rooting(t),
    ) for t in current])
