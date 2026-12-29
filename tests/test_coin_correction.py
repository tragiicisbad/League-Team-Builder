"""Test the real settlement code against synthetic, isolated coin ledgers."""
import json
import sqlite3
import unittest
from unittest.mock import patch

import captain_auction
import coin_correction
import coin_pools
from test_ticketing import SQLiteConnection


def fixture(db, *, postgres=False):
    ids = list(range(1, 11))
    db.execute("CREATE TEMP TABLE matches (id INT, result_message_id BIGINT, winner TEXT, "
               "relationship_ids " + ("BIGINT[]" if postgres else "CORRECTION_IDS") + ")")
    db.execute("INSERT INTO matches VALUES (700,900,'red',%s)",
               (ids if postgres else json.dumps(ids),))
    db.execute("CREATE TEMP TABLE betting_matches (message_id BIGINT)")
    db.execute("""CREATE TEMP TABLE pcl_captain_coins (
        guild BIGINT, game BIGINT, player BIGINT, earned SMALLINT, spent BIGINT,
        PRIMARY KEY(guild,game,player))""")
    # coin_pools.setup is used only with an isolated fixture or the temporary
    # schema supplied by the PostgreSQL caller.
    coin_pools.setup(db)
    roster = [dict(discord_id=uid) for uid in ids]
    roster[0].update(emergency_fill=True, primary_role="Top", secondary_role="Mid",
                     third_role="Jungle", assigned_role="Support")
    roster[5]["captain_price"] = 30
    for uid in (6, 11, 12):
        for previous in range(100):
            db.execute("INSERT INTO pcl_captain_coins VALUES(8,%s,%s,8,0)", (previous, uid))
    captain_auction.settle(db, 8, 700, roster, set(ids[5:]))
    return dict(guild=8, game=700, post=900, number=30,
                blue=ids[:5], red=ids[5:], old="red", new="blue")


def pool(db, post=900, *, house=False):
    db.execute("""INSERT INTO pcl_pools (guild,post,channel,deadline,number)
        VALUES(8,%s,33,4102444800,30)""", (post,))
    if house:
        db.execute("INSERT INTO pcl_house_pools VALUES(%s)", (post,))


class CoinCorrectionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(sqlite3.converters, {"CORRECTION_IDS": json.loads}))
        self.db = sqlite3.connect(":memory:", factory=SQLiteConnection,
                                  detect_types=sqlite3.PARSE_DECLTYPES)
        self.addCleanup(self.db.close)
        if hasattr(self.db, "autocommit"):
            self.db.autocommit = False
        self.db.create_function("pg_try_advisory_xact_lock", 1, lambda key: key == 737015204303)
        self.options = fixture(self.db)

    def run_change(self, **kw):
        return coin_correction.correct(self.db, **{**self.options, **kw})

    def test_preview_and_repeat_guard(self):
        before = self.db.total_changes
        preview = self.run_change()
        self.assertEqual(self.db.total_changes, before)
        self.assertEqual((preview["rewards"], preview["picks"], preview["pool"]), (10, 0, "absent"))
        self.assertEqual(self.run_change(apply=True), preview)
        self.assertEqual(self.db.execute("""SELECT player,earned,spent FROM pcl_captain_coins
            WHERE game=700 AND player IN (1,6) ORDER BY player""").fetchall(),
                         [(1, 28, 0), (6, 5, 30)])
        with self.assertRaises(ValueError):
            self.run_change(apply=True)
        self.db.execute("UPDATE matches SET winner='blue'")
        with self.assertRaises(ValueError):
            self.run_change(apply=True)

    def test_real_matched_payouts_never_reopen(self):
        pool(self.db, house=True)
        coin_pools.place(self.db, 8, 900, 11, "blue", 1, None)
        coin_pools.place(self.db, 8, 900, 12, "red", 500, None)
        coin_pools.finish(self.db, 8, 900, "red", 700)
        before = coin_pools.balances(self.db, 8)
        changes = self.run_change(apply=True)
        self.assertEqual(changes["picks"], 2)
        self.assertEqual(changes["pool"], "settled")
        self.assertEqual(self.db.execute("SELECT state,game FROM pcl_pools").fetchone(), ("blue", 700))
        self.assertEqual(self.db.execute("""SELECT stake,matched,delta FROM pcl_picks
             ORDER BY player""").fetchall(), [(1, 1, 2), (500, 2, -2)])
        after = coin_pools.balances(self.db, 8)
        self.assertEqual(changes["adjustments"], {u: after[u][0] - before[u][0] for u in after})
        self.assertEqual((after[11][0], after[12][0]), (802, 798))
        with self.assertRaises(ValueError):
            coin_pools.place(self.db, 8, 900, 6, "red", 2, None)

    def test_house_cap_and_legacy_refund_terms(self):
        pool(self.db, house=True)
        coin_pools.place(self.db, 8, 900, 11, "red", 700, None)
        coin_pools.finish(self.db, 8, 900, "red", 700)
        self.assertEqual(self.run_change(apply=True)["adjustments"][11], -750)
        self.assertEqual(coin_pools.available(self.db, 8, 11), 300)

    def test_old_one_sided_pool_stays_refunded(self):
        pool(self.db)
        coin_pools.place(self.db, 8, 900, 11, "red", 700, None)
        coin_pools.finish(self.db, 8, 900, "red", 700)
        self.assertEqual(self.run_change(apply=True)["adjustments"][11], 0)

    def test_void_panel_stays_void(self):
        pool(self.db, house=True)
        coin_pools.place(self.db, 8, 900, 11, "red", 100, None)
        coin_pools.finish(self.db, 8, 900, "void")
        result = self.run_change(apply=True)
        self.assertEqual((result["pool"], result["picks"]), ("void", 0))
        self.assertEqual(self.db.execute("SELECT state,game FROM pcl_pools").fetchone(), ("void", None))
        self.assertEqual(coin_pools.available(self.db, 8, 11), 800)

    def test_rematch_two_and_four_only(self):
        self.db.execute("""UPDATE pcl_captain_coins SET earned=CASE WHEN player<=5 THEN 2 ELSE 4 END,
                           spent=0 WHERE game=700""")
        changes = self.run_change(rematch=True, apply=True)
        self.assertEqual([changes["adjustments"][i] for i in (1, 6)], [2, -2])

    def test_decline_when_coins_spent_reserved_or_held_for_duel(self):
        pool(self.db, house=True)
        coin_pools.place(self.db, 8, 900, 11, "red", 700, None)
        coin_pools.finish(self.db, 8, 900, "red", 700)
        with self.assertRaisesRegex(ValueError, "overdraw"):
            self.run_change(apply=True, reserved={11: 301})
        pool(self.db, -501)
        coin_pools.place(self.db, 8, -501, 11, "blue", 310, None)
        before = self.db.total_changes
        with self.assertRaisesRegex(ValueError, "overdraw"):
            self.run_change(apply=True)
        self.assertEqual(self.db.total_changes, before)
        self.assertEqual(coin_pools.balances(self.db, 8)[11], (1050, 310))

    def test_unsafe_inputs_fail_before_updates(self):
        for kw in ({"guild": 5}, {"post": 901}, {"game": 6}, {"new": "red"},
                   {"old": "blue", "new": "red"}, {"rematch": True}, {"blue": range(2, 7)},
                   {"red": range(20, 25)}, {"reserved": {1: -5}}):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.run_change(apply=True, **kw)
        self.db.create_function("pg_try_advisory_xact_lock", 1, lambda key: 0)
        with self.assertRaisesRegex(ValueError, "Another settlement"):
            self.run_change(apply=True)

    def test_reject_corrupt_receipts_or_legacy_bets(self):
        pool(self.db, house=True)
        coin_pools.place(self.db, 8, 900, 11, "red", 101, None)
        coin_pools.finish(self.db, 8, 900, "red", 700)
        for sql in ("INSERT INTO betting_matches VALUES (900)",
                    "DELETE FROM pcl_captain_coins WHERE game=700 AND player=5",
                    "UPDATE pcl_picks SET delta=51", "UPDATE pcl_picks SET matched=5",
                    "UPDATE pcl_pools SET game=NULL", "UPDATE pcl_pools SET number=40",
                    "UPDATE pcl_pools SET state='locked'", "DELETE FROM pcl_house_pools",
                    "INSERT INTO pcl_pools VALUES (8,901,33,NULL,1,30,'red',700)"):
            with self.subTest(sql=sql):
                self.db.execute("SAVEPOINT bad")
                self.db.execute(sql)
                before = self.db.total_changes
                with self.assertRaises(ValueError):
                    self.run_change(apply=True)
                self.assertEqual(self.db.total_changes, before)
                self.db.execute("ROLLBACK TO bad")
                self.db.execute("RELEASE bad")

    def test_outer_transaction_controls_rollback(self):
        pool(self.db)
        coin_pools.finish(self.db, 8, 900, "red", 700)
        before = coin_pools.balances(self.db, 8)
        self.db.commit()
        self.run_change(apply=True)
        self.db.rollback()
        self.assertEqual(coin_pools.balances(self.db, 8), before)
        self.assertEqual(self.db.execute("SELECT state FROM pcl_pools").fetchone(), ("red",))
