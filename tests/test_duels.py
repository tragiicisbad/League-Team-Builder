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
        store.act(self.db, self.d, 1, 'ready')
        store.act(self.db, self.d, 2, 'ready')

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

    def panel(self):
        lease, old = store.claim_panel(self.db, 4, 6)
        self.assertIsNone(old)
        self.assertIsNone(store.claim_panel(self.db, 4, 6))
        store.bind_panel(self.db, 4, 6, 88, lease)

    def test_direct_without_match_and_pair_limit(self):
        self.panel()
        self.db.execute('DELETE FROM matches')
        d = store.direct(self.db, 4, 88, 6, 101, 3, 4)
        self.assertEqual(d.source, -101)
        store.act(self.db, d, 4, 'accept')
        store.act(self.db, d, 4, 'ready')
        store.act(self.db, d, 3, 'ready')
        store.predict(self.db, d, 11, 'blue', 10)
        store.predict(self.db, d, 12, 'red', 10)
        with patch('time.time', return_value=time.time()+121):
            store.act(self.db, d, 3, 'a')
            store.act(self.db, d, 4, 'a')
        self.assertEqual(store.rating(self.db, 4, 3), 1016)
        self.assertEqual(coins.available(self.db, 4, 11), 110)
        self.db.execute('INSERT INTO matches VALUES(55)')
        with self.assertRaisesRegex(ValueError, "24 hours"):
            store.invite(self.db, 4, 55, 6, 103, 4, 3)
        with self.assertRaisesRegex(ValueError, "24 hours"):
            store.direct(self.db, 4, 88, 6, 103, 4, 3)
        with patch('time.time', return_value=time.time()+86525):
            store.direct(self.db, 4, 88, 6, 103, 4, 3)

    def test_postgame_prevents_direct_rematch(self):
        self.panel()
        self.accept()
        self.advance()
        store.act(self.db, self.d, 14, 'resolve_b', True)
        with self.assertRaisesRegex(ValueError, "24 hours"):
            store.direct(self.db, 4, 88, 6, 103, 2, 1)
        store.direct(self.db, 4, 88, 6, 104, 2, 3)

    def test_direct_validation_and_retry(self):
        self.panel()
        for args in [(5, 88, 6, 3, 4), (4, 87, 6, 3, 4), (4, 88, 7, 3, 4),
                     (4, 88, 6, 3, 3), (4, 88, 6, 1, 4)]:
            with self.assertRaises(ValueError):
                store.direct(self.db, *args[:3], 101, *args[3:])
        d = store.direct(self.db, 4, 88, 6, 101, 3, 4)
        store.act(self.db, d, 4, 'decline')
        with self.assertRaisesRegex(ValueError, "ten minutes"):
            store.direct(self.db, 4, 88, 6, 102, 3, 4)
        with patch('time.time', return_value=time.time()+601):
            store.direct(self.db, 4, 88, 6, 102, 3, 4)

    def test_panel_and_player_picker(self):
        from unittest.mock import AsyncMock
        async def exercise():
            async def run(fn, *args):
                return fn(self.db, *args)
            async def history(limit):
                for item in []:
                    yield item
            room = SimpleNamespace(id=6, name='1v1', history=history,
                                   send=AsyncMock(), fetch_message=AsyncMock())
            panel = SimpleNamespace(id=88, author=SimpleNamespace(id=500), embeds=[ui.rules()],
                components=[SimpleNamespace(children=[SimpleNamespace(custom_id='pcl:duel:'+key)
                                                       for key in ('join', 'leave', 'direct', 'rank')])])
            room.send.return_value = room.fetch_message.return_value = panel
            guild = SimpleNamespace(text_channels=[room], get_member=Mock(return_value=None))
            bot = Mock(user=panel.author, get_guild=Mock(return_value=guild))
            service = ui.Service(SimpleNamespace(bot=bot, membership_guild_id=lambda: 4))
            with patch.object(ui, 'run', run):
                await service.ensure_panel()
                await service.ensure_panel()
                room.send.assert_awaited_once()
                room.fetch_message.assert_awaited_once_with(88)
                self.assertTrue(room.send.call_args.kwargs['view'].is_persistent())
                player = SimpleNamespace(id=3, roles=[SimpleNamespace(name='Verified')], bot=False)
                i = SimpleNamespace(user=player, guild_id=4, guild=guild, channel_id=6, channel=room,
                                    message=panel, is_expired=lambda: False,
                                    response=SimpleNamespace(defer=AsyncMock(), is_done=lambda: True),
                                    followup=AsyncMock())
                await service.interact(i, 'direct')
                self.assertTrue(i.followup.send.call_args.kwargs['ephemeral'])
                picker = i.followup.send.call_args.kwargs['view'].children[0]
                self.assertIsInstance(picker, ui.discord.ui.UserSelect)
                i.data = {'values': ['5']}
                for candidate in (None, SimpleNamespace(bot=True), SimpleNamespace(bot=False, roles=[])):
                    guild.get_member.return_value = candidate
                    await picker.callback(i)
                    self.assertIn('verified member', i.followup.send.call_args.args[0])
                room.send.assert_awaited_once()
                guild.get_member.return_value = SimpleNamespace(bot=False, roles=player.roles)
                room.send.return_value = SimpleNamespace(id=112, jump_url='link')
                service.refresh = AsyncMock()
                await picker.callback(i)
                service.refresh.assert_awaited_once_with(112)
                self.assertEqual(store.load(self.db, 4, 112).b, 5)
        asyncio.run(exercise())

    def join(self, *uids):
        for uid in uids:
            store.queue_action(self.db, 4, 6, 88, uid, True)

    def match(self, post=301):
        ids = set(store.waiting(self.db, 4))
        pair = store.matchup(self.db, 4, ids)
        return store.match_queue(self.db, 4, 6, post, pair, ids)

    def test_accept_alone_never_opens_predictions(self):
        db = self.db
        store.act(db, self.d, 2, 'accept')
        deadline = self.d.deadline
        for actor in (12, 1, 1):
            d = store.load(db, 4, 100)
            if actor == 1 and d.state == 'ready':
                store.act(db, d, actor, 'ready')
            else:
                with self.assertRaises(ValueError):
                    store.act(db, d, actor, 'ready')
            self.assertEqual(d.deadline, deadline)
            with self.assertRaises(ValueError):
                store.predict(db, d, 11, 'blue', 10)
            self.assertIsNone(db.execute("SELECT post FROM pcl_pools").fetchone())
        d = store.load(db, 4, 100)
        store.act(db, d, 2, 'ready')
        self.assertEqual(d.state, 'open')
        with self.assertRaises(ValueError):
            store.act(db, d, 2, 'ready')
        self.assertEqual(db.execute("SELECT post FROM pcl_pools").fetchall(), [(-100,)])

    def test_queue_timeout_retains_ready_priority_after_reload(self):
        self.panel()
        self.join(3, 4, 5)
        d = self.match()
        self.assertEqual((d.a, d.b, d.state), (3, 4, 'ready'))
        store.act(self.db, d, 4, 'ready')
        with patch('time.time', return_value=d.deadline):
            late = store.load(self.db, 4, d.post)
            store.tick(self.db, late)
            with self.assertRaises(ValueError):
                store.act(self.db, late, 3, 'ready')
        self.assertEqual(store.waiting(self.db, 4), [4, 5])
        self.assertEqual(self.match(302).a, 4)
        self.assertFalse(ui.standings(self.db, 4))
        self.assertFalse(self.db.execute('SELECT * FROM pcl_pools').fetchall())

    def test_queue_decline_and_ready_withdrawal(self):
        self.panel()
        self.join(3, 4, 5)
        d = self.match()
        store.act(self.db, d, 3, 'ready')
        store.act(self.db, d, 4, 'decline')
        self.assertEqual(store.waiting(self.db, 4), [3, 5])
        d = self.match(302)
        store.act(self.db, d, 3, 'ready')
        store.act(self.db, d, 3, 'decline')
        self.assertFalse(store.waiting(self.db, 4))

    def test_queue_eligibility_and_racing_leave(self):
        self.panel()
        self.join(3, 4)
        for uid in [1, 3]:
            with self.assertRaises(ValueError):
                self.join(uid)
        with self.assertRaises(ValueError):
            store.direct(self.db, 4, 88, 6, 301, 5, 3)
        self.join(5)
        ids = {3, 4}
        pair = store.matchup(self.db, 4, ids)
        self.assertEqual(store.waiting(self.db, 4), [3, 4, 5])
        store.queue_action(self.db, 4, 6, 88, 4, False)
        with self.assertRaises(ValueError):
            store.match_queue(self.db, 4, 6, 301, pair, ids)
        self.assertEqual(store.waiting(self.db, 4), [3, 5])

    def test_queue_skips_blocked_pair_and_releases_both(self):
        self.panel()
        self.db.execute("INSERT INTO duel_pairs VALUES (4,3,4,%s)", (time.time()+1000,))
        self.join(3, 4, 5, 6)
        d = self.match()
        self.assertEqual((d.a, d.b), (3, 5))
        other = self.match(302)
        self.assertEqual((other.a, other.b), (4, 6))
        for uid in (3, 5):
            store.act(self.db, d, uid, 'ready')
        self.assertEqual(d.state, 'open')
        self.assertEqual(store.load(self.db, 4, other.post).state, 'ready')
        self.assertEqual(self.db.execute("SELECT uid FROM duel_queue ORDER BY uid").fetchall(), [(4,), (6,)])

    def test_direct_timeout_does_not_auto_queue(self):
        self.panel()
        d = store.direct(self.db, 4, 88, 6, 301, 3, 4)
        store.act(self.db, d, 4, 'accept')
        store.act(self.db, d, 3, 'ready')
        with patch('time.time', return_value=d.deadline+1):
            store.tick(self.db, d)
        self.assertEqual(d.state, 'void')
        self.assertFalse(store.waiting(self.db, 4))

    def test_ready_controls(self):
        async def render():
            service = ui.Service(SimpleNamespace(bot=Mock(), membership_guild_id=lambda: 4))
            guild = Mock(get_member=lambda uid: SimpleNamespace(display_name=str(uid)))
            store.act(self.db, self.d, 2, 'accept')
            store.act(self.db, self.d, 1, 'ready')
            card, view = service.display(guild, *ui.snapshot(self.db, 4, 100))
            self.assertIn('1/2', card.title)
            self.assertIn('Predictions closed', card.description)
            self.assertEqual([b.custom_id for b in view.children],
                             ['pcl:duel:ready', 'pcl:duel:decline', 'pcl:duel:rank'])
        asyncio.run(render())

    def test_idle_deadline_activity_and_restart(self):
        self.panel()
        db = self.db
        with patch('time.time', return_value=100):
            self.join(3)
            self.assertTrue(store.bind_board(db, 4, None, 700))
            self.assertFalse(store.bind_board(db, 4, None, 701))
            self.assertEqual(store.board(db, 4), (700, 3700, 0, 88, [(3, 100, 1000)]))
        with patch('time.time', return_value=200):
            with self.assertRaises(ValueError):
                self.join(3)
            self.assertEqual(store.board(db, 4)[1], 3700)
            store.queue_action(db, 4, 6, 700, 4, True)
            self.assertEqual(store.board(db, 4)[1], 3800)
        with patch('time.time', return_value=300):
            store.queue_action(db, 4, 6, 700, 4, False)
            store.setup(db)
            self.assertEqual(store.board(db, 4)[1], 3900)
        with patch('time.time', return_value=3899):
            self.assertEqual(store.waiting(db, 4), [3])
        with patch('time.time', return_value=3900):
            self.assertEqual(store.board(db, 4), (700, None, 1, 88, []))
            with self.assertRaises(ValueError):
                store.queue_action(db, 4, 6, 700, 5, True)
            self.assertTrue(store.bind_board(db, 4, 700, None))
            self.join(5)
            self.assertEqual(store.waiting(db, 4), [5])
            with self.assertRaises(ValueError):
                store.queue_action(db, 4, 6, 700, 6, True)

    def test_idle_isolation_and_restored_priority(self):
        self.panel()
        db = self.db
        self.accept()
        store.predict(db, self.d, 11, 'blue', 10)
        self.join(3, 4, 5)
        checking = self.match()
        store.act(db, checking, 3, 'ready')
        db.execute('UPDATE duel_waiting_board SET deadline=1 WHERE guild=4')
        self.assertTrue(store.expire_queue(db, 4))
        self.assertFalse(store.waiting(db, 4))
        self.assertEqual(store.load(db, 4, checking.post).state, 'ready_a')
        self.assertEqual(store.load(db, 4, 100).state, 'open')
        self.assertEqual(coins.available(db, 4, 11), 90)
        store.act(db, checking, 4, 'decline')
        self.assertEqual(store.waiting(db, 4), [3])
        self.assertAlmostEqual(store.board(db, 4)[1], time.time()+3600, delta=2)

    def test_upgrade_expires_legacy_queue(self):
        self.panel()
        self.db.execute('INSERT INTO duel_queue VALUES(4,3,100,NULL)')
        self.db.execute('INSERT INTO duel_queue VALUES(4,4,200,NULL)')
        self.db.execute('INSERT INTO duel_queue VALUES(5,9,300,NULL)')
        with patch('time.time', return_value=3800):
            store.setup(self.db)
            self.assertFalse(store.waiting(self.db, 4))
            self.assertEqual(store.waiting(self.db, 5), [9])

    def test_live_waiting_card_and_expiry(self):
        from unittest.mock import AsyncMock
        async def exercise():
            async def run(fn, *args):
                return fn(self.db, *args)
            self.panel()
            self.join(3)
            self.db.execute('INSERT INTO duel_ranks VALUES (4,3,1016,1,0)')
            room = SimpleNamespace(id=6, send=AsyncMock(), get_partial_message=Mock())
            message = SimpleNamespace(id=700, edit=AsyncMock(), delete=AsyncMock())
            room.send.return_value = room.get_partial_message.return_value = message
            s = ui.Service(SimpleNamespace(bot=Mock(), membership_guild_id=lambda: 4))
            with patch.object(ui, 'run', run):
                await s.update_board(room)
                await s.update_board(room)
                room.send.assert_awaited_once()
                card = room.send.call_args.kwargs['embed']
                self.assertIn('1/2 registered', card.description)
                self.assertIn('<@3> · **1,016**', card.fields[0].value)
                self.assertIn('Joined <t:', card.fields[0].value)
                self.assertTrue(room.send.call_args.kwargs['view'].is_persistent())
                self.db.execute('UPDATE duel_waiting_board SET deadline=1')
                await s.update_board(room)
                self.assertIn('Expired', message.edit.call_args.kwargs['embed'].title)
                self.assertIsNone(message.edit.call_args.kwargs['view'])
                self.assertIn('/4/6/88', message.edit.call_args.kwargs['embed'].description)
                self.join(4)
                await s.update_board(room)
                store.queue_action(self.db, 4, 6, 700, 4, False)
                await s.update_board(room)
                message.delete.assert_awaited_once()
        asyncio.run(exercise())

    def test_waiting_card_limits(self):
        card = ui.waiting_card([(10**18+i, 1800000000, 1100) for i in range(20)], 1800003600)
        self.assertLessEqual(len(card.fields[0].value), 1024)
        self.assertIn('+ 8 more', card.fields[0].value)
