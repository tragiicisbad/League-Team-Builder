"""Offline dashboard, private consent, persistence and matchmaker integration."""
import asyncio
import json
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

import discord
import queue_substitution as sub
import staff_dashboard_queue
from staff_dashboard_views import Page, Denied
from test_three_roles import sample
import test_two_game_lifecycle as games


class Replacements(unittest.IsolatedAsyncioTestCase):
    restart = games.TwoGameLifecycle.restart
    launcher = games.TwoGameLifecycle.launcher
    launch = games.TwoGameLifecycle.launch
    interaction = games.TwoGameLifecycle.interaction

    async def asyncSetUp(self):
        await games.TwoGameLifecycle.asyncSetUp(self)
        a = self.app
        a.player_queue.update(sample())
        for uid, name, diff in [(11, "Kite", 501), (12, "Vale", 84), (13, "Wren", -32)]:
            a.waitlist_queue[uid] = dict(a.player_queue[4], discord_id=uid, name=name,
                rating=1800 + diff, role_ratings=dict.fromkeys(a.ROLES, 1800 + diff))
        self.actor = self.guild.staff.id
        self.service = NS(app=a, bot=a.bot, authorize=AsyncMock())
        self.page = Page(self.service, self.guild, self.actor, "Queue")
        self.staff = self.interaction(100)
        self.staff.is_expired = lambda: False
        self.staff.edit_original_response = AsyncMock()
        self.user = NS(id=12, bot=False, send=AsyncMock(return_value=NS(id=543)))
        self.guild.fetch_member = AsyncMock(return_value=self.user)
        self.reply = NS(user=self.user, guild=None, message=NS(id=543),
                        response=AsyncMock(), edit_original_response=AsyncMock(), followup=AsyncMock())
        self.audit = self.enterContext(patch("staff_audit.record"))
        a.bot.staff_dashboard.authorize = self.service.authorize
        self.state = sub.signature(a)
        await a.flush_queue_snapshot()

    def saved(self):
        return json.loads(self.db.execute("SELECT payload FROM bot_queue_state").fetchone()[0])

    async def invite(self):
        options = await sub.shortlist(self.app, self.state, 4)
        await sub.invite(self.page, self.staff, self.state, 4, sub.next_regular(options))

    async def test_priority_roles_and_cap(self):
        a = self.app
        rows = await sub.shortlist(a, self.state, 4)
        self.assertEqual([p["uid"] for p in rows], [11, 12, 13])
        self.assertEqual(rows[0]["excess"], [["Support", 501]])
        self.assertEqual([p["uid"] for p in sub.actionable(rows)], [11, 12])
        self.assertEqual(sub.next_regular(rows), dict(uid=12, place=2, gap=84, delta=84, role="Support",
                                                   warning=None, excess=[], fill=None))
        a.waitlist_queue[11]["role_ratings"]["Support"] = 2300
        self.assertEqual((await sub.shortlist(a, sub.signature(a), 4))[0]["uid"], 11)
        a.waitlist_queue[11]["third_role"] = "Jungle"
        a.promotion_eligible = lambda uid, p: uid != 12
        rows = await sub.shortlist(a, sub.signature(a), 4)
        self.assertEqual([p["uid"] for p in rows], [11, 13])
        self.assertEqual(rows[0]["warning"], "coverage")
        self.assertEqual(sub.next_regular(rows)["uid"], 13)

    async def test_accept_rechecks_and_starts_new_ready(self):
        a = self.app
        a.start_ready_check = self.real_start
        await a.update_queue_message()
        first = a.ready_check
        self.addCleanup(first["task"].cancel)
        await self.invite()
        self.assertIn("Support", self.user.send.await_args.args[0])
        self.assertEqual(self.saved()["replacement"]["message"], 543)
        await sub.Reply(a).join.callback(self.reply)
        self.assertNotIn(4, a.player_queue)
        self.assertIn(12, a.player_queue)
        self.assertEqual(tuple(a.waitlist_queue), (11, 13))
        self.assertNotEqual(first["id"], a.ready_check["id"])
        self.addCleanup(a.ready_check["task"].cancel)
        self.assertEqual(a.ready_check["players"], set(a.player_queue))
        self.assertEqual(a.ready_check["confirmed"], set())
        self.assertEqual(set(map(int, self.saved()["players"])), set(a.player_queue))
        self.assertIsNone(self.saved()["replacement"])
        self.audit.assert_called_once()
        with self.assertRaises(Denied):
            await sub.respond(a, self.reply, True)

    async def test_decline_moves_offer_only(self):
        await self.invite()
        await sub.Reply(self.app).decline.callback(self.reply)
        self.assertEqual(self.state, sub.signature(self.app))
        self.assertEqual(sub.next_regular(await sub.shortlist(self.app, self.state, 4))["uid"], 13)
        self.assertEqual(self.saved()["replacement"]["skipped"], [12])

    async def test_timeout_and_identity(self):
        a = self.app
        await self.invite()
        self.reply.user = NS(id=13)
        with self.assertRaises(Denied):
            await sub.respond(a, self.reply, True)
        self.reply.user = self.user
        self.reply.message.id += 1
        with self.assertRaises(Denied):
            await sub.respond(a, self.reply, True)
        self.reply.message.id -= 1
        a.bot.replacement["until"] = time.time() - 1
        with self.assertRaises(Denied):
            await sub.respond(a, self.reply, True)
        self.assertEqual(sub.next_regular(await sub.shortlist(a, self.state, 4))["uid"], 13)
        self.assertEqual(self.state, sub.signature(a))

    async def test_restart_and_double_response(self):
        await self.invite()
        await self.restart()
        a = self.app
        a.bot.staff_dashboard.authorize = AsyncMock()
        self.assertTrue(sub.Reply(a).is_persistent())
        results = await asyncio.gather(*(sub.respond(a, self.reply, True) for _ in range(2)),
                                       return_exceptions=True)
        self.assertEqual(sum(isinstance(r, Denied) for r in results), 1, results)
        self.assertIn(12, a.player_queue)
        self.audit.assert_called_once()

    async def test_rejected_and_changed(self):
        a = self.app
        await self.invite()
        with self.assertRaises(Denied):
            await self.invite()
        self.service.authorize.side_effect = Denied("Revoked")
        with self.assertRaises(Denied):
            await sub.respond(a, self.reply, True)
        self.service.authorize.side_effect = None
        a.promotion_eligible = lambda uid, p: uid != 12
        with self.assertRaises(Denied):
            await sub.respond(a, self.reply, True)
        a.promotion_eligible = lambda *_: True
        a.player_queue[4]["rating"] += 50
        with self.assertRaises(Denied):
            await sub.respond(a, self.reply, True)
        self.assertIn(4, a.player_queue)
        self.audit.assert_not_called()

    async def test_storage_failure(self):
        a = self.app
        await self.invite()
        with patch.object(a, "save_queue_snapshot", side_effect=OSError):
            with self.assertRaises(OSError):
                await sub.respond(a, self.reply, True)
        self.assertEqual(self.state, sub.signature(a))
        self.assertEqual(sub.current(a)["message"], 543)

    async def test_closed_dms(self):
        self.user.send.side_effect = discord.Forbidden(NS(status=403, reason="Closed"), "Closed")
        await self.invite()
        self.assertEqual(sub.next_regular(await sub.shortlist(self.app, self.state, 4))["uid"], 13)
        self.assertEqual(self.state, sub.signature(self.app))

    async def test_queue_superseded_on_disk(self):
        await self.invite()
        self.db.execute("UPDATE bot_queue_state SET payload = ?", ('{"newer":true}',))
        with self.assertRaises(OSError):
            await sub.respond(self.app, self.reply, True)
        self.assertEqual(self.saved(), {"newer": True})
        self.assertEqual(self.state, sub.signature(self.app))
        self.audit.assert_not_called()

    async def test_restricted_modes_and_deadline(self):
        a = self.app
        for mode in ("diamond", "emerald"):
            a.active_queue_type = mode
            self.assertTrue(sub.available(a))
        a.active_queue_type = "open"
        a.ready_check = dict(deadline=time.time() + 5, players=set(a.player_queue), confirmed=set())
        with self.assertRaises(Denied):
            await self.invite()
        self.user.send.assert_not_awaited()

    async def test_confirmation_uses_live_dashboard_guard_and_audit(self):
        import staff_dashboard
        self.service.health = Mock()
        self.service.wake = asyncio.Event()
        self.service.mutate = staff_dashboard.Service.mutate.__get__(self.service)
        await sub.preview(self.page, self.staff, self.state, 4)

        async def click(label):
            layout = self.staff.edit_original_response.await_args.kwargs["view"]
            button = next(b for b in layout.walk_children() if getattr(b, "label", "") == label)
            await button.callback(self.staff)
        await click("Invite Vale")
        self.user.send.assert_not_awaited()
        with patch("staff_dashboard_storage.reserve") as reserve, patch("staff_dashboard_storage.finish") as finish:
            await click("Confirm offer")
            reserve.assert_called_once()
            self.user.send.assert_awaited_once()
            self.assertEqual(finish.call_args.args[1], "success")
        self.assertIn(4, self.app.player_queue)

    async def test_refresh_while_solving(self):
        a = self.app
        def changed(*args):
            a.game_number += 1
            return []
        with patch.object(sub, "candidates", changed):
            with self.assertRaises(Denied):
                await sub.shortlist(a, self.state, 4)
        self.user.send.assert_not_awaited()

    async def warned_offer(self, *, only=False, missing=False):
        a = self.app
        if only:
            a.waitlist_queue = {11: a.waitlist_queue[11]}
        if missing:
            a.waitlist_queue[11].update(third_role="Jungle", role_ratings=dict.fromkeys(a.ROLES, 1900))
        self.user.id = 11
        self.state = sub.signature(a)
        await a.flush_queue_snapshot()
        choice = (await sub.shortlist(a, self.state, 4))[0]
        self.assertEqual(choice["warning"], "coverage" if missing else "gap")
        await sub.invite(self.page, self.staff, self.state, 4, choice)
        self.assertIn("Not recommended", self.user.send.await_args.args[0])
        return self.user.send.await_args.kwargs["view"]

    async def test_warned_player_reaches_team_post(self):
        a = self.app
        a.start_ready_check = self.real_start
        a.find_balanced_teams = self.real_balance
        await self.warned_offer()
        receipt = await sub.respond(a, self.reply, True)
        self.assertIn("Confirm", receipt)
        self.assertEqual(list(a.waitlist_queue), [12, 13])
        self.assertEqual(sub.exception_cap(a), 501)
        self.assertFalse(self.real_balance(list(a.player_queue.values())))
        check = a.ready_check
        self.addCleanup(check["task"].cancel)
        for uid in tuple(a.player_queue):
            self.assertTrue(await a.confirm_ready(check, uid))
        await asyncio.wait_for(check["task"], 5)
        self.assertTrue(a.queue_locked)
        self.assertTrue(a.last_teams_message_id)
        roster = a.last_blue_team + a.last_red_team
        self.assertEqual({p["discord_id"] for p in roster}, set(range(10)) - {4} | {11})
        self.assertTrue(all(p["assigned_role"] in sub.three_roles.allowed(p) for p in roster))
        self.assertTrue(all(p["lane_cap"] == 500 for p in roster))
        self.assertIn("Support: 501", a.lane_balance_stats(a.last_blue_team, a.last_red_team)[3])
        self.assertEqual(self.audit.call_args_list[0].kwargs["resulting"]["over_limit"], [["Support", 501]])

    async def test_single_warning_restart_and_scope(self):
        await self.warned_offer(only=True)
        await sub.respond(self.app, self.reply, True)
        await self.restart()
        a = self.app
        self.assertEqual(sub.exception_cap(a), 501)
        a.waitlist_queue[99] = dict(a.player_queue[0], discord_id=99)
        self.assertEqual(sub.exception_cap(a), 501)
        await self.real_start(self.channel)
        self.addCleanup(a.ready_check["task"].cancel)
        self.assertIn(11, a.ready_check["players"])
        a.game_number += 1
        self.assertIsNone(sub.exception_cap(a))
        a.game_number -= 1
        a.player_queue[11]["rating"] += 1
        self.assertIsNone(sub.exception_cap(a))

    async def test_missing_role_consent_is_optional(self):
        a = self.app
        a.start_ready_check = self.real_start
        view = await self.warned_offer(only=True, missing=True)
        self.assertEqual(view.volunteer.label, "Play Support")
        receipt = await sub.respond(a, self.reply, True)
        self.assertIn("volunteer", receipt)
        self.assertNotIn("emergency_fill", a.player_queue[11])
        self.assertTrue(a.coverage_blocked())
        self.assertIsNone(a.ready_check)

    async def test_missing_role_can_volunteer_in_one_click(self):
        a = self.app
        a.start_ready_check = self.real_start
        view = await self.warned_offer(only=True, missing=True)
        await view.volunteer.callback(self.reply)
        self.addCleanup(a.ready_check["task"].cancel)
        self.assertEqual(a.player_queue[11]["emergency_role"], "Support")
        self.assertEqual(a.player_queue[11]["third_role"], "Jungle")
        self.assertIsNone(sub.exception_cap(a))
        self.assertTrue(a.ready_check)

    async def test_missing_role_with_gap_requires_explicit_opt_in(self):
        a = self.app
        a.start_ready_check = self.real_start
        a.waitlist_queue = {11: dict(a.waitlist_queue[11], third_role="Jungle")}
        self.user.id = 11
        self.state = sub.signature(a)
        await a.flush_queue_snapshot()
        choice = (await sub.shortlist(a, self.state, 4))[0]
        self.assertEqual(choice["fill"], "Support")
        self.assertEqual(choice["excess"], [["Support", 501]])
        await sub.invite(self.page, self.staff, self.state, 4, choice)
        self.assertIn("Support gap 501", self.user.send.await_args.args[0])
        self.assertIsNone(sub.exception_cap(a))
        await sub.respond(a, self.reply, True, fill=True)
        self.addCleanup(a.ready_check["task"].cancel)
        self.assertEqual(sub.exception_cap(a), 501)
        self.assertEqual(sub.three_roles.allowed(a.player_queue[11]), ("Support",))
        self.assertEqual(a.ready_check["players"], set(a.player_queue))

    async def test_risk_in_another_lane_is_visible(self):
        a = self.app
        a.player_queue[9]["role_ratings"]["Mid"] = 2450
        row = (await sub.shortlist(a, sub.signature(a), 4))[1]
        self.assertEqual(row["gap"], 84)
        self.assertEqual(row["warning"], "gap")
        self.assertIn("Mid gap 650", sub.warning_text(a, row))
        self.assertIn("Mid gap 650", sub.offer_text(a, row, 1000))

    async def test_advice_keeps_priority_even_when_later_gaps_are_smaller(self):
        a = self.app
        a.waitlist_queue[11].update(rating=2200, role_ratings=dict.fromkeys(a.ROLES, 2200))
        options = await sub.shortlist(a, sub.signature(a), 4)
        self.assertEqual([p["uid"] for p in sub.actionable(options)], [11])
        self.assertEqual(sub.fit(options[0]), "Good fit")
        self.assertEqual(sub.fit(dict(options[0], gap=401)), "Review lane")
        self.assertEqual(sub.fit(dict(options[0], delta=-401)), "Review rating")
        self.assertEqual(sub.fit(dict(options[0], gap=500)), "Review lane")
        await sub.preview(self.page, self.staff, sub.signature(a), 4)
        view = self.staff.edit_original_response.await_args.kwargs["view"]
        self.assertIn("Recommended", str(view.to_components()))
        self.assertNotIn("Invite Vale", str(view.to_components()))

    async def test_warning_no_bypass(self):
        a = self.app
        choices = await sub.shortlist(a, self.state, 4)
        with self.assertRaises(Denied):
            await sub.invite(self.page, self.staff, self.state, 4, choices[2])
        with self.assertRaises(Denied):
            await sub.invite(self.page, self.staff, self.state, 4, dict(choices[0], warning=None))
        self.user.send.assert_not_awaited()
        await self.warned_offer()
        with self.assertRaises(Denied):
            await sub.respond(a, self.reply, True, fill=True)
        await sub.respond(a, self.reply, False)
        self.assertIsNone(sub.exception_cap(a))
        self.assertEqual(sub.signature(a), self.state)

    async def test_more_than_five_warnings(self):
        a = self.app
        a.waitlist_queue = {**{u: dict(a.waitlist_queue[11], discord_id=u) for u in range(31, 37)},
                            12: a.waitlist_queue[12]}
        state = sub.signature(a)
        choices = await sub.shortlist(a, state, 4)
        self.assertEqual(sub.next_regular(choices)["place"], 7)
        await sub.preview(self.page, self.staff, state, 4, 5)
        layout = self.staff.edit_original_response.await_args.kwargs["view"].to_components()
        self.assertIn("Invite Vale", str(layout))

    async def test_warned_ui_no_extra_confirmation(self):
        import staff_dashboard
        self.service.health = Mock()
        self.service.wake = asyncio.Event()
        self.service.mutate = staff_dashboard.Service.mutate.__get__(self.service)
        self.user.id = 11
        await sub.preview(self.page, self.staff, self.state, 4)
        def find(label):
            layout = self.staff.edit_original_response.await_args.kwargs["view"]
            return next(b for b in layout.walk_children() if getattr(b, "label", "") == label)
        self.assertFalse(find("Invite Kite").disabled)
        self.assertFalse(find("Invite Vale").disabled)
        self.assertTrue(find("Waiting").disabled)
        await find("Invite Kite").callback(self.staff)
        with patch("staff_dashboard_storage.reserve"), patch("staff_dashboard_storage.finish"):
            await find("Confirm offer").callback(self.staff)
        self.user.send.assert_awaited_once()
        self.assertIn("501", self.user.send.await_args.args[0])

    async def test_dashboard(self):
        with patch("staff_dashboard_storage.rows", return_value=[]):
            await staff_dashboard_queue.queue(self.page, self.staff)
        self.assertIn("Replace player", str(self.page.layout.to_components()))
        await sub.picker(self.page, self.staff)
        await sub.preview(self.page, self.staff, self.state, 4)
        self.assertIn("Invite Vale", str(self.staff.edit_original_response.await_args.kwargs["view"].to_components()))
        for key, value in (("active_queue_type", "captains"), ("active_queue_type", "mayram"),
                           ("queue_locked", True), ("last_teams_message_id", 9), ("captain_draft", Mock()),
                           ("ready_check", dict(passed=True)), ("queue_test_mode", True)):
            with patch.object(self.app, key, value):
                self.assertFalse(sub.available(self.app))
