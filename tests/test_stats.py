import unittest

from fantasy_report.espn import Game, Player, RosterSpot, Starter, Team, WeekScore, parse_season, parse_top_scorers
from fantasy_report.lineups import (
    StarterInjury,
    best_unrostered,
    injury_points,
    lineup_calls,
    period_call,
    replacement_needs,
    starter_injuries,
)
from fantasy_report.nfl import InGameInjury, matches, parse_game
from fantasy_report.schedules import randomize, simulate
from fantasy_report.stats import (
    Record,
    assign_positions,
    consistency,
    position_table,
    schedule_strength,
    schedule_swap,
    summarize,
    weekly_scores,
)
from fantasy_report.suggestions import best_lineup, waiver_suggestions
from fantasy_report.trades import suggest_trades

TEAMS = {i: Team(i, f"Team {i}", f"owner{i}", name) for i, name in
         [(1, "Ann"), (2, "Bo"), (3, "Cy"), (4, "Di")]}

# Week 1: Ann 100 beats Bo 90, Cy 80 beats Di 70.
# Week 2: Ann 60 loses to Cy 110, Bo 95 beats Di 85.
GAMES = [
    Game(1, 1, 100, 2, 90, "HOME"), Game(1, 3, 80, 4, 70, "HOME"),
    Game(2, 1, 60, 3, 110, "AWAY"), Game(2, 2, 95, 4, 85, "HOME"),
    Game(3, 1, 0, 2, 0, "UNDECIDED"),
]


class SummarizeTest(unittest.TestCase):
    def setUp(self):
        self.rows = {r.team.label: r for r in summarize(TEAMS, GAMES, [1, 2])}

    def test_actual_records(self):
        self.assertEqual(str(self.rows["Ann"].actual), "1-1")
        self.assertEqual(str(self.rows["Di"].actual), "0-2")

    def test_all_play_records(self):
        # Ann: 3-0 in week 1, 0-3 in week 2. Bo: 2-1, 2-1. Cy: 1-2, 3-0.
        self.assertEqual(str(self.rows["Ann"].all_play), "3-3")
        self.assertEqual(str(self.rows["Bo"].all_play), "4-2")
        self.assertEqual(str(self.rows["Cy"].all_play), "4-2")

    def test_luck(self):
        # Bo went 1-1 but scored like a 4-2 team: one-third of a win unlucky.
        self.assertAlmostEqual(self.rows["Bo"].luck_wins, 1 - 4 / 3)
        self.assertAlmostEqual(self.rows["Bo"].luck_pct, 0.5 - 4 / 6)

    def test_points_vs_league(self):
        self.assertAlmostEqual(self.rows["Ann"].avg_points, 80)
        league_avg = (100 + 90 + 80 + 70 + 60 + 110 + 95 + 85) / 8
        self.assertAlmostEqual(self.rows["Ann"].points_vs_league, 80 - league_avg)

    def test_sorted_luckiest_first(self):
        rows = summarize(TEAMS, GAMES, [1, 2])
        self.assertEqual(rows, sorted(rows, key=lambda r: -r.luck_wins))


class RecordTest(unittest.TestCase):
    def test_ties_count_half(self):
        self.assertEqual(Record(1, 0, 1).pct, 0.75)
        self.assertEqual(str(Record(1, 0, 1)), "1-0-1")

    def test_tied_scores_in_all_play(self):
        games = [Game(1, 1, 90, 2, 90, "TIE")]
        rows = summarize({1: TEAMS[1], 2: TEAMS[2]}, games, [1])
        self.assertEqual(str(rows[0].all_play), "0-0-1")
        self.assertEqual(rows[0].luck_wins, 0)


class PositionTableTest(unittest.TestCase):
    def test_averages_and_ranks(self):
        weekly = {
            1: {1: {"QB": 20, "RB": 10}, 2: {"QB": 10, "RB": 30}},
            2: {1: {"QB": 30, "RB": 10}, 2: {"QB": 10, "RB": 30}},
        }
        table = position_table(weekly)
        self.assertEqual(table.positions, ["QB", "RB"])
        self.assertEqual(table.averages[1]["QB"], 25)
        self.assertEqual(table.league["QB"], 17.5)
        self.assertEqual(table.rank(1, "QB"), 1)
        self.assertEqual(table.rank(1, "RB"), 2)


