"""Playoff outlook: simulating the rest of the regular season."""
import tempfile
import unittest
from pathlib import Path

from fantasy_report import charts, output
from fantasy_report.espn import Game
from fantasy_report.outlook import MIN_SPREAD, TeamOutlook, playoff_outlook

LABELS = {1: "Alex", 2: "Blake", 3: "Casey", 4: "Drew"}


def season(*weeks):
    """Games from (week, home, home points, away, away points) rows; points None = not played yet."""
    games = []
    for week, home, hp, away, ap in weeks:
        if hp is None:
            games.append(Game(week, home, 0.0, away, 0.0, "UNDECIDED"))
        else:
            games.append(Game(week, home, hp, away, ap, "HOME" if hp > ap else "AWAY" if ap > hp else "TIE"))
    return games


# Two weeks played, two to go; two of four teams make the playoffs.
GAMES = season(
    (1, 1, 120, 2, 80), (1, 3, 100, 4, 90),
    (2, 1, 110, 3, 95), (2, 2, 85, 4, 106),
    (3, 1, None, 4, None), (3, 2, None, 3, None),
    (4, 1, None, 2, None), (4, 3, None, 4, None),
)


class OutlookTest(unittest.TestCase):
    def test_odds_add_up_and_follow_strength(self):
        o = playoff_outlook(GAMES, [1, 2], 4, 2, simulations=4000, seed=1)
        self.assertEqual(o.weeks_left, [3, 4])
        self.assertEqual([t.team_id for t in o.teams], [1, 4, 3, 2])  # current standings: wins, then points
        self.assertAlmostEqual(sum(t.playoff_odds for t in o.teams), 2.0)
        self.assertAlmostEqual(sum(t.first_odds for t in o.teams), 1.0)
        for t in o.teams:
            self.assertAlmostEqual(sum(t.finish), 1.0)
            self.assertGreaterEqual(t.projected_wins, t.wins)
            self.assertLessEqual(t.projected_wins, t.wins + 2)
        alex, blake = o.team(1), o.team(2)
        self.assertGreater(alex.playoff_odds, 0.8)   # 2-0, highest scorer
        self.assertLess(blake.playoff_odds, 0.2)     # 0-2, lowest scorer
        self.assertEqual((alex.next_opponent, blake.next_opponent), (4, 3))
        self.assertGreaterEqual(alex.if_win, alex.if_lose)

    def test_season_over_gives_final_standings(self):
        o = playoff_outlook(GAMES, [1, 2], 2, 2, simulations=500)
        self.assertEqual((o.weeks_left, o.simulations), ([], 1))
        self.assertEqual([t.playoff_odds for t in o.teams], [1.0, 1.0, 0.0, 0.0])
        self.assertEqual([t.next_opponent for t in o.teams], [None] * 4)
        self.assertIsNone(o.teams[0].if_win)
        self.assertEqual([output.outlook_status(t) for t in o.teams],
                         ["clinched", "clinched", "eliminated", "eliminated"])

    def test_byes_ties_and_a_short_history(self):
        games = season((1, 1, 90, 2, 90), (1, 3, 100, None, 0), (2, 1, None, 3, None), (2, 2, None, None, None))
        o = playoff_outlook(games, [1], 2, 0, simulations=300, seed=2)
        self.assertEqual(o.team(1).wins, 0.5)         # tied
        self.assertEqual(o.team(3).wins, 0.0)         # a bye isn't a win
        self.assertIsNone(o.team(2).next_opponent)    # bye next week
        self.assertIsNone(o.team(2).if_win)
        self.assertEqual(o.team(1).playoff_odds, 1.0)  # no playoff cut: everyone is "in"
        self.assertGreater(MIN_SPREAD, 0)

    def test_nothing_played_yet(self):
        o = playoff_outlook(season((1, 1, None, 2, None)), [], 1, 1, simulations=200, seed=3)
        self.assertAlmostEqual(o.team(1).playoff_odds + o.team(2).playoff_odds, 1.0)


def outlook_row(team_id, odds, if_win, if_lose, opponent=2):
    return TeamOutlook(team_id, 5, 500.0, 6.0, odds, 0.1, [odds, 1 - odds, 0, 0], opponent, if_win, if_lose)


