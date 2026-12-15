import asyncio
from contextlib import nullcontext
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

import discord
from discord import ui

import leaderboard_post as post


class Message:
    def __init__(self, uid, view, author=123):
        self.id = uid
        self.author = NS(id=author)
        self.embeds = []
        self.edit = AsyncMock(side_effect=self.update)
        self.update(view)

    def update(self, view, **kwargs):
        self.view = view
        self.components = [NS(to_dict=lambda: view.to_components()[0])]


class Channel:
    id = 10
    name = "leaderboard"

    def __init__(self):
        self.posts = []
        self.send = AsyncMock(side_effect=self.publish)
        self.permissions_for = Mock(return_value=discord.Permissions.all())

    def publish(self, view, **kwargs):
        msg = Message(len(self.posts) + 1, view)
        self.posts.append(msg)
        return msg

    async def fetch_message(self, uid):
        for msg in self.posts:
            if msg.id == uid:
                return msg
        raise discord.NotFound(NS(status=404, reason="Gone"), {"code": 10008, "message": "Gone"})

    async def history(self, limit):
        for msg in reversed(self.posts[-limit:]):
            yield msg


real_publication = post.publication


class PermanentBoard(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.ch = Channel()
        self.role = Mock()
        self.role.name = "Verified"
        self.guild = NS(id=42, text_channels=[self.ch], roles=[self.role],
                        default_role=Mock(), me=Mock(), fetch_channels=AsyncMock(return_value=[]),
                        create_text_channel=AsyncMock(return_value=self.ch))
        self.bot = Mock(user=NS(id=123))
        self.bot.get_guild.return_value = self.guild
        self.bot.is_closed.return_value = False
        self.bot.is_ready.return_value = True
        self.scope = Mock(return_value=(42, 42, [1, 2]))
        self.enterContext(patch.object(post.database, "membership_guild_id", return_value=42))
        self.service = post.Publisher(self.bot, self.scope)
        self.db = Mock()
        self.guard = self.enterContext(patch.object(post, "publication", side_effect=lambda gid: nullcontext(self.db)))
        self.last = self.enterContext(patch.object(post, "previous", return_value=None))
        self.save = self.enterContext(patch.object(post, "remember", side_effect=self.remember))
        self.rows = [post.board.Entry(uid, f"Test {uid}", 3000-uid, 6, 4) for uid in range(1, 13)]
        self.read = self.enterContext(patch.object(post.board, "read_rows", return_value=self.rows))
        self.labels = self.enterContext(patch.object(post.board.queue_ranks, "labels", new_callable=AsyncMock))
        self.labels.return_value = {1: " — [Gold I](https://op.gg/lol/summoners/na/Test-NA)"}

    def remember(self, conn, guild, channel, msg):
        self.last.return_value = (channel, msg)

    async def test_top_ten_current_season_link_and_persistence(self):
        await self.service.update()
        msg, = self.ch.posts
        self.assertTrue(msg.view.is_persistent())
        self.assertTrue(post.owned(msg, 123))
        self.assertIn("Test 10", post.pcl_ui.text(msg))
        self.assertNotIn("Test 11", post.pcl_ui.text(msg))
        self.assertIn("[Gold I]", post.pcl_ui.text(msg))
        self.assertEqual(self.read.call_args.args[1], post.board.Filters())
        self.assertLessEqual(msg.view.content_length(), 4000)
        self.assertIs(self.ch.send.call_args.kwargs["allowed_mentions"], post.board.NO_PINGS)

    async def test_reconnect_and_parallel_updates_edit_one_post(self):
        await asyncio.gather(self.service.update(), self.service.update())
        restarted = post.Publisher(self.bot, self.scope)
        await restarted.update()
        msg, = self.ch.posts
        msg.edit.assert_not_awaited()
        self.rows.pop(0)
        await restarted.update()
        self.assertIn("Test 11", post.pcl_ui.text(msg))
        await restarted.update(force=True)
        self.assertEqual(msg.edit.await_count, 2)
        self.ch.send.assert_awaited_once()

    async def test_crash_after_send_recovers_only_our_marked_message(self):
        other = Message(99, post.Panel(self.service), author=777)
        self.ch.posts.append(other)
        self.save.side_effect = OSError()
        with self.assertRaises(OSError):
            await self.service.update()
        self.save.side_effect = self.remember
        await self.service.update()
        self.ch.send.assert_awaited_once()
        other.edit.assert_not_awaited()
        self.assertEqual(self.last.return_value, (10, 2))

    async def test_deletion_replaced_and_permission_errors_do_not_repost(self):
        await self.service.update()
        self.ch.posts.clear()
        await self.service.update()
        self.assertEqual(self.ch.send.await_count, 2)
        self.ch.fetch_message = AsyncMock(side_effect=discord.Forbidden(NS(status=403, reason="Denied"), "Denied"))
        with self.assertRaises(discord.Forbidden):
            await self.service.update()
        self.assertEqual(self.ch.send.await_count, 2)

    async def test_missing_channel_is_created_read_only_for_verified(self):
        self.guild.text_channels.clear()
        await self.service.update()
        self.guild.create_text_channel.assert_awaited_once()
        args = self.guild.create_text_channel.call_args
        self.assertEqual(args.args, ("leaderboard",))
        rules = args.kwargs["overwrites"]
        self.assertFalse(rules[self.guild.default_role].view_channel)
        self.assertTrue(rules[self.role].view_channel)
        self.assertFalse(rules[self.role].send_messages)
        self.assertTrue(rules[self.guild.me].send_messages)

    async def test_no_permissions_or_duplicate_destinations(self):
        self.guild.text_channels.clear()
        self.guild.me.guild_permissions.manage_channels = False
        with self.assertRaises(post.ConfigurationError):
            await self.service.update()
        self.guild.text_channels = [self.ch, Channel()]
        with self.assertRaises(post.ConfigurationError):
            await self.service.update()
        self.guild.create_text_channel.assert_not_awaited()
        self.ch.send.assert_not_awaited()

    async def test_db_lock_and_membership_fail_closed(self):
        self.guard.side_effect = lambda gid: nullcontext(None)
        await self.service.update()
        self.scope.side_effect = post.board.Changed()
        with self.assertRaises(post.board.Changed):
            await self.service.update()
        self.read.assert_not_called()
        self.ch.send.assert_not_awaited()

    async def test_browse_and_find_are_private_after_restart(self):
        await self.service.update()
        msg, = self.ch.posts
        restored = post.Panel(self.service)
        buttons = [b for b in restored.walk_children() if isinstance(b, ui.Button)]
        self.assertEqual([b.custom_id for b in buttons],
                         [b.custom_id for b in msg.view.walk_children() if isinstance(b, ui.Button)])
        event = NS(guild_id=42, user=NS(id=2), response=AsyncMock(), followup=AsyncMock())
        self.assertTrue(await restored.interaction_check(event))
        for b in buttons:
            await b.callback(event)
            self.assertTrue(event.response.defer.call_args.kwargs["ephemeral"])
            self.assertTrue(event.followup.send.call_args.kwargs["ephemeral"])
        self.assertEqual(event.followup.send.call_args_list[0].kwargs["view"].owner, 2)
        self.assertIn("#2 of 12", event.followup.send.call_args.args[0])
        msg.edit.assert_not_awaited()

    async def test_ready_registers_once_and_coalesces_triggers(self):
        self.service.update = AsyncMock()
        self.service.start()
        task = self.service.task
        try:
            self.service.start()
            self.service.request(result=True)
            self.service.request()
            self.assertIs(task, self.service.task)
            self.bot.add_view.assert_called_once()
            async with asyncio.timeout(2):
                while not self.service.update.await_count:
                    await asyncio.sleep(0)
            self.service.update.assert_awaited_once_with(True)
        finally:
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

    async def test_empty_board_keeps_controls(self):
        self.rows.clear()
        await self.service.update()
        self.assertIn("No eligible players", post.pcl_ui.text(self.ch.posts[0]))

    async def test_panel_round_trip_and_foreign_guild(self):
        from discord.components import _component_factory
        panel = post.Panel(self.service, "Example", 1)
        restored = NS(components=[_component_factory(c) for c in panel.to_components()],
                      embeds=[], author=NS(id=123))
        self.assertTrue(post.owned(restored, 123))
        self.assertIn("Example", post.pcl_ui.text(restored))
        guest = NS(guild_id=77, response=AsyncMock())
        self.assertFalse(await panel.interaction_check(guest))
        self.assertTrue(guest.response.send_message.call_args.kwargs["ephemeral"])

    async def test_unchanged_non_top_ten_result_still_updates_timestamp(self):
        with patch.object(post.time, "time", return_value=100):
            await self.service.update()
        self.rows.pop()
        with patch.object(post.time, "time", return_value=200):
            await self.service.update(force=True)
        self.assertIn("<t:200:R>", post.pcl_ui.text(self.ch.posts[0]))
        self.ch.send.assert_awaited_once()

    async def test_postgres_guard_uses_session_lock_and_releases_connection(self):
        from unittest.mock import MagicMock
        connection = MagicMock()
        conn = connection.__enter__.return_value
        with patch.object(post.database, "connect", return_value=connection):
            conn.execute.return_value.fetchone.return_value = (False,)
            with real_publication(42) as lease:
                self.assertIsNone(lease)
            self.assertTrue(conn.autocommit)
            self.assertIn("pg_try_advisory_lock", conn.execute.call_args.args[0])
            conn.execute.return_value.fetchone.return_value = (True,)
            with self.assertRaises(OSError):
                with real_publication(42) as lease:
                    self.assertIs(lease, conn)
                    self.assertIn("CREATE TABLE IF NOT EXISTS", conn.execute.call_args.args[0])
                    raise OSError()
            self.assertEqual(connection.__exit__.call_count, 2)
