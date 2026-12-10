#!/usr/bin/env python3
"""Read-only weekly pull for the ESPN league in league.toml: your roster,
this week's matchup, and top free agents by position.

Imports the cookie and request helpers from fetch_league.py (same folder).
Saves a summary to ./out/weekly-<timestamp>.json. Makes no changes to the league.

Usage:  python fetch_weekly.py "Your Name"
        (matches against ESPN display name or first + last name;
         defaults to `manager` in league.toml)
"""
import datetime
import json
import sys
import urllib.request

from fetch_league import HERE, VIEWS, base_url, fetch, load_cookie_header, load_settings

POSITIONS = {1: "QB", 2: "RB", 3: "WR", 4: "TE", 5: "K", 16: "D/ST"}
SLOTS = {0: "QB", 2: "RB", 4: "WR", 6: "TE", 16: "D/ST", 17: "K", 20: "BENCH", 21: "IR", 23: "FLEX"}
FA_LIMIT = 40

# ESPN stat entries: statSourceId 0 = actual, 1 = projected.
# statSplitTypeId 0 = season total, 1 = the current scoring period (week).
ACTUAL, PROJECTED = 0, 1
SEASON_SPLIT, WEEK_SPLIT = 0, 1


def week_points(player: dict, week: int, source: int) -> float | None:
    """Points for one scoring period from the given source (actual or projected)."""
    for s in player.get("stats", []):
        if (
            s.get("statSourceId") == source
            and s.get("statSplitTypeId") == WEEK_SPLIT
            and s.get("scoringPeriodId") == week
        ):
            return round(s.get("appliedTotal", 0.0), 1)
    return None


def team_name(team: dict) -> str:
    """ESPN stores the team name under different keys depending on the view."""
    if team.get("name"):
        return team["name"]
    if team.get("location"):
        return f"{team['location']} {team.get('nickname', '')}".strip()
    return f"Team {team.get('id')}"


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
            "slot": SLOTS.get(e.get("lineupSlotId"), str(e.get("lineupSlotId"))),
            "proTeamId": p.get("proTeamId"),
            "projected": week_points(p, week, PROJECTED),
            "actual": week_points(p, week, ACTUAL),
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


def percent_owned(entry: dict, player: dict) -> float:
    """Ownership can sit on the entry or the player depending on the response."""
    for source in (entry.get("ownership"), player.get("ownership")):
        if source and "percentOwned" in source:
            return round(source["percentOwned"], 1)
    return 0.0


def fetch_free_agents(cookie: str, week: int, base: str) -> list[dict]:
    fantasy_filter = {
        "players": {
            "filterStatus": {"value": ["FREEAGENT", "WAIVERS"]},
            "limit": FA_LIMIT,
            "sortPercOwned": {"sortPriority": 1, "sortAsc": False},
        }
    }
    url = f"{base}?view=kona_player_info"
    req = urllib.request.Request(url, headers={
        "Cookie": cookie,
        "User-Agent": "Mozilla/5.0",
        "X-Fantasy-Filter": json.dumps(fantasy_filter),
    })
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    out = []
    for entry in data.get("players", []):
        p = entry.get("player", entry)
        out.append({
            "name": p.get("fullName"),
            "pos": POSITIONS.get(p.get("defaultPositionId"), "?"),
            "proTeamId": p.get("proTeamId"),
            "percentOwned": percent_owned(entry, p),
            "projected": week_points(p, week, PROJECTED),
            "injuryStatus": p.get("injuryStatus"),
        })
    return out


def main() -> None:
    config = load_settings()
    manager = sys.argv[1] if len(sys.argv) > 1 else config.manager
    if not manager:
        sys.exit('Pass your name, e.g. python fetch_weekly.py "Your Name", or set manager in league.toml.')
    cookie = load_cookie_header(config)
    base = base_url(config)

    data = fetch(f"{base}?{VIEWS}", cookie)
    week = data.get("scoringPeriodId", 0)
    my_team = find_my_team(data, manager)

    free_agents = fetch_free_agents(cookie, week, base)
    by_pos: dict[str, list[dict]] = {}
    for fa in free_agents:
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

    out_dir = HERE / "out"
    out_dir.mkdir(exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = out_dir / f"weekly-{stamp}.json"
    path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Saved weekly summary to {path}")
    print(f"Week {week}: {summary['myTeam']} ({summary['myRecord'].get('wins', 0)}-{summary['myRecord'].get('losses', 0)})")


if __name__ == "__main__":
    main()
