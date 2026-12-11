"""A small made-up ESPN league, shaped like ESPN's real JSON, for tests.

Nothing here comes from a real league: names, teams and scores are invented.
Four teams play three finished weeks plus one unplayed week. Each team starts
QB, RB, WR, TE, FLEX, K and D/ST, with three or four players on the bench.
"""
from __future__ import annotations

import io
import json
import random
import urllib.error

from fantasy_report.config import Config
from fantasy_report.espn import parse_lineups, parse_season

SEASON = 2026
LEAGUE_ID = 123456
WEEKS = [1, 2, 3]
POSITION_IDS = {"QB": 1, "RB": 2, "WR": 3, "TE": 4, "K": 5, "D/ST": 16}
SLOT_IDS = {"QB": 0, "RB": 2, "WR": 4, "TE": 6, "FLEX": 23, "K": 17, "D/ST": 16, "BENCH": 20, "IR": 21}
# lineup slot ids -> how many: QB, RB, WR, TE, FLEX, D/ST, K, bench, IR
LINEUP_SLOT_COUNTS = {"0": 1, "2": 1, "4": 1, "6": 1, "23": 1, "16": 1, "17": 1, "20": 4, "21": 1, "1": 0}

FIRST = ["Alex", "Blake", "Casey", "Drew"]
LAST = ["Adams", "Baker", "Carter", "Dixon", "Ellis", "Foster", "Grant", "Hayes", "Irwin", "Jensen",
        "Keller", "Lowe", "Mason", "Nolan", "Owens", "Price", "Quinn", "Reyes", "Stone", "Tate",
        "Upton", "Vance", "Walsh", "Young", "Zane", "Abbott", "Burke", "Crane", "Doyle", "Ewing",
        "Frost", "Gibbs", "Hale", "Ivers", "Joyce", "Knox", "Lamb", "Moss", "Nash", "Oakes"]

# Each team's roster: (position, lineup slot). Team 4 has no bench QB, so a hurt QB
# there needs a free agent; team 1 has a WR on IR.
ROSTER = [("QB", "QB"), ("RB", "RB"), ("WR", "WR"), ("TE", "TE"), ("RB", "FLEX"), ("K", "K"),
          ("D/ST", "D/ST"), ("RB", "BENCH"), ("WR", "BENCH"), ("QB", "BENCH")]


def _stat(source: int, split: int, period: int, total: float, average: float | None = None) -> dict:
    stat = {"statSourceId": source, "statSplitTypeId": split, "scoringPeriodId": period,
            "seasonId": SEASON, "appliedTotal": total}
    if average is not None:
        stat["appliedAverage"] = average
    return stat


def player(pid: int, name: str, position: str, points: dict[int, float], pro_team: int = 1,
           owned: float = 50.0, injury: str = "ACTIVE", ros: float | None = None,
           current: int = 4) -> dict:
    """One player as ESPN sends it, with actual and projected points for each week."""
    stats = []
    for period, pts in points.items():
        stats.append(_stat(0, 1, period, pts))
        stats.append(_stat(1, 1, period, round(pts * 0.8 + 2, 1)))
    stats.append(_stat(1, 1, current, round(sum(points.values()) / max(len(points), 1), 1)))
    if points:
        total = sum(points.values())
        stats.append(_stat(0, 0, 0, total, total / len(points)))
    stats.append(_stat(1, 0, 0, 0.0, ros if ros is not None else round(sum(points.values()) / max(len(points), 1), 1)))
    return {"id": pid, "fullName": name, "defaultPositionId": POSITION_IDS[position],
            "proTeamId": pro_team, "injuryStatus": injury, "stats": stats,
            "ownership": {"percentOwned": owned}}


