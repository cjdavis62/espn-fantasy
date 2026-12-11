"""Storylines: power rankings, records, close games and player stories."""
import tempfile
import unittest
from pathlib import Path

from fantasy_report import charts, output
from fantasy_report.espn import Game, RosterSpot
from fantasy_report.storylines import (
    CloseRecord,
    GameNote,
    close_games,
    player_stories,
    power_history,
    power_rankings,
    records,
    storylines,
)

LABELS = {1: "Alex", 2: "Blake", 3: "Casey", 4: "Drew"}


def game(week, home, hp, away, ap):
    return Game(week, home, hp, away, ap, "HOME" if hp > ap else "AWAY" if ap > hp else "TIE")


# Alex dominates early and fades; Drew starts cold and heats up.
GAMES = [
    game(1, 1, 140, 2, 100), game(1, 3, 90, 4, 60),
    game(2, 1, 130, 3, 95), game(2, 2, 104, 4, 101),
    game(3, 1, 80, 4, 120), game(3, 2, 99, 3, 99),
    game(4, 1, 70, 2, 110), game(4, 3, 85, 4, 126),
    Game(5, 1, 0, 2, 0, "UNDECIDED"),
]


class PowerTest(unittest.TestCase):
    def test_rankings_and_movement(self):
        rows = power_rankings(GAMES, [1, 2, 3, 4])
        self.assertEqual([r.rank for r in rows], [1, 2, 3, 4])
        by_team = {r.team_id: r for r in rows}
        self.assertGreater(by_team[4].recent, by_team[4].all_play)  # heating up
        self.assertLess(by_team[1].recent, by_team[1].all_play)     # fading
        self.assertEqual(sum(r.move for r in rows), 0)
        first_week = power_rankings(GAMES, [1])
        self.assertEqual([r.previous for r in first_week], [None] * 4)
        self.assertEqual([r.move for r in first_week], [0] * 4)

    def test_history_has_every_week(self):
        history = power_history(GAMES, [1, 2, 3, 4])
        self.assertEqual(sorted(history), [1, 2, 3, 4])
        self.assertEqual(sorted(history[4].values()), [1, 2, 3, 4])
        self.assertEqual(history[1][1], 1)  # Alex led after week 1


class RecordsTest(unittest.TestCase):
    def test_extremes(self):
        rec = records(GAMES, [1, 2, 3, 4])
        self.assertEqual((rec.highest.team_id, rec.highest.points), (1, 140))
        self.assertEqual((rec.lowest.team_id, rec.lowest.points), (4, 60))
        self.assertEqual((rec.biggest_win.team_id, rec.biggest_win.week, rec.biggest_win.margin), (4, 4, 41))
        self.assertEqual((rec.closest.team_id, rec.closest.margin), (2, 3))
        self.assertEqual((rec.most_in_loss.team_id, rec.most_in_loss.points), (4, 101))
        self.assertEqual((rec.fewest_in_win.team_id, rec.fewest_in_win.points), (3, 90))
        self.assertIsNone(records(GAMES, [5]))

    def test_byes_and_only_ties(self):
        rec = records([Game(1, 1, 90, None, 0, "HOME"), game(1, 2, 80, 3, 80)], [1])
        self.assertEqual(rec.highest.team_id, 1)
        self.assertIsNone(rec.highest.opponent_id)
        self.assertIsNone(rec.biggest_win)
        self.assertEqual(GameNote(1, 1, 90).margin, 90)

    def test_close_games(self):
        self.assertEqual(close_games(GAMES, [1, 2, 3, 4]), [CloseRecord(2, 1, 0), CloseRecord(4, 0, 1)])


def spot(pid, name, slot, points, projected=10.0, pos="WR"):
    return RosterSpot(pid, name, pos, slot, points, projected)


class PlayerTest(unittest.TestCase):
    def weekly(self):
        hot = [2, 3, 2, 20, 22, 24]       # quiet, then three big weeks
        cold = [25, 24, 26, 5, 6, 4]
        steady = [10] * 6
        weeks = {}
        for w in range(1, 7):
            spots = [spot(1, "Hot Hands", "WR", hot[w - 1]), spot(2, "Cold Feet", "WR", cold[w - 1]),
                     spot(3, "Steady Eddie", "BENCH", steady[w - 1]), spot(4, "Hurt Guy", "IR", 0, 0),
                     spot(5, "Bye Week", "BENCH", 0, 0)]
            weeks[w] = {7: [spots]}
        return weeks

    def test_player_of_the_week_hot_and_cold(self):
        of_week, hot, cold = player_stories(self.weekly())
        self.assertEqual([(p.week, p.name) for p in of_week][:3],
                         [(1, "Cold Feet"), (2, "Cold Feet"), (3, "Cold Feet")])
        self.assertEqual(of_week[-1].name, "Hot Hands")
        self.assertEqual([p.name for p in hot], ["Hot Hands"])
        self.assertEqual([p.name for p in cold], ["Cold Feet"])
        self.assertEqual((hot[0].points, hot[0].before), (22.0, 2.33))

    def test_too_few_games_for_hot_or_cold(self):
        weekly = {w: v for w, v in self.weekly().items() if w <= 3}
        _, hot, cold = player_stories(weekly)
        self.assertEqual((hot, cold), ([], []))
        self.assertEqual(player_stories({1: {7: [[spot(1, "Bench", "BENCH", 5)]]}})[0], [])


class StoryOutputTest(unittest.TestCase):
    def test_text_csv_and_chart(self):
        story = storylines(GAMES, [1, 2, 3, 4], PlayerTest().weekly())
        labels = {**LABELS, 7: "Gus"}
        text = output.storylines_text(story, labels)
        for heading in ("Power rankings", "Records this season", "Highest score:    Alex 140.0 v Blake (100.0), week 1",
                        "Biggest win:      Drew 126.0 v Casey (85.0), week 4 (by 41.0)", "Close games",
                        "Player of the week", "Heating up", "Cooling off"):
            self.assertIn(heading, text)
        tmp = Path(tempfile.mkdtemp())
        output.write_power_csv(tmp / "p.csv", story, labels)
        self.assertIn("rank_week_4", (tmp / "p.csv").read_text(encoding="utf-8"))
        self.assertGreater(charts.power_chart(tmp / "p.png", "L", 4, story, labels).stat().st_size, 1000)

    def test_quiet_season(self):
        story = storylines([Game(1, 1, 90, None, 0, "HOME"), game(1, 2, 80, 3, 80)], [1])  # a bye and a tie
        text = output.storylines_text(story, {1: "A", 2: "B", 3: "C"})
        self.assertIn("(bye), week 1", text)
        self.assertNotIn("Close games", text)
        self.assertNotIn("Player of the week", text)
        self.assertNotIn("Biggest win", text)
        story = storylines([Game(1, 1, 0, 2, 0, "UNDECIDED")], [1])
        self.assertNotIn("Records", output.storylines_text(story, {1: "A", 2: "B"}))


if __name__ == "__main__":
    unittest.main()
