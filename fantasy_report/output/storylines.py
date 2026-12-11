"""Storylines: power rankings, records, close games and player stories."""
from __future__ import annotations

from pathlib import Path

from ..storylines import CLOSE_MARGIN, GameNote, Storylines
from .common import _write_csv


def _game_note(n: GameNote, labels: dict[int, str]) -> str:
    against = f" v {labels[n.opponent_id]} ({n.opponent_points:.1f})" if n.opponent_id is not None else " (bye)"
    return f"{labels[n.team_id]} {n.points:.1f}{against}, week {n.week}"


def write_power_csv(path: Path, story: Storylines, labels: dict[int, str]) -> None:
    weeks = sorted(story.history)
    _write_csv(path, ["rank", "team", "score", "move", "all_play_pct", "recent_all_play_pct", "actual_pct"]
               + [f"rank_week_{w}" for w in weeks], [
        [r.rank, labels[r.team_id], r.score, r.move, round(100 * r.all_play, 1), round(100 * r.recent, 1),
         round(100 * r.actual, 1)] + [story.history[w].get(r.team_id, "") for w in weeks]
        for r in story.power
    ])


def storylines_text(story: Storylines, labels: dict[int, str]) -> str:
    width = max(len(v) for v in labels.values()) + 2
    lines = ["Storylines", "",
             "Power rankings (50% season all-play, 30% all-play over the last 3 weeks, 20% record)",
             f"{'':>4}{'Team':<{width}}{'Score':>7}{'Move':>6}{'All-play':>10}{'Last 3':>8}{'Record':>8}"]
    for r in story.power:
        move = "-" if r.move == 0 else f"{r.move:+d}"
        lines.append(f"{r.rank:>3} {labels[r.team_id]:<{width}}{r.score:>7.3f}{move:>6}{r.all_play:>10.0%}"
                     f"{r.recent:>8.0%}{r.actual:>8.0%}")
    if story.records:
        rec = story.records
        lines += ["", "Records this season:",
                  f"  Highest score:    {_game_note(rec.highest, labels)}",
                  f"  Lowest score:     {_game_note(rec.lowest, labels)}"]
        for label, note in (("Biggest win:      ", rec.biggest_win), ("Closest game:     ", rec.closest),
                            ("Most in a loss:   ", rec.most_in_loss), ("Fewest in a win:  ", rec.fewest_in_win)):
            if note:
                extra = f" (by {note.margin:.1f})" if label.startswith(("Biggest", "Closest")) else ""
                lines.append(f"  {label}{_game_note(note, labels)}{extra}")
    if story.close:
        lines += ["", f"Close games (decided by under {CLOSE_MARGIN:g} points): "
                  + ", ".join(f"{labels[c.team_id]} {c.wins}-{c.losses}" for c in story.close)]
    if story.players_of_week:
        lines += ["", "Player of the week (top-scoring starter):"]
        lines += [f"  Week {p.week:>2}: {p.name} ({p.position}, {labels[p.team_id]}) {p.points:.1f}"
                  for p in story.players_of_week]
    for heading, notes in (("Heating up", story.hot), ("Cooling off", story.cold)):
        if notes:
            lines += ["", f"{heading} (points per week, last 3 weeks vs. before):"]
            lines += [f"  {p.name} ({p.position}, {labels[p.team_id]}): {p.points:.1f}, was {p.before:.1f}"
                      for p in notes]
    return "\n".join(lines)
