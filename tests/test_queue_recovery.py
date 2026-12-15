import pcl_ui
from contextlib import nullcontext
import ast
import asyncio
from datetime import datetime, timedelta
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import discord
import psycopg
import logging
import queue_recovery as recovery
from test_ticketing import SQLiteConnection, missing


ORDER = (91, 2, 38, 5, 6, 81, 11, 99, 45, 17)
WAIT = (101, 34, 12)


def roster(ids):
    return {uid: {"discord_id": uid} for uid in ids}


class Ordering(unittest.TestCase):
    def test_scenarios(self):
        for count, waiting in [(9, ()), (9, WAIT), (8, WAIT), (7, WAIT[:2]), (0, WAIT), (0, ())]:
            with self.subTest(count=count, waiting=waiting):
                result = recovery.recover(roster(ORDER), roster(waiting), set(ORDER[:count]), lambda *_: True)
                self.assertEqual(tuple(result.players), (ORDER[:count] + waiting)[:10])
                self.assertEqual(tuple(result.waiting), waiting[10-count:])
                self.assertEqual(result.removed, ORDER[count:])

    def test_ineligible_and_duplicates(self):
        result = recovery.recover(roster(ORDER), roster(ORDER + WAIT), ORDER[1:], lambda uid, _: uid != WAIT[0])
        self.assertEqual(tuple(result.players), ORDER[1:] + WAIT[1:2])
        self.assertEqual(tuple(result.waiting), WAIT[2:])

    def test_failed_replacement_evaluated_independently(self):
        initial = recovery.recover(roster(ORDER), roster(WAIT), ORDER[1:], lambda *_: True)
        retry = recovery.recover(initial.players, initial.waiting, set(initial.players) - {38}, lambda *_: True)
        self.assertNotIn(38, retry.players)
        self.assertEqual(tuple(retry.players)[-2:], WAIT[:2])


def bot_functions():
    functions = set("""
        ReadyControls check_current ready_check_embed close_check_post cancel_ready_check confirm_ready
        finish_ready_check start_ready_check website_queue_ready website_leave_queue
        queue_snapshot save_queue_snapshot promote_next_waitlisted_player
        refill_active_queue_from_waitlist interrupt_ready_check retire_interrupted
        on_raw_reaction_add on_raw_reaction_remove website_join_queue add_to_queue_or_waitlist
    """.split())
    tree = ast.parse(Path("bot.py").read_text(encoding="utf8"))
    nodes = [node for node in tree.body if getattr(node, "name", None) in functions]
    for node in nodes:
        node.decorator_list = []
    return compile(ast.Module(body=nodes, type_ignores=[]), "bot.py", "exec")


BOT = bot_functions()


