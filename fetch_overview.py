#!/usr/bin/env python3
"""Read-only overview of the ESPN league set in league.toml.

Saves a compact summary to ./out/overview-<timestamp>.json containing:
  - league settings (name, size, scoring values, lineup slots, schedule)
  - every team: owners, record, standing, and current roster with projections
  - the top TOP_FA_PER_POS free agents at each position, by current-week projection

Uses the same ESPN client and helpers as fetch_league.py and fetch_weekly.py.
Makes no changes to the league.

Usage:  python fetch_overview.py
"""
from fantasy_report.espn import POSITIONS, slot_label, team_name
from fantasy_report.text import announce
from fetch_league import VIEWS, client, get, load_settings, save
from fetch_weekly import free_agent_rows, summarize_roster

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
            slot_label(int(k)) if slot_label(int(k)) != "?" else str(k): v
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


def best_per_position(players: list[dict]) -> list[dict]:
    """The best TOP_FA_PER_POS per position by this week's projection."""
    kept = []
    for pos in POSITIONS.values():
        at_pos = [p for p in players if p["pos"] == pos]
        at_pos.sort(key=lambda p: -(p["projected"] or 0))
        kept.extend(at_pos[:TOP_FA_PER_POS])
    return kept


def main() -> None:
    config = load_settings()
    espn = client(config)
    data = get(espn, VIEWS)
    week = data.get("scoringPeriodId", 0)

    overview = {
        "season": data.get("seasonId"),
        "week": week,
        "settings": league_settings(data),
        "teams": teams_overview(data),
        "freeAgents": best_per_position(free_agent_rows(espn.free_agent_entries(week, FA_REQUEST_LIMIT), week)),
    }
    path = save(overview, "overview", config)
    print(f"{len(overview['teams'])} teams, {len(overview['freeAgents'])} free agents")
    announce(path)


if __name__ == "__main__":
    main()
