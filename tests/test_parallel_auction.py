"""Integration coverage for live captain auctions and both match slots."""
import asyncio
from contextlib import nullcontext
from copy import deepcopy
from types import SimpleNamespace
import time
import unittest
from unittest.mock import AsyncMock, patch

import captain_auction as auction
from importlib.util import find_spec

if find_spec("test_two_game_lifecycle") is None:
    raise unittest.SkipTest("Requires the two-game lifecycle fixture from PR #141")
import test_two_game_lifecycle as lifecycle
import test_two_game_settlement as settlement


class ParallelAuction(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.object(auction, "BIDDING_PAUSED", False))
        self.enterContext(patch.object(auction, "enabled", return_value=True))
        self.enterContext(patch.object(auction, "wallet", return_value=100))
        self.enterContext(patch("draft_ranks.draft_snapshot", new_callable=AsyncMock, return_value={}))
        self.sim = lifecycle.TwoGameLifecycle()
        self.sim.addCleanup = self.addCleanup
        await self.sim.asyncSetUp()
        self.sim.guild.me.bot = True

    async def open_draft(self, start, price):
        sim, app = self.sim, self.sim.app
        app.active_queue_type = "captains"
        app.player_queue.update(sim.roster(range(start, start+10)))
        app.bot.get_emoji = lambda uid: None
        app.captain_participation = lambda ids: [list(ids), list(ids)]
        app.captain_ratings = lambda roster: {uid: 1000+uid for uid in roster}
        app.approved_profile_urls = lambda *args: {}
        await app.start_captain_draft(sim.channel, confirmed_ids=set(app.player_queue))
        d = app.captain_draft
        self.addCleanup(d.stop)
        self.addCleanup(d.auction_task.cancel)
        i = sim.interaction(d.message.id)
        i.user = SimpleNamespace(id=start+9)
        await auction.submit(d, i, price)
        self.assertEqual(auction.leader(d.auction), [start+9, price])
        return d

    async def lock_teams(self, d):
        app = self.sim.app
        d.auction_task.cancel()
        d.auction["end"] = time.time()-1
        await asyncio.wait_for(auction.close_at_deadline(d), timeout=2)
        remaining = d.remaining_players()
        d.assignments = [dict(zip(app.ROLES, [cap]+remaining[i*4:i*4+4]))
                         for i,cap in enumerate(d.captains)]
        d.teams = [list(team.values()) for team in d.assignments]
        d.confirmed = [True, True]
        await app.generate_teams(self.sim.guild.context(self.sim.channel), drafted=d)
        d.completed = True
        d.stop()
        app.save_queue_snapshot()
        self.assertTrue(app.queue_locked)

    async def test_two_captain_prices_and_voice_ids_survive_restart(self):
        sim = self.sim
        await self.lock_teams(await self.open_draft(10, 30))
        await sim.launch("captains")
        d = await self.open_draft(20, 35)
        stale = sim.interaction(d.message.id)
        stale.user = SimpleNamespace(id=19)
        await auction.submit(d, stale, 55)
        self.assertEqual(auction.leader(d.auction), [29, 35])
        await self.lock_teams(d)
        await sim.restart()
        first = sim.app.other_game
        second = sim.app.queue_snapshot()
        for game, uid, price in ((first,19,30), (second,29,35)):
            self.assertEqual([(p["discord_id"], p["captain_price"]) for p in
                              game["blue"]+game["red"] if "captain_price" in p], [(uid,price)])
            self.assertEqual(game["voice"]["captains"], [uid,uid-1])
            self.assertEqual([p["discord_id"] for p in game["blue"] + game["red"]
                              if p.get("draft_captain")], [uid, uid-1])
        self.assertNotEqual(first["voice"]["id"], second["voice"]["id"])

    async def test_cancel_later_auction_keeps_original_price_and_rooms(self):
        sim = self.sim
        await self.lock_teams(await self.open_draft(10, 35))
        await sim.launch("captains")
        before = deepcopy(sim.app.other_game)
        d = await self.open_draft(20, 40)
        stale = sim.interaction(d.message.id)
        stale.user = SimpleNamespace(id=28)
        with patch.object(auction, "settle") as settle:
            await sim.app.run_clear_queue_from_button(sim.interaction(sim.app.queue_message_id), "5v5")
            await auction.submit(d, stale, 50)
            settle.assert_not_called()
        self.assertEqual(sim.app.other_game, before)
        self.assertIsNone(sim.app.captain_draft)
        self.assertTrue(d.is_finished())
        await sim.restart()
        self.assertEqual(sim.app.other_game["blue"][0]["captain_price"], 35)
        self.assertIsNone(sim.app.captain_draft)

    async def test_cancel_first_match_keeps_second_auction(self):
        sim = self.sim
        await self.lock_teams(await self.open_draft(10, 45))
        await sim.launch("captains")
        d = await self.open_draft(20, 30)
        before = deepcopy(d.auction)
        with patch.object(auction, "settle") as settle:
            await sim.app.clearqueue.callback(sim.staff_command(sim.app.other_game["history_message"]))
            settle.assert_not_called()
        self.assertIsNone(sim.app.other_game)
        self.assertEqual(sim.app.captain_draft.auction, before)
        self.assertFalse(d.is_finished())

    async def test_other_result_during_bidding_then_restart(self):
        sim = self.sim
        await sim.play(10, testing=True)
        await sim.launch("captains")
        d = await self.open_draft(20, 35)
        before = deepcopy(d.auction)
        await sim.complete(sim.app.other_game)
        self.assertIs(sim.app.captain_draft, d)
        self.assertEqual(d.auction, before)
        d.stop()
        d.auction_task.cancel()
        await sim.restart()
        restored = sim.app.captain_draft
        self.assertIsNotNone(restored)
        self.addCleanup(restored.stop)
        self.addCleanup(restored.auction_task.cancel)
        self.assertEqual(restored.auction, before)
        self.assertIsNone(sim.app.other_game)


