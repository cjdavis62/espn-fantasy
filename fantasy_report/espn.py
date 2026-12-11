"""Read-only access to ESPN's fantasy football API.

Turns ESPN's raw JSON into the small data types in this module. Nothing here
writes to the league (no lineup, waiver or trade calls).
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .config import Config

GAME_API = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl"
API = GAME_API + "/seasons/{season}/segments/0/leagues/{league}"

# ESPN lineup slot ids -> labels. Bench, IR and anything unknown are not starters.
SLOT_LABELS = {
    0: "QB", 1: "TQB", 2: "RB", 3: "RB/WR", 4: "WR", 5: "WR/TE", 6: "TE",
    7: "OP", 8: "DT", 9: "DE", 10: "LB", 11: "DL", 12: "CB", 13: "S",
    14: "DB", 15: "DP", 16: "D/ST", 17: "K", 18: "P", 19: "HC", 23: "FLEX",
}
BENCH_SLOT, IR_SLOT = 20, 21
NON_STARTER_SLOTS = {BENCH_SLOT, IR_SLOT}

# ESPN defaultPositionId -> the player's own position (what they are, not where they're slotted).
POSITIONS = {1: "QB", 2: "RB", 3: "WR", 4: "TE", 5: "K", 16: "D/ST"}
# The player's own position -> the ESPN lineup slot id that filters the player list to it.
POSITION_SLOTS = {"QB": 0, "RB": 2, "WR": 4, "TE": 6, "K": 17, "D/ST": 16}

# In player stat entries: statSourceId 0 = actual, 1 = projected;
# statSplitTypeId 0 = season total, 1 = one scoring period (week).
ACTUAL_SOURCE, PROJECTED_SOURCE = 0, 1
SEASON_SPLIT, WEEK_SPLIT = 0, 1

# ESPN's read API answers plain scripts inconsistently, so requests look like a browser's.
USER_AGENT = "Mozilla/5.0"
# Waits before each retry of a request that failed for a temporary reason (seconds).
RETRY_WAITS = (1.0, 3.0)
RETRY_STATUSES = {429, 500, 502, 503, 504}


class EspnError(Exception):
    """ESPN refused the request or returned something unusable."""


@dataclass(frozen=True)
class Team:
    team_id: int
    name: str       # the team name set in ESPN
    owner: str      # owner's ESPN display name
    label: str      # short name used on charts (nickname or first name)
    owner_name: str = ""  # owner's first and last name, when ESPN shares it

    def is_managed_by(self, manager: str) -> bool:
        """Does `manager` (an ESPN display name or first and last name, any case) own this team?"""
        wanted = manager.strip().lower()
        return bool(wanted) and wanted in {self.owner.lower(), self.owner_name.lower()}


@dataclass(frozen=True)
class Game:
    """One head-to-head result. away_id is None for a bye."""
    week: int
    home_id: int
    home_points: float
    away_id: int | None
    away_points: float
    winner: str     # "HOME", "AWAY", "TIE" or "UNDECIDED"


@dataclass(frozen=True)
class Starter:
    """One player in a starting lineup slot for one scoring period."""
    name: str
    slot: str       # lineup slot label: "WR", "FLEX", ...
    position: str   # the player's own position: "WR", "RB", ...
    points: float


@dataclass(frozen=True)
class Player:
    """A rostered player or a free agent, with numbers for the current week."""
    player_id: int
    name: str
    position: str
    slot: str | None         # lineup slot on a fantasy team; None for free agents
    projected: float | None  # projected points this scoring period
    average: float | None    # actual points per game this season
    percent_owned: float
    injury: str
    ros_average: float | None = None  # ESPN's rest-of-season projection, points per game
    games: int = 0                    # games played this season


@dataclass(frozen=True)
class RosterSpot:
    """One rostered player in one past scoring period: where they were slotted and what they did."""
    player_id: int
    name: str
    position: str          # the player's own position
    slot: str              # lineup slot label, "BENCH" or "IR"
    points: float          # actual points that period (0 if none)
    projected: float       # ESPN's projection for that period (0 if none, e.g. a bye)
    pro_team_id: int = 0   # the player's NFL team (ESPN team id)

    @property
    def started(self) -> bool:
        return self.slot not in ("BENCH", "IR")


@dataclass(frozen=True)
class WeekScore:
    """What one player scored in one past scoring period."""
    player_id: int
    name: str
    position: str
    points: float


@dataclass(frozen=True)
class Season:
    league_name: str
    teams: dict[int, Team]
    games: list[Game]
    regular_season_weeks: int
    # matchup week -> the ESPN scoring periods it covers (usually just [week])
    scoring_periods: dict[int, list[int]]
    # starting lineup slot label -> how many ({"QB": 1, "RB": 2, "WR": 2, "FLEX": 1, ...})
    lineup_slots: dict[str, int] = field(default_factory=dict)
    playoff_teams: int = 0
    # how standings ties are broken, e.g. "TOTAL_POINTS_SCORED" or "H2H_RECORD"
    seeding_rule: str = "TOTAL_POINTS_SCORED"
    current_period: int = 0  # ESPN's current scoring period (NFL week)
    final_period: int = 0    # the season's last scoring period, playoffs included
    trade_deadline: int = 0  # the league's trade deadline, ms since 1970 (0: none set)

    def trade_note(self, now: float | None = None) -> str:
        """Why no trades should be suggested ("" if trading is still open)."""
        now_ms = (time.time() if now is None else now) * 1000
        if self.trade_deadline and now_ms > self.trade_deadline:
            day = time.strftime("%b %d", time.localtime(self.trade_deadline / 1000)).replace(" 0", " ")
            return f"The league's trade deadline ({day}) has passed."
        return ""

    @property
    def periods_left(self) -> int:
        """Scoring periods left in the fantasy season, counting the current one (at least 1)."""
        return max(1, self.final_period - self.current_period + 1)

    def completed_weeks(self) -> list[int]:
        """Regular-season weeks in which every game has a final result."""
        by_week = defaultdict(list)
        for g in self.games:
            by_week[g.week].append(g)
        return sorted(
            week for week, games in by_week.items()
            if week <= self.regular_season_weeks
            and all(g.winner != "UNDECIDED" for g in games)
        )


def current_season(timeout: int = 30) -> int:
    """The current fantasy football season, from ESPN (no league or login needed)."""
    req = urllib.request.Request(GAME_API, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(json.loads(resp.read().decode("utf-8"))["currentSeasonId"])
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError, TypeError) as err:
        raise EspnError(f"Couldn't read the current season from ESPN ({err}); set season in league.toml.") from err


class EspnClient:
    """Reads one league. With a cache folder, finished scoring periods are read from ESPN only once."""

    def __init__(self, config: Config, timeout: int = 30, cache: Path | None = None, sleep=time.sleep):
        self.base = API.format(season=config.season, league=config.league_id)
        self.season_year = config.season
        self.cookie = "; ".join(f"{k}={v}" for k, v in config.cookies().items())
        self.nicknames = config.nicknames
        self.timeout = timeout
        self.cache = cache / f"{config.league_id}-{config.season}" if cache else None
        self.sleep = sleep

    def get(self, query: str, extra_headers: dict[str, str] | None = None) -> dict:
        """One read request, retried if ESPN is busy or briefly unreachable."""
        headers = {"User-Agent": USER_AGENT, **(extra_headers or {})}
        if self.cookie:
            headers["Cookie"] = self.cookie
        req = urllib.request.Request(f"{self.base}?{query}", headers=headers)
        for wait in (*RETRY_WAITS, None):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as err:
                err.close()
                if err.code in RETRY_STATUSES and wait is not None:
                    self.sleep(wait)
                    continue
                hint = (" The league is private and the cookies are missing or expired:"
                        " log in to ESPN and update them.") if err.code in (401, 403) else ""
                raise EspnError(f"ESPN returned HTTP {err.code}.{hint}") from err
            except (urllib.error.URLError, TimeoutError) as err:
                if wait is not None:
                    self.sleep(wait)
                    continue
                raise EspnError(f"Could not reach ESPN: {getattr(err, 'reason', err)}") from err
        raise AssertionError("unreachable")  # pragma: no cover

    def season(self) -> Season:
        """Teams, owners, settings and every scheduled game, in one request."""
        return parse_season(self.get("view=mTeam&view=mMatchup&view=mSettings"), self.nicknames)

    def starters(self, week: int, period: int) -> dict[int, list[Starter]]:
        """Each team's starting lineup in one scoring period of a matchup week."""
        return to_starters(self.lineups(week, period))

    def lineups(self, week: int, period: int, final: bool = False) -> dict[int, list[RosterSpot]]:
        """Each team's whole roster in one scoring period: starters, bench and IR,
        with actual and projected points. A `final` period (finished, and not the
        current one) is cached when the client has a cache folder."""
        path = self.cache / f"lineups-w{week}-p{period}.json" if self.cache and final else None
        if path and path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            return {int(team): [RosterSpot(**s) for s in spots] for team, spots in saved.items()}
        lineups = parse_lineups(self.get(f"view=mBoxscore&scoringPeriodId={period}"), week, period)
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({t: [asdict(s) for s in spots] for t, spots in lineups.items()}),
                            encoding="utf-8")
        return lineups

    def rosters(self, period: int) -> dict[int, list[Player]]:
        """Every team's current roster, with this period's projections."""
        data = self.get(f"view=mRoster&scoringPeriodId={period}")
        return {
            t["id"]: [_player(e["playerPoolEntry"]["player"], period, self.season_year,
                              e.get("lineupSlotId"), e["playerPoolEntry"])
                      for e in t.get("roster", {}).get("entries", [])]
            for t in data.get("teams", [])
        }

    def free_agent_entries(self, period: int, limit: int = 300) -> list[dict]:
        """ESPN's raw entries for the most-owned free agents and waiver players."""
        fantasy_filter = {"players": {
            "filterStatus": {"value": ["FREEAGENT", "WAIVERS"]},
            "limit": limit,
            "sortPercOwned": {"sortPriority": 1, "sortAsc": False},
        }}
        data = self.get(f"view=kona_player_info&scoringPeriodId={period}",
                        {"X-Fantasy-Filter": json.dumps(fantasy_filter)})
        return data.get("players", [])

    def free_agents(self, period: int, limit: int = 300) -> list[Player]:
        """The most-owned free agents and waiver players, with this period's projections."""
        return [_player(e.get("player", e), period, self.season_year, None, e)
                for e in self.free_agent_entries(period, limit)]

    def top_scorers(self, period: int, position: str, limit: int = 60) -> list[WeekScore]:
        """The highest scorers at one position in a past scoring period, rostered or not."""
        slot_id = POSITION_SLOTS.get(position)
        if slot_id is None:
            return []
        fantasy_filter = {"players": {
            "filterSlotIds": {"value": [slot_id]},
            "limit": limit,
            "sortAppliedStatTotalForScoringPeriodId": {"sortAsc": False, "sortPriority": 1, "value": period},
        }}
        data = self.get(f"view=kona_player_info&scoringPeriodId={period}",
                        {"X-Fantasy-Filter": json.dumps(fantasy_filter)})
        return parse_top_scorers(data, period)


