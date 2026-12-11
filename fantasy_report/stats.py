"""The numbers behind the weekly report. Pure functions: no network, no files.

All-play record: each week, a team is compared against every other team's
score, not just its opponent. Over 7 weeks in a 12-team league that's 77
"games". It shows how a team would do with a neutral schedule, so the gap
between actual and all-play results is a measure of schedule luck.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from statistics import mean, stdev

from .espn import Game, Starter, Team

# Columns in the position table, in this order; unusual slots go after these.
POSITION_ORDER = ["QB", "RB", "WR", "TE", "FLEX", "K", "D/ST"]


@dataclass(frozen=True)
class Record:
    wins: int = 0
    losses: int = 0
    ties: int = 0

    @property
    def games(self) -> int:
        return self.wins + self.losses + self.ties

    @property
    def pct(self) -> float:
        return (self.wins + 0.5 * self.ties) / self.games if self.games else 0.0

    def __add__(self, other: Record) -> Record:
        return Record(self.wins + other.wins, self.losses + other.losses, self.ties + other.ties)

    def __str__(self) -> str:
        return f"{self.wins}-{self.losses}" + (f"-{self.ties}" if self.ties else "")


@dataclass(frozen=True)
class TeamSummary:
    team: Team
    actual: Record
    all_play: Record
    expected_wins: float     # wins an average schedule would have produced
    avg_points: float
    points_vs_league: float  # avg_points minus the league's average

    @property
    def luck_pct(self) -> float:
        """Actual win % minus all-play win %. Positive = lucky schedule."""
        return self.actual.pct - self.all_play.pct

    @property
    def luck_wins(self) -> float:
        """Actual wins minus expected wins. Positive = lucky schedule."""
        return self.actual.wins + 0.5 * self.actual.ties - self.expected_wins


def weekly_scores(games: list[Game], weeks: list[int]) -> dict[int, dict[int, float]]:
    """{week: {team_id: points}} for the given weeks (byes included)."""
    scores: dict[int, dict[int, float]] = defaultdict(dict)
    for g in games:
        if g.week not in weeks:
            continue
        scores[g.week][g.home_id] = g.home_points
        if g.away_id is not None:
            scores[g.week][g.away_id] = g.away_points
    return scores


def actual_records(games: list[Game], weeks: list[int]) -> dict[int, Record]:
    records: dict[int, Record] = defaultdict(Record)
    for g in games:
        if g.week not in weeks or g.away_id is None or g.winner == "UNDECIDED":
            continue
        home, away = {
            "HOME": (Record(wins=1), Record(losses=1)),
            "AWAY": (Record(losses=1), Record(wins=1)),
            "TIE": (Record(ties=1), Record(ties=1)),
        }[g.winner]
        records[g.home_id] += home
        records[g.away_id] += away
    return records


def all_play(scores: dict[int, dict[int, float]]) -> tuple[dict[int, Record], dict[int, float]]:
    """All-play records and expected wins, from {week: {team_id: points}}."""
    records: dict[int, Record] = defaultdict(Record)
    expected: dict[int, float] = defaultdict(float)
    for week_scores in scores.values():
        for team_id, points in week_scores.items():
            others = [p for t, p in week_scores.items() if t != team_id]
            week = Record(
                wins=sum(points > p for p in others),
                losses=sum(points < p for p in others),
                ties=sum(points == p for p in others),
            )
            records[team_id] += week
            expected[team_id] += week.pct
    return records, expected


def summarize(teams: dict[int, Team], games: list[Game], weeks: list[int]) -> list[TeamSummary]:
    """One row per team, sorted luckiest first (the order of the weekly table)."""
    scores = weekly_scores(games, weeks)
    actual = actual_records(games, weeks)
    all_play_records, expected = all_play(scores)

    avg = {
        team_id: mean(s[team_id] for s in scores.values() if team_id in s)
        for team_id in teams
        if any(team_id in s for s in scores.values())
    }
    league_avg = mean(avg.values())

    rows = [
        TeamSummary(
            team=teams[team_id],
            actual=actual.get(team_id, Record()),
            all_play=all_play_records[team_id],
            expected_wins=expected[team_id],
            avg_points=avg[team_id],
            points_vs_league=avg[team_id] - league_avg,
        )
        for team_id in avg
    ]
    return sorted(rows, key=lambda r: (-r.luck_wins, r.team.label))


# Flex-type lineup slots and the positions each one accepts.
FLEX_SLOTS = {
    "RB/WR": {"RB", "WR"},
    "WR/TE": {"WR", "TE"},
    "FLEX": {"RB", "WR", "TE"},
    "OP": {"QB", "RB", "WR", "TE"},
}


def assign_positions(starters: list[Starter], slot_counts: dict[str, int]) -> dict[str, float]:
    """Points by position for one lineup, judging the flex by who scored, not where ESPN slotted them.

    Each dedicated slot (QB, RB, WR, TE) gets that position's best starters, and
    the flex is whoever is left over: the worst of the extra players. With two
    RB, two WR and a flex, a lineup that starts three WR counts the lowest-scoring
    WR as the flex, even if the manager put a better WR in the flex slot.
    """
    league_flex = [s for s in FLEX_SLOTS if slot_counts.get(s)]
    flexible = set().union(*(FLEX_SLOTS[s] for s in league_flex)) if league_flex else set()

    totals: dict[str, float] = defaultdict(float)
    pools: dict[str, list[float]] = defaultdict(list)
    used_flex: list[str] = []
    for s in starters:
        if s.slot in FLEX_SLOTS:
            used_flex.append(s.slot)
            pools[s.position].append(s.points)
        elif s.slot == s.position and s.position in flexible:
            pools[s.position].append(s.points)
        else:
            totals[s.slot] += s.points

    leftovers: list[tuple[str, float]] = []
    for position, points in pools.items():
        points.sort(reverse=True)
        keep = slot_counts.get(position, 0)
        totals[position] += sum(points[:keep])
        leftovers += [(position, p) for p in points[keep:]]

    # Most restrictive flex slot first (RB/WR before FLEX before OP), so each
    # leftover lands in a slot that could actually hold it.
    open_slots = sorted(used_flex or ["FLEX"], key=lambda s: len(FLEX_SLOTS[s]))
    for position, score in sorted(leftovers, key=lambda x: x[1]):
        slot = next((s for s in open_slots if position in FLEX_SLOTS[s]), None)
        if slot is not None:
            open_slots.remove(slot)
        totals[slot or "FLEX"] += score
    for slot in league_flex:
        totals.setdefault(slot, 0.0)
    return dict(totals)


def add_lineups(a: dict[str, float], b: dict[str, float]) -> dict[str, float]:
    """Sum two {position: points} dicts (for matchups that span several scoring periods)."""
    return {k: a.get(k, 0.0) + b.get(k, 0.0) for k in a.keys() | b.keys()}


@dataclass(frozen=True)
class PositionTable:
    positions: list[str]
    # team_id -> position -> average starter points per week
    averages: dict[int, dict[str, float]]
    # position -> league average at that position
    league: dict[str, float]

    def vs_league(self, team_id: int, position: str) -> float:
        return self.averages[team_id][position] - self.league[position]

    def rank(self, team_id: int, position: str) -> int:
        """1 = most points at this position."""
        ordered = sorted(self.averages, key=lambda t: -self.averages[t][position])
        return ordered.index(team_id) + 1


def position_table(weekly: dict[int, dict[int, dict[str, float]]]) -> PositionTable:
    """Average starter points by position, from {week: {team_id: {slot: points}}}."""
    seen = {slot for week in weekly.values() for slots in week.values() for slot in slots}
    positions = [p for p in POSITION_ORDER if p in seen] + sorted(seen - set(POSITION_ORDER))

    team_weeks: dict[int, list[dict[str, float]]] = defaultdict(list)
    for week in weekly.values():
        for team_id, slots in week.items():
            team_weeks[team_id].append(slots)

    averages = {
        team_id: {pos: mean(w.get(pos, 0.0) for w in weeks) for pos in positions}
        for team_id, weeks in team_weeks.items()
    }
    league = {pos: mean(a[pos] for a in averages.values()) for pos in positions}
    return PositionTable(positions, averages, league)


def _opponents(games: list[Game], weeks: list[int]) -> dict[int, dict[int, int | None]]:
    """{week: {team_id: opponent id, or None on a bye}} for finished games."""
    opp: dict[int, dict[int, int | None]] = defaultdict(dict)
    for g in games:
        if g.week not in weeks or g.winner == "UNDECIDED":
            continue
        opp[g.week][g.home_id] = g.away_id
        if g.away_id is not None:
            opp[g.week][g.away_id] = g.home_id
    return opp


def schedule_swap(games: list[Game], weeks: list[int]) -> dict[int, dict[int, Record]]:
    """{team: {other: record}}: each team's record had it played the other team's schedule.

    Team A keeps its own weekly scores and faces whoever B faced. When B's
    opponent was A itself, A faces B instead. A's own schedule (the diagonal)
    is its actual record.
    """
    scores = weekly_scores(games, weeks)
    opp = _opponents(games, weeks)
    teams = sorted({t for week in opp.values() for t in week})
    grid: dict[int, dict[int, Record]] = {}
    for a in teams:
        grid[a] = {}
        for b in teams:
            record = Record()
            for week, matchups in opp.items():
                o = matchups.get(b)
                if o is None or a not in scores[week]:
                    continue  # B had a bye (or A didn't play that week)
                if o == a:
                    o = b
                mine, theirs = scores[week][a], scores[week][o]
                record += Record(wins=1) if mine > theirs else Record(losses=1) if mine < theirs else Record(ties=1)
            grid[a][b] = record
    return grid


@dataclass(frozen=True)
class ScheduleStrength:
    team_id: int
    faced: float           # points opponents scored against this team, per game
    opponents_avg: float   # those opponents' season average, per game
    league_avg: float

    @property
    def faced_vs_league(self) -> float:
        """Positive: tougher than average. What actually happened."""
        return self.faced - self.league_avg

    @property
    def opponents_vs_league(self) -> float:
        """Positive: stronger opponents than average, judged by their whole season."""
        return self.opponents_avg - self.league_avg

    @property
    def timing(self) -> float:
        """Faced minus the opponents' usual: positive means opponents had big weeks against this team."""
        return self.faced - self.opponents_avg


