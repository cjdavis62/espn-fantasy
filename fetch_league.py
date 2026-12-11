#!/usr/bin/env python3
"""Read-only pull of your ESPN fantasy football league.

Reads the league ID and season from league.toml and, for a private league,
the login cookies (espn_s2 and SWID) from ids.txt or the ESPN_S2 / ESPN_SWID
environment variables. Saves the raw league JSON to ./out/ and prints a short
standings summary. Makes no changes to the league (no lineup, waiver, or
trade calls).

Usage:  python fetch_league.py
"""
import datetime
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fantasy_report.config import Config, ConfigError, load_config  # noqa: E402
from fantasy_report.espn import EspnClient, EspnError, current_season, team_name  # noqa: E402
from fantasy_report.text import announce  # noqa: E402

VIEWS = "&".join(
    f"view={v}"
    for v in ("mSettings", "mTeam", "mRoster", "mMatchup", "mStandings", "mScoreboard")
)


def load_settings(path: pathlib.Path | None = None) -> Config:
    """The league settings from league.toml (or `path`); exits with a message if they're missing."""
    try:
        return load_config(path or HERE / "league.toml", season_lookup=current_season)
    except (ConfigError, EspnError) as err:
        sys.exit(str(err))


def client(config: Config) -> EspnClient:
    try:
        return EspnClient(config)
    except ConfigError as err:  # a cookie file missing one of the two cookies
        sys.exit(str(err))


def get(espn: EspnClient, query: str, headers: dict[str, str] | None = None) -> dict:
    """One ESPN read; exits with ESPN's error (e.g. expired cookies) if it fails."""
    try:
        return espn.get(query, headers)
    except EspnError as err:
        sys.exit(f"Error: {err}")


def save(data: dict, prefix: str, config: Config) -> pathlib.Path:
    """Write `data` as <season folder>/<prefix>-<timestamp>.json."""
    out_dir = config.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = out_dir / f"{prefix}-{stamp}.json"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def print_standings(data: dict, config: Config) -> None:
    teams = sorted(data.get("teams", []), key=lambda t: t.get("playoffSeed") or 999)
    print(f"\nLeague {config.league_id} ({config.season}) standings:")
    for t in teams:
        overall = t.get("record", {}).get("overall", {})
        print(
            f"  {team_name(t):<35} {overall.get('wins', 0)}-{overall.get('losses', 0)}"
            f"-{overall.get('ties', 0)}  PF {overall.get('pointsFor', 0):.1f}"
        )


def main() -> None:
    config = load_settings()
    data = get(client(config), VIEWS)
    path = save(data, "league", config)
    print_standings(data, config)
    announce(path)


if __name__ == "__main__":
    main()
