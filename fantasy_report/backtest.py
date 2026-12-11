"""How well do the win probabilities predict real games? Re-predict each finished week from the
weeks before it and score the predictions.

Brier score: the average of (predicted chance - result)^2, where the result is 1 for a home win
and 0 for an away win. Lower is better; calling every game 50/50 scores 0.25.

Two predictors are compared:
- the scoring model the playoff outlook uses (team averages pulled toward the league average),
  at several pull strengths, to show which one this league's results support;
- ESPN's projections for both teams' best lineups, which My team's win chance uses (only when
  the weekly lineups, with projections, are available).

Pure functions: no network, no files.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .espn import Game, RosterSpot
from .outlook import SHRINK, score_model, win_probability
from .suggestions import lineup_slots

FIRST_WEEK = 4                      # weeks before this only build the model
SHRINKS = (0.0, 0.3, 0.5, 0.7, 0.85, 1.0)


@dataclass(frozen=True)
class Scored:
    name: str
    brier: float
    favourite_won: float   # share of games the side given 50%+ won
    games: int


@dataclass(frozen=True)
class Calibration:
    low: float             # favourite's predicted chance, bucket from low to low + 0.1
    predicted: float       # average predicted chance in the bucket
    won: float             # share of those favourites that won
    games: int


@dataclass(frozen=True)
class Backtest:
    weeks: list[int]
    scored: list[Scored]               # coin flip, the scoring model at each pull, ESPN projections
    calibration: list[Calibration]     # for the scoring model at the outlook's current pull


def _score(name: str, rows: list[tuple[float, float]]) -> Scored:
    n = len(rows)
    return Scored(name, round(sum((p - o) ** 2 for p, o in rows) / n, 4),
                  round(sum((p >= 0.5) == (o == 1.0) for p, o in rows) / n, 4), n)


def _calibration(rows: list[tuple[float, float]]) -> list[Calibration]:
    buckets: dict[float, list[tuple[float, float]]] = defaultdict(list)
    for p, o in rows:
        chance, won = (p, o) if p >= 0.5 else (1 - p, 1 - o)   # the favourite's point of view
        buckets[min(int(chance * 10), 9) / 10].append((chance, won))
    return [Calibration(low, round(sum(c for c, _ in v) / len(v), 4), round(sum(w for _, w in v) / len(v), 4), len(v))
            for low, v in sorted(buckets.items())]


def _projected(spots: list[RosterSpot], slot_counts: dict[str, int]) -> float:
    """ESPN's projected points for the best lineup these players could field."""
    return sum(s.projected for _, s in lineup_slots(spots, slot_counts, lambda s: s.projected))


def backtest(games: list[Game], weeks: list[int], slot_counts: dict[str, int] | None = None,
             lineups: dict[int, dict[int, list[RosterSpot]]] | None = None) -> Backtest | None:
    """Score the predictors on every finished week from FIRST_WEEK on. `lineups`: week -> team ->
    that week's roster (with ESPN's projections), to score ESPN's projections too. None if there
    are no weeks to test yet."""
    played = [g for g in games if g.week in weeks and g.away_id is not None and g.winner != "UNDECIDED"
              and g.home_points != g.away_points]
    tested = sorted(w for w in weeks if w >= FIRST_WEEK and any(g.week == w for g in played))
    if not tested:
        return None
    by_shrink: dict[float, list[tuple[float, float]]] = defaultdict(list)
    espn: list[tuple[float, float]] = []
    coin: list[tuple[float, float]] = []
    for week in tested:
        before: dict[int, list[float]] = defaultdict(list)
        for g in played:
            if g.week < week:
                assert g.away_id is not None
                before[g.home_id].append(g.home_points)
                before[g.away_id].append(g.away_points)
        models = {s: score_model(dict(before), shrink=s) for s in SHRINKS}
        for g in (g for g in played if g.week == week):
            assert g.away_id is not None
            result = 1.0 if g.home_points > g.away_points else 0.0
            coin.append((0.5, result))
            for s, (expected, spread) in models.items():
                if g.home_id in expected and g.away_id in expected:
                    by_shrink[s].append((win_probability(expected[g.home_id], expected[g.away_id], spread), result))
            week_lineups = (lineups or {}).get(week, {})
            if slot_counts and g.home_id in week_lineups and g.away_id in week_lineups:
                home, away = (_projected(week_lineups[t], slot_counts) for t in (g.home_id, g.away_id))
                espn.append((win_probability(home, away, models[SHRINK][1]), result))
    scored = [_score("Every game 50/50", coin)]
    scored += [_score(f"Scoring model, {s:.0%} pull to league average" + (" (the outlook's)" if s == SHRINK else ""),
                      rows) for s, rows in sorted(by_shrink.items())]
    if espn:
        scored.append(_score("ESPN projections, best lineups (My team's win chance)", espn))
    return Backtest(tested, scored, _calibration(by_shrink[SHRINK]))
