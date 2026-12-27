"""Offline voice votes. Only synthetic guilds, members and audit events."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import discord
import travo_vote as vote
import wrapped_story


class VoiceVote(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.room = NS(id=8, permissions_for=lambda _: NS(mute_members=True))
        self.members = {
            n: NS(id=n, bot=False, roles=[NS(name="Verified")], voice=NS(channel=self.room, mute=False),
                  edit=AsyncMock()) for n in range(1, 9)}
        self.target = self.members[8]
        self.room.members = list(self.members.values())
        self.guild = NS(id=42, get_member=self.members.get,
                        me=NS(id=99, guild_permissions=NS(view_audit_log=True)))
        self.ctx = NS(guild=self.guild, channel=NS(id=43), author=self.members[1],
                      send=AsyncMock(return_value=NS(id=100)))
        self.bot = Mock()
        self.bot.get_partial_messageable.return_value.get_partial_message.return_value.edit = AsyncMock()
        self.app = NS(match_guild_id=lambda: 42, is_admin_member=lambda m: m.id == 7)
        self.enterContext(patch.object(vote.store, "target", lambda uid: uid == 8))
        self.svc = vote.Service(self.bot, self.app)
        self.state = {}
        self.clock = 10000000
        self.enterContext(patch.object(vote, "time", NS(time=lambda: self.clock)))
        self.enterContext(patch.multiple(vote.store, current=lambda: None,
                                         load=lambda g, name: deepcopy(self.state), save=self.save))
        self.audit(99)

    def save(self, guild, state, name):
        self.state = deepcopy(state)

    def audit(self, actor):
        async def history(**kw):
            if actor:
                yield NS(target=self.target, user_id=actor, after=NS(mute=True),
                         reason="PCL-019 community vote 100")
        self.guild.audit_logs = history

    async def cast(self, uid, action="yes", post=100):
        return await self.svc.act(self.guild, self.members[uid], post, action)

    async def pass_vote(self):
        self.assertIsNone(await self.svc.begin(self.ctx))
        for uid in range(1, 6):
            await self.cast(uid)
        self.target.voice.mute = True

    async def test_quorum_and_restart(self):
        await self.pass_vote()
        self.assertEqual(self.state["phase"], "muted")
        self.assertEqual(self.state["cooldown"], self.clock + 900)
        self.target.edit.assert_awaited_once_with(mute=True, reason="PCL-019 community vote 100")
        resumed = vote.Service(self.bot, self.app)
        self.assertEqual(await resumed.tick(self.guild), 180)
        self.clock += 180
        await resumed.tick(self.guild)
        self.target.edit.assert_awaited_with(mute=False, reason="End PCL-019 community vote 100")
        self.assertNotIn("phase", self.state)
        self.assertIn("next vote", await self.svc.begin(self.ctx))

    async def test_concurrent_votes_and_stale_buttons(self):
        await self.svc.begin(self.ctx)
        self.assertIn("already active", await self.svc.begin(self.ctx))
        await self.cast(1, post=101)
        await self.cast(8)
        self.members[7].bot = True
        await self.cast(7)
        self.members[6].roles.clear()
        await self.cast(6)
        self.assertFalse(self.state["votes"])
        await asyncio.gather(*(self.cast(1) for _ in range(5)))
        self.assertEqual(len(self.state["votes"]), 1)
        self.members[1].voice = None
        await self.cast(2, "no")
        for i in range(3, 6):
            await self.cast(i)
        self.assertEqual(vote.tally(self.guild, self.state), (3, 1))
        self.target.edit.assert_not_awaited()

    async def test_two_final_votes_apply_once(self):
        await self.svc.begin(self.ctx)
        await asyncio.gather(*(self.cast(i) for i in range(1, 7)))
        self.assertEqual(self.target.edit.await_count, 1)

    async def test_timeout_and_stop(self):
        await self.svc.begin(self.ctx)
        self.assertIn("Only staff", await self.cast(2, "stop"))
        self.clock += 60
        self.assertIn("closed", await self.cast(3))
        await self.svc.tick(self.guild)
        self.assertEqual(self.state["cooldown"], self.clock + 300)
        self.clock += 301
        await self.svc.begin(self.ctx)
        self.assertIn("Only staff", await self.cast(8, "stop"))
        self.assertEqual(self.state["phase"], "vote")
        await self.cast(7, "stop")
        self.assertNotIn("phase", self.state)
        self.target.edit.assert_not_awaited()

    async def test_no_self_release_even_for_staff(self):
        await self.pass_vote()
        self.app.is_admin_member = lambda m: True
        before = deepcopy(self.state)
        for post in (100, None):
            self.assertIn("Only staff", await self.cast(8, "stop", post))
            self.assertEqual(self.state, before)
        await self.cast(7, "stop", None)
        await self.svc.tick(self.guild)
        self.assertFalse(self.target.edit.await_args.kwargs["mute"])

    async def test_independent_nato_poll_and_staff_target(self):
        states = {}
        with patch.multiple(vote.store, nato_target=lambda uid: uid == 7,
                            load=lambda g, name: deepcopy(states.get(name, {})),
                            save=lambda g, state, name: states.update({name: deepcopy(state)})):
            nato = vote.Service(self.bot, self.app, "Nato")
            await self.svc.begin(self.ctx)
            self.ctx.send.return_value = NS(id=101)
            await nato.begin(self.ctx)
            self.assertIn("Nato", self.ctx.send.await_args.args[0])
            self.assertEqual(states["Nato"]["target"], 7)
            self.assertEqual(states["Travo"]["target"], 8)
            self.assertIn("ended", await nato.act(self.guild, self.members[1], 100, "yes"))
            for uid in range(1, 6):
                await nato.act(self.guild, self.members[uid], 101, "yes")
            self.members[7].edit.assert_awaited_once_with(mute=True, reason="PCL-019 community vote 101")
            for post in (101, None):
                self.assertIn("Only staff", await nato.act(self.guild, self.members[7], post, "stop"))
            self.assertEqual(states["Nato"]["until"], self.clock + 180)
            self.assertEqual(states["Travo"]["votes"], {})
            self.target.edit.assert_not_awaited()
            self.assertEqual(vote.Controls(nato).children[0].custom_id, "pcl:nato:yes")

    async def test_existing_mute_and_missing_permissions(self):
        self.target.voice.mute = True
        self.assertTrue(await self.svc.begin(self.ctx))
        self.target.voice.mute = False
        self.guild.me.guild_permissions.view_audit_log = False
        self.assertTrue(await self.svc.begin(self.ctx))
        self.ctx.send.assert_not_awaited()
        self.target.edit.assert_not_awaited()

    async def test_leaves_or_is_staff_muted_before_quorum(self):
        await self.svc.begin(self.ctx)
        for i in range(1, 5):
            await self.cast(i)
        self.target.voice.mute = True
        await self.cast(5)
        self.target.edit.assert_not_awaited()
        self.assertNotIn("phase", self.state)

    async def test_stop_and_staff_takeover(self):
        await self.pass_vote()
        await self.cast(7, "stop")
        self.audit(7)
        await self.svc.tick(self.guild)
        self.assertEqual(self.target.edit.await_count, 1)
        self.assertNotIn("phase", self.state)

    async def test_disconnect_and_missing_audit(self):
        await self.pass_vote()
        self.clock += 181
        voice, self.target.voice = self.target.voice, None
        self.assertEqual(await self.svc.tick(self.guild), 60)
        self.target.voice = voice
        self.audit(None)
        self.assertEqual(await self.svc.tick(self.guild), 60)
        self.assertEqual(self.target.edit.await_count, 1)
        self.audit(99)
        await self.svc.tick(self.guild)
        self.assertFalse(self.target.edit.await_args.kwargs["mute"])

    async def test_rejected_mute_no_success(self):
        self.target.edit.side_effect = discord.Forbidden(NS(status=403, reason="test"), "fixture")
        await self.pass_vote()
        self.assertEqual(self.state, {"cooldown": self.clock + 300})

    async def test_restart_between_edit_and_confirmation(self):
        await self.pass_vote()
        self.state["phase"] = "applying"
        await self.svc.tick(self.guild)
        self.assertEqual(self.state["phase"], "muted")
        self.assertEqual(self.target.edit.await_count, 1)

    async def test_wrapped_and_controls(self):
        self.assertTrue(vote.Controls(self.svc).is_persistent())
        story = wrapped_story.sample()
        self.assertNotIn("Community vote mutes", str(wrapped_story.pages(story)))
        story["vote_mutes"] = 4
        self.assertIn("Community vote mutes  **4**", str(wrapped_story.pages(story)))
