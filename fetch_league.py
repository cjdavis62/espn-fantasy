#!/usr/bin/env python3
"""Read-only pull of your ESPN fantasy football league.

Reads the league ID and season from league.toml and the login cookies
(espn_s2 and SWID) from ids.txt or the ESPN_S2 / ESPN_SWID environment variables,
then saves the raw league
JSON to ./out/, and prints a short standings summary. Makes no changes to
the league (no lineup, waiver, or trade calls).

Usage:  python fetch_league.py
"""
import datetime
import json
import pathlib
import sys
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fantasy_report.config import ConfigError, load_config  # noqa: E402

try:
    CONFIG = load_config(HERE / "league.toml")
except ConfigError as err:
    sys.exit(str(err))
LEAGUE_ID = CONFIG.league_id
SEASON = CONFIG.season
BASE = (
    f"https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl"
    f"/seasons/{SEASON}/segments/0/leagues/{LEAGUE_ID}"
)
VIEWS = "&".join(
    f"view={v}"
    for v in ("mSettings", "mTeam", "mRoster", "mMatchup", "mStandings", "mScoreboard")
)


def load_cookie_header() -> str:
    try:
        cookies = CONFIG.cookies()
    except ConfigError as err:
        sys.exit(str(err))
    if not cookies:
        sys.exit("No login cookies found: add espn_s2 and SWID to ids.txt (see README.md).")
    return "; ".join(f"{k}={v}" for k, v in cookies.items())


def fetch(url: str, cookie: str) -> dict:
    req = urllib.request.Request(
        url,
        headers={"Cookie": cookie, "User-Agent": "Mozilla/5.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        sys.exit(
            f"ESPN returned HTTP {err.code}. If this is 401/403, the cookies "
            "in ids.txt have expired: log in to ESPN again and update the file."
        )


def print_standings(data: dict) -> None:
    teams = sorted(
        data.get("teams", []),
        key=lambda t: t.get("playoffSeed") or 999,
    )
    print(f"\nLeague {LEAGUE_ID} ({SEASON}) standings:")
    for t in teams:
        name = f"{t.get('location', '')} {t.get('nickname', '')}".strip() or f"Team {t.get('id')}"
        overall = t.get("record", {}).get("overall", {})
        print(
            f"  {name:<35} {overall.get('wins', 0)}-{overall.get('losses', 0)}"
            f"-{overall.get('ties', 0)}  PF {overall.get('pointsFor', 0):.1f}"
        )


def main() -> None:
    cookie = load_cookie_header()
    data = fetch(f"{BASE}?{VIEWS}", cookie)

    out_dir = HERE / "out"
    out_dir.mkdir(exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = out_dir / f"league-{stamp}.json"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"Saved raw data to {path}")

    print_standings(data)


if __name__ == "__main__":
    main()
