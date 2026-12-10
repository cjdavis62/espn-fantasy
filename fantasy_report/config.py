"""Settings for one league: which league to read, how to log in, and display names.

Settings come from a TOML file (league.toml by default). Login cookies are kept
out of that file on purpose, so the config can be shared without leaking access:
they are read from the ESPN_S2 / ESPN_SWID environment variables, or from a
separate cookie file (ids.txt by default). Public leagues need no cookies.
"""
from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CONFIG = Path("league.toml")
DEFAULT_COOKIE_FILE = Path("ids.txt")


class ConfigError(Exception):
    """The config or cookie file is missing something the report needs."""


@dataclass(frozen=True)
class Config:
    league_id: int
    season: int
    # ESPN display name -> name to show on charts (e.g. "SomeEspnUser123" -> "Sam").
    # Teams not listed here are shown by their owner's first name.
    nicknames: dict[str, str] = field(default_factory=dict)
    # Your name or ESPN display name, used to find "my team" (optional).
    manager: str = ""
    cookie_file: Path = DEFAULT_COOKIE_FILE
    output_dir: Path = Path("out")

    def cookies(self) -> dict[str, str]:
        """espn_s2 and SWID for private leagues, or {} if none are configured."""
        s2, swid = os.environ.get("ESPN_S2"), os.environ.get("ESPN_SWID")
        if s2 and swid:
            return {"espn_s2": s2, "SWID": swid}
        if not self.cookie_file.exists():
            return {}
        return _read_cookie_file(self.cookie_file)


def _read_cookie_file(path: Path) -> dict[str, str]:
    """Accepts `espn_s2:"..."` / `SWID:"..."` lines, or `espn_s2=...` / `SWID=...`."""
    text = path.read_text(encoding="utf-8")
    found = {}
    for key in ("espn_s2", "SWID"):
        match = re.search(rf'{key}\s*[:=]\s*"?([^"\s]+)"?', text)
        if match:
            found[key] = match.group(1)
    if len(found) != 2:
        raise ConfigError(f"{path} must contain both espn_s2 and SWID.")
    return found


def load_config(path: Path = DEFAULT_CONFIG, **overrides) -> Config:
    """Read the TOML config; any non-None keyword overrides the file's value."""
    data: dict = {}
    if path.exists():
        with path.open("rb") as f:
            data = tomllib.load(f)
    data.update({k: v for k, v in overrides.items() if v is not None})

    missing = [k for k in ("league_id", "season") if k not in data]
    if missing:
        raise ConfigError(
            f"Missing {', '.join(missing)}. Add them to {path} "
            "(see league.example.toml) or pass --league-id / --season."
        )

    base = path.resolve().parent  # relative paths in the file are relative to it
    return Config(
        league_id=int(data["league_id"]),
        season=int(data["season"]),
        nicknames=dict(data.get("nicknames", {})),
        manager=str(data.get("manager", "")),
        cookie_file=base / data.get("cookie_file", DEFAULT_COOKIE_FILE),
        output_dir=base / data.get("output_dir", "out"),
    )
