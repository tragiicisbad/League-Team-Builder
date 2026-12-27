"""Discord standings against the same SQLite archives used by the website."""
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from discord import ui

import interactive_board as board
import leaderboard_post
import test_website_standings
import website_standings


class BoardHistoryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_website_standings.MySeasonTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.db = self.fixture.db
        self.enterContext(patch.object(board, "connect", website_standings.connect))
        self.auctions = self.enterContext(patch("captain_auction.enabled", return_value=False))
        # 14 awaits return review, 15 left, 20 lacks Verified, and 900001 is a test player.
        self.scope = (1, 1, [*range(11, 20), 900001])
        self.db.execute("INSERT INTO players(discord_id,name) VALUES (900001,'Test')")

    def test_live_streak_uses_independent_counters_and_confirmed_lane_minimum(self):
        self.db.executescript("""
            ALTER TABLE players ADD COLUMN adc_streak INTEGER DEFAULT 0;
            UPDATE players SET streak=3 WHERE discord_id IN (14,15,16,20,900001);
            UPDATE players SET streak=0 WHERE discord_id=12;
            UPDATE players SET adc_streak=1 WHERE discord_id IN (11,12);
            UPDATE players SET adc_streak=-2 WHERE discord_id=16;
        """)
        for number, winner in enumerate(("red", "blue", "blue"), 1):
            self.fixture.game(number, "2026-01-01 12:00", winner)
        filters = board.Filters(sort="Win streak")
        rows = board.read_rows(self.scope, filters)
        self.assertEqual([(r.uid, r.streak) for r in rows], [(16, 3)])
        lane = board.replace(filters, board="ADC")
        self.assertEqual(board.read_rows(self.scope, lane), [])
        rows = board.read_rows(self.scope, board.replace(lane, minimum=1))
        # The lane counter started after the first of the two recorded wins.
        self.assertEqual([(r.uid, r.streak, r.wins, r.losses) for r in rows], [(11, 1, 2, 1)])

    def test_positive_net_lane_points_then_games_rating_and_id(self):
        self.db.executescript("""
            UPDATE players SET season_rating_change=100, rating=1000 WHERE discord_id=11;
            UPDATE players SET losses=3, rating=1400 WHERE discord_id=13;
            UPDATE players SET rating=2300 WHERE discord_id=16;
            UPDATE players SET season_rating_change=0 WHERE discord_id=17;
            UPDATE players SET season_rating_change=-30 WHERE discord_id=18;
            UPDATE players SET season_rating_change=NULL WHERE discord_id=19;
        """)
        filters = board.Filters(sort="Net lane points")
        rows = board.read_rows(self.scope, filters)
        self.assertEqual([(r.uid, r.delta) for r in rows], [(11, 100), (13, 75), (16, 75), (12, 75)])
        self.db.execute("PRAGMA reverse_unordered_selects=ON")
        self.db.execute("UPDATE players SET rating=2000 WHERE discord_id=16")
        self.assertEqual([r.uid for r in board.read_rows(self.scope, filters)], [11, 13, 12, 16])
        self.assertEqual(board.read_rows(self.scope, board.replace(filters, minimum=10)), [])

    def test_archive_uses_final_stats_and_current_membership_without_live_extras(self):
        self.fixture.archive()
        self.auctions.return_value = True
        self.db.execute("UPDATE season_player_history SET wins=5, losses=1, rating=1800 WHERE discord_id=12")
        self.db.execute("INSERT INTO pcl_membership VALUES (1, 17, false)")
        filters = board.Filters(season="1")
        before = self.db.total_changes
        with patch("coin_pools.public") as wallet, patch.object(board, "approved_profile_urls") as profiles:
            row, = board.read_rows(self.scope, filters)
            self.assertEqual((row.uid, row.rating, row.wins, row.losses), (12, 1800, 5, 1))
            self.assertIsNone(row.coins)
            self.assertIsNone(row.token)
            rows = board.read_rows(self.scope, board.replace(filters, minimum=1))
            self.assertEqual([r.uid for r in rows], [12, 11, 13, 16, 18, 19])
            wallet.assert_not_called()
            profiles.assert_not_called()
        self.assertEqual(self.db.total_changes, before)

    def test_archived_net_points_use_only_known_positive_final_values(self):
        self.fixture.archive()
        self.db.executescript("""
            UPDATE season_player_history SET season_rating_change=NULL;
            UPDATE season_player_history SET season_rating_change=-20 WHERE discord_id=11;
            UPDATE season_player_history SET season_rating_change=35 WHERE discord_id=12;
        """)
        filters = board.Filters(season="1", minimum=1, sort="Net lane points")
        rows = board.read_rows(self.scope, filters)
        self.assertEqual([(r.uid, r.delta) for r in rows], [(12, 35)])

    def test_archived_lane_ignores_reused_live_id_other_reset_and_unassigned_game(self):
        self.fixture.game(1, "2026-01-01 12:00", "red")
        self.fixture.game(2, "2026-01-02 12:00", "blue")
        self.fixture.game(3, "2026-01-03 12:00", "blue", roles=False)
        self.fixture.archive()
        self.db.executescript("""
            UPDATE matches SET winner='blue';
            UPDATE season_match_history SET archived_at='other' WHERE original_match_id=2;
            UPDATE season_player_history SET wins=8, adc_rating=1400;
        """)
        filters = board.Filters(season="1", board="ADC", sort="Wins")
        self.assertEqual(board.read_rows(self.scope, filters), [])
        rows = board.read_rows(self.scope, board.replace(filters, minimum=1))
        self.assertEqual([(r.uid, r.rating, r.wins, r.losses) for r in rows],
                         [(16, 1400, 1, 0), (11, 1400, 0, 1)])
        self.assertTrue(all(r.delta is None for r in rows))

    def test_custom_archive_requires_matching_guild_and_finalized_receipt(self):
        self.fixture.archive()
        self.db.executescript("""
            UPDATE season_player_history SET season_name='Opening';
            INSERT INTO title_seasons VALUES ('one', 'Opening', 'stamp', NULL);
            INSERT INTO season_receipts VALUES ('one', 1, '{"ending":{"number":1}}');
        """)
        # Model PostgreSQL's decoded JSON receipt.
        self.db.row_factory = lambda cur, row: tuple(
            json.loads(v) if col[0] == "detail" and v else v for col, v in zip(cur.description, row))
        filters = board.Filters(season="1", minimum=1)
        self.assertIsNone(board.read_rows(self.scope, filters))
        self.db.execute("UPDATE title_seasons SET finalized='done'")
        self.assertIsNone(board.read_rows((2, 2, [11]), filters))
        self.assertEqual([r.uid for r in board.read_rows((1, 1, [11]), filters)], [11])

    def test_missing_or_ambiguous_archive_never_falls_back_to_live(self):
        self.fixture.archive()
        filters = board.Filters(season="1", minimum=1)
        self.db.execute("UPDATE season_player_history SET season_name='Season 2'")
        self.assertIsNone(board.read_rows(self.scope, filters))
        self.db.execute("UPDATE season_player_history SET season_name='Season 1'")
        self.db.execute("UPDATE season_player_history SET archived_at='other' WHERE discord_id=11")
        self.assertIsNone(board.read_rows(self.scope, filters))


