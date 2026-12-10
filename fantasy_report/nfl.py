"""In-game injuries from ESPN's NFL play-by-play (read-only).

ESPN's fantasy API keeps only each player's current injury status, not when
the injury happened. The NFL game logs do: a play that injures someone ends with
"MIA-D.Achane was injured during the play.", and a later play may note
"** Injury Update: MIA-D.Achane has returned to the game."

Finished games never change, so each one is read once and cached as a small
JSON file in the output folder's .cache directory.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

SITE = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"
REGULAR_SEASON = 2

_NAME = r"([A-Z][A-Za-z'.\- ]*?)"
INJURED = re.compile(r"\b([A-Z]{2,3})-" + _NAME + r" was injured during the play")
RETURNED = re.compile(r"\b([A-Z]{2,3})-" + _NAME + r" has returned to the game")
SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}


@dataclass(frozen=True)
class InGameInjury:
    week: int
    team_ids: tuple[int, ...]  # ESPN ids of the two NFL teams in the game (same ids as fantasy proTeamId)
    name: str                  # as written in the play-by-play, e.g. "D.Achane"
    returned: bool             # came back into the same game


def _letters(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.lower())


def matches(play_name: str, full_name: str) -> bool:
    """Does a play-by-play name like "D.Achane" or "A.St. Brown" refer to this player?"""
    if "." not in play_name:
        return False
    first, last = play_name.split(".", 1)
    words = full_name.split()
    if len(words) < 2:
        return False
    rest = [w for w in words[1:] if _letters(w) not in SUFFIXES]
    return (_letters(words[0]).startswith(_letters(first)) and bool(_letters(first))
            and _letters(" ".join(rest)) == _letters(last))


def parse_game(summary: dict, week: int) -> list[InGameInjury]:
    """Injuries in one game summary, one per player (returned = came back after their last injury)."""
    team_ids = tuple(int(c["team"]["id"]) for comp in summary.get("header", {}).get("competitions", [])
                     for c in comp.get("competitors", []))
    plays = [p.get("text", "") for d in summary.get("drives", {}).get("previous", []) for p in d.get("plays", [])]
    state: dict[str, bool] = {}  # name -> returned since last injury
    for text in plays:
        for m in INJURED.finditer(text):
            state[m.group(2).strip()] = False
        for m in RETURNED.finditer(text):
            name = m.group(2).strip()
            if name in state:
                state[name] = True
    return [InGameInjury(week, team_ids, name, returned) for name, returned in state.items()]


def _get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def week_injuries(season: int, week: int, cache: Path | None = None) -> list[InGameInjury]:
    """Every in-game injury in one regular-season NFL week."""
    board = _get(f"{SITE}/scoreboard?dates={season}&seasontype={REGULAR_SEASON}&week={week}")
    found: list[InGameInjury] = []
    for event in board.get("events", []):
        done = event.get("status", {}).get("type", {}).get("completed", False)
        path = cache / f"{event['id']}.json" if cache else None
        if path and done and path.exists():
            rows = json.loads(path.read_text(encoding="utf-8"))
            found += [InGameInjury(week, tuple(r["team_ids"]), r["name"], r["returned"]) for r in rows]
            continue
        game = parse_game(_get(f"{SITE}/summary?event={event['id']}"), week)
        found += game
        if path and done:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps([{"team_ids": list(i.team_ids), "name": i.name, "returned": i.returned}
                                        for i in game]), encoding="utf-8")
    return found


def season_injuries(season: int, weeks: list[int], cache: Path | None = None) -> list[InGameInjury] | None:
    """In-game injuries for the given NFL weeks, or None if ESPN's NFL site can't be read."""
    try:
        return [i for week in weeks for i in week_injuries(season, week, cache)]
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as err:
        print(f"Note: couldn't read NFL play-by-play for injuries ({err}); skipping them.", flush=True)
        return None
