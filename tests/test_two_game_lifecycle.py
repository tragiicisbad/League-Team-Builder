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
from urllib.parse import quote

import discord
import queue_ranks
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
        self.real_panel_ranks = app.panel_ranks
        app.panel_ranks = AsyncMock(return_value={})
        self.real_start = app.start_ready_check
        app.start_ready_check = AsyncMock()
        app.open_betting_for_current_match = AsyncMock()
        app.refund_active_betting = AsyncMock()

        def balanced(players):
            rows = [dict(p, assigned_role=role) for p, role in zip(players, list(app.ROLES) * 2)]
            return rows[:5], rows[5:], 0, 0, 0

        self.real_balance = app.find_balanced_teams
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

    async def confirm_open(self, start=10):
        """Exercise the actual ten confirmations, including the automatic handoff."""
        app = self.app
        app.find_balanced_teams = self.real_balance
        players = self.roster(range(start, start + 10))
        for i, player in enumerate(players.values()):
            player.update(primary_role=app.ROLES[i % 5], secondary_role=app.ROLES[(i + 1) % 5],
                          third_role=app.ROLES[(i + 2) % 5])
        app.player_queue.update(players)
        await self.real_start(self.channel)
        check = app.ready_check
        self.assertIsNotNone(check)
        for uid in tuple(app.player_queue):
            self.assertTrue(await app.confirm_ready(check, uid))
        self.assertEqual(len(check["confirmed"]), 10)
        return check["task"]

    def assert_scoring_card(self, teams_id, history_id, *, testing=False):
        ui = self.app.pcl_ui
        card = self.guild.history.posts[history_id]
        self.assertTrue(ui.marked(card, f"PCL result {teams_id}"))
        buttons = [c["custom_id"] for c in ui.walk(ui.components(card))
                   if c.get("type") == 2 and not c.get("disabled")]
        expected = ["pcl_match_result_blue", "pcl_match_result_red"]
        if not testing:
            expected.insert(0, "pcl_lobby_host")
        self.assertEqual(buttons, expected)

    def team_posts(self):
        return [p.id for p in self.channel.posts.values()
                if p.author.id == self.guild.me.id and p.embeds and "PCL Match Ready" in p.embeds[0].title]

    async def test_final_team_searches_follow_each_game_and_staff_swap(self):
        app = self.app
        app.panel_ranks = self.real_panel_ranks
        self.enterContext(patch.object(queue_ranks, "_cache", {}))
        self.enterContext(patch.object(queue_ranks, "draft_snapshot", AsyncMock(return_value={})))
        app.approved_profile_urls = lambda ids: {uid: f"https://op.gg/lol/summoners/na/Slot{uid}-NA1" for uid in ids}

        def check(post, teams):
            card = self.channel.posts[post].embeds[0]
            self.assertEqual(card.description.count("/multisearch/na?"), 2)
            for side, team in zip(("Blue", "Red"), teams):
                players = sorted(team, key=lambda player: app.ROLES.index(player["assigned_role"]))
                ids = ",".join(f"Slot{player['discord_id']}#NA1" for player in players)
                self.assertIn(f"{side} Multi-OP.GG](https://op.gg/lol/multisearch/na?summoners={quote(ids)})",
                              card.description)

        app.active_queue_type = "captains"
        app.player_queue.update(self.roster(range(10, 20)))
        draft = app.captain_draft = app.CaptainDraftView(self.channel)
        self.addCleanup(draft.stop)
        draft.captains = [10, 15]
        draft.assignments = [dict(zip(app.ROLES, range(uid, uid + 5))) for uid in draft.captains]
        draft.teams = [list(t.values()) for t in draft.assignments]
        draft.confirmed = [True, True]
        await app.generate_teams(self.guild.context(self.channel), drafted=draft)
        draft.completed = True
        first = app.last_teams_message_id
        check(first, (app.last_blue_team, app.last_red_team))
        await self.launch()
        second = await self.play(30)
        check(second, (app.last_blue_team, app.last_red_team))
        original = self.channel.posts[second].embeds[0].to_dict()
        self.assertTrue(await app.swap_players(self.guild.context(self.channel), "12", "17", react=False))
        check(first, (app.other_game["blue"], app.other_game["red"]))
        self.assertEqual(original, self.channel.posts[second].embeds[0].to_dict())
        self.assertEqual(len(self.team_posts()), 2)

    async def test_open_lost_team_send_reply_adopts_original_after_restart(self):
        send = self.channel.send
        published = []
        self.app.panel_ranks.return_value = {uid: " — [Diamond II](https://example.org/" + "x"*150 + ")"
                                             for uid in range(10, 20)}

        async def lose_reply(**payload):
            post = await send(**payload)
            if "PCL Match Ready" in getattr(payload.get("embed"), "title", ""):
                published.append(post.id)
                # A more recent copy posted by someone else cannot own the match.
                copy = await send(**payload)
                copy.author = self.guild.staff
                raise OSError("Discord accepted teams but the response was lost")
            return post

        with patch.object(self.channel, "send", side_effect=lose_reply):
            task = await self.confirm_open()
            await task
        self.assertEqual(len(published), 1)
        await self.app.flush_queue_snapshot()
        await self.restart()
        app = self.app
        self.assertEqual(self.team_posts(), published)
        self.assertEqual(app.last_teams_message_id, published[0])
        self.assertTrue(app.queue_locked)
        self.assertIsNone(app.ready_check)
        self.assertEqual(len(self.guild.history.posts), 1)
        self.assert_scoring_card(published[0], app.last_match_history_message_id)

    async def test_open_legacy_lock_only_adopts_matching_assignments(self):
        app = self.app
        await self.play(10)
        original = self.channel.posts[app.last_teams_message_id]
        # A legacy snapshot from before the ID was stored carries no send intent.
        state = app.queue_snapshot()
        state.update(teams_message=None, teams_channel=None, history_message=None, history_channel=None)
        state.pop("pending_team_post")
        self.db.execute("UPDATE bot_queue_state SET payload=? WHERE id=1", (json.dumps(state),))
        self.guild.history.posts.clear()
        original_embed = original.embeds[0]
        changed = deepcopy(original_embed)
        first = changed.fields[0]
        changed.set_field_at(0, name=first.name, value=first.value.replace("<@10>", "<@99>"))
        original.embeds = [changed]
        await self.restart()
        self.assertIsNone(self.app.last_teams_message_id)
        self.assertFalse(self.guild.history.posts)
        del self.channel.posts[original.id]
        await self.app.retry_missing_match_posts()
        self.assertFalse(self.team_posts())
        original.embeds = [original_embed]
        self.channel.posts[original.id] = original
        await self.app.retry_missing_match_posts()
        self.assertEqual(self.app.last_teams_message_id, original.id)
        self.assert_scoring_card(original.id, self.app.last_match_history_message_id)

    async def test_button_uses_bot_owned_channel_for_team_post(self):
        app = self.app
        app.queue_test_mode = True
        app.player_queue.update(self.roster(range(10, 20)))
        interaction = self.interaction(app.queue_message_id)
        await app.teams.callback(app.InteractionResultContext(interaction))
        interaction.followup.send.assert_not_awaited()
        self.assertEqual(self.team_posts(), [app.last_teams_message_id])
        self.assert_scoring_card(app.last_teams_message_id, app.last_match_history_message_id, testing=True)

    async def test_open_ambiguous_team_posts_never_bind_or_repost(self):
        send = self.channel.send

        async def duplicate(**payload):
            post = await send(**payload)
            if "PCL Match Ready" in getattr(payload.get("embed"), "title", ""):
                await send(**payload)
                raise OSError("Two matching team posts without a receipt")
            return post

        with patch.object(self.channel, "send", side_effect=duplicate):
            task = await self.confirm_open()
            await task
        await self.restart()
        await self.app.retry_missing_match_posts()
        self.assertEqual(len(self.team_posts()), 2)
        self.assertTrue(self.app.queue_locked)
        self.assertIsNone(self.app.last_teams_message_id)
        self.assertFalse(self.guild.history.posts)

    async def test_open_failed_send_waits_for_readable_history_before_reposting(self):
        send = self.channel.send

        async def offline(**payload):
            if "PCL Match Ready" in getattr(payload.get("embed"), "title", ""):
                raise OSError("Discord did not accept teams")
            return await send(**payload)

        denied = discord.Forbidden(NS(status=403, reason="denied"), "denied")
        with patch.object(self.channel, "history", side_effect=denied):
            with patch.object(self.channel, "send", side_effect=offline):
                task = await self.confirm_open()
                await task
            await self.app.retry_missing_match_posts()
            self.assertIsNone(self.app.last_teams_message_id)
            self.assertFalse(self.team_posts())
            self.assertFalse(self.guild.history.posts)
            ctx = self.staff_command()
            await self.app.unlockqueue.callback(ctx)
            await self.app.setqueuetime.callback(ctx, "5m")
            self.assertTrue(self.app.queue_locked)
            self.assertIsNone(self.app.queue_expire_at)
        self.app.panel_ranks.return_value = queue_ranks.PanelLabels(
            {}, {i: f"https://op.gg/lol/summoners/na/Recovered{i}-NA1" for i in range(10, 20)})
        await self.app.retry_missing_match_posts()
        await self.app.retry_missing_match_posts()
        self.assertEqual(self.team_posts(), [self.app.last_teams_message_id])
        recovered = self.channel.posts[self.app.last_teams_message_id].embeds[0]
        self.assertEqual(recovered.description.count("/multisearch/na?"), 2)
        self.assertEqual(len(self.guild.history.posts), 1)
        self.assert_scoring_card(self.app.last_teams_message_id, self.app.last_match_history_message_id)

    async def test_open_interrupted_audit_already_has_durable_team_id(self):
        auditing = asyncio.Event()

        async def hold_audit(*args, **kwargs):
            auditing.set()
            await asyncio.Event().wait()

        with patch("staff_audit.observed", side_effect=hold_audit):
            task = await self.confirm_open()
            try:
                await asyncio.wait_for(auditing.wait(), 3)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        # Simulate a worker exit. No later flush can rescue the checkpoint.
        payload = self.db.execute("SELECT payload FROM bot_queue_state WHERE id=1").fetchone()[0]
        saved = json.loads(payload)
        teams_id = self.app.last_teams_message_id
        self.assertIn(teams_id, self.channel.posts)
        self.assertEqual(saved["teams_message"], teams_id)
        self.assertIsNone(saved.get("ready"))
        await self.restart()
        self.assertEqual(self.app.last_teams_message_id, teams_id)
        self.assertEqual(len(self.guild.history.posts), 1)
        self.assert_scoring_card(teams_id, self.app.last_match_history_message_id)

    async def test_open_history_send_failure_retries_only_the_missing_game(self):
        app = self.app
        first = await self.play(10)
        first_card = app.last_match_history_message_id
        await self.launch()
        with patch.object(self.guild.history, "send", side_effect=OSError("offline")) as send:
            task = await self.confirm_open(20)
            await task
            send.assert_awaited()
        second = app.last_teams_message_id
        self.assertEqual(list(self.guild.history.posts), [first_card])
        await app.retry_missing_match_posts()
        await app.retry_missing_match_posts()
        self.assertEqual(len(self.guild.history.posts), 2)
        self.assertEqual(app.other_game["history_message"], first_card)
        self.assert_scoring_card(first, first_card)
        self.assert_scoring_card(second, app.last_match_history_message_id)

    async def test_open_lost_history_reply_reuses_exact_card(self):
        send = self.guild.history.send

        async def lose_reply(**payload):
            await send(**payload)
            raise OSError("Discord accepted history but the response was lost")

        with patch.object(self.guild.history, "send", side_effect=lose_reply):
            task = await self.confirm_open()
            await task
        self.assertEqual(len(self.guild.history.posts), 1)
        original = next(iter(self.guild.history.posts))
        await self.app.retry_missing_match_posts()
        await self.app.retry_missing_match_posts()
        self.assertEqual(list(self.guild.history.posts), [original])
        self.assertEqual(self.app.last_match_history_message_id, original)
        self.assert_scoring_card(self.app.last_teams_message_id, original)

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

    async def participant_vote(self, uid, card, winner):
        click = self.interaction(card)
        click.channel = self.guild.history
        click.channel_id = self.guild.history.id
        click.user = NS(id=uid, guild_permissions=NS(administrator=False), roles=[], bot=False)
        controller = self.app.MatchResultView()
        try:
            await controller.choose(click, winner)
        finally:
            controller.stop()
        return click

    def mock_result_writer(self):
        app = self.app
        async def finish(ctx, winner, *, other=None):
            # Exercise the same message, lock and dispatch path; the PostgreSQL
            # acceptance separately tests the actual result/coin transaction.
            card = app.build_match_history_teams_embed(winner=winner, actor=ctx.author.id, other=other)
            await app.finish_match(ctx.guild, card, other=other)
            return True
        app.apply_result = AsyncMock(side_effect=finish)
        return app.apply_result

    def queue_ping_roles(self):
        self.guild.roles = [
            NS(name="Verified", id=111, mention="<@&111>"),
            NS(name="cHuDs", id=222, mention="<@&222>"),
        ]

    def assert_queue_pings(self, sender, expected):
        from discord.http import handle_message_parameters
        seen = []
        for call in sender.await_args_list:
            payload = call.kwargs
            if "view" not in payload:
                continue
            with handle_message_parameters(view=payload["view"],
                                           allowed_mentions=payload["allowed_mentions"]) as params:
                allowed = params.payload["allowed_mentions"]
                self.assertEqual(allowed["parse"], [])
                self.assertFalse(allowed.get("users"))
                self.assertFalse(allowed.get("replied_user"))
                roles = allowed.get("roles", [])
                if roles:
                    self.assertEqual(len(roles), 1)
                    self.assertIsInstance(roles[0], int)
                    self.assertIn(f"<@&{roles[0]}>", str(params.payload["components"]))
                    other = 222 if roles[0] == 111 else 111
                    self.assertNotIn(f"<@&{other}>", str(params.payload["components"]))
                    seen.extend(roles)
        self.assertEqual(seen, expected)

    async def test_queue_ping_all_modes_and_repost(self):
        app = self.app
        self.queue_ping_roles()
        for mode in app.QUEUE_TYPES:
            with self.subTest(mode=mode):
                await app.delete_queue_message()
                with patch.object(self.channel, "send", wraps=self.channel.send) as send:
                    await self.launch(mode)
                    await app.update_queue_message()
                    await app.create_queue_message(self.channel, replace_existing=True)
                    self.assert_queue_pings(send, [222 if mode == "emerald" else 111])

    async def test_queue_ping_missing_or_duplicate_role_never_falls_back(self):
        app = self.app
        self.queue_ping_roles()
        verified, chuds = self.guild.roles
        for mode, roles in (
            ("emerald", [verified]),
            ("emerald", [verified, chuds, NS(name="Chuds", id=333, mention="<@&333>")]),
            ("open", [chuds]),
            ("diamond", [chuds, verified, NS(name="verified", id=444, mention="<@&444>")]),
        ):
            with self.subTest(mode=mode, roles=roles):
                await app.delete_queue_message()
                self.guild.roles = roles
                with patch.object(self.channel, "send", wraps=self.channel.send) as send:
                    await self.launch(mode)
                    self.assertIsNotNone(app.queue_message_id)
                    self.assert_queue_pings(send, [])

    async def test_queue_ping_queuepost_and_unannounced_recovery(self):
        app = self.app
        self.queue_ping_roles()
        await app.delete_queue_message()
        with patch.object(self.channel, "send", wraps=self.channel.send) as send:
            await app.create_queue_message(self.channel, replace_existing=True)
            self.assert_queue_pings(send, [111])
        await app.delete_queue_message()
        app.active_queue_type = "emerald"
        with patch.object(self.channel, "send", wraps=self.channel.send) as send:
            await app.create_queue_message(self.channel, replace_existing=True)
            self.assert_queue_pings(send, [222])
        await app.delete_queue_message()
        app.player_queue.update(self.roster([10]))
        with patch.object(self.channel, "send", wraps=self.channel.send) as send:
            await app.create_queue_message(self.channel, replace_existing=False)
            self.assert_queue_pings(send, [])
        await app.delete_queue_message()
        with patch.object(self.channel, "send", wraps=self.channel.send) as send:
            await app.create_queue_message(self.channel, replace_existing=True)
            self.assert_queue_pings(send, [])
        # Lost panel replacement and restart are silent, even though roles exist.
        del self.channel.posts[app.queue_message_id]
        with patch.object(self.channel, "send", wraps=self.channel.send) as send:
            await app.update_queue_message()
            await app.flush_queue_snapshot()
            await self.restart()
            self.assert_queue_pings(send, [])

    async def test_queue_ping_second_game_preserves_existing_votes(self):
        app = self.app
        self.queue_ping_roles()
        first = await self.play(10)
        card = app.last_match_history_message_id
        await self.participant_vote(10, card, "blue")
        with patch.object(self.channel, "send", wraps=self.channel.send) as send:
            await self.launch("emerald")
            await app.update_queue_message()
            await self.launch("open")  # Both games already occupied.
            self.assert_queue_pings(send, [222])
        self.assertEqual(app.other_game["teams_message"], first)
        self.assertIn("1/7", app.pcl_ui.text(self.guild.history.posts[card]))
        self.assertEqual(app.active_queue_type, "emerald")

    async def test_participant_quorum_isolated_persistent_and_single_dispatch(self):
        app = self.app
        first = await self.play(10)
        card = app.last_match_history_message_id
        for uid in (10, 11, 12, 10):  # repeated click never adds a vote
            await self.participant_vote(uid, card, "blue")
        self.assertIn("3/7", app.pcl_ui.text(self.guild.history.posts[card]))
        await self.launch()
        second = await self.play(20)
        second_card = app.last_match_history_message_id
        await self.participant_vote(20, second_card, "red")
        denied = await self.participant_vote(20, card, "blue")
        denied.response.send_message.assert_awaited_once()
        await self.restart()
        app = self.app
        self.assertEqual(app.other_game["teams_message"], first)
        self.assertIn("3/7", app.pcl_ui.text(self.guild.history.posts[card]))
        self.assertIn("🔴 1/7", app.pcl_ui.text(self.guild.history.posts[second_card]))
        writer = self.mock_result_writer()
        for uid in (13, 14, 15):
            await self.participant_vote(uid, card, "blue")
        await self.participant_vote(16, card, "red")
        writer.assert_not_awaited()
        await asyncio.gather(self.participant_vote(16, card, "blue"),
                             self.participant_vote(17, card, "blue"))
        writer.assert_awaited_once()
        self.assertEqual(writer.await_args.args[1], "blue")
        self.assertEqual(writer.await_args.kwargs["other"]["teams_message"], first)
        self.assertIsNone(app.other_game)
        self.assertEqual(app.last_teams_message_id, second)
        self.assertIn("Confirmed by 7 match participants", app.pcl_ui.text(self.guild.history.posts[card]))
        self.assertIn("🔴 1/7", app.pcl_ui.text(self.guild.history.posts[second_card]))
        self.assertNotIn(str(first), str(app.queue_snapshot()["result_votes"]))
        await self.participant_vote(18, card, "red")
        writer.assert_awaited_once()

    async def test_participant_votes_reset_on_revision_and_staff_can_confirm(self):
        app = self.app
        await self.play(10)
        card = app.last_match_history_message_id
        await self.participant_vote(10, card, "red")
        self.assertIn("🔴 1/7", app.pcl_ui.text(self.guild.history.posts[card]))
        app.match_revision += 1
        app.save_queue_snapshot()
        await app.sync_history(self.guild)
        self.assertIn("🔴 0/7", app.pcl_ui.text(self.guild.history.posts[card]))
        self.assertFalse(app.queue_snapshot()["result_votes"])
        with patch("result_votes.prediction_pending", return_value=True):
            blocked = await self.participant_vote(10, card, "blue")
            self.assertIn("predictions close", blocked.followup.send.await_args.args[0])
        self.assertFalse(app.queue_snapshot()["result_votes"])
        writer = self.mock_result_writer()
        staff = self.interaction(card)
        staff.channel = self.guild.history
        await app.confirm_match_result(staff, card, "red")
        writer.assert_awaited_once()
        self.assertNotIn("Confirmed by 7 match participants", app.pcl_ui.text(self.guild.history.posts[card]))

    async def test_durable_seventh_vote_recovers_once_after_restart(self):
        import result_votes
        app = self.app
        match = await self.play(10)
        card = app.last_match_history_message_id
        for uid in range(10, 16):
            await self.participant_vote(uid, card, "red")
        # Simulate a crash after the seventh vote was saved, before dispatch.
        with patch("result_votes.dispatch", new_callable=AsyncMock, return_value=False):
            await self.participant_vote(16, card, "red")
        self.assertEqual(result_votes.consensus(next(iter(app.queue_snapshot()["result_votes"].values()))), "red")
        await self.restart()
        writer = self.mock_result_writer()
        await self.app.retry_missing_match_posts()
        await self.app.retry_missing_match_posts()
        writer.assert_awaited_once()
        self.assertIn(str(match), self.app.pcl_ui.text(self.guild.history.posts[card]))
        self.assertIn("Confirmed by 7 match participants", self.app.pcl_ui.text(self.guild.history.posts[card]))

    async def test_test_roster_cannot_vote(self):
        await self.play(10, testing=True)
        card = self.app.last_match_history_message_id
        voter = await self.participant_vote(10, card, "red")
        voter.response.send_message.assert_awaited_once()
        self.assertFalse(self.app.queue_snapshot()["result_votes"])

    async def test_participant_tie_does_not_record(self):
        app = self.app
        await self.play(10)
        card = app.last_match_history_message_id
        writer = self.mock_result_writer()
        for uid in range(10, 20):
            await self.participant_vote(uid, card, "blue" if uid < 15 else "red")
        writer.assert_not_awaited()
        self.assertIn("🔵 5/7 • 🔴 5/7", app.pcl_ui.text(self.guild.history.posts[card]))
        await self.participant_vote(15, card, "blue")
        writer.assert_not_awaited()
        await self.participant_vote(16, card, "blue")
        writer.assert_awaited_once()
