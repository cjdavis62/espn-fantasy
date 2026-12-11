"""Settings for one league: which league to read, how to log in, and display names.

Settings come from a TOML file (league.toml by default). Login cookies are kept
out of that file on purpose, so the config can be shared without leaking access.
They are looked for, in order: the ESPN_S2 / ESPN_SWID environment variables;
the system's password store (Windows Credential Manager, macOS Keychain, or the
Linux Secret Service), if the optional `keyring` package is installed and they
were saved there with `python -m fantasy_report cookies`; then a separate cookie
file (ids.txt by default). Public leagues need no cookies.
"""
from __future__ import annotations

import os
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CONFIG = Path("league.toml")
DEFAULT_COOKIE_FILE = Path("ids.txt")
KEYRING_SERVICE = "fantasy-report"   # the password-store entry the cookies are saved under
COOKIE_NAMES = ("espn_s2", "SWID")
# Set (to anything) to never read the password store, e.g. in tests.
NO_KEYRING_ENV = "FANTASY_REPORT_NO_KEYRING"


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
        stored = keyring_cookies()
        if stored:
            return stored
        if not self.cookie_file.exists():
            return {}
        return read_cookie_file(self.cookie_file)


def _keyring():
    """The keyring module, or None if it isn't installed or is turned off."""
    if os.environ.get(NO_KEYRING_ENV):
        return None
    try:
        import keyring
    except ImportError:
        return None
    return keyring


def keyring_available() -> bool:
    """Is a system password store usable here (keyring installed and not turned off)?"""
    return _keyring() is not None


def keyring_cookies() -> dict[str, str]:
    """The cookies saved in the system's password store, or {} if there are none (or no store)."""
    keyring = _keyring()
    if keyring is None:
        return {}
    try:
        found = {name: keyring.get_password(KEYRING_SERVICE, name) for name in COOKIE_NAMES}
    except Exception:  # no usable password store on this system (keyring raises its own error types)
        return {}
    return {k: v for k, v in found.items() if v} if all(found.values()) else {}


def save_keyring_cookies(cookies: dict[str, str]) -> None:
    """Save espn_s2 and SWID in the system's password store, and check they read back."""
    keyring = _keyring()
    if keyring is None:
        raise ConfigError("Saving cookies in the password store needs the keyring package: pip install keyring")
    try:
        for name in COOKIE_NAMES:
            keyring.set_password(KEYRING_SERVICE, name, cookies[name])
    except Exception as err:
        raise ConfigError(f"Couldn't save to the password store: {err}") from err
    if keyring_cookies() != {name: cookies[name] for name in COOKIE_NAMES}:
        raise ConfigError("The password store didn't return the cookies just saved.")


def read_cookie_file(path: Path) -> dict[str, str]:
    """Accepts `espn_s2:"..."` / `SWID:"..."` lines, or `espn_s2=...` / `SWID=...`."""
    text = path.read_text(encoding="utf-8")
    found = {}
    for key in COOKIE_NAMES:
        match = re.search(rf'{key}\s*[:=]\s*"?([^"\s]+)"?', text)
        if match:
            found[key] = match.group(1)
    if len(found) != 2:
        raise ConfigError(f"{path} must contain both espn_s2 and SWID.")
    return found


def load_config(path: Path = DEFAULT_CONFIG, season_lookup: Callable[[], int] | None = None, **overrides) -> Config:
    """Read the TOML config; any non-None keyword overrides the file's value. Without a season in
    the file or the overrides, `season_lookup` supplies it (e.g. ESPN's current season).

    Reports go to <output_dir>/<season>/, so each season's results stay separate."""
    data: dict = {}
    if path.exists():
        with path.open("rb") as f:
            data = tomllib.load(f)
    data.update({k: v for k, v in overrides.items() if v is not None})
    if "season" not in data and "league_id" in data and season_lookup is not None:
        data["season"] = season_lookup()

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
        output_dir=base / data.get("output_dir", "out") / str(int(data["season"])),
    )
