"""Exercise the real signup, consent and ready transitions using only simulated games."""
import asyncio
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

import pcl_ui
import three_roles
import test_open_rescue as fixtures
import test_two_game_lifecycle as games


class OpenRescue(unittest.IsolatedAsyncioTestCase):
    restart = games.TwoGameLifecycle.restart
    launcher = games.TwoGameLifecycle.launcher
    launch = games.TwoGameLifecycle.launch
    interaction = games.TwoGameLifecycle.interaction

    async def asyncSetUp(self):
        await games.TwoGameLifecycle.asyncSetUp(self)
        self.app.start_ready_check = self.real_start
        self.app.find_balanced_teams = self.real_balance
        self.guild.owner_id = 88
        self.admin = NS(id=99, bot=False, guild=self.guild, roles=[], guild_permissions=NS(administrator=True))
        self.guild.fetch_member = AsyncMock(return_value=self.admin)
        self.post = self.channel.posts[self.first_panel]

    async def blocked(self, roster):
        a = self.app
        a.player_queue.update(roster)
        await a.update_queue_message()
        self.assertIsNone(a.ready_check)
        self.assertIsNotNone(a.current_rescue())
        return a.current_rescue()

    async def offer(self, uid):
        a = self.app
        i = self.interaction(a.queue_message_id)
        i.user = NS(id=uid)
        await a.QueueTeamsView(volunteer=True).volunteer.callback(i)
        kwargs = i.followup.send.await_args.kwargs
        self.assertTrue(kwargs['ephemeral'])
        return i, kwargs['view'].agree

    async def finish(self):
        a = self.app
        check = a.ready_check
        self.addCleanup(check["task"].cancel)
        for uid in tuple(a.player_queue):
            self.assertTrue(await a.confirm_ready(check, uid))
        await asyncio.wait_for(check["task"], 5)
        self.assertIsNone(a.ready_check)
        self.assertTrue(a.queue_locked)
        self.assertTrue(a.last_teams_message_id)
        self.assertEqual(sum("Everyone Is Ready" in pcl_ui.text(p)
                             for p in self.channel.posts.values()), 1)
        self.assertFalse(any("| Ready Check" in pcl_ui.text(p) for p in self.channel.posts.values()))

    async def test_exception_bound_to_single_check_and_reviewed_team(self):
        a = self.app
        d = await self.blocked(fixtures.gap())
        self.assertEqual(d.cap, 560)
        self.assertNotIn("pcl:queue:volunteer", str(pcl_ui.components(self.post)))
        with patch("open_rescue.diagnose", side_effect=AssertionError("repeat solve")):
            await a.signup_sync.tick()
            results = await asyncio.gather(*(a.allow_open_gap(d, self.admin.id) for _ in range(2)))
        self.assertCountEqual(results, [True, False])
        check = a.ready_check
        self.addCleanup(check["task"].cancel)
        for post in (self.post, check["message"]):
            self.assertIn("Top 500 → 560", pcl_ui.text(post))
            self.assertIn("Kai 2,460 vs Nox 1,900", pcl_ui.text(post))
        self.assertIsNone(a.current_rescue())
        self.assertIsNone(a.queue_snapshot()["substitution_exception"])
        self.assertNotIn("gap_plan", a.queue_snapshot()["ready"])
        # Waitlist activity does not take a seat from the reviewed ten.
        a.waitlist_queue[23] = dict(a.player_queue[2], discord_id=23)
        await a.update_queue_message()
        await a.start_ready_check(self.channel)
        self.assertIs(a.ready_check, check)
        self.assertFalse(await a.allow_open_gap(d, self.admin.id))
        with patch("three_roles.balance", side_effect=AssertionError("unreviewed rematch")):
            await self.finish()
        for actual, reviewed in zip((a.last_blue_team, a.last_red_team), d.plan[:2]):
            self.assertEqual([(p["discord_id"], p["assigned_role"]) for p in actual],
                             [(p["discord_id"], p["assigned_role"]) for p in reviewed])
            self.assertTrue(all(p["lane_cap"] == 500 for p in actual))
        self.assertFalse(await a.allow_open_gap(d, self.admin.id))
        self.assertIsNone(three_roles.balance(list(fixtures.gap().values())))

    async def test_alternative_accepts_race_and_late_click_cannot_reopen(self):
        a = self.app
        d = await self.blocked(fixtures.one())
        self.assertFalse(await a.allow_open_gap(d, self.admin.id))
        first, second = [await self.offer(uid) for uid in (7, 8)]
        await asyncio.gather(*(button.callback(i) for i, button in (first, second)))
        check = a.ready_check
        self.assertIsNotNone(check)
        self.addCleanup(check["task"].cancel)
        self.assertEqual(sum(bool(p.get("emergency_role")) for p in a.player_queue.values()), 1)
        await self.finish()
        self.assertEqual(sum(three_roles.bonus(p) for p in a.last_blue_team + a.last_red_team), 20)

    async def test_two_volunteers_one_check(self):
        a = self.app
        await self.blocked(fixtures.two())
        for index, uid in enumerate((3, 8)):
            i, button = await self.offer(uid)
            await button.callback(i)
            self.assertEqual(a.ready_check is not None, bool(index))
            if index == 0:
                self.assertIn("1 of 2 accepted", pcl_ui.text(self.post))
        await self.finish()
        self.assertEqual(sum(three_roles.bonus(p) for p in a.last_blue_team + a.last_red_team), 40)

    async def test_permission_and_live_version_rechecked_after_io(self):
        a = self.app
        d = await self.blocked(fixtures.gap())
        self.admin.guild_permissions.administrator = False
        self.assertFalse(await a.allow_open_gap(d, self.admin.id))
        self.admin.guild_permissions.administrator = True

        async def change(_):
            a.player_queue[1]["role_ratings"]["Top"] += 1
            return self.admin

        self.guild.fetch_member.side_effect = change
        self.assertFalse(await a.allow_open_gap(d, self.admin.id))
        self.assertIsNone(a.ready_check)
        self.assertIsNone(a.current_rescue())
        self.assertFalse(await a.allow_open_gap(d, self.admin.id))

    async def test_new_game_and_other_queues_drop_authority(self):
        a = self.app
        d = await self.blocked(fixtures.gap())
        a.active_queue_type = "captains"
        self.assertFalse(await a.allow_open_gap(d, self.admin.id))
        a.active_queue_type = "open"
        a.game_number += 1
        self.assertFalse(await a.allow_open_gap(d, self.admin.id))
        self.assertIsNone(a.ready_check)

    async def test_failed_signup_publication_consumes_no_consent_or_authority(self):
        a = self.app
        original = fixtures.gap()
        d = await self.blocked(original)
        with patch.object(a.signup_sync, "sync", AsyncMock(return_value=False)):
            self.assertFalse(await a.allow_open_gap(d, self.admin.id))
        self.assertIsNone(a.ready_check)
        await a.update_queue_message()
        self.assertIsNot(a.current_rescue(), d)
        self.assertFalse(await a.allow_open_gap(d, self.admin.id))
        self.assertEqual(a.player_queue, original)
        self.assertFalse(any("| Ready Check" in pcl_ui.text(p) for p in self.channel.posts.values()))

    async def test_delayed_solver_cannot_publish_a_stale_offer(self):
        a = self.app
        a.player_queue.update(fixtures.one())
        import open_rescue
        solve = open_rescue.diagnose
        async def delayed(function, *args):
            result = function(*args)
            if function is solve:
                a.player_queue.pop(7)
            return result
        with patch("asyncio.to_thread", delayed):
            await a.start_ready_check(self.channel)
        self.assertIsNone(a.current_rescue())
        self.assertIsNone(a.ready_check)
        self.assertFalse(a.coverage_blocked())

    async def test_changed_role_invalidates_active_exception(self):
        a = self.app
        d = await self.blocked(fixtures.gap())
        self.assertTrue(await a.allow_open_gap(d, self.admin.id))
        check = a.ready_check
        self.addCleanup(check["task"].cancel)
        a.player_queue[1]["primary_role"] = "Support"
        self.assertFalse(a.check_current(check))
        self.assertFalse(await a.confirm_ready(check, 1))
        await a.update_queue_message()
        self.assertIsNone(a.ready_check)
        self.assertFalse(await a.allow_open_gap(d, self.admin.id))
        self.assertFalse(a.queue_locked)
