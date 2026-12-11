"""Helpers shared by the output modules: CSV writing and player JSON."""
from __future__ import annotations

import csv
from pathlib import Path

from ..espn import Player


def _write_csv(path: Path, header: list[str], rows: list[list]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def _player_json(p: Player | None) -> dict | None:
    return None if p is None else _player_dict(p)


def _player_dict(p: Player) -> dict:
    return {"name": p.name, "position": p.position, "slot": p.slot,
            "projected": None if p.projected is None else round(p.projected, 2),
            "average": None if p.average is None else round(p.average, 2),
            "percent_owned": p.percent_owned, "injury": p.injury}


def _label(labels: dict[int, str], team_id: int | None) -> str:
    return "-" if team_id is None else labels[team_id]