def schedule_strength(games: list[Game], weeks: list[int]) -> list[ScheduleStrength]:
    """One row per team, toughest schedule (most points faced) first."""
    scores = weekly_scores(games, weeks)
    opp = _opponents(games, weeks)
    played: dict[int, list[float]] = defaultdict(list)
    for week_scores in scores.values():
        for team_id, points in week_scores.items():
            played[team_id].append(points)
    avg = {t: mean(p) for t, p in played.items()}
    league_avg = mean(p for points in played.values() for p in points)

    faced: dict[int, list[float]] = defaultdict(list)
    quality: dict[int, list[float]] = defaultdict(list)
    for week, matchups in opp.items():
        for team_id, o in matchups.items():
            if o is not None:
                faced[team_id].append(scores[week][o])
                quality[team_id].append(avg[o])
    rows = [ScheduleStrength(t, mean(faced[t]), mean(quality[t]), league_avg) for t in faced]
    return sorted(rows, key=lambda r: -r.faced)


@dataclass(frozen=True)
class Consistency:
    team_id: int
    scores: list[float]   # in week order

    @property
    def average(self) -> float:
        return mean(self.scores)

    @property
    def spread(self) -> float:
        """Standard deviation of weekly scores: how far a typical week lands from the average."""
        return stdev(self.scores) if len(self.scores) > 1 else 0.0

    @property
    def low(self) -> float:
        return min(self.scores)

    @property
    def high(self) -> float:
        return max(self.scores)


def consistency(games: list[Game], weeks: list[int]) -> list[Consistency]:
    """One row per team, steadiest (smallest spread) first."""
    scores = weekly_scores(games, weeks)
    by_team: dict[int, list[float]] = defaultdict(list)
    for week in sorted(scores):
        for team_id, points in scores[week].items():
            by_team[team_id].append(points)
    rows = [Consistency(t, s) for t, s in by_team.items()]
    return sorted(rows, key=lambda r: (r.spread, -r.average))
