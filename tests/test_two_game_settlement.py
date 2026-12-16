"""Exercise the actual settlement code without starting Discord or connecting to a database."""

import ast
import copy
import json
from pathlib import Path
from types import SimpleNamespace as NS
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import discord


def game(number, mode):
    base = number * 100
    players = {
        uid: dict(discord_id=uid, name=f"player{uid}", assigned_role="Top")
        for uid in range(base, base + 10)
    }
    roster = list(players.values())
    return dict(
        players=players, waitlist={}, locked=True, queue_type=mode, test_mode=False,
        game_number=number, message_id=base + 10, channel_id=10,
        teams_channel=10, teams_message=base + 11, history_channel=11, history_message=base + 12,
        blue=roster[:5], red=roster[5:], voice={"id": base + 11}, active_betting_id=base + 13,
    )


class TwoGameSettlement(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        tree = ast.parse(Path("bot.py").read_text(encoding="utf-8"))
        names = {"apply_result", "mayram_summary", "result_summary",
                 "update_betting_message", "refund_active_betting", "settle_active_betting"}
        selected = [n for n in tree.body if getattr(n, "name", None) in names]
        cls.code = compile(ast.Module(body=selected, type_ignores=[]), "bot.py", "exec")

    def setUp(self):
        self.ctx = NS(guild=Mock(id=42), author=NS(id=99), channel=Mock(), send=AsyncMock())
        self.first = first = game(1, "captains")
        self.second = second = game(2, "open")
        self.community = Mock()
        self.enterContext(patch.dict("sys.modules", community_store=self.community, staff_audit=Mock()))
        self.ns = ns = dict(
            copy=copy, json=json, time=time, bot=Mock(), match_posts=Mock(allowed=Mock(return_value=True)),
            other_game=first, active_queue_type=second["queue_type"], queue_locked=True, queue_test_mode=False,
            queue_message_id=210, queue_channel_id=10, player_queue=second["players"], waitlist_queue={},
            last_blue_team=second["blue"], last_red_team=second["red"], last_teams_message_id=211,
            last_teams_channel_id=10, last_match_history_message_id=212, last_match_history_channel_id=11,
            voice_game=second["voice"], test_voice_recalls={"55": 9999999999}, voice_lobbies=Mock(FIELD="Voice"),
            active_betting_id=213, last_result_rollback=None, committed_match=None, COINS_ENABLED=False,
            connect=MagicMock(), queue_snapshot_restored=True,
            queue_snapshot=lambda: dict(second, other_game=first, test_voice_recalls=ns["test_voice_recalls"]),
            BASE_RATING_CHANGE=20, MAX_LANE_RATING_DIFF=400, role_rating=lambda *_: 1500,
            role_emoji=str, role_display_name=str, rank_for_rating=lambda _: "Gold",
            save_match=Mock(return_value=9), wrapped_store=Mock(), check_role_promotion=Mock(return_value=None),
            update_player_after_match=Mock(return_value=(20, None)),
            update_overall_rating_from_selected_roles=Mock(return_value=1520),
            build_short_rating_formula=Mock(return_value="formula"),
            build_match_history_teams_embed=Mock(side_effect=lambda **kw: discord.Embed(
                title=str((kw.get("other") or second)["teams_message"]))),
            finish_match=AsyncMock(), sync_member_rank_role=AsyncMock(), update_winrate_channel=AsyncMock(),
        )
        ns["bot"].voice_service.result.return_value = 9999999999
        self.conn = ns["connect"].return_value.__enter__.return_value
        exec(self.code, ns)

    def checkpoint(self):
        sql, args = self.conn.execute.call_args.args
        self.assertIn("INSERT INTO bot_queue_state", sql)
        return json.loads(args[0])

    async def test_first_game_result_is_scoped_even_with_second_game_running(self):
        ns = self.ns
        before = copy.deepcopy(self.first)
        self.assertTrue(await ns["apply_result"](self.ctx, "red", other=self.first))
        saved = ns["save_match"].call_args.kwargs
        self.assertEqual((saved["result_message_id"], saved["mode"]), (111, "captains"))
        self.assertEqual(saved["assignments"], before["blue"] + before["red"])
        self.assertEqual(self.community.game.call_args.args[3:6], ("captains", "red", saved["assignments"]))
        updates = ns["update_player_after_match"].call_args_list
        self.assertEqual(len(updates), 10)
        self.assertEqual({c.args[0]: c.kwargs["won"] for c in updates},
                         {i: i >= 105 for i in range(100, 110)})
        state = self.checkpoint()
        self.assertNotIn("committed_result", state)
        self.assertIsNone(ns["committed_match"])
        self.assertEqual(state["other_game"]["committed_result"]["title"], "111")
        self.assertEqual(state["test_voice_recalls"], {"55": 9999999999})
        ns["bot"].voice_service.result.assert_called_once_with({"id": 111})
        self.assertEqual(ns["voice_game"], {"id": 211})
        self.assertEqual(ns["active_betting_id"], 213)
        self.assertIs(ns["finish_match"].await_args.kwargs["other"], self.first)
        self.assertEqual(ns["last_result_rollback"]["other"], before)
        self.assertEqual(ns["last_result_rollback"]["last_match_history_message_id"], 112)
        self.assertEqual(ns["last_result_rollback"]["betting_id"], 113)
        self.assertFalse(await ns["apply_result"](self.ctx, "blue", other=self.first))
        ns["save_match"].assert_called_once()
        ns["finish_match"].assert_awaited_once()

    async def test_second_game_can_finish_first_without_changing_detached_game(self):
        ns = self.ns
        before = copy.deepcopy(self.first)
        self.assertTrue(await ns["apply_result"](self.ctx, "blue"))
        self.assertEqual(ns["save_match"].call_args.kwargs["result_message_id"], 211)
        state = self.checkpoint()
        self.assertEqual(state["committed_result"]["title"], "211")
        self.assertEqual(ns["committed_match"], (211, state["committed_result"]))
        self.assertNotIn("committed_result", state["other_game"])
        self.assertEqual(self.first, before)
        ns["bot"].voice_service.result.assert_called_once_with({"id": 211})
        self.assertNotIn("other", ns["finish_match"].await_args.kwargs)

    async def test_duplicate_database_result_never_reapplies_or_recalls(self):
        ns = self.ns
        ns["save_match"].return_value = None
        ns["last_result_rollback"] = {"match_id": 8}
        before = copy.deepcopy(self.first)
        self.assertFalse(await ns["apply_result"](self.ctx, "red", other=self.first))
        self.assertEqual(self.first, before)
        self.assertEqual(ns["last_result_rollback"], {"match_id": 8})
        ns["update_player_after_match"].assert_not_called()
        ns["bot"].voice_service.result.assert_not_called()
        ns["finish_match"].assert_not_awaited()

    async def test_superseded_snapshot_cannot_overwrite_newer_game(self):
        self.ns["other_game"] = game(3, "open")
        self.assertFalse(await self.ns["apply_result"](self.ctx, "red", other=self.first))
        self.ns["connect"].assert_not_called()
        self.ns["finish_match"].assert_not_awaited()

    async def test_failed_commit_leaves_live_result_retryable(self):
        self.ns["connect"].return_value.__exit__.side_effect = RuntimeError("commit failed")
        with self.assertRaisesRegex(RuntimeError, "commit failed"):
            await self.ns["apply_result"](self.ctx, "red", other=self.first)
        self.assertNotIn("committed_result", self.first)
        self.ns["bot"].voice_service.result.assert_not_called()
        self.ns["finish_match"].assert_not_awaited()

    async def test_test_game_refund_and_recall_only_target_its_own_rooms(self):
        ns = self.ns
        self.first["test_mode"] = self.first["voice"]["test_mode"] = True
        ns.update(refund_betting_match=Mock(return_value=1), update_betting_message=AsyncMock())
        await ns["apply_result"](self.ctx, "blue", other=self.first)
        ns["refund_betting_match"].assert_called_once_with(113)
        ns["update_betting_message"].assert_awaited_once_with(113, other=self.first)
        self.assertEqual(ns["test_voice_recalls"], {"55": 9999999999, "111": 9999999999})
        self.assertEqual(ns["active_betting_id"], 213)
        self.assertEqual(ns["voice_game"], {"id": 211})
        ns["connect"].assert_not_called()

    async def test_mayram_uses_own_roster_and_result_id(self):
        self.first["queue_type"] = "mayram"
        record = Mock(return_value=[])
        self.ns.update(mayram_ratings=NS(record=record), calculate_streak_rating_change=Mock())
        self.assertTrue(await self.ns["apply_result"](self.ctx, "red", other=self.first))
        self.assertEqual(record.call_args.args[:4], (111, list(range(100, 105)), list(range(105, 110)), "red"))
        self.assertIs(self.ns["finish_match"].await_args.kwargs["other"], self.first)
        self.ns["save_match"].assert_not_called()

    async def test_betting_settlement_and_delayed_refresh_follow_the_message_owner(self):
        ns = self.ns
        post = NS(edit=AsyncMock())
        channel = NS(fetch_message=AsyncMock(return_value=post))
        ns["bot"].get_channel.return_value = channel
        bet = dict(status="closed", message_id=111, channel_id=10)
        ns.update(COINS_ENABLED=True, get_betting_match=Mock(return_value=bet),
                  settle_betting_match=Mock(), build_teams_embed=Mock(), panel_ranks=AsyncMock(),
                  pcl_ui=NS(card=lambda **kw: kw))
        await ns["settle_active_betting"]("blue", other=self.first)
        ns["settle_betting_match"].assert_called_once_with(113, "blue")
        self.assertTrue(await ns["update_betting_message"](113))
        self.assertIs(ns["build_teams_embed"].call_args.kwargs["other"], self.first)
        self.assertEqual(ns["panel_ranks"].await_args.args[0], self.first["blue"] + self.first["red"])
        bet["message_id"] = 211
        self.assertFalse(await ns["update_betting_message"](113))
        self.assertEqual(post.edit.await_count, 2)
        self.assertEqual(ns["active_betting_id"], 213)
