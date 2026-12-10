"""The standalone scripts: fetch_league.py, fetch_weekly.py, fetch_overview.py and digest.py."""
import io
import json
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import digest
import fetch_league
import fetch_overview
import fetch_weekly
from tests.fixtures import LEAGUE, LEAGUE_ID, SEASON, fake_urlopen


class ScriptTest(unittest.TestCase):
    """Runs each script in a temp folder holding league.toml and ids.txt, with ESPN faked."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "league.toml").write_text(
            f'league_id = {LEAGUE_ID}\nseason = {SEASON}\nmanager = "Blake Example"\n', encoding="utf-8")
        (self.tmp / "ids.txt").write_text('espn_s2:"s2"\nSWID:"{sw}"', encoding="utf-8")
        for module in (fetch_league, fetch_weekly, fetch_overview):
            self.patch(module, "HERE", self.tmp)
        self.patch(digest, "OUT", self.tmp / "out")
        self.opener = fake_urlopen({"view=kona_player_info": LEAGUE, "view=mSettings": LEAGUE})
        patcher = mock.patch("urllib.request.urlopen", self.opener)
        patcher.start()
        self.addCleanup(patcher.stop)

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_main(self, module, *argv: str) -> str:
        out = io.StringIO()
        with mock.patch("sys.argv", [module.__name__ + ".py", *argv]), redirect_stdout(out):
            module.main()
        return out.getvalue()

    def saved(self, prefix: str):
        files = sorted((self.tmp / "out").glob(f"{prefix}-*"))
        self.assertEqual(len(files), 1)
        return files[0]


class FetchLeagueTest(ScriptTest):
    def test_saves_raw_data_and_prints_standings(self):
        printed = self.run_main(fetch_league)
        self.assertEqual(json.loads(self.saved("league").read_text(encoding="utf-8"))["seasonId"], SEASON)
        self.assertIn(f"League {LEAGUE_ID} ({SEASON}) standings:", printed)
        self.assertIn("Team Alex", printed)
        request = self.opener.seen[0]
        self.assertIn(f"/leagues/{LEAGUE_ID}?view=mSettings", request.full_url)
        self.assertEqual(request.get_header("Cookie"), "espn_s2=s2; SWID={sw}")

    def test_unnamed_team_in_standings(self):
        out = io.StringIO()
        with redirect_stdout(out):
            fetch_league.print_standings({"teams": [{"id": 7}]}, fetch_league.load_settings(self.tmp / "league.toml"))
        self.assertIn("Team 7", out.getvalue())

    def test_missing_settings_or_cookies_exit_with_a_message(self):
        with self.assertRaisesRegex(SystemExit, "league_id"):
            fetch_league.load_settings(self.tmp / "missing.toml")
        config = fetch_league.load_settings(self.tmp / "league.toml")
        (self.tmp / "ids.txt").write_text('espn_s2:"only one"', encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, "must contain both"):
            fetch_league.load_cookie_header(config)
        (self.tmp / "ids.txt").unlink()
        with self.assertRaisesRegex(SystemExit, "No login cookies"):
            fetch_league.load_cookie_header(config)

    def test_expired_cookies(self):
        error = urllib.error.HTTPError("u", 401, "Unauthorized", {}, io.BytesIO())
        self.addCleanup(error.close)
        with mock.patch("urllib.request.urlopen", fake_urlopen({"": error})):
            with self.assertRaisesRegex(SystemExit, "HTTP 401.*expired"):
                fetch_league.fetch("https://example.test", "c")


class FetchWeeklyTest(ScriptTest):
    def test_manager_from_settings(self):
        printed = self.run_main(fetch_weekly)
        summary = json.loads(self.saved("weekly").read_text(encoding="utf-8"))
        self.assertEqual(summary["myTeam"], "Team Blake")
        self.assertEqual(summary["matchup"]["opponentTeamId"], 1)  # week 4: Alex v Blake
        slots = [r["slot"] for r in summary["roster"]]
        self.assertEqual(slots[-3:], ["BENCH"] * 3)  # starters first, bench last
        self.assertIn("QB", slots)
        self.assertIn("Week 4: Team Blake", printed)
        self.assertTrue(summary["freeAgentsByPosition"])

    def test_manager_from_the_command_line_by_display_name(self):
        self.run_main(fetch_weekly, "USER3")
        self.assertEqual(json.loads(self.saved("weekly").read_text(encoding="utf-8"))["myTeam"], "Team Casey")

    def test_unknown_manager_lists_everyone(self):
        out = io.StringIO()
        with self.assertRaises(SystemExit), redirect_stdout(out):
            fetch_weekly.find_my_team(LEAGUE, "Nobody Here")
        self.assertIn("displayName='user1'", out.getvalue())

    def test_no_manager_anywhere(self):
        (self.tmp / "league.toml").write_text(f"league_id = {LEAGUE_ID}\nseason = {SEASON}\n", encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, "Pass your name"):
            self.run_main(fetch_weekly)

    def test_helpers(self):
        self.assertEqual(fetch_weekly.team_name({"name": "Given"}), "Given")
        self.assertEqual(fetch_weekly.team_name({"id": 4}), "Team 4")
        self.assertIsNone(fetch_weekly.find_matchup(LEAGUE, 99, 1))
        self.assertEqual(fetch_weekly.percent_owned({}, {}), 0.0)
        self.assertEqual(fetch_weekly.member_names({"displayName": "X"}), {"x"})


class FetchOverviewTest(ScriptTest):
    def test_overview(self):
        printed = self.run_main(fetch_overview)
        overview = json.loads(self.saved("overview").read_text(encoding="utf-8"))
        self.assertEqual([t["standing"] for t in overview["teams"]], [1, 2, 3, 4])
        self.assertEqual(overview["settings"]["scoringItems"], {"3": 0.04, "4": 4})
        self.assertEqual(overview["settings"]["lineupSlots"]["FLEX"], 1)
        self.assertIn("4 teams, 8 free agents", printed)


class DigestTest(ScriptTest):
    def test_digest_of_the_latest_overview(self):
        self.run_main(fetch_overview)
        printed = self.run_main(digest)
        text = self.saved("digest").read_text(encoding="utf-8")
        self.assertIn("LEAGUE SETTINGS", text)
        self.assertIn("Name: Example League", text)
        self.assertIn("FREE AGENTS", text)
        self.assertIn("Saved digest to", printed)

    def test_missing_overview(self):
        with self.assertRaisesRegex(SystemExit, "Run fetch_overview.py first"):
            self.run_main(digest)

    def test_points_format(self):
        self.assertEqual(digest.fmt_points(None), "  -  ")
        self.assertEqual(digest.fmt_points(3.14), "  3.1")


if __name__ == "__main__":
    unittest.main()
