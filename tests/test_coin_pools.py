import random
import sqlite3
import time
import unittest
from unittest.mock import patch

import captain_auction as auction
import coin_pools as pools
from coin_predictions import context, panel
from test_ticketing import SQLiteConnection


class CoinTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", factory=SQLiteConnection)
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE pcl_captain_coins(guild BIGINT, player BIGINT, earned BIGINT, spent BIGINT)")
        pools.setup(self.db)
        for uid in (1, 2, 3):
            self.db.execute("INSERT INTO pcl_captain_coins VALUES (10,%s,1000,0)", (uid,))
        for post in (11, 12):
            self.db.execute("""INSERT INTO pcl_pools(guild,post,channel,deadline,number)
                               VALUES (10,%s,99,%s,1)""", (post, time.time()+120))

    def place(self, uid, side, amount, own=None, reserved=0, post=11, preview=False):
        return pools.place(self.db, 10, post, uid, side, amount, own, reserved, preview=preview)

    def enable_house(self):
        self.db.execute("INSERT INTO pcl_house_pools(post) VALUES (11)")

    def test_house_lock_win_and_reverse(self):
        self.enable_house()
        self.assertEqual(self.place(1, "blue", None, preview=True), (1000, 500, 250))
        self.assertEqual(self.place(1, "blue", 900), (900, 500, 250))
        self.assertEqual(self.place(2, "blue", 101), (101, 101, 50))
        self.assertEqual(self.place(3, "blue", 1), (1, 1, 0))
        self.assertEqual(auction.balance(self.db, 10, 1), 100)
        self.db.execute("UPDATE pcl_pools SET deadline=1 WHERE post=11")
        self.assertTrue(pools.finish(self.db, 10, 11, "locked"))
        self.assertEqual(auction.balance(self.db, 10, 1), 500)
        with self.assertRaises(ValueError):
            self.place(3, "red", 50)
        self.assertTrue(pools.finish(self.db, 10, 11, "blue", 30))
        self.assertFalse(pools.finish(self.db, 10, 11, "blue", 30))
        self.assertEqual(pools.balances(self.db, 10), {1: (1250, 0), 2: (1050, 0), 3: (1000, 0)})
        self.assertEqual(pools.reverse(self.db, 10, 30), 11)
        self.assertEqual(pools.balances(self.db, 10), dict.fromkeys((1, 2, 3), (1000, 0)))

    def test_house_loss_and_legacy_hold(self):
        self.enable_house()
        self.place(1, "red", 700)
        self.place(1, "red", 200, post=12)
        pools.finish(self.db, 10, 11, "blue", 30)
        self.assertEqual(pools.balances(self.db, 10)[1], (500, 200))
        pools.finish(self.db, 10, 12, "blue", 31)
        self.assertEqual(auction.balance(self.db, 10, 1), 500)

    def test_house_void_and_duel(self):
        self.enable_house()
        self.place(1, "red", 100)
        pools.finish(self.db, 10, 11, "void")
        self.assertEqual(auction.balance(self.db, 10, 1), 1000)
        self.db.execute("UPDATE pcl_pools SET post=-12 WHERE post=12")
        self.assertEqual(self.place(1, "blue", 100, post=-12), (100, 0, 0))
        pools.finish(self.db, 10, -12, "red")
        self.assertEqual(auction.balance(self.db, 10, 1), 1000)

    def test_opposing_pick_replaces_house(self):
        self.enable_house()
        self.place(1, "red", 900)
        self.assertEqual(self.place(2, "blue", 800), (800, 800, 900))
        pools.finish(self.db, 10, 11, "blue", 30)
        self.assertEqual(auction.balance(self.db, 10, 1), 100)
        self.assertEqual(auction.balance(self.db, 10, 2), 1900)

    def test_house_display(self):
        picks = [(1, "blue", 800)]
        card = panel(1, 100, "open", picks, house=True)
        self.assertIn("500 vs house", card.fields[0].value)
        self.assertIn("300 unmatched", card.fields[0].value)
        self.assertIn("250 coins won", panel(1, 100, "blue", picks, house=True).description)
        self.assertNotIn("house", panel(1, 100, "void", picks, house=True).title.lower())
        self.assertEqual(pools.payouts([], "blue", house=True), {})

    def test_extreme_and_proportional(self):
        picks = [(1, "red", 1000), (2, "blue", 1)]
        self.assertEqual(pools.payouts(picks, "red"), {1: 1, 2: -1})
        self.assertEqual(pools.payouts(picks, "blue"), {1: -2, 2: 2})
        picks = [(1, "red", 8000000), (2, "blue", 950), (3, "blue", 50)]
        self.assertEqual(pools.payouts(picks, "blue"), {1: -2000, 2: 1900, 3: 100})
        self.assertEqual(pools.payouts(picks, "red"), {1: 1000, 2: -950, 3: -50})

    def test_lock_and_settlement(self):
        self.place(1, "red", 1000)
        self.place(2, "blue", 1)
        self.assertEqual(auction.balance(self.db, 10, 1), 0)
        self.assertFalse(pools.finish(self.db, 10, 11, "locked"))
        self.db.execute("UPDATE pcl_pools SET deadline=1 WHERE post=11")
        with self.assertRaises(ValueError):
            self.place(3, "blue", 1)
        self.assertTrue(pools.finish(self.db, 10, 11, "locked"))
        self.assertEqual(auction.balance(self.db, 10, 1), 998)
        self.assertTrue(pools.finish(self.db, 10, 11, "blue", 30))
        self.assertFalse(pools.finish(self.db, 10, 11, "red", 31))
        self.assertFalse(pools.finish(self.db, 10, 11, "void"))
        self.assertEqual(auction.balance(self.db, 10, 2), 1002)
        self.assertEqual(auction.balance(self.db, 20, 2), 0)
        self.assertEqual(pools.reverse(self.db, 10, 30), 11)
        self.assertEqual(auction.balance(self.db, 10, 2), 1000)
        self.assertEqual(auction.balance(self.db, 10, 1), 1000)

    def test_all_in_auction_and_simultaneous_games(self):
        self.assertEqual(self.place(1, "blue", None, "blue", 20, preview=True), (980, 0, 0))
        for value in (0, -1, 981, 0.5, True):
            with self.assertRaises(ValueError):
                self.place(1, "blue", value, "blue", 20)
        with self.assertRaises(ValueError):
            self.place(1, "red", 1, "blue")
        self.place(1, "blue", 980, "blue", 20)
        with self.assertRaises(ValueError):
            self.place(1, "red", 1)
        with self.assertRaises(ValueError):
            self.place(1, "blue", 1, "blue", 20, 12)
        with patch.object(auction, "enabled", return_value=True):
            self.assertEqual(pools.public(self.db, 10)[1], 1000)
        pools.finish(self.db, 10, 11, "void")
        self.assertEqual(auction.balance(self.db, 10, 1), 1000)
        self.place(1, "red", 1000, post=12)
        pools.finish(self.db, 10, 12, "blue", 31)
        self.assertEqual(auction.balance(self.db, 10, 1), 1000)

    def test_team_and_display(self):
        state = dict(locked=True, teams_message=11, red=[dict(discord_id=1, captain_price=20)],
                     other_game=dict(locked=True, teams_message=12, blue=[dict(discord_id=2)]))
        self.assertEqual(context(state, 11, 1), ("red", 20))
        self.assertEqual(context(state, 12, 1), (None, 20))
        self.assertEqual(context(state, 12, 2), ("blue", 0))
        for data in (dict(test_mode=True), dict(queue_type="mayram"), dict(committed_result=True)):
            with self.assertRaises(ValueError):
                context(dict(state, **data), 11, 1)
        card = panel(42, 1000, "open", [(1, "blue", 1), (2, "red", 1000)])
        self.assertIn("3.00×", card.fields[0].value)
        self.assertIn("998 unmatched", card.fields[1].value)

    def test_conservation_and_rounding(self):
        rng = random.Random(17)
        for _ in range(2500):
            picks = [(i, rng.choice(pools.SIDES), rng.randint(1, 60)) for i in range(rng.randrange(1, 16))]
            matched = pools.allocation(picks)
            for winner in pools.SIDES:
                net = pools.payouts(picks, winner)
                self.assertEqual(sum(net.values()), 0)
                self.assertEqual(net, pools.payouts(picks[::-1], winner))
                for uid, _, stake in picks:
                    self.assertLessEqual(matched[uid], stake)
                    self.assertTrue(-matched[uid] <= net[uid] <= 2*matched[uid])