def parse_top_scorers(data: dict, period: int) -> list[WeekScore]:
    """Players and their actual points in one period from a kona_player_info response, best first."""
    out = []
    for e in data.get("players", []):
        player = e.get("player", e)
        points = week_points(player, period, ACTUAL_SOURCE)
        if points is not None:
            out.append(WeekScore(player.get("id", 0), player.get("fullName", ""),
                                 POSITIONS.get(player.get("defaultPositionId"), "?"), points))
    return sorted(out, key=lambda s: -s.points)


def parse_lineups(data: dict, week: int, period: int) -> dict[int, list[RosterSpot]]:
    """Whole rosters (starters, bench, IR) from an mBoxscore response, keyed by team id."""
    lineups: dict[int, list[RosterSpot]] = defaultdict(list)
    for matchup in data.get("schedule", []):
        if matchup.get("matchupPeriodId") != week:
            continue
        for side in ("home", "away"):
            team = matchup.get(side) or {}
            roster = team.get("rosterForCurrentScoringPeriod", {})
            for entry in roster.get("entries", []):
                slot_id = entry.get("lineupSlotId")
                if slot_id == BENCH_SLOT:
                    slot = "BENCH"
                elif slot_id == IR_SLOT:
                    slot = "IR"
                elif slot_id in SLOT_LABELS:
                    slot = SLOT_LABELS[slot_id]
                else:
                    continue
                player = entry["playerPoolEntry"]["player"]
                lineups[team["teamId"]].append(RosterSpot(
                    player_id=player.get("id", 0),
                    name=player.get("fullName", ""),
                    position=POSITIONS.get(player.get("defaultPositionId"), slot),
                    slot=slot,
                    points=week_points(player, period, ACTUAL_SOURCE) or 0.0,
                    projected=week_points(player, period, PROJECTED_SOURCE) or 0.0,
                    pro_team_id=player.get("proTeamId", 0),
                ))
    return dict(lineups)


