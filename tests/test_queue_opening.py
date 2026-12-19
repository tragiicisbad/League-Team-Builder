import ast
import asyncio
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock


class QueueOpeningTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tree = ast.parse((Path(__file__).parents[1] / "bot.py").read_text(encoding="utf-8"))
        names = {"queue_opening_mentions", "create_queue_message_unlocked", "open_second_queue"}
        tree.body = [node for node in tree.body if getattr(node, "name", None) in names]
        self.verified = NS(name="Verified", mention="<@&1>")
        self.chuds = NS(name="Chuds", mention="<@&2>")
        self.channel = NS(id=1, guild=NS(roles=[self.verified, self.chuds]),
                          send=AsyncMock(return_value=NS(id=3)))
        self.env = dict(
            discord=NS(AllowedMentions=NS, Embed=NS), VERIFIED_ROLE_NAME="Verified",
            QUEUE_TYPES=dict(open="Open", emerald="Emerald", diamond="Diamond", mayram="Mayram"),
            queue_message_id=None, queue_locked=False, active_queue_type="open",
            reserve_game_number=Mock(return_value=5), datetime=datetime, timedelta=timedelta,
            pcl_ui=NS(card=lambda **kw: kw, TEAL=1), QueueTeamsView=Mock(),
            build_queue_embed=Mock(), restart_queue_expire_task=Mock(), logging=Mock(),
            update_queue_message=AsyncMock(), delete_queue_message=AsyncMock())
        exec(compile(tree, "bot.py", "exec"), self.env)
        self.start = self.env["create_queue_message_unlocked"]

    def check_ping(self, role):
        self.channel.send.assert_awaited_once()
        payload = self.channel.send.await_args.kwargs
        self.assertEqual(payload["content"], role.mention)
        self.assertEqual(vars(payload["allowed_mentions"]),
                         dict(everyone=False, users=False, roles=[role], replied_user=False))

    async def test_modes_and_reposts(self):
        for mode in self.env["QUEUE_TYPES"]:
            self.env["queue_message_id"] = None
            self.channel.send.reset_mock()
            await self.start(self.channel, False, queue_type=mode)
            self.check_ping(self.chuds if mode == "emerald" else self.verified)
            await self.start(self.channel, True)
            self.assertNotIn("content", self.channel.send.await_args.kwargs)

    async def test_fresh_queuepost(self):
        await self.start(self.channel, True, duration_seconds=60)
        self.check_ping(self.verified)

    async def test_recovery(self):
        await self.start(self.channel, False)
        self.assertNotIn("content", self.channel.send.await_args.kwargs)

    async def test_missing_or_ambiguous_role(self):
        for roles in ([self.verified], [self.chuds, self.chuds]):
            self.channel.guild.roles = roles
            self.env["queue_message_id"] = None
            await self.start(self.channel, False, queue_type="emerald")
            self.assertNotIn("content", self.channel.send.await_args.kwargs)

    async def test_second_signup(self):
        self.env.update(other_game={}, queue_locked=True, last_teams_message_id=4,
                        last_blue_team=[1], last_red_team=[2], committed_match=False,
                        queue_channel_id=1, riot=NS(pending_game=lambda: False),
                        waitlist_queue=[], sync_history=AsyncMock(return_value=True),
                        queue_creation_lock=asyncio.Lock(), rotate_signup=Mock())
        await self.env["open_second_queue"](self.channel, "emerald")
        self.check_ping(self.chuds)