class OutlookOutputTest(unittest.TestCase):
    def test_statuses(self):
        self.assertEqual(output.outlook_status(outlook_row(1, 0.6, 1.0, 0.2)), "win and in")
        self.assertEqual(output.outlook_status(outlook_row(1, 0.3, 0.6, 0.0)), "needs a win and help")
        self.assertEqual(output.outlook_status(outlook_row(1, 0.5, 0.8, 0.3)), "")
        self.assertEqual(output.outlook_status(outlook_row(1, 0.5, None, None)), "")

    def test_text_csv_and_charts(self):
        tmp = Path(tempfile.mkdtemp())
        one_week = playoff_outlook(GAMES[:6], [1, 2], 3, 2, simulations=300, seed=4)
        text = output.outlook_text(one_week, LABELS)
        self.assertIn("300 simulations of week 3; top 2 make the playoffs", text)
        self.assertIn("If win", text)
        two_weeks = playoff_outlook(GAMES, [1, 2], 4, 0, simulations=300, seed=4)
        self.assertIn("weeks 3-4; top 4 make", output.outlook_text(two_weeks, LABELS))
        over = playoff_outlook(GAMES, [1, 2], 2, 2)
        self.assertIn("the regular season is over", output.outlook_text(over, LABELS))
        output.write_outlook_csv(tmp / "o.csv", one_week, LABELS)
        self.assertIn("playoff_pct_if_win", (tmp / "o.csv").read_text(encoding="utf-8"))
        for name, o in (("a.png", one_week), ("b.png", two_weeks), ("c.png", over)):
            self.assertGreater(charts.outlook_chart(tmp / name, "L", 2, o, LABELS).stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()


class RootingTest(unittest.TestCase):
    """Six teams, one week left, top three make it. Team 1 is in; five teams chase two spots, so
    other games matter: a rival's loss helps."""

    GAMES = season(
        (1, 1, 150, 2, 60), (1, 3, 140, 4, 70), (1, 5, 101, 6, 99),
        (2, 1, 150, 3, 60), (2, 4, 140, 5, 70), (2, 2, 101, 6, 99),
        (3, 1, None, 4, None), (3, 2, None, 5, None), (3, 3, None, 6, None),
    )

    def test_rooting_guide_names_the_games_that_matter(self):
        o = playoff_outlook(self.GAMES, [1, 2], 3, 3, simulations=3000, seed=5)
        for t in o.teams:
            for r in t.rooting:
                self.assertNotIn(t.team_id, (r.root_for, r.against))  # never its own game
                self.assertGreaterEqual(r.swing, 0.02)
                self.assertEqual(r.week, 3)
        contender = next(t for t in o.teams if 0 < t.playoff_odds < 1 and t.rooting)
        self.assertGreater(contender.rooting[0].odds_if, contender.rooting[0].odds_otherwise)
        self.assertEqual(sorted(contender.rooting, key=lambda r: -r.swing), contender.rooting)

    def test_path_sentences(self):
        labels = {i: f"T{i}" for i in range(1, 7)}
        o = playoff_outlook(self.GAMES, [1, 2], 3, 3, simulations=3000, seed=5)
        for t in o.teams:
            text = output.path_text(t, labels)
            self.assertTrue(text.endswith("."))
        lines = output.paths_text(o, labels)
        self.assertTrue(lines[1].startswith("Path to the playoffs (week 3)"))
        self.assertIn("Path to the playoffs", output.outlook_text(o, labels))
        self.assertEqual(output.paths_text(playoff_outlook(GAMES, [1, 2], 2, 2), LABELS), [])

    def test_every_kind_of_path(self):
        from fantasy_report.outlook import RootFor
        labels = {1: "A", 2: "B", 3: "C", 4: "D"}
        root = [RootFor(3, 3, 4, 0.9, 0.5)]
        self.assertEqual(output.path_text(outlook_row(1, 1.0, 1.0, 1.0), labels), "Clinched.")
        self.assertEqual(output.path_text(outlook_row(1, 0.0, 0.0, 0.0), labels), "Eliminated.")
        self.assertEqual(output.path_text(outlook_row(1, 0.4, None, None), labels), "40% to make the playoffs.")
        self.assertEqual(output.path_text(outlook_row(1, 0.6, 1.0, 0.2), labels), "In with a win; 20% with a loss.")
        self.assertEqual(output.path_text(outlook_row(1, 0.5, 1.0, 0.0), labels), "Win and in; out with a loss.")
        self.assertEqual(output.path_text(outlook_row(1, 0.3, 0.6, 0.0), labels),
                         "Must win: 60% with a win, out with a loss.")
        row = TeamOutlook(1, 5, 500.0, 6.0, 0.5, 0.1, [0.5, 0.5, 0, 0], 2, 0.8, 0.3, root)
        self.assertEqual(output.path_text(row, labels),
                         "80% with a win, 30% with a loss. Root for C over D (50% -> 90%).")
