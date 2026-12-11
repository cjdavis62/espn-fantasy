"""First-time setup from the control page."""
import http.client
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from fantasy_report.app import App, Handler
from fantasy_report.config import ConfigError
from fantasy_report.espn import EspnError
from fantasy_report.setup import SetupResult, parse_league_id, run_setup, write_settings
from tests.fixtures import LEAGUE_ID, FakeClient, config
from tests.test_config import FakeKeyring


class ParseTest(unittest.TestCase):
    def test_number_or_league_address(self):
        self.assertEqual(parse_league_id(" 123456 "), 123456)
        self.assertEqual(parse_league_id("https://fantasy.espn.com/football/league?leagueId=987&seasonId=2026"), 987)
        with self.assertRaisesRegex(ConfigError, "league ID"):
            parse_league_id("my league")


class WriteSettingsTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "league.toml"

    def test_new_file(self):
        write_settings(self.path, 42, 'Pat "Pigskin" Example')
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("league_id = 42", text)
        self.assertIn('manager = "Pat \\"Pigskin\\" Example"', text)

    def test_keeps_what_is_already_there(self):
        self.path.write_text('[nicknames]\nuser1 = "Pat"\n', encoding="utf-8")
        write_settings(self.path, 42, "")
        text = self.path.read_text(encoding="utf-8")
        self.assertTrue(text.index("league_id") < text.index("[nicknames]"))  # top-level keys go first
        self.assertNotIn("manager", text)
        with self.assertRaisesRegex(ConfigError, "already has a league_id"):
            write_settings(self.path, 7, "")


class RunSetupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.path = self.tmp / "league.toml"
        self.client = FakeClient()

    def setup(self, league=str(LEAGUE_ID), manager="", s2="", swid="", factory=None):
        return run_setup(self.path, league, manager, s2, swid, season_lookup=lambda: 2026,
                         client_factory=factory or (lambda cfg: self.client))

    def test_public_league(self):
        result = self.setup(manager="Blake Example")
        self.assertIsInstance(result, SetupResult)
        self.assertEqual((result.config.league_id, result.config.season, result.config.manager),
                         (LEAGUE_ID, 2026, "Blake Example"))
        self.assertEqual((result.league_name, result.cookies_saved_to, result.warning), ("Example League", "", ""))
        self.assertFalse((self.tmp / "ids.txt").exists())

    def test_private_league_cookies_go_to_the_password_store(self):
        fake = FakeKeyring()
        with mock.patch.dict(os.environ, {"FANTASY_REPORT_NO_KEYRING": ""}), \
                mock.patch.dict("sys.modules", {"keyring": fake}):
            os.environ.pop("FANTASY_REPORT_NO_KEYRING")
            result = self.setup(s2='"abc"', swid="{X}")
        self.assertEqual(result.cookies_saved_to, "the password store")
        self.assertEqual(fake.store[("fantasy-report", "espn_s2")], "abc")
        self.assertEqual(self.client.cookie, "espn_s2=abc; SWID={X}")  # ESPN was asked with them
        self.assertFalse((self.tmp / "ids.txt").exists())

    def test_without_a_password_store_cookies_go_to_ids_txt(self):
        result = self.setup(s2="abc", swid="{X}")   # tests turn the store off
        self.assertEqual(result.cookies_saved_to, str(self.tmp / "ids.txt"))
        self.assertEqual((self.tmp / "ids.txt").read_text(encoding="utf-8"), 'espn_s2:"abc"\nSWID:"{X}"\n')

    def test_problems_save_nothing(self):
        with self.assertRaisesRegex(ConfigError, "both cookies"):
            self.setup(s2="abc")

        def refused(cfg):
            client = FakeClient()
            client.season = mock.Mock(side_effect=EspnError("ESPN returned HTTP 401."))
            return client
        with self.assertRaisesRegex(ConfigError, "HTTP 401.*If the league is private"):
            self.setup(factory=refused)

        def refused_saying_why(cfg):
            client = FakeClient()
            client.season = mock.Mock(side_effect=EspnError("HTTP 401. The cookies are missing."))
            return client
        with self.assertRaisesRegex(ConfigError, r"The cookies are missing\.$"):  # no second, repeated hint
            self.setup(factory=refused_saying_why)
        with self.assertRaisesRegex(ConfigError, r"HTTP 401\.$"):
            self.setup(s2="a", swid="b", factory=refused)

        def offline():
            raise EspnError("Couldn't read the current season")
        with self.assertRaisesRegex(ConfigError, "current season"):
            run_setup(self.path, "1", season_lookup=offline)
        self.assertFalse(self.path.exists())

    def test_unknown_manager_is_a_warning(self):
        result = self.setup(manager="Nobody")
        self.assertIn("No team in Example League belongs to 'Nobody'", result.warning)
        self.assertIn("user1", result.warning)


class SetupModeTest(unittest.TestCase):
    """The control page with no league yet."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.app = App(None, self.tmp / "league.toml")
        handler = type("TestHandler", (Handler,), {"app": self.app, "port": 0})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, method, path, payload=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        body = None if payload is None else json.dumps(payload).encode()
        conn.request(method, path, body=body, headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        data = json.loads(resp.read())
        conn.close()
        return resp.status, data

    def test_everything_waits_for_setup(self):
        status, cfg = self.call("GET", "/api/config")
        self.assertEqual((status, cfg["setup"], cfg["password_store"]), (200, True, False))
        self.assertEqual(self.call("GET", "/api/outputs"), (200, []))
        self.assertEqual(self.call("GET", "/api/league")[0], 502)
        self.assertEqual(self.call("GET", "/files/anything.txt")[0], 404)
        status, data = self.call("POST", "/api/run", {"task": "report"})
        self.assertEqual(status, 409)
        self.assertIn("Finish setup first", data["error"])

    def test_setup_then_normal(self):
        result = SetupResult(config(self.tmp), "Example League", "", "")
        with mock.patch("fantasy_report.app.run_setup", return_value=result) as run:
            status, data = self.call("POST", "/api/setup", {"league": "123456", "manager": "Pat"})
        self.assertEqual((status, data["league"], data["ok"]), (200, "Example League", True))
        self.assertEqual(run.call_args.args[1:], ("123456", "Pat", "", ""))
        self.assertFalse(self.call("GET", "/api/config")[1]["setup"])
        status, data = self.call("POST", "/api/setup", {"league": "1"})
        self.assertEqual(status, 409)  # can't be redone from the page once set up

    def test_setup_errors_are_shown(self):
        with mock.patch("fantasy_report.app.run_setup", side_effect=ConfigError("Enter both cookies")):
            self.assertEqual(self.call("POST", "/api/setup", {"league": "1"}), (400, {"error": "Enter both cookies"}))


if __name__ == "__main__":
    unittest.main()
