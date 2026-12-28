"""Synthetic Open Queue examples, using the actual admission and balancing rules."""
import unittest
from copy import deepcopy
from unittest.mock import patch

import three_roles as rules
from open_rescue import Diagnosis, Offer, diagnose
from pcl_ratings import ROLES


def roster(rows):
    return {uid: dict(discord_id=uid, name=name, rating=max(values), role_ratings=dict(zip(ROLES, values)),
                      **dict(zip(rules.KEYS, [ROLES[int(i)] for i in prefs])))
            for uid, (name, prefs, *values) in enumerate(rows, 1)}


def one():
    return roster([
        ("Kai", "021", 2100, 1870, 1940, 1580, 1570),
        ("Nox", "012", 1970, 1820, 1740, 1480, 1460),
        ("Flint", "102", 1800, 1990, 1750, 1590, 1490),
        ("Jett", "120", 1750, 2130, 1880, 1500, 1630),
        ("Luna", "231", 1640, 1820, 2210, 2040, 1680),
        ("Vex", "203", 1900, 1610, 2080, 1850, 1660),
        ("Nova", "321", 1700, 1840, 1980, 2140, 1860),
        ("Ash", "320", 1920, 1780, 2130, 2260, 1950),
        ("Rook", "310", 1730, 1880, 1660, 2080, 1510),
        ("Ivy", "423", 1650, 1590, 2020, 1880, 2240),
    ])


def two():
    return roster([
        ("Kai", "023", 2100, 1650, 1940, 1830, 1570),
        ("Nox", "032", 1970, 1570, 1740, 1800, 1460),
        ("Flint", "023", 2150, 1990, 1950, 1800, 1490),
        ("Jett", "120", 1750, 2190, 1880, 1500, 1630),
        ("Luna", "230", 1760, 1650, 2210, 2040, 1680),
        ("Vex", "203", 1900, 1610, 2080, 1850, 1660),
        ("Nova", "320", 1770, 1590, 1980, 2140, 1630),
        ("Ash", "320", 1920, 1650, 2130, 2260, 1950),
        ("Rook", "302", 1870, 1550, 1800, 2080, 1510),
        ("Ivy", "423", 1650, 1590, 2020, 1880, 2240),
    ])


def gap():
    return roster([
        ("Kai", "021", 2460, 2260, 2360, 2280, 2190),
        ("Nox", "012", 1900, 1620, 1600, 1420, 1380),
        ("Flint", "104", 1350, 1560, 1300, 1200, 1320),
        ("Jett", "120", 1440, 1680, 1510, 1350, 1270),
        ("Luna", "231", 1390, 1500, 1790, 1640, 1380),
        ("Vex", "203", 1470, 1220, 1610, 1380, 1200),
        ("Nova", "321", 1270, 1360, 1450, 1580, 1310),
        ("Ash", "324", 1350, 1380, 1570, 1760, 1410),
        ("Rook", "413", 1230, 1300, 1230, 1310, 1510),
        ("Ivy", "423", 1220, 1360, 1550, 1390, 1610),
    ])


def accept(players, uid, offer):
    players[uid].update(emergency_fill=True, emergency_role=offer.role)


