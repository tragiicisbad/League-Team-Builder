"""Exercise real staff controls without contacting Discord or PostgreSQL."""
import unittest
from unittest.mock import AsyncMock, call, patch

import discord
import staff_audit
import staff_dashboard as sd
import staff_dashboard_queue as games
from staff_dashboard_views import Page
import test_staff_dashboard_lifecycle as lifecycle


class TwoGameDashboard(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await lifecycle.GameActions.asyncSetUp(self)
        self.a.game_number = 2
        self.a.last_match_history_channel_id = 54
        self.a.last_match_history_message_id = 222
        self.a.other_game = dict(game_number=1, teams_message=101, teams_channel=8,
                                 history_channel=54, history_message=111, revision=3, locked=True,
                                 queue_type="open", blue=self.a.last_blue_team, red=self.a.last_red_team)
        self.a.flush_results = AsyncMock()
        self.a.sync_history = AsyncMock(return_value=True)
        self.a.pending_results = {}
        self.s.open = AsyncMock()

    async def matches(self):
        page = Page(self.s, self.g, 6, "Matches")
        await games.matches(page, lifecycle.interaction())
        return page

    async def test_home_reports_both_games_and_missing_history(self):
        self.a.queue_snapshot_restored = True
        self.a.other_game["history_problem"] = True
        self.s.bot.is_ready = lambda: True
        with patch.object(sd.store, "summary", return_value={}), patch.object(sd.seasonal, "scope"), \
                patch("staff_dashboard_diagnostics.workers", return_value={}):
            model = await sd.overview(self.s, self.g, {})
        self.assertIn("Game #2 • Match active", model.details["Queue"])
        self.assertIn("Game #1 • Match active", model.details["Queue"])
        self.assertIn(("Repair match-history", 1, "Matches"), model.alerts)

    async def test_history_links_and_repair_both(self):
        page = await self.matches()
        wire = str(page.layout.to_components())
        for number, mid in ((1, 111), (2, 222)):
            self.assertIn(f"Game #{number} · Result", wire)
            self.assertIn(f"https://discord.com/channels/1/54/{mid}", wire)
        repair = next(b for b in page.children if getattr(b, "label", "") == "Repair result posts")
        await repair.callback(lifecycle.interaction())
        self.assertEqual(self.a.sync_history.await_args_list, [
            call(self.g), call(self.g, other=self.a.other_game)])
        self.a.record_result.assert_not_awaited()

    async def test_history_of_only_active_game_visible_during_signup(self):
        self.a.last_teams_message_id = None
        self.a.queue_locked = False
        self.a.player_queue = {}
        page = await self.matches()
        wire = str(page.layout.to_components())
        self.assertIn("https://discord.com/channels/1/54/111", wire)
        self.assertNotIn("https://discord.com/channels/1/54/222", wire)
        repair = next(b for b in page.children if getattr(b, "label", "") == "Repair result post")
        await repair.callback(lifecycle.interaction())
        self.a.sync_history.assert_awaited_once_with(self.g, other=self.a.other_game)

    async def test_stale_clear_and_repair_are_rejected(self):
        page = await self.matches()
        confirm = await lifecycle.GameActions.button(self, "Clear")
        self.assertIn("Clear Game #2", str(confirm.to_components()))
        self.a.other_game["revision"] += 1
        await lifecycle.confirm_button(confirm).callback(lifecycle.interaction())
        self.a.clear_5v5_queue_state_unlocked.assert_not_awaited()
        self.a.other_game = None
        repair = next(b for b in page.children if getattr(b, "label", "") == "Repair result posts")
        await repair.callback(lifecycle.interaction())
        self.a.flush_results.assert_not_awaited()
        self.a.sync_history.assert_not_awaited()

    async def test_swap_pins_selected_match_even_for_identical_test_rosters(self):
        page = await self.matches()
        self.a.swap_players = AsyncMock(return_value=True)
        for number, mid in ((1, 101), (2, self.a.last_teams_message_id)):
            selector = next(b for b in page.children if isinstance(b, discord.ui.Select)
                            and b.placeholder.startswith(f"Game #{number}"))
            selector._values = ["1", "6"]
            interaction = lifecycle.interaction()
            await selector.callback(interaction)
            confirm = interaction.edit_original_response.await_args.kwargs["view"]
            self.assertIn(f"Match {mid}", str(confirm.to_components()))
            await lifecycle.confirm_button(confirm).callback(lifecycle.interaction())
            self.assertEqual(self.a.swap_players.await_args.kwargs, dict(react=False, match_id=mid))

    async def test_rollback_cannot_displace_a_game_or_signup(self):
        self.a.last_teams_message_id = None
        self.a.queue_locked = False
        last = dict(match_id=10, successor=(22, tuple(self.a.player_queue), (11,)))
        self.assertFalse(games.reversible(self.a, last))
        last["other"], self.a.other_game = self.a.other_game, None
        self.assertFalse(games.reversible(self.a, last))
        self.a.queue_message_id = None
        self.a.player_queue = self.a.waitlist_queue = {}
        last["successor"] = (None, (), ())
        self.assertTrue(games.reversible(self.a, last))

    def test_audit_undo_waits_for_last_active_game(self):
        self.a.last_blue_team = self.a.last_red_team = []
        self.assertTrue(staff_audit.busy(self.a))
        self.a.other_game = None
        self.assertFalse(staff_audit.busy(self.a))
