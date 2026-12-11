#!/usr/bin/env python3
"""Turn the latest overview-*.json into a short readable text digest.

Writes ./out/digest-<timestamp>.txt with league settings, every team's
roster (one line per player), and the top free agents by position.
Reads only local files; no network calls.

Usage:  python digest.py
"""
import datetime
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fantasy_report.text import announce  # noqa: E402

OUT = HERE / "out"
TOP_FA_PER_POS = 15


def latest_overview() -> pathlib.Path:
    files = sorted(OUT.glob("overview-*.json"))
    if not files:
        raise SystemExit("No overview-*.json found in ./out. Run fetch_overview.py first.")
    return files[-1]


def fmt_points(p) -> str:
    return "  -  " if p is None else f"{p:5.1f}"


def main() -> None:
    src = latest_overview()
    data = json.loads(src.read_text(encoding="utf-8"))
    lines = [f"Digest of {src.name} (season {data.get('season')}, week {data.get('week')})", ""]

    s = data["settings"]
    lines.append("LEAGUE SETTINGS")
    lines.append(f"  Name: {s.get('name')}  |  Teams: {s.get('size')}  |  "
                 f"Regular season weeks: {s.get('regularSeasonWeeks')}  |  Playoff teams: {s.get('playoffTeams')}")
    lines.append("  Lineup slots: " + ", ".join(f"{k} x{v}" for k, v in s.get("lineupSlots", {}).items()))
    lines.append("  Scoring (statId: points): " + ", ".join(f"{k}: {v}" for k, v in s.get("scoringItems", {}).items()))
    lines.append("")

    lines.append("TEAMS")
    for t in data["teams"]:
        lines.append(
            f"#{t.get('standing')} {t['name']} | owners: {', '.join(t.get('owners', []))} | "
            f"{t['record']} | PF {t['pointsFor']} PA {t['pointsAgainst']}"
        )
        for p in t["roster"]:
            lines.append(
                f"    {p['slot']:<6} {p['pos']:<4} {p['name']:<24} proj {fmt_points(p['projected'])}  "
                f"{p.get('injuryStatus') or ''}"
            )
        lines.append("")

    lines.append("FREE AGENTS (top by projection, per position)")
    by_pos: dict[str, list] = {}
    for fa in data["freeAgents"]:
        by_pos.setdefault(fa["pos"], []).append(fa)
    for pos in ("QB", "RB", "WR", "TE", "K", "D/ST"):
        players = sorted(by_pos.get(pos, []), key=lambda x: -(x["projected"] or 0))[:TOP_FA_PER_POS]
        lines.append(f"  {pos}")
        for fa in players:
            lines.append(
                f"    {fa['name']:<24} proj {fmt_points(fa['projected'])}  owned {fa['percentOwned']:5.1f}%  "
                f"{fa.get('injuryStatus') or ''}"
            )
    lines.append("")

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = OUT / f"digest-{stamp}.txt"
    path.write_text("\n".join(lines), encoding="utf-8")
    announce(path)


if __name__ == "__main__":
    main()