class PrivateControls(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.event = SimpleNamespace(guild_id=42, user=SimpleNamespace(id=2), response=AsyncMock(),
                                     followup=AsyncMock(), edit_original_response=AsyncMock())
        self.scope = Mock(return_value=(42, 42, [1, 2]))
        self.rows = [board.Entry(i, f"Test {i}", 2000, 6, 2, token="a"*32, coins=234,
                                 streak=3-i, delta=312-i) for i in (1, 2)]
        self.read = self.enterContext(patch.object(board, "read_rows", return_value=self.rows))
        self.labels = self.enterContext(patch.object(board.queue_ranks, "labels", return_value={
            2: " — [Platinum IV](https://op.gg/lol/summoners/na/Test-NA)"}))
        self.enterContext(patch.dict(os.environ, WEBSITE_ENABLED="true", WEBSITE_PUBLIC_URL="https://example.org"))

    def view(self, **kwargs):
        return board.Board(2, self.scope, board.Filters(**kwargs), private=True)

    @staticmethod
    def menus(view):
        return [[opt.value for opt in item.options] for item in view.walk_children() if isinstance(item, ui.Select)]

    async def test_only_private_browse_offers_history_and_new_sorts(self):
        public = await board.Board(2, self.scope, board.Filters()).render()
        self.assertEqual(len(self.menus(public)), 3)
        self.assertEqual(self.menus(public)[1], list(board.SORTS))
        with self.assertRaises(ValueError):
            board.Board(2, self.scope, board.Filters(season="1"))
        panel = leaderboard_post.Panel(SimpleNamespace(scope=self.scope, guild_id=42))
        await panel.browse(self.event)
        sent = self.event.followup.send.call_args.kwargs
        self.assertTrue(sent["ephemeral"])
        private = sent["view"]
        self.assertEqual(self.menus(private)[0], ["Current", "1"])
        self.assertEqual(self.menus(private)[2][-2:], ["Win streak", "Net lane points"])
        self.assertEqual(private.filters, board.Filters())
        self.assertIn("Platinum IV", str(private.to_components()))
        self.assertIn("🪙 234", str(private.to_components()))

    async def test_change_season_preserves_minimum_and_hides_live_extras(self):
        old = self.view(board="Mid", sort="Win streak", page=2, minimum=10)
        await old.change(self.event, season="1")
        new = self.event.edit_original_response.call_args.kwargs["view"]
        self.assertEqual(new.filters, board.Filters(board="Mid", minimum=10, season="1"))
        self.assertNotIn("Captains", self.menus(new)[1])
        self.assertEqual(self.menus(new)[2], list(board.SORTS))
        text = str(new.to_components())
        self.assertIn("Season 1", text)
        for invalid in ("OP.GG", "Solo/Duo", "op.gg", "/players/", "🪙", "N/A"):
            self.assertNotIn(invalid, text)
        self.labels.assert_not_awaited()

    async def test_menu_callbacks_and_pagination_keep_private_filters(self):
        self.read.return_value = [board.replace(self.rows[0], uid=i) for i in range(15)]
        view = await self.view().render(self.event)
        for index, value in ((0, "1"), (2, "Net lane points"), (3, "1")):
            menu = [i for i in view.walk_children() if isinstance(i, ui.Select)][index]
            with patch.object(type(menu), "values", [value]):
                await menu.callback(self.event)
            view = self.event.edit_original_response.call_args.kwargs["view"]
        for label in ("Next", "Refresh"):
            button = next(i for i in view.walk_children() if isinstance(i, ui.Button) and i.label == label)
            await button.callback(self.event)
            view = self.event.edit_original_response.call_args.kwargs["view"]
            self.assertTrue(view.private)
            self.assertEqual(view.filters, board.Filters(season="1", sort="Net lane points", minimum=1, page=2))
            self.assertIn("Page 2 of 2", str(view.to_components()))
        self.labels.assert_awaited_once()

    async def test_filtered_lookup_uses_displayed_season_sort_and_units(self):
        for filters, label, gap in [
            ({"board": "Top", "sort": "Win streak"}, "1 win", "1 win behind #1"),
            ({"season": "1", "sort": "Net lane points"}, "+310 pts", "1 point behind #1"),
        ]:
            view = await self.view(**filters).render()
            self.assertIn(label, str(view.to_components()))
            await view.find(self.event)
            self.read.assert_called_with(self.scope(), view.filters)
            result = self.event.followup.send.call_args
            self.assertTrue(result.kwargs["ephemeral"])
            self.assertIn(gap, result.args[0])
            self.assertIn(label, result.args[0])
            self.assertIn("Unranked", board.lookup([], 2, view.filters))

    async def test_scope_is_checked_before_reads_and_after_rank_fetch(self):
        for self.event.guild_id, self.event.user.id in ((17, 2), (42, 1)):
            await self.view(season="1").find(self.event)
        self.event.guild_id, self.event.user.id = 42, 2
        self.scope.return_value = (42, 42, [1])
        await self.view().change(self.event, season="1")
        self.read.assert_not_called()
        self.scope.side_effect = [(42, 42, [1, 2]), (42, 42, [1])]
        await self.view().change(self.event, sort="Win streak")
        self.labels.assert_awaited_once()
        self.event.edit_original_response.assert_not_awaited()
        self.assertTrue(self.event.followup.send.call_args.kwargs["ephemeral"])

    async def test_archive_unavailable_and_empty_are_distinct(self):
        self.read.return_value = None
        view = await self.view(season="1").render()
        self.assertIn(board.UNAVAILABLE, str(view.to_components()))
        await view.find(self.event)
        self.assertEqual(self.event.followup.send.call_args.args[0], board.UNAVAILABLE)
        self.read.return_value = []
        empty = await self.view(season="1").render()
        self.assertIn("No eligible Season 1", str(empty.to_components()))
        self.labels.assert_not_awaited()

    async def test_captain_and_lane_transitions_drop_incompatible_sorts(self):
        captains = await self.view(board="Captains", minimum=1).render()
        self.assertEqual(self.menus(captains)[2], list(board.SORTS))
        self.assertEqual(captains.filters.changed(season="1"), board.Filters(minimum=1, season="1"))
        self.assertEqual(board.Filters(sort="Net lane points").changed(board="ADC"), board.Filters(board="ADC"))

    async def test_long_profiles_and_emoji_stay_within_discord_budget(self):
        self.read.return_value = [board.replace(self.rows[0], uid=i, name="😀"*32, role="Support")
                                  for i in range(10)]
        self.labels.return_value = {i: " — [Diamond IV](https://op.gg/" + "a"*180 + ")" for i in range(10)}
        view = await self.view(board="Support", sort="Win streak").render()
        text = "".join(i.content for i in view.walk_children() if isinstance(i, ui.TextDisplay))
        self.assertLessEqual(len(text.encode("utf-16-le")) // 2, 4000)
        self.assertEqual(text.count("2 straight"), 10)
