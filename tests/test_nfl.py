import io
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from fantasy_report import nfl
from tests.fixtures import fake_urlopen


def _summary(name: str, returned: bool = False) -> dict:
    plays = [{"text": f"Run for 3 yards. ABC-{name} was injured during the play."}]
    if returned:
        plays.append({"text": f"** Injury Update: ABC-{name} has returned to the game."})
    plays.append({"text": "ABC-Z.Nobody has returned to the game."})  # never hurt: ignored
    return {"header": {"competitions": [{"competitors": [{"team": {"id": "1"}}, {"team": {"id": "2"}}]}]},
            "drives": {"previous": [{"plays": plays}]}}


BOARD = {"events": [
    {"id": "11", "status": {"type": {"completed": True}}},
    {"id": "22", "status": {"type": {"completed": False}}},
]}


class MatchesTest(unittest.TestCase):
    def test_needs_an_initial_and_two_word_name(self):
        self.assertFalse(nfl.matches("Achane", "De'Von Achane"))
        self.assertFalse(nfl.matches("D.Achane", "Achane"))
        self.assertFalse(nfl.matches(".Achane", "De'Von Achane"))


class WeekInjuriesTest(unittest.TestCase):
    def setUp(self):
        self.cache = Path(tempfile.mkdtemp()) / "nfl"
        self.routes = {"scoreboard": BOARD, "event=11": _summary("A.Done", returned=True),
                       "event=22": _summary("B.Live")}

    def test_reads_games_and_caches_only_finished_ones(self):
        with mock.patch("urllib.request.urlopen", fake_urlopen(self.routes)) as opener:
            got = nfl.week_injuries(2026, 5, self.cache)
        self.assertEqual({(i.name, i.returned, i.week, i.team_ids) for i in got},
                         {("A.Done", True, 5, (1, 2)), ("B.Live", False, 5, (1, 2))})
        self.assertTrue((self.cache / "11.json").exists())
        self.assertFalse((self.cache / "22.json").exists())
        self.assertIn("dates=2026&seasontype=2&week=5", opener.seen[0].full_url)

    def test_finished_games_come_from_the_cache(self):
        with mock.patch("urllib.request.urlopen", fake_urlopen(self.routes)):
            nfl.week_injuries(2026, 5, self.cache)
        routes = {**self.routes, "event=11": urllib.error.URLError("should not be read again")}
        with mock.patch("urllib.request.urlopen", fake_urlopen(routes)):
            got = nfl.week_injuries(2026, 5, self.cache)
        self.assertIn("A.Done", {i.name for i in got})

    def test_without_a_cache(self):
        with mock.patch("urllib.request.urlopen", fake_urlopen(self.routes)):
            self.assertEqual(len(nfl.week_injuries(2026, 5)), 2)

    def test_season_injuries_joins_weeks(self):
        with mock.patch("urllib.request.urlopen", fake_urlopen(self.routes)):
            got = nfl.season_injuries(2026, [5, 6], self.cache)
        self.assertEqual(sorted({i.week for i in got}), [5, 6])

    def test_season_injuries_gives_up_quietly(self):
        out = io.StringIO()
        with mock.patch("urllib.request.urlopen", fake_urlopen({})), redirect_stdout(out):
            self.assertIsNone(nfl.season_injuries(2026, [5]))
        self.assertIn("skipping them", out.getvalue())

    def test_real_urlopen_is_called_with_a_user_agent(self):
        with mock.patch("urllib.request.urlopen", fake_urlopen({"x": {"ok": 1}})) as opener:
            self.assertEqual(nfl._get("https://example.test/x"), {"ok": 1})
        self.assertEqual(opener.seen[0].get_header("User-agent"), "Mozilla/5.0")


if __name__ == "__main__":
    unittest.main()
