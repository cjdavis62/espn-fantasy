"""Edge cases in the analysis code: byes, tiny leagues, unfillable slots and crowded trade markets."""
import random
import unittest

from fantasy_report.espn import Game, Player, RosterSpot, Starter, WeekScore, _season_average
from fantasy_report.lineups import (
    InjuryCost,
    LineupCalls,
    StarterInjury,
    WeekCall,
    best_unrostered,
    describe,
    injury_points,
)
from fantasy_report.schedules import _League, _search, _Shuffle, randomize, simulate
from fantasy_report.stats import assign_positions, consistency, schedule_strength, schedule_swap, weekly_scores
from fantasy_report.suggestions import best_lineup, waiver_suggestions
from fantasy_report.trades import suggest_trades


def spot(pid, name, pos, slot, points):
    return RosterSpot(pid, name, pos, slot, points, points)


# Three teams: one sits out each week.
BYE_GAMES = [Game(1, 1, 100, 2, 90, "HOME"), Game(1, 3, 80, None, 0, "HOME"),
             Game(2, 2, 70, 3, 95, "AWAY"), Game(2, 1, 60, None, 0, "HOME"),
             Game(3, 3, 85, 1, 75, "HOME"), Game(3, 2, 88, None, 0, "HOME")]


class ByeWeekTest(unittest.TestCase):
    def test_stats_with_byes(self):
        scores = weekly_scores(BYE_GAMES, [1, 2, 3])
        self.assertEqual(scores[1], {1: 100, 2: 90, 3: 80})
        grid = schedule_swap(BYE_GAMES, [1, 2, 3])
        self.assertEqual(sum(grid[1][1].__dict__.values()), 2)  # two games, one bye
        strength = {r.team_id: r for r in schedule_strength(BYE_GAMES, [1, 2, 3])}
        self.assertEqual(strength[1].faced, (90 + 85) / 2)
        self.assertEqual({r.team_id for r in consistency(BYE_GAMES, [1, 2, 3])}, {1, 2, 3})

    def test_randomizer_with_byes_and_example(self):
        result = randomize(weekly_scores(BYE_GAMES, [1, 2, 3]), BYE_GAMES, [1, 2, 3], simulations=300, seed=1)
        self.assertEqual(len(result.odds), 3)
        if result.example:
            self.assertIn("-", {w.result for w in result.example.weeks})

    def test_too_small_to_randomize(self):
        result = randomize({1: {1: 50.0}}, [Game(1, 1, 50, None, 0, "HOME")], [1], simulations=10)
        self.assertEqual((result.odds, result.fit), ([], None))


class SearchTest(unittest.TestCase):
    def setUp(self):
        rng = random.Random(9)
        teams, weeks = list(range(1, 9)), list(range(1, 8))
        self.games = []
        for w in weeks:
            order = teams[:]
            rng.shuffle(order)
            self.games += [Game(w, order[k], rng.uniform(60, 140), order[k + 1], rng.uniform(60, 140), "HOME")
                           for k in range(0, 8, 2)]
        self.weeks = weeks
        self.scores = weekly_scores(self.games, weeks)

    def test_short_searches_still_give_valid_bounds(self):
        rows = simulate(self.scores, self.games, self.weeks, simulations=1, seed=2, search_restarts=1, search_steps=1)
        for o in rows:
            self.assertLessEqual(o.best_rank, o.actual_rank)
            self.assertGreaterEqual(o.worst_rank, o.actual_rank)

    def test_search_gives_up_at_an_impossible_target(self):
        league = _League(self.scores, self.weeks)
        maker = _Shuffle(league, self.games)
        rank, state = _search(league, maker, 0, 1, -1, random.Random(1), restarts=2, steps=3)
        self.assertGreaterEqual(rank, 0)
        self.assertEqual(sorted(state), list(range(league.n)))
        rank, _ = _search(league, maker, 0, -1, 99, random.Random(1), restarts=2, steps=3)
        self.assertLess(rank, league.n)


