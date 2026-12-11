"""Text, tables and charts for cases a small league rarely produces: example seasons,
unproven bounds, trades, injuries without a replacement, and empty results."""
import csv
import json
import tempfile
import unittest
from pathlib import Path

import matplotlib.pyplot as plt

from fantasy_report import charts, output, text
from fantasy_report.espn import Player, RosterSpot, Team
from fantasy_report.lineups import InjuryCost, InjuryLoss, LineupCalls, StarterInjury, WeekCall
from fantasy_report.schedules import ExampleSeason, ExampleWeek, ScheduleOdds, StandingsFit
from fantasy_report.stats import PositionTable, Record, TeamSummary
from fantasy_report.suggestions import Suggestion
from fantasy_report.trades import Side, Trade, reason

LABELS = {1: "Alex", 2: "Blake", 3: "Casey"}
TEAMS = {t: Team(t, f"Team {name}", f"user{t}", name) for t, name in LABELS.items()}


def odds(team_id, actual, best, worst, proven=True, dist=(0.5, 0.3, 0.2)):
    return ScheduleOdds(team_id, actual, best, proven, worst, proven, 0.6, 0.4, 1.8, list(dist))


EXAMPLE = ExampleSeason(
    team_id=3, actual_rank=3, share=0.0, record="2-1", actual_record="1-2", runner_up_id=1,
    runner_up_record="2-1",
    weeks=[ExampleWeek(1, 1, 90.0, 80.0, "W"), ExampleWeek(2, None, 70.0, None, "-"),
           ExampleWeek(3, 2, 85.5, 99.0, "L"), ExampleWeek(4, 2, 100.0, 60.0, "W")])

FIT = StandingsFit(log_likelihood=-3.2, typical=-2.1, p_value=0.004, most_surprising=3, most_surprising_share=0.002)


def player(pid, name, pos, proj=10.0, avg=9.0, slot=None):
    return Player(pid, name, pos, slot, proj, avg, 12.5, "")


def spot(pid, name, pos, slot, points):
    return RosterSpot(pid, name, pos, slot, points, points)