def to_starters(lineups: dict[int, list[RosterSpot]]) -> dict[int, list[Starter]]:
    """Just the starting lineups."""
    return {team_id: [Starter(s.name, s.slot, s.position, s.points) for s in spots if s.started]
            for team_id, spots in lineups.items()}


def parse_starters(data: dict, week: int, period: int) -> dict[int, list[Starter]]:
    """Starting lineups from an mBoxscore response, keyed by team id."""
    return to_starters(parse_lineups(data, week, period))


def parse_season(data: dict, nicknames: dict[str, str] | None = None) -> Season:
    """Build a Season from ESPN's mTeam + mMatchup + mSettings response."""
    settings = data.get("settings", {})
    schedule = settings.get("scheduleSettings", {})
    slot_counts = settings.get("rosterSettings", {}).get("lineupSlotCounts", {})
    return Season(
        league_name=settings.get("name", "Fantasy league"),
        teams=_teams(data, nicknames or {}),
        games=[_game(m) for m in data.get("schedule", []) if "home" in m],
        regular_season_weeks=schedule.get("matchupPeriodCount", 99),
        scoring_periods={
            int(week): periods
            for week, periods in schedule.get("matchupPeriods", {}).items()
        },
        lineup_slots={
            SLOT_LABELS[int(slot_id)]: count
            for slot_id, count in slot_counts.items()
            if count and int(slot_id) in SLOT_LABELS
        },
        playoff_teams=schedule.get("playoffTeamCount", 0),
        seeding_rule=schedule.get("playoffSeedingRule", "TOTAL_POINTS_SCORED"),
        current_period=data.get("scoringPeriodId", 0),
        trade_deadline=int(settings.get("tradeSettings", {}).get("deadlineDate") or 0),
        final_period=(data.get("status", {}).get("finalScoringPeriod")
                      or max((p for periods in schedule.get("matchupPeriods", {}).values() for p in periods),
                             default=data.get("scoringPeriodId", 0))),
    )