class OpenRescue(unittest.TestCase):
    def test_single_volunteer_alternatives_are_exact(self):
        players = one()
        result = diagnose(players, {})
        self.assertEqual(result.offers, {7: Offer("Support", 380, True, 1860),
                                        8: Offer("Support", 290, True, 1950)})
        self.assertEqual(result.missing, ("Support",))
        self.assertIsNone(result.cap)
        self.assertIsNone(result.plan)
        self.assertEqual(players, one())
        with self.assertRaises(TypeError):
            result.offers[1] = result.offers[7]
        for uid, offer in result.offers.items():
            trial = one()
            accept(trial, uid, offer)
            self.assertEqual(rules.earliest(trial), tuple(trial))
            self.assertEqual(diagnose(trial, {}), Diagnosis())
            a, b = rules.balance(list(trial.values()))[:2]
            self.assertEqual(sum(rules.bonus(p) for p in a + b), 20)

    def test_pair_works_in_both_orders_without_overwriting_consent(self):
        for first, last in [(3, 8), (8, 3)]:
            players = two()
            result = diagnose(players, {})
            self.assertEqual(result.missing, ("Jungle", "Support"))
            self.assertEqual(result.offers, {3: Offer("Jungle", 200, False, 1990),
                                            8: Offer("Support", 290, False, 1950)})
            accept(players, first, result.offers[first])
            locked = deepcopy(players[first])
            next_step = diagnose(players, {})
            self.assertEqual(list(next_step.offers), [last])
            self.assertTrue(next_step.offers[last].ready)
            self.assertEqual(next_step.offers[last].role, result.offers[last].role)
            accept(players, last, next_step.offers[last])
            self.assertEqual(players[first], locked)
            a, b = rules.balance(list(players.values()))[:2]
            self.assertEqual(sum(rules.bonus(p) for p in a + b), 40)

    def test_first_eligible_waitlisted_player_enables_one_volunteer(self):
        players = one()
        players[2]["role_ratings"] = dict.fromkeys(ROLES, 3000)
        players[7]["role_ratings"]["Support"] = 1500
        self.assertFalse(diagnose(players, {}).offers)
        waiting = {uid: dict(one()[2], discord_id=uid) for uid in (11, 12)}
        before = deepcopy(waiting)
        result = diagnose(players, waiting)
        self.assertEqual(result.offers, {8: Offer("Support", 290, True, 1950)})
        self.assertEqual(waiting, before)
        accept(players, 8, result.offers[8])
        selected = rules.earliest({**players, **waiting})
        self.assertEqual(selected, (1, 3, 4, 5, 6, 7, 8, 9, 10, 11))

    def test_minimum_exception_only_for_current_ten(self):
        players = gap()
        result = diagnose(players, {})
        self.assertEqual(result.cap, 560)
        self.assertFalse(result.offers)
        self.assertIsNone(rules.balance(list(players.values()), substitution_cap=559))
        a, b, difference = result.plan[:3]
        self.assertEqual(difference, 20)
        self.assertEqual([abs(x["role_ratings"][r] - y["role_ratings"][r])
                          for r, x, y in zip(ROLES, a, b)], [560, 120, 180, 180, 100])
        self.assertTrue(all(p["assigned_role"] == p["primary_role"] for p in a + b))
        self.assertEqual(players, gap())
        players[1]["role_ratings"]["Top"] = 2400
        self.assertEqual(a[0]["role_ratings"]["Top"], 2460)
        self.assertEqual(diagnose(players, {}), Diagnosis())
        self.assertEqual(diagnose(gap(), {11: dict(players[1], discord_id=11)}), Diagnosis())

    def test_normal_limit_volunteer_and_admin_alternative(self):
        players = gap()
        players[1]["role_ratings"]["Support"] = 1600
        result = diagnose(players, {})
        self.assertEqual(result.cap, 560)
        self.assertEqual(result.offers, {1: Offer("Support", 90, True, 1600)})

    def test_no_fill_or_override_when_both_would_be_required(self):
        players = one()
        players[2]["role_ratings"] = dict.fromkeys(ROLES, 3000)
        result = diagnose(players, {})
        self.assertEqual(result.missing, ("Support",))
        self.assertFalse(result.offers)
        self.assertIsNone(result.cap)

    def test_all_fill_no_redundant_projections(self):
        players = gap()
        for p in players.values():
            p["third_role"] = "Fill"
        with patch.object(rules, "balance", wraps=rules.balance) as balance:
            result = diagnose(players, {})
            self.assertFalse(result.offers)
            self.assertEqual(result.cap, 520)
            balance.assert_called_once()

    def test_overlapping_preferences_can_block_without_individual_shortages(self):
        # Just three players can play the four bot lane positions between them.
        players = roster([(str(i), "012" if i < 7 else "234", *([1800] * 5)) for i in range(10)])
        result = diagnose(players, {})
        self.assertFalse(result.missing)
        self.assertIsNone(result.cap)
        self.assertEqual(set(result.offers), set(range(1, 8)))
        self.assertTrue(all(offer.ready for offer in result.offers.values()))

    def test_tied_multi_fill_keeps_remaining_plan_when_one_agrees(self):
        players = roster([(str(i), "012", *([1800] * 5)) for i in range(10)])
        first = diagnose(players, {})
        self.assertEqual(sorted(o.role for o in first.offers.values()), ["ADC", "ADC", "Support", "Support"])
        for uid, offer in first.offers.items():
            trial = deepcopy(players)
            accept(trial, uid, offer)
            rest = diagnose(trial, {})
            self.assertEqual(rest.offers, {u: o for u, o in first.offers.items() if u != uid})

    def test_reject_stale_and_incomplete_inputs(self):
        players = one()
        self.assertEqual(diagnose(players, {7: players[7]}), Diagnosis())
        self.assertEqual(diagnose({k: p for k, p in players.items() if k != 1}, {}), Diagnosis())
        for update in (dict(discord_id=2), dict(third_role=None), dict(role_ratings={}),
                       dict(emergency_fill=True, emergency_role="Top")):
            players = one()
            players[1].update(update)
            self.assertEqual(diagnose(players, {}), Diagnosis())