class FormattingTest(unittest.TestCase):
    def test_ordinals(self):
        self.assertEqual([text.ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 23, 111)],
                         ["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "23rd", "111th"])

    def test_verdicts(self):
        verdicts = [StandingsFit(0, 0, p, 1, 0.5).verdict for p in (0.001, 0.03, 0.1, 0.5)]
        self.assertEqual(verdicts, ["very unusual", "unusual", "a bit unusual", "typical"])

    def test_example_season_text(self):
        self.assertIn("never came up in the random schedules", text.example_headline(EXAMPLE, LABELS))
        rare = ExampleSeason(**{**EXAMPLE.__dict__, "share": 0.004})
        common = ExampleSeason(**{**EXAMPLE.__dict__, "share": 0.25, "runner_up_record": "1-2"})
        self.assertIn("0.40% of random schedules", text.example_headline(rare, LABELS))
        self.assertIn("25% of random schedules", text.example_headline(common, LABELS))
        self.assertIn("(same record; first place goes on total points)", text.example_runner_up(EXAMPLE, LABELS))
        self.assertNotIn("same record", text.example_runner_up(common, LABELS))
        self.assertIn("Wk2 bye", text.example_games(EXAMPLE, LABELS))
        lines = output.example_lines(EXAMPLE, LABELS)
        self.assertIn("  Week  2  bye (70.0 pts)", lines)
        self.assertTrue(any("Week  1  W  Casey" in line for line in lines))

    def test_fit_lines(self):
        self.assertIn("under 1% of schedules", output.fit_lines(FIT, LABELS)[1])
        common = StandingsFit(-1, -1, 0.5, 1, 0.3)
        self.assertIn("(30% of schedules)", output.fit_lines(common, LABELS)[1])

    def test_schedules_text_with_everything(self):
        rows = [odds(1, 1, 1, 2), odds(2, 2, 1, 3, proven=False), odds(3, 3, 1, 3)]
        text = output.schedules_text(rows, LABELS, 500, 2, FIT, EXAMPLE)
        self.assertIn("Playoffs", text)
        self.assertIn("?: found by search", text)
        self.assertIn("Log-likelihood", text)
        self.assertIn("Least likely first place: Casey", text)
        plain = output.schedules_text(rows[:1], LABELS, 500, 0)
        self.assertNotIn("Playoffs", plain)
        self.assertNotIn("?: found", plain)


class TablesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def read(self, name):
        with (self.tmp / name).open(encoding="utf-8") as f:
            return list(csv.reader(f))

    def test_positions_csv_skips_teams_without_lineups(self):
        rows = [TeamSummary(TEAMS[t], Record(1, 1), Record(2, 2), 1.0, 90.0, 0.0) for t in (1, 2)]
        table = PositionTable(["QB"], {1: {"QB": 20.0}}, {"QB": 20.0})
        output.write_positions_csv(self.tmp / "p.csv", table, rows)
        self.assertEqual([r[0] for r in self.read("p.csv")], ["team", "Alex"])

    def test_empty_consistency_csv(self):
        output.write_consistency_csv(self.tmp / "c.csv", [], LABELS)
        self.assertEqual(self.read("c.csv"), [["team", "average", "spread", "low", "high"]])

    def test_lineup_calls_with_injuries_but_no_replacement(self):
        hurt = StarterInjury(2, "Hurt Arm", "QB", 1.0, False)
        calls = [LineupCalls(1, [WeekCall(2, 50.0, 50.0, [], [])]),
                 LineupCalls(2, [WeekCall(2, 40.0, 55.0, [], [spot(9, "Bench Guy", "RB", "BENCH", 15.0)])])]
        cost = {1: InjuryCost(0.0, 0.0, [InjuryLoss(hurt, "", 0.0, 0.0)])}
        output.write_lineup_calls_csv(self.tmp / "l.csv", calls, LABELS, {1: [hurt]}, cost)
        rows = {r[0]: r for r in self.read("l.csv")}
        self.assertEqual(rows["Alex"][-1], "Wk 2: Hurt Arm QB (out, 1.0 pts)")
        text = output.lineup_calls_text(calls, LABELS, {1: [hurt]}, cost)
        self.assertIn("Costliest call: Blake, Wk 2: left Bench Guy (15.0) on the bench, left 15.0", text)
        perfect = [LineupCalls(1, [WeekCall(2, 50.0, 50.0, [], [])])]
        self.assertNotIn("Costliest", output.lineup_calls_text(perfect, LABELS))

    def test_suggestions_and_trades(self):
        add, drop = player(1, "New Guy", "WR"), player(2, "Old Guy", "WR", slot="BENCH")
        suggestions = {1: [Suggestion(1, add, drop, 3.0, 1.5, "WR rank 3 of 3 (-2.0/wk vs league)", 1.9),
                           Suggestion(1, add, None, 1.0, 0.0, "")],
                       2: [], 99: [Suggestion(99, add, None, 1.0, 1.0, "")]}  # 99: not a team any more
        trade = Trade(Side(1, [player(3, "Got One", "RB")], [player(4, "Gave One", "WR"), player(5, "Gave Two", "TE")],
                           2.5, {"RB": 4.0, "WR": -1.5}, open_spot=True),
                      Side(2, [player(4, "Gave One", "WR"), player(5, "Gave Two", "TE")], [player(3, "Got One", "RB")],
                           1.2, {"WR": 3.0}, drop=player(6, "Cut Guy", "K")))
        text = output.write_suggestions(self.tmp, "Example League", 5, suggestions, TEAMS, [trade])
        self.assertIn("1. Alex and Blake", text)
        self.assertIn("Alex gets Got One (RB); frees a roster spot", text)
        self.assertIn("Blake gets Gave One (WR) + Gave Two (TE); drops Cut Guy", text)
        self.assertIn("No free agent improves this lineup.", text)
        self.assertIn("+ New Guy (WR), drop Old Guy: +1.9/wk (this week +3.0, rest of season +1.5/game)", text)
        self.assertIn("over this week only (the season's last)", text)
        data = json.loads((self.tmp / "suggestions.json").read_text(encoding="utf-8"))
        self.assertIsNone(data["teams"][0]["suggestions"][1]["drop"])
        self.assertEqual(data["teams"][0]["suggestions"][0]["gain"], 1.9)
        self.assertEqual(data["trades"][0]["sides"][0]["by_position"], {"RB": 4.0, "WR": -1.5})
        self.assertEqual(reason(trade.a, "Alex"), "Alex: RB +4.0, WR -1.5 per game, +2.5 overall")
        no_trades = output.write_suggestions(self.tmp, "L", 5, {}, TEAMS, periods_left=3)
        self.assertIn("over the 3 weeks left", no_trades)
        self.assertIn("No trade passes every check this week.", no_trades)


class ChartsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def assertImage(self, path):
        self.assertTrue(path.is_file())
        self.assertGreater(path.stat().st_size, 1000)

    def test_schedule_chart_with_rare_cells_and_notes(self):
        rows = [odds(1, 1, 1, 3, dist=(0.9, 0.1, 0.0)),
                odds(2, 2, 1, 3, proven=False, dist=(0.004, 0.996, 0.0)),  # <1% and a never-drawn worst
                odds(3, 3, 1, 3, dist=(0.0, 0.0, 1.0))]
        self.assertImage(charts.schedule_chart(self.tmp / "s.png", "L", 3, rows, LABELS, 100, 2, FIT, EXAMPLE))
        self.assertImage(charts.schedule_chart(self.tmp / "s2.png", "L", 3, rows, LABELS, 100, 0))
        self.assertImage(charts.schedule_chart(self.tmp / "s3.png", "L", 3, rows, LABELS, 100, 3))

    def test_weekly_report_without_positions(self):
        rows = [TeamSummary(TEAMS[t], Record(t, 3 - t), Record(4, 2), 1.5, 90.0 + t, t - 2.0) for t in (1, 2, 3)]
        self.assertImage(charts.weekly_report(self.tmp / "r.png", "L", 3, rows, None))
        self.assertImage(charts.weekly_report(self.tmp / "r2.png", "L", 3, rows, PositionTable([], {}, {})))

    def test_lineup_chart_with_hurt_starters_but_no_injury_cost(self):
        hurt = {1: [StarterInjury(2, "Hurt Arm", "QB", 1.0, True)]}
        perfect = [LineupCalls(t, [WeekCall(2, 50.0, 50.0, [], [])]) for t in (1, 2)]
        self.assertImage(charts.lineup_calls_chart(self.tmp / "l.png", "L", 3, perfect, LABELS, hurt, None))

    def test_save_without_footnote(self):
        fig = plt.figure()
        self.assertImage(charts._save(fig, self.tmp / "f.png", "L", 3, 4.0))


if __name__ == "__main__":
    unittest.main()
