#!/usr/bin/env python3
"""Read-only overview of the ESPN league set in league.toml.

Saves a compact summary to ./out/overview-<timestamp>.json containing:
  - league settings (name, size, scoring values, lineup slots, schedule)
  - every team: owners, record, standing, and current roster with projections
  - the top TOP_FA_PER_POS free agents at each position, by current-week projection

Imports helpers from fetch_league.py and fetch_weekly.py (same folder).
Makes no changes to the league.

Usage:  python fetch_overview.py
"""
import datetime
import json
import urllib.request

from fetch_league import HERE, VIEWS, base_url, fetch, load_cookie_header, load_settings
from fetch_weekly import (
    POSITIONS,
    PROJECTED,
    SLOTS,
    member_names,
    percent_owned,
    summarize_roster,
    team_name,
    week_points,
)

# How many free agents to keep per position, and how many to request from ESPN
# (requested by ownership, then trimmed to the best projections per position).
TOP_FA_PER_POS = 10
FA_REQUEST_LIMIT = 150


def league_settings(data: dict) -> dict:
    s = data.get("settings", {})
    scoring = s.get("scoringSettings", {}).get("scoringItems", [])
    roster = s.get("rosterSettings", {})
    schedule = s.get("scheduleSettings", {})
    return {
        "name": s.get("name"),
        "size": s.get("size"),
        "regularSeasonWeeks": schedule.get("matchupPeriodCount"),
        "playoffTeams": schedule.get("playoffTeamCount"),
        "lineupSlots": {
            SLOTS.get(int(k), str(k)): v
            for k, v in roster.get("lineupSlotCounts", {}).items()
            if v
        },
        # statId -> points awarded per unit. Stat IDs are ESPN's own; the
        # values are what matters for comparing players.
        "scoringItems": {
            str(i.get("statId")): i.get("points")
            for i in scoring
            if i.get("points")
        },
    }


def teams_overview(data: dict) -> list[dict]:
    member_display = {m["id"]: m.get("displayName", "") for m in data.get("members", [])}
    week = data.get("scoringPeriodId", 0)
    out = []
    for t in data.get("teams", []):
        overall = t.get("record", {}).get("overall", {})
        out.append({
            "teamId": t.get("id"),
            "name": team_name(t),
            "owners": [member_display.get(o, "") for o in t.get("owners", [])],
            "record": f"{overall.get('wins', 0)}-{overall.get('losses', 0)}-{overall.get('ties', 0)}",
            "pointsFor": round(overall.get("pointsFor", 0.0), 1),
            "pointsAgainst": round(overall.get("pointsAgainst", 0.0), 1),
            "standing": t.get("rankCalculatedFinal") or t.get("playoffSeed"),
            "roster": summarize_roster(t, week),
        })
    out.sort(key=lambda x: (x["standing"] or 99))
    return out


def free_agents(cookie: str, week: int, base: str) -> list[dict]:
    fantasy_filter = {
        "players": {
            "filterStatus": {"value": ["FREEAGENT", "WAIVERS"]},
            "limit": FA_REQUEST_LIMIT,
            "sortPercOwned": {"sortPriority": 1, "sortAsc": False},
        }
    }
    req = urllib.request.Request(f"{base}?view=kona_player_info", headers={
        "Cookie": cookie,
        "User-Agent": "Mozilla/5.0",
        "X-Fantasy-Filter": json.dumps(fantasy_filter),
    })
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    players = []
    for entry in data.get("players", []):
        p = entry.get("player", entry)
        players.append({
            "name": p.get("fullName"),
            "pos": POSITIONS.get(p.get("defaultPositionId"), "?"),
            "proTeamId": p.get("proTeamId"),
            "percentOwned": percent_owned(entry, p),
            "projected": week_points(p, week, PROJECTED),
            "injuryStatus": p.get("injuryStatus"),
        })

    # Keep only the best TOP_FA_PER_POS per position by this week's projection.
    kept = []
    for pos in POSITIONS.values():
        at_pos = [p for p in players if p["pos"] == pos]
        at_pos.sort(key=lambda p: -(p["projected"] or 0))
        kept.extend(at_pos[:TOP_FA_PER_POS])
    return kept


def main() -> None:
    config = load_settings()
    cookie = load_cookie_header(config)
    base = base_url(config)
    data = fetch(f"{base}?{VIEWS}", cookie)
    week = data.get("scoringPeriodId", 0)

    overview = {
        "season": data.get("seasonId"),
        "week": week,
        "settings": league_settings(data),
        "teams": teams_overview(data),
        "freeAgents": free_agents(cookie, week, base),
    }

    out_dir = HERE / "out"
    out_dir.mkdir(exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = out_dir / f"overview-{stamp}.json"
    path.write_text(json.dumps(overview, indent=2), encoding="utf-8")
    print(f"Saved league overview to {path}")
    print(f"{len(overview['teams'])} teams, {len(overview['freeAgents'])} free agents")


if __name__ == "__main__":
    main()
