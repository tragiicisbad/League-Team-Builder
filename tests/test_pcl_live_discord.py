import sys
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, Mock, patch

from pcl_live_discord import LIVE_ROLE, WARNING, LiveDiscord
from pcl_roles import VERIFIED_ROLE_NAME


def room(cid):
    async def history(limit):
        for m in channel.old[:limit]:
            yield m

    channel = Obj(id=cid, voice_states={}, old=[], history=history,
                  edit=AsyncMock(), send=AsyncMock(),
                  overwrites_for=lambda role: Obj(pair=lambda: (Obj(value=0), Obj(value=0))))
    return channel


class LiveDiscordTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.blue, self.red, self.other = room(11), room(12), room(13)
        self.role = Obj(name=LIVE_ROLE, members=[], permissions=Obj(value=0),
                        is_assignable=lambda: True)
        channels = [self.blue, self.red, self.other]
        self.guild = Obj(id=1, unavailable=False, channels=channels, voice_channels=channels,
                         get_role=lambda rid: self.role if rid == 7 else None)
        self.members = {
            uid: Obj(id=uid, guild=self.guild, bot=uid == 4,
                     roles=[] if uid == 3 else [Obj(name=VERIFIED_ROLE_NAME)],
                     add_roles=AsyncMock(), remove_roles=AsyncMock())
            for uid in range(1, 5)
        }
        self.guild.get_member = self.members.get
        self.bot = Obj(user=Obj(id=50), get_guild=lambda gid: self.guild if gid == 1 else None,
                       voice_service=Obj(managed={11}), add_listener=Mock(), remove_listener=Mock())
        self.service = LiveDiscord(self.bot, 1, 7, voice_channel_ids=[12])

    async def test_ignore_other_guild_and_remove_listener(self):
        await self.service.sync([1])
        move, event = self.bot.add_listener.call_args.args
        foreign = Obj(id=1, guild=Obj(id=2))
        await move(foreign, Obj(channel=None), Obj(channel=self.other))
        self.service.close()
        self.bot.remove_listener.assert_called_once_with(move, event)
        self.assertFalse(self.service.live)

    async def test_sync_reconciles_verified_only_and_stale_roles(self):
        self.role.members = [self.members[2], self.members[3]]
        self.blue.voice_states = dict.fromkeys([1, 3, 4])
        await self.service.sync(["1", 3, 4, 999])
        self.members[1].add_roles.assert_awaited_once()
        self.members[2].remove_roles.assert_awaited_once()
        self.members[3].remove_roles.assert_awaited_once()
        self.members[4].add_roles.assert_not_awaited()
        self.assertIn("1 streamer •", self.blue.edit.await_args.kwargs["status"])
        self.assertIsNone(self.red.edit.await_args.kwargs["status"])
        self.other.edit.assert_not_awaited()
        self.blue.send.assert_not_awaited()
        self.role.members = [self.members[1]]
        await self.service.sync([1])
        self.members[1].add_roles.assert_awaited_once()
        self.blue.edit.assert_awaited_once()
        await self.service.sync([])
        self.members[1].remove_roles.assert_awaited_once()
        self.assertIsNone(self.blue.edit.await_args.kwargs["status"])

    async def test_moves_disconnects_and_multiple_streamers(self):
        move, event = self.bot.add_listener.call_args.args
        self.assertEqual(event, "on_voice_state_update")
        self.blue.voice_states = dict.fromkeys([1, 2])
        await self.service.sync([1, 2])
        self.assertIn("2 streamers", self.blue.edit.await_args.kwargs["status"])
        del self.blue.voice_states[1]
        self.red.voice_states[1] = None
        await move(self.members[1], Obj(channel=self.blue), Obj(channel=self.red))
        for channel in (self.blue, self.red):
            self.assertIn("1 streamer", channel.edit.await_args.kwargs["status"])
        self.red.voice_states.clear()
        await move(self.members[1], Obj(channel=self.red), Obj(channel=None))
        self.assertIsNone(self.red.edit.await_args.kwargs["status"])
        self.assertEqual(self.blue.edit.await_count, 2)

    async def test_unsafe_or_unassignable_roles_never_granted(self):
        with self.assertLogs("pcl_live_discord", level="WARNING"):
            self.role.name = VERIFIED_ROLE_NAME
            await self.service.sync([1])
            self.role.name = LIVE_ROLE
            self.role.permissions.value = 1
            await self.service.sync([1])
            self.role.permissions.value = 0
            self.role.is_assignable = lambda: False
            await self.service.sync([1])
            self.role.is_assignable = lambda: True
            self.other.overwrites_for = lambda role: Obj(pair=lambda: (Obj(value=8), Obj(value=0)))
            await self.service.sync([1])
        self.members[1].add_roles.assert_not_awaited()

    async def test_failed_actions_retry_without_blocking_other_updates(self):
        self.members[1].add_roles.side_effect = [RuntimeError(), None]
        self.blue.edit.side_effect = [RuntimeError(), None]
        with self.assertLogs("pcl_live_discord", level="WARNING"):
            await self.service.sync([1, 2])
        self.members[2].add_roles.assert_awaited_once()
        self.red.edit.assert_awaited_once()
        await self.service.sync([1, 2])
        self.assertEqual(self.members[1].add_roles.await_count, 2)
        self.assertEqual(self.blue.edit.await_count, 2)

    async def test_optional_notices_deduplicate_recover_and_clean_up(self):
        service = LiveDiscord(self.bot, 1, voice_notices=True)
        old = Obj(author=self.bot.user, content=WARNING, delete=AsyncMock())
        foreign = Obj(author=Obj(id=22), content=WARNING, delete=AsyncMock())
        self.blue.old = [old, foreign]
        self.blue.voice_states = {1: None}
        await service.sync([1])
        self.blue.send.assert_not_awaited()
        await service.sync([])
        old.delete.assert_awaited_once()
        foreign.delete.assert_not_awaited()
        with patch.dict(sys.modules, {"discord": Obj(AllowedMentions=Obj(none=lambda: "none"))}):
            await service.sync([1])
            await service.sync([1])
            self.blue.send.assert_awaited_once_with(WARNING, allowed_mentions="none")
            await service.sync([])
            self.blue.send.return_value.delete.assert_awaited_once()
