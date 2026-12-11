import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from fantasy_report.config import Config, ConfigError, load_config


class LoadConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def write(self, text: str) -> Path:
        path = self.tmp / "league.toml"
        path.write_text(text, encoding="utf-8")
        return path

    def test_reads_every_setting_relative_to_the_file(self):
        path = self.write('league_id = 42\nseason = 2026\nmanager = "Pat Example"\n'
                          'cookie_file = "secret.txt"\noutput_dir = "reports"\n'
                          '[nicknames]\nuser1 = "Pat"\n')
        config = load_config(path)
        self.assertEqual((config.league_id, config.season, config.manager), (42, 2026, "Pat Example"))
        self.assertEqual(config.nicknames, {"user1": "Pat"})
        self.assertEqual(config.cookie_file, self.tmp.resolve() / "secret.txt")
        self.assertEqual(config.output_dir, self.tmp.resolve() / "reports" / "2026")  # one folder per season

    def test_defaults(self):
        config = load_config(self.write("league_id = 1\nseason = 2025\n"))
        self.assertEqual((config.manager, config.nicknames), ("", {}))
        self.assertEqual(config.cookie_file.name, "ids.txt")
        self.assertEqual((config.output_dir.parent.name, config.output_dir.name), ("out", "2025"))

    def test_overrides_win_and_none_is_ignored(self):
        config = load_config(self.write("league_id = 1\nseason = 2025\n"), league_id=7, season=None)
        self.assertEqual((config.league_id, config.season), (7, 2025))

    def test_missing_file_works_with_overrides(self):
        config = load_config(self.tmp / "nope.toml", league_id=5, season=2024)
        self.assertEqual(config.league_id, 5)

    def test_season_can_come_from_espn(self):
        with_season = load_config(self.write("league_id = 42\nseason = 2026\n"), season_lookup=lambda: 1 / 0)
        self.assertEqual(with_season.season, 2026)  # a season in the file wins; ESPN isn't asked
        path = self.write("league_id = 42\n")
        asked = []
        config = load_config(path, season_lookup=lambda: asked.append(1) or 2027)
        self.assertEqual((config.season, config.output_dir.name, asked), (2027, "2027", [1]))
        with self.assertRaisesRegex(ConfigError, "season"):
            load_config(path)  # no lookup given

    def test_missing_settings_are_named(self):
        with self.assertRaisesRegex(ConfigError, "league_id, season"):
            load_config(self.tmp / "nope.toml")


class CookiesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()
        os.environ.pop("ESPN_S2", None)
        os.environ.pop("ESPN_SWID", None)

    def tearDown(self):
        self.env.stop()

    def config(self, text: str | None = None) -> Config:
        path = self.tmp / "ids.txt"
        if text is not None:
            path.write_text(text, encoding="utf-8")
        return Config(1, 2026, cookie_file=path)

    def test_environment_variables_come_first(self):
        os.environ.update({"ESPN_S2": "env-s2", "ESPN_SWID": "{env}"})
        self.assertEqual(self.config('espn_s2:"file"\nSWID:"{file}"').cookies(),
                         {"espn_s2": "env-s2", "SWID": "{env}"})

    def test_quoted_file_format(self):
        self.assertEqual(self.config('espn_s2:"abc%2B"\nSWID:"{X-1}"\n').cookies(),
                         {"espn_s2": "abc%2B", "SWID": "{X-1}"})

    def test_equals_file_format(self):
        self.assertEqual(self.config("espn_s2=abc\nSWID = {X-1}\n").cookies(),
                         {"espn_s2": "abc", "SWID": "{X-1}"})

    def test_no_file_means_public_league(self):
        self.assertEqual(self.config().cookies(), {})

    def test_file_missing_one_cookie(self):
        with self.assertRaisesRegex(ConfigError, "must contain both"):
            self.config('espn_s2:"abc"').cookies()



class FakeKeyring:
    """Stands in for the keyring module: a dict instead of the system's password store."""

    def __init__(self, broken_read=False, broken_write=False, forgetful=False):
        self.store, self.broken_read, self.broken_write, self.forgetful = {}, broken_read, broken_write, forgetful

    def get_password(self, service, name):
        if self.broken_read:
            raise RuntimeError("no backend")
        return self.store.get((service, name))

    def set_password(self, service, name, value):
        if self.broken_write:
            raise RuntimeError("locked")
        if not self.forgetful:
            self.store[(service, name)] = value


