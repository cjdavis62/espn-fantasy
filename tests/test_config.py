import os
import tempfile
import unittest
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
        self.assertEqual(config.output_dir, self.tmp.resolve() / "reports")

    def test_defaults(self):
        config = load_config(self.write("league_id = 1\nseason = 2025\n"))
        self.assertEqual((config.manager, config.nicknames), ("", {}))
        self.assertEqual(config.cookie_file.name, "ids.txt")
        self.assertEqual(config.output_dir.name, "out")

    def test_overrides_win_and_none_is_ignored(self):
        config = load_config(self.write("league_id = 1\nseason = 2025\n"), league_id=7, season=None)
        self.assertEqual((config.league_id, config.season), (7, 2025))

    def test_missing_file_works_with_overrides(self):
        config = load_config(self.tmp / "nope.toml", league_id=5, season=2024)
        self.assertEqual(config.league_id, 5)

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


if __name__ == "__main__":
    unittest.main()
