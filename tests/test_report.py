"""The weekly report and suggestions, end to end, against the fake league (no network)."""
import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from fantasy_report import __main__ as cli
from fantasy_report.config import ConfigError
from fantasy_report.espn import EspnError
from fantasy_report.nfl import InGameInjury
from tests.fixtures import LEAGUE, LEAGUE_ID, SEASON, FakeClient, build_league

REPORT_FILES = {"report.png", "schedules.png", "swap.png", "strength.png", "consistency.png", "lineups.png",
                "luck.csv", "positions.csv", "schedules.csv", "swap.csv", "strength.csv", "consistency.csv",
                "lineups.csv", "summary.txt", "analysis.json", "outlook.csv", "outlook.png",
                "power.csv", "power.png"}


def _starter(team_id: int, slot: str) -> dict:
    """A starting player's raw ESPN entry from the fake league."""
    from tests.fixtures import SLOT_IDS
    team = next(t for t in LEAGUE["teams"] if t["id"] == team_id)
    entries = team["roster"]["entries"]
    return next(e["playerPoolEntry"]["player"] for e in entries if e["lineupSlotId"] == SLOT_IDS[slot])


def _injury(week: int, team_id: int, slot: str, returned: bool = False) -> InGameInjury:
    p = _starter(team_id, slot)
    first, last = p["fullName"].split()
    return InGameInjury(week, (p["proTeamId"], 99), f"{first[0]}.{last}", returned)


