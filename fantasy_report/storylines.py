"""Storylines: power rankings, records and extremes, close games, and player stories.

Power score = 50% season all-play win % + 30% all-play win % over the last three
weeks (form) + 20% actual win %. All-play compares a team's score with every
other team's each week, so it measures scoring without schedule luck; the
recent part catches teams heating up or fading; the actual part rewards
results. Rankings are recomputed as of every week, so movement can be shown.

Pure functions: no network, no files.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from statistics import mean

from .espn import Game, RosterSpot

RECENT_WEEKS = 3
WEIGHTS = (0.5, 0.3, 0.2)   # season all-play, recent all-play, actual record
CLOSE_MARGIN = 5.0          # points: a game decided by less is "close"
HOT_MIN_GAMES = 5           # games a player needs before hot/cold is judged


@dataclass(frozen=True)
class PowerRow:
    team_id: int
    rank: int
    previous: int | None        # rank a week earlier (None in the first week)
    score: float
    all_play: float             # season all-play win %
    recent: float               # all-play win % over the last RECENT_WEEKS weeks
    actual: float               # actual win %

    @property
    def move(self) -> int:
        """Places gained since last week (positive = up)."""
        return 0 if self.previous is None else self.previous - self.rank


@dataclass(frozen=True)
class GameNote:
    week: int
    team_id: int
    points: float
    opponent_id: int | None = None
    opponent_points: float | None = None

    @property
    def margin(self) -> float:
        return self.points - (self.opponent_points or 0.0)


@dataclass(frozen=True)
class Records:
    highest: GameNote
    lowest: GameNote
    biggest_win: GameNote | None       # largest margin
    closest: GameNote | None           # smallest margin (the winner's side)
    most_in_loss: GameNote | None
    fewest_in_win: GameNote | None


@dataclass(frozen=True)
class CloseRecord:
    team_id: int
    wins: int
    losses: int


@dataclass(frozen=True)
class PlayerNote:
    name: str
    position: str
    team_id: int
    week: int | None        # for player of the week
    points: float           # that week's points, or recent average for hot/cold
    before: float | None = None  # hot/cold: average before the recent weeks


@dataclass(frozen=True)
class Storylines:
    power: list[PowerRow]                  # current ranking
    history: dict[int, dict[int, int]]     # week -> team -> power rank as of that week
    records: Records | None
    close: list[CloseRecord]               # most close-game wins first
    players_of_week: list[PlayerNote]      # the top starter each week
    hot: list[PlayerNote]
    cold: list[PlayerNote]


def _played(games: list[Game], weeks: list[int]) -> list[Game]:
    return [g for g in games if g.week in weeks and g.away_id is not None and g.winner != "UNDECIDED"]


def _all_play(games: list[Game], weeks: list[int]) -> dict[int, float]:
    """All-play win % per team over the given weeks (ties count half)."""
    wins: dict[int, float] = defaultdict(float)
    played: dict[int, int] = defaultdict(int)
    by_week: dict[int, dict[int, float]] = defaultdict(dict)
    for g in games:
        if g.week in weeks and g.winner != "UNDECIDED":
            by_week[g.week][g.home_id] = g.home_points
            if g.away_id is not None:
                by_week[g.week][g.away_id] = g.away_points
    for scores in by_week.values():
        for t, mine in scores.items():
            for o, theirs in scores.items():
                if o != t:
                    wins[t] += 1.0 if mine > theirs else 0.5 if mine == theirs else 0.0
                    played[t] += 1
    return {t: wins[t] / played[t] for t in played}


def power_rankings(games: list[Game], weeks: list[int]) -> list[PowerRow]:
    """The power ranking as of the last of `weeks`, with each team's rank a week earlier."""
    def scored(upto: list[int]) -> dict[int, tuple[float, float, float, float]]:
        season, recent = _all_play(games, upto), _all_play(games, upto[-RECENT_WEEKS:])
        wins: dict[int, float] = defaultdict(float)
        played: dict[int, int] = defaultdict(int)
        for g in _played(games, upto):
            assert g.away_id is not None  # _played leaves out byes
            sides = ((g.home_id, g.home_points, g.away_points), (g.away_id, g.away_points, g.home_points))
            for t, mine, theirs in sides:
                wins[t] += 1.0 if mine > theirs else 0.5 if mine == theirs else 0.0
                played[t] += 1
        out = {}
        for t in season:
            actual = wins[t] / played[t] if played[t] else 0.0
            score = WEIGHTS[0] * season[t] + WEIGHTS[1] * recent.get(t, season[t]) + WEIGHTS[2] * actual
            out[t] = (score, season[t], recent.get(t, season[t]), actual)
        return out

    def ranks(values: dict[int, tuple]) -> dict[int, int]:
        return {t: k + 1 for k, t in enumerate(sorted(values, key=lambda t: (-values[t][0], t)))}

    weeks = sorted(weeks)
    now = scored(weeks)
    before = ranks(scored(weeks[:-1])) if len(weeks) > 1 else {}
    order = ranks(now)
    return sorted((PowerRow(t, order[t], before.get(t), round(v[0], 4), round(v[1], 4), round(v[2], 4), round(v[3], 4))
                   for t, v in now.items()), key=lambda r: r.rank)