class Checks(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", factory=SQLiteConnection)
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE bot_queue_state (id INTEGER PRIMARY KEY, payload TEXT)")
        recovery.setup_activity(self.db)
        self.clock = Mock(return_value=1000.)
        self.message = NS(id=50, edit=AsyncMock(), add_reaction=AsyncMock())
        async def users(limit):
            for uid in ():
                yield NS(id=uid)
        self.message.reactions = [NS(emoji="+", me=True, users=users)]
        self.channel = NS(id=8, guild=NS(id=1), send=AsyncMock(return_value=self.message),
                          fetch_message=AsyncMock(return_value=self.message))
        self.ns = dict(globals(), penalties=Mock(), player_queue=roster(ORDER), waitlist_queue=roster(WAIT),
                       ready_check=None, queue_locked=False, queue_test_mode=False,
                       active_queue_type="open", ready_retry=0, queue_message_id=44, queue_channel_id=8,
                       queue_expiration_timestamp=lambda: None, captain_draft=None, time=NS(time=self.clock),
                       queue_heading=lambda: "PCL", queue_color=lambda: 123, READY_CHECK_SECONDS=300,
                       MAX_QUEUE_SIZE=10, JOIN_EMOJI="+", COLOR_WARNING=123, promotion_eligible=lambda *_: True,
                       bot=NS(get_channel=lambda _: self.channel, is_ready=lambda: True, user=NS(id=500)),
                       riot=NS(enabled=lambda: False), teams=NS(callback=AsyncMock()), start_captain_draft=AsyncMock(),
                       SimpleNamespace=NS, update_queue_message=AsyncMock(), touch_queue_activity=Mock(),
                       connect=lambda: nullcontext(self.db), queue_snapshot_restored=True, last_queue_snapshot=None,
                       queue_started_at=None, queue_last_activity_at=None, queue_expire_at=None,
                       last_blue_team=[], last_red_team=[], last_teams_message_id=None, last_teams_channel_id=None)
        exec(BOT, self.ns)

    async def start(self):
        await self.ns["start_ready_check"](self.channel)
        return self.ns["ready_check"]

    async def expire(self, check):
        self.clock.return_value = check["deadline"]
        check["event"].set()
        await check["task"]

    async def test_nested_ready_and_decline_current_message_only(self):
        check = await self.start()
        payload = self.message.edit.await_args.kwargs["view"].to_components()
        actions = [item["custom_id"] for item in pcl_ui.walk(payload) if "custom_id" in item]
        self.assertEqual(actions, ["pcl:ready:confirm", "pcl:ready:decline"])
        controls = self.ns["ReadyControls"]()
        i = NS(user=NS(id=91), message=NS(id=49), channel_id=8,
               response=NS(defer=AsyncMock()), followup=NS(send=AsyncMock()))
        await controls.respond(i, True)
        self.assertFalse(check["confirmed"])
        i.message = self.message
        await controls.respond(i, True)
        self.assertEqual(check["confirmed"], {91})
        await controls.respond(i, False)
        self.assertNotIn(91, self.ns["player_queue"])
        self.assertIn(WAIT[0], self.ns["player_queue"])
        self.assertIsNone(self.ns["ready_check"])
        self.assertEqual(i.response.defer.await_count, 3)

    async def test_timeout_recovery_persisted_before_new_signup_and_reconfirmation(self):
        check = await self.start()
        for uid in reversed(ORDER[1:]):
            await self.ns["confirm_ready"](check, uid)
        await self.expire(check)
        expected = ORDER[1:] + WAIT[:1]
        self.assertEqual(tuple(self.ns["player_queue"]), expected)
        state = json.loads(self.db.execute("SELECT payload FROM bot_queue_state").fetchone()[0])
        self.assertEqual(tuple(map(int, state["players"])), expected)
        self.assertEqual(tuple(map(int, state["waitlist"])), WAIT[1:])
        self.assertIsNone(state["ready"])
        self.assertIn("Incomplete", str(self.message.edit.await_args.kwargs["view"].to_components()))
        self.channel.send.return_value = NS(id=51, edit=AsyncMock(), add_reaction=AsyncMock())
        fresh = await self.start()
        self.assertEqual(fresh["deadline"], 1600)
        self.assertNotEqual(check["id"], fresh["id"])
        await self.ns["on_raw_reaction_add"](NS(message_id=50, user_id=2, emoji="old"))
        self.assertFalse(await self.ns["confirm_ready"](check, 2))
        from aiohttp import web
        with self.assertRaises(web.HTTPConflict):
            await self.ns["website_queue_ready"](2, check["id"])
        self.assertFalse(fresh["confirmed"])
        self.ns["cancel_ready_check"]()

    async def test_web_and_discord_entry_share_cooldown_gate(self):
        from aiohttp import web
        member = NS(id=77, send=AsyncMock())
        self.ns.update(awaiting_return=lambda *_: False,
                       queue_eligibility=lambda _: None, apply_high_rating_fill_rule=lambda p: p)
        self.ns["get_player"] = lambda uid: {"discord_id": uid}
        self.ns["bot"].get_guild = lambda uid: NS(get_member=lambda uid: member)
        self.ns["penalties"].restriction.return_value = "Private restriction"
        self.message.remove_reaction = AsyncMock()
        with self.assertRaises(web.HTTPForbidden):
            await self.ns["website_join_queue"](77)
        await self.ns["on_raw_reaction_add"](NS(message_id=44, guild_id=1, channel_id=8, user_id=77, emoji="+"))
        member.send.assert_awaited_once_with("Private restriction")
        self.channel.send.assert_not_awaited()
        self.assertNotIn(77, self.ns["waitlist_queue"])
        self.ns["penalties"].restriction.return_value = None
        await self.ns["website_join_queue"](77)
        self.assertEqual(tuple(self.ns["waitlist_queue"]), WAIT + (77,))

    async def test_join_during_reconciliation_stays_behind_waitlist(self):
        check = await self.start()
        check["confirmed"].update(ORDER[:-1])
        self.ns.update(awaiting_return=lambda *_: False, queue_eligibility=lambda _: None,
                       apply_high_rating_fill_rule=lambda p: p)
        self.ns["penalties"].restriction.return_value = None
        async def fetch(uid):
            if uid == 50:
                self.ns["add_to_queue_or_waitlist"](200, {"discord_id": 200})
            return self.message
        self.channel.fetch_message.side_effect = fetch
        await self.expire(check)
        self.assertEqual(tuple(self.ns["player_queue"]), ORDER[:-1] + WAIT[:1])
        self.assertEqual(tuple(self.ns["waitlist_queue"]), WAIT[1:] + (200,))

    async def test_unsupported_test_queue_and_superseded_timeout(self):
        self.ns["queue_test_mode"] = True
        self.assertIsNone(await self.start())
        self.ns["queue_test_mode"] = False
        old = await self.start()
        self.ns["cancel_ready_check"]()
        new = await self.start()
        await self.ns["finish_ready_check"](old, self.channel)
        self.assertIs(self.ns["ready_check"], new)
        self.assertFalse(new["confirmed"])
        self.ns["cancel_ready_check"]()

    async def test_all_ten_including_captains(self):
        for mode in ("open", "emerald", "diamond", "mayram", "captains"):
            self.ns["active_queue_type"] = mode
            check = await self.start()
            for uid in ORDER:
                await self.ns["website_queue_ready"](uid, check["id"])
            await check["task"]
        self.assertEqual(self.ns["teams"].callback.await_count, 4)
        self.ns["start_captain_draft"].assert_awaited_once_with(self.channel, confirmed_ids=set(ORDER))

    async def test_duplicate_and_late_confirmation(self):
        check = await self.start()
        for _ in range(2):
            await self.ns["confirm_ready"](check, 2)
        self.clock.return_value = check["deadline"]
        self.assertFalse(await self.ns["confirm_ready"](check, 5))
        self.assertFalse(await self.ns["confirm_ready"](check, 2, False))
        await self.expire(check)
        self.assertEqual(tuple(self.ns["player_queue"]), (2,) + WAIT)

    async def test_voluntary_leave_cancels_without_removing_others(self):
        check = await self.start()
        await self.ns["website_leave_queue"](38)
        self.assertIsNone(self.ns["ready_check"])
        self.assertEqual(tuple(self.ns["player_queue"]), tuple(x for x in ORDER if x != 38) + WAIT[:1])
        self.assertFalse(await self.ns["confirm_ready"](check, 2))

    async def test_stale_timeout_cannot_modify_replacement(self):
        check = await self.start()
        async def reset(_):
            self.ns["cancel_ready_check"]()
            self.ns["player_queue"] = roster(reversed(ORDER))
            return self.message
        self.channel.fetch_message.side_effect = reset
        await self.expire(check)
        self.assertEqual(tuple(self.ns["player_queue"]), ORDER[::-1])
        self.assertEqual(tuple(self.ns["waitlist_queue"]), WAIT)

    async def test_expired_queue(self):
        check = await self.start()
        self.ns["queue_expiration_timestamp"] = lambda: datetime.now() - timedelta(seconds=1)
        await self.expire(check)
        self.assertIsNone(self.ns["ready_check"])
        self.assertEqual(tuple(self.ns["player_queue"]), ORDER)

    async def test_deleted_post_and_interrupted_database(self):
        for failure in (missing(10008), psycopg.OperationalError("fixture outage")):
            self.channel.fetch_message.side_effect = None
            self.ns["ready_retry"] = 0
            check = await self.start()
            if isinstance(failure, discord.HTTPException):
                self.channel.fetch_message.side_effect = failure
            else:
                self.channel.fetch_message.side_effect = None
                self.ns["connect"] = Mock(side_effect=failure)
            await self.expire(check)
            self.assertEqual(tuple(self.ns["player_queue"]), ORDER)
            self.assertIsNone(self.ns["ready_check"])

    async def test_publication_failure_and_retry(self):
        self.message.add_reaction.side_effect = missing(10008)
        self.assertIsNone(await self.start())
        self.assertEqual(tuple(self.ns["player_queue"]), ORDER)
        self.assertIsNone(await self.start())
        self.channel.send.assert_awaited_once()

    async def test_restart_exemption_is_idempotent(self):
        check = await self.start()
        data = recovery.checkpoint(check)
        for _ in range(2):
            await self.ns["retire_interrupted"](data)
        self.assertEqual(self.db.execute("SELECT count(*) FROM ticket_activity").fetchone(), (2,))
        self.ns["cancel_ready_check"]()

    async def test_cancel_during_publication(self):
        async def cancel(_):
            self.assertIsNone(self.ns["ready_check"]["deadline"])
            self.ns["cancel_ready_check"]()
        self.message.add_reaction.side_effect = cancel
        self.assertIsNone(await self.start())
        self.assertEqual(tuple(self.ns["player_queue"]), ORDER)