class ParseSeasonTest(unittest.TestCase):
    def test_labels_and_completed_weeks(self):
        data = {
            "settings": {"name": "L", "scheduleSettings": {"matchupPeriodCount": 2}},
            "members": [
                {"id": "a", "displayName": "x1", "firstName": "Sam", "lastName": "Lee"},
                {"id": "b", "displayName": "x2", "firstName": "Sam", "lastName": "Ng"},
                {"id": "c", "displayName": "x3", "firstName": "Jo"},
            ],
            "teams": [{"id": 1, "owners": ["a"]}, {"id": 2, "owners": ["b"]},
                      {"id": 3, "owners": ["c"]}],
            "schedule": [
                {"matchupPeriodId": 1, "winner": "HOME",
                 "home": {"teamId": 1, "totalPoints": 9}, "away": {"teamId": 2, "totalPoints": 8}},
                {"matchupPeriodId": 2, "winner": "UNDECIDED",
                 "home": {"teamId": 1, "totalPoints": 0}, "away": {"teamId": 3, "totalPoints": 0}},
            ],
        }
        season = parse_season(data, {"x3": "Joey"})
        self.assertEqual([t.label for t in season.teams.values()], ["Sam L.", "Sam N.", "Joey"])
        self.assertEqual(season.completed_weeks(), [1])


SLOTS = {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "FLEX": 1, "K": 1, "D/ST": 1}


class AssignPositionsTest(unittest.TestCase):
    def test_flex_is_worst_extra_player(self):
        # Three WR started; the manager put the best one in the flex slot.
        lineup = [
            Starter("Q", "QB", "QB", 20), Starter("R1", "RB", "RB", 15), Starter("R2", "RB", "RB", 9),
            Starter("W1", "WR", "WR", 5), Starter("W2", "WR", "WR", 12), Starter("W3", "FLEX", "WR", 25),
            Starter("T", "TE", "TE", 7), Starter("K", "K", "K", 8), Starter("D", "D/ST", "D/ST", 4),
        ]
        got = assign_positions(lineup, SLOTS)
        self.assertEqual(got["WR"], 37)   # the two best WR: 25 + 12
        self.assertEqual(got["FLEX"], 5)  # the worst WR
        self.assertEqual(got["RB"], 24)
        self.assertEqual(got["QB"], 20)

    def test_flex_rb_beating_a_starting_rb(self):
        lineup = [Starter("R1", "RB", "RB", 3), Starter("R2", "RB", "RB", 10),
                  Starter("R3", "FLEX", "RB", 8), Starter("W1", "WR", "WR", 1), Starter("W2", "WR", "WR", 2)]
        got = assign_positions(lineup, SLOTS)
        self.assertEqual(got["RB"], 18)
        self.assertEqual(got["FLEX"], 3)

    def test_empty_dedicated_slot_counts_flex_player_at_position(self):
        # One WR slot left empty: the flex WR fills the guaranteed WR spot instead.
        lineup = [Starter("W1", "WR", "WR", 6), Starter("W2", "FLEX", "WR", 9)]
        got = assign_positions(lineup, SLOTS)
        self.assertEqual(got["WR"], 15)
        self.assertEqual(got["FLEX"], 0)