def build_league(seed: int = 3) -> dict:
    """Everything the fake ESPN server can answer, keyed by what each view needs."""
    rng = random.Random(seed)
    members, teams, rosters = [], [], {}
    pid = 100
    for t in range(1, 5):
        members.append({"id": f"m{t}", "displayName": f"user{t}", "firstName": FIRST[t - 1], "lastName": "Example"})
        entries = []
        roster = ROSTER if t != 4 else ROSTER[:-1] + [("WR", "BENCH")]
        for k, (pos, slot) in enumerate(roster):
            pid += 1
            pts = {w: round(rng.uniform(0, 25), 1) for w in WEEKS}
            name = f"{FIRST[(pid + k) % 4]} {LAST[(pid - 101) % len(LAST)]}"
            entries.append({"lineupSlotId": SLOT_IDS[slot],
                            "playerPoolEntry": {"player": player(pid, name, pos, pts, pro_team=pid % 30 + 1,
                                                                 owned=round(rng.uniform(1, 99), 1))}})
        if t == 1:  # an injured WR on IR, and a kicker with no games yet
            pid += 1
            entries.append({"lineupSlotId": SLOT_IDS["IR"],
                            "playerPoolEntry": {"player": player(pid, "Ira Reserve", "WR", {1: 30.0},
                                                                 injury="INJURY_RESERVE")}})
        rosters[t] = entries
        teams.append({"id": t, "location": "Team", "nickname": FIRST[t - 1], "abbrev": f"T{t}",
                      "owners": [f"m{t}"], "playoffSeed": t,
                      "record": {"overall": {"wins": 3 - t % 3, "losses": t % 3, "ties": 0,
                                             "pointsFor": 300.0 + t, "pointsAgainst": 290.0}},
                      "roster": {"entries": entries}})

    def starters_points(t: int, week: int) -> float:
        return round(sum(e["playerPoolEntry"]["player"]["stats"][2 * (week - 1)]["appliedTotal"]
                         for e in rosters[t] if e["lineupSlotId"] not in (20, 21)), 1)

    pairings = {1: [(1, 2), (3, 4)], 2: [(1, 3), (2, 4)], 3: [(1, 4), (2, 3)], 4: [(1, 2), (3, 4)]}
    schedule = []
    for week, games in pairings.items():
        for home, away in games:
            if week in WEEKS:
                hp, ap = starters_points(home, week), starters_points(away, week)
                winner = "HOME" if hp > ap else "AWAY" if ap > hp else "TIE"
            else:
                hp = ap = 0.0
                winner = "UNDECIDED"
            schedule.append({"matchupPeriodId": week, "winner": winner,
                             "home": {"teamId": home, "totalPoints": hp, "totalProjectedPointsLive": hp + 1,
                                      "rosterForCurrentScoringPeriod": {"entries": rosters[home]}},
                             "away": {"teamId": away, "totalPoints": ap, "totalProjectedPointsLive": ap + 1,
                                      "rosterForCurrentScoringPeriod": {"entries": rosters[away]}}})

    free_agents = []
    for k, pos in enumerate(["QB", "RB", "WR", "TE", "K", "D/ST", "QB", "RB"]):
        pid += 1
        pts = {w: round(rng.uniform(5, 30), 1) for w in WEEKS}
        entry = {"player": player(pid, f"Free {LAST[k + 20]}", pos, pts, owned=round(rng.uniform(1, 40), 1),
                                  ros=30.0 if k == 1 else None)}
        if k % 2:
            entry["ownership"] = entry["player"].pop("ownership")  # ownership can sit on the entry instead
        free_agents.append(entry)

    return {
        "seasonId": SEASON,
        "scoringPeriodId": 4,
        "settings": {
            "name": "Example League", "size": 4,
            "scheduleSettings": {"matchupPeriodCount": 4, "playoffTeamCount": 2,
                                 "playoffSeedingRule": "TOTAL_POINTS_SCORED",
                                 "matchupPeriods": {str(w): [w] for w in range(1, 5)}},
            "rosterSettings": {"lineupSlotCounts": LINEUP_SLOT_COUNTS},
            "scoringSettings": {"scoringItems": [{"statId": 3, "points": 0.04}, {"statId": 4, "points": 4},
                                                 {"statId": 99, "points": 0}]},
        },
        "members": members,
        "teams": teams,
        "schedule": schedule,
        "players": free_agents,
    }


LEAGUE = build_league()


def config(tmp, **kwargs) -> Config:
    """A Config for the fake league, writing into the folder `tmp`."""
    from pathlib import Path
    tmp = Path(tmp)
    defaults = dict(league_id=LEAGUE_ID, season=SEASON, cookie_file=tmp / "ids.txt", output_dir=tmp / "out")
    defaults.update(kwargs)
    return Config(**defaults)


class FakeClient:
    """Stands in for EspnClient: answers from LEAGUE instead of the network."""

    def __init__(self, config: Config | None = None, league: dict | None = None):
        self.league = league or LEAGUE
        self.season_year = SEASON
        self.nicknames = config.nicknames if config else {}
        self.calls: list[tuple] = []

    def __call__(self, config: Config, **kwargs) -> FakeClient:
        """Patch EspnClient with this instance: 'constructing' it picks up the config's nicknames."""
        self.nicknames = config.nicknames
        self.options = kwargs
        return self

    def season(self):
        return parse_season(self.league, self.nicknames)

    def lineups(self, week: int, period: int, final: bool = False):
        self.calls.append(("lineups", week, period, final))
        return parse_lineups(self.league, week, period)

    def top_scorers(self, period: int, position: str):
        from fantasy_report.espn import parse_top_scorers
        self.calls.append(("top_scorers", period, position))
        return parse_top_scorers(self.league, period)

    def rosters(self, period: int):
        from fantasy_report.espn import _player
        return {t["id"]: [_player(e["playerPoolEntry"]["player"], period, SEASON, e["lineupSlotId"])
                          for e in t["roster"]["entries"]] for t in self.league["teams"]}

    def free_agents(self, period: int):
        from fantasy_report.espn import _player
        return [_player(e["player"], period, SEASON, None, e) for e in self.league["players"]]


class FakeResponse(io.BytesIO):
    """What urllib.request.urlopen returns, usable as a context manager."""

    def __init__(self, data):
        super().__init__(json.dumps(data).encode("utf-8"))


def fake_urlopen(routes: dict):
    """An urlopen replacement: the first route whose key is in the URL answers.

    A route's value is the JSON to return, or an exception to raise."""
    seen = []

    def urlopen(req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else req
        seen.append(req)
        for key, value in routes.items():
            if key in url:
                if isinstance(value, BaseException):
                    raise value
                return FakeResponse(value)
        raise urllib.error.URLError(f"no route for {url}")

    urlopen.seen = seen
    return urlopen