def _teams(data: dict, nicknames: dict[str, str]) -> dict[int, Team]:
    """Teams keyed by id. Labels are nicknames, else owner first names
    (with a last initial added when two owners share a first name)."""
    members = {m["id"]: m for m in data.get("members", [])}
    owners = {t["id"]: members.get((t.get("owners") or [None])[0], {}) for t in data.get("teams", [])}
    first_names = [o.get("firstName") for o in owners.values()]

    teams = {}
    for t in data.get("teams", []):
        owner = owners[t["id"]]
        display, first = owner.get("displayName", ""), owner.get("firstName", "")
        if first and first_names.count(first) > 1 and owner.get("lastName"):
            first = f"{first} {owner['lastName'][0]}."
        label = nicknames.get(display) or first or display or f"Team {t['id']}"
        full = f"{owner.get('firstName', '')} {owner.get('lastName', '')}".strip()
        teams[t["id"]] = Team(t["id"], team_name(t), display, label, full)
    return teams


def _game(m: dict) -> Game:
    away = m.get("away")
    return Game(
        week=m["matchupPeriodId"],
        home_id=m["home"]["teamId"],
        home_points=m["home"].get("totalPoints", 0.0),
        away_id=away["teamId"] if away else None,
        away_points=away.get("totalPoints", 0.0) if away else 0.0,
        winner=m.get("winner", "UNDECIDED"),
    )


