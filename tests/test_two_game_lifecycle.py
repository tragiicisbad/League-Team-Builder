"""Run queue launch, Discord posts, persistence and completion without Discord or PostgreSQL."""

import asyncio
from contextlib import nullcontext
from copy import deepcopy
import importlib.util
import json
import sqlite3
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

import discord
import voice_access
from discord.ext import commands

from queue_history_fixture import Server
from test_ticketing import SQLiteConnection


def offline_bot():
    # Each simulated restart must abandon all old module globals, including locks.
    spec = importlib.util.spec_from_file_location("_two_game_bot", "bot.py")
    app = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = app
    try:
        with patch.object(commands.Bot, "run"), patch("dotenv.load_dotenv"):
            spec.loader.exec_module(app)
    finally:
        del sys.modules[spec.name]
    return app


class TwoGameLifecycle(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.guild = Server()
        self.channel = self.guild.queues
        self.db = sqlite3.connect(":memory:", check_same_thread=False, factory=SQLiteConnection)
        self.addCleanup(self.db.close)
        self.enterContext(patch("staff_audit.observed", new_callable=AsyncMock))
        self.enterContext(patch("psycopg.connect", side_effect=AssertionError("Live DB access")))
        await self.restart()
        await self.app.ensure_queue_launcher()
        await self.launch()
        self.first_panel = self.app.queue_message_id
        self.assertTrue(self.first_panel)

    async def restart(self):
        app = self.app = offline_bot()
        app.bot = NS(is_ready=lambda: True, get_guild=lambda _: self.guild,
                     get_channel=self.guild.get_channel, user=self.guild.me,
                     staff_dashboard=NS(wake=asyncio.Event()),
                     voice_service=Mock(result=Mock(return_value=None)))
        app.connect = lambda: nullcontext(self.db)
        app.membership_guild_id = lambda: self.guild.id
        app.riot = NS(enabled=lambda: False, pending_game=lambda: None)
        app.penalties = Mock(policy=lambda: NS(enabled=False))
        app.promotion_eligible = lambda *_: True
        app.restart_queue_expire_task = Mock()
        app.panel_ranks = AsyncMock(return_value={})
        self.real_start = app.start_ready_check
        app.start_ready_check = AsyncMock()
        app.open_betting_for_current_match = AsyncMock()
        app.refund_active_betting = AsyncMock()

        def balanced(players):
            rows = [dict(p, assigned_role=role) for p, role in zip(players, list(app.ROLES) * 2)]
            return rows[:5], rows[5:], 0, 0, 0

        app.find_balanced_teams = balanced
        await app.restore_queue_snapshot()
        app.queue_snapshot_task.cancel()
        await app.restore_match_result_buttons()

    def launcher(self):
        return self.db.execute("SELECT message_id FROM queue_launcher").fetchone()[0]

    def interaction(self, panel):
        return NS(id=panel, message=NS(id=panel), user=self.guild.staff, guild=self.guild,
                  channel=self.channel, channel_id=self.channel.id, response=AsyncMock(), followup=AsyncMock())

    async def launch(self, mode="open", panel=None):
        interaction = self.interaction(panel or self.launcher())
        await self.app.QueueLauncherView().start_selected(interaction, mode)

    def roster(self, ids):
        return {uid: dict(discord_id=uid, name=f"Player{uid}", primary_role="Top", secondary_role="Mid", third_role="Fill",
                          rating=1500, role_ratings=dict.fromkeys(self.app.ROLES, 1500)) for uid in ids}

    async def play(self, start, *, testing=False):
        app = self.app
        app.player_queue.update(self.roster(range(start, start + 10)))
        app.queue_test_mode = testing
        if not testing:
            app.ready_check = dict(passed=True, panel=app.queue_message_id, mode=app.active_queue_type,
                                   roster=tuple(app.player_queue))
        await app.generate_teams(self.guild.context(self.channel))
        app.ready_check = None
        app.save_queue_snapshot()
        self.assertTrue(app.queue_locked)
        self.assertEqual(app.voice_game["id"], app.last_teams_message_id)
        self.assertIn(app.last_match_history_message_id, self.guild.history.posts)
        return app.last_teams_message_id

    async def test_number_follows_game_through_restart_repost_and_slot_reuse(self):
        app = self.app
        self.assertEqual(app.game_number, 3)
        self.db.execute("UPDATE pcl_game_counter SET last_number = 41")
        await app.run_clear_queue_from_button(self.interaction(app.queue_message_id), "5v5")
        await self.launch()
        await app.create_queue_message(self.channel, replace_existing=True)
        self.assertEqual(app.game_number, 42)
        self.assertIn("Game #42", app.build_queue_embed().title)
        check = dict(confirmed=set(), roster=(10,), deadline=None, game_number=42)
        self.assertIn("Game #42", app.ready_check_embed(check).title)
        await self.play(10, testing=True)
        await self.launch()
        await self.play(20, testing=True)
        await self.restart()
        app = self.app
        self.assertEqual((app.other_game["game_number"], app.game_number), (42, 43))
        for game in (app.other_game, app.queue_snapshot()):
            label = f"Game #{game['game_number']}"
            self.assertIn(label, self.channel.posts[game["teams_message"]].embeds[0].title)
            self.assertIn(label, app.build_match_history_teams_embed(other=game).description)
            for side in ("blue", "red"):
                self.assertIn(label, voice_access.name(self.guild, game["voice"], side))
        await self.complete(app.other_game)
        await self.launch()
        self.assertEqual((app.other_game["game_number"], app.game_number), (43, 44))

    async def test_waitlist_successor_gets_fresh_number(self):
        await self.play(10, testing=True)
        self.app.waitlist_queue.update(self.roster([60]))
        await self.complete()
        self.assertEqual(self.app.game_number, 4)
        self.assertIn(60, self.app.player_queue)

    async def test_full_or_manually_locked_signup_cannot_be_replaced(self):
        app = self.app
        app.player_queue.update(self.roster(range(10, 20)))
        for locked in (False, True):
            app.queue_locked = locked
            await self.launch("captains")
            self.assertEqual(app.queue_message_id, self.first_panel)
            self.assertEqual(tuple(app.player_queue), tuple(range(10, 20)))
            self.assertEqual(app.active_queue_type, "open")
            self.assertIsNone(app.other_game)

    async def test_draft_roles_and_captains_are_frozen_only_after_confirmation(self):
        app = self.app
        app.active_queue_type = "captains"
        app.player_queue.update(self.roster(range(10, 20)))
        draft = app.captain_draft = app.CaptainDraftView(self.channel)
        draft.captains = [10, 15]
        draft.assignments = [dict(zip(app.ROLES, range(start, start + 5))) for start in draft.captains]
        draft.teams = [list(t.values()) for t in draft.assignments]
        draft.confirmed = [True, False]
        await self.launch()
        self.assertIs(app.captain_draft, draft)
        self.assertEqual(app.queue_message_id, self.first_panel)
        draft.confirmed[1] = True
        await app.generate_teams(self.guild.context(self.channel), drafted=draft)
        draft.completed = True
        draft.stop()
        await self.launch()
        self.assertIsNone(app.captain_draft)
        self.assertEqual(app.other_game["queue_type"], "captains")
        self.assertEqual(app.other_game["voice"]["captains"], [10, 15])
        for team, assignment in zip(("blue", "red"), draft.assignments):
            self.assertEqual({p["assigned_role"]: p["discord_id"] for p in app.other_game[team]}, assignment)

    async def test_launcher_race_preserves_waiting_order_and_blocks_stale_clear(self):
        app = self.app
        old_menu = self.launcher()
        first = await self.play(10)
        menu = self.launcher()
        self.assertGreater(menu, first)
        app.waitlist_queue.update(self.roster([83, 24, 61]))
        await self.launch(panel=old_menu)
        await self.launch("diamond")
        self.assertEqual(app.queue_message_id, self.first_panel)
        send = self.channel.send

        async def delayed_send(**kwargs):
            await asyncio.sleep(0)  # Give the competing launcher click a turn during publication.
            return await send(**kwargs)

        with patch.object(self.channel, "send", side_effect=delayed_send):
            await asyncio.wait_for(asyncio.gather(self.launch(panel=menu), self.launch(panel=menu)), 3)
        self.assertEqual(tuple(app.player_queue), (83, 24, 61))
        self.assertFalse(app.waitlist_queue)
        self.assertEqual(tuple(app.other_game["players"]), tuple(range(10, 20)))
        self.assertEqual(app.other_game["voice"]["id"], first)
        self.assertIsNone(app.voice_game)
        self.assertIn(first, self.channel.posts)
        second_panel = app.queue_message_id
        self.assertNotEqual(second_panel, self.first_panel)
        await app.run_clear_queue_from_button(self.interaction(self.first_panel), "5v5")
        self.assertEqual(app.queue_message_id, second_panel)
        self.assertEqual(app.other_game["teams_message"], first)

    async def test_failed_second_post_preserves_first(self):
        await self.play(10)
        before = deepcopy(self.app.queue_snapshot())
        denied = discord.Forbidden(NS(status=403, reason="denied"), "denied")
        with patch.object(self.channel, "send", side_effect=denied) as post, self.assertLogs(level="ERROR"):
            await self.launch()
            post.assert_awaited()
        self.assertEqual(self.app.queue_snapshot(), before)
        self.assertIn(self.first_panel, self.channel.posts)

    async def test_failed_handoff_save_removes_only_uncommitted_post(self):
        await self.play(10)
        original = set(self.channel.posts)
        before = deepcopy(self.app.queue_snapshot())
        with patch.object(self.app.recovery, "save", side_effect=OSError("offline")), self.assertLogs(level="ERROR"):
            await self.launch()
        self.assertEqual(set(self.channel.posts), original)
        self.assertEqual(self.app.queue_snapshot(), before)
        await self.restart()
        self.assertIsNone(self.app.other_game)
        self.assertEqual(self.app.last_teams_message_id, before["teams_message"])
        self.assertEqual(self.app.voice_game, before["voice"])

    async def test_clearing_second_signup_only_releases_its_slot(self):
        await self.play(10)
        await self.launch()
        app = self.app
        preserved = deepcopy(app.other_game)
        app.player_queue.update(self.roster([22, 26]))
        await app.run_clear_queue_from_button(self.interaction(app.queue_message_id), "5v5")
        self.assertFalse(app.queue_message_id)
        self.assertFalse(app.player_queue)
        self.assertEqual(app.other_game, preserved)
        await self.launch("captains")
        self.assertTrue(app.queue_message_id)
        self.assertEqual(app.active_queue_type, "captains")
        self.assertEqual(app.other_game, preserved)

    async def test_clear_running_second_match_allows_room_cleanup_only_for_its_id(self):
        first = await self.play(10)
        await self.launch()
        second = await self.play(20)
        app = self.app
        service = NS(app=app, sources={})
        live = app.voice_lobbies.Service.live
        self.assertTrue(live(service, second))
        await app.run_clear_queue_from_button(self.interaction(app.queue_message_id), "5v5")
        self.assertIsNone(live(service, second))
        self.assertIs(live(service, first), app.other_game)
        self.assertEqual(app.other_game["voice"]["id"], first)
        self.assertIsNone(app.queue_snapshot()["voice"])

    async def test_restart_both_games_and_reject_third(self):
        first = await self.play(10)
        await self.launch("emerald")
        second = await self.play(20)
        app = self.app
        self.assertEqual(len(self.guild.history.posts), 2)
        self.assertNotEqual(first, second)
        self.assertNotEqual(app.voice_game["game_number"], app.other_game["voice"]["game_number"])
        previous = deepcopy(app.queue_snapshot())
        await self.launch()
        self.assertEqual(app.queue_snapshot(), previous)
        await self.restart()
        app = self.app
        self.assertEqual(app.other_game["teams_message"], first)
        self.assertEqual(app.last_teams_message_id, second)
        self.assertEqual(app.active_queue_type, "emerald")
        self.assertEqual(app.other_game["queue_type"], "open")
        self.assertEqual(tuple(app.other_game["players"]), tuple(range(10, 20)))
        self.assertEqual(tuple(app.player_queue), tuple(range(20, 30)))
        self.assertEqual(app.voice_game, previous["voice"])
        self.assertEqual(app.other_game["voice"], previous["other_game"]["voice"])
        self.assertEqual(len(self.guild.history.posts), 2)

    async def test_committed_first_result_retries_only_its_history_after_restart(self):
        first = await self.play(10)
        history_id = self.app.last_match_history_message_id
        await self.launch()
        second = await self.play(20)
        app = self.app
        app.other_game["committed_result"] = app.build_match_history_teams_embed(
            winner="blue", actor=self.guild.staff.id, other=app.other_game).to_dict()
        app.save_queue_snapshot()
        self.guild.history.access = False
        await self.restart()
        self.assertIsNone(self.app.other_game)
        self.assertEqual(self.app.last_teams_message_id, second)
        self.assertEqual(list(self.app.pending_results), [str(first)])
        self.assertEqual(self.app.bot.voice_service.result.call_args.args[0]["id"], first)
        self.guild.history.access = True
        await self.restart()
        self.assertFalse(self.app.pending_results)
        self.app.bot.voice_service.result.assert_not_called()
        self.assertEqual(self.app.voice_game["id"], second)
        self.assertEqual(len(self.guild.history.posts), 2)
        self.assertTrue(app.match_history_ui.completed(self.guild.history.posts[history_id], f"PCL result {first}"))
        active = self.guild.history.posts[self.app.last_match_history_message_id]
        self.assertFalse(app.match_history_ui.completed(active, f"PCL result {second}"))

    async def complete(self, other=None):
        app = self.app
        ctx = self.guild.context(self.guild.history)
        target = other["teams_message"] if other else app.last_teams_message_id
        self.assertTrue(await app.apply_result(ctx, "blue", other=other))
        self.assertEqual(app.bot.voice_service.result.call_args.args[0]["id"], target)
        self.assertFalse(app.pending_results)
        payload = self.db.execute("SELECT payload FROM bot_queue_state WHERE id=1").fetchone()[0]
        self.assertEqual(json.loads(payload), json.loads(json.dumps(app.queue_snapshot())))

    async def test_first_finishes_first_and_slot_is_reusable(self):
        first = await self.play(10, testing=True)
        await self.launch()
        second = await self.play(20, testing=True)
        app = self.app
        preserved = deepcopy(app.voice_game)
        await self.complete(app.other_game)
        self.assertIsNone(app.other_game)
        self.assertEqual(app.voice_game, preserved)
        self.assertEqual(app.last_teams_message_id, second)
        self.assertEqual(tuple(app.player_queue), tuple(range(20, 30)))
        self.assertGreater(self.launcher(), second)
        await self.launch()
        self.assertEqual(app.other_game["teams_message"], second)
        self.assertNotEqual(app.game_number, app.other_game["game_number"])
        self.assertTrue(app.queue_message_id)
        await self.complete(app.other_game)
        self.assertFalse(app.player_queue)
        self.assertTrue(app.queue_message_id)
        self.assertIn(first, self.channel.posts)

    async def test_first_result_during_ready_check_does_not_restart_timer(self):
        await self.play(10, testing=True)
        await self.launch()
        app = self.app
        app.player_queue.update(self.roster(range(20, 30)))
        check = dict(panel=app.queue_message_id, mode=app.active_queue_type, roster=tuple(app.player_queue),
                     message=NS(id=52), deadline=1000, id="check", guild=self.guild.id, confirmed={21, 25})
        app.ready_check = check
        await self.complete(app.other_game)
        self.assertIs(app.ready_check, check)
        self.assertEqual(app.queue_message_id, check["panel"])
        self.assertEqual(tuple(app.player_queue), check["roster"])
        self.assertEqual(app.queue_snapshot()["ready"]["confirmed"], [21, 25])

    async def test_second_finishes_first_then_first_survives_restart(self):
        first = await self.play(10, testing=True)
        await self.launch()
        await self.play(20, testing=True)
        preserved = deepcopy(self.app.other_game)
        await self.complete()
        self.assertEqual(self.app.other_game, preserved)
        self.assertFalse(self.app.queue_locked)
        await self.restart()
        self.assertEqual(self.app.other_game["teams_message"], first)
        await self.complete(self.app.other_game)
        self.assertIsNone(self.app.other_game)
        self.assertIsNone(self.app.queue_message_id)
        await self.launch()
        self.assertTrue(self.app.queue_message_id)

    def staff_command(self, reply=None):
        ctx = self.guild.context(self.guild.history)
        ctx.message = NS(id=777, reference=NS(message_id=reply) if reply else None)
        ctx.send = AsyncMock()
        return ctx

    async def test_ambiguous_command_and_old_history_reply_never_score_another_game(self):
        app = self.app
        await self.play(10, testing=True)
        await self.launch()
        second = await self.play(20, testing=True)
        first_card = app.other_game["history_message"]
        app.apply_result = AsyncMock()
        with patch.object(app.match_posts, "private", AsyncMock()) as private:
            for reply in (None, 1234):
                await app.result.callback(self.staff_command(reply), "red")
            self.assertEqual(private.await_count, 2)
        app.apply_result.assert_not_awaited()
        await app.result.callback(self.staff_command(first_card), "blue")
        self.assertIs(app.apply_result.await_args.kwargs["other"], app.other_game)
        await app.result.callback(self.staff_command(app.last_match_history_message_id), "red")
        self.assertFalse(app.apply_result.await_args.kwargs)
        self.assertEqual(app.apply_result.await_count, 2)
        self.assertEqual(app.last_teams_message_id, second)

    async def test_pre_rotation_confirmation_and_swap_revision_are_game_specific(self):
        app = self.app
        await self.play(10, testing=True)
        card = app.last_match_history_message_id
        before = app.MatchResultConfirmView(card, "red")
        await self.launch()
        await self.play(20, testing=True)
        interaction = self.interaction(card)
        interaction.channel = self.guild.history
        app.apply_result = AsyncMock()
        await app.confirm_match_result(interaction, card, "red", before.revision)
        self.assertIs(app.apply_result.await_args.kwargs["other"], app.other_game)
        app.other_game["revision"] += 1
        await app.confirm_match_result(interaction, card, "red", before.revision)
        app.apply_result.assert_awaited_once()
        after = app.MatchResultConfirmView(card, "red")
        self.assertEqual(after.revision, app.other_game["revision"])

    async def test_clear_by_reply_refunds_only_that_game_and_rejects_stale_reply(self):
        app = self.app
        await self.play(10, testing=True)
        await self.launch()
        await self.play(20, testing=True)
        old = app.other_game
        ctx = self.staff_command(old["history_message"])
        prior = deepcopy(app.queue_snapshot())
        await app.clearqueue.callback(ctx)
        self.assertIsNone(app.other_game)
        app.refund_active_betting.assert_awaited_once_with("Match cancelled.", other=old)
        await app.clearqueue.callback(ctx)
        app.refund_active_betting.assert_awaited_once()
        prior["other_game"] = None
        self.assertEqual(app.queue_snapshot(), prior)

    async def test_pending_riot_game_blocks_rotation(self):
        await self.play(10)
        # The website service may still restore a saved code after auto-results are disabled.
        self.app.riot = NS(enabled=lambda: False, pending_game=lambda: {"status": "pending"})
        await self.launch()
        self.assertIsNone(self.app.other_game)
        self.assertEqual(self.app.queue_message_id, self.first_panel)