class ScheduleRandomizerTest(unittest.TestCase):
    def setUp(self):
        # Week 1: 100 > 90 > 80 > 70; week 2: 110 > 95 > 85 > 60.
        self.scores = weekly_scores(GAMES, [1, 2])

    def test_actual_positions_and_odds(self):
        odds = {o.team_id: o for o in simulate(self.scores, GAMES, [1, 2], simulations=2000,
                                                seed=1, playoff_teams=2)}
        # Real records: Ann 1-1, Bo 1-1, Cy 2-0, Di 0-2. Bo outscored Ann, so Bo is 2nd.
        self.assertEqual([odds[t].actual_rank for t in (3, 2, 1, 4)], [1, 2, 3, 4])
        for o in odds.values():
            self.assertAlmostEqual(sum(o.distribution), 1.0)
            self.assertLessEqual(o.best_rank, o.actual_rank)
            self.assertGreaterEqual(o.worst_rank, o.actual_rank)
        # Di can win at most once (85 beats Ann's 60 in week 2). Ann must win week 1
        # and outscored Di, and the other two of the four wins must also land above
        # Di, so Di's best is 3rd, and that's provable.
        self.assertEqual(odds[4].best_rank, 3)
        self.assertTrue(odds[4].best_proven)
        self.assertEqual(odds[4].at_or_better, 1.0)
        self.assertEqual(odds[3].best_rank, 1)

    def test_runs_with_another_seed(self):
        odds = simulate(self.scores, GAMES, [1, 2], simulations=500, seed=2)
        self.assertEqual(len(odds), 4)
        self.assertTrue(all(abs(sum(o.distribution) - 1) < 1e-9 for o in odds))

    def test_standings_likelihood(self):
        result = randomize(self.scores, GAMES, [1, 2], simulations=500, seed=4)
        fit = result.fit
        self.assertGreater(fit.p_value, 0)
        self.assertLessEqual(fit.p_value, 1)
        self.assertLess(fit.log_likelihood, 0)
        self.assertIn(fit.most_surprising, {1, 2, 3, 4})
        self.assertIsNone(randomize(self.scores, GAMES, [1, 2], simulations=0).fit)

    def test_example_first_place_season(self):
        result = randomize(self.scores, GAMES, [1, 2], simulations=500, seed=5)
        ex = result.example
        odds = {o.team_id: o for o in result.odds}
        contenders = [o for o in result.odds if o.best_rank == 1 and o.actual_rank > 1]
        self.assertIsNotNone(ex)
        self.assertEqual(ex.share, min(o.distribution[0] for o in contenders))
        self.assertEqual(odds[ex.team_id].best_rank, 1)
        self.assertGreater(ex.actual_rank, 1)
        self.assertNotEqual(ex.runner_up_id, ex.team_id)
        # The week-by-week results add up to the record, and every score is real.
        wins = sum(w.result == "W" for w in ex.weeks)
        self.assertEqual(ex.record.split("-")[0], str(wins))
        for w in ex.weeks:
            self.assertEqual(w.points, self.scores[w.week][ex.team_id])
            self.assertEqual(w.opponent_points, self.scores[w.week][w.opponent_id])
            self.assertEqual(w.result, "W" if w.points > w.opponent_points else "L")

    def test_best_bound_uses_total_wins(self):
        # Team 1 only beats team 4 in week 1 and is lowest in week 2: at most 1 win.
        # Teams 2 and 3 score more overall; with 4 wins to share, someone must reach 1+.
        scores = {1: {1: 50, 2: 60, 3: 70, 4: 40}, 2: {1: 10, 2: 90, 3: 80, 4: 70}}
        games = [Game(1, 1, 50, 2, 60, "AWAY"), Game(1, 3, 70, 4, 40, "HOME"),
                 Game(2, 1, 10, 3, 80, "AWAY"), Game(2, 2, 90, 4, 70, "HOME")]
        odds = {o.team_id: o for o in simulate(scores, games, [1, 2], simulations=300, seed=3)}
        self.assertTrue(odds[1].best_proven)
        self.assertGreaterEqual(odds[1].best_rank, 2)


def _player(pid, pos, proj, avg=None, slot="BENCH", owned=50.0):
    return Player(pid, f"P{pid}", pos, slot, proj, avg if avg is not None else proj, owned, "ACTIVE")


class SuggestionsTest(unittest.TestCase):
    def test_best_lineup_fills_flex_with_best_leftover(self):
        roster = [_player(1, "RB", 10), _player(2, "RB", 8), _player(3, "RB", 7),
                  _player(4, "WR", 9), _player(5, "WR", 3), _player(6, "TE", 5)]
        total, used = best_lineup(roster, SLOTS, "week")
        self.assertEqual(total, 10 + 8 + 9 + 3 + 5 + 7)
        self.assertEqual(used, {1, 2, 3, 4, 5, 6})

    def test_pickup_that_helps_is_suggested_with_a_drop(self):
        roster = [_player(1, "TE", 4, owned=60), _player(2, "TE", 2, owned=5),
                  _player(3, "WR", 1, owned=1)]
        fa = [_player(9, "TE", 9, slot=None), _player(10, "TE", 1, slot=None)]
        got = waiver_suggestions({7: roster}, fa, {"TE": 1, "WR": 1})[7]
        self.assertEqual([s.add.player_id for s in got], [9])
        self.assertEqual(got[0].week_gain, 5)
        self.assertEqual(got[0].drop.player_id, 2)  # bench TE, least owned


