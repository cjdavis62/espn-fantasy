"""Backtesting the win probabilities."""
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from fantasy_report import __main__ as cli
from fantasy_report import output
from fantasy_report.backtest import FIRST_WEEK, backtest
from fantasy_report.espn import Game, RosterSpot
from fantasy_report.outlook import SHRINK
from tests.fixtures import LEAGUE_ID, SEASON, FakeClient, build_league


def game(week, home, hp, away, ap):
    return Game(week, home, hp, away, ap, "HOME" if hp > ap else "AWAY" if ap > hp else "TIE")


# Team 1 always scores most, so every model that looks at averages should pick it.
GAMES = [game(w, 1, 130, 2, 90) if w % 2 else game(w, 2, 90, 1, 130) for w in range(1, 7)]
GAMES += [game(w, 3, 100 + w, 4, 99) for w in range(1, 7)]
GAMES += [game(6, 3, 100, 4, 100), Game(7, 1, 0, 2, 0, "UNDECIDED"), Game(5, 1, 0, None, 0, "HOME")]
GAMES += [game(5, 5, 100, 6, 90)]  # two teams whose first game is in a tested week: no history to predict from


def spot(pid, slot, projected):
    return RosterSpot(pid, f"P{pid}", "WR", slot, projected, projected)


class BacktestTest(unittest.TestCase):
    def test_scores_every_predictor(self):
        lineups = {w: {1: [spot(1, "WR", 30)], 2: [spot(2, "WR", 10)], 3: [spot(3, "WR", 20)]}
                   for w in range(FIRST_WEEK, 7)}
        bt = backtest(GAMES, list(range(1, 7)), {"WR": 1}, lineups)
        self.assertEqual(bt.weeks, [4, 5, 6])
        names = [s.name for s in bt.scored]
        self.assertEqual(names[0], "Every game 50/50")
        self.assertIn(f"Scoring model, {SHRINK:.0%} pull to league average (the outlook's)", names)
        espn = bt.scored[-1]
        self.assertTrue(espn.name.startswith("ESPN projections"))
        self.assertEqual(espn.games, 3)  # team 4 has no lineup: those games are left out of this row
        coin = bt.scored[0]
        self.assertEqual((coin.brier, coin.games), (0.25, 7))  # the tie and the unplayed game are left out
        self.assertEqual(next(s for s in bt.scored if s.name.startswith("Scoring model, 0%")).games, 6)
        no_pull = next(s for s in bt.scored if s.name.startswith("Scoring model, 0%"))
        self.assertLess(no_pull.brier, 0.25)   # averages do predict this made-up league
        self.assertEqual(no_pull.favourite_won, 1.0)
        self.assertAlmostEqual(sum(c.games for c in bt.calibration), 6)

    def test_without_lineups_or_enough_weeks(self):
        bt = backtest(GAMES, list(range(1, 7)))
        self.assertFalse(any(s.name.startswith("ESPN") for s in bt.scored))
        self.assertIsNone(backtest(GAMES, [1, 2, 3]))

    def test_text(self):
        text = output.backtest_text(backtest(GAMES, list(range(1, 7))))
        self.assertIn("predicted weeks 4-6", text)
        self.assertIn("Calibration", text)
        self.assertIn("week 4,", output.backtest_text(backtest(GAMES, [1, 2, 3, 4])).replace("week 4 ", "week 4,"))


class BacktestCommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "league.toml").write_text(f"league_id = {LEAGUE_ID}\nseason = {SEASON}\n", encoding="utf-8")
        self.client = FakeClient()
        patcher = mock.patch("fantasy_report.__main__.EspnClient", self.client)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cli(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["backtest", "--config", str(self.tmp / "league.toml"), *argv])
        return out.getvalue()

    def test_too_early_in_the_season(self):
        self.assertIn("Not enough finished weeks", self.run_cli())  # the fake league has 3 finished weeks

    def test_with_enough_weeks(self):
        league = build_league()
        for g in league["schedule"]:
            if g["matchupPeriodId"] == 4:   # play week 4 too
                g["home"]["totalPoints"], g["away"]["totalPoints"], g["winner"] = 100.0, 90.0, "HOME"
        self.client.league = league
        text = self.run_cli()
        self.assertIn("predicted week 4", text)
        self.assertIn("ESPN projections", text)
        self.assertNotIn("ESPN projections", self.run_cli("--skip-positions"))


if __name__ == "__main__":
    unittest.main()
