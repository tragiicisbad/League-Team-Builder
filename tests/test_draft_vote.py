"""Exercise the real Start Draft controls and private receipts, without Discord."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import draft_vote
import pcl_ui
import test_captains
import website_draft
from test_draft_projection import lobby


class Ballot(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h = test_captains.CaptainsTests()
        self.ns = ns = self.h.draft_namespace()
        roster, captains = lobby()
        ns["player_queue"].update(roster)
        ns.update(team_generation_lock=asyncio.Lock(), generate_teams=AsyncMock(),
                  game_number=12, waitlist_queue={44: {}}, is_admin_member=lambda user: user.id == 99)
        self.d = d = await self.h.make_draft(ns, self.h.draft_channel())
        d.channel.guild.get_member.side_effect = lambda uid: SimpleNamespace(
            name=f"account{uid}", display_name="Same nickname")
        self.addCleanup(d.stop)
        ns["captain_draft"] = d
        self.assertEqual(d.captains, list(captains))

    async def click(self, uid, label, *, bot=False, error=None, actor=None):
        control = (next(c for c in self.d.children if c.label == label)
                   if isinstance(label, str) else label)
        i = self.h.interaction(uid)
        if actor is not None:
            i.user = actor
        i.user.bot = bot
        i.edit_original_response.side_effect = error
        await control.callback(i)
        i.response.defer.assert_awaited_once()
        return i

    def read(self):
        return "\n".join(c["content"] for c in pcl_ui.walk(self.d.to_components()) if c["type"] == 10)

    async def start(self):
        click = await self.click(0, "Start Draft")
        self.assertIsNotNone(self.d.format_vote)
        self.assertFalse(website_draft.active(self.d))
        return click

    async def test_vote_shows_distinct_usernames_with_identical_long_prefixes(self):
        prefix = "a" * 31
        self.d.channel.guild.get_member.side_effect = lambda uid: SimpleNamespace(
            name=prefix + str(uid), display_name="Same nickname")
        await self.start()
        text = self.read()
        self.assertNotIn("<@", text)
        self.assertNotIn("Same nickname", text)
        for uid in self.d.roster:
            self.assertIn(prefix + str(uid), text)

    async def test_board_is_complete_has_no_pick_advice_and_preserves_all_players(self):
        before = deepcopy(self.ns["player_queue"])
        rejected = await self.click(2, "Start Draft")
        self.assertTrue(rejected.followup.send.await_args.kwargs["ephemeral"])
        self.assertIsNone(self.d.format_vote)
        click = await self.start()
        text = self.read().replace("**", "")
        self.assertIn("Switch to Open Queue?", text)
        self.assertIn("0 of 10 voted", text)
        self.assertIn("1,345 MMR", text)
        self.assertIn("10 MMR", text)
        self.assertIn("24", text)
        self.assertIn("40 legal", text)
        self.assertNotIn("First Pick", text)
        self.assertNotIn("wins", text)
        self.assertNotIn("Review", text)
        self.assertNotIn("ballots", str(self.d.saved))
        self.assertFalse(click.edit_original_response.await_args.kwargs["allowed_mentions"].users)
        self.assertEqual([b.label for b in self.d.children],
                         ["Yes, switch", "No, keep draft", "Admin · Switch", "Admin · Skip"])
        groups = [c["components"] for c in self.d.to_components()]
        self.assertEqual(groups[0][1]["type"], 1)
        self.assertEqual(groups[-1][-1]["type"], 1)
        self.assertEqual([b["label"] for b in groups[0][1]["components"]], ["Yes, switch", "No, keep draft"])
        self.assertTrue(all(not b.emoji for b in self.d.children))
        for team in (self.d.format_vote.offer.blue, self.d.format_vote.offer.red):
            for p in team:
                line = next(s for s in text.splitlines() if f"account{p['discord_id']}" in s)
                role = p["assigned_role"]
                self.assertIn(role, line)
                self.assertIn(f"{p['role_ratings'][role]:,}", line)
        self.assertEqual(self.ns["player_queue"], before)
        self.assertEqual(self.d.teams, [[0], [1]])
        self.ns["generate_teams"].assert_not_called()

    def actor(self, uid=99, *, admin=False, role=None):
        roles = [SimpleNamespace(name=role, id=7)] if role else []
        return SimpleNamespace(id=uid, bot=False, guild=self.d.channel.guild, roles=roles,
                               guild_permissions=SimpleNamespace(administrator=admin))

    async def test_turnout_is_private_and_preserves_ids_and_30_second_deadline(self):
        start = draft_vote.time()
        await self.start()
        vote = self.d.format_vote
        deadline = vote.deadline
        self.assertEqual(draft_vote.VOTE_SECONDS, 30)
        self.assertGreaterEqual(deadline, start + 30)
        self.assertLessEqual(deadline, draft_vote.time() + 30)
        controls = self.d.children
        await asyncio.gather(*(self.click(uid, controls[uid % 2]) for uid in range(7)))
        await self.d.vote_refresh
        self.assertEqual(self.d.children, controls)
        self.d.message.edit.assert_awaited_once()
        self.assertIn("7 of 10 voted", self.read())
        self.assertNotIn("4 Yes", self.read())
        self.assertNotIn("3 No", self.read())
        self.assertFalse(self.d.message.edit.await_args.kwargs["allowed_mentions"].users)
        await self.click(0, controls[1])
        self.assertEqual(len(vote.ballots), 7)
        self.assertEqual(vote.deadline, deadline)
        self.assertEqual(vote.yes, 3)
        self.assertNotIn("ballots", str(self.d.saved))
        self.d.message.edit.assert_awaited_once()

    async def test_turnout_edit_failure_keeps_votes_and_callbacks(self):
        await self.start()
        self.d.message.edit.side_effect = OSError("offline")
        buttons = self.d.children
        with patch.object(draft_vote, "TURNOUT_DELAY", 0), self.assertLogs(level="WARNING"):
            await self.click(0, buttons[0])
            await self.d.vote_refresh
        self.assertEqual(self.d.format_vote.ballots, {0: True})
        self.d.message.edit.side_effect = None
        await self.click(1, buttons[1])
        await self.d.vote_refresh
        self.assertIn("2 of 10 voted", self.read())
        self.assertEqual(self.d.children, buttons)

    async def test_override_rejects_nonadmins_wrong_server_and_bots(self):
        await self.start()
        other = self.actor(admin=True)
        other.guild = SimpleNamespace(id=22)
        for member, bot in [(self.actor(0), False), (self.actor(role="Moderator"), False),
                            (self.actor(role="admin"), False), (self.actor(44), False),
                            (other, False), (self.actor(admin=True), True)]:
            for action in ("Admin · Switch", "Admin · Skip"):
                click = await self.click(member.id, action, actor=member, bot=bot)
                self.assertTrue(click.followup.send.await_args.kwargs["ephemeral"])
                self.assertIn("Only admins", click.followup.send.await_args.args[0])
        self.assertFalse(self.d.format_vote.ballots)
        self.ns["generate_teams"].assert_not_called()

    async def test_admin_role_can_skip_and_pending_progress_cannot_replace_draft(self):
        await self.start()
        await self.click(2, "No, keep draft")
        await self.click(99, "Admin · Skip", actor=self.actor(role="Admin"))
        await self.d.vote_refresh
        self.d.message.edit.assert_not_awaited()
        self.assertIsNone(self.d.format_vote)
        self.assertIn("Captains Draft continues", self.read())

    async def test_admin_switch_rechecks_permission_after_waiting_for_lock(self):
        await self.start()
        actor = self.actor(admin=True)
        async with self.ns["team_generation_lock"]:
            task = asyncio.create_task(self.click(actor.id, "Admin · Switch", actor=actor))
            await asyncio.sleep(0)
            self.assertTrue(self.d.mutex.locked())
            actor.guild_permissions.administrator = False
        i = await task
        self.assertIn("Only admins", i.followup.send.await_args.args[0])
        self.ns["generate_teams"].assert_not_called()
        self.assertIsNotNone(self.d.format_vote)

    async def test_expired_admin_action_preserves_ordinary_vote_result(self):
        await self.start()
        for uid in range(6):
            await self.click(uid, "Yes, switch")
        self.d.channel.guild.owner_id = 99
        with patch.object(draft_vote, "time", return_value=self.d.format_vote.deadline):
            await self.click(99, "Admin · Switch", actor=self.actor())
        self.assertTrue(self.d.format_vote.passed)
        self.assertIn("Confirm Open Queue", self.read())
        self.ns["generate_teams"].assert_not_called()

    async def test_admin_switch_rejects_a_changed_lineup(self):
        await self.start()
        self.ns["player_queue"][2]["role_ratings"]["Top"] += 1
        await self.click(99, "Admin · Switch", actor=self.actor(admin=True))
        self.assertIsNone(self.d.format_vote)
        self.assertIn("lineup changed", self.read())
        self.ns["generate_teams"].assert_not_called()

    async def test_only_seated_humans_one_changeable_vote_and_identical_buttons(self):
        await self.start()
        buttons = self.d.children
        for uid in (44, 99, 101, 1):
            i = await self.click(uid, buttons[0], bot=uid == 1)
            self.assertTrue(i.followup.send.await_args.kwargs["ephemeral"])
        self.assertFalse(self.d.format_vote.ballots)
        for idx, total in ((0, 1), (0, 1), (1, 0)):
            click = await self.click(0, buttons[idx])
            self.assertTrue(click.followup.send.await_args.kwargs["ephemeral"])
            self.assertEqual(self.d.format_vote.yes, total)
            self.assertEqual(len(self.d.format_vote.ballots), 1)
        await asyncio.gather(*(self.click(uid, buttons[0]) for uid in range(1, 9)))
        self.assertEqual(self.d.children, buttons)
        self.assertEqual(self.d.format_vote.yes, 8)
        self.assertNotIn("8 Yes", self.read())
        self.assertNotIn("ballots", str(self.d.saved))
        self.assertFalse(self.d.format_vote.passed)
        await self.click(9, buttons[1])
        self.assertIn("8 Yes", self.read())
        self.ns["generate_teams"].assert_not_called()

    async def test_deadline_six_yes_abstentions_and_late_button_cannot_confirm(self):
        await self.start()
        for uid in range(6):
            await self.click(uid, "Yes, switch")
        vote = self.d.format_vote
        with patch.object(draft_vote, "time", return_value=vote.deadline):
            await self.click(6, "No, keep draft")
        self.assertTrue(vote.passed)
        self.assertIn("6 Yes · 0 No · 4 abstained", self.read())
        with patch.object(draft_vote, "time", return_value=vote.deadline):
            await self.click(1, "Confirm Open Queue")
        self.assertIn("Confirmation expired", self.read())
        self.assertIsNone(self.d.format_vote)
        self.ns["generate_teams"].assert_not_called()

    async def test_five_yes_retain_priority_without_repoll(self):
        await self.start()
        saved = self.d.priority_captain
        for uid in range(5):
            await self.click(uid, "Yes, switch")
        with patch.object(draft_vote, "time", return_value=self.d.format_vote.deadline):
            await self.click(5, "Yes, switch")
        self.assertIn("5 Yes · 0 No · 5 abstained", self.read())
        self.assertIn("Captains Draft continues", self.read())
        await self.click(saved, "Blue Side")
        self.assertTrue(website_draft.active(self.d))
        self.assertEqual(self.d.turn, 0)
        self.assertIn("Draft a player", [b.label for b in self.d.children])
        self.assertNotIn("projected", self.read())
        self.ns["generate_teams"].assert_not_called()

    async def test_timer_with_no_votes_recovers_from_failed_edit(self):
        self.d.message.edit.side_effect = [OSError("interrupted"), None]
        with patch.object(draft_vote, "VOTE_SECONDS", 0):
            await self.start()
        await asyncio.wait_for(self.d.vote_timer, 6)
        self.assertEqual(self.d.message.edit.await_count, 2)
        self.assertIsNone(self.d.format_vote)
        self.assertIn("First Pick", [b.label for b in self.d.children])
        self.assertFalse(self.d.completed)
        self.ns["generate_teams"].assert_not_called()

    async def test_ratings_change_invalidates_approved_lineup(self):
        await self.start()
        for uid in range(10):
            await self.click(uid, "Yes, switch")
        self.ns["player_queue"][2]["role_ratings"]["Top"] += 1
        await self.click(1, "Confirm Open Queue")
        self.assertIn("lineup changed", self.read())
        self.assertIsNone(self.d.format_vote)
        self.ns["generate_teams"].assert_not_called()

    async def test_safe_defaults_when_projection_fails(self):
        with patch.object(draft_vote, "_compare", side_effect=TimeoutError), self.assertLogs(level="WARNING"):
            await self.click(0, "Start Draft")
        self.assertIsNone(self.d.format_vote)
        self.assertIn("First Pick", [b.label for b in self.d.children])

    async def test_close_edit_rolls_back_only_the_unpublished_decision(self):
        await self.start()
        for uid in range(9):
            await self.click(uid, "Yes, switch")
        await self.click(9, "Yes, switch", error=OSError("offline"))
        self.assertEqual(len(self.d.format_vote.ballots), 9)
        self.assertFalse(self.d.format_vote.passed)
        await self.click(9, "No, keep draft")
        self.assertIn("9 Yes · 1 No", self.read())
        self.ns["generate_teams"].assert_not_called()