def _spot(pid, pos, slot, points, projected):
    return RosterSpot(pid, f"P{pid}", pos, slot, points, projected)


class LineupCallsTest(unittest.TestCase):
    SLOTS = {"QB": 1, "WR": 1}

    def test_points_left_on_bench(self):
        # Started a WR who scored 4; a bench WR scored 20 (projections don't matter).
        spots = [_spot(1, "QB", "QB", 15, 15), _spot(2, "WR", "WR", 4, 9), _spot(3, "WR", "BENCH", 20, 5)]
        actual, optimal, started, benched = period_call(spots, self.SLOTS)
        self.assertEqual((actual, optimal), (19, 35))
        self.assertEqual([s.player_id for s in started], [2])
        self.assertEqual([s.player_id for s in benched], [3])

    def test_perfect_week_and_ties(self):
        spots = [_spot(2, "WR", "WR", 10, 5), _spot(3, "WR", "BENCH", 10, 9), _spot(4, "WR", "IR", 30, 9)]
        actual, optimal, started, benched = period_call(spots, self.SLOTS)
        self.assertEqual(actual, optimal)  # a tie keeps the starter; IR doesn't count
        self.assertEqual((started, benched), ([], []))

    def test_season_totals_and_cost_a_win(self):
        # Week 1: lost 19-25, best lineup 35 (cost a win). Week 2: perfect.
        week1 = [_spot(1, "QB", "QB", 15, 15), _spot(2, "WR", "WR", 4, 5), _spot(3, "WR", "BENCH", 20, 9)]
        week2 = [_spot(1, "QB", "QB", 15, 15), _spot(2, "WR", "WR", 25, 5), _spot(3, "WR", "BENCH", 1, 9)]
        games = [Game(1, 1, 19, 2, 25, "AWAY"), Game(2, 1, 40, 2, 30, "HOME")]
        calls = {c.team_id: c for c in lineup_calls({1: {1: [week1]}, 2: {1: [week2]}}, games, self.SLOTS)}
        self.assertEqual(calls[1].left, 16)
        self.assertEqual(calls[1].wins_cost, 1)
        self.assertEqual(calls[1].perfect_weeks, 1)
        self.assertAlmostEqual(calls[1].efficiency, 59 / 75)


class InjuryTest(unittest.TestCase):
    def test_names_match_play_by_play_style(self):
        self.assertTrue(matches("D.Achane", "De'Von Achane"))
        self.assertTrue(matches("A.St. Brown", "Amon-Ra St. Brown"))
        self.assertTrue(matches("K.Walker", "Kenneth Walker III"))
        self.assertTrue(matches("C.Gardner-Johnson", "Chauncey Gardner-Johnson"))
        self.assertTrue(matches("Ja.Williams", "Javonte Williams"))
        self.assertFalse(matches("J.Williams", "Kyren Williams"))
        self.assertFalse(matches("D.Achane", "De'Von Achaneson"))

    def test_parse_game_tracks_returns(self):
        summary = {
            "header": {"competitions": [{"competitors": [{"team": {"id": "15"}}, {"team": {"id": "12"}}]}]},
            "drives": {"previous": [{"plays": [
                {"text": "D.Achane left end for 11 yards (A.Gilman). MIA-D.Achane was injured during the play."},
                {"text": "M.Willis pass to O.Gordon for -5 yards. MIA-O.Gordon was injured during the play."},
                {"text": "M.Willis left guard for 7 yards. ** Injury Update: MIA-O.Gordon has returned to the game."},
            ]}]},
        }
        got = {i.name: i for i in parse_game(summary, 3)}
        self.assertEqual(set(got), {"D.Achane", "O.Gordon"})
        self.assertFalse(got["D.Achane"].returned)
        self.assertTrue(got["O.Gordon"].returned)
        self.assertEqual(got["D.Achane"].team_ids, (15, 12))

    def test_starters_matched_by_nfl_team_and_name(self):
        spots = [RosterSpot(1, "De'Von Achane", "RB", "RB", 1.7, 15, pro_team_id=15),
                 RosterSpot(2, "Dan Achane", "WR", "WR", 3, 5, pro_team_id=4),     # same short name, other game
                 RosterSpot(3, "Ollie Gordon II", "RB", "BENCH", 4, 6, pro_team_id=15)]  # benched: not counted
        injuries = [InGameInjury(3, (15, 12), "D.Achane", False), InGameInjury(3, (15, 12), "O.Gordon", True)]
        got = starter_injuries({3: {7: [spots]}}, {3: [3]}, injuries)[7]
        self.assertEqual([(h.name, h.returned) for h in got], [("De'Von Achane", False)])


