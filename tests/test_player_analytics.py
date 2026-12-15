import asyncio
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import discord

from player_analytics import (ALL, CURRENT, AnalyticsView, Match, match_details, player_match,
                              recent_form, role_counts, roster)


ARCHIVED = ("Season 4", "2026-10-01 12:00")


def match(number, winner="blue", season=CURRENT, blue=None, red=None):
    return Match.from_row((number, "2026-09-02 10:00", winner,
                           json.dumps(blue if blue is not None else ["<:bot:12> Bot: Example"]),
                           json.dumps(red if red is not None else ["Top: Opponent"]),
                           1300, 1400, 8, *season))


def record(number, winner="blue", season=CURRENT):
    return player_match(match(number, winner, season), 42, {"example"})


class MatchAnalyticsTests(unittest.TestCase):
    def test_history_prefers_id_and_rejects_unknown_or_ambiguous_identity(self):
        row = match(1, blue=[{"discord_id": 42, "name": "Old Name", "assigned_role": "bot"}])
        self.assertEqual(player_match(row, 42, set()).participant.role, "ADC")
        self.assertIsNone(player_match(row, 77, {"old name"}))
        self.assertIsNone(player_match(match(2, red=["Mid: Example"]), 42, {"example"}))
        self.assertIsNone(player_match(match(3, winner="cancelled"), 42, {"example"}))
        self.assertIsNone(player_match(match(4, winner=""), 42, {"example"}))
        self.assertEqual(roster(json.dumps(["MidlaneFan", "Support — Someone"]))[0].role, None)
        self.assertEqual(roster(json.dumps(["MidlaneFan", "Support — Someone"]))[1].role, "Support")

    def test_recent_form_and_aggregate_use_results_and_assigned_roles(self):
        rows = [record(i, "red" if i > 8 else "blue", ARCHIVED if i < 3 else CURRENT)
                for i in range(12, 0, -1)]
        self.assertIn("L L L L W W W W W W", recent_form(rows))
        self.assertIn("6/10 won (60%)", recent_form(rows))
        self.assertEqual(role_counts(rows)[("ADC", True)], 8)
        self.assertEqual(role_counts(rows)[("ADC", False)], 4)
        self.assertIn("No completed matches", recent_form([]))

    def test_details_keep_team_change_distinct_from_individual_change(self):
        embed = match_details(record(1), "Example")
        self.assertEqual(embed.fields[-1].name, "Team base rating change")
        self.assertIn("Individual rating change", embed.footer.text)
        self.assertIn("Opponent", next(field.value for field in embed.fields if field.name.startswith("Red Team")))


class AnalyticsInteractionTests(unittest.IsolatedAsyncioTestCase):
    def interaction(self, uid=42):
        return SimpleNamespace(user=SimpleNamespace(id=uid), response=SimpleNamespace(
            send_message=AsyncMock(), edit_message=AsyncMock()))

    def button(self, view, label):
        return next(item for item in view.children if getattr(item, "label", None) == label)

    async def test_tabs_filters_pagination_and_stale_click(self):
        rows = [record(i, season=ARCHIVED if i < 3 else CURRENT) for i in range(12, 0, -1)]
        view = AnalyticsView(42, overview=discord.Embed(title="Profile"), member_name="Example", records=rows,
                             profile_links=[("View OP.GG", "https://op.gg"), ("View League of Graphs",
                                                                             "https://leagueofgraphs.com")])
        self.addCleanup(view.stop)
        view.render()
        roles = self.button(view, "Role Statistics")
        stranger = self.interaction(7)
        await roles.callback(stranger)
        stranger.response.send_message.assert_awaited_once()
        self.assertEqual(view.tab, "Overview")
        await roles.callback(self.interaction())
        self.assertIn("12 games", view.role_embed().fields[3].value)
        view.filter_by(season=ARCHIVED)
        self.assertIn("2 games", view.role_embed().fields[3].value)
        view.filter_by(season=ALL)
        await self.button(view, "Match History").callback(self.interaction())
        old_next = self.button(view, "Next")
        first, second = self.interaction(), self.interaction()
        await asyncio.gather(old_next.callback(first), old_next.callback(second))
        self.assertEqual(view.page, 1)
        first.response.edit_message.assert_awaited_once()
        second.response.send_message.assert_awaited_once()
        view.filter_by(role="Mid")
        self.assertIn("No completed matches", view.render().description)
        await self.button(view, "Overview").callback(self.interaction())
        self.assertEqual(view.tab, "Overview")

    async def test_no_matches_and_expiry_leave_approved_links_available(self):
        view = AnalyticsView(42, overview=discord.Embed(title="Profile"), member_name="Example", records=[],
                             profile_links=[("View OP.GG", "https://op.gg")])
        view.render()
        view.message = SimpleNamespace(edit=AsyncMock())
        await self.button(view, "Match History").callback(self.interaction())
        self.assertTrue(self.button(view, "Next").disabled)
        await view.on_timeout()
        view.message.edit.assert_awaited_once()
        self.assertTrue(self.button(view, "Overview").disabled)
        self.assertFalse(self.button(view, "View OP.GG").disabled)
        view.stop()
        expired = self.interaction()
        await self.button(view, "Overview").callback(expired)
        expired.response.send_message.assert_awaited_once()

    async def test_global_pages_use_one_read_per_page_in_session(self):
        with patch("player_analytics.global_seasons", return_value=[ARCHIVED]), patch(
            "player_analytics.global_matches", return_value=[match(i) for i in range(6)]
        ) as find:
            view = AnalyticsView(42)
            self.addCleanup(view.stop)
            view.render()
            await self.button(view, "Next").callback(self.interaction())
            await self.button(view, "Previous").callback(self.interaction())
            self.assertEqual(find.call_count, 2)
