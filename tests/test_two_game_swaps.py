"""Two independent team posts, generated without a gateway or a database."""
from copy import deepcopy
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

from queue_history_fixture import Server
from test_two_game_lifecycle import offline_bot


class ConcurrentSwaps(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        a = self.app = offline_bot()
        guild = self.guild = Server()
        a.bot = NS(get_guild=lambda _: guild, get_channel=guild.get_channel, user=guild.me,
                   voice_service=Mock(), loop=Mock())
        a.membership_guild_id = lambda: guild.id
        a.riot = NS(pending_game=Mock(return_value=None))
        a.refund_active_betting = AsyncMock()
        a.sync_history = AsyncMock()
        a.save_queue_snapshot = Mock()
        a.send_embed = AsyncMock()
        a.queue_ranks = NS(labels=AsyncMock(return_value={}))
        self.audit = self.enterContext(patch("staff_audit.observed", new_callable=AsyncMock))
        self.ctx = guild.context(guild.queues)
        self.ctx.message = NS(add_reaction=AsyncMock())

        def team(first):
            return [dict(discord_id=uid, name=f"P{uid}", assigned_role=role,
                         rating=first, role_ratings={role: first})
                    for uid, role in enumerate(a.ROLES, first)]

        a.other_game = one = dict(blue=team(100), red=team(105), queue_type="captains",
                                  game_number=1, locked=True, revision=7, voice={"id": 11},
                                  teams_channel=guild.queues.id, active_betting_id=None)
        a.game_number, a.match_revision = 2, 20
        a.queue_locked, a.active_queue_type, a.voice_game = True, "open", {"id": 22}
        a.last_blue_team, a.last_red_team = team(200), team(205)
        a.last_teams_channel_id = guild.queues.id
        self.first = await guild.queues.send(embed=a.build_teams_embed(other=one))
        one["teams_message"] = self.first.id
        self.second = await guild.queues.send(embed=a.build_teams_embed())
        a.last_teams_message_id = self.second.id

    async def test_open_command_overrides_roles_and_gap_but_dashboard_does_not(self):
        a = self.app
        first = a.last_blue_team[0]
        first.update(primary_role=a.ROLES[0], secondary_role=a.ROLES[2],
                     third_role=a.ROLES[3], lane_cap=100)
        first["role_ratings"][a.ROLES[1]] = 3000
        self.ctx.send = AsyncMock()
        await a.swap_players(self.ctx, "200", "201", react=False, match_id=self.second.id)
        self.ctx.send.assert_awaited_once_with("Swap blocked. Both players must be eligible for their new roles.")
        first["third_role"] = a.ROLES[1]
        await a.swap_players(self.ctx, "200", "201", react=False, match_id=self.second.id)
        self.ctx.send.assert_awaited_with("Swap blocked by the lane MMR limit.")
        a.refund_active_betting.assert_not_awaited()
        first["third_role"] = a.ROLES[3]
        await a.swap.callback(self.ctx, "200", "201")
        self.assertEqual(first["assigned_role"], a.ROLES[1])
        self.assertEqual(first["third_role"], a.ROLES[3])
        self.assertGreater(a.lane_balance_stats(a.last_blue_team, a.last_red_team)[1], 100)
        a.refund_active_betting.assert_awaited_once_with("Teams were adjusted.", other=None)
        a.save_queue_snapshot.assert_called_once()
        self.assertEqual(a.other_game["revision"], 7)

    async def test_command_uses_target_queue_in_both_directions(self):
        a = self.app
        one = a.other_game
        first = one["blue"][0]
        first.update(primary_role=a.ROLES[0], secondary_role=a.ROLES[2],
                     third_role=a.ROLES[3], lane_cap=100)
        first["role_ratings"][a.ROLES[1]] = 3000
        self.ctx.send = AsyncMock()
        await a.swap.callback(self.ctx, "100", "106")
        self.ctx.send.assert_awaited_once_with("Swap blocked. Both players must be eligible for their new roles.")
        a.refund_active_betting.assert_not_awaited()
        a.active_queue_type, one["queue_type"] = "captains", "open"
        await a.swap.callback(self.ctx, "100", "106")
        self.assertIs(one["red"][1], first)
        self.assertEqual(first["assigned_role"], a.ROLES[1])
        self.assertEqual(a.match_revision, 20)
        a.refund_active_betting.assert_awaited_once_with("Teams were adjusted.", other=one)

    async def test_restricted_queues_keep_mmr_cap(self):
        a = self.app
        a.last_blue_team[0].update(lane_cap=100)
        a.last_blue_team[0]["role_ratings"][a.ROLES[1]] = 3000
        for mode in ("emerald", "diamond", "captains"):
            a.active_queue_type = mode
            self.ctx.send = AsyncMock()
            await a.swap.callback(self.ctx, "200", "201")
            self.ctx.send.assert_awaited_once_with("Swap blocked by the lane MMR limit.")
        a.refund_active_betting.assert_not_awaited()

    async def test_override_keeps_staff_rematch_and_tournament_guards(self):
        a = self.app
        self.ctx.send = AsyncMock()
        with patch.object(a, "require_admin", AsyncMock(return_value=False)) as gate:
            await a.swap.callback(self.ctx, "200", "201")
            gate.assert_awaited_once_with(self.ctx)
        a.last_blue_team[0]["series_id"] = 1
        await a.swap.callback(self.ctx, "200", "201")
        self.ctx.send.assert_awaited_with("Rematches keep their original teams and roles.")
        del a.last_blue_team[0]["series_id"]
        a.riot.pending_game.return_value = {"code": "active"}
        await a.swap.callback(self.ctx, "200", "201")
        self.ctx.send.assert_awaited_with("Teams cannot be changed during generation or while a tournament code is active.")
        a.refund_active_betting.assert_not_awaited()
        a.save_queue_snapshot.assert_not_called()

    async def test_swap_old_match_uses_its_own_mode_history_voice_and_revision(self):
        a = self.app
        second = self.second.embeds[0].to_dict()
        a.active_queue_type = "mayram"
        a.riot.pending_game.return_value = {"code": "other-match"}
        one = a.other_game
        await a.swap.callback(self.ctx, "<@!100>", "p106")
        self.assertEqual(one["blue"][0]["discord_id"], 106)
        self.assertEqual(one["red"][1]["discord_id"], 100)
        self.assertEqual([p["assigned_role"] for p in one["blue"]], list(a.ROLES))
        self.assertEqual((one["revision"], a.match_revision), (8, 20))
        a.refund_active_betting.assert_awaited_once_with("Teams were adjusted.", other=one)
        a.sync_history.assert_awaited_once_with(self.guild, other=one)
        a.bot.voice_service.swapped.assert_called_once_with(one["voice"])
        self.assertEqual(self.audit.await_args.kwargs["game"], self.first.id)
        card = self.first.embeds[0]
        self.assertIn("Captains Draft", card.title)
        self.assertIn("Game #1", card.title)
        self.assertIn("<@106>", card.fields[0].value)
        self.assertEqual(set(a.queue_ranks.labels.await_args.args[0]), set(range(100, 110)))
        self.assertEqual(self.second.embeds[0].to_dict(), second)
        self.assertEqual(a.last_blue_team[0]["discord_id"], 200)
        self.assertIsNone(a.last_teams_embed_description)

    async def test_primary_role_swap_leaves_earlier_match_untouched(self):
        a = self.app
        first = deepcopy(a.other_game)
        self.assertTrue(await a.swap_players(self.ctx, "201", "200"))
        self.assertEqual(a.last_blue_team[0]["assigned_role"], a.ROLES[1])
        self.assertEqual(a.match_revision, 21)
        self.assertIn("Game #2", self.second.embeds[0].title)
        self.assertEqual(first, a.other_game)
        a.sync_history.assert_awaited_once_with(self.guild, other=None)
        a.bot.voice_service.swapped.assert_called_once_with(a.voice_game)
        self.assertEqual(self.audit.await_args.kwargs["game"], self.second.id)

    async def test_mixed_duplicate_and_stale_pairs_fail_before_any_side_effect(self):
        a = self.app
        self.assertFalse(await a.swap_players(self.ctx, "100", "205"))
        self.assertFalse(await a.swap_players(self.ctx, "100", "<@100>"))
        self.assertFalse(await a.swap_players(self.ctx, "100", "105", match_id=self.second.id))
        a.committed_match = (self.second.id, {"title": "Winner"})
        self.assertFalse(await a.swap_players(self.ctx, "200", "205"))
        a.committed_match = None
        a.other_game["committed_result"] = {"title": "Winner"}
        self.assertFalse(await a.swap_players(self.ctx, "100", "105"))
        a.other_game.pop("committed_result")
        a.other_game["blue"], a.other_game["red"] = deepcopy((a.last_blue_team, a.last_red_team))
        self.assertFalse(await a.swap_players(self.ctx, "200", "205"))
        a.refund_active_betting.assert_not_awaited()
        a.save_queue_snapshot.assert_not_called()
        a.sync_history.assert_not_awaited()
        self.assertTrue(await a.swap_players(self.ctx, "200", "205", match_id=self.second.id, react=False))
        self.assertEqual(a.other_game["blue"][0]["discord_id"], 200)
        self.assertEqual(a.last_blue_team[0]["discord_id"], 205)

    async def test_betting_window_targets_the_selected_team_post_only(self):
        a = self.app
        a.COINS_ENABLED = True
        a.active_betting_id = 999
        a.create_betting_match = Mock(return_value=42)
        a.update_betting_message = AsyncMock()
        a.close_betting_after_delay = Mock()
        one = a.other_game
        self.assertEqual(await a.open_betting_for_current_match(self.guild, other=one), 42)
        payload = a.create_betting_match.call_args.kwargs
        self.assertEqual(payload["message_id"], self.first.id)
        self.assertEqual(payload["blue_team"][0]["discord_id"], 100)
        self.assertEqual((one["active_betting_id"], a.active_betting_id), (42, 999))
        a.update_betting_message.assert_awaited_once_with(42, other=one)
        one["test_mode"] = True
        self.assertIsNone(await a.open_betting_for_current_match(self.guild, other=one))
        a.create_betting_match.assert_called_once()