class InjuryBandTest(unittest.TestCase):
    def test_band_uses_average_replacement(self):
        # Starter RB hurt with 5 points; the best lineup brings in bench RBs with 10 and 20
        # (also replacing a healthy starter who scored 2). Band = average 15 - 5 = 10.
        slots = {"RB": 2}
        spots = [RosterSpot(1, "Hurt Back", "RB", "RB", 5, 9), RosterSpot(2, "Slow Back", "RB", "RB", 2, 8),
                 RosterSpot(3, "Bench Ten", "RB", "BENCH", 10, 5), RosterSpot(4, "Bench Twenty", "RB", "BENCH", 20, 5)]
        calls = lineup_calls({1: {7: [spots]}}, [], slots)
        hurt = {7: [StarterInjury(1, "Hurt Back", "RB", 5, False)]}
        self.assertEqual(calls[0].left, 23)
        self.assertEqual(injury_points(calls, hurt, slots)[7].from_bench, 10)

    def test_band_with_one_possible_replacement(self):
        # Your example: hurt with 5, the only bench player who could fill the spot scored 10.
        slots = {"RB": 1}
        spots = [RosterSpot(1, "Hurt Back", "RB", "RB", 5, 9), RosterSpot(3, "Bench Ten", "RB", "BENCH", 10, 5)]
        calls = lineup_calls({1: {7: [spots]}}, [], slots)
        hurt = {7: [StarterInjury(1, "Hurt Back", "RB", 5, False)]}
        self.assertEqual(injury_points(calls, hurt, slots)[7].from_bench, 5)

    def test_injured_starter_kept_in_best_lineup_adds_nothing(self):
        slots = {"RB": 1}
        spots = [RosterSpot(1, "Hurt Back", "RB", "RB", 15, 9), RosterSpot(3, "Bench", "RB", "BENCH", 10, 5)]
        calls = lineup_calls({1: {7: [spots]}}, [], slots)
        hurt = {7: [StarterInjury(1, "Hurt Back", "RB", 15, True)]}
        cost = injury_points(calls, hurt, slots)[7]
        self.assertEqual((cost.lost, cost.from_bench), (0, 0))

    def test_qb_with_no_backup_is_compared_with_best_free_agent(self):
        # QB hurt on the first play (0.5 points), no QB on the bench: nothing was left on the
        # bench, but the best unrostered QB scored 20.5, so the injury cost 20.
        slots = {"QB": 1, "RB": 1}
        spots = [RosterSpot(1, "Hurt Arm", "QB", "QB", 0.5, 20), RosterSpot(2, "Back", "RB", "RB", 10, 9),
                 RosterSpot(3, "Bench Back", "RB", "BENCH", 4, 5)]
        calls = lineup_calls({1: {7: [spots]}}, [], slots)
        hurt = {7: [StarterInjury(1, "Hurt Arm", "QB", 0.5, False)]}
        top = {(1, "QB"): [WeekScore(50, "Other Team QB", "QB", 30), WeekScore(1, "Hurt Arm", "QB", 0.5),
                           WeekScore(60, "Waiver Arm", "QB", 20.5)]}
        rival = [RosterSpot(50, "Other Team QB", "QB", "QB", 30, 20)]
        free = best_unrostered({1: {7: [spots], 8: [rival]}}, {1: [1]}, top)
        self.assertEqual(free[(1, "QB")].name, "Waiver Arm")
        cost = injury_points(calls, hurt, slots, free)[7]
        self.assertEqual(calls[0].left, 0)
        self.assertEqual((cost.lost, cost.from_bench), (20, 0))
        self.assertEqual(cost.losses[0].replacement, "Waiver Arm (free agent)")

    def test_bench_replacement_is_used_even_when_a_free_agent_scored_more(self):
        # Bench RB scored 10 in place of the hurt 5; a free agent scored 30 but isn't used. Lost 5.
        slots = {"RB": 1}
        spots = [RosterSpot(1, "Hurt Back", "RB", "RB", 5, 9), RosterSpot(3, "Bench Ten", "RB", "BENCH", 10, 5)]
        calls = lineup_calls({1: {7: [spots]}}, [], slots)
        injuries = [InGameInjury(1, (0,), "H.Back", False)]
        hurt = starter_injuries({1: {7: [spots]}}, {1: [1]}, injuries, slots)
        self.assertEqual([b.name for b in hurt[7][0].bench], ["Bench Ten"])
        self.assertEqual(replacement_needs(hurt), set())
        free = {(1, "RB"): WeekScore(9, "Waiver Back", "RB", 30)}
        cost = injury_points(calls, hurt, slots, free)[7]
        self.assertEqual((cost.lost, cost.from_bench), (5, 5))
        self.assertEqual(cost.losses[0].replacement, "Bench Ten (bench)")

    def test_low_scoring_bench_backup_means_no_loss(self):
        # Hurt QB 3 points, backup QB on the bench scored 1: the best lineup keeps the starter,
        # the bench had a QB, so no free agent and nothing lost.
        slots = {"QB": 1}
        spots = [RosterSpot(1, "Hurt Arm", "QB", "QB", 3, 20), RosterSpot(2, "Backup Arm", "QB", "BENCH", 1, 8)]
        calls = lineup_calls({1: {7: [spots]}}, [], slots)
        hurt = starter_injuries({1: {7: [spots]}}, {1: [1]}, [InGameInjury(1, (0,), "H.Arm", False)], slots)
        free = {(1, "QB"): WeekScore(9, "Waiver Arm", "QB", 25)}
        cost = injury_points(calls, hurt, slots, free)[7]
        self.assertEqual(cost.lost, 0)
        self.assertEqual(cost.losses[0].replacement, "Backup Arm (bench)")

    def test_kept_starter_is_not_charged_for_a_bench_player_used_elsewhere(self):
        # Two WRs hurt. Bench Flex (20) replaces Hurt Two (2) in the best lineup; Hurt One (14)
        # is kept. Only Hurt Two's 18 counts: Bench Flex can't replace both.
        slots = {"WR": 2}
        spots = [RosterSpot(1, "Hurt One", "WR", "WR", 14, 9), RosterSpot(2, "Hurt Two", "WR", "WR", 2, 9),
                 RosterSpot(3, "Bench Flex", "WR", "BENCH", 20, 5), RosterSpot(4, "Bench Low", "WR", "BENCH", 1, 5)]
        calls = lineup_calls({1: {7: [spots]}}, [], slots)
        injuries = [InGameInjury(1, (0,), "H.One", False), InGameInjury(1, (0,), "H.Two", False)]
        hurt = starter_injuries({1: {7: [spots]}}, {1: [1]}, injuries, slots)
        cost = injury_points(calls, hurt, slots)[7]
        self.assertEqual((cost.lost, cost.from_bench), (18, 18))
        self.assertEqual([loss.replacement for loss in cost.losses], ["Bench Low (bench)", "Bench Flex (bench)"])

    def test_bye_week_backup_does_not_count(self):
        # The only bench QB was on a bye (no projection, no points), so the free agent is used.
        slots = {"QB": 1}
        spots = [RosterSpot(1, "Hurt Arm", "QB", "QB", 3, 20), RosterSpot(2, "Bye Arm", "QB", "BENCH", 0, 0)]
        calls = lineup_calls({1: {7: [spots]}}, [], slots)
        hurt = starter_injuries({1: {7: [spots]}}, {1: [1]}, [InGameInjury(1, (0,), "H.Arm", False)], slots)
        self.assertEqual(replacement_needs(hurt), {(1, "QB")})
        free = {(1, "QB"): WeekScore(9, "Waiver Arm", "QB", 25)}
        self.assertEqual(injury_points(calls, hurt, slots, free)[7].lost, 22)

    def test_parse_top_scorers(self):
        data = {"players": [
            {"player": {"id": 1, "fullName": "A", "defaultPositionId": 1,
                        "stats": [{"statSourceId": 0, "statSplitTypeId": 1, "scoringPeriodId": 8,
                                   "appliedTotal": 12.0}]}},
            {"player": {"id": 2, "fullName": "B", "defaultPositionId": 1,
                        "stats": [{"statSourceId": 0, "statSplitTypeId": 1, "scoringPeriodId": 8,
                                   "appliedTotal": 19.5}]}},
            {"player": {"id": 3, "fullName": "No game", "defaultPositionId": 1, "stats": []}}]}
        self.assertEqual([(s.name, s.points) for s in parse_top_scorers(data, 8)], [("B", 19.5), ("A", 12.0)])


