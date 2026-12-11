import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from fantasy_report.espn import (
    EspnClient,
    EspnError,
    Season,
    _player,
    parse_lineups,
    parse_season,
    parse_starters,
    team_name,
    to_starters,
)
from tests.fixtures import LEAGUE, LEAGUE_ID, SEASON, FakeResponse, config, fake_urlopen, player


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.waits = []
        self.tmp = tempfile.mkdtemp()
        cfg = config(self.tmp, nicknames={"user2": "Nick"})
        cfg.cookie_file.write_text('espn_s2:"s2"\nSWID:"{sw}"', encoding="utf-8")
        self.client = EspnClient(cfg, sleep=self.waits.append)

    def patch(self, routes):
        opener = fake_urlopen(routes)
        patcher = mock.patch("urllib.request.urlopen", opener)
        patcher.start()
        self.addCleanup(patcher.stop)
        return opener

    def test_season_sends_cookies_and_uses_nicknames(self):
        opener = self.patch({"view=mTeam": LEAGUE})
        season = self.client.season()
        self.assertEqual(season.league_name, "Example League")
        self.assertEqual(season.teams[2].label, "Nick")
        request = opener.seen[0]
        self.assertIn("/seasons/2026/segments/0/leagues/123456?", request.full_url)
        self.assertEqual(request.get_header("Cookie"), "espn_s2=s2; SWID={sw}")

    def test_public_league_sends_no_cookie(self):
        opener = self.patch({"view=mTeam": LEAGUE})
        public = EspnClient(config(tempfile.mkdtemp()))
        public.season()
        self.assertIsNone(opener.seen[-1].get_header("Cookie"))

    def test_lineups_and_starters(self):
        self.patch({"view=mBoxscore": LEAGUE})
        lineups = self.client.lineups(1, 1)
        self.assertEqual(sorted(lineups), [1, 2, 3, 4])
        self.assertIn("BENCH", {s.slot for s in lineups[1]})
        self.assertIn("IR", {s.slot for s in lineups[1]})
        starters = self.client.starters(1, 1)
        self.assertEqual(len(starters[1]), 7)
        self.assertNotIn("BENCH", {s.slot for s in starters[1]})

    def test_rosters_and_free_agents(self):
        self.patch({"view=mRoster": LEAGUE, "view=kona_player_info": LEAGUE})
        rosters = self.client.rosters(4)
        first = rosters[1][0]
        self.assertEqual((first.position, first.slot), ("QB", "QB"))
        self.assertIsNotNone(first.projected)
        self.assertEqual(first.games, 3)
        free = self.client.free_agents(4)
        self.assertEqual(len(free), 8)
        self.assertTrue(all(p.slot is None for p in free))
        self.assertTrue(all(p.percent_owned > 0 for p in free))  # entry or player ownership

    def test_free_agent_filter_header(self):
        opener = self.patch({"view=kona_player_info": {"players": []}})
        self.client.free_agents(4, limit=12)
        sent = json.loads(opener.seen[0].get_header("X-fantasy-filter"))
        self.assertEqual(sent["players"]["limit"], 12)

    def test_top_scorers(self):
        self.patch({"view=kona_player_info": LEAGUE})
        best = self.client.top_scorers(2, "QB")
        self.assertEqual([s.points for s in best], sorted((s.points for s in best), reverse=True))
        self.assertEqual(self.client.top_scorers(2, "FLEX"), [])  # no ESPN filter for it

    def test_login_errors_explain_the_cookies(self):
        error = urllib.error.HTTPError("u", 401, "Unauthorized", {}, None)
        self.patch({"view=mTeam": error})
        with self.assertRaisesRegex(EspnError, "HTTP 401.*cookies"):
            self.client.season()

    def test_other_http_errors(self):
        self.patch({"view=mTeam": urllib.error.HTTPError("u", 500, "Oops", {}, None)})
        with self.assertRaisesRegex(EspnError, r"HTTP 500\.$"):
            self.client.season()

    def test_network_errors_are_retried_then_reported(self):
        opener = self.patch({})
        with self.assertRaisesRegex(EspnError, "Could not reach ESPN"):
            self.client.season()
        self.assertEqual(len(opener.seen), 3)
        self.assertEqual(self.waits, [1.0, 3.0])

    def test_busy_server_and_timeouts_are_retried(self):
        answers = [urllib.error.HTTPError("u", 503, "Busy", {}, io.BytesIO()), TimeoutError("slow")]

        def flaky(req, timeout=None):
            if answers:
                raise answers.pop(0)
            return FakeResponse(LEAGUE)
        with mock.patch("urllib.request.urlopen", flaky):
            self.assertEqual(self.client.season().league_name, "Example League")
        self.assertEqual(self.waits, [1.0, 3.0])

    def test_finished_periods_are_cached(self):
        cached = EspnClient(config(self.tmp), cache=Path(self.tmp) / "cache")
        self.patch({"view=mBoxscore": LEAGUE})
        first = cached.lineups(1, 1, final=True)
        self.assertTrue((Path(self.tmp) / "cache" / f"{LEAGUE_ID}-{SEASON}" / "lineups-w1-p1.json").exists())
        self.patch({})  # ESPN unreachable: the cache answers
        self.assertEqual(cached.lineups(1, 1, final=True), first)
        with self.assertRaises(EspnError):
            EspnClient(config(self.tmp), cache=Path(self.tmp) / "cache", sleep=lambda s: None).lineups(2, 2, final=True)
        with self.assertRaises(EspnError):  # not final: never read from the cache
            EspnClient(config(self.tmp), cache=Path(self.tmp) / "cache", sleep=lambda s: None).lineups(1, 1)


