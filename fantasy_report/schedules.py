"""Schedule randomizer: where could each team be standing with a different schedule?

Every team's weekly scores stay exactly as they were. Only who played whom
changes. For each team this finds:

- the best and worst standings position any possible schedule could give it,
- how often a random schedule puts it at its actual position or better,
- its chance of a playoff spot, and the full spread of finishing positions.

Standings are ordered by wins (ties count half), then total points scored,
which is the league's tiebreaker when its seeding rule is TOTAL_POINTS_SCORED.
Points scored don't depend on the schedule, so the tiebreaker is fixed.

A "possible schedule" is the league's real schedule with the teams dealt
into its slots at random. Every one is a schedule the league could have drawn:
the structure stays the same (who plays whom how often, rematches, byes), only
which team sits in which slot changes. 12 teams give 479 million of them.

How unusual the real standings are: each team's actual finish is scored
by how often random schedules gave it that spot, and the log of those shares
is summed into one log-likelihood. The same score for every random schedule
gives the spread to compare against; the p-value is the share of random
schedules whose standings are as unlikely as the real ones, or more.

Best and worst positions come from the random draws plus a local search that
swaps teams' slots to push each team up (or down). When the result meets a
bound computed from the scores, it is proven; otherwise it's the best found.
Pure functions: no network, no files.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

from .espn import Game


@dataclass(frozen=True)
class ScheduleOdds:
    team_id: int
    actual_rank: int        # 1 = first place, from the real schedule
    best_rank: int          # best position any schedule gives (that was found)
    best_proven: bool       # True when no schedule can do better than best_rank
    worst_rank: int
    worst_proven: bool
    at_or_better: float     # share of random schedules finishing at actual_rank or better
    playoff_odds: float     # share finishing inside the playoff spots (0 if unknown)
    average_rank: float
    distribution: list[float]  # distribution[k] = share finishing in position k + 1


@dataclass(frozen=True)
class StandingsFit:
    """How likely the real standings are under random schedules."""
    log_likelihood: float      # sum over teams of ln(share of schedules giving its actual spot)
    typical: float             # median of the same score across random schedules
    p_value: float             # share of random schedules with standings this unlikely or more
    most_surprising: int       # team_id whose actual spot was least likely
    most_surprising_share: float

    @property
    def verdict(self) -> str:
        p = self.p_value
        return ("very unusual" if p < 0.01 else "unusual" if p < 0.05
                else "a bit unusual" if p < 0.2 else "typical")


@dataclass(frozen=True)
class ExampleWeek:
    week: int
    opponent_id: int | None    # None on a bye
    points: float
    opponent_points: float | None
    result: str                # "W", "L", "T" or "-" (bye)


@dataclass(frozen=True)
class ExampleSeason:
    """One schedule that puts a team in first place: the least likely first-place
    finish in the league, shown so a "best possible: 1st" can be checked by hand."""
    team_id: int
    actual_rank: int
    share: float               # share of random schedules giving this team first (0 = only found by search)
    record: str                # e.g. "9-4" in the example schedule
    actual_record: str         # with the real schedule
    runner_up_id: int
    runner_up_record: str
    weeks: list[ExampleWeek]


@dataclass(frozen=True)
class Randomizer:
    odds: list[ScheduleOdds]   # ordered by actual standings position
    fit: StandingsFit | None   # None when no random schedules were drawn
    example: ExampleSeason | None = None  # least likely first place, if anyone below 1st can get there


SMOOTHING = 0.5  # added to every count, so a spot never seen at random isn't impossible


def _fit(counts: list[list[int]], draws: list[list[int]], actual: list[int],
         ids: list[int]) -> StandingsFit | None:
    """Log-likelihood of the real standings vs. the random ones.

    Each random schedule is scored with itself left out of the counts, so it
    isn't judged by shares it helped make (the real standings never are).
    """
    total = len(draws)
    if total < 2:
        return None
    n = len(actual)

    def score(ranks: list[int], minus: int, size: int) -> float:
        return sum(math.log((counts[i][r] - minus + SMOOTHING) / (size + SMOOTHING * n))
                   for i, r in enumerate(ranks))

    real = score(actual, 0, total)
    random_scores = sorted(score(ranks, 1, total - 1) for ranks in draws)
    as_unlikely = sum(1 for x in random_scores if x <= real + 1e-9)
    mid = total // 2
    typical = (random_scores[mid] if total % 2 else (random_scores[mid - 1] + random_scores[mid]) / 2)
    shares = [counts[i][r] / total for i, r in enumerate(actual)]
    worst = min(range(n), key=lambda i: shares[i])
    return StandingsFit(
        log_likelihood=real,
        typical=typical,
        p_value=(as_unlikely + 1) / (total + 1),
        most_surprising=ids[worst],
        most_surprising_share=shares[worst],
    )


def _outcome(mine: float | None, theirs: float | None) -> float:
    """What a team earns against another in one week: 1 win, 0.5 tie, 0 loss (0 if either didn't play)."""
    if mine is None or theirs is None:
        return 0.0
    return 1.0 if mine > theirs else 0.5 if mine == theirs else 0.0


class _League:
    """Weekly scores as plain lists, indexed by team position in `ids`, for speed."""

    def __init__(self, scores: dict[int, dict[int, float]], weeks: list[int]):
        self.weeks = [w for w in weeks if w in scores]
        self.ids = sorted({t for w in self.weeks for t in scores[w]})
        index = {t: i for i, t in enumerate(self.ids)}
        n = self.n = len(self.ids)
        # result[w][i][j] = what team i earns playing team j in week w: 1, 0.5 or 0.
        self.result: list[list[list[float]]] = []
        self.players: list[list[int]] = []   # teams with a score each week
        self.points = [0.0] * n
        self.scores: list[list[float | None]] = []  # scores[w][i]: team i's points in week w
        for w in self.weeks:
            week: list[float | None] = [None] * n
            for t, p in scores[w].items():
                week[index[t]] = p
                self.points[index[t]] += p
            self.scores.append(week)
            self.players.append([i for i in range(n) if week[i] is not None])
            self.result.append([[_outcome(week[i], week[j]) for j in range(n)] for i in range(n)])
        self.index = index

    def ranks(self, wins: list[float]) -> list[int]:
        """Position (0 = first) of each team: by wins, then points scored."""
        order = sorted(range(self.n), key=lambda i: (-wins[i], -self.points[i], i))
        rank = [0] * self.n
        for r, i in enumerate(order):
            rank[i] = r
        return rank

    def better(self, i: int, j: int, wins: list[float]) -> bool:
        """Is team i ahead of team j in the standings?"""
        return (wins[i], self.points[i], -i) > (wins[j], self.points[j], -j)  # same order as ranks()

    def wins_for(self, schedule: list[list[tuple[int, int]]]) -> list[float]:
        wins = [0.0] * self.n
        for result, games in zip(self.result, schedule, strict=True):
            for a, b in games:
                if b < 0:
                    continue
                r = result[a][b]
                wins[a] += r
                wins[b] += 1.0 - r
        return wins

    def bounds(self) -> tuple[list[int], list[int]]:
        """Best and worst positions (0 = first) that no schedule can get past.

        Uses only each week's scores: a team wins at most the weeks it wasn't
        the lowest scorer and at least the weeks it was the highest, and every
        game hands out exactly one win. If a team's best case still leaves more
        wins than the teams behind it can soak up, someone must finish ahead.
        """
        weeks = range(len(self.weeks))
        most = [sum(max((self.result[w][i][j] for j in self.players[w] if j != i), default=0)
                    for w in weeks) for i in range(self.n)]
        least = [sum(min((self.result[w][i][j] for j in self.players[w] if j != i), default=0)
                     for w in weeks) for i in range(self.n)]
        tied = any(week[i][j] == 0.5 for w, week in enumerate(self.result)
                   for i in self.players[w] for j in self.players[w] if i != j)
        step = 0.5 if tied else 1.0  # smallest gap between two possible win totals
        total = sum(len(p) // 2 for p in self.players)  # wins handed out across the season

        best, worst = [], []
        for t in range(self.n):
            others = [i for i in range(self.n) if i != t]
            ahead_on_points = {i for i in others if (self.points[i], -i) > (self.points[t], -t)}

            # Best case: t wins all it can (hi). A team stays behind t only with
            # at most `cap` wins; the rest of the wins must go to teams ahead.
            hi = most[t]
            cap = {i: min(most[i], hi - step if i in ahead_on_points else hi) for i in others}
            ahead = [i for i in others if least[i] > cap[i]]
            room = sum(most[i] for i in ahead) + sum(cap[i] for i in others if i not in ahead)
            for i in sorted((i for i in others if i not in ahead), key=lambda i: cap[i] - most[i]):
                if room >= total - hi:
                    break
                ahead.append(i)
                room += most[i] - cap[i]
            best.append(len(ahead))

            # Worst case: t wins as few as it must (lo). A team gets ahead of t
            # only with at least `need` wins, paid for out of the wins left over.
            lo = least[t]
            need = {i: max(least[i], lo if i in ahead_on_points else lo + step) for i in others}
            ahead = [i for i in others if least[i] > (lo if i not in ahead_on_points else lo - step)]
            spare = total - lo - sum(least) + least[t] - sum(need[i] - least[i] for i in ahead)
            for i in sorted((i for i in others if i not in ahead and need[i] <= most[i]),
                            key=lambda i: need[i] - least[i]):
                if need[i] - least[i] > spare:
                    break
                ahead.append(i)
                spare -= need[i] - least[i]
            worst.append(len(ahead))
        return best, worst


class _Shuffle:
    """The league's real schedule with teams dealt into its slots at random."""

    def __init__(self, league: _League, games: list[Game]):
        self.league = league
        index = league.index
        self.template = []
        for w in league.weeks:
            week = []
            for g in games:
                if g.week != w or g.home_id not in index:
                    continue
                week.append((index[g.home_id], index[g.away_id] if g.away_id in index else -1))
            self.template.append(week)

    def schedule(self, perm: list[int]) -> list[list[tuple[int, int]]]:
        return [[(perm[a], perm[b] if b >= 0 else -1) for a, b in week] for week in self.template]

    def draw(self, rng: random.Random):
        perm = list(range(self.league.n))
        rng.shuffle(perm)
        return perm

    def neighbor(self, perm, rng: random.Random):
        """Swap two teams' places in the schedule."""
        i, j = rng.sample(range(len(perm)), 2)
        new = perm[:]
        new[i], new[j] = new[j], new[i]
        return new


def _cost(league: _League, wins: list[float], t: int, direction: int) -> float:
    """Lower is better. direction 1: push team t up; -1: push it down.

    Primary term is t's position; the rest rewards getting close to the next
    team, so the search can tell "almost passed them" from "nowhere near".
    """
    if direction == 1:
        ahead = [i for i in range(league.n) if i != t and league.better(i, t, wins)]
        return len(ahead) * 1000 + sum(wins[i] - wins[t] + 1 for i in ahead)
    behind = [i for i in range(league.n) if i != t and league.better(t, i, wins)]
    return len(behind) * 1000 + sum(wins[t] - wins[i] + 1 for i in behind)


def _search(league: _League, maker: _Shuffle, t: int, direction: int, target: int,
            rng: random.Random, restarts: int, steps: int) -> tuple[int, list[int]]:
    """Hill-climb schedules to move team t as high (or low) as possible.
    Returns its best position and the schedule (team-to-slot permutation) that gives it."""
    best_rank: int | None = None
    best_state: list[int] | None = None
    for _ in range(restarts):
        state = maker.draw(rng)
        cost = _cost(league, league.wins_for(maker.schedule(state)), t, direction)
        for _ in range(steps):
            candidate = maker.neighbor(state, rng)
            c = _cost(league, league.wins_for(maker.schedule(candidate)), t, direction)
            if c <= cost:
                state, cost = candidate, c
            if cost < 1000:  # nobody left to pass
                break
        rank = league.ranks(league.wins_for(maker.schedule(state)))[t]
        if best_rank is None or (rank < best_rank if direction == 1 else rank > best_rank):
            best_rank, best_state = rank, state
        if best_rank == target:
            break
    assert best_rank is not None and best_state is not None, "restarts must be at least 1"
    return best_rank, best_state


def simulate(scores: dict[int, dict[int, float]], games: list[Game], weeks: list[int],
             simulations: int = 10000, playoff_teams: int = 0,
             seed: int | None = None, search_restarts: int = 6,
             search_steps: int = 2500) -> list[ScheduleOdds]:
    """Odds for every team, ordered by actual standings position."""
    return randomize(scores, games, weeks, simulations, playoff_teams, seed,
                     search_restarts, search_steps).odds


def randomize(scores: dict[int, dict[int, float]], games: list[Game], weeks: list[int],
              simulations: int = 10000, playoff_teams: int = 0,
              seed: int | None = None, search_restarts: int = 6,
              search_steps: int = 2500) -> Randomizer:
    """Odds for every team plus how likely the real standings are.

    scores: {week: {team_id: points}}; games: the real schedule, which every
    random schedule copies the shape of.
    """
    league = _League(scores, weeks)
    n = league.n
    if n < 2 or not league.weeks:
        return Randomizer([], None)
    rng = random.Random(seed)

    maker = _Shuffle(league, games)
    actual = league.ranks(league.wins_for(maker.schedule(list(range(n)))))

    counts = [[0] * n for _ in range(n)]
    seen_best, seen_worst = [n] * n, [-1] * n
    best_perm: list[list[int] | None] = [None] * n  # a schedule giving each team its best spot
    draws = []
    for _ in range(simulations):
        perm = maker.draw(rng)
        rank = league.ranks(league.wins_for(maker.schedule(perm)))
        draws.append(rank)
        for i, r in enumerate(rank):
            counts[i][r] += 1
            if r < seen_best[i]:
                seen_best[i], best_perm[i] = r, perm
            seen_worst[i] = max(seen_worst[i], r)

    best_bound, worst_bound = league.bounds()
    out = []
    for t in range(n):
        if actual[t] < seen_best[t]:
            seen_best[t], best_perm[t] = actual[t], list(range(n))
        best = seen_best[t]
        if best > best_bound[t]:
            found, perm = _search(league, maker, t, 1, best_bound[t], rng,
                                  search_restarts, search_steps)
            if found < best:
                best, best_perm[t] = found, perm
        worst = max(seen_worst[t], actual[t])
        if worst < worst_bound[t]:
            worst = max(worst, _search(league, maker, t, -1, worst_bound[t], rng,
                                       search_restarts, search_steps)[0])
        total = max(simulations, 1)
        dist = [c / total for c in counts[t]]
        out.append(ScheduleOdds(
            team_id=league.ids[t],
            actual_rank=actual[t] + 1,
            best_rank=best + 1,
            best_proven=best == best_bound[t],
            worst_rank=worst + 1,
            worst_proven=worst == worst_bound[t],
            at_or_better=sum(dist[: actual[t] + 1]),
            # Playoff odds = summed probability of finishing in any of the top
            # `playoff_teams` positions (the top 6 in this league), i.e.
            # P(1st) + P(2nd) + ... + P(6th) across the randomized schedules.
            playoff_odds=sum(dist[:playoff_teams]) if playoff_teams else 0.0,
            average_rank=sum((k + 1) * p for k, p in enumerate(dist)),
            distribution=dist,
        ))
    contenders = [t for t, o in enumerate(out) if o.best_rank == 1 and o.actual_rank > 1]
    example = None
    if contenders:
        # Least likely first place; on a tie, the team standing lowest in the real standings.
        t = min(contenders, key=lambda t: (out[t].distribution[0], -out[t].actual_rank))
        perm = best_perm[t]
        assert perm is not None  # every team's best spot comes with the schedule that gives it
        example = _example(league, maker, t, perm, actual[t] + 1, out[t].distribution[0])
    return Randomizer(sorted(out, key=lambda o: o.actual_rank),
                      _fit(counts, draws, actual, league.ids), example)


def _record(wins: float, games: int) -> str:
    losses = games - wins
    ties = round(2 * (wins % 1))  # a tie counts half a win, so a .5 means one tie (two make a whole)
    whole_wins, whole_losses = int(wins - ties / 2), int(losses - ties / 2)
    return f"{whole_wins}-{whole_losses}" + (f"-{ties}" if ties else "")


def _example(league: _League, maker: _Shuffle, t: int, perm: list[int],
             actual_rank: int, share: float) -> ExampleSeason:
    """Team t's season, week by week, in the schedule `perm` that puts it first."""
    schedule = maker.schedule(perm)
    wins = league.wins_for(schedule)
    rank = league.ranks(wins)
    games = [0] * league.n
    weeks = []
    for w, games_this_week in enumerate(schedule):
        opponent = None
        for a, b in games_this_week:
            if b < 0:
                continue
            games[a] += 1
            games[b] += 1
            if t in (a, b):
                opponent = b if a == t else a
        mine = league.scores[w][t] or 0.0
        if opponent is None:
            weeks.append(ExampleWeek(league.weeks[w], None, mine, None, "-"))
            continue
        theirs = league.scores[w][opponent] or 0.0
        r = league.result[w][t][opponent]
        weeks.append(ExampleWeek(league.weeks[w], league.ids[opponent], mine, theirs,
                                 "W" if r == 1 else "T" if r == 0.5 else "L"))
    real_wins = league.wins_for(maker.schedule(list(range(league.n))))
    second = rank.index(1)
    return ExampleSeason(
        team_id=league.ids[t], actual_rank=actual_rank, share=share,
        record=_record(wins[t], games[t]), actual_record=_record(real_wins[t], games[t]),
        runner_up_id=league.ids[second], runner_up_record=_record(wins[second], games[second]),
        weeks=weeks,
    )