class ScheduleStatsTest(unittest.TestCase):
    def test_swap_diagonal_is_actual_record(self):
        grid = schedule_swap(GAMES, [1, 2])
        self.assertEqual(str(grid[1][1]), "1-1")
        self.assertEqual(str(grid[4][4]), "0-2")

    def test_swap_plays_the_other_team_instead_of_itself(self):
        # Ann with Bo's schedule: week 1 Bo played Ann, so Ann plays Bo (100 > 90);
        # week 2 Bo played Di (Ann's 60 < 85).
        self.assertEqual(str(schedule_swap(GAMES, [1, 2])[1][2]), "1-1")
        # Di with Cy's schedule: Cy played Di in week 1 -> Di plays Cy (70 < 80); week 2 Ann (85 > 60).
        self.assertEqual(str(schedule_swap(GAMES, [1, 2])[4][3]), "1-1")

    def test_strength_of_schedule(self):
        rows = {r.team_id: r for r in schedule_strength(GAMES, [1, 2])}
        self.assertEqual(rows[1].faced, (90 + 110) / 2)          # Bo, then Cy
        self.assertEqual(rows[1].opponents_avg, (92.5 + 95) / 2)  # Bo's and Cy's averages
        self.assertEqual(rows[1].league_avg, 690 / 8)

    def test_consistency_sorted_steadiest_first(self):
        rows = consistency(GAMES, [1, 2])
        self.assertEqual(rows[0].team_id, 2)  # Bo: 90 and 95
        self.assertEqual(rows[0].low, 90)
        self.assertEqual(rows[-1].team_id, 1)  # Ann: 100 and 60