class KeyringTest(unittest.TestCase):
    COOKIES = {"espn_s2": "from-store", "SWID": "{store}"}

    def use(self, fake):
        """Turn the password store on for this test, backed by `fake` (None: keyring not installed)."""
        env = mock.patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        for name in ("FANTASY_REPORT_NO_KEYRING", "ESPN_S2", "ESPN_SWID"):
            os.environ.pop(name, None)
        modules = mock.patch.dict("sys.modules", {"keyring": fake})
        modules.start()
        self.addCleanup(modules.stop)

    def test_saved_cookies_are_read_before_the_file(self):
        from fantasy_report.config import keyring_cookies, save_keyring_cookies
        fake = FakeKeyring()
        self.use(fake)
        self.assertEqual(keyring_cookies(), {})
        save_keyring_cookies(self.COOKIES)
        self.assertEqual(fake.store[("fantasy-report", "SWID")], "{store}")
        tmp = Path(tempfile.mkdtemp())
        (tmp / "ids.txt").write_text('espn_s2:"file"\nSWID:"{file}"', encoding="utf-8")
        self.assertEqual(Config(1, 2026, cookie_file=tmp / "ids.txt").cookies(), self.COOKIES)
        os.environ.update({"ESPN_S2": "env", "ESPN_SWID": "{env}"})  # environment variables still come first
        self.assertEqual(Config(1, 2026, cookie_file=tmp / "ids.txt").cookies()["espn_s2"], "env")

    def test_half_saved_or_unreadable_store_is_ignored(self):
        from fantasy_report.config import keyring_cookies
        fake = FakeKeyring()
        fake.store[("fantasy-report", "espn_s2")] = "only one"
        self.use(fake)
        self.assertEqual(keyring_cookies(), {})
        self.use(FakeKeyring(broken_read=True))
        self.assertEqual(keyring_cookies(), {})

    def test_saving_problems_are_explained(self):
        from fantasy_report.config import save_keyring_cookies
        self.use(None)  # keyring not installed
        with self.assertRaisesRegex(ConfigError, "pip install keyring"):
            save_keyring_cookies(self.COOKIES)
        self.use(FakeKeyring(broken_write=True))
        with self.assertRaisesRegex(ConfigError, "Couldn't save to the password store: locked"):
            save_keyring_cookies(self.COOKIES)
        self.use(FakeKeyring(forgetful=True))
        with self.assertRaisesRegex(ConfigError, "didn't return the cookies"):
            save_keyring_cookies(self.COOKIES)

    def test_tests_never_read_the_real_store(self):
        from fantasy_report.config import keyring_cookies
        with mock.patch.dict(os.environ, {"FANTASY_REPORT_NO_KEYRING": "1"}):
            with mock.patch.dict("sys.modules", {"keyring": FakeKeyring()}):
                self.assertEqual(keyring_cookies(), {})


class CookiesCommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "league.toml").write_text("league_id = 1\nseason = 2026\n", encoding="utf-8")
        self.fake = FakeKeyring()
        KeyringTest.use(self, self.fake)

    def run_cli(self, *argv):
        from fantasy_report import __main__ as cli
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["cookies", "--config", str(self.tmp / "league.toml"), *argv])
        return out.getvalue()

    def test_moves_the_cookie_file_into_the_store(self):
        (self.tmp / "ids.txt").write_text('espn_s2:"abc"\nSWID:"{X}"', encoding="utf-8")
        printed = self.run_cli()
        self.assertEqual(self.fake.store[("fantasy-report", "espn_s2")], "abc")
        self.assertIn("You can delete", printed)
        self.assertTrue((self.tmp / "ids.txt").exists())
        printed = self.run_cli("--delete-cookie-file")
        self.assertFalse((self.tmp / "ids.txt").exists())
        self.assertIn("Deleted", printed)

    def test_asks_when_there_is_no_cookie_file(self):
        with mock.patch("getpass.getpass", side_effect=['"typed-s2"', "{typed}"]):
            printed = self.run_cli()
        self.assertEqual(self.fake.store[("fantasy-report", "espn_s2")], "typed-s2")
        self.assertIn("from what you typed", printed)
        with mock.patch("getpass.getpass", side_effect=["typed-s2", ""]):
            with self.assertRaisesRegex(SystemExit, "Both cookies are needed"):
                self.run_cli()


if __name__ == "__main__":
    unittest.main()
