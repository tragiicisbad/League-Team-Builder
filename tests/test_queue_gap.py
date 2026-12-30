"""Exercise the persistent signup route and private review without Discord or live data."""
import asyncio
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

import discord
import pcl_ui
import staff_dashboard
import staff_dashboard_storage as store
import test_open_rescue as fixtures
import test_rescue_lifecycle as lifecycle


ROUTE = "pcl:queue:review-gap"


def button(view, prefix):
    return next(item for item in view.walk_children() if isinstance(item, discord.ui.Button)
                and item.label.startswith(prefix))


class QueueGap(unittest.IsolatedAsyncioTestCase):
    restart = lifecycle.OpenRescue.restart
    launcher = lifecycle.OpenRescue.launcher
    launch = lifecycle.OpenRescue.launch
    interaction = lifecycle.OpenRescue.interaction
    blocked = lifecycle.OpenRescue.blocked
    finish = lifecycle.OpenRescue.finish

    async def asyncSetUp(self):
        await lifecycle.OpenRescue.asyncSetUp(self)
        a = self.app
        a.bot.staff_dashboard = staff_dashboard.Service(a.bot, a)
        self.reserve = self.enterContext(patch.object(store, "reserve"))
        self.finish_audit = self.enterContext(patch.object(store, "finish"))
        self.ref = 9000
        self.private = NS(id=12345, channel=self.channel, author=self.guild.me)
        # Startup registration must work even before the signup gets blocked.
        self.routes = a.QueueTeamsView(volunteer=True, register=True)
        self.addCleanup(self.routes.stop)
        self.assertTrue(self.routes.is_persistent())
        self.review = next(item for item in self.routes.children if item.custom_id == ROUTE)
        self.diagnosis = await self.blocked(fixtures.gap())
        self.assertIn(ROUTE, str(pcl_ui.components(self.post)))

    def click(self, message=None, actor=None):
        self.ref += 1
        i = self.interaction(self.first_panel)
        i.id, i.message, i.guild_id = self.ref, message or self.post, self.guild.id
        i.user = actor or self.admin
        i.is_expired = lambda: False
        i.response.is_done = lambda: i.response.defer.called
        i.edit_original_response = AsyncMock(return_value=self.private)
        return i

    async def preview(self):
        i = self.click()
        self.assertTrue(await self.routes.interaction_check(i))
        await self.review.callback(i)
        i.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        view = i.edit_original_response.await_args.kwargs["view"]
        self.addCleanup(view.stop)
        self.assertIsNone(self.app.ready_check)
        self.reserve.assert_not_called()
        return view

    async def test_real_check_single_commit_and_audit(self):
        view = await self.preview()
        text = str(view.to_components())
        for part in ("500", "560", "Top", "2,460", "1,900"):
            self.assertIn(part, text)
        self.assertNotIn("<@", pcl_ui.text(self.post))
        approve = button(view, "Approve")
        clicks = [self.click(self.private), self.click(self.private)]
        await asyncio.gather(*(approve.callback(i) for i in clicks))
        check = self.app.ready_check
        self.assertIsNotNone(check)
        self.addCleanup(check["task"].cancel)
        self.assertFalse(check["confirmed"])
        self.assertIs(check["gap_plan"], self.diagnosis.plan)
        self.assertIn("Top 500 → 560", pcl_ui.text(check["message"]))
        self.assertNotIn(ROUTE, str(pcl_ui.components(self.post)))
        self.reserve.assert_called_once()
        args = self.reserve.call_args.args
        self.assertIn(args[0], [i.id for i in clicks])
        self.assertEqual(args[1:4], (self.guild.id, self.admin.id, "Queue"))
        self.assertIn("560", args[4])
        self.assertEqual(args[5], self.first_panel)
        self.finish_audit.assert_called_once()
        self.assertEqual(self.finish_audit.call_args.args[:2], (args[0], "success"))
        await self.finish()
        for actual, reviewed in zip((self.app.last_blue_team, self.app.last_red_team), self.diagnosis.plan[:2]):
            self.assertEqual([(p["discord_id"], p["assigned_role"]) for p in actual],
                             [(p["discord_id"], p["assigned_role"]) for p in reviewed])

    async def test_moderator_can_approve_only_the_reviewed_gap(self):
        self.admin.guild_permissions.administrator = False
        self.admin.roles = [NS(name="Moderator", id=66)]
        self.assertFalse(self.app.can_set_roles(self.guild, self.admin))
        view = await self.preview()
        self.assertIn("Moderator", str(view.to_components()))
        await button(view, "Approve").callback(self.click(self.private))
        check = self.app.ready_check
        self.assertIsNotNone(check)
        self.addCleanup(check["task"].cancel)
        self.assertIs(check["gap_plan"], self.diagnosis.plan)
        self.assertFalse(check["confirmed"])
        self.assertEqual(self.reserve.call_args.args[1:4], (self.guild.id, self.admin.id, "Queue"))
        self.assertEqual(self.finish_audit.call_args.args[1], "success")
        await self.finish()

    async def test_moderator_revoked_at_final_ready_check(self):
        moderator = NS(id=self.admin.id, guild=self.guild, bot=False,
                       roles=[NS(name="Moderator", id=66)], guild_permissions=NS(administrator=False))
        revoked = NS(**{**vars(moderator), "roles": []})
        # Private preview, audit guard, then the final check under the game locks.
        self.guild.fetch_member.side_effect = [moderator, moderator, revoked]
        view = await self.preview()
        await button(view, "Approve").callback(self.click(self.private))
        self.assertEqual(self.guild.fetch_member.await_count, 3)
        self.assertIsNone(self.app.ready_check)
        self.assertFalse(self.app.queue_locked)
        self.assertIs(self.app.current_rescue(), self.diagnosis)
        self.assertEqual(self.finish_audit.call_args.args[1], "failed")

    async def test_admin_and_moderator_reviews_only_start_one_check(self):
        first = await self.preview()
        other = NS(id=111, bot=False, guild=self.guild, roles=[NS(name="Moderator", id=44)],
                   guild_permissions=NS(administrator=False))
        self.guild.fetch_member.side_effect = lambda uid: {self.admin.id: self.admin, other.id: other}[uid]
        second_post = NS(id=98765)
        other_click = self.click(actor=other)
        other_click.edit_original_response.return_value = second_post
        await self.review.callback(other_click)
        second = other_click.edit_original_response.await_args.kwargs["view"]
        self.addCleanup(second.stop)
        await asyncio.gather(button(first, "Approve").callback(self.click(self.private)),
                             button(second, "Approve").callback(self.click(second_post, other)))
        self.addCleanup(self.app.ready_check["task"].cancel)
        self.assertEqual(sum(c.args[1] == "success" for c in self.finish_audit.call_args_list), 1)
        self.assertEqual(sum("| Ready Check" in pcl_ui.text(p) for p in self.channel.posts.values()), 1)
        self.assertIs(self.app.ready_check["gap_plan"], self.diagnosis.plan)

    async def test_new_waitlist_entry_during_permission_check_invalidates_preview(self):
        async def change(uid):
            self.app.waitlist_queue[76] = dict(self.app.player_queue[3], discord_id=76)
            return self.admin
        self.guild.fetch_member.side_effect = change
        i = self.click()
        await self.review.callback(i)
        self.assertNotIn("view", i.edit_original_response.await_args.kwargs)
        self.reserve.assert_not_called()
        self.assertIsNone(self.app.ready_check)

    async def test_admin_role_and_owner_can_open_and_cancel(self):
        self.admin.guild_permissions.administrator = False
        for owner in (True, False):
            self.admin.id = self.guild.owner_id if owner else 99
            self.admin.roles = [] if owner else [NS(id=21, name="Admin")]
            view = await self.preview()
            await button(view, "Cancel").callback(self.click(self.private))
            await button(view, "Approve").callback(self.click(self.private))
            self.reserve.assert_not_called()
            self.assertIsNone(self.app.ready_check)
            self.assertIs(self.app.current_rescue(), self.diagnosis)

    async def test_live_permissions_required_before_private_preview(self):
        for roles in ([], [NS(name="Verified", id=66)], [NS(name="Trial Moderator", id=66)],
                      [NS(name="Moderator", id=self.guild.id)]):
            self.guild.fetch_member.return_value = NS(id=self.admin.id, guild=self.guild, roles=roles,
                guild_permissions=NS(administrator=False), bot=False)
            i = self.click()
            await self.review.callback(i)
            i.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
            i.edit_original_response.assert_awaited_once()
            denial = i.edit_original_response.await_args.kwargs
            self.assertNotIn("view", denial)
            self.assertIn("Admin", denial["content"])
            self.assertIn("Moderator", denial["content"])
            self.assertNotIn("2,460", denial["content"])
            self.assertIsNone(self.app.ready_check)
        self.reserve.assert_not_called()

    async def test_moderator_must_be_a_person_in_the_configured_server(self):
        actor = NS(id=self.admin.id, guild=self.guild, bot=False, roles=[NS(name="Moderator", id=66)],
                   guild_permissions=NS(administrator=False))
        self.guild.fetch_member.return_value = actor
        for attr, value in (("bot", True), ("guild", NS(id=self.guild.id + 1)), ("id", 137)):
            with self.subTest(attr=attr), patch.object(actor, attr, value):
                i = self.click()
                await self.review.callback(i)
                self.assertNotIn("view", i.edit_original_response.await_args.kwargs)
        self.reserve.assert_not_called()
        self.assertIsNone(self.app.ready_check)

    async def test_wrong_signup_or_channel_cannot_open_review(self):
        for i in (self.click(NS(id=self.first_panel + 99)), self.click()):
            if i.message is self.post:
                i.channel_id = self.guild.history.id
            self.assertFalse(await self.routes.interaction_check(i))
            i.edit_original_response.assert_not_awaited()
        self.reserve.assert_not_called()

    async def test_impostor_or_webhook_cannot_request_private_data(self):
        for message in (NS(id=self.post.id, author=NS(id=999)),
                        NS(id=self.post.id, author=self.guild.me, webhook_id=999)):
            i = self.click(message)
            await self.review.callback(i)
            i.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
            self.assertNotIn("view", i.edit_original_response.await_args.kwargs)
        self.guild.fetch_member.assert_not_awaited()
        self.reserve.assert_not_called()
        self.assertIsNone(self.app.ready_check)

    async def test_expired_review_or_changed_queue_does_not_reserve(self):
        view = await self.preview()
        view.deadline = 0
        await button(view, "Approve").callback(self.click(self.private))
        for field, new in (("queue_message_id", self.first_panel + 1), ("active_queue_type", "captains"),
                           ("queue_snapshot_restored", False), ("game_number", self.app.game_number + 1)):
            view = await self.preview()
            with self.subTest(field=field), patch.object(self.app, field, new):
                await button(view, "Approve").callback(self.click(self.private))
                self.reserve.assert_not_called()
                self.assertIsNone(self.app.ready_check)

    async def test_stolen_or_replayed_private_approval(self):
        view = await self.preview()
        approve = button(view, "Approve")
        await approve.callback(self.click(self.private, NS(id=15)))
        await approve.callback(self.click(NS(id=12346)))
        for field in ("guild_id", "channel_id"):
            wrong = self.click(self.private)
            setattr(wrong, field, 998)
            await approve.callback(wrong)
            self.assertTrue(wrong.response.send_message.await_args.kwargs["ephemeral"])
        self.reserve.assert_not_called()
        self.assertIsNone(self.app.ready_check)

    async def test_demoted_before_confirmation(self):
        view = await self.preview()
        self.guild.fetch_member.return_value = NS(id=self.admin.id, guild=self.guild, roles=[],
            guild_permissions=NS(administrator=False), bot=False)
        confirm = self.click(self.private)
        await button(view, "Approve").callback(confirm)
        self.assertIsNone(self.app.ready_check)
        self.assertFalse(self.app.queue_locked)
        self.finish_audit.assert_called_once()
        self.assertEqual(self.finish_audit.call_args.args[:2], (confirm.id, "failed"))

    async def test_rating_changed_after_review(self):
        view = await self.preview()
        self.app.player_queue[1]["role_ratings"]["Top"] += 1
        await button(view, "Approve").callback(self.click(self.private))
        self.assertIsNone(self.app.ready_check)
        self.assertFalse(self.app.queue_locked)

    async def test_audit_reservation_failure_blocks_approval(self):
        view = await self.preview()
        self.reserve.side_effect = RuntimeError("audit unavailable")
        await button(view, "Approve").callback(self.click(self.private))
        self.reserve.assert_called_once()
        self.finish_audit.assert_not_called()
        self.assertIsNone(self.app.ready_check)