class LineupEdgeTest(unittest.TestCase):
    def test_describe_every_kind_of_week(self):
        a, b = spot(1, "Starter", "WR", "WR", 3.0), spot(2, "Benched", "WR", "BENCH", 18.0)
        self.assertEqual(describe(WeekCall(5, 3, 18, [a], [b], True)),
                         "Wk 5: started Starter (3.0) over Benched (18.0), left 15.0 and the game")
        self.assertEqual(describe(WeekCall(5, 3, 18, [], [b])), "Wk 5: left Benched (18.0) on the bench, left 15.0")
        self.assertEqual(describe(WeekCall(5, 3, 3, [a], [])), "Wk 5: started Starter (3.0), left 0.0")

    def test_calls_without_weeks(self):
        call = LineupCalls(1, [])
        self.assertEqual((call.per_week, call.efficiency, call.worst), (0.0, 1.0, None))

    def test_every_top_scorer_rostered(self):
        weekly = {1: {7: [[spot(5, "Taken", "QB", "QB", 20)]]}}
        self.assertEqual(best_unrostered(weekly, {}, {(1, "QB"): [WeekScore(5, "Taken", "QB", 20)]}), {})

    def test_hurt_starter_dropped_with_nobody_to_bring_in(self):
        # The league counts one RB, but two started: the best lineup drops one and brings in nobody.
        hurt = StarterInjury(1, "Extra Back", "RB", 2.0, False)
        call = LineupCalls(7, [WeekCall(1, 12.0, 10.0, [spot(2, "Extra Back", "RB", "RB", 2.0)], [])])
        cost = injury_points([call], {7: [hurt]}, {"RB": 1})[7]
        self.assertIsInstance(cost, InjuryCost)
        self.assertEqual(cost.losses[0].replacement, "")

    def test_flex_bench_player_can_replace_another_position(self):
        hurt = StarterInjury(1, "Hurt Back", "RB", 2.0, False)
        call = LineupCalls(7, [WeekCall(1, 2.0, 12.0, [spot(1, "Hurt Back", "RB", "RB", 2.0)],
                                        [spot(2, "Bench End", "TE", "BENCH", 12.0),
                                         spot(3, "Bench Leg", "K", "BENCH", 30.0)])])
        cost = injury_points([call], {7: [hurt]}, {"RB": 1, "FLEX": 1})[7]
        self.assertEqual(cost.losses[0].replacement, "Bench End (bench)")


class StatsEdgeTest(unittest.TestCase):
    def test_extra_starter_with_no_open_flex_slot(self):
        lineup = [Starter("T1", "TE", "TE", 9), Starter("T2", "TE", "TE", 5), Starter("T3", "TE", "TE", 2)]
        got = assign_positions(lineup, {"TE": 1, "FLEX": 1})
        self.assertEqual((got["TE"], got["FLEX"]), (9, 7))

    def test_season_average_missing(self):
        self.assertIsNone(_season_average({"stats": [{"statSourceId": 1, "statSplitTypeId": 0}]}, 2026))


def _p(pid, pos, ppg, slot="BENCH", games=7, owned=50.0):
    return Player(pid, f"P{pid}", pos, slot, ppg, ppg, owned, "ACTIVE", ros_average=ppg, games=games)


class SuggestionEdgeTest(unittest.TestCase):
    def test_flex_left_empty_when_nobody_fits(self):
        total, used = best_lineup([_p(1, "QB", 20)], {"QB": 1, "FLEX": 1}, "week")
        self.assertEqual((total, used), (20, {1}))

    def test_at_most_two_per_position_and_no_drop_without_bench(self):
        roster = [_p(1, "WR", 1, slot="WR")]
        free = [_p(10 + k, "WR", 10 + k, slot=None) for k in range(4)]
        got = waiver_suggestions({1: roster}, free, {"WR": 1})[1]
        self.assertEqual(len(got), 2)
        self.assertTrue(all(s.drop is None for s in got))


