"""Exercise linked accounts, Twitch, multiple POVs and voice without external I/O."""
import sqlite3
import sys
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

import pcl_live_links as links
from pcl_live import Broadcasts
from pcl_live_discord import LiveDiscord, LIVE_ROLE
from pcl_roles import VERIFIED_ROLE_NAME
from twitch_client import TwitchClient, TwitchError
from test_live_matches import game
from test_pcl_live_links import LocalDB
from test_pcl_live_discord import room


class SimulatedLeague(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        db = sqlite3.connect(":memory:", factory=LocalDB, check_same_thread=False)
        self.addCleanup(db.close)
        self.enterContext(patch.object(links, "_connect", return_value=db))
        links._ensure_tables.cache_clear()
        self.addCleanup(links._ensure_tables.cache_clear)
        links.setup()
        self.rooms = [room(11), room(12)]
        self.guild = NS(id=1, unavailable=False, channels=self.rooms, voice_channels=self.rooms)
        self.role = NS(name=LIVE_ROLE, members=[], permissions=NS(value=0), is_assignable=lambda: True)
        self.guild.get_role = lambda rid: self.role if rid == 7 else None
        self.members = {}
        self.guild.get_member = self.members.get
        self.active = {"101", "106"}
        self.roster = game()
        self.verified = {1, 6}
        for uid, channel in zip((1, 6), self.rooms):
            member = NS(id=uid, guild=self.guild, bot=False, roles=[NS(name=VERIFIED_ROLE_NAME)])
            member.add_roles = AsyncMock(side_effect=lambda role, m=member, **kw: role.members.append(m))
            member.remove_roles = AsyncMock(side_effect=lambda role, m=member, **kw: role.members.remove(m))
            self.members[uid] = member
            channel.voice_states[uid] = None
            owner = (1, uid)
            links._begin(owner, "fixture")
            links._finish(owner, "fixture", {"id": str(uid + 100), "login": f"sample{uid + 100}"})
        self.bot = NS(get_guild=lambda gid: self.guild, add_listener=Mock(), remove_listener=Mock(),
                      voice_service=NS(managed={11, 12}), user=NS(id=90))
        self.discord = LiveDiscord(self.bot, 1, 7, voice_notices=True)
        self.addCleanup(self.discord.close)
        self.enterContext(patch.dict(sys.modules, {"discord": NS(AllowedMentions=NS(none=lambda: None))}))
        self.client = TwitchClient("fixture", "fixture")
        self.http = self.enterContext(patch("twitch_client._request", side_effect=self.respond))
        self.service = Broadcasts(lambda: (1, 1, self.verified), lambda: self.roster,
                                  links.list_links, self.client, self.discord)

    async def respond(self, method, url, **kwargs):
        if url.endswith("/token"):
            return {"access_token": "simulated"}
        if url.endswith("/validate"):
            return {"client_id": "fixture"}
        self.assertTrue(url.endswith("/streams"))
        return {"data": [dict(user_id=v, user_login="sample"+v, type="live", title="Customs",
                              user_name="Sample"+v, game_name="League of Legends",
                              thumbnail_url="", viewer_count=5)
                         for k, v in kwargs["params"] if k == "user_id" and v in self.active]}

    def opt_in(self, website=True):
        for uid in self.verified:
            links._preferences((1, uid), website, True)

    async def test_private_link_two_povs_voice_move_swap_and_end(self):
        await self.service.poll()
        self.http.assert_not_awaited()
        self.assertEqual(self.service.public(), [])
        self.opt_in()
        await self.service.poll()
        self.assertEqual([s["match"] for s in self.service.public()], [None, None])
        for uid in self.verified:
            links._confirm((1, uid), self.service.current_match(uid)["id"])
        await self.service.poll()
        rows = self.service.public()
        self.assertEqual({s["match"]["side"] for s in rows}, {"blue", "red"})
        self.assertEqual(len({s["match"]["id"] for s in rows}), 1)
        self.assertEqual({m.id for m in self.role.members}, self.verified)
        blue, red = self.rooms
        blue.voice_states.clear()
        red.voice_states[1] = None
        listener, _ = self.bot.add_listener.call_args.args
        await listener(self.members[1], NS(channel=blue), NS(channel=red))
        self.assertIsNone(blue.edit.await_args.kwargs["status"])
        self.assertIn("2 streamers", red.edit.await_args.kwargs["status"])
        blue.send.return_value.delete.assert_awaited_once()
        red.send.assert_awaited_once()
        self.roster["revision"] += 1
        self.assertFalse(any(s["match"] for s in self.service.public()))
        self.active.clear()
        await self.service.poll()
        self.assertEqual(self.service.public(), [])
        self.assertEqual(self.role.members, [])
        red.send.return_value.delete.assert_awaited_once()

    async def test_unlink_during_outage_preserves_other_channel(self):
        self.opt_in()
        await self.service.poll()
        links._unlink((1, 1))
        self.service.invalidate(1, stop_discord=True)
        self.assertEqual([s["login"] for s in self.service.public()], ["sample106"])
        self.http.side_effect = TwitchError(503)
        with self.assertRaises(TwitchError):
            await self.service.poll()
        await self.service.recover()
        self.assertEqual([m.id for m in self.role.members], [6])
        self.assertEqual(len(self.service.public()), 1)
        self.assertIsNone(self.rooms[0].edit.await_args.kwargs["status"])
        self.http.side_effect = self.respond
        await self.service.poll()
        self.assertEqual([s["login"] for s in self.service.public()], ["sample106"])

    async def test_discord_only_grace_verification_and_expiry(self):
        self.opt_in(website=False)
        await self.service.poll()
        self.assertFalse(self.service.public())
        self.http.side_effect = TwitchError(429)
        with self.assertRaises(TwitchError):
            await self.service.poll()
        await self.service.recover()
        self.assertEqual(len(self.role.members), 2)
        self.verified.remove(1)
        await self.service.recover()
        self.assertEqual([m.id for m in self.role.members], [6])
        self.service.updated -= 126
        await self.service.recover()
        self.assertFalse(self.role.members)

    async def test_member_loses_verification_while_twitch_is_pending(self):
        self.opt_in()
        async def pending(*args, **kwargs):
            if args[1].endswith("/streams"):
                self.verified.discard(1)
            return await self.respond(*args, **kwargs)
        self.http.side_effect = pending
        await self.service.poll()
        self.assertEqual([m.id for m in self.role.members], [6])
        self.assertEqual([s["login"] for s in self.service.public()], ["sample106"])

    async def test_opt_out_during_discord_sync_is_reconciled(self):
        self.opt_in()
        original = self.discord.sync
        async def delayed(ids):
            await original(ids)
            links._preferences((1, 6), False, False)
            self.service.invalidate(6, stop_discord=True)
        with patch.object(self.discord, "sync", delayed):
            await self.service.poll()
        self.assertTrue(self.service.cleanup_pending)
        await self.service.poll()
        self.assertEqual([m.id for m in self.role.members], [1])
        self.assertFalse(self.service.cleanup_pending)
        self.assertEqual([s["login"] for s in self.service.public()], ["sample101"])

    async def test_unavailable_guild_cannot_keep_discord_promotions(self):
        self.opt_in()
        await self.service.poll()
        self.service.scope = Mock(side_effect=RuntimeError("guild unavailable"))
        await self.service.recover()
        self.assertFalse(self.role.members)
        self.assertFalse(self.service.public())

    async def test_restart_removes_leftover_roles_and_notice_without_relink(self):
        self.opt_in()
        await self.service.poll()
        self.discord.close()
        self.active.clear()
        replacement = LiveDiscord(self.bot, 1, 7, voice_notices=True)
        self.addCleanup(replacement.close)
        self.service.discord = replacement
        for channel in self.rooms:
            channel.old = [NS(author=self.bot.user, content=channel.send.await_args.args[0],
                              delete=AsyncMock())]
        await self.service.poll()
        self.assertFalse(self.role.members)
        self.assertEqual(len(links.list_links(1)), 2)
        for channel in self.rooms:
            channel.old[0].delete.assert_awaited_once()
            self.assertIsNone(channel.edit.await_args.kwargs["status"])