class ParallelCoins(unittest.IsolatedAsyncioTestCase):
    async def settle_both(self, order):
        fixture = settlement.TwoGameSettlement()
        fixture.setUpClass()
        fixture.addCleanup = self.addCleanup
        fixture.setUp()
        ns = fixture.ns
        ns["active_queue_type"] = "captains"
        fixture.first["blue"][0]["captain_price"] = 20
        fixture.second["red"][0]["captain_price"] = 34
        ns["save_match"].side_effect = lambda **kw: kw["result_message_id"]
        import sqlite3
        from test_ticketing import SQLiteConnection
        db = sqlite3.connect(":memory:", check_same_thread=False, factory=SQLiteConnection)
        self.addCleanup(db.close)
        auction.setup(lambda: nullcontext(db))
        import asyncio
        from unittest.mock import AsyncMock, Mock
        ns.update(asyncio=asyncio, prediction_service=Mock(refresh=AsyncMock()))
        for post in (111, 211):
            db.execute("INSERT INTO pcl_pools(guild,post,channel,deadline,number) VALUES (%s,%s,1,1,1)",
                       (fixture.ctx.guild.id, post))
            db.execute("INSERT INTO pcl_picks(post,player,side,stake) VALUES (%s,1,'blue',1),(%s,2,'red',1000)",
                       (post, post))

        def record(sql, args=()):
            if any(table in sql for table in ("pcl_captain_coins", "pcl_pools", "pcl_picks", "pcl_house_pools")):
                return db.execute(sql, args)
        fixture.conn.execute.side_effect = record
        with patch.object(auction, "enabled", return_value=True):
            for n in order:
                game = fixture.first if n == 1 else None
                self.assertTrue(await ns["apply_result"](fixture.ctx, "blue", other=game))
                self.assertTrue(ns["last_result_rollback"]["captain_coins"])
            self.assertFalse(await ns["apply_result"](fixture.ctx, "red", other=fixture.first))
        rows = db.execute("SELECT game,player,spent,earned FROM pcl_captain_coins "
                          "WHERE spent>0 ORDER BY game").fetchall()
        self.assertEqual(rows, [(111,100,20,8), (211,205,34,5)])
        self.assertEqual(db.execute("SELECT post,delta FROM pcl_picks ORDER BY post,player").fetchall(),
                         [(111, 2), (111, -2), (211, 2), (211, -2)])
        self.assertEqual(db.execute("SELECT count(*) FROM pcl_captain_coins").fetchone()[0],20)

    async def test_first_then_second(self):
        await self.settle_both([1,2])

    async def test_second_then_first(self):
        await self.settle_both([2,1])
