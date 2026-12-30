"""Open Queue lane exception controls, using local Discord components and no live services."""
import asyncio
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

import discord
import staff_dashboard_queue as queue
from staff_dashboard_views import Page
import test_staff_dashboard_lifecycle as lifecycle
from test_two_game_lifecycle import offline_bot


def button(view, label):
    return next(b for b in view.walk_children() if getattr(b, "label", None) == label)


def side(start, ratings):
    return [dict(discord_id=start+i, assigned_role=role, role_ratings={role: rating})
            for i, (role, rating) in enumerate(zip(("Top", "Jungle", "Mid", "ADC", "Support"), ratings))]


class GapReview(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await lifecycle.GameActions.asyncSetUp(self)
        self.s.open = AsyncMock()
        a = self.a
        a.game_number, a.queue_locked, a.last_teams_message_id = 186, False, None
        a.queue_snapshot_restored, a.waitlist_queue = True, {}
        a.last_blue_team, a.last_red_team = [], []
        a.role_display_name = lambda lane: lane
        a.role_emoji = lambda lane: ""
        a.allow_open_gap = AsyncMock(return_value=True)
        # Exercise the same permission check as the signup and ready check.
        with patch("psycopg.connect", side_effect=AssertionError("Live DB access")):
            app = self.bot = offline_bot()
        app.membership_guild_id = lambda: self.g.id
        a.can_approve_open_gap = app.can_approve_open_gap
        self.g.owner_id = 99
        self.actor = NS(id=6, guild=self.g, bot=False, roles=[NS(name="Admin", id=10)],
                        guild_permissions=NS(administrator=False))
        self.s.authorize.return_value = self.actor
        blue = side(1, [2460, 1560, 1610, 1580, 1510])
        red = side(6, [1900, 1680, 1790, 1760, 1610])
        self.diagnosis = NS(cap=560, plan=(blue, red, 20, 1140, 0), offers={})
        app.queue_snapshot_restored = True
        app.queue_message_id = a.queue_message_id
        app.active_queue_type, app.player_queue = "open", a.player_queue
        app.blocked_signup, app.blocked_rescue = app.signup_sync.version(), self.diagnosis
        a.current_rescue = app.current_rescue

    def wire(self, click):
        payload = click.edit_original_response.await_args.kwargs
        self.assertEqual(payload["allowed_mentions"].to_dict(), discord.AllowedMentions.none().to_dict())
        view = payload["view"]
        self.assertIsInstance(view, discord.ui.LayoutView)
        self.assertLessEqual(view.total_children_count, 40)
        self.assertLessEqual(view.content_length(), 4000)
        self.addCleanup(view.stop)
        return view

    async def diagnostics(self):
        i = lifecycle.interaction()
        await queue.queue(Page(self.s, self.g, 6, "Open queue"), i)
        panel = self.wire(i)
        self.assertNotIn("Start ready check", str(panel.to_components()))
        j = lifecycle.interaction()
        await button(panel, "Queue Diagnostics").callback(j)
        return self.wire(j)

    async def review(self):
        j = lifecycle.interaction()
        await button(await self.diagnostics(), "Review lane gap").callback(j)
        j.response.defer.assert_awaited_once_with(ephemeral=True, thinking=False)
        self.a.allow_open_gap.assert_not_awaited()
        return self.wire(j)

    async def test_admin_review_single_confirmation_and_audit(self):
        view = await self.review()
        text = str(view.to_components())
        for label in ("Game #186", "500 → 560 (+60)", "Top", "<@1> 2,460 vs <@6> 1,900",
                      "20** points", "Jungle 120", "Mid 180", "ADC 180", "Support 100"):
            self.assertIn(label, text)
        queue.store.reserve.assert_not_called()
        confirm = button(view, "Confirm lane gap 560 · Game #186")
        first, second = lifecycle.interaction(), lifecycle.interaction()
        second.id += 1
        await asyncio.gather(confirm.callback(first), confirm.callback(second))
        self.a.allow_open_gap.assert_awaited_once_with(self.diagnosis, 6)
        queue.store.reserve.assert_called_once()
        self.assertEqual(queue.store.reserve.call_args.args[1:], (
            1, 6, "Queue", "lane gap 560 · Game #186", 22, "Game #186 · Limit 500", "Top 1/6 +60"))
        self.assertEqual(queue.store.finish.call_args.args[1], "success")
        self.a.cancel_ready_check.assert_not_called()

    async def test_moderator_can_confirm_from_diagnostics(self):
        self.actor.roles = [NS(name="Moderator", id=10)]
        view = await self.review()
        await lifecycle.confirm_button(view).callback(lifecycle.interaction())
        self.a.allow_open_gap.assert_awaited_once_with(self.diagnosis, self.actor.id)
        self.assertEqual(queue.store.finish.call_args.args[1], "success")

    async def test_nonstaff_hidden_and_revoked_moderator_cannot_commit(self):
        self.actor.roles = []
        self.assertNotIn("Review lane gap", str((await self.diagnostics()).to_components()))
        self.actor.roles = [NS(name="Moderator", id=10)]
        view = await self.review()
        self.actor.roles = []
        click = lifecycle.interaction()
        await lifecycle.confirm_button(view).callback(click)
        self.a.allow_open_gap.assert_not_awaited()
        self.assertEqual(queue.store.finish.call_args.args[1], "failed")
        self.assertIn("access changed", click.followup.send.await_args.args[0])

    async def test_unavailable_for_missing_roles_and_other_modes(self):
        self.diagnosis.cap, self.diagnosis.plan = None, None
        text = str((await self.diagnostics()).to_components())
        self.assertIn("wider gap alone cannot", text)
        self.assertNotIn("Review lane gap", text)
        for field, value in (("active_queue_type", "captains"), ("active_queue_type", "mayram"),
                             ("queue_test_mode", True), ("queue_locked", True), ("ready_check", {"id": 1}),
                             ("last_teams_message_id", 1), ("queue_snapshot_restored", False)):
            with self.subTest(field=field), patch.object(self.bot, field, value):
                self.assertIsNone(queue.open_diagnosis(self.a))

    async def test_all_exceptions_displayed_and_cancel_is_read_only(self):
        self.diagnosis.plan[0][1]["role_ratings"]["Jungle"] = 2200
        self.diagnosis.offers = {1: object()}
        view = await self.review()
        text = str(view.to_components())
        self.assertIn("Jungle · 520", text)
        self.assertIn("volunteer plan", text)
        await button(view, "Cancel").callback(lifecycle.interaction())
        self.a.allow_open_gap.assert_not_awaited()
        queue.store.reserve.assert_not_called()

    async def test_stale_diagnosis_rejected_even_with_identical_player_ids(self):
        view = await self.review()
        self.bot.blocked_rescue = NS(**vars(self.diagnosis))
        await lifecycle.confirm_button(view).callback(lifecycle.interaction())
        self.a.allow_open_gap.assert_not_awaited()
        self.assertEqual(queue.store.finish.call_args.args[1], "failed")

    async def test_actor_and_lineup_rechecked(self):
        view = await self.review()
        await lifecycle.confirm_button(view).callback(lifecycle.interaction(7))
        queue.store.reserve.assert_not_called()
        self.a.waitlist_queue[12] = {}
        await lifecycle.confirm_button(view).callback(lifecycle.interaction())
        self.a.allow_open_gap.assert_not_awaited()
        self.assertEqual(queue.store.finish.call_args.args[1], "failed")

    async def test_changed_under_lock_records_failure(self):
        view = await self.review()
        self.a.allow_open_gap.return_value = False
        await lifecycle.confirm_button(view).callback(lifecycle.interaction())
        self.assertEqual(queue.store.finish.call_args.args[1], "failed")
