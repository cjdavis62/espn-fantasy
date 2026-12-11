"""My team: myteam.json and its summary.txt."""
from __future__ import annotations

from ..espn import Player
from ..myteam import MyTeam
from ..text import percent
from .common import _player_dict, _player_json
from .outlook import outlook_status, path_text
from .suggestions import trades_json, trades_text


def _proj(p: Player) -> str:
    return "-" if p.projected is None else f"{p.projected:.1f}"


def myteam_json(mt: MyTeam, labels: dict[int, str]) -> dict:
    """Everything on the My team page, as plain JSON."""
    o = mt.outlook
    return {
        "team_id": mt.team.team_id, "team": mt.team.label, "team_name": mt.team.name, "week": mt.week,
        "projection": mt.projection, "current_projection": mt.current_projection,
        # slot: where the best lineup puts the player; current_slot: where ESPN has them now
        "lineup": [{**_player_dict(p), "slot": slot, "current_slot": p.slot} for slot, p in mt.lineup],
        "changes": [{"start": _player_json(c.start), "sit": _player_json(c.sit), "gain": c.gain} for c in mt.changes],
        "warnings": mt.warnings,
        "matchup": None if mt.matchup is None else {
            "opponent": labels[mt.matchup.opponent_id], "my_projection": mt.matchup.my_projection,
            "their_projection": mt.matchup.their_projection, "win_probability": mt.matchup.win_probability,
        },
        "outlook": None if o is None else {
            "playoff_odds": o.playoff_odds, "first_odds": o.first_odds, "projected_wins": o.projected_wins,
            "if_win": o.if_win, "if_lose": o.if_lose, "status": outlook_status(o), "path": path_text(o, labels),
        },
        "pickups": [{"add": _player_json(s.add), "drop": _player_json(s.drop), "gain": s.gain,
                     "week_gain": s.week_gain, "season_gain": s.season_gain} for s in mt.pickups],
        "trades": trades_json(mt.trades, labels),
        "trade_note": mt.trade_note,
    }


def myteam_text(mt: MyTeam, labels: dict[int, str]) -> str:
    lines = [f"{mt.team.label} ({mt.team.name}): week {mt.week}", ""]
    if mt.matchup:
        m = mt.matchup
        lines.append(f"Matchup: v {labels[m.opponent_id]}, projected {m.my_projection:.1f} to "
                     f"{m.their_projection:.1f} with both best lineups: {percent(m.win_probability)} to win.")
    if mt.changes:
        lines.append(f"Lineup: {mt.current_projection:.1f} projected as set now; "
                     f"{mt.projection:.1f} with these changes:")
        lines += [f"  Start {c.start.name} ({c.start.position}, {_proj(c.start)}) instead of "
                  f"{c.sit.name} ({c.sit.position}, {_proj(c.sit)}): {c.gain:+.1f}" for c in mt.changes]
    else:
        lines.append(f"Lineup: already the best by projection ({mt.projection:.1f}).")
    lines += [f"  Check: {w}." for w in mt.warnings]
    lines += ["", "Best lineup by projection:"]
    lines += [f"  {slot:<6}{p.name:<26}{p.position:<6}{_proj(p):>6}" for slot, p in mt.lineup]
    if mt.outlook:
        o = mt.outlook
        lines += ["", f"Playoffs: {percent(o.playoff_odds)} (first place {percent(o.first_odds)}, "
                      f"projected {o.projected_wins:.1f} wins). {path_text(o, labels)}"]
    lines += ["", "Waiver pickups (gain per week over the rest of the season):"]
    if not mt.pickups:
        lines.append("  No free agent improves this lineup.")
    for s in mt.pickups:
        drop = f", drop {s.drop.name}" if s.drop else ""
        lines.append(f"  + {s.add.name} ({s.add.position}){drop}: {s.gain:+.1f}/wk")
    lines += ["", trades_text(mt.trades, labels, mt.trade_note).replace("Suggested trades", "Trade ideas", 1)]
    return "\n".join(lines)
