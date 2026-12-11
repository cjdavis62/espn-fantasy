#!/usr/bin/env python3
"""Read-only weekly pull for the ESPN league in league.toml: your roster,
this week's matchup, and top free agents by position.

Uses the same ESPN client and settings as fetch_league.py (same folder).
Saves a summary to ./out/weekly-<timestamp>.json. Makes no changes to the league.

Usage:  python fetch_weekly.py "Your Name"
        (matches against ESPN display name or first + last name;
         defaults to `manager` in league.toml)
"""
import sys

from fantasy_report.espn import (
    ACTUAL_SOURCE,
    POSITIONS,
    PROJECTED_SOURCE,
    percent_owned,
    slot_label,
    team_name,
    week_points,
)
from fantasy_report.text import announce
from fetch_league import VIEWS, client, get, load_settings, save

FA_LIMIT = 40


def points(player: dict, week: int, source: int) -> float | None:
    """Points for one scoring period, to one decimal, or None if ESPN has none."""
    value = week_points(player, week, source)
    return None if value is None else round(value, 1)


def member_names(member: dict) -> set[str]:
    """Every name ESPN might show for a manager, lowercased."""
    full = f"{member.get('firstName', '')} {member.get('lastName', '')}".strip()
    return {n.lower() for n in (member.get("displayName", ""), full) if n}


def find_my_team(data: dict, manager: str) -> dict:
    members = data.get("members", [])
    wanted = manager.strip().lower()
    member_by_id = {m["id"]: member_names(m) for m in members}

    for team in data.get("teams", []):
        for owner_id in team.get("owners", []):
            if wanted in member_by_id.get(owner_id, set()):
                return team

    print(f"Could not match '{manager}'. Managers in this league:")
    for m in members:
        full = f"{m.get('firstName', '')} {m.get('lastName', '')}".strip()
        print(f"  displayName={m.get('displayName')!r}  name={full!r}")
    sys.exit(1)


def summarize_roster(team: dict, week: int) -> list[dict]:
    rows = []
    for e in team.get("roster", {}).get("entries", []):
        p = e["playerPoolEntry"]["player"]
        rows.append({
            "name": p.get("fullName"),
            "pos": POSITIONS.get(p.get("defaultPositionId"), "?"),
            "slot": slot_label(e.get("lineupSlotId")),
            "proTeamId": p.get("proTeamId"),
            "projected": points(p, week, PROJECTED_SOURCE),
            "actual": points(p, week, ACTUAL_SOURCE),
            "injuryStatus": p.get("injuryStatus"),
        })
    rows.sort(key=lambda r: (r["slot"] == "BENCH", -(r["projected"] or 0)))
    return rows


def find_matchup(data: dict, team_id: int, week: int) -> dict | None:
    for m in data.get("schedule", []):
        if m.get("matchupPeriodId") != week:
            continue
        for side in ("home", "away"):
            if m.get(side, {}).get("teamId") == team_id:
                opp_side = "away" if side == "home" else "home"
                opp = m.get(opp_side, {})
                return {
                    "opponentTeamId": opp.get("teamId"),
                    "opponentProjected": opp.get("totalProjectedPointsLive"),
                    "myProjected": m[side].get("totalProjectedPointsLive"),
                }
    return None


def free_agent_rows(entries: list[dict], week: int) -> list[dict]:
    """ESPN's free-agent entries as small dicts: name, position, ownership, projection."""
    out = []
    for entry in entries:
        p = entry.get("player", entry)
        out.append({
            "name": p.get("fullName"),
            "pos": POSITIONS.get(p.get("defaultPositionId"), "?"),
            "proTeamId": p.get("proTeamId"),
            "percentOwned": percent_owned(entry, p),
            "projected": points(p, week, PROJECTED_SOURCE),
            "injuryStatus": p.get("injuryStatus"),
        })
    return out


def main() -> None:
    config = load_settings()
    manager = sys.argv[1] if len(sys.argv) > 1 else config.manager
    if not manager:
        sys.exit('Pass your name, e.g. python fetch_weekly.py "Your Name", or set manager in league.toml.')
    espn = client(config)
    data = get(espn, VIEWS)
    week = data.get("scoringPeriodId", 0)
    my_team = find_my_team(data, manager)

    by_pos: dict[str, list[dict]] = {}
    for fa in free_agent_rows(espn.free_agent_entries(week, FA_LIMIT), week):
        by_pos.setdefault(fa["pos"], []).append(fa)

    summary = {
        "season": data.get("seasonId"),
        "week": week,
        "myTeam": team_name(my_team),
        "myRecord": my_team.get("record", {}).get("overall", {}),
        "matchup": find_matchup(data, my_team["id"], week),
        "roster": summarize_roster(my_team, week),
        "freeAgentsByPosition": by_pos,
    }
    path = save(summary, "weekly", config)
    record = summary["myRecord"]
    print(f"Week {week}: {summary['myTeam']} ({record.get('wins', 0)}-{record.get('losses', 0)})")
    announce(path)


if __name__ == "__main__":
    main()
