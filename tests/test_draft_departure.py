"""Exercise the real queue functions and the dashboard transaction without a gateway."""
import ast
import asyncio
from contextlib import contextmanager
import json
import random
from pathlib import Path
import time
from types import ModuleType, SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock

from aiohttp import web

import draft_departure as dep
from staff_dashboard_views import Denied
import test_queue_recovery as queues


def additional_functions():
    wanted = {"CaptainDraftView", "restore_queue_snapshot", "in_active_game",
              "refresh_membership_boards", "generate_teams"}
    definitions = [node for node in ast.parse(Path("bot.py").read_text(encoding="utf8")).body
                   if getattr(node, "name", "") in wanted]
    return compile(ast.Module(body=definitions, type_ignores=[]), "bot.py", "exec")


EXTRA = additional_functions()
ORDER, WAIT = queues.ORDER, queues.WAIT


class Departures(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        q = queues.Checks()
        q.setUp()
        self.addCleanup(q.doCleanups)
        self.db, self.channel = q.db, q.channel
        self.db.execute("""CREATE TABLE pcl_staff_actions (
            ref INTEGER PRIMARY KEY, guild INTEGER, actor INTEGER, module TEXT, action TEXT, target TEXT,
            outcome TEXT DEFAULT 'pending', resulting TEXT)""")

        @contextmanager
        def connection():
            try:
                yield self.db
                self.db.commit()
            except BaseException:
                self.db.rollback()
                raise

        a = self.a = ModuleType("fixture")
        a.__dict__.update(q.ns)
        a.random = random
        exec(queues.BOT, a.__dict__)
        exec(EXTRA, a.__dict__)
        a.time = time
        a.connect = connection
        a.game_number = 17
        a.active_queue_type = "captains"
        a.queue_commands = NS(in_game=lambda *_: False)
        a.result_lock, a.team_generation_lock = asyncio.Lock(), asyncio.Lock()
        a.restart_queue_expire_task = Mock()
        a.bot.queue_write_lock = asyncio.Lock()
        a.penalties.policy.return_value.enabled = False
        a.other_game = None
        a.committed_match = a.pending_team_post = None
        a.bot.queue_owner = True
        self.page = NS(app=a, actor=800, guild=self.channel.guild, service=NS(authorize=AsyncMock()))
        self.i = NS(id=7701, user=NS(id=self.page.actor))
        self.d = d = a.CaptainDraftView(self.channel)
        self.addCleanup(d.stop)
        a.captain_draft = d
        d.message = NS(id=901, edit=AsyncMock())
        d.captains = list(ORDER[:2])
        d.priority_captain = d.first_pick_captain = ORDER[0]
        d.teams = [[ORDER[0], ORDER[2]], [ORDER[1], ORDER[3], ORDER[4]]]
        d.started, d.turn = True, 3
        d.order = [0, 1, 1, 0, 0, 1, 1, 0]
        d.auction = dict(closed=True, bids=[[ORDER[3], 30], [ORDER[0], 35]])
        d.auction_task = Mock()
        d.editors = {0: Mock()}
        await d.checkpoint()
        self.old = a.last_queue_snapshot
        self.expected = dep.token(a)
        self.addAsyncCleanup(self.close)

    async def close(self):
        if self.a.ready_check:
            self.a.cancel_ready_check()
        await asyncio.sleep(0)

    def reserve(self, uid, ref=None):
        self.db.execute("""INSERT INTO pcl_staff_actions(ref,guild,actor,module,action,target)
                         VALUES(%s,1,800,'Queue','departure',%s)""",
                        (ref or self.i.id, str(uid)))
        self.db.commit()

    def state(self):
        return json.loads(self.db.execute("SELECT payload FROM bot_queue_state").fetchone()[0])

    async def mark(self, uid):
        self.reserve(uid)
        return await dep.mark(self.page, self.i, dep.token(self.a), uid)

    async def test_captain_reset_then_unanimous_fresh_check_starts_from_scratch(self):
        a, d = self.a, self.d
        a.update_queue_message.side_effect = self.restart_check
        result = await self.mark(ORDER[0])
        self.assertIn("bids reset", result)
        self.assertIsNone(a.captain_draft)
        d.auction_task.cancel.assert_called_once()
        d.editors[0].stop.assert_called_once()
        self.assertTrue(d.is_finished())
        self.assertFalse(d.auction_current())
        self.assertNotIn(str(ORDER[0]), dep.notice(17))
        self.assertIsNone(self.state()["draft"])
        self.assertEqual(tuple(a.player_queue), ORDER[1:] + WAIT[:1])
        self.assertEqual(tuple(a.waitlist_queue), WAIT[1:])
        self.assertFalse(any("captain_price" in p or "draft_captain" in p for p in a.player_queue.values()))
        self.assertEqual(self.db.execute("SELECT outcome FROM pcl_staff_actions").fetchone()[0], "success")
        await d.on_timeout()
        self.assertEqual(len(a.player_queue), 10)
        check = a.ready_check
        self.assertFalse(check["confirmed"])
        for uid in ORDER[1:]:
            await a.confirm_ready(check, uid)
        a.start_captain_draft.assert_not_awaited()
        await a.confirm_ready(check, WAIT[0])
        await asyncio.wait_for(check["task"], 2)
        a.start_captain_draft.assert_awaited_once_with(self.channel, confirmed_ids=set(a.player_queue))

    async def restart_check(self):
        await self.a.start_ready_check(self.channel)
        return True

    async def test_picked_player_after_one_confirmation_wipes_all_decisions(self):
        d = self.d
        d.turn = 8
        d.teams = [list(ORDER[::2]), list(ORDER[1::2])]
        d.assignments = [dict(zip(("Top","Jungle","Mid","ADC","Support"), team)) for team in d.teams]
        d.confirmed[0] = True
        await d.checkpoint()
        await self.mark(ORDER[4])
        state = self.state()
        self.assertFalse(state["draft"] or state["ready"] or state["blue"] or state["red"])
        self.assertNotIn(str(ORDER[4]), state["players"])
        self.assertEqual(state["game_number"], 17)
        self.assertNotIn("bids", json.dumps(state))

    async def test_open_bid_and_undrafted_departure_never_charge(self):
        d = self.d
        d.started = False
        d.teams = [[ORDER[0]], [ORDER[1]]]
        d.turn, d.order = 0, []
        d.priority_captain = d.first_pick_captain = None
        d.auction["closed"] = False
        await d.checkpoint()
        await self.mark(ORDER[-1])
        self.assertIsNone(self.state()["draft"])
        self.assertNotIn(ORDER[-1], self.a.player_queue)
        d.auction_task.cancel.assert_called_once()

    async def test_ready_stage_retires_old_timer_without_a_miss(self):
        a = self.a
        a.captain_draft = None
        await self.restart_check()
        old = a.ready_check
        await a.confirm_ready(old, ORDER[0])
        a.update_queue_message.side_effect = self.restart_check
        self.channel.send.return_value = NS(id=83, edit=AsyncMock())
        await self.mark(ORDER[-1])
        self.assertNotEqual(old["id"], a.ready_check["id"])
        self.assertFalse(a.ready_check["confirmed"])
        self.assertFalse(await a.confirm_ready(old, ORDER[1]))
        a.penalties.enforce.assert_not_called()
        with self.assertRaises(web.HTTPConflict):
            await a.website_queue_ready(ORDER[0], old["id"])

    async def test_no_compatible_candidate_survives_worker_restart_and_later_signup(self):
        a = self.a
        # Only one retained player can play support. All waiters lack support.
        for uid, p in {**a.player_queue, **a.waitlist_queue}.items():
            if uid not in ORDER[:2]:
                p.update(third_role="Jungle" if uid % 2 else "ADC")
        await self.mark(ORDER[0])
        self.assertEqual(tuple(a.player_queue), ORDER[1:])
        self.assertEqual(tuple(a.waitlist_queue), WAIT)
        self.assertTrue(dep.waiting_for_sub(a.__dict__))
        a.player_queue, a.waitlist_queue = {}, {}
        a.queue_snapshot_restored = False
        a.bot.draft_priority = None
        a.monitor_ready_delivery = AsyncMock()
        a.persist_queue_loop = AsyncMock()
        a.resume_captain_draft = AsyncMock()
        await a.restore_queue_snapshot()
        await asyncio.gather(a.queue_snapshot_task, a.bot.ready_delivery_task)
        a.resume_captain_draft.assert_not_awaited()
        self.assertTrue(dep.waiting_for_sub(a.__dict__))
        self.assertEqual(tuple(a.waitlist_queue), WAIT)
        new = queues.roster([805])[805]
        self.assertEqual(a.place_queue_player(805, new), "active")
        self.assertEqual(tuple(a.player_queue), ORDER[1:] + (805,))
        self.assertEqual(tuple(a.waitlist_queue), WAIT)
        self.assertFalse(dep.waiting_for_sub(a.__dict__))

    async def test_waitlist_skips_bad_fit_and_ineligible_in_original_order(self):
        a = self.a
        for uid, p in {**a.player_queue, **a.waitlist_queue}.items():
            if uid in ORDER[2:] or uid == WAIT[0]:
                p.update(third_role="Jungle" if uid % 2 else "ADC")
        a.promotion_eligible = lambda uid, _: uid != WAIT[1]
        await self.mark(ORDER[0])
        self.assertEqual(tuple(a.player_queue), ORDER[1:] + WAIT[2:])
        self.assertEqual(tuple(a.waitlist_queue), WAIT[:2])
        self.assertTrue(ORDER[0] not in a.waitlist_queue)

    async def test_empty_waitlist_is_a_real_vacancy(self):
        a = self.a
        a.waitlist_queue = {}
        self.assertIn("9 places held", await self.mark(ORDER[2]))
        self.assertEqual(len(self.state()["players"]), 9)
        self.assertFalse(self.state()["ready"])
        self.assertEqual(tuple(a.player_queue), ORDER[:2] + ORDER[3:])

    async def test_departing_player_can_queue_but_cannot_fill_own_vacancy(self):
        a, uid = self.a, ORDER[2]
        a.waitlist_queue.clear()
        await self.mark(uid)
        self.assertEqual(self.state()["draft_priority"]["departed"], uid)
        self.assertEqual(a.place_queue_player(uid, queues.roster([uid])[uid]), "waitlist")
        self.assertEqual(a.refill_active_queue_from_waitlist(), [])
        self.assertEqual(len(a.player_queue), 9)
        self.assertEqual(a.place_queue_player(800, queues.roster([800])[800]), "active")
        self.assertEqual(tuple(a.waitlist_queue), (uid,))
        a.player_queue.clear()
        a.game_number += 1
        self.assertEqual(a.refill_active_queue_from_waitlist(), [queues.roster([uid])[uid]])

    async def test_duplicate_confirmations_and_late_old_menu(self):
        uid = ORDER[1]
        self.reserve(uid)
        results = await asyncio.gather(
            *(dep.mark(self.page, self.i, self.expected, uid) for _ in range(2)), return_exceptions=True)
        self.assertEqual(sum(isinstance(r, Denied) for r in results), 1)
        self.assertEqual(sum(isinstance(r, str) for r in results), 1)
        self.assertEqual(len(self.a.waitlist_queue), 2)
        self.d.message.edit.assert_awaited_once()
        action = NS(followup=NS(send=AsyncMock()))
        self.assertFalse(await self.d.valid(action))

    async def test_bid_changes_without_revision_invalidate_old_review(self):
        self.d.auction["bids"].append([ORDER[1], 40])
        with self.assertRaises(Denied):
            await dep.mark(self.page, self.i, self.expected, ORDER[2])
        self.assertEqual(tuple(self.a.player_queue), ORDER)
        self.assertFalse(self.d.is_finished())

    async def test_pick_or_waitlist_changes_during_authorization(self):
        async def changed(*args, **kwargs):
            self.d.revision += 1
            self.a.waitlist_queue.pop(WAIT[0])
        self.page.service.authorize.side_effect = changed
        with self.assertRaises(Denied):
            await self.mark(ORDER[4])
        self.assertIs(self.a.captain_draft, self.d)

    async def test_actor_or_permission_change_blocks(self):
        self.i.user.id = 999
        with self.assertRaises(Denied):
            await dep.mark(self.page, self.i, self.expected, ORDER[0])
        self.i.user.id = self.page.actor
        self.page.service.authorize.side_effect = Denied("Access denied")
        with self.assertRaises(Denied):
            await self.mark(ORDER[0])
        self.assertTrue(self.state()["draft"])

    async def test_stale_snapshot_cannot_overwrite_another_worker(self):
        self.db.execute("UPDATE bot_queue_state SET payload='{}'")
        with self.assertRaises(Denied):
            await self.mark(ORDER[2])
        self.assertEqual(self.state(), {})
        self.assertIs(self.a.captain_draft, self.d)
        self.assertEqual(tuple(self.a.player_queue), ORDER)

    async def test_missing_audit_row_rolls_back_sql_and_live_roster(self):
        with self.assertRaises(Denied):
            await dep.mark(self.page, self.i, self.expected, ORDER[4])
        self.assertEqual(self.state(), json.loads(self.old))
        self.assertFalse(self.d.is_finished())
        self.assertIs(self.a.captain_draft, self.d)
        self.assertEqual(tuple(self.a.waitlist_queue), WAIT)

    async def test_discord_delivery_failure_is_not_an_undo(self):
        self.d.message.edit.side_effect = OSError("disconnected")
        self.a.update_queue_message.side_effect = OSError("disconnected")
        result = await self.mark(ORDER[3])
        self.assertIn("Check delivery", result)
        self.assertIsNone(self.state()["draft"])
        self.assertIsNone(self.a.captain_draft)
        self.assertEqual(self.db.execute("SELECT outcome FROM pcl_staff_actions").fetchone()[0], "success")

    async def test_player_cannot_leave_or_bypass_via_membership_refresh(self):
        a = self.a
        with self.assertRaises(web.HTTPConflict) as exc:
            await a.website_leave_queue(ORDER[4])
        self.assertIn("contact staff", exc.exception.text)
        self.assertTrue(a.in_active_game(ORDER[4]))
        a.awaiting_return = lambda uid: uid == ORDER[4]
        a.update_winrate_channel = AsyncMock()
        a.season_standings_board = None
        await a.refresh_membership_boards(self.channel.guild)
        self.assertEqual(tuple(a.player_queue), ORDER)
        await a.website_leave_queue(WAIT[1])
        self.assertEqual(tuple(a.waitlist_queue), (WAIT[0], WAIT[2]))
        self.assertIs(a.captain_draft, self.d)

    async def test_self_leave_gate_only_after_unanimity(self):
        a = self.a
        a.captain_draft = None
        await self.restart_check()
        c = a.ready_check
        c["confirmed"] = set(ORDER)
        with self.assertRaises(web.HTTPConflict):
            await a.website_leave_queue(ORDER[0])
        c["confirmed"].remove(ORDER[1])
        await a.website_leave_queue(ORDER[1])
        self.assertIsNone(a.ready_check)

    async def test_creation_cutoff_and_tournament_block(self):
        a = self.a
        for key, value in (("queue_locked", True), ("queue_test_mode", True),
                           ("active_queue_type", "open"), ("pending_team_post", {"panel":44}),
                           ("last_teams_message_id", 100), ("committed_match", (100, {}))):
            before = getattr(a, key)
            setattr(a, key, value)
            self.assertFalse(dep.available(a), key)
            setattr(a, key, before)
        async with a.team_generation_lock:
            self.assertFalse(dep.available(a))
        self.d.confirmed = [True, True]
        self.assertFalse(dep.available(a))
        self.d.confirmed = [False, False]
        a.riot.enabled = lambda: True
        a.riot.pending_game = lambda: True
        with self.assertRaises(Denied):
            await self.mark(ORDER[2])

    async def test_parallel_match_is_unchanged(self):
        a = self.a
        a.other_game = {"game_number":16, "queue_type":"captains", "locked":True,
                        "blue":[{"discord_id":108,"captain_price":55}], "players":{}}
        await self.mark(ORDER[3])
        self.assertEqual(self.state()["other_game"], a.other_game)
        self.assertEqual(a.other_game["blue"][0]["captain_price"], 55)

    async def test_missed_replacement_cannot_bump_a_confirmed_survivor(self):
        a = self.a
        for uid in (*ORDER[2:], *WAIT[1:]):
            player = (a.player_queue | a.waitlist_queue)[uid]
            player.update(third_role="Jungle" if uid % 2 else "ADC")
        a.update_queue_message.side_effect = self.restart_check
        await self.mark(ORDER[0])
        check = a.ready_check
        self.assertEqual(check["roster"], ORDER[1:] + WAIT[:1])
        for uid in ORDER[1:]:
            await a.confirm_ready(check, uid)
        check["deadline"] = time.time() - 1
        check["event"].set()
        await asyncio.wait_for(check["task"], 2)
        self.assertEqual(tuple(a.player_queue), ORDER[1:])
        self.assertEqual(tuple(a.waitlist_queue), WAIT[1:])
        self.assertIsNone(a.ready_check)
        self.assertTrue(dep.waiting_for_sub(a.__dict__))

    async def test_membership_departure_prevents_creating_match_before_staff_review(self):
        a = self.a
        a.membership_monitor = object()
        a.queued_return = lambda uid: uid == ORDER[1]
        self.d.confirmed = [True, True]
        ctx = NS(send=AsyncMock())
        self.assertIs(await a.generate_teams(ctx, drafted=self.d), False)
        self.assertIn("staff", ctx.send.await_args.args[0])
        self.assertFalse(a.queue_locked)

    async def test_confirmation_wins_race_during_authorization(self):
        async def locked(*args, **kwargs):
            self.d.completed = True
            self.a.queue_locked = True
            self.a.pending_team_post = {"panel":44}
        self.page.service.authorize.side_effect = locked
        with self.assertRaises(Denied):
            await self.mark(ORDER[5])
        self.assertEqual(tuple(self.a.player_queue), ORDER)
        self.assertFalse(self.d.is_finished())

    async def test_eligibility_lost_before_durable_write(self):
        self.a.promotion_eligible = Mock(side_effect=[True, False])
        with self.assertRaises(Denied):
            await self.mark(ORDER[1])
        self.assertEqual(tuple(self.a.waitlist_queue), WAIT)
        self.assertEqual(self.state(), json.loads(self.old))

    async def test_unavailable_interrupted_draft_and_expired_checkpoint(self):
        self.d.interrupted = True
        self.d.message = None
        self.d.saved["expires"] = time.time() - 1
        self.assertFalse(dep.available(self.a))
        self.d.saved["expires"] = time.time() + 250
        self.assertTrue(dep.available(self.a))
        await self.mark(ORDER[3])
        self.assertIsNone(self.state()["draft"])

