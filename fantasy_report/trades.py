"""Trade ideas: the few trades in the league that most clearly help both sides.

A player's value is points per game for the rest of the season: the average of
ESPN's rest-of-season projection and what he has actually scored so far (so
neither a stale projection nor a three-week hot streak decides it alone).

A trade is only suggested when all of these hold:

1. Both teams' best lineups get better, by at least `min_gain` points per game.
2. It's fair: each side gives up about as much value over a waiver pickup as it
   gets (within `fairness`). Value over a waiver pickup = a player's value minus
   the best free agent's at his position, so a decent RB isn't treated like a
   star just because RBs score more.
3. Every player in it has played at least `min_games` games, isn't on IR or
   ruled out, and isn't a kicker or defense.
4. Trades are one-for-one or two-for-one. The team that gets one player back is
   judged without filling the roster spot it frees (a waiver pickup it could
   make anyway isn't part of the trade); the team that gets two drops its least
   valuable bench player.

The best trades are those whose smaller side gains most (both must win), and
no team appears in more than one of the trades picked.

Pure functions: no network, no files.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

from .espn import Player
from .suggestions import pick_lineup, rest_of_season

TRADE_POSITIONS = ("QB", "RB", "WR", "TE")
UNAVAILABLE = {"OUT", "INJURY_RESERVE", "SUSPENSION"}


value = rest_of_season  # a player's trade value: rest-of-season points per game


@dataclass(frozen=True)
class Side:
    team_id: int
    gets: list[Player]
    gives: list[Player]
    gain: float                  # points per game added to the best lineup
    by_position: dict[str, float]  # lineup points per game gained (+) or lost (-) at each position
    drop: Player | None = None     # bench player dropped to make room
    open_spot: bool = False        # gave two, got one back: a roster spot to fill


@dataclass(frozen=True)
class Trade:
    a: Side
    b: Side

    @property
    def score(self) -> float:
        return min(self.a.gain, self.b.gain)


def _lineup(roster: list[Player], slot_counts: dict[str, int]) -> tuple[float, dict[str, float]]:
    total, used = pick_lineup(roster, slot_counts, value)
    by_position: dict[str, float] = {}
    for p in roster:
        if p.player_id in used:
            by_position[p.position] = by_position.get(p.position, 0.0) + value(p)
    return total, by_position


def _tradeable(p: Player, min_games: int) -> bool:
    return (p.position in TRADE_POSITIONS and p.slot != "IR" and p.injury not in UNAVAILABLE
            and p.games >= min_games)


def suggest_trades(rosters: dict[int, list[Player]], free_agents: list[Player],
                   slot_counts: dict[str, int], count: int = 3, min_gain: float = 1.0,
                   fairness: float = 0.15, min_games: int = 3, team: int | None = None) -> list[Trade]:
    """The `count` best trades in the league, best first (maybe fewer, or none). With `team`, only
    trades that team is in, each with a different partner; it is always side `a`."""
    available = [p for p in free_agents if p.injury not in UNAVAILABLE and p.position in
                 (*TRADE_POSITIONS, "K", "D/ST")]
    replacement = {pos: max((value(p) for p in available if p.position == pos), default=0.0)
                   for pos in TRADE_POSITIONS}

    def over_replacement(players: list[Player]) -> float:
        return sum(max(0.0, value(p) - replacement[p.position]) for p in players)

    base = {t: _lineup(r, slot_counts) for t, r in rosters.items()}
    # Players worth more than a waiver pickup; anyone else isn't worth a trade.
    pieces = {t: [p for p in r if _tradeable(p, min_games) and value(p) > replacement[p.position]]
              for t, r in rosters.items()}

    def side(team: int, gives: list[Player], gets: list[Player]) -> Side | None:
        gone = {p.player_id for p in gives}
        roster = [p for p in rosters[team] if p.player_id not in gone] + gets
        drop = None
        total, by_position = _lineup(roster, slot_counts)
        gain = total - base[team][0]
        if gain < min_gain:
            return None
        if len(gets) > len(gives):  # one roster spot too many: drop the least valuable bench player
            _, used = pick_lineup(roster, slot_counts, value)
            bench = [p for p in roster if p.player_id not in used and p not in gets and p.slot != "IR"]
            drop = min(bench, key=value, default=None)
        diff = {pos: round(by_position.get(pos, 0.0) - base[team][1].get(pos, 0.0), 2)
                for pos in set(by_position) | set(base[team][1])}
        return Side(team, gets, gives, round(gain, 2), {k: v for k, v in diff.items() if abs(v) >= 0.05},
                    drop, len(gets) < len(gives))

    def packages(players: list[Player]) -> list[list[Player]]:
        return [[p] for p in players] + [list(c) for c in combinations(players, 2)]

    found: list[Trade] = []
    pairs: list[tuple[int, int]] = list(combinations(sorted(rosters), 2))
    if team is not None:
        pairs = [(team, other) for other in sorted(rosters) if other != team]
    for a, b in pairs:
        for give_a in packages(pieces[a]):
            for give_b in packages(pieces[b]):
                if len(give_a) + len(give_b) > 3:
                    continue
                va, vb = over_replacement(give_a), over_replacement(give_b)
                if abs(va - vb) > fairness * max(va, vb):
                    continue
                side_a = side(a, give_a, give_b)
                if side_a is None:
                    continue
                side_b = side(b, give_b, give_a)
                if side_b is None:
                    continue
                found.append(Trade(side_a, side_b))

    found.sort(key=lambda t: (-t.score, -(t.a.gain + t.b.gain)))
    picked: list[Trade] = []
    teams: set[int] = set()
    for trade in found:
        if trade.a.team_id in teams or trade.b.team_id in teams:
            continue
        picked.append(trade)
        teams |= {trade.b.team_id} if team is not None else {trade.a.team_id, trade.b.team_id}
        if len(picked) == count:
            break
    return picked


def reason(side: Side, label: str) -> str:
    """e.g. 'Ann: WR +4.1, RB -2.0 per game, +2.1 overall'."""
    parts = [f"{pos} {v:+.1f}" for pos, v in sorted(side.by_position.items(), key=lambda kv: -kv[1])]
    return f"{label}: {', '.join(parts)} per game, {side.gain:+.1f} overall"
