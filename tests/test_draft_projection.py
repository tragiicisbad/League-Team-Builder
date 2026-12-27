"""Test the pre-draft comparison with synthetic player data."""
import copy
from functools import lru_cache
import unittest
from unittest.mock import patch

import draft_projection as projection
import three_roles as rules
from pcl_ratings import ROLES


def lobby():
    names = "Nova Ember Atlas Orbit Finch Dune Vale Koi Rook Wisp".split()
    choices = "421 430 012 021 102 120 210 201 342 341".split()
    scores = [1050, 1130, 1360, 1480, 2270, 2350, 3290, 3100, 2500, 2400]
    roster = {}
    for uid, name in enumerate(names):
        prefs = [ROLES[int(i)] for i in choices[uid]]
        rating = scores[uid]
        ratings = dict.fromkeys(ROLES, rating - 370)
        ratings.update(zip(prefs, (rating, rating - 130, rating - 280)))
        roster[uid] = dict(discord_id=uid, name=name, rating=rating - 80, role_ratings=ratings,
                           **dict(zip(rules.KEYS, prefs)))
    return roster, (0, 1)


class ProjectionTests(unittest.TestCase):
    def test_role_totals_and_exact_open_queue_plan(self):
        roster, captains = lobby()
        before = copy.deepcopy(roster)
        offer = projection.propose(roster, captains)
        self.assertEqual((offer.high, offer.splits, offer.gap), (24, 40, 1345))
        self.assertEqual(offer.open_gap, 10)
        self.assertEqual((offer.blue, offer.red, offer.open_gap), rules.balance(list(roster.values()))[:3])
        self.assertEqual({p["discord_id"] for p in offer.blue + offer.red}, set(roster))
        totals = []
        for team in (offer.blue, offer.red):
            self.assertEqual([p["assigned_role"] for p in team], ROLES)
            totals.append(sum(p["role_ratings"][p["assigned_role"]] for p in team))
        self.assertEqual(abs(totals[0] - totals[1]), offer.open_gap)
        self.assertEqual(roster, before)

    def test_split_count_matches_both_real_snake_orders_including_forced_picks(self):
        roster, captains = lobby()

        @lru_cache(None)
        def outcomes(teams, order):
            if sum(map(len, teams)) == 10:
                return {teams[0]}
            splits = set()
            for picks in rules.draft_options(roster, teams, order)[1].values():
                trial = [set(team) for team in teams]
                for _, side, uid in picks:
                    trial[side].add(uid)
                splits.update(outcomes(tuple(map(frozenset, trial)), order))
            return splits

        start = tuple(frozenset([u]) for u in captains)
        first = (0, 1, 1, 0, 0, 1, 1, 0)
        splits = outcomes(start, first)
        self.assertEqual(splits, outcomes(start, tuple(1 - t for t in first)))
        self.assertEqual(len(splits), projection.propose(roster, captains).splits)
        gaps = sorted(projection._gaps(roster, captains))
        self.assertEqual(gaps, sorted(projection._gaps(roster, captains[::-1])))
        self.assertEqual(gaps, sorted(projection._gaps(dict(reversed(roster.items())), captains)))

    def test_strict_majority_inclusive_cutoff_and_material_improvement(self):
        roster, captains = lobby()
        with patch.object(projection, "_gaps", return_value=[0, 0, 1100, 1300]), \
                patch.object(rules, "balance") as solve:
            self.assertIsNone(projection.propose(roster, captains))
            solve.assert_not_called()
        for gaps, open_gap, allowed in (
            ([0, 500, 500], 250, True), ([0, 500, 500], 251, False),
            ([500, 501], 250, True), ([1500], 500, False), ([1500], 499, True),
        ):
            with self.subTest(gaps=gaps, open_gap=open_gap), \
                    patch.object(projection, "_gaps", return_value=gaps), \
                    patch.object(rules, "balance", return_value=([], [], open_gap, 0, 0)):
                result = projection.propose(roster, captains)
                self.assertEqual(result is not None, allowed)
                if result and gaps == [500, 501]:
                    self.assertEqual(result.gap, 500.5)

    def test_complete_permitted_ratings_required_and_zero_is_valid(self):
        roster, captains = lobby()
        ratings = roster[0]["role_ratings"]
        del ratings["Top"]  # Never permitted for this player.
        role = roster[0]["third_role"]
        del ratings[role]
        self.assertIsNone(projection.propose(roster, captains))
        for value in (None, True, "1800", -1, float("nan")):
            ratings[role] = value
            self.assertIsNone(projection.propose(roster, captains))
        ratings[role] = 0
        self.assertIsNotNone(projection.propose(roster, captains))

    def test_fill_and_binding_emergency_role(self):
        roster, captains = lobby()
        for player in roster.values():
            player["third_role"] = "Fill"
        self.assertEqual(projection.propose(roster, captains).splits, 70)
        roster, captains = lobby()
        roster[2].update(emergency_fill=True, emergency_role="Support")
        offer = projection.propose(roster, captains)
        self.assertEqual(offer.splits, 50)
        volunteer = next(p for p in offer.blue + offer.red if p["discord_id"] == 2)
        self.assertEqual(volunteer["assigned_role"], "Support")

    def test_ineligible_invalid_and_impossible_rosters_stay_in_draft(self):
        roster, captains = lobby()
        for pair in ((), (0,), (0, 0), (0, 123)):
            self.assertIsNone(projection.propose(roster, pair))
        roster[0]["role_ratings"] = dict.fromkeys(ROLES, 4400)
        self.assertGreater(sum(g >= 500 for g in projection._gaps(roster, captains)), 20)
        self.assertIsNone(projection.propose(roster, captains))  # No legal Open Queue matchup.
        roster, captains = lobby()
        roster[0].update(emergency_fill=True, emergency_role="Top")
        self.assertFalse(list(projection._gaps(roster, captains)))
        self.assertIsNone(projection.propose(roster, captains))
        roster, captains = lobby()
        roster[2]["discord_id"] = 1
        self.assertIsNone(projection.propose(roster, captains))
        del roster[2]
        self.assertIsNone(projection.propose(roster, captains))
