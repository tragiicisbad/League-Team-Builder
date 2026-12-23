import asyncio
import json
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock

import captain_auction as auction
import draft_recovery
import test_captains


class Auction(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.a = auction.begin()
        self.now = self.a["end"]-30

    def test_spending_accepts_legacy_and_new_totals(self):
        import sqlite3
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        auction.setup(lambda: db)
        for price in (20, 22, 30, 35, 40, 45):
            db.execute("INSERT INTO pcl_captain_coins VALUES (1, ?, 1, 5, ?)", (price, price))
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute("INSERT INTO pcl_captain_coins VALUES (1, 31, 1, 5, 31)")

    def test_rules(self):
        for n in (0, 20, 25, 28, 31, 32, 30.0, True, 100):
            with self.assertRaises(ValueError):
                auction.offer(self.a, 1, n, 50, self.now)
        auction.offer(self.a, 1, 30, 30, self.now)
        for uid, amount in [(1, 35), (2, 32), (2, 30), (2, 36)]:
            with self.assertRaises(ValueError):
                auction.offer(self.a, uid, amount, 50, self.now)
        self.assertEqual(auction.offer(self.a, 2, 35, 35, self.now), 1)

    def test_deadlines_and_history(self):
        for n in range(8):
            auction.offer(self.a, n, 30+n*5, 100, self.a["end"]-1)
        self.assertEqual(self.a["end"], self.now+60)
        self.assertEqual(len(self.a["bids"]), 4)
        with self.assertRaises(ValueError):
            auction.offer(self.a, 9, 40, 100, self.now+60)

    async def draft(self):
        self.fixture = test_captains.CaptainsTests()
        self.ns = self.fixture.draft_namespace()
        self.ns['is_admin_member'] = lambda user: user.id == 99
        d = await self.fixture.make_draft(self.ns, self.fixture.draft_channel())
        self.ns['captain_draft'] = d
        self.addCleanup(d.stop)
        d.auction = self.a
        d.message.jump_url = 'draft'
        d.refresh_controls()
        return d

    async def test_pair_and_staff_excuse(self):
        d = await self.draft()
        auction.offer(self.a, 9, 30, 30, self.now)
        self.a['end'] = time.time()-1
        await auction.close_at_deadline(d)
        self.assertEqual(d.captains, [9,8])
        await d.children[1].callback(self.fixture.interaction(99))
        self.assertEqual(d.captains, [9,7])
        await d.children[0].callback(self.fixture.interaction(99))
        self.assertEqual(d.captains, [0,1])
        self.assertIn(9, d.excused)

    async def test_equal_gap(self):
        d = await self.draft()
        auction.offer(self.a, 5, 30, 30, self.now)
        with patch.object(auction.random, 'choice', return_value=6) as choose:
            auction.pair(d)
            choose.assert_called_once_with([4,6])
        self.assertEqual(d.captains, [5,6])

    async def test_second_and_ninth_winners_face_the_end_of_the_lobby(self):
        # In both cases the forbidden opponent is only one point away.
        for winner, opponent, inside in ((8, 9, 7), (1, 0, 2)):
            with self.subTest(winner=winner):
                d = await self.draft()
                d.auction = auction.begin()
                d.roster[inside]["rating"] = d.roster[winner]["rating"] + (inside - winner)
                auction.offer(d.auction, inside, 30, 30, self.now)
                auction.offer(d.auction, winner, 35, 35, self.now)
                with patch.object(auction.time, "time", return_value=d.auction["end"]):
                    await auction.close_at_deadline(d)
                self.assertEqual(d.captains, [winner, opponent])
                self.assertEqual(d.teams, [[winner], [opponent]])
                self.assertNotIn("Closest eligible", (await d.embed()).description)

    async def test_fixed_opponent_excused_releases_bid_and_keeps_both_draftable(self):
        for winner, opponent, fallback in ((8, 9, [0, 1]), (1, 0, [2, 3])):
            with self.subTest(winner=winner):
                d = await self.draft()
                d.auction = auction.begin()
                auction.offer(d.auction, winner, 30, 30, self.now)
                with patch.object(auction.time, "time", return_value=d.auction["end"]):
                    await auction.close_at_deadline(d)
                await d.children[1].callback(self.fixture.interaction(99))
                self.assertEqual(d.excused, {winner, opponent})
                self.assertEqual(d.captains, fallback)
                self.assertTrue({winner, opponent}.issubset(d.remaining_players()))
                self.assertIn("released", (await d.embed()).description)
                saved = json.loads(json.dumps(draft_recovery.checkpoint(d, 123, False)))
                self.assertTrue(draft_recovery.restore(d, saved, 123, False, self.ns["ROLES"]))
                self.assertEqual(d.captains, fallback)

    async def test_tied_lobby_uses_saved_order_after_restart(self):
        d = await self.draft()
        for player in d.roster.values():
            player["rating"] = 1500
        d.eligibility_order = [4, 7, 6, 9, 2, 8, 1, 0, 5, 3]
        d.captains = [4, 7]
        d.teams = [[4], [7]]
        auction.offer(d.auction, 5, 30, 30, self.now)
        saved = json.loads(json.dumps(draft_recovery.checkpoint(d, 123, False)))
        d.eligibility_order = list(range(10))
        with patch.object(auction, "enabled", return_value=True):
            self.assertTrue(draft_recovery.restore(d, saved, 123, False, self.ns["ROLES"]))
        with patch.object(auction.random, "choice", side_effect=AssertionError("rerolled tie")):
            auction.pair(d)
        self.assertEqual(d.captains, [5, 3])

    async def test_other_winners_still_get_closest_rating(self):
        d = await self.draft()
        for winner in (0, 2, 3, 4, 5, 6, 7, 9):
            with self.subTest(winner=winner):
                d.auction = auction.begin()
                auction.offer(d.auction, winner, 30, 30, self.now)
                auction.pair(d)
                self.assertEqual(d.captains[0], winner)
                self.assertEqual(abs(d.captains[1] - winner), 1)

    async def test_empty_and_isolation(self):
        d = await self.draft()
        other = auction.begin()
        auction.offer(other, 8, 30, 30, self.now)
        d.auction["end"] = time.time()-1
        await auction.close_at_deadline(d)
        self.assertEqual(d.captains, [0,1])
        self.assertFalse(other['closed'])

    async def test_concurrent_clicks_and_outbid(self):
        d = await self.draft()
        dm = AsyncMock()
        d.channel.guild.get_member.return_value = SimpleNamespace(send=dm)
        click = d.children[0].callback
        with patch.object(auction, 'wallet', return_value=50):
            await asyncio.gather(*(click(self.fixture.interaction(uid)) for uid in (6,7)))
            self.assertEqual(len(self.a['bids']), 1)
            self.assertEqual(d.children[0].label, '+5 (35)')
            await d.children[0].callback(self.fixture.interaction(8))
            dm.assert_awaited_once()
            self.assertEqual(auction.leader(self.a), [8,35])
            wallet = self.fixture.interaction(8)
            await d.children[-1].callback(wallet)
            self.assertIn("15 available", wallet.followup.send.call_args.args[0])

    async def test_invalid_roster_and_cancellation(self):
        d = await self.draft()
        await d.children[0].callback(self.fixture.interaction(12))
        self.ns["captain_draft"] = None
        await d.children[0].callback(self.fixture.interaction(6))
        self.assertFalse(self.a["bids"])
        d.message.edit.assert_not_awaited()

    async def test_failed_edit(self):
        d = await self.draft()
        d.message.edit.side_effect = OSError()
        with patch.object(auction, 'wallet', return_value=50), self.assertLogs(level='ERROR'):
            await d.children[0].callback(self.fixture.interaction(4))
        self.assertEqual(auction.leader(d.auction), (None,0))
        self.assertEqual(d.children[0].label, 'Bid 30')

    async def test_restart(self):
        d = await self.draft()
        auction.offer(self.a, 9, 30, 30, self.now)
        data = json.loads(json.dumps(draft_recovery.checkpoint(d, 123, False)))
        d.auction = None
        with patch.object(auction, 'enabled', return_value=True):
            self.assertTrue(draft_recovery.restore(d, data, 123, False, self.ns['ROLES']))
            self.assertEqual(d.auction, self.a)
            data["auction"]["bids"] = [[9, 30], [8, 35]]
            self.assertTrue(draft_recovery.restore(d, data, 123, False, self.ns['ROLES']))
            data["auction"]["bids"] = [[9, 32]]
            self.assertFalse(auction.restore(d, data["auction"]))
            del data["auction"]["pricing"]
            self.assertTrue(auction.restore(d, data["auction"]))
            data["auction"]["bids"] = [[13,24]]
            self.assertFalse(draft_recovery.restore(d, data, 123, False, self.ns['ROLES']))

    async def test_opt_in(self):
        d = await self.draft()
        d.auction = None
        with patch.dict('os.environ', {'PCL_CAPTAIN_AUCTIONS':'0'}):
            d.open_auction()
            self.assertIsNone(d.auction)
        with patch.dict('os.environ', {'PCL_CAPTAIN_AUCTIONS':'1'}):
            self.ns["queue_test_mode"] = True
            d.open_auction()
            self.assertIsNone(d.auction)
            self.ns["queue_test_mode"] = False
            d.fallback_pair = True
            d.open_auction()
            self.assertTrue(auction.live(d))
            self.assertFalse(d.fallback_pair)
            self.assertIn("30+", auction.panel(d).description)

    def test_live_trial_requires_both_identifiers(self):
        with patch.dict("os.environ", {}, clear=True) as env:
            self.assertFalse(auction.enabled())
            env["RAILWAY_SERVICE_ID"] = auction.LIVE_SERVICE
            self.assertFalse(auction.enabled())
            env["RAILWAY_ENVIRONMENT_ID"] = "preview"
            self.assertFalse(auction.enabled())
            env["RAILWAY_ENVIRONMENT_ID"] = auction.LIVE_ENVIRONMENT
            self.assertTrue(auction.enabled())
            env["RAILWAY_SERVICE_ID"] = "different-service"
            self.assertFalse(auction.enabled())

    def test_live_trial_respects_explicit_off(self):
        live = dict(RAILWAY_SERVICE_ID=auction.LIVE_SERVICE,
                    RAILWAY_ENVIRONMENT_ID=auction.LIVE_ENVIRONMENT)
        with patch.dict("os.environ", live, clear=True) as env:
            for value in ("0", "", "false", "invalid"):
                env["PCL_CAPTAIN_AUCTIONS"] = value
                self.assertFalse(auction.enabled())
            env["PCL_CAPTAIN_AUCTIONS"] = "1"
            self.assertTrue(auction.enabled())
