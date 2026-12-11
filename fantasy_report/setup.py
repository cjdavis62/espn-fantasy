"""First-time setup: turn a league address and (for private leagues) two cookies into settings.

Used by the control page when league.toml is missing or has no league_id. Everything is checked
against ESPN before anything is written, so a typo leaves no half-made settings behind.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .config import COOKIE_NAMES, Config, ConfigError, load_config, save_keyring_cookies
from .espn import EspnClient, EspnError, current_season


@dataclass(frozen=True)
class SetupResult:
    config: Config
    league_name: str
    cookies_saved_to: str   # "the password store", a file path, or "" (public league: none needed)
    warning: str            # e.g. the manager name didn't match any team; "" if none


def parse_league_id(text: str) -> int:
    """A league ID from the number itself or from the league page's address (…?leagueId=123456)."""
    text = text.strip()
    match = re.search(r"leagueId=(\d+)", text) or re.fullmatch(r"\d+", text)
    if not match:
        raise ConfigError("Enter the league ID (a number) or paste the address of your league's page on ESPN.")
    return int(match.group(1) if match.re.groups else match.group(0))


def write_settings(path: Path, league_id: int, manager: str) -> None:
    """Add league_id (and manager) to the settings file, keeping anything already in it."""
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    if re.search(r"(?m)^\s*league_id\s*=", existing):
        raise ConfigError(f"{path} already has a league_id; edit it there instead.")
    lines = ["# Written by the control page's setup. See league.example.toml for every option.",
             f"league_id = {league_id}"]
    if manager:
        lines.append(f"manager = {json.dumps(manager)}")   # a JSON string is a valid TOML string
    path.write_text("\n".join(lines) + "\n" + (("\n" + existing) if existing else ""), encoding="utf-8")


def run_setup(path: Path, league: str, manager: str = "", espn_s2: str = "", swid: str = "",
              season_lookup: Callable[[], int] = current_season,
              client_factory: Callable[[Config], EspnClient] = EspnClient) -> SetupResult:
    """Check the league (and cookies) against ESPN, then save the cookies and write the settings."""
    league_id = parse_league_id(league)
    cookies = {"espn_s2": espn_s2.strip().strip('"'), "SWID": swid.strip().strip('"')}
    if any(cookies.values()) and not all(cookies.values()):
        raise ConfigError("Enter both cookies (espn_s2 and SWID), or neither for a public league.")
    try:
        season = season_lookup()
    except EspnError as err:
        raise ConfigError(str(err)) from err
    probe = Config(league_id, season, cookie_file=path.parent / "ids.txt")
    client = client_factory(probe)
    if all(cookies.values()):
        client.cookie = "; ".join(f"{k}={v}" for k, v in cookies.items())
    try:
        found = client.season()
    except EspnError as err:
        needs_hint = not all(cookies.values()) and "cookies" not in str(err)
        hint = " If the league is private, enter your two ESPN cookies." if needs_hint else ""
        raise ConfigError(f"ESPN didn't return league {league_id}: {err}{hint}") from err

    saved_to = ""
    if all(cookies.values()):
        try:
            save_keyring_cookies(cookies)
            saved_to = "the password store"
        except ConfigError:   # no password store here: fall back to the cookie file
            probe.cookie_file.write_text("".join(f'{name}:"{cookies[name]}"\n' for name in COOKIE_NAMES),
                                         encoding="utf-8")
            saved_to = str(probe.cookie_file)
    write_settings(path, league_id, manager.strip())
    warning = ""
    if manager.strip() and not any(t.is_managed_by(manager) for t in found.teams.values()):
        warning = (f"No team in {found.league_name} belongs to {manager.strip()!r}; My team will ask for your name. "
                   "Owners: " + ", ".join(sorted(t.owner for t in found.teams.values())))
    return SetupResult(load_config(path, season_lookup=lambda: season), found.league_name, saved_to, warning)