def _rostered(pid, pos, ppg, slot="BENCH", games=7):
    return Player(pid, f"P{pid}", pos, slot, ppg, ppg, 50.0, "ACTIVE", ros_average=ppg, games=games)


class TradesTest(unittest.TestCase):
    SLOTS = {"RB": 1, "WR": 1}

    def test_swap_of_surpluses_is_suggested(self):
        # Team 1 has two good RBs and a weak WR; team 2 the reverse.
        rosters = {
            1: [_rostered(1, "RB", 15), _rostered(2, "RB", 14), _rostered(3, "WR", 6)],
            2: [_rostered(4, "WR", 15), _rostered(5, "WR", 14), _rostered(6, "RB", 6)],
        }
        free_agents = [_rostered(9, "RB", 5, slot=None), _rostered(10, "WR", 5, slot=None)]
        trades = suggest_trades(rosters, free_agents, self.SLOTS)
        self.assertEqual(len(trades), 1)
        t = trades[0]
        # One of team 1's good RBs for one of team 2's good WRs (equally good options tie).
        self.assertEqual([p.position for p in t.a.gives], ["RB"])
        self.assertEqual([p.position for p in t.b.gives], ["WR"])
        self.assertEqual((t.a.gain, t.b.gain), (8, 8))

    def test_one_sided_or_unfair_trades_are_skipped(self):
        rosters = {
            1: [_rostered(1, "RB", 15), _rostered(2, "RB", 14), _rostered(3, "WR", 6)],
            2: [_rostered(4, "WR", 9), _rostered(5, "WR", 8), _rostered(6, "RB", 6)],
        }
        free_agents = [_rostered(9, "RB", 5, slot=None), _rostered(10, "WR", 5, slot=None)]
        self.assertEqual(suggest_trades(rosters, free_agents, self.SLOTS), [])

    def test_injured_and_short_sample_players_are_left_out(self):
        rosters = {
            1: [_rostered(1, "RB", 15), _rostered(2, "RB", 14, games=2), _rostered(3, "WR", 6)],
            2: [_rostered(4, "WR", 15), _rostered(5, "WR", 14, games=2), _rostered(6, "RB", 6)],
        }
        free_agents = [_rostered(9, "RB", 5, slot=None), _rostered(10, "WR", 5, slot=None)]
        trades = suggest_trades(rosters, free_agents, self.SLOTS)
        for t in trades:
            self.assertNotIn(2, {p.player_id for p in t.a.gives + t.b.gives})
            self.assertNotIn(5, {p.player_id for p in t.a.gives + t.b.gives})


if __name__ == "__main__":
    unittest.main()
