import match_posts
import pcl_ui
import ast
import asyncio
import json
import logging
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, MagicMock

import discord


class ResultButtonTests(unittest.IsolatedAsyncioTestCase):
    def setup_flow(self, queue_type="open"):
        tree = ast.parse(Path("bot.py").read_text(encoding="utf-8"))
        nodes = [
            node
            for node in tree.body
            if isinstance(node, (ast.ClassDef, ast.AsyncFunctionDef))
            and node.name
            in {"confirm_match_result", "MatchResultConfirmView", "MatchResultView"}
        ]
        self.namespace = {
            "pcl_ui": pcl_ui,
            "discord": discord,
            "SimpleNamespace": SimpleNamespace,
            "logging": logging,
            "result_lock": asyncio.Lock(),
            "is_admin_member": lambda member: member.staff,
            "last_teams_message_id": 122,
            "last_match_history_message_id": 123,
            "last_match_history_channel_id": 32,
            "match_revision": 1,
            "queue_test_mode": False,
            "match_posts": match_posts,
            "queue_locked": True,
            "last_blue_team": [1],
            "last_red_team": [2],
            "active_queue_type": queue_type,
            "riot": SimpleNamespace(pending_game=Mock(return_value=None)),
            "record_result": AsyncMock(),
            "record_tournament_result": AsyncMock(),
        }
        exec(
            compile(ast.Module(body=nodes, type_ignores=[]), "bot.py", "exec"),
            self.namespace,
        )
        response = SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock())
        self.interaction = SimpleNamespace(
            user=SimpleNamespace(staff=True),
            message=SimpleNamespace(id=123),
            response=response,
            followup=SimpleNamespace(send=AsyncMock()),
            guild=object(),
            channel=SimpleNamespace(
                send=AsyncMock(),
                fetch_message=AsyncMock(return_value=SimpleNamespace(edit=AsyncMock())),
            ),
        )

        self.interaction.guild = SimpleNamespace(
            id=42, me=SimpleNamespace(id=1), text_channels=[self.interaction.channel]
        )
        self.interaction.channel.name = "match-history"
        self.interaction.channel.id = 32
        self.interaction.channel.guild = self.interaction.guild
        self.interaction.channel.permissions_for = lambda _: discord.Permissions.all()

    def setup_mayram(self):
        self.setup_flow("mayram")
        names = {
            "record_result",
            "apply_result",
            "clear_5v5_queue_state",
            "clear_5v5_queue_state_unlocked",
            "restore_queue_snapshot",
            "create_queue_message",
            "create_queue_message_unlocked",
        }
        tree = ast.parse(Path("bot.py").read_text(encoding="utf-8"))
        nodes = [
            n
            for n in tree.body
            if isinstance(n, ast.AsyncFunctionDef) and n.name in names
        ]
        ns = self.namespace
        ns.update(
            bot=Mock(),
            membership_guild_id=lambda: 42,
            mayram_summary=lambda *_: discord.Embed(title="Mayrams Finished"),
            check_result_channel=AsyncMock(return_value=True),
            finish_match=AsyncMock(),
            asyncio=asyncio,
            json=json,
            recovery=Mock(),
            penalties=Mock(policy=lambda: SimpleNamespace(enabled=False)),
            queue_expiration_timestamp=lambda: None,
            refill_active_queue_from_waitlist=Mock(),
            connect=MagicMock(),
            queue_snapshot_restored=False,
            test_voice_recalls={},
            monitor_ready_delivery=AsyncMock(),
            persist_queue_loop=AsyncMock(),
            restart_queue_expire_task=Mock(),
            captain_draft=None,
            cancel_ready_check=Mock(),
            save_queue_snapshot=Mock(),
            queue_test_mode=False,
            player_queue={1: {}},
            waitlist_queue={},
            queue_message_id=42,
            last_blue_team=[{"discord_id": i} for i in range(5)],
            last_red_team=[{"discord_id": i} for i in range(5, 10)],
            mayram_ratings=Mock(),
            calculate_streak_rating_change=Mock(),
            refund_active_betting=AsyncMock(),
            update_queue_message=AsyncMock(),
            send_embed=AsyncMock(),
            COLOR_SUCCESS=1,
            queue_creation_lock=asyncio.Lock(),
            datetime=Mock(),
            build_queue_embed=lambda: discord.Embed(title="Queue"),
            QueueTeamsView=discord.ui.View,
        )

        async def delete():
            ns["queue_message_id"] = None

        ns["delete_queue_message"] = delete
        ns["mayram_ratings"].record.return_value = []
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "bot.py", "exec"), ns)
        return ns

    async def test_mayram_confirmation_releases_normal_queue(self):
        ns = self.setup_mayram()
        await asyncio.wait_for(
            ns["confirm_match_result"](self.interaction, 123, "blue"), 1
        )
        ns["mayram_ratings"].record.assert_called_once()
        self.assertFalse(ns["result_lock"].locked())
        ns["finish_match"].assert_awaited_once()
        self.assertEqual(
            ns["finish_match"].await_args.args[1].title, "Mayrams Finished"
        )

    async def test_restore_excludes_pending_returns_before_queue_unlock(self):
        ns = self.setup_mayram()
        ns["get_player"] = lambda uid: None
        ns["promotion_eligible"] = lambda uid, _: uid not in (1, 3)
        state = dict(
            queue_type="open",
            players={"1": {}, "2": {}},
            waitlist={"3": {}},
            locked=False,
            message_id=42,
            channel_id=77,
            started=None,
            activity=None,
            expires=None,
        )
        conn = ns["connect"].return_value.__enter__.return_value
        conn.execute.return_value.fetchone.return_value = (json.dumps(state),)
        await ns["restore_queue_snapshot"]()
        await ns["queue_snapshot_task"]
        self.assertEqual(ns["player_queue"], {2: {}})
        self.assertFalse(ns["waitlist_queue"])

    async def test_restart_only_clears_committed_mayram(self):
        for completed in (True, False):
            ns = self.setup_mayram()
            state = dict(
                queue_type="mayram",
                players={"1": {}},
                waitlist={},
                locked=True,
                teams_message=123,
                message_id=42,
                channel_id=77,
                started=None,
                activity=None,
                expires=None,
            )
            conn = ns["connect"].return_value.__enter__.return_value
            conn.execute.return_value.fetchone.side_effect = [
                (json.dumps(state),),
                ("blue", "[]", 99) if completed else None,
            ]
            await asyncio.wait_for(ns["restore_queue_snapshot"](), 1)
            await ns["queue_snapshot_task"]
            self.assertEqual(ns["finish_match"].await_count, int(completed))
            ns["mayram_ratings"].record.assert_not_called()

    async def test_all_five_queues_show_winner_confirmation(self):
        for queue_type in ("open", "emerald", "diamond", "mayram", "captains"):
            with self.subTest(queue=queue_type):
                self.setup_flow(queue_type)
                view = self.namespace["MatchResultView"]()
                self.assertEqual(
                    [b.label for b in view.children], ["Blue Victory", "Red Victory"]
                )
                await view.choose(self.interaction, "blue")
                sent = self.interaction.response.send_message.call_args.kwargs
                self.assertTrue(sent["ephemeral"])
                self.assertEqual(sent["view"].winner, "blue")
                self.namespace["record_result"].assert_not_awaited()
                sent["view"].stop()
                view.stop()

    async def test_normal_and_mayram_dispatch_record_result(self):
        for queue_type in ("open", "emerald", "diamond", "mayram", "captains"):
            self.setup_flow(queue_type)
            await self.namespace["confirm_match_result"](self.interaction, 123, "red")
            self.namespace["record_result"].assert_awaited_once()
            self.assertEqual(self.namespace["record_result"].call_args.args[1], "red")
            if queue_type == "mayram":
                self.namespace["riot"].pending_game.assert_not_called()

    async def test_nonstaff_and_stale_buttons_cannot_record(self):
        self.setup_flow()
        self.interaction.user.staff = False
        await self.namespace["confirm_match_result"](self.interaction, 123, "blue")
        self.namespace["record_result"].assert_not_awaited()
        self.interaction.user.staff = True
        await self.namespace["confirm_match_result"](self.interaction, 122, "blue")
        self.namespace["record_result"].assert_not_awaited()

    async def test_confirmed_result_disables_old_message(self):
        self.setup_flow("mayram")

        async def finish(*args):
            self.namespace["queue_locked"] = False
            self.namespace["last_teams_message_id"] = None

        self.namespace["record_result"].side_effect = finish
        await self.namespace["confirm_match_result"](self.interaction, 123, "blue")
        self.assertFalse(self.namespace["queue_locked"])
        await self.namespace["confirm_match_result"](self.interaction, 123, "blue")
        self.namespace["record_result"].assert_awaited_once()

    async def test_old_queue_button_and_stale_confirmation_cannot_record(self):
        self.setup_flow()
        ns = self.namespace
        await ns["confirm_match_result"](self.interaction, 123, "blue", revision=0)
        self.interaction.channel.name = "queues"
        await ns["MatchResultView"]().choose(self.interaction, "red")
        self.assertTrue(
            self.interaction.response.send_message.await_args.kwargs["ephemeral"]
        )
        await ns["confirm_match_result"](self.interaction, 123, "blue")
        self.assertTrue(self.interaction.followup.send.await_args.kwargs["ephemeral"])
        ns["record_result"].assert_not_awaited()
