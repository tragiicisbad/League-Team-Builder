"""Exercise real JOIN callbacks against a local snapshot and Discord wire fixture."""
import asyncio
import json
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

import discord
import pcl_ui
import test_two_game_lifecycle as games


def offline():
    return discord.HTTPException(NS(status=503, reason="offline"), "offline")


class Signup(unittest.IsolatedAsyncioTestCase):
    restart = games.TwoGameLifecycle.restart
    launcher = games.TwoGameLifecycle.launcher
    launch = games.TwoGameLifecycle.launch
    interaction = games.TwoGameLifecycle.interaction
    roster = games.TwoGameLifecycle.roster

    async def asyncSetUp(self):
        await games.TwoGameLifecycle.asyncSetUp(self)
        a = self.app
        a.get_player = lambda uid: self.roster([uid])[uid]
        a.prepare_queue_player = lambda uid, player, member: player
        self.post = self.channel.posts[self.first_panel]
        self.edit = self.post.edit

    async def join(self, uid):
        i = self.interaction(self.app.queue_message_id)
        i.user = NS(id=uid)
        await self.app.QueueTeamsView().join.callback(i)
        i.response.defer.assert_awaited_once()
        return i.followup.send.await_args.args[0]

    def saved(self):
        return json.loads(self.db.execute("SELECT payload FROM bot_queue_state").fetchone()[0])

    async def test_incompatible_ten_preserve_priority_until_help_arrives(self):
        from test_three_roles import sample
        a = self.app
        a.start_ready_check = self.real_start
        rows = sample()
        rows[4]["role_ratings"] = dict.fromkeys(a.ROLES, 3000)
        a.player_queue.update(rows)
        await a.update_queue_message()
        self.assertIsNone(a.ready_check)
        self.assertTrue(a.coverage_blocked())
        self.assertNotIn("pcl:queue:volunteer", str(pcl_ui.components(self.post)))
        self.assertIn("No volunteer needed", pcl_ui.text(self.post))
        self.assertIn("1,200", pcl_ui.text(self.post))
        self.assertEqual(list(a.player_queue),list(rows))
        a.waitlist_queue[11] = dict(rows[8], discord_id=11)
        await a.update_queue_message()
        self.assertIsNotNone(a.ready_check)
        self.addCleanup(a.ready_check["task"].cancel)
        self.assertNotIn("pcl:queue:volunteer", str(pcl_ui.components(self.post)))
        self.assertEqual(tuple(a.waitlist_queue), (4,))
        self.assertEqual(tuple(a.player_queue), (0,1,2,3,5,6,7,8,9,11))
        self.assertNotIn("emergency_fill", a.waitlist_queue[4])

    async def test_volunteer_prompt_is_private_and_decline_keeps_priority(self):
        from test_three_roles import sample
        a = self.app
        a.start_ready_check = self.real_start
        rows = sample()
        rows[4].update(third_role="Jungle")
        a.player_queue.update(rows)
        await a.update_queue_message()
        self.assertIsNone(a.ready_check)
        controls = [item["components"] for item in pcl_ui.components(self.post)[0]["components"]
                    if item["type"] == 1]
        self.assertEqual(controls[0][0]["label"], "Review Support")
        self.assertEqual([button["label"] for button in controls[1]], ["JOIN", "LEAVE"])
        self.assertEqual([item["type"] for item in pcl_ui.components(self.post)[0]["components"][:3]],
                         [10, 1, 1])
        i = self.interaction(a.queue_message_id)
        i.user = NS(id=4)
        i.response.send_message = AsyncMock()
        i.response.edit_message = AsyncMock()
        button = a.QueueTeamsView(volunteer=True).volunteer
        await button.callback(i)
        self.assertTrue(i.followup.send.await_args.kwargs["ephemeral"])
        view = i.followup.send.await_args.kwargs["view"]
        self.assertIn("If you accept, you'll play **Support** this game.", i.followup.send.await_args.args[0])
        self.assertEqual(view.agree.label, "Play Support")
        self.assertNotIn("emergency_role", a.player_queue[4])
        await view.decline.callback(i)
        self.assertEqual(list(a.player_queue),list(rows))
        self.assertNotIn("emergency_fill",a.player_queue[4])
        await button.callback(i)
        view = i.followup.send.await_args.kwargs["view"]
        await view.agree.callback(i)
        self.assertIsNotNone(a.ready_check)
        self.addCleanup(a.ready_check["task"].cancel)
        self.assertTrue(a.player_queue[4]["emergency_fill"])
        self.assertEqual(a.player_queue[4]["third_role"],"Jungle")
        self.assertEqual(a.player_queue[4]["emergency_role"], "Support")
        self.assertEqual(self.saved()["players"]["4"]["emergency_role"], "Support")
        self.assertEqual(sum("| Ready Check" in pcl_ui.text(p) for p in self.channel.posts.values()), 1)

    async def test_partial_offer_withdraw_and_stale_click(self):
        from test_three_roles import sample
        a = self.app
        a.start_ready_check = self.real_start
        rows = sample()
        rows[4]["third_role"] = rows[8]["primary_role"] = "Jungle"
        a.player_queue.update(rows)
        await a.update_queue_message()
        i = self.interaction(a.queue_message_id)
        uid, other = a.current_rescue().offers
        self.assertIn("0 of 2 accepted", pcl_ui.text(self.post))
        i.user = NS(id=uid)
        button = a.QueueTeamsView(volunteer=True).volunteer
        await button.callback(i)
        self.assertIn("another volunteer", i.followup.send.await_args.args[0])
        view = i.followup.send.await_args.kwargs["view"]
        i.user = NS(id=other)
        await view.agree.callback(i)
        self.assertNotIn("emergency_fill", a.player_queue[uid])
        i.user = NS(id=uid)
        await button.callback(i)
        await i.followup.send.await_args.kwargs["view"].agree.callback(i)
        self.assertTrue(a.coverage_blocked())
        self.assertEqual(a.player_queue[uid]["emergency_role"], "Support")
        self.assertIn("1 of 2 accepted", pcl_ui.text(self.post))
        await view.agree.callback(i)
        self.assertIn("Queue changed", i.response.send_message.await_args.args[0])
        await button.callback(i)
        await i.response.send_message.await_args.kwargs["view"].agree.callback(i)
        self.assertEqual(a.player_queue, rows)
        self.assertEqual(list(a.player_queue), list(rows))

    async def test_cached_preview_expires_during_discord_ack(self):
        from test_three_roles import sample
        a = self.app
        a.start_ready_check = self.real_start
        a.player_queue.update(sample())
        a.player_queue[4]["third_role"] = "Jungle"
        await a.update_queue_message()
        i = self.interaction(a.queue_message_id)
        i.user = NS(id=4)
        async def changed(**kwargs):
            a.player_queue.pop(5)
        i.response.defer.side_effect = changed
        await a.QueueTeamsView(volunteer=True).volunteer.callback(i)
        self.assertIn("Queue changed", i.followup.send.await_args.args[0])
        self.assertNotIn("view", i.followup.send.await_args.kwargs)

    async def test_first_edit_fails_then_same_player_reconciles(self):
        self.post.edit = AsyncMock(side_effect=offline())
        receipt = await self.join(41)
        self.assertIn("41", self.saved()["players"])
        self.assertNotIn("Player41", pcl_ui.text(self.post))
        self.assertNotIn("registered", receipt)
        self.post.edit = self.edit
        self.assertIn("registered", await self.join(41))
        self.assertIn("Player41", pcl_ui.text(self.post))
        self.assertEqual(list(self.app.player_queue), [41])

    async def test_stale_duplicate_join(self):
        await self.join(42)
        self.post.components = []
        await self.join(42)
        self.assertIn("Player42", pcl_ui.text(self.post))

    async def test_slow_first_edit_cannot_overwrite_later_roster(self):
        started, release = asyncio.Event(), asyncio.Event()

        async def delay(**kwargs):
            if not started.is_set():
                started.set()
                await release.wait()
            return await self.edit(**kwargs)

        self.post.edit = delay
        first = asyncio.create_task(self.join(41))
        await asyncio.wait_for(started.wait(), 2)
        second = asyncio.create_task(self.join(42))
        async def admitted():
            while 42 not in self.app.player_queue:
                await asyncio.sleep(0)
        await asyncio.wait_for(admitted(), 2)
        release.set()
        await asyncio.gather(first, second)
        self.assertIn("Player42", pcl_ui.text(self.post))
        self.assertEqual(list(self.saved()["players"]), ["41", "42"])

    async def test_tenth_edit_failure_retries_once_and_starts_one_real_check(self):
        a = self.app
        from importlib.util import spec_from_file_location
        # Fixture suppresses automatic checks. Restore the actual publication path.
        a.start_ready_check = self.real_start
        a.player_queue.update(self.roster(range(1, 10)))
        self.post.edit = AsyncMock(side_effect=offline())
        self.assertIn("pending", await self.join(10))
        self.assertIsNone(a.ready_check)
        self.assertEqual(len(self.saved()["players"]), 10)
        await a.signup_sync.tick()
        self.assertEqual(self.post.edit.await_count, 1)
        self.post.edit = self.edit
        a.signup_sync.due = 0
        await asyncio.gather(a.signup_sync.tick(), a.signup_sync.tick(), self.join(10))
        check = a.ready_check
        self.assertIsNotNone(check)
        self.addCleanup(check["task"].cancel)
        self.assertEqual(check["players"], set(range(1, 11)))
        self.assertIn("10/10", pcl_ui.text(self.post))
        self.assertEqual(self.saved()["ready"]["id"], check["id"])
        self.assertEqual(sum("| Ready Check" in pcl_ui.text(p) for p in self.channel.posts.values()), 1)

    async def test_missing_panel_replaced_once_and_saved(self):
        a = self.app
        await self.post.delete()
        await asyncio.gather(self.join(1), self.join(2))
        self.assertNotEqual(self.first_panel, a.queue_message_id)
        panel = self.channel.posts[a.queue_message_id]
        self.assertEqual(self.saved()["message_id"], panel.id)
        self.assertEqual(sum("Registration open" in pcl_ui.text(p) for p in self.channel.posts.values()), 1)
        self.assertIn("Player1", pcl_ui.text(panel))
        self.assertIn("Player2", pcl_ui.text(panel))

    async def test_periodic_integrity_all_modes_without_rewriting_unchanged(self):
        a = self.app
        await self.join(12)
        self.post.edit = AsyncMock(wraps=self.edit)
        for mode in a.QUEUE_TYPES:
            a.active_queue_type = mode
            self.post.components = []
            a.signup_sync.due = 0
            await a.signup_sync.tick()
            self.assertIn("Player12", pcl_ui.text(self.post))
            self.post.edit.reset_mock()
            a.signup_sync.due = 0
            await a.signup_sync.tick()
            self.post.edit.assert_not_awaited()

    async def test_write_outage_and_restart_before_edit(self):
        a = self.app
        with patch.object(a, "connect", side_effect=OSError("offline")):
            self.assertIn("pending", await self.join(88))
            self.assertIn(88, a.player_queue)
            self.assertNotIn("Player88", pcl_ui.text(self.post))
        self.post.edit = AsyncMock(side_effect=offline())
        a.signup_sync.due = 0
        await a.signup_sync.tick()
        self.assertIn("88", self.saved()["players"])
        self.post.edit = self.edit
        await self.restart()
        self.assertIn("Player88", pcl_ui.text(self.post))
        self.assertEqual(self.app.queue_message_id, self.first_panel)

    async def test_unverified_edit_and_foreign_post_do_not_acknowledge(self):
        self.post.edit = AsyncMock(return_value=self.post)
        self.assertIn("pending", await self.join(77))
        self.post.edit.reset_mock()
        self.post.author = NS(id=200)
        self.assertIn("pending", await self.join(77))
        self.post.edit.assert_not_awaited()

    async def test_waitlist_and_web_failures(self):
        from aiohttp import web
        a = self.app
        a.player_queue.update(self.roster(range(1, 11)))
        a.queue_locked = True
        self.guild.get_member = lambda uid: NS(id=uid)
        self.post.edit = AsyncMock(side_effect=offline())
        with self.assertRaises(web.HTTPServiceUnavailable):
            await a.website_join_queue(31)
        self.assertIn("pending", await self.join(32))
        self.post.edit = self.edit
        self.assertIn("waitlist", await self.join(32))
        self.assertEqual(list(a.waitlist_queue), [31, 32])
        self.assertIn("Player32", pcl_ui.text(self.post))

    async def test_simultaneous_joins_in_each_mode_start_one_generation(self):
        a = self.app
        a.start_ready_check = self.real_start
        for mode in a.QUEUE_TYPES:
            with self.subTest(mode=mode):
                a.active_queue_type = mode
                a.player_queue.clear()
                previous = set(self.channel.posts)
                await asyncio.gather(*(self.join(uid) for uid in range(1, 11)))
                self.assertEqual(set(a.player_queue), set(range(1, 11)))
                self.assertEqual(set(map(int, self.saved()["players"])), set(a.player_queue))
                self.assertEqual(len(set(self.channel.posts) - previous), 1)
                self.assertEqual(a.ready_check["mode"], mode)
                self.assertEqual(self.saved()["ready"]["id"], a.ready_check["id"])
                self.assertIn("10/10", pcl_ui.text(self.post))
                a.cancel_ready_check()
                await asyncio.sleep(0)

    async def test_deleted_signup_during_check_preserves_accepted_clicks(self):
        a = self.app
        a.start_ready_check = self.real_start
        a.player_queue.update(self.roster(range(1, 11)))
        await a.update_queue_message()
        check = a.ready_check
        self.addCleanup(check["task"].cancel)
        await a.confirm_ready(check, 1)
        await self.post.delete()
        a.signup_sync.due = 0
        await a.signup_sync.tick()
        self.assertIs(check, a.ready_check)
        self.assertEqual(check["confirmed"], {1})
        self.assertTrue(check["uncertain"])
        self.assertEqual(check["panel"], a.queue_message_id)
        self.assertEqual(self.saved()["ready"]["panel"], a.queue_message_id)
        self.assertEqual(self.saved()["ready"]["confirmed"], [1])
