import asyncio
import sqlite3
import time
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_ticketing import SQLiteConnection
import coin_pools as coins
import coin_predictions
import duel_discord as ui
import duel_store as store


class Duels(unittest.TestCase):
    def setUp(self):
        db = self.db = sqlite3.connect(":memory:", factory=SQLiteConnection)
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE matches(result_message_id BIGINT);
            INSERT INTO matches VALUES(55);
            CREATE TABLE pcl_captain_coins(guild BIGINT,player BIGINT,earned BIGINT,spent BIGINT);
            INSERT INTO pcl_captain_coins VALUES(4,11,100,0),(4,12,100,0);
        """)
        coins.setup(db)
        store.setup(db)
        self.ids = list(range(1, 11))
        self.assertTrue(store.window(db, 4, 55, 81, self.ids))
        ui.bind(db, 4, 55, 90)
        self.d = store.invite(db, 4, 55, 6, 100, 1, 2)

    def accept(self):
        store.act(self.db, self.d, 2, 'accept')

    def advance(self, seconds=121):
        with patch('time.time', return_value=time.time()+seconds):
            store.tick(self.db, self.d)

    def test_roster_and_expiry(self):
        self.assertFalse(store.window(self.db, 4, 55, 81, self.ids))
        self.assertFalse(store.window(self.db, 4, 56, 82, [1]*10))
        self.assertEqual(ui.roster(self.db, 4, 90), (55, self.ids))
        with self.assertRaises(ValueError):
            ui.roster(self.db, 5, 90)
        for pair in [(1, 3), (3, 3), (3, 22)]:
            with self.assertRaises(ValueError):
                store.invite(self.db, 4, 55, 6, 101, *pair)
        self.advance()
        self.assertEqual(self.d.state, 'void')
        with patch('time.time', return_value=time.time()+601), self.assertRaises(ValueError):
            ui.roster(self.db, 4, 90)

    def test_consent_and_rollback(self):
        with self.assertRaises(ValueError):
            store.act(self.db, self.d, 1, 'accept')
        self.db.execute('DELETE FROM matches')
        with self.assertRaises(ValueError):
            self.accept()
        store.act(self.db, self.d, 2, 'decline')
        self.assertEqual(self.d.state, 'void')

    def test_prediction_and_settlement(self):
        db, d = self.db, self.d
        self.accept()
        for player in (1, 2):
            with self.assertRaises(ValueError):
                store.predict(db, d, player, 'red', 1)
        with self.assertRaises(ValueError):
            store.predict(db, d, 11, 'blue', 100, reserved=1)
        store.predict(db, d, 11, 'blue', 20, preview=True)
        self.assertEqual(coins.available(db, 4, 11), 100)
        store.predict(db, d, 11, 'blue', 20)
        with self.assertRaises(ValueError):
            store.predict(db, d, 11, 'red', 10)
        store.predict(db, d, 12, 'red', 100)
        self.assertEqual(coins.available(db, 4, 12), 0)
        with self.assertRaises(ValueError):
            store.act(db, d, 1, 'a')
        self.advance()
        self.assertEqual(coins.available(db, 4, 12), 60)
        with self.assertRaises(ValueError):
            store.predict(db, d, 13, 'blue', 1)
        store.act(db, d, 1, 'a')
        with self.assertRaises(ValueError):
            store.act(db, d, 1, 'b')
        self.assertFalse(ui.standings(db, 4))
        store.act(db, store.load(db, 4, 100), 2, 'a')
        self.assertEqual(ui.standings(db, 4), [(1, 1016, 1, 0), (2, 984, 0, 1)])
        self.assertEqual(coins.balances(db, 4), {11: (140, 0), 12: (60, 0)})
        with self.assertRaises(ValueError):
            store.act(db, store.load(db, 4, 100), 2, 'a')
        with self.assertRaises(ValueError):
            store.invite(db, 4, 55, 6, 102, 3, 1)

    def test_dispute(self):
        self.accept()
        store.predict(self.db, self.d, 11, 'blue', 20)
        self.advance()
        store.act(self.db, self.d, 1, 'a')
        store.act(self.db, self.d, 2, 'b')
        self.assertEqual(self.d.state, 'disputed')
        for uid, staff in [(1, True), (11, True), (13, False)]:
            for action in ('resolve_a', 'void'):
                with self.assertRaises(ValueError):
                    store.act(self.db, self.d, uid, action, staff)
        store.act(self.db, self.d, 13, 'resolve_b', True)
        self.assertEqual(self.d.winner, 2)
        self.assertEqual(coins.available(self.db, 4, 11), 100)

    def test_expired(self):
        self.accept()
        store.predict(self.db, self.d, 11, 'blue', 20)
        self.advance(3000)
        self.assertEqual(self.d.state, 'void')
        self.assertEqual(coins.available(self.db, 4, 11), 100)
        self.assertFalse(ui.standings(self.db, 4))

    def test_recovery_isolation(self):
        self.accept()
        self.db.execute("INSERT INTO pcl_pools VALUES (4,100,6,201,2000,81,'open',NULL)")
        service = Mock(snapshot=Mock(return_value={}))
        with patch.object(coin_predictions, 'connect', return_value=nullcontext(self.db)):
            asyncio.run(coin_predictions.Service.recover(service, 4))
        service.cancel.assert_called_once_with(100)
        ui.clean(self.db, self.d.id, 1)
        self.assertEqual(ui.active(self.db, 4), [(100,)])
        ui.discard(self.db, 4, 100)
        self.assertFalse(ui.active(self.db, 4))
        self.assertEqual(store.load(self.db, 4, 100).state, 'void')

    def test_controls(self):
        async def render():
            service = ui.Service(SimpleNamespace(bot=Mock(), membership_guild_id=lambda: 4))
            guild = Mock(get_member=lambda uid: SimpleNamespace(display_name=str(uid)))
            for expected in ('accept', 'red', 'a'):
                _, view = service.display(guild, *ui.snapshot(self.db, 4, 100))
                self.assertTrue(view.is_persistent())
                self.assertIn('pcl:duel:'+expected, [item.custom_id for item in view.children])
                if expected == 'accept':
                    self.accept()
                else:
                    self.advance()
        asyncio.run(render())