def power_history(games: list[Game], weeks: list[int]) -> dict[int, dict[int, int]]:
    """{week: {team: power rank as of that week}} for every week."""
    weeks = sorted(weeks)
    return {w: {r.team_id: r.rank for r in power_rankings(games, weeks[:k + 1])} for k, w in enumerate(weeks)}


def records(games: list[Game], weeks: list[int]) -> Records | None:
    notes = []
    for g in games:
        if g.week not in weeks or g.winner == "UNDECIDED":
            continue
        notes.append(GameNote(g.week, g.home_id, g.home_points, g.away_id, g.away_points if g.away_id else None))
        if g.away_id is not None:
            notes.append(GameNote(g.week, g.away_id, g.away_points, g.home_id, g.home_points))
    if not notes:
        return None
    games_ = [n for n in notes if n.opponent_id is not None]
    wins = [n for n in games_ if n.points > (n.opponent_points or 0)]
    losses = [n for n in games_ if n.points < (n.opponent_points or 0)]
    return Records(
        highest=max(notes, key=lambda n: n.points), lowest=min(notes, key=lambda n: n.points),
        biggest_win=max(wins, key=lambda n: n.margin, default=None),
        closest=min(wins, key=lambda n: n.margin, default=None),
        most_in_loss=max(losses, key=lambda n: n.points, default=None),
        fewest_in_win=min(wins, key=lambda n: n.points, default=None),
    )


def close_games(games: list[Game], weeks: list[int], margin: float = CLOSE_MARGIN) -> list[CloseRecord]:
    """Each team's record in games decided by less than `margin` points, most wins first."""
    wins: dict[int, int] = defaultdict(int)
    losses: dict[int, int] = defaultdict(int)
    for g in _played(games, weeks):
        if g.home_points == g.away_points or abs(g.home_points - g.away_points) >= margin:
            continue
        assert g.away_id is not None  # _played leaves out byes
        winner, loser = (g.home_id, g.away_id) if g.home_points > g.away_points else (g.away_id, g.home_id)
        wins[winner] += 1
        losses[loser] += 1
    teams = set(wins) | set(losses)
    return sorted((CloseRecord(t, wins[t], losses[t]) for t in teams),
                  key=lambda r: (-(r.wins - r.losses), -r.wins, r.team_id))


def player_stories(weekly: dict[int, dict[int, list[list[RosterSpot]]]], top: int = 3
                   ) -> tuple[list[PlayerNote], list[PlayerNote], list[PlayerNote]]:
    """Player of the week (the top-scoring starter each week), and the hottest and coldest
    rostered players: average over the last RECENT_WEEKS weeks vs. their weeks before."""
    of_week = []
    history: dict[int, list[tuple[int, float]]] = defaultdict(list)   # player -> (week, points) when rostered
    who: dict[int, tuple[str, str, int]] = {}
    for week in sorted(weekly):
        best = None
        for team, periods in weekly[week].items():
            for spots in periods:
                for s in spots:
                    if s.slot == "IR":
                        continue
                    who[s.player_id] = (s.name, s.position, team)
                    if s.projected or s.points:   # a bye or an injury week isn't a cold week
                        history[s.player_id].append((week, s.points))
                    if s.started and (best is None or s.points > best[1].points):
                        best = (team, s)
        if best:
            of_week.append(PlayerNote(best[1].name, best[1].position, best[0], week, best[1].points))
    recent_weeks = set(sorted(weekly)[-RECENT_WEEKS:])
    swings = []
    for pid, games in history.items():
        recent = [p for w, p in games if w in recent_weeks]
        earlier = [p for w, p in games if w not in recent_weeks]
        if len(games) < HOT_MIN_GAMES or len(recent) < 2 or len(earlier) < 2:
            continue
        name, position, team = who[pid]
        swings.append(PlayerNote(name, position, team, None, round(mean(recent), 2), round(mean(earlier), 2)))
    swings.sort(key=lambda n: n.points - (n.before or 0))
    hot = [n for n in reversed(swings) if n.points > (n.before or 0)][:top]
    cold = [n for n in swings if n.points < (n.before or 0)][:top]
    return of_week, hot, cold


def storylines(games: list[Game], weeks: list[int],
               weekly: dict[int, dict[int, list[list[RosterSpot]]]] | None = None) -> Storylines:
    of_week, hot, cold = player_stories(weekly) if weekly else ([], [], [])
    return Storylines(power_rankings(games, weeks), power_history(games, weeks), records(games, weeks),
                      close_games(games, weeks), of_week, hot, cold)
