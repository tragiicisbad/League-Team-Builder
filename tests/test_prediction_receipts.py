"""Exercise real prediction holds, private Discord responses and recovery without a live bot."""
import asyncio
from contextlib import nullcontext
from datetime import datetime, timezone
import json
import sqlite3
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import captain_auction
import captain_standings
import coin_pools as pools
import coin_predictions as predictions
import interactive_board
from test_ticketing import SQLiteConnection


def click(uid, panel=101, guild=10):
    return SimpleNamespace(guild_id=guild, message=SimpleNamespace(id=panel),
                           user=SimpleNamespace(id=uid, bot=False),
                           response=AsyncMock(), followup=AsyncMock())


def fields(card):
    return {field.name: field.value for field in card.fields}


class PredictionReceipts(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", factory=SQLiteConnection, check_same_thread=False)
        self.addCleanup(self.db.close)
        self.db.create_function("pg_advisory_xact_lock", 1, lambda key: 1)
        self.db.execute("CREATE TABLE pcl_captain_coins(guild BIGINT, player BIGINT, earned BIGINT, spent BIGINT)")
        pools.setup(self.db)
        for uid in (1, 2, 3):
            self.db.execute("INSERT INTO pcl_captain_coins VALUES (10,%s,1000,0)", (uid,))
        self.db.execute("INSERT INTO pcl_captain_coins VALUES (20,1,9000,0)")
        self.enterContext(patch.object(predictions, "connect", return_value=nullcontext(self.db)))
        self.games = dict(locked=True, teams_message=11, red=[dict(discord_id=1)],
                          blue=[dict(discord_id=2)], other_game=dict(
                              locked=True, teams_message=12, blue=[dict(discord_id=3)]))
        self.bot = Mock()
        self.edit = AsyncMock()
        self.bot.get_partial_messageable.return_value.get_partial_message.return_value.edit = self.edit
        self.svc = self.service()

    def service(self):
        svc = predictions.Service(self.bot, asyncio.Lock(), lambda: self.games,
                                  lambda: (10, None, {1, 2, 3}), lambda uid: False)
        svc.scope_id = 10
        self.addAsyncCleanup(self.stop, svc)
        return svc

    async def stop(self, svc):
        tasks = list(svc.timers.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def open(self, post=11, number=42, finalized=None):
        channel = SimpleNamespace(id=99, send=AsyncMock(return_value=SimpleNamespace(id=post+90)))
        msg = SimpleNamespace(channel=channel, id=post, created_at=datetime.now(timezone.utc))
        await self.svc.open(SimpleNamespace(id=10), msg, number, finalized=finalized)
        await asyncio.sleep(0)
        return channel

    async def submit(self, uid, side, stake, post=11, preview=False):
        i = click(uid, post+90)
        await self.svc.submit(i, post, side, stake, preview)
        await asyncio.sleep(0)
        i.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        self.assertTrue(i.followup.send.await_args.kwargs["ephemeral"])
        return i.followup.send.await_args

    async def receipt(self, uid, panel=101, guild=10):
        i = click(uid, panel, guild)
        await self.svc.controls(closed=True).children[-1].callback(i)
        i.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        response = i.followup.send.await_args.kwargs
        self.assertTrue(response["ephemeral"])
        return response["embed"]

    def lock(self, post=11):
        self.db.execute("UPDATE pcl_pools SET deadline=1 WHERE post=%s", (post,))
        self.assertTrue(pools.finish(self.db, 10, post, "locked"))

    async def test_house_preview_switches_to_matched_at_lock(self):
        await self.open()
        quote = await self.submit(1, "red", 1000, preview=True)
        card = quote.kwargs["embed"]
        self.assertIn("If no one picks Blue", card.description)
        self.assertIn("up to **500 coins**", card.description)
        self.assertIn("refunded when betting closes", card.description)
        self.assertIn("50% profit, rounded down", card.description)
        self.assertIn("You lose only what you risked", card.description)
        self.assertIn("If someone picks Blue before betting closes", card.footer.text)
        self.assertIn("could lose all 1,000 coins", card.footer.text)
        self.assertEqual(fields(card), {"Win": "+250 net", "Loss": "−500 net", "Refund": "500"})
        self.assertEqual(pools.get(self.db, 11), [])
        await quote.kwargs["view"].children[0].callback(click(1))
        await asyncio.sleep(0)
        self.assertIn("1,000 coins held", (await self.receipt(1)).description)
        quote = await self.submit(2, "blue", 1, preview=True)
        self.assertIn("Only matched coins", quote.kwargs["embed"].description)
        self.assertNotIn("50%", quote.kwargs["embed"].description)
        self.assertEqual(fields(quote.kwargs["embed"]), {"Win": "+2 net", "Loss": "−1 net", "Refund": "0"})
        await self.submit(2, "blue", 1)
        self.lock()
        locked = await self.receipt(1)
        self.assertEqual(fields(locked), {"Stake": "1,000", "Matched": "2", "Refund": "998"})
        self.assertIn("2 held", locked.footer.text)
        pools.finish(self.db, 10, 11, "blue", 51)
        red, blue = await self.receipt(1), await self.receipt(2)
        self.assertEqual(fields(red)["Total back"], "998")
        self.assertIn("includes your refund", red.footer.text)
        self.assertEqual(fields(blue)["Total back"], "3")
        self.assertNotIn("includes your refund", blue.footer.text)
        self.assertEqual(fields(red)["Net change"], "**-2**")
        self.assertEqual(fields(blue)["Net change"], "**+2**")
        self.assertIn("1,002 PCL Coins", blue.footer.text)
        self.assertNotIn("Balance", json.dumps(self.edit.await_args.kwargs["embed"].to_dict()))

    async def test_house_win_zero_profit_is_distinct_from_reversal(self):
        await self.open()
        quote = await self.submit(1, "red", 1, preview=True)
        self.assertIn("no profit", quote.kwargs["embed"].description)
        self.assertEqual(fields(quote.kwargs["embed"]), {"Win": "0 net", "Loss": "−1 net", "Refund": "0"})
        await self.submit(1, "red", 1)
        await self.submit(3, "red", 900)
        self.lock()
        self.assertEqual(fields(await self.receipt(3))["At risk"], "500")
        self.assertTrue(pools.finish(self.db, 10, 11, "red", 51))
        self.assertFalse(pools.finish(self.db, 10, 11, "red", 51))
        won = await self.receipt(1)
        self.assertIn("Won", won.description)
        self.assertIn("rounds down", won.description)
        large = await self.receipt(3)
        self.assertEqual(fields(large)["Refund"], "400")
        self.assertEqual(fields(large)["Total back"], "1,150")
        self.assertEqual(fields(large)["Net change"], "**+250**")
        self.assertEqual(pools.reverse(self.db, 10, 51), 11)
        self.assertIn("Voided", (await self.receipt(1)).description)
        self.assertEqual(fields(await self.receipt(3))["Refund"], "900")
        self.assertEqual(pools.available(self.db, 10, 3), 1000)

    async def test_opposing_pick_can_put_full_pick_at_risk(self):
        await self.open()
        quote = await self.submit(1, "red", 1000, preview=True)
        self.assertIn("could lose all 1,000 coins", quote.kwargs["embed"].footer.text)
        await self.submit(1, "red", 1000)
        await self.submit(2, "blue", 500)
        self.lock()
        locked = await self.receipt(1)
        self.assertEqual(fields(locked), {"Stake": "1,000", "Matched": "1,000", "Refund": "0"})
        self.assertNotIn("No Blue picks", locked.description)
        pools.finish(self.db, 10, 11, "blue", 51)
        self.assertEqual(fields(await self.receipt(1))["Net change"], "**-1,000**")
        self.assertEqual(pools.available(self.db, 10, 1), 0)

    async def test_house_quotes_match_settlement_above_at_and_below_cap(self):
        examples = [(1, 1, 0), (2, 2, 1), (3, 3, 1), (499, 499, 249),
                    (500, 500, 250), (501, 500, 250), (1000, 500, 250)]
        for number, (stake, risk, profit) in enumerate(examples, 1):
            for won in (False, True):
                with self.subTest(stake=stake, won=won):
                    post = 20 + 2 * number + won
                    self.games["teams_message"] = post
                    await self.open(post, number)
                    quote = await self.submit(2, "blue", stake, post, preview=True)
                    card = quote.kwargs["embed"]
                    delta = profit if won else -risk
                    self.assertIn("If no one picks Red", card.description)
                    self.assertIn("If someone picks Red", card.footer.text)
                    self.assertEqual(fields(card), {
                        "Win": f"+{profit} net" if profit else "0 net",
                        "Loss": f"−{risk} net", "Refund": str(stake - risk)})
                    await self.submit(2, "blue", stake, post)
                    self.assertEqual(pools.balances(self.db, 10, 2)[2], (1000, stake))
                    self.lock(post)
                    self.assertEqual(pools.balances(self.db, 10, 2)[2], (1000, risk))
                    locked = await self.receipt(2, post+90)
                    self.assertIn("No Red picks", locked.description)
                    self.assertIn(f"earns {profit} coin", locked.description)
                    self.assertEqual(fields(locked)["At risk"], str(risk))
                    pools.finish(self.db, 10, post, "blue" if won else "red", post)
                    receipt = await self.receipt(2, post+90)
                    self.assertEqual(fields(receipt)["Total back"], f"{stake+delta:,}")
                    self.assertEqual(fields(receipt)["Refund"], str(stake-risk))
                    self.assertEqual(pools.balances(self.db, 10, 2)[2], (1000+delta, 0))
                    self.assertEqual(pools.reverse(self.db, 10, post), post)

    async def test_public_wording_follows_game_state(self):
        picks = [(1, "red", 1000), (3, "red", 501)]
        for current in ([], picks):
            card = predictions.panel(42, 100, "open", current, house=True)
            self.assertIn("If no one picks the other team", card.description)
            self.assertIn("could lose your full pick", card.footer.text)
            self.assertNotIn("3×", card.footer.text)
        self.assertIn("1,000 at risk", card.fields[1].value)
        self.assertIn("501 refund", card.fields[1].value)
        for state in ("locked", "red", "blue", "void"):
            card = predictions.panel(42, 100, state, picks, house=True)
            self.assertNotIn("could lose", card.footer.text or "")
            self.assertNotIn("3×", card.footer.text or "")
            if state == "void":
                self.assertIn("1,501 returned", card.fields[1].value)
                self.assertNotIn("at risk", str(card.to_dict()))
        both = predictions.panel(42, 100, "open", picks + [(2, "blue", 1)], house=True)
        self.assertNotIn("50%", both.description)
        self.assertIn("3×", both.footer.text)

    async def test_parallel_games_restart_rematch_and_all_in(self):
        self.games["red"][0]["captain_price"] = 30
        await self.open()
        finalized = time.time() - 60
        await self.open(12, 43, finalized=finalized)
        deadline = self.db.execute("SELECT deadline FROM pcl_pools WHERE post=12").fetchone()[0]
        self.assertAlmostEqual(deadline, finalized + 120)
        await self.submit(1, "blue", 100, post=12)
        await self.stop(self.svc)
        self.svc = self.service()
        await self.svc.recover(10)
        self.assertEqual(self.svc.posts, {101: 11, 102: 12})
        choose = click(1)
        await self.svc.controls().children[1].callback(choose)
        self.assertTrue(choose.response.send_message.await_args.kwargs["ephemeral"])
        preview = click(1)
        await choose.response.send_message.await_args.kwargs["view"].children[1].callback(preview)
        quote = preview.followup.send.await_args.kwargs
        self.assertIn("870 PCL Coins", quote["embed"].description)
        await quote["view"].children[0].callback(click(1))
        await asyncio.sleep(0)
        self.assertIn("970 held", (await self.receipt(1)).footer.text)
        with patch.object(captain_auction, "enabled", return_value=True):
            self.assertEqual(pools.public(self.db, 10)[1], 1000)
        pools.finish(self.db, 10, 12, "red", 52)
        self.assertEqual(pools.balances(self.db, 10)[1], (900, 870))
        self.assertIn("Game #43", (await self.receipt(1, 102)).title)
        self.svc.cancel(11)
        await asyncio.sleep(0)
        self.assertEqual(pools.balances(self.db, 10)[1], (900, 0))
        self.assertIn("Voided", (await self.receipt(1)).description)
        self.assertNotIn(101, self.svc.posts)

    async def check_settlement_order(self, order):
        await self.open()
        await self.open(12, 43)
        await self.submit(1, "red", 800)
        await self.submit(1, "red", 200, post=12)
        await self.submit(3, "blue", 100, post=12)
        self.lock()
        self.lock(12)
        self.enterContext(patch.object(captain_auction, "enabled", return_value=True))
        self.enterContext(patch("database.membership_guild_id", return_value=10))
        self.enterContext(patch("database.connect", return_value=nullcontext(self.db)))
        self.enterContext(patch.object(captain_standings, "current", return_value={
            1: SimpleNamespace(stats=dict)}))
        self.enterContext(patch.object(interactive_board, "connect", return_value=nullcontext(self.db)))
        self.enterContext(patch.object(interactive_board, "_read_rows", return_value=[
            interactive_board.Entry(1, "Example", 1000, 2, 1)]))
        total, held = 1000, 700
        for post in (None, *order):
            if post:
                winner, net, release = {11: ("red", 250, 500), 12: ("blue", -200, 200)}[post]
                self.assertTrue(pools.finish(self.db, 10, post, winner, post + 40))
                total += net
                held -= release
            for panel in (101, 102):
                card = await self.receipt(1, panel)
                self.assertIn(f"Balance {total:,} PCL Coins · {held:,} held", card.footer.text)
            self.assertEqual(captain_standings.profile(1)["coins"], total)
            board = interactive_board.read_rows((10,), interactive_board.Filters(minimum=1))
            self.assertEqual(board[0].coins, total)
        self.assertEqual(pools.available(self.db, 10, 1), 1050)

    async def test_wallet_parity_house_then_matched(self):
        await self.check_settlement_order((11, 12))

    async def test_wallet_parity_matched_then_house(self):
        await self.check_settlement_order((12, 11))

    async def test_confirmation_rechecks_roster_and_draft(self):
        await self.open()
        quote = await self.submit(1, "red", 40, preview=True)
        confirm = quote.kwargs["view"].children[0]
        self.svc.drafting = lambda uid: True
        i = click(1)
        await confirm.callback(i)
        self.assertIn("captain draft", i.followup.send.await_args.args[0])
        self.svc.drafting = lambda uid: False
        self.games["red"], self.games["blue"] = self.games["blue"], self.games["red"]
        i = click(1)
        await confirm.callback(i)
        self.assertIn("own team", i.followup.send.await_args.args[0])
        self.assertEqual(pools.get(self.db, 11), [])

    async def test_rejections_and_expired_confirmation(self):
        await self.open()
        for uid, side, amount, reason in ((1, "blue", 10, "own team"), (1, "red", 0, "at least"),
                                          (4, "red", 1, "verified"), (1, "red", 1001, "Available")):
            self.assertIn(reason, (await self.submit(uid, side, amount)).args[0])
        await self.submit(2, "blue", 10)
        self.assertIn("already", (await self.submit(2, "blue", 10)).args[0])
        quote = await self.submit(1, "red", 50, preview=True)
        self.lock()
        i = click(1)
        await quote.kwargs["view"].children[0].callback(i)
        self.assertIn("closed", i.followup.send.await_args.args[0])
        self.assertEqual(pools.get(self.db, 11), [(2, "blue", 10)])
        self.assertIn("No pick", (await self.receipt(1)).description)
        self.assertIn("No pick", (await self.receipt(2, guild=20)).description)
        self.assertIn("9,000 PCL Coins", (await self.receipt(1, guild=20)).footer.text)
        self.assertFalse((await self.open(12, finalized=time.time()-121)).send.called)

    async def test_old_one_sided_pools_still_refund(self):
        await self.open()
        self.db.execute("DELETE FROM pcl_house_pools WHERE post=11")
        await self.submit(1, "red", 450)
        panel = predictions.panel(42, 100, "open", pools.get(self.db, 11))
        self.assertIn("full refund", panel.footer.text)
        self.assertNotIn("50%", panel.description)
        pools.finish(self.db, 10, 11, "red", 51)
        card = await self.receipt(1)
        self.assertIn("No match", card.description)
        self.assertEqual(fields(card)["Refund"], "450")
        self.assertEqual(fields(card)["Net change"], "**0**")
