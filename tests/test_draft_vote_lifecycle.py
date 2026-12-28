"""Run ready, format vote, match publication and restart without external services."""
import asyncio
from copy import deepcopy
from functools import partial
from time import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import captain_auction
import test_two_game_lifecycle as lifecycle
import website_draft
from test_draft_projection import lobby


YES = "Yes, switch"
NO = "No, keep draft"
CONFIRM = "Confirm Open Queue"
SWITCH = "Admin · Switch"
SKIP = "Admin · Skip"


def lineup(team):
    return [(p["discord_id"], p["assigned_role"], p["role_ratings"][p["assigned_role"]], p["lane_cap"])
            for p in team]


class DraftVoteLifecycle(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bidding = self.enterContext(patch("captain_auction.bidding_enabled", return_value=False))
        self.enterContext(patch("profile_accounts.approved_profile_urls", return_value={}))
        self.enterContext(patch("draft_ranks.draft_snapshot", new_callable=AsyncMock, return_value={}))
        self.sim = sim = lifecycle.TwoGameLifecycle()
        sim.addCleanup = self.addCleanup
        await sim.asyncSetUp()
        self.app = app = sim.app
        sim.guild.me.bot = True
        sim.guild.staff.guild = sim.guild
        sim.guild.staff.bot = False
        sim.guild.staff.roles = []
        sim.guild.owner_id = 98
        app.bot.get_emoji = lambda uid: None
        app.bot._connection = Mock()
        app.captain_participation = lambda ids: [list(ids), list(ids)]
        app.captain_ratings = lambda roster: {u: p["rating"] for u, p in roster.items()}
        app.CaptainDraftView.choose_pair = staticmethod(lambda pairs: pairs[0])

    def button(self, label):
        # Exercise the actual control ID serialized into this public message.
        ui = self.app.pcl_ui
        ids = [c["custom_id"] for c in ui.walk(ui.components(self.d.message))
               if c.get("label") == label and not c.get("disabled")]
        self.assertEqual(len(ids), 1, (label, ui.text(self.d.message)))
        return next(b for b in self.d.children if b.custom_id == ids[0])

    async def click(self, uid, action):
        i = self.sim.interaction(self.d.message.id)
        i.message = self.d.message
        if uid != self.sim.guild.staff.id:
            i.user = SimpleNamespace(id=uid, roles=[], guild_permissions=SimpleNamespace(administrator=False))
        i.edit_original_response = AsyncMock(side_effect=i.message.edit)
        button = self.button(action) if isinstance(action, str) else action
        await asyncio.wait_for(button.callback(i), timeout=5)
        return i

    async def open_vote(self, *, bid=False):
        sim, app = self.sim, self.app
        self.bidding.return_value = bid
        app.find_balanced_teams = sim.real_balance
        roster, captains = lobby()
        # Do not collide with the test server's bot account.
        app.player_queue.update({uid + 20: dict(p, discord_id=uid + 20) for uid, p in roster.items()})
        self.captains = [uid + 20 for uid in captains]
        app.active_queue_type = "captains"
        await sim.real_start(sim.channel)
        check = app.ready_check
        self.assertIsNotNone(check)
        for uid in tuple(app.player_queue):
            self.assertTrue(await app.confirm_ready(check, uid))
        await asyncio.wait_for(check["task"], 5)
        self.assertIsNone(app.ready_check)
        self.d = d = app.captain_draft
        self.addCleanup(d.stop)
        if bid:
            with patch.object(captain_auction, "wallet", return_value=100):
                await self.click(self.captains[0], "Bid 30")
            d.auction_task.cancel()
            await asyncio.gather(d.auction_task, return_exceptions=True)
            d.auction["end"] = d.auction["limit"] = time() - 1
            await asyncio.wait_for(captain_auction.close_at_deadline(d), 3)
            self.assertEqual(captain_auction.leader(d.auction), [self.captains[0], 30])
        self.assertEqual(d.captains, self.captains)
        await self.click(self.captains[0], "Start Draft")
        self.assertIsNotNone(d.format_vote)
        self.priority = d.priority_captain
        self.assertIn(self.priority, self.captains)
        self.assertFalse(website_draft.active(d))
        self.assertEqual([b.label for b in d.children], [YES, NO, SWITCH, SKIP])
        self.assertNotIn("choose first pick", app.pcl_ui.text(d.message).lower())
        self.assertNotIn("won the draw", app.pcl_ui.text(d.message).lower())
        self.assertFalse(app.queue_locked)
        return d.format_vote.offer

    async def cast(self, yes):
        for index, uid in enumerate(tuple(self.app.player_queue)):
            await self.click(uid, YES if index < yes else NO)
        self.assertEqual(self.app.active_queue_type, "captains")
        self.assertFalse(self.app.queue_locked)

    async def test_admin_switch_without_ballots_uses_preview_once(self):
        sim, app = self.sim, self.app
        offer = await self.open_vote(bid=True)
        vote = self.d.format_vote
        expected = [lineup(offer.blue), lineup(offer.red)]
        app.waitlist_queue.update(sim.roster([55, 53]))
        self.assertFalse(await app.generate_teams(sim.guild.context(sim.channel), open_vote=self.d))
        switch = self.button(SWITCH)
        await asyncio.gather(*(self.click(sim.guild.staff.id, switch) for _ in range(2)))
        self.assertEqual(vote.ballots, {})
        self.assertFalse(vote.confirming)
        self.assertTrue(app.queue_locked)
        self.assertIsNone(app.captain_draft)
        self.assertEqual(app.active_queue_type, "open")
        self.assertEqual([lineup(app.last_blue_team), lineup(app.last_red_team)], expected)
        for player in app.last_blue_team + app.last_red_team:
            self.assertNotIn("draft_captain", player)
            self.assertNotIn("captain_price", player)
        self.assertEqual(tuple(app.waitlist_queue), (55, 53))
        self.assertEqual(sim.team_posts(), [app.last_teams_message_id])
        self.assertEqual(len(sim.guild.history.posts), 1)
        app.open_betting_for_current_match.assert_awaited_once()
        decision = app.pcl_ui.text(self.d.message).lower()
        self.assertIn("admin", decision)
        self.assertIn("open queue", decision)
        self.assertNotIn("6 yes", decision)
        await sim.launch("captains")
        self.assertEqual(tuple(app.player_queue), (55, 53))
        self.assertEqual(app.other_game["queue_type"], "open")

    async def test_admin_skip_keeps_draw_bid_and_retires_both_override_buttons(self):
        await self.open_vote(bid=True)
        vote = self.d.format_vote
        await self.click(self.captains[0], YES)
        switch, skip = self.button(SWITCH), self.button(SKIP)
        await self.click(self.sim.guild.staff.id, skip)
        await self.click(self.sim.guild.staff.id, switch)
        await self.click(self.sim.guild.staff.id, skip)
        self.assertEqual(vote.ballots, {self.captains[0]: True})
        self.assertIsNone(self.d.format_vote)
        self.assertEqual(self.d.captains, self.captains)
        self.assertEqual(self.d.priority_captain, self.priority)
        self.assertEqual(captain_auction.leader(self.d.saved["auction"]), [self.captains[0], 30])
        self.assertEqual(self.app.active_queue_type, "captains")
        self.assertFalse(self.app.queue_locked)
        self.assertFalse(self.sim.team_posts())
        self.app.open_betting_for_current_match.assert_not_awaited()
        decision = self.app.pcl_ui.text(self.d.message).lower()
        self.assertIn("admin", decision)
        self.assertIn("captains draft", decision)
        await self.click(self.priority, "Blue Side")
        self.button("Draft a player")

    async def test_admin_skip_after_pass_prevents_stale_confirmation(self):
        await self.open_vote()
        await self.cast(6)
        self.assertEqual([b.label for b in self.d.children], [CONFIRM, SKIP])
        confirm = self.button(CONFIRM)
        await self.click(self.sim.guild.staff.id, SKIP)
        await self.click(self.captains[0], confirm)
        self.assertIsNone(self.d.format_vote)
        self.assertEqual(self.d.priority_captain, self.priority)
        self.button("First Pick")
        self.assertFalse(self.app.queue_locked)
        self.assertFalse(self.sim.team_posts())

    async def test_admin_switch_tournament_failure_returns_to_original_draft(self):
        app = self.app
        await self.open_vote(bid=True)
        vote = self.d.format_vote
        app.riot.enabled = lambda: True
        app.riot.RiotError = RuntimeError
        app.riot.create_game = AsyncMock(side_effect=RuntimeError("simulated setup failure"))
        await self.click(self.sim.guild.staff.id, SWITCH)
        app.riot.create_game.assert_awaited_once()
        self.assertFalse(vote.confirming)
        self.assertIsNone(self.d.format_vote)
        self.assertIs(app.captain_draft, self.d)
        self.assertEqual(app.active_queue_type, "captains")
        self.assertEqual(self.d.priority_captain, self.priority)
        self.assertEqual(captain_auction.leader(self.d.auction), [self.captains[0], 30])
        self.button("First Pick")
        self.assertFalse(app.queue_locked)
        self.assertFalse(self.sim.team_posts())
        self.assertFalse(self.sim.guild.history.posts)
        app.open_betting_for_current_match.assert_not_awaited()

    async def test_admin_switch_in_second_game_leaves_first_game_untouched(self):
        app, sim = self.app, self.sim
        await sim.play(100)
        await sim.launch("captains")
        before = deepcopy(app.other_game)
        self.assertTrue(before)
        await self.open_vote()
        await self.click(sim.guild.staff.id, SWITCH)
        self.assertTrue(app.queue_locked)
        self.assertEqual(app.active_queue_type, "open")
        self.assertEqual(app.other_game, before)
        self.assertEqual(len(sim.team_posts()), 2)
        self.assertEqual(len(sim.guild.history.posts), 2)

    async def test_confirm_uses_preview_once_and_retains_waitlist_across_restart(self):
        sim, app = self.sim, self.app
        offer = await self.open_vote(bid=True)
        expected = [lineup(offer.blue), lineup(offer.red)]
        # These users joined Captains. They are waiting for the next game.
        app.waitlist_queue.update(sim.roster([55, 53]))
        await self.cast(6)
        self.assertFalse(sim.team_posts())
        app.open_betting_for_current_match.assert_not_awaited()
        confirm = self.button(CONFIRM)
        await self.click(24, confirm)
        self.assertFalse(app.queue_locked)
        await asyncio.gather(*(self.click(uid, confirm) for uid in self.captains))
        self.assertTrue(app.queue_locked)
        self.assertEqual(sim.team_posts(), [app.last_teams_message_id])
        app.open_betting_for_current_match.assert_awaited_once()
        self.assertIsNone(app.captain_draft)
        self.assertEqual(len(sim.guild.history.posts), 1)
        await app.flush_queue_snapshot()
        await sim.restart()
        app = sim.app
        self.assertEqual(app.active_queue_type, "open")
        self.assertIsNone(app.queue_snapshot()["draft"])
        self.assertEqual([lineup(app.last_blue_team), lineup(app.last_red_team)], expected)
        self.assertEqual(app.voice_game["mode"], "balanced")
        self.assertEqual(app.voice_game["captains"], [])
        for p in app.last_blue_team + app.last_red_team:
            self.assertNotIn("draft_captain", p)
            self.assertNotIn("captain_price", p)
        self.assertEqual(tuple(app.waitlist_queue), (55, 53))
        self.assertEqual(sim.team_posts(), [app.last_teams_message_id])
        sim.assert_scoring_card(app.last_teams_message_id, app.last_match_history_message_id)
        await sim.launch("open")
        self.assertTrue(app.queue_locked)
        await sim.launch("captains")
        self.assertEqual(app.active_queue_type, "captains")
        self.assertEqual(tuple(app.player_queue), (55, 53))
        self.assertEqual(app.other_game["queue_type"], "open")
        self.assertEqual([lineup(app.other_game["blue"]), lineup(app.other_game["red"])], expected)

    async def test_tie_resumes_same_draft_and_stale_vote_cannot_switch(self):
        await self.open_vote(bid=True)
        old = self.button(YES)
        await self.cast(5)
        d = self.d
        self.assertEqual(d.captains, self.captains)
        self.assertEqual(d.priority_captain, self.priority)
        self.assertEqual(captain_auction.leader(d.saved["auction"]), [self.captains[0], 30])
        self.assertFalse(d.started)
        await self.click(self.captains[1], old)
        await self.click(d.priority_captain, "Blue Side")
        self.assertTrue(d.started)
        self.assertEqual(d.turn, 0)
        self.button("Draft a player")
        self.assertFalse(self.sim.team_posts())
        self.app.open_betting_for_current_match.assert_not_awaited()

    async def test_second_game_staff_confirmation_preserves_existing_match(self):
        app, sim = self.app, self.sim
        await sim.play(100)
        await sim.launch("captains")
        before = deepcopy(app.other_game)
        self.assertTrue(before)
        await self.open_vote()
        await self.cast(7)
        await self.click(sim.guild.staff.id, CONFIRM)
        self.assertTrue(app.queue_locked)
        self.assertEqual(app.active_queue_type, "open")
        self.assertEqual(app.other_game, before)
        self.assertEqual(len(sim.team_posts()), 2)
        self.assertEqual(len(sim.guild.history.posts), 2)

    async def test_waitlist_resumes_captains_after_single_game_finish(self):
        sim, app = self.sim, self.app
        await self.open_vote()
        number = app.game_number
        app.waitlist_queue.update(sim.roster([58, 54]))
        await self.cast(6)
        # A passed ballot alone cannot authorize the generator.
        ctx = sim.guild.context(sim.channel)
        self.assertFalse(await app.generate_teams(ctx, open_vote=self.d))
        self.assertFalse(sim.team_posts())
        await self.click(self.captains[1], CONFIRM)
        self.assertTrue(app.queue_locked)
        self.assertEqual(app.active_queue_type, "open")
        card = app.build_match_history_teams_embed(winner="blue", actor=sim.guild.staff.id)
        await app.finish_match(sim.guild, card)
        self.assertFalse(app.queue_locked)
        self.assertEqual(app.active_queue_type, "captains")
        self.assertNotEqual(app.game_number, number)
        self.assertEqual(tuple(app.player_queue), (58, 54))
        self.assertFalse(app.waitlist_queue)

    async def test_tournament_error_never_commits_switch(self):
        app = self.app
        await self.open_vote()
        await self.cast(6)
        app.riot.enabled = lambda: True
        app.riot.RiotError = RuntimeError
        app.riot.create_game = AsyncMock(side_effect=RuntimeError("simulated setup failure"))
        await self.click(self.captains[0], CONFIRM)
        app.riot.create_game.assert_awaited_once()
        self.assertIs(app.captain_draft, self.d)
        self.assertFalse(app.queue_locked)
        self.assertEqual(app.active_queue_type, "captains")
        self.assertEqual(self.d.priority_captain, self.priority)
        self.button("First Pick")
        self.assertFalse(self.sim.team_posts())
        app.open_betting_for_current_match.assert_not_awaited()

    async def test_restart_before_confirmation_retains_captains_without_a_redraw(self):
        await self.open_vote(bid=True)
        await self.cast(6)
        self.button(CONFIRM)
        self.d.stop()
        # The generic restart fixture omits the emoji cache used by draft cards.
        with patch.object(lifecycle, "NS", partial(SimpleNamespace, get_emoji=lambda uid: None)):
            await self.sim.restart()
        self.app = self.sim.app
        self.d = self.app.captain_draft
        self.assertIsNotNone(self.d)
        self.addCleanup(self.d.stop)
        self.assertIsNone(self.d.format_vote)
        self.assertEqual(self.d.captains, self.captains)
        self.assertEqual(self.d.priority_captain, self.priority)
        self.assertEqual(captain_auction.leader(self.d.auction), [self.captains[0], 30])
        self.button("First Pick")
        self.assertFalse(self.app.queue_locked)
        self.assertFalse(self.sim.team_posts())

    async def test_early_vote_close_uses_new_confirmation_deadline_without_more_clicks(self):
        await self.open_vote()
        with patch("draft_vote.CONFIRM_SECONDS", 0):
            await self.cast(6)
            await asyncio.wait_for(self.d.vote_timer, timeout=2)
        self.assertEqual(self.priority, self.d.priority_captain)
        self.button("First Pick")
        self.assertFalse(self.app.queue_locked)
        self.assertFalse(self.sim.team_posts())