class TradeEdgeTest(unittest.TestCase):
    SLOTS = {"RB": 1, "WR": 1}

    def test_each_team_in_at_most_one_trade(self):
        rosters = {
            1: [_p(1, "RB", 15), _p(2, "RB", 14), _p(3, "WR", 6)],
            2: [_p(4, "WR", 15), _p(5, "WR", 14), _p(6, "RB", 6)],
            3: [_p(7, "WR", 15), _p(8, "WR", 14), _p(9, "RB", 6)],
        }
        free = [_p(90, "RB", 5, slot=None), _p(91, "WR", 5, slot=None)]
        trades = suggest_trades(rosters, free, self.SLOTS)
        teams = [t for trade in trades for t in (trade.a.team_id, trade.b.team_id)]
        self.assertEqual(len(teams), len(set(teams)))
        self.assertEqual(len(trades), 1)
        self.assertEqual(len(suggest_trades(rosters, free, self.SLOTS, count=1)), 1)

    def test_trade_that_only_helps_one_side_is_skipped(self):
        # Team 2's WRs are deep, so it gains nothing from a WR, even a fair one.
        rosters = {1: [_p(1, "RB", 15), _p(2, "RB", 14), _p(3, "WR", 6)],
                   2: [_p(4, "WR", 14.5), _p(5, "WR", 14), _p(6, "RB", 16), _p(7, "RB", 15)]}
        free = [_p(90, "RB", 5, slot=None), _p(91, "WR", 5, slot=None)]
        self.assertEqual(suggest_trades(rosters, free, self.SLOTS), [])


if __name__ == "__main__":
    unittest.main()


class GainTest(unittest.TestCase):
    def test_blended_gain_moves_from_long_term_to_this_week(self):
        from fantasy_report.suggestions import blended_gain
        self.assertEqual(blended_gain(8.0, 2.0, 1), 8.0)    # last week: only this week counts
        self.assertEqual(blended_gain(8.0, 2.0, 4), 3.5)    # (8 + 2*3) / 4
        self.assertEqual(blended_gain(8.0, 2.0, 0), 8.0)    # past the end: treated as the last week

    def test_one_week_spike_ranks_below_a_steady_upgrade_early_on(self):
        roster = [_p(1, "QB", 10, slot="QB")]
        spike = Player(10, "Spike", "QB", None, 20.0, 8.0, 5.0, "ACTIVE", ros_average=8.0, games=5)
        steady = Player(11, "Steady", "QB", None, 12.0, 14.0, 5.0, "ACTIVE", ros_average=14.0, games=5)
        early = waiver_suggestions({1: roster}, [spike, steady], {"QB": 1}, periods_left=10)[1]
        self.assertEqual([s.add.name for s in early], ["Steady", "Spike"])
        last = waiver_suggestions({1: roster}, [spike, steady], {"QB": 1}, periods_left=1)[1]
        self.assertEqual([s.add.name for s in last], ["Spike", "Steady"])

    def test_season_length_from_espn(self):
        from fantasy_report.espn import parse_season
        s = parse_season({"scoringPeriodId": 14, "status": {"finalScoringPeriod": 17}})
        self.assertEqual(s.periods_left, 4)
        s = parse_season({"scoringPeriodId": 3,
                          "settings": {"scheduleSettings": {"matchupPeriods": {"1": [1], "2": [2, 3]}}}})
        self.assertEqual((s.final_period, s.periods_left), (3, 1))
        self.assertEqual(parse_season({}).periods_left, 1)


class OutcomeTest(unittest.TestCase):
    def test_week_results(self):
        from fantasy_report.schedules import _outcome
        self.assertEqual([_outcome(90, 80), _outcome(80, 90), _outcome(85, 85)], [1.0, 0.0, 0.5])
        self.assertEqual([_outcome(None, 80), _outcome(80, None)], [0.0, 0.0])  # didn't play that week
