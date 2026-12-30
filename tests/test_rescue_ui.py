"""Exercise real Discord controllers and serialized components against fictional signups."""
import unittest
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import discord
import open_rescue
import pcl_ui
import rescue_ui
import test_open_rescue as fixtures
from test_pcl_ui import wire
from test_two_game_lifecycle import offline_bot


class RescueUI(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        a = self.a = offline_bot()
        a.bot = NS(is_ready=lambda: True)
        a.queue_snapshot_restored = True
        a.queue_message_id, a.queue_channel_id, a.game_number = 123, 456, 184
        a.active_queue_type = "open"
        a.update_queue_message = AsyncMock()

    def block(self, rows):
        a = self.a
        a.player_queue = rows
        a.blocked_signup = a.signup_sync.version()
        a.blocked_rescue = open_rescue.diagnose(rows, a.waitlist_queue)
        self.assertIs(a.current_rescue(), a.blocked_rescue)
        return a.QueueTeamsView(volunteer=True)

    def click(self, uid):
        return NS(user=NS(id=uid), response=AsyncMock(), followup=AsyncMock(),
                  message=NS(id=123), channel_id=456)

    async def test_review_explains_why_without_sending_mentions_or_mutating_the_queue(self):
        a = self.a
        rows = fixtures.one()
        original = deepcopy(rows)
        controller = self.block(rows)
        layout = pcl_ui.layout(a.build_queue_embed(), controller)
        post = wire(layout)
        signup = pcl_ui.text(post)
        self.assertNotIn("pcl:queue:review-gap", str(pcl_ui.components(post)))
        self.assertIn("1 more Support needed", signup)
        self.assertIn("**Nova** or **Ash**", signup)
        self.assertIn("Only one", signup)
        self.assertNotIn("<@", signup)
        routes = a.QueueTeamsView(volunteer=True, register=True)
        self.assertTrue(routes.is_persistent())
        listeners = {b.custom_id: b for b in routes.children}
        self.assertTrue({b.custom_id for b in controller.children} <= set(listeners))
        i = self.click(1)
        await listeners["pcl:queue:fill-info"].callback(i)
        why = i.response.send_message.await_args
        self.assertTrue(why.kwargs["ephemeral"])
        self.assertIn("1/2 spots covered", why.args[0])
        await routes.volunteer.callback(i)
        reply = i.followup.send.await_args
        self.assertTrue(reply.kwargs["ephemeral"])
        self.assertNotIn("view", reply.kwargs)
        self.assertIn("You’re all set", reply.args[0])
        self.assertIn("Nova", reply.args[0])
        self.assertNotIn("No suitable fill", reply.args[0])
        self.assertEqual(a.player_queue, original)

    async def test_private_offer_marks_projected_stats_and_rejects_changed_plan(self):
        a = self.a
        controller = self.block(fixtures.one())
        for uid, rating, gap in ((7, "1,860", "380"), (8, "1,950", "290")):
            i = self.click(uid)
            await controller.volunteer.callback(i)
            text = i.followup.send.await_args.args[0]
            for fragment in (rating, gap, "Game #184", "90 seconds", "+20 PCL Coins", "recorded"):
                self.assertIn(fragment, text)
            prompt = i.followup.send.await_args.kwargs["view"]
            self.assertEqual(prompt.agree.label, "Play Support")
            self.assertEqual(prompt.timeout, 90)
        a.blocked_rescue = open_rescue.Diagnosis()
        await prompt.agree.callback(i)
        self.assertIn("Queue changed", i.response.send_message.await_args.args[0])
        a.update_queue_message.assert_not_awaited()
        self.assertNotIn("emergency_role", a.player_queue[8])

    async def test_two_volunteers_show_remaining_role_and_allow_withdrawal(self):
        a = self.a
        rows = fixtures.two()
        original = deepcopy(rows)
        controller = self.block(rows)
        self.assertEqual(controller.volunteer.label, "Review my role")
        i = self.click(3)
        await controller.volunteer.callback(i)
        await i.followup.send.await_args.kwargs["view"].agree.callback(i)
        self.assertEqual(a.player_queue[3]["emergency_role"], "Jungle")
        controller = self.block(rows)
        self.assertEqual(controller.volunteer.label, "Review Support")
        post = wire(pcl_ui.layout(a.build_queue_embed(), controller))
        text = pcl_ui.text(post)
        for fragment in ("1 of 2 accepted", "Flint · ✓ Accepted", "**Ash**", "Waiting"):
            self.assertIn(fragment, text)
        action = next(b for b in controller.children if b.label == "My fill")
        await action.callback(i)
        await i.response.send_message.await_args.kwargs["view"].agree.callback(i)
        self.assertEqual(a.player_queue, original)

    async def test_rating_only_hides_volunteer_and_leaves_join_leave_in_place(self):
        a = self.a
        controller = self.block(fixtures.gap())
        post = wire(pcl_ui.layout(a.build_queue_embed(), controller))
        for fragment in ("Top 560", "500", "No volunteer needed", "Staff · Review gap", "Moderators"):
            self.assertIn(fragment, pcl_ui.text(post))
        self.assertNotIn("volunteer", str([b.custom_id for b in controller.children]))
        controls = pcl_ui.components(post)[0]["components"][1]["components"]
        self.assertEqual([b["label"] for b in controls], ["JOIN", "LEAVE", "Staff · Review gap"])
        self.assertEqual(controls[-1]["custom_id"], "pcl:queue:review-gap")
        routes = a.QueueTeamsView(volunteer=True, register=True)
        self.assertTrue(routes.is_persistent())
        self.assertIn("pcl:queue:review-gap", [b.custom_id for b in routes.children])
        self.assertNotIn("pcl:queue:review-gap", [b.custom_id for b in a.QueueTeamsView().children])

    async def test_duplicate_names_are_disambiguated_and_role_icons_are_optional(self):
        a = self.a
        rows = fixtures.one()
        rows[7]["name"] = rows[8]["name"] = "@everyone **<@123>"
        controller = self.block(rows)
        self.assertIsNone(controller.volunteer.emoji)
        header = rescue_ui.summary(a, a.current_rescue())
        for seat in ("Seat 07", "Seat 08"):
            self.assertIn(seat, header)
        self.assertNotIn("@", header)
        a.bot.get_emoji = lambda uid: NS(is_usable=lambda: True)
        controller = self.block(rows)
        self.assertEqual(controller.volunteer.emoji.name, "support")
        self.assertEqual(controller.volunteer.style, discord.ButtonStyle.primary)

    async def test_non_open_signup_still_offers_generic_fill(self):
        a = self.a
        a.active_queue_type = "captains"
        a.player_queue = fixtures.one()
        a.blocked_signup = a.signup_sync.version()
        controller = a.QueueTeamsView(volunteer=True)
        self.assertEqual(controller.volunteer.label, "Emergency Fill")
        i = self.click(7)
        await controller.volunteer.callback(i)
        self.assertIn("Allow all five roles", i.response.send_message.await_args.args[0])

    async def test_volunteer_first_when_the_staff_alternative_also_works(self):
        a = self.a
        rows = fixtures.gap()
        rows[1]["role_ratings"]["Support"] = 1600
        controller = self.block(rows)
        post = wire(pcl_ui.layout(a.build_queue_embed(), controller))
        self.assertEqual(controller.volunteer.label, "Review Support")
        self.assertIn("**Kai** can cover Support", pcl_ui.text(post))
        self.assertIn("Admins and Moderators can review a 560 alternative", pcl_ui.text(post))
        self.assertIn("pcl:queue:review-gap", str(pcl_ui.components(post)))
        self.assertIn("pcl:queue:volunteer", str(pcl_ui.components(post)))
        self.assertNotIn("No volunteer needed", pcl_ui.text(post))

    async def test_large_signup_still_fits_discord_limits(self):
        a = self.a
        rows = fixtures.two()
        for player in rows.values():
            player["name"] = "*" * 40
        a.waitlist_queue = {u: dict(rows[1], discord_id=u) for u in range(11, 19)}
        controller = self.block(rows)
        ranks = {uid: " — [Emerald IV](https://op.gg/lol/summoners/na/" + "a"*490 + ")" for uid in rows}
        post = wire(pcl_ui.layout(a.build_queue_embed(ranks), controller))
        self.assertIn("0 of 2 accepted", pcl_ui.text(post))
        self.assertIn("Waitlist · 8", pcl_ui.text(post))
