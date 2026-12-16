from itertools import permutations
import unittest

from pcl_ratings import (RANK_RATINGS, ROLES, STANDARD_RANKS, calculate_peak_proposal,
                         master_bracket)


class PeakRatingTests(unittest.TestCase):
    def test_documented_rank_examples(self):
        examples = (
            ('Diamond I', 'Diamond III', 'Emerald I'), ('Diamond II', 'Diamond IV', 'Emerald II'),
            ('Diamond IV', 'Emerald II', 'Emerald IV'), ('Emerald I', 'Emerald III', 'Platinum I'),
            ('Emerald IV', 'Platinum II', 'Platinum IV'), ('Platinum I', 'Platinum III', 'Gold I'),
            ('Platinum IV', 'Gold II', 'Gold IV'), ('Gold II', 'Gold IV', 'Silver II'),
            ('Silver III', 'Bronze I', 'Bronze III'), ('Bronze IV', 'Iron II', 'Iron IV'),
            ('Iron II', 'Iron IV', 'Iron IV'), ('Iron IV', 'Iron IV', 'Iron IV'),
        )
        for peak, secondary, remaining in examples:
            with self.subTest(peak=peak):
                tier, division = peak.split()
                result = calculate_peak_proposal(42, {'primary_role': 'Mid', 'secondary_role': 'Bot',
                                                        'avoided_role': 'Jungle'}, tier, division=division)
                expected = dict(zip(ROLES, (remaining, remaining, peak, secondary, remaining)))
                self.assertEqual({lane.role: lane.rank for lane in result.lanes}, expected)
                self.assertEqual({lane.role: lane.rating for lane in result.lanes},
                                 {role: RANK_RATINGS[rank] for role, rank in expected.items()})
                self.assertEqual(result.secondary, 'ADC')

    def test_secondary_fill_includes_avoided_lane_across_tiers_and_floor(self):
        for peak in STANDARD_RANKS:
            tier, division = peak.split()
            for primary, avoided in permutations(ROLES, 2):
                with self.subTest(peak=peak, primary=primary, avoided=avoided):
                    player = dict(primary_role=primary, secondary_role=" fill ", avoided_role=avoided)
                    result = calculate_peak_proposal(42, player, tier, division=division)
                    self.assertFalse(result.review_reasons)
                    expected = {r: max(0, RANK_RATINGS[peak] - (0 if r == primary else 200))
                                for r in ROLES}
                    self.assertEqual({lane.role: lane.rating for lane in result.lanes}, expected)
                    for lane in result.lanes:
                        self.assertEqual(RANK_RATINGS[lane.rank], expected[lane.role])

    def test_every_standard_rank_and_lane_pair(self):
        for peak in STANDARD_RANKS:
            tier, division = peak.split()
            for primary, secondary in permutations(ROLES, 2):
                player = {'primary_role': primary, 'secondary_role': secondary,
                          'avoided_role': next(role for role in ROLES if role not in (primary, secondary))}
                result = calculate_peak_proposal(42, player, tier, division=division)
                self.assertEqual(len(result.lanes), 5)
                for lane in result.lanes:
                    deduction = 0 if lane.role == primary else 200 if lane.role == secondary else 400
                    self.assertEqual(lane.rating, max(0, RANK_RATINGS[peak] - deduction))

    def test_master_bracket_boundaries_require_review_and_report_floor(self):
        for lp, lower, upper, rating in ((0, 0, 200, 2800), (200, 0, 200, 2800), (201, 201, 400, 3000),
                                         (400, 201, 400, 3000), (401, 401, 600, 3200), (2201, 2201, 2400, 5000)):
            self.assertEqual(master_bracket(lp), (lower, upper, rating))
            for tier in ('Master', 'Grandmaster', 'Challenger'):
                result = calculate_peak_proposal(42, {'primary_role': 'Top', 'secondary_role': 'Mid'}, tier, lp=lp)
                self.assertEqual(result.minimum_rating, 2800)
                self.assertEqual(result.peak_rating, rating)
                base = min(rating, 4800)
                other = max(2800, base - 400)
                self.assertEqual([lane.rating for lane in result.lanes],
                                 [base, other, max(2800, base - 200), other, other])
                self.assertTrue(all(lane.rank == "Master" for lane in result.lanes))
                self.assertIn('Master+', result.review_reasons[0])
        for invalid in (-1, None, '200', True, 2.5):
            with self.assertRaises(ValueError):
                master_bracket(invalid)

    def test_master_fill_and_invalid_preferences(self):
        player = dict(primary_role="Mid", secondary_role="Fill", avoided_role="Support")
        result = calculate_peak_proposal(42, player, "Master", lp=429)
        self.assertEqual([lane.rating for lane in result.lanes], [3000, 3000, 3200, 3000, 3000])
        for invalid in (None, {}, dict(player, primary_role="Fill"), dict(player, forced_fill_secondary=True),
                        dict(player, secondary_role="Mid"), dict(player, avoided_role="Mid")):
            proposal = calculate_peak_proposal(42, invalid, "Master", lp=429)
            self.assertFalse(proposal.lanes)
            self.assertTrue(proposal.review_reasons)

    def test_ambiguous_preferences_require_manual_review(self):
        valid = {'primary_role': 'Top', 'secondary_role': 'Mid'}
        for player in (None, {}, {'primary_role': 'Top'}, {'secondary_role': 'Mid'},
                       dict(valid, secondary_role='Top'), dict(valid, primary_role='Fill'),
                       dict(valid, forced_fill_secondary=True), dict(valid, avoided_role='Top'),
                       dict(valid, avoided_role='Unknown'), dict(valid, secondary_role=123)):
            with self.subTest(player=player):
                result = calculate_peak_proposal(42, player, 'Gold', division='IV')
                self.assertEqual(result.lanes, ())
                self.assertTrue(result.review_reasons)
        legacy = calculate_peak_proposal(42, {'primary_role': ' mid ', 'secondary_role': 'BOT',
                                              'avoided_role': None}, 'Platinum', division='I')
        self.assertEqual((legacy.primary, legacy.secondary, legacy.avoided), ('Mid', 'ADC', None))
        self.assertEqual(legacy.lanes[3].rating, 1700)
