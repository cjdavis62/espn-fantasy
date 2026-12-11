"""Waiver suggestions and trade ideas: suggestions.json, .csv and summary.txt."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..espn import Team
from ..suggestions import Suggestion
from ..trades import Side, Trade
from ..trades import reason as trade_reason
from ..trades import value as trade_value
from .common import _player_dict, _player_json, _write_csv


def write_suggestions(folder: Path, league_name: str, period: int,
                      suggestions: dict[int, list[Suggestion]], teams: dict[int, Team],
                      trades: list[Trade] | None = None, periods_left: int = 1, trade_note: str = "") -> str:
    """suggestions.json (for the web page), suggestions.csv and summary.txt. Returns the text."""
    labels = {tid: t.label for tid, t in teams.items()}
    data: dict[str, Any] = {
        "league": league_name, "week": period, "periods_left": periods_left, "trade_note": trade_note,
        "trades": trades_json(trades or [], labels),
        "teams": [{
            "team_id": tid, "team": teams[tid].label, "team_name": teams[tid].name,
            "suggestions": [{
                "add": _player_json(s.add), "drop": _player_json(s.drop), "gain": s.gain,
                "week_gain": s.week_gain, "season_gain": s.season_gain, "note": s.note,
            } for s in items],
        } for tid, items in sorted(((tid, items) for tid, items in suggestions.items() if tid in teams),
                                   key=lambda kv: teams[kv[0]].label)],
    }
    (folder / "suggestions.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    _write_csv(folder / "suggestions.csv", [
        "team", "add", "add_position", "add_projected", "add_average", "add_owned_pct",
        "drop", "drop_position", "gain_per_week", "week_gain", "season_gain", "note",
    ], [
        [t["team"], s["add"]["name"], s["add"]["position"], s["add"]["projected"],
         s["add"]["average"], s["add"]["percent_owned"],
         (s["drop"] or {}).get("name", ""), (s["drop"] or {}).get("position", ""),
         s["gain"], s["week_gain"], s["season_gain"], s["note"]]
        for t in data["teams"] for s in t["suggestions"]
    ])
    weeks = "this week only (the season's last)" if periods_left == 1 else f"the {periods_left} weeks left"
    lines = [f"{league_name}: suggestions for week {period}", "", trades_text(trades or [], labels, trade_note),
             "Waiver pickups",
             f"Gain = points per week added to the team's best lineup over {weeks}: this week by projection, "
             "later weeks by rest-of-season value.", ""]
    for t in data["teams"]:
        lines.append(f"{t['team']} ({t['team_name']})")
        if not t["suggestions"]:
            lines.append("  No free agent improves this lineup.")
        for s in t["suggestions"]:
            drop = f", drop {s['drop']['name']}" if s["drop"] else ""
            lines.append(f"  + {s['add']['name']} ({s['add']['position']}){drop}: {s['gain']:+.1f}/wk "
                         f"(this week {s['week_gain']:+.1f}, rest of season {s['season_gain']:+.1f}/game)"
                         + (f"  [{s['note']}]" if s["note"] else ""))
        lines.append("")
    text = "\n".join(lines)
    (folder / "summary.txt").write_text(text, encoding="utf-8")
    return text


def _trade_side_json(side: Side, labels: dict[int, str]) -> dict:
    return {
        "team": labels[side.team_id],
        "gets": [{**_player_dict(p), "value": round(trade_value(p), 1)} for p in side.gets],
        "gives": [{**_player_dict(p), "value": round(trade_value(p), 1)} for p in side.gives],
        "gain": side.gain,
        "by_position": {k: v for k, v in sorted(side.by_position.items(), key=lambda kv: -kv[1])},
        "drop": _player_json(side.drop),
        "open_spot": side.open_spot,
    }


def trades_json(trades: list[Trade], labels: dict[int, str]) -> list[dict]:
    return [{"sides": [_trade_side_json(t.a, labels), _trade_side_json(t.b, labels)]} for t in trades]


def trades_text(trades: list[Trade], labels: dict[int, str], note: str = "") -> str:
    """The trade ideas as text; `note` (e.g. the deadline has passed) replaces them when set."""
    lines = ["Suggested trades (both lineups improve; fair on value over a waiver pickup)", ""]
    if note:
        lines += [f"  {note}", ""]
    elif not trades:
        lines.append("  No trade passes every check this week.")
    for k, t in enumerate(trades, 1):
        lines.append(f"{k}. {labels[t.a.team_id]} and {labels[t.b.team_id]}")
        for side in (t.a, t.b):
            gets = " + ".join(f"{p.name} ({p.position})" for p in side.gets)
            extra = f"; drops {side.drop.name}" if side.drop else "; frees a roster spot" if side.open_spot else ""
            lines.append(f"   {labels[side.team_id]} gets {gets}{extra}")
            lines.append(f"     {trade_reason(side, labels[side.team_id])}")
        lines.append("")
    return "\n".join(lines)
