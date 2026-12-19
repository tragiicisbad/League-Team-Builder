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
    return {uid: {"discord_id": uid, "primary_role":"Top", "secondary_role":"Mid", "third_role":"Fill",
                  "role_ratings":dict.fromkeys(("Top","Jungle","Mid","ADC","Support"),1500)} for uid in ids}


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
        discover_expired_checks repair_ready_check retirement remember_retirement retry_retirements ReadyControls check_current ready_check_embed close_check_post cancel_ready_check confirm_ready
        finish_ready_check start_ready_check website_queue_ready website_leave_queue
        monitor_ready_delivery persist_queue_loop
        queue_snapshot save_queue_snapshot flush_queue_snapshot promote_next_waitlisted_player
        refill_active_queue_from_waitlist interrupt_ready_check retire_interrupted
        QueueTeamsView website_join_queue prepare_queue_player place_queue_player add_to_queue_or_waitlist replace_missing_panel
    """.split())
    tree = ast.parse(Path("bot.py").read_text(encoding="utf8"))
    nodes = [node for node in tree.body if getattr(node, "name", None) in functions]
    for node in nodes:
        node.decorator_list = []
    nodes.append(next(node for node in tree.body if isinstance(node, ast.Assign)
                      and getattr(node.targets[0], "id", None) == "READY_CHECK_SECONDS"))
    return compile(ast.Module(body=nodes, type_ignores=[]), "bot.py", "exec")


BOT = bot_functions()


class Checks(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False, factory=SQLiteConnection)
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE bot_queue_state (id INTEGER PRIMARY KEY, payload TEXT)")
        recovery.setup_activity(self.db)
        self.clock = Mock(return_value=1000.)
        self.message = NS(id=50, edit=AsyncMock(), add_reaction=AsyncMock())
        self.message.author = NS(id=500)
        self.message.components = [NS(to_dict=lambda: self.message.edit.await_args.kwargs["view"].to_components()[0])]
        self.channel = NS(id=8, guild=NS(id=1), send=AsyncMock(return_value=self.message),
                          fetch_message=AsyncMock(return_value=self.message))
        self.ns = dict(globals(), signup_sync=NS(version=lambda: 1), blocked_signup=None, penalties=Mock(), player_queue=roster(ORDER), waitlist_queue=roster(WAIT),
                       ready_check=None, queue_locked=False, queue_test_mode=False,
                       active_queue_type="open", ready_retry=0, queue_message_id=44, queue_channel_id=8,
                       queue_expiration_timestamp=lambda: None, captain_draft=None, time=NS(time=self.clock),
                       queue_heading=lambda: "PCL", queue_color=lambda: 123,
                       MAX_QUEUE_SIZE=10, COLOR_WARNING=123, promotion_eligible=lambda *_: True,
                       bot=NS(get_channel=lambda _: self.channel, is_ready=lambda: True, user=NS(id=500)),
                       riot=NS(enabled=lambda: False), teams=NS(callback=AsyncMock()), start_captain_draft=AsyncMock(),
                       SimpleNamespace=NS, update_queue_message=AsyncMock(), touch_queue_activity=Mock(),
                       connect=lambda: nullcontext(self.db), queue_snapshot_restored=True, last_queue_snapshot=None,
                       queue_started_at=None, queue_last_activity_at=None, queue_expire_at=None,
                       last_blue_team=[], last_red_team=[], last_teams_message_id=None, last_teams_channel_id=None,
                       pending_results={}, test_voice_recalls={}, last_match_history_message_id=None, last_match_history_channel_id=None)
        exec(BOT, self.ns)

    async def start(self):
        await self.ns["start_ready_check"](self.channel)
        return self.ns["ready_check"]

    async def expire(self, check):
        self.clock.return_value = check["deadline"]
        check["event"].set()
        await check["task"]

    def click(self, uid):
        return NS(user=NS(id=uid), message=self.message, channel_id=8,
                  response=NS(defer=AsyncMock(), is_done=lambda: False), followup=NS(send=AsyncMock()))

    def assert_closed(self):
        payload = self.message.edit.await_args.kwargs["view"].to_components()
        self.assertEqual([(c["label"], c["style"], c["disabled"]) for c in pcl_ui.walk(payload)
                          if c["type"] == 2], [("READY", 3, True), ("DECLINE", 4, True)])

    async def test_failed_retirement_survives_snapshot_and_only_edits_old_generation(self):
        check = await self.start()
        for uid in ORDER[:-1]:
            await self.ns["confirm_ready"](check, uid)
        active_payload = self.message.edit.await_args.kwargs["view"].to_components()[0]
        self.message.components = [NS(to_dict=lambda: active_payload)]
        self.message.edit.side_effect = OSError("unavailable")
        await self.expire(check)
        self.assertEqual(tuple(self.ns["player_queue"]), ORDER[:-1] + WAIT[:1])
        row = self.db.execute("SELECT payload FROM bot_queue_state").fetchone()
        saved = json.loads(row[0])["retired_checks"]
        self.assertEqual([item["message"] for item in saved], [50])
        self.ns["bot"].pending_ready_edits = {50: saved[0]}
        replacement = NS(id=99, edit=AsyncMock())
        self.ns["ready_check"] = dict(check, message=replacement)
        await self.ns["retry_retirements"]()
        self.assertGreater(saved[0]["retry"], self.clock())
        self.message.edit.side_effect = None
        await self.ns["retry_retirements"](force=True)
        self.assert_closed()
        replacement.edit.assert_not_awaited()
        self.assertFalse(self.ns["bot"].pending_ready_edits)

    async def test_discover_only_old_expired_bot_checks(self):
        check = await self.start()
        self.clock.return_value = check["deadline"] + 5
        async def history(limit):
            for mid, author in ((50, 500), (49, 500), (48, 123)):
                yield NS(id=mid, author=NS(id=author), components=self.message.components)
        self.channel.history = history
        await self.ns["discover_expired_checks"](self.channel)
        self.assertEqual(list(self.ns["bot"].pending_ready_edits), [49])
        self.ns["cancel_ready_check"]()

    async def test_deleted_post_repair_preserves_deadline_and_progress(self):
        check = await self.start()
        deadline = check["deadline"]
        await self.ns["confirm_ready"](check, ORDER[0])
        self.channel.fetch_message.side_effect = missing(10008)
        replacement = NS(id=51, edit=AsyncMock())
        self.channel.send.return_value = replacement
        self.assertTrue(await self.ns["repair_ready_check"](check, self.channel))
        self.assertEqual(check["confirmed"], {ORDER[0]})
        self.assertTrue(check["uncertain"])
        self.assertEqual(check["deadline"], deadline)
        await self.ns["ReadyControls"]().ready.callback(self.click(ORDER[1]))
        self.assertEqual(check["confirmed"], {ORDER[0]})
        self.ns["cancel_ready_check"]()

    async def test_slow_checkpoint_does_not_block_acknowledgements(self):
        import threading
        check = await self.start()
        loop = asyncio.get_running_loop()
        entered, release = asyncio.Event(), threading.Event()

        def slow_connect():
            loop.call_soon_threadsafe(entered.set)
            release.wait(2)
            return nullcontext(self.db)

        self.ns["connect"] = slow_connect
        buttons = self.ns["ReadyControls"]()
        first = asyncio.create_task(buttons.ready.callback(self.click(ORDER[0])))
        await asyncio.wait_for(entered.wait(), 1)
        second = self.click(ORDER[1])
        pending = asyncio.create_task(buttons.ready.callback(second))
        await asyncio.sleep(0)
        try:
            second.response.defer.assert_awaited_once()
            self.assertFalse(first.done())
        finally:
            release.set()
            await asyncio.gather(first, pending)
            self.ns["cancel_ready_check"]()

    async def test_all_ready_buttons_and_repeat_finish_once(self):
        check = await self.start()
        controls = self.ns["ReadyControls"]()
        await asyncio.gather(*(controls.ready.callback(self.click(uid)) for uid in ORDER + ORDER))
        await check["task"]
        self.ns["teams"].callback.assert_awaited_once()
        self.assertEqual(check["confirmed"], set(ORDER))
        self.assert_closed()
        self.message.add_reaction.assert_not_awaited()

    async def test_button_received_before_timeout_counts_after_defer(self):
        check = await self.start()
        controls = self.ns["ReadyControls"]()
        for uid in ORDER[1:-1]:
            await controls.ready.callback(self.click(uid))
        i = self.click(ORDER[-1])
        release = asyncio.Event()

        async def slow(**kwargs):
            await release.wait()

        i.response.defer.side_effect = slow
        last = asyncio.create_task(controls.ready.callback(i))
        await asyncio.sleep(0)
        timeout = asyncio.create_task(self.expire(check))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        release.set()
        await asyncio.gather(last, timeout)
        self.assertEqual(tuple(self.ns["player_queue"]), ORDER[1:] + WAIT[:1])
        self.assert_closed()

    async def test_ack_failure_never_creates_a_miss(self):
        check = await self.start()
        i = self.click(ORDER[0])
        i.response.defer.side_effect = missing(10062)
        with self.assertRaises(discord.NotFound):
            await self.ns["ReadyControls"]().ready.callback(i)
        await self.expire(check)
        self.assertEqual(tuple(self.ns["player_queue"]), ORDER)
        self.ns["penalties"].enforce.assert_not_called()

    async def test_disabled_or_missing_buttons_exempt_entire_check(self):
        check = await self.start()
        self.message.components = []
        await self.expire(check)
        self.assertEqual(tuple(self.ns["player_queue"]), ORDER)
        self.ns["penalties"].enforce.assert_not_called()

    async def test_saved_confirmation_mismatch_aborts_recovery(self):
        check = await self.start()
        await self.ns["confirm_ready"](check, ORDER[0])
        check["confirmed"].clear()
        await self.expire(check)
        self.assertEqual(tuple(self.ns["player_queue"]), ORDER)
        self.ns["penalties"].enforce.assert_not_called()

    async def test_disconnect_preserves_clicks_until_exempt_expiry(self):
        check = await self.start()
        await self.ns["ReadyControls"]().ready.callback(self.click(ORDER[0]))
        await self.ns["interrupt_ready_check"]()
        self.assertIs(check, self.ns["ready_check"])
        self.assertEqual(check["confirmed"], {ORDER[0]})
        await self.expire(check)
        self.clock.return_value += 20
        await asyncio.sleep(0)
        self.assert_closed()
        self.assertEqual(tuple(self.ns["player_queue"]), ORDER)
        fresh = await self.start()
        self.assertNotEqual(fresh["id"], check["id"])
        self.assertFalse(fresh["confirmed"])
        self.ns["penalties"].enforce.assert_not_called()
        self.ns["cancel_ready_check"]()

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
        self.assertEqual(check["deadline"], self.clock.return_value + 180)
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
        self.assertEqual(fresh["deadline"], check["deadline"] + 180)
        self.assertNotEqual(check["id"], fresh["id"])
        self.message.add_reaction.assert_not_awaited()
        for event in ("on_raw_reaction_add", "on_raw_reaction_remove"):
            self.assertNotIn("async def " + event, Path("bot.py").read_text(encoding="utf8"))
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
                       queue_eligibility=lambda _: None, queue_profile=lambda p: p)
        self.ns["get_player"] = lambda uid: roster([uid])[uid]
        self.ns["bot"].get_guild = lambda uid: NS(get_member=lambda uid: member)
        self.ns["penalties"].restriction.return_value = "Private restriction"
        with self.assertRaises(web.HTTPForbidden):
            await self.ns["website_join_queue"](77)
        i = NS(message=NS(id=44), channel_id=8, user=member, response=NS(defer=AsyncMock()),
               followup=NS(send=AsyncMock()))
        controls = self.ns["QueueTeamsView"]()
        await controls.join.callback(i)
        self.assertEqual(i.followup.send.await_args.args[0], "Private restriction")
        self.channel.send.assert_not_awaited()
        self.assertNotIn(77, self.ns["waitlist_queue"])
        self.ns["penalties"].restriction.return_value = None
        await controls.join.callback(i)
        self.assertEqual(tuple(self.ns["waitlist_queue"]), WAIT + (77,))
        await controls.leave.callback(i)
        self.assertEqual(tuple(self.ns["waitlist_queue"]), WAIT)
        await self.ns["website_join_queue"](77)
        self.assertEqual(tuple(self.ns["waitlist_queue"]), WAIT + (77,))

    async def test_slow_signup_tick_is_not_a_gateway_outage(self):
        self.ns["waitlist_queue"].clear()
        check = await self.start()
        for uid in ORDER[:-1]:
            await self.ns["confirm_ready"](check, uid)
        self.ns["time"].monotonic = Mock(side_effect=[0, 12])
        self.ns["signup_sync"].tick = AsyncMock()
        self.ns["asyncio"] = NS(sleep=AsyncMock(side_effect=asyncio.CancelledError),
                                get_running_loop=asyncio.get_running_loop)
        with self.assertRaises(asyncio.CancelledError):
            await self.ns["persist_queue_loop"]()
        self.ns["asyncio"] = asyncio
        self.assertFalse(check["uncertain"])
        await self.expire(check)
        self.assertEqual(tuple(self.ns["player_queue"]), ORDER[:-1])
        self.assertEqual(self.ns["penalties"].enforce.call_args.args[3], ORDER[-1:])

    async def test_real_event_loop_stall_still_exempts_check(self):
        check = await self.start()
        self.ns["time"].monotonic = Mock(side_effect=[0, 12])
        self.ns["asyncio"] = NS(sleep=AsyncMock(side_effect=[None, asyncio.CancelledError]))
        with self.assertRaises(asyncio.CancelledError):
            await self.ns["monitor_ready_delivery"]()
        self.ns["asyncio"] = asyncio
        self.assertTrue(check["uncertain"])
        await self.expire(check)
        self.assertEqual(tuple(self.ns["player_queue"]), ORDER)
        self.ns["penalties"].enforce.assert_not_called()

    async def test_waitlist_join_during_eligibility_keeps_priority(self):
        check = await self.start()
        for uid in ORDER[:-1]:
            await self.ns["confirm_ready"](check, uid)
        original = asyncio.to_thread

        async def join_during_lookup(fn, *args, **kwargs):
            if fn.__name__ == "evaluate":
                self.ns["waitlist_queue"].update(roster([200]))
            return await original(fn, *args, **kwargs)

        from unittest.mock import patch
        with patch.object(asyncio, "to_thread", join_during_lookup):
            await self.expire(check)
        self.assertEqual(tuple(self.ns["player_queue"]), ORDER[:-1] + WAIT[:1])
        self.assertEqual(tuple(self.ns["waitlist_queue"]), WAIT[1:] + (200,))
        self.ns["penalties"].enforce.assert_called_once()

    async def test_join_during_reconciliation_stays_behind_waitlist(self):
        check = await self.start()
        for uid in ORDER[:-1]:
            await self.ns["confirm_ready"](check, uid)
        self.ns.update(awaiting_return=lambda *_: False, queue_eligibility=lambda _: None,
                       queue_profile=lambda p: p)
        self.ns["penalties"].restriction.return_value = None
        async def fetch(uid):
            if uid == 50:
                self.ns["add_to_queue_or_waitlist"](200, roster([200])[200])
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

    async def test_replaced_signup_panel_preserves_draft_and_expiry(self):
        saved = dict(panel=44, message=77, expires=1234, turn=6)
        self.ns.update(active_queue_type="captains", captain_draft=NS(saved=saved),
                       queue_creation_lock=asyncio.Lock(), panel_ranks=AsyncMock(return_value={}),
                       build_queue_embed=lambda _: discord.Embed(title="Queue"),
                       QueueTeamsView=lambda: None)
        await self.ns["replace_missing_panel"](self.channel, 44)
        state = json.loads(self.db.execute("SELECT payload FROM bot_queue_state").fetchone()[0])
        self.assertEqual(state["message_id"], self.message.id)
        self.assertEqual(state["draft"], dict(saved, panel=self.message.id))
        self.assertIsNone(state["ready"])
        await self.ns["replace_missing_panel"](self.channel, 44)
        self.channel.send.assert_awaited_once()

    async def test_passed_ready_timer_released_before_draft_publication(self):
        self.ns["active_queue_type"] = "captains"
        observed = []

        async def publish(channel, confirmed_ids):
            observed.append(self.ns["ready_check"])
            self.ns["captain_draft"] = NS(saved={"message": 91})
            self.ns["cancel_ready_check"]()
            await self.ns["start_ready_check"](channel)
            await self.ns["interrupt_ready_check"]()

        self.ns["start_captain_draft"].side_effect = publish
        check = await self.start()
        for uid in ORDER:
            await self.ns["confirm_ready"](check, uid)
        await check["task"]
        self.assertEqual(observed, [None])
        self.channel.send.assert_awaited_once()
        state = self.ns["queue_snapshot"]()
        self.assertIsNone(state["ready"])
        self.assertEqual(state["draft"], {"message": 91})
        self.assertEqual(tuple(self.ns["player_queue"]), ORDER)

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
        self.assertEqual(check["confirmed"], {2})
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
        self.message.edit.side_effect = missing(10008)
        self.assertIsNone(await self.start())
        self.assertEqual(tuple(self.ns["player_queue"]), ORDER)
        self.assertIsNone(await self.start())
        self.channel.send.assert_awaited_once()

    async def test_restart_exemption_is_idempotent(self):
        check = await self.start()
        data = recovery.checkpoint(check)
        self.ns["ready_check"] = None  # cold restart
        check["task"].cancel()
        for _ in range(2):
            await self.ns["retire_interrupted"](data)
        self.assertEqual(self.db.execute("SELECT count(*) FROM ticket_activity").fetchone(), (2,))
        self.assert_closed()
        self.ns["cancel_ready_check"]()

    async def test_cancel_during_publication(self):
        async def cancel(**kwargs):
            self.assertIsNone(self.ns["ready_check"]["deadline"])
            self.ns["cancel_ready_check"]()
            return self.message
        self.channel.send.side_effect = cancel
        self.assertIsNone(await self.start())
        self.assertEqual(tuple(self.ns["player_queue"]), ORDER)