def team_name(team: dict) -> str:
    """ESPN stores the team name under different keys depending on the view."""
    if team.get("name"):
        return team["name"]
    return f"{team.get('location', '')} {team.get('nickname', '')}".strip() or f"Team {team['id']}"


def week_points(player: dict, period: int, source: int) -> float | None:
    """Actual or projected points for one scoring period, or None if ESPN has none."""
    for s in player.get("stats", []):
        if (s.get("statSourceId") == source
                and s.get("statSplitTypeId") == WEEK_SPLIT
                and s.get("scoringPeriodId") == period):
            return s.get("appliedTotal", 0.0)
    return None


def _season_average(player: dict, season: int) -> float | None:
    """Actual points per game so far this season."""
    for s in player.get("stats", []):
        if (s.get("statSourceId") == ACTUAL_SOURCE and s.get("statSplitTypeId") == SEASON_SPLIT
                and s.get("seasonId", season) == season and s.get("appliedAverage") is not None):
            return s["appliedAverage"]
    return None


def _season_stats(player: dict, season: int) -> tuple[float | None, int]:
    """ESPN's rest-of-season projection (points per game) and games played so far."""
    ros, games = None, 0
    for s in player.get("stats", []):
        if s.get("seasonId", season) != season or s.get("statSplitTypeId") != SEASON_SPLIT:
            continue
        if s.get("statSourceId") == PROJECTED_SOURCE:
            ros = s.get("appliedAverage")
        elif s.get("statSourceId") == ACTUAL_SOURCE and s.get("appliedAverage"):
            games = round(s.get("appliedTotal", 0.0) / s["appliedAverage"])
    return ros, games


def slot_label(slot_id: int | None) -> str | None:
    """ESPN lineup slot id -> "QB", "FLEX", "BENCH", "IR", "?" for unknown ids, or None for no slot."""
    if slot_id is None:
        return None
    if slot_id == BENCH_SLOT:
        return "BENCH"
    if slot_id == IR_SLOT:
        return "IR"
    return SLOT_LABELS.get(slot_id, "?")


def percent_owned(entry: dict | None, player: dict) -> float:
    """ESPN ownership, which sits on the entry or the player depending on the response."""
    ownership = (entry or {}).get("ownership") or player.get("ownership") or {}
    return round(ownership.get("percentOwned", 0.0), 1)


def _player(player: dict, period: int, season: int, slot_id: int | None,
            entry: dict | None = None) -> Player:
    slot = slot_label(slot_id)
    ros, games = _season_stats(player, season)
    return Player(
        player_id=player.get("id", 0),
        name=player.get("fullName", ""),
        position=POSITIONS.get(player.get("defaultPositionId", 0), "?"),
        slot=slot,
        projected=week_points(player, period, PROJECTED_SOURCE),
        average=_season_average(player, season),
        percent_owned=percent_owned(entry, player),
        injury=player.get("injuryStatus") or "",
        ros_average=ros,
        games=games,
    )
