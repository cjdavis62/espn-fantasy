"""My team: finding your team, start/sit, the matchup, and the command-line task."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from fantasy_report import __main__ as cli
from fantasy_report import output
from fantasy_report.app import _kind
from fantasy_report.config import ConfigError
from fantasy_report.espn import Game, Player, Season, Team, parse_season
from fantasy_report.myteam import build_my_team, find_team, matchup_week, opponent, start_sit
from fantasy_report.trades import suggest_trades
from tests.fixtures import LEAGUE, LEAGUE_ID, SEASON, FakeClient, build_league

SLOTS = {"QB": 1, "WR": 2, "FLEX": 1}


def player(pid, name, pos, slot, proj, injury="ACTIVE"):
    return Player(pid, name, pos, slot, proj, proj, 50.0, injury)


class FindTeamTest(unittest.TestCase):
    def setUp(self):
        self.teams = parse_season(LEAGUE).teams

    def test_by_display_name_or_full_name(self):
        self.assertEqual(find_team(self.teams, "USER2").team_id, 2)
        self.assertEqual(find_team(self.teams, " casey example ").team_id, 3)

    def test_unknown_or_missing_manager_lists_owners(self):
        with self.assertRaisesRegex(ConfigError, r"No team belongs to 'Nobody'.*Alex Example \(user1\)"):
            find_team(self.teams, "Nobody")
        with self.assertRaisesRegex(ConfigError, "No manager is set"):
            find_team(self.teams, "")
        self.assertFalse(Team(1, "T", "", "L").is_managed_by(""))


class StartSitTest(unittest.TestCase):
    def test_bench_players_who_project_higher_start(self):
        roster = [player(1, "Arm", "QB", "QB", 18), player(2, "Slow Hands", "WR", "WR", 4),
                  player(3, "Steady", "WR", "WR", 11), player(4, "Hot Bench", "WR", "BENCH", 15),
                  player(5, "Flex Back", "RB", "FLEX", 3), player(6, "Bench Back", "RB", "BENCH", 9),
                  player(7, "Hurt", "WR", "IR", 30)]
        best, changes, warnings = start_sit(roster, {"QB": 1, "WR": 2, "RB": 0, "FLEX": 1})
        self.assertEqual({p.name for _, p in best}, {"Arm", "Hot Bench", "Steady", "Bench Back"})
        self.assertEqual([(c.start.name, c.sit.name, c.gain) for c in changes],
                         [("Hot Bench", "Slow Hands", 11.0), ("Bench Back", "Flex Back", 6.0)])
        self.assertEqual(warnings, [])

    def test_warnings_for_out_and_unprojected_starters(self):
        roster = [player(1, "Arm", "QB", "QB", 0, injury="OUT"), player(2, "Bye Guy", "WR", "WR", None),
                  player(3, "Backup Arm", "QB", "BENCH", 12)]
        _, changes, warnings = start_sit(roster, SLOTS)
        self.assertEqual(warnings, ["Arm (QB) is out", "Bye Guy (WR) has no projection this week (bye?)"])
        self.assertEqual(changes[0].start.name, "Backup Arm")

    def test_more_starts_than_sits(self):
        roster = [player(1, "Bench Arm", "QB", "BENCH", 12), player(2, "Bench Hands", "WR", "BENCH", 8)]
        _, changes, _ = start_sit(roster, SLOTS)
        self.assertEqual(changes, [])  # empty slots: nobody to sit


class MatchupTest(unittest.TestCase):
    def test_opponent_this_week_and_byes(self):
        season = parse_season(LEAGUE)
        self.assertEqual(matchup_week(season), 4)
        self.assertEqual((opponent(season, 1), opponent(season, 2)), (2, 1))
        bye = Season("L", {}, [Game(4, 1, 0, None, 0, "UNDECIDED")], 4, {4: [4]}, current_period=4)
        self.assertIsNone(opponent(bye, 1))
        off_schedule = Season("L", {}, [], 4, {1: [1]}, current_period=9)
        self.assertEqual(matchup_week(off_schedule), 9)
        self.assertIsNone(matchup_week(Season("L", {}, [], 4, {})))

    def test_build_my_team_with_and_without_an_opponent(self):
        season = parse_season(LEAGUE)
        rosters = FakeClient().rosters(4)
        mine = build_my_team(season.teams[2], season, rosters, spread=20.0)
        self.assertEqual(mine.matchup.opponent_id, 1)
        self.assertGreater(mine.matchup.win_probability, 0)
        self.assertLess(mine.matchup.win_probability, 1)
        self.assertEqual(len(mine.lineup), 7)
        labels = {t.team_id: t.label for t in season.teams.values()}
        text = output.myteam_text(mine, labels)
        self.assertIn("Matchup: v Alex", text)
        self.assertIn("No free agent improves this lineup.", text)
        lone = Season("L", season.teams, [], 4, {4: [4]}, season.lineup_slots, current_period=4)
        alone = build_my_team(season.teams[2], lone, rosters, spread=20.0)
        self.assertIsNone(alone.matchup)
        alone.changes = []
        text = output.myteam_text(alone, labels)
        self.assertNotIn("Matchup", text)
        self.assertIn("Lineup: already the best by projection", text)
        data = output.myteam_json(alone, labels)
        self.assertIsNone(data["matchup"])
        self.assertIsNone(data["outlook"])


class TeamTradesTest(unittest.TestCase):
    def test_trades_for_one_team_have_different_partners(self):
        def p(pid, pos, ppg):
            return Player(pid, f"P{pid}", pos, "BENCH", ppg, ppg, 50.0, "ACTIVE", ros_average=ppg, games=7)
        rosters = {1: [p(1, "RB", 15), p(2, "RB", 14), p(3, "WR", 6)],
                   2: [p(4, "WR", 15), p(5, "WR", 14), p(6, "RB", 6)],
                   3: [p(7, "WR", 15), p(8, "WR", 14), p(9, "RB", 6)]}
        free = [p(90, "RB", 5), p(91, "WR", 5)]
        trades = suggest_trades(rosters, free, {"RB": 1, "WR": 1}, count=3, team=1)
        self.assertEqual([t.a.team_id for t in trades], [1, 1])
        self.assertEqual({t.b.team_id for t in trades}, {2, 3})


class MyTeamTaskTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "league.toml").write_text(
            f'league_id = {LEAGUE_ID}\nseason = {SEASON}\nmanager = "Blake Example"\n', encoding="utf-8")
        self.client = FakeClient()
        patcher = mock.patch("fantasy_report.__main__.EspnClient", self.client)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cli(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["myteam", "--config", str(self.tmp / "league.toml"), "--seed", "1", *argv])
        return out.getvalue()

    def test_my_week(self):
        printed = self.run_cli()
        folder = self.tmp / "out" / str(SEASON) / "myteam-week4"
        data = json.loads((folder / "myteam.json").read_text(encoding="utf-8"))
        self.assertEqual((data["team"], data["week"], data["matchup"]["opponent"]), ("Blake", 4, "Alex"))
        self.assertIn(data["outlook"]["status"], {"", "clinched", "eliminated", "win and in", "needs a win and help"})
        self.assertEqual(len(data["lineup"]), 7)
        self.assertEqual([p["slot"] for p in data["lineup"]], ["QB", "RB", "WR", "TE", "K", "D/ST", "FLEX"])
        self.assertIn("Blake (Team Blake): week 4", (folder / "summary.txt").read_text(encoding="utf-8"))
        self.assertIn(f"Saved to {folder.resolve()}", printed)
        self.assertEqual(_kind(folder.name), "myteam")

    def test_manager_flag_wins_and_unknown_manager_fails(self):
        self.run_cli("--manager", "user3")
        self.assertEqual(json.loads((self.tmp / "out" / str(SEASON) / "myteam-week4" / "myteam.json").read_text(
            encoding="utf-8"))["team"], "Casey")
        with self.assertRaisesRegex(SystemExit, "No team belongs to 'ghost'"):
            self.run_cli("--manager", "ghost")

    def test_pickups_and_changes_show_in_the_text(self):
        league = build_league()
        team = next(t for t in league["teams"] if t["id"] == 2)
        bench = next(e for e in team["roster"]["entries"] if e["lineupSlotId"] == 20)
        starter = next(e for e in team["roster"]["entries"] if e["lineupSlotId"] == 2)
        bench["lineupSlotId"], starter["lineupSlotId"] = 2, 20  # start the worse RB
        for stat in bench["playerPoolEntry"]["player"]["stats"] + starter["playerPoolEntry"]["player"]["stats"]:
            stat["appliedTotal"] = 0.0 if stat in bench["playerPoolEntry"]["player"]["stats"] else 25.0
        self.client.league = league
        text = self.run_cli()
        self.assertIn("with these changes", text)
        self.assertIn("Start ", text)


if __name__ == "__main__":
    unittest.main()


class TradeDeadlineTest(unittest.TestCase):
    def test_note_only_after_the_deadline(self):
        self.assertEqual(Season("L", {}, [], 1, {}).trade_note(), "")          # no deadline set
        dec_1 = 1764590400000                                                  # 2025-12-01, ms
        self.assertEqual(Season("L", {}, [], 1, {}, trade_deadline=dec_1).trade_note(now=dec_1 / 1000 - 60), "")
        note = Season("L", {}, [], 1, {}, trade_deadline=dec_1).trade_note(now=dec_1 / 1000 + 60)
        self.assertRegex(note, r"^The league's trade deadline \((Nov 30|Dec 1)\) has passed\.$")

    def test_suggestions_and_my_team_skip_trades_after_it(self):
        league = build_league()
        league["settings"]["tradeSettings"] = {"deadlineDate": 1000}   # long past
        client = FakeClient(league=league)
        tmp = Path(tempfile.mkdtemp())
        (tmp / "league.toml").write_text(
            f'league_id = {LEAGUE_ID}\nseason = {SEASON}\nmanager = "Blake Example"\n', encoding="utf-8")
        with mock.patch("fantasy_report.__main__.EspnClient", client), redirect_stdout(io.StringIO()):
            cli.main(["suggestions", "--config", str(tmp / "league.toml"), "--skip-positions"])
            cli.main(["myteam", "--config", str(tmp / "league.toml"), "--seed", "1"])
        folder = tmp / "out" / str(SEASON)
        data = json.loads((folder / "suggestions-week4" / "suggestions.json").read_text(encoding="utf-8"))
        self.assertEqual(data["trades"], [])
        self.assertIn("trade deadline", data["trade_note"])
        self.assertIn("trade deadline", (folder / "suggestions-week4" / "summary.txt").read_text(encoding="utf-8"))
        mine = json.loads((folder / "myteam-week4" / "myteam.json").read_text(encoding="utf-8"))
        self.assertEqual((mine["trades"], "trade deadline" in mine["trade_note"]), ([], True))
        self.assertIn("trade deadline", (folder / "myteam-week4" / "summary.txt").read_text(encoding="utf-8"))