# Team 4 has no bench QB, so its hurt QB is compared with the best free-agent QB;
# team 1's RB came back into the game.
INJURIES = [_injury(1, 4, "QB"), _injury(2, 1, "RB", returned=True), _injury(3, 2, "WR")]


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "league.toml").write_text(
            f'league_id = {LEAGUE_ID}\nseason = {SEASON}\n[nicknames]\nuser3 = "Cee"\n', encoding="utf-8")
        self.client = FakeClient()
        for target, value in (("fantasy_report.__main__.EspnClient", self.client),
                              ("fantasy_report.nfl.season_injuries", lambda *a: INJURIES)):
            patcher = mock.patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_cli(self, *argv: str) -> str:
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["--config", str(self.tmp / "league.toml"), *argv])
        return out.getvalue()

    def test_full_report(self):
        printed = self.run_cli("--simulations", "300", "--seed", "1")
        folder = self.tmp / "out" / str(SEASON) / "report-week3"
        self.assertEqual({p.name for p in folder.iterdir()}, REPORT_FILES)
        # The report prints the resolved path: on Windows that expands short names like RUNNER~1.
        self.assertIn(f"Saved to {folder.resolve()}", printed)
        summary = (folder / "summary.txt").read_text(encoding="utf-8")
        for heading in ("Example League: through week 3", "Schedule randomizer", "Schedule swap",
                        "Strength of schedule", "Consistency", "Lineup calls", "Starters hurt during"):
            self.assertIn(heading, summary)
        analysis = json.loads((folder / "analysis.json").read_text(encoding="utf-8"))
        self.assertEqual((analysis["version"], analysis["through_week"], analysis["weeks"]), (1, 3, [1, 2, 3]))
        self.assertEqual(sorted(s["standing"] for s in analysis["summary"]), [1, 2, 3, 4])
        self.assertEqual(len(analysis["games"]), 6)
        self.assertEqual(len(analysis["randomizer"]["odds"]), 4)
        self.assertIn(analysis["randomizer"]["fit"]["verdict"], {"typical", "a bit unusual", "unusual", "very unusual"})
        self.assertEqual(set(analysis["weekly_scores"]), {"1", "2", "3"})
        self.assertEqual(len(analysis["lineups"]), 4)
        self.assertEqual(sum(len(v) for v in analysis["injuries"].values()), 3)
        self.assertIn("QB", analysis["positions"]["positions"])
        self.assertEqual(analysis["outlook"]["weeks_left"], [4])
        self.assertAlmostEqual(sum(t["playoff_odds"] for t in analysis["outlook"]["teams"]), 2.0)
        self.assertIn("Playoff outlook", summary)
        self.assertEqual(len(analysis["storylines"]["power"]), 4)
        self.assertEqual(len(analysis["storylines"]["players_of_week"]), 3)
        self.assertIn("Storylines", summary)
        with (folder / "luck.csv").open(encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 4)
        with (folder / "lineups.csv").open(encoding="utf-8") as f:
            lineups = {r["team"]: r for r in csv.DictReader(f)}
        self.assertEqual(lineups["Drew"]["starters_hurt_in_game"], "1")
        self.assertIn("free agent", lineups["Drew"]["hurt_starters"])
        # Finished weeks before the current period are cached, unless --refresh.
        self.assertIn(("lineups", 1, 1, True), self.client.calls)
        self.assertIn(("lineups", 3, 3, False), self.client.calls)  # last week: stats may still be corrected
        self.assertEqual(self.client.options["cache"], self.tmp.resolve() / "out" / str(SEASON) / ".cache" / "espn")
        # Only weeks with a hurt starter and no bench replacement ask ESPN for free agents.
        self.assertIn(("top_scorers", 1, "QB"), self.client.calls)

    def test_earlier_week_and_quick_run_removes_old_parts(self):
        self.run_cli("--simulations", "200", "--seed", "2", "--week", "2")
        self.run_cli("--simulations", "0", "--week", "2", "--skip-positions")
        folder = self.tmp / "out" / str(SEASON) / "report-week2"
        names = {p.name for p in folder.iterdir()}
        self.assertNotIn("schedules.png", names)
        self.assertNotIn("positions.csv", names)
        self.assertNotIn("lineups.png", names)
        self.assertIn("report.png", names)

    def test_refresh_skips_the_cache(self):
        self.run_cli("--simulations", "0", "--skip-positions", "--refresh")
        self.assertIsNone(self.client.options["cache"])

    def test_report_without_play_by_play(self):
        with mock.patch("fantasy_report.nfl.season_injuries", lambda *a: None):
            self.run_cli("--simulations", "0")
        summary = (self.tmp / "out" / str(SEASON) / "report-week3" / "summary.txt").read_text(encoding="utf-8")
        self.assertIn("Lineup calls", summary)
        self.assertNotIn("Starters hurt during", summary)
        folder = self.tmp / "out" / str(SEASON) / "report-week3"
        analysis = json.loads((folder / "analysis.json").read_text(encoding="utf-8"))
        self.assertIsNone(analysis["randomizer"])
        self.assertIsNone(analysis["injuries"])

    def test_other_tiebreaker_is_mentioned(self):
        league = build_league()
        league["settings"]["scheduleSettings"]["playoffSeedingRule"] = "H2H_RECORD"
        self.client.league = league
        self.assertIn("breaks ties by H2H_RECORD", self.run_cli("--simulations", "50", "--skip-positions"))

    def test_suggestions(self):
        printed = self.run_cli("suggestions")
        folder = self.tmp / "out" / str(SEASON) / "suggestions-week4"
        self.assertEqual({p.name for p in folder.iterdir()}, {"suggestions.json", "suggestions.csv", "summary.txt"})
        data = json.loads((folder / "suggestions.json").read_text(encoding="utf-8"))
        self.assertEqual(data["week"], 4)
        self.assertEqual({t["team"] for t in data["teams"]}, {"Alex", "Blake", "Cee", "Drew"})
        self.assertIn("Waiver pickups", printed)

    def test_suggestions_before_any_week_is_finished(self):
        league = build_league()
        for game in league["schedule"]:
            game["winner"] = "UNDECIDED"
        self.client.league = league
        self.run_cli("suggestions")
        self.assertFalse(any(call[0] == "lineups" for call in self.client.calls))

    def test_errors_exit_with_a_message(self):
        with self.assertRaisesRegex(SystemExit, "Week 9 is not finished"):
            self.run_cli("--week", "9")
        league = build_league()
        for game in league["schedule"]:
            game["winner"] = "UNDECIDED"
        self.client.league = league
        with self.assertRaisesRegex(SystemExit, "No completed weeks"):
            self.run_cli()

    def test_espn_errors_exit_with_a_message(self):
        def broken(config, **kwargs):
            raise EspnError("ESPN returned HTTP 401.")
        with mock.patch("fantasy_report.__main__.EspnClient", broken):
            with self.assertRaisesRegex(SystemExit, "Error: ESPN returned HTTP 401"):
                self.run_cli()

    def test_app_task_starts_the_server(self):
        with mock.patch("fantasy_report.app.serve") as serve:
            self.run_cli("app", "--port", "9999", "--no-browser")
        config = serve.call_args.args[0]
        self.assertEqual(config.league_id, LEAGUE_ID)
        self.assertEqual(serve.call_args.kwargs, {"port": 9999, "open_browser": False,
                                                  "config_path": self.tmp / "league.toml"})

    def test_app_without_a_league_opens_setup(self):
        (self.tmp / "league.toml").write_text("", encoding="utf-8")
        with mock.patch("fantasy_report.app.serve") as serve:
            self.run_cli("app", "--no-browser")
        self.assertIsNone(serve.call_args.args[0])
        self.assertEqual(serve.call_args.kwargs["config_path"], self.tmp / "league.toml")


class VersionTest(unittest.TestCase):
    def test_version_flag(self):
        from fantasy_report import __version__
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            cli.parse_args(["--version"])
        self.assertEqual(out.getvalue().strip(), f"fantasy-report {__version__}")


class ConfigPathTest(unittest.TestCase):
    def test_default_config_falls_back_to_the_project_folder(self):
        args = cli.parse_args(["--league-id", "5", "--season", "2026"])
        with mock.patch("fantasy_report.__main__.DEFAULT_CONFIG", Path("surely-missing.toml")), \
                mock.patch.object(args, "config", Path("surely-missing.toml")), \
                mock.patch("fantasy_report.__main__.load_config") as load:
            cli._config(args)
        self.assertEqual(load.call_args.args[0], cli.PROJECT_DIR / "surely-missing.toml")

    def test_missing_settings_raise(self):
        args = cli.parse_args(["--config", str(Path(tempfile.mkdtemp()) / "none.toml")])
        with self.assertRaises(ConfigError):
            cli._config(args)


if __name__ == "__main__":
    unittest.main()