class CurrentSeasonTest(unittest.TestCase):
    def test_reads_espns_current_season(self):
        from fantasy_report.espn import current_season
        with mock.patch("urllib.request.urlopen", fake_urlopen({"games/ffl": {"currentSeasonId": 2027}})):
            self.assertEqual(current_season(), 2027)

    def test_explains_when_it_cant(self):
        from fantasy_report.espn import current_season
        for routes in ({}, {"games/ffl": {"unexpected": True}}):
            with mock.patch("urllib.request.urlopen", fake_urlopen(routes)):
                with self.assertRaisesRegex(EspnError, "set season in league.toml"):
                    current_season()


class ParseTest(unittest.TestCase):
    def test_parse_lineups_skips_other_weeks_byes_and_unknown_slots(self):
        data = {"schedule": [
            {"matchupPeriodId": 2, "home": {"teamId": 1}},
            {"matchupPeriodId": 1, "away": None, "home": {"teamId": 1, "rosterForCurrentScoringPeriod": {"entries": [
                {"lineupSlotId": 99, "playerPoolEntry": {"player": player(1, "Odd Slot", "QB", {1: 5})}},
                {"lineupSlotId": 0, "playerPoolEntry": {"player": {"id": 2, "fullName": "No Stats"}}},
            ]}}},
        ]}
        got = parse_lineups(data, 1, 1)
        self.assertEqual([(s.name, s.position, s.points, s.projected) for s in got[1]],
                         [("No Stats", "QB", 0.0, 0.0)])
        self.assertEqual(parse_starters(data, 1, 1)[1][0].name, "No Stats")

    def test_to_starters_drops_bench_and_ir(self):
        lineups = parse_lineups(LEAGUE, 1, 1)
        self.assertEqual(len(to_starters(lineups)[1]), 7)

    def test_parse_season_defaults(self):
        season = parse_season({"teams": [{"id": 9, "owners": []}], "schedule": [{"matchupPeriodId": 1}]})
        self.assertEqual(season.league_name, "Fantasy league")
        self.assertEqual(season.teams[9].label, "Team 9")
        self.assertEqual(season.games, [])  # a schedule entry with no home team is skipped
        self.assertEqual((season.regular_season_weeks, season.seeding_rule), (99, "TOTAL_POINTS_SCORED"))

    def test_bye_games_and_completed_weeks(self):
        season = parse_season({"settings": {"scheduleSettings": {"matchupPeriodCount": 1}},
                               "schedule": [{"matchupPeriodId": 1, "winner": "HOME", "home": {"teamId": 1}},
                                            {"matchupPeriodId": 2, "winner": "HOME", "home": {"teamId": 1}}]})
        self.assertEqual((season.games[0].away_id, season.games[0].away_points), (None, 0.0))
        self.assertEqual(season.completed_weeks(), [1])  # week 2 is past the regular season

    def testteam_names(self):
        self.assertEqual(team_name({"id": 1, "name": "Given"}), "Given")
        self.assertEqual(team_name({"id": 1, "location": "Big", "nickname": "Cats"}), "Big Cats")
        self.assertEqual(team_name({"id": 3}), "Team 3")

    def test_label_falls_back_to_display_name(self):
        season = parse_season({"members": [{"id": "a", "displayName": "only_display"}],
                               "teams": [{"id": 1, "owners": ["a"]}]})
        self.assertEqual(season.teams[1].label, "only_display")

    def test_player_slots_and_missing_stats(self):
        raw = {"id": 5, "fullName": "Plain", "defaultPositionId": 99,
               "stats": [{"statSourceId": 0, "statSplitTypeId": 0, "seasonId": SEASON - 1, "appliedAverage": 9.0},
                         {"statSourceId": 0, "statSplitTypeId": 0, "seasonId": SEASON, "appliedTotal": 0.0,
                          "appliedAverage": 0.0}]}
        self.assertEqual(_player(raw, 4, SEASON, 20).slot, "BENCH")
        self.assertEqual(_player(raw, 4, SEASON, 21).slot, "IR")
        self.assertEqual(_player(raw, 4, SEASON, 77).slot, "?")
        p = _player(raw, 4, SEASON, 0)
        self.assertEqual((p.slot, p.position, p.injury, p.games, p.ros_average), ("QB", "?", "", 0, None))
        self.assertEqual(p.average, 0.0)
        self.assertIsNone(p.projected)
        self.assertEqual(p.percent_owned, 0.0)


class SeasonTest(unittest.TestCase):
    def test_undecided_week_is_not_completed(self):
        self.assertEqual(parse_season(LEAGUE).completed_weeks(), [1, 2, 3])
        self.assertIsInstance(parse_season(LEAGUE), Season)


if __name__ == "__main__":
    unittest.main()
