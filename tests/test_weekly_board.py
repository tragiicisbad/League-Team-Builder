"""Offline exercise of the actual Discord views, including replacement callbacks."""
from datetime import datetime, timedelta
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

import discord
from discord import ui

import interactive_board as board
import leaderboard_post as post
import rank_icons
import test_leaderboard_post
import weekly_board as display
import weekly_standings as weekly

MONDAY = datetime(2026, 12, 21, 0, 1, tzinfo=weekly.ET)


def report():
    rows = tuple(weekly.Movement(i, f"Player {i}", i, 2400 - i * 10, 20,
                                 old, 2400 - old * 10 if old else None)
                 for i, old in enumerate((2, 1, 3, 7, 6, 5, 4, None, 9, 8, 10), 1))
    return weekly.Report(MONDAY + timedelta(days=3), MONDAY, rows)


def text(view):
    return "\n".join(i.content for i in view.walk_children() if isinstance(i, ui.TextDisplay))


def buttons(view):
    return {b.label: b for b in view.walk_children() if isinstance(b, ui.Button)}


class WeeklyControls(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.event = NS(user=NS(id=7), guild_id=42, response=AsyncMock(),
                        followup=AsyncMock(), edit_original_response=AsyncMock())
        self.scope = Mock(return_value=(42, 42, list(range(1, 12))))
        self.read = self.enterContext(patch.object(weekly, "read", return_value=report()))
        self.live = self.enterContext(patch.object(board, "read_rows", return_value=[
            board.Entry(i, f"Player {i}", 2200, 16, 4) for i in range(1, 12)]))
        self.labels = self.enterContext(patch.object(board.queue_ranks, "labels", return_value={}))

    def weekly(self, **options):
        return board.Board(7, self.scope, board.Filters(**options), private=True, weekly=display.Page())

    async def click(self, old, label):
        button = buttons(old)[label]
        self.assertFalse(button.disabled)
        self.event.edit_original_response.reset_mock()
        await button.callback(self.event)
        self.event.edit_original_response.assert_awaited_once()
        self.assertTrue(old.is_finished())
        args = self.event.edit_original_response.call_args.kwargs
        self.assertIs(args["allowed_mentions"], board.NO_PINGS)
        return args["view"]

    async def test_entry_is_private_overall_only_and_preserves_original_filters(self):
        for private, f in ((False, board.Filters()), (True, board.Filters(board="Top")),
                           (True, board.Filters(season="1")), (True, board.Filters(board="Captains"))):
            view = await board.Board(7, self.scope, f, private=private).render()
            self.assertNotIn("Weekly movement", buttons(view))
            with self.assertRaises(ValueError):
                board.Board(7, self.scope, f, private=private, weekly=display.Page())
        original = board.Filters(minimum=10, page=2, sort="Wins")
        view = await board.Board(7, self.scope, original, private=True).render()
        self.labels.reset_mock()
        weekly_view = await self.click(view, "Weekly movement")
        self.read.assert_called_once_with(self.scope(), 10)
        self.assertIn("10+ games", text(weekly_view))
        self.labels.assert_not_awaited()
        back = await self.click(weekly_view, "Back to standings")
        self.assertEqual(back.filters, original)
        self.assertTrue(back.private)

    async def test_tabs_sort_by_positions_and_my_spot_uses_current_rank(self):
        view = await self.weekly().render()
        self.assertIn("2 held rank", text(view))
        self.assertIn("#4 → #7", text(view))
        self.assertIn("Down 3 places", text(view))
        self.assertIn("10 rating points behind #6", text(view))
        up = await self.click(view, "Up 3")
        self.assertLess(text(up).index("Player 4"), text(up).index("Player 1"))
        down = await self.click(up, "Down 5")
        self.assertIn("Player 7", text(down))
        self.assertNotIn("Player 3", text(down))
        new = await self.click(down, "New 1")
        self.assertIn("Player 8", text(new))
        self.assertIn("No Monday rank", text(new))
        me = await self.click(new, "My spot")
        self.assertIn("Page 2 of 3", text(me))
        self.assertIn("**#7  Player 7**", text(me))
        self.assertIn("**You**", text(me))
        last = await self.click(me, "Next")
        self.assertTrue(buttons(last)["Next"].disabled)
        self.read.return_value = weekly.Report(MONDAY, MONDAY, ())
        refreshed = await self.click(last, "Refresh")
        self.assertIn("Page 1 of 1", text(refreshed))
        self.assertIn("No eligible players", text(refreshed))
        self.assertTrue(buttons(refreshed)["My spot"].disabled)

    async def test_no_snapshot_never_invents_movement_or_marks_anyone_new(self):
        for now, copy in ((MONDAY, "Collecting"), (MONDAY + timedelta(hours=1), "Dec 28, 12:00 AM ET")):
            self.read.return_value = weekly.Report(now, None, report().rows)
            view = await self.weekly().render()
            self.assertIn(copy, text(view))
            self.assertNotIn("Player", text(view))
            self.assertEqual(set(buttons(view)), {"Refresh", "Back to standings"})

    async def test_membership_loss_and_wrong_user_cannot_publish(self):
        view = await self.weekly().render()
        self.read.reset_mock()
        self.event.user.id = 1
        await buttons(view)["Refresh"].callback(self.event)
        self.assertTrue(self.event.response.send_message.call_args.kwargs["ephemeral"])
        self.event.user.id = 7
        self.event.guild_id = 47
        await buttons(view)["Next"].callback(self.event)
        self.read.assert_not_called()
        self.event.guild_id = 42
        self.scope.side_effect = [self.scope.return_value, (42, 42, [1])]
        await buttons(view)["Next"].callback(self.event)
        self.read.assert_called_once()
        self.event.edit_original_response.assert_not_called()
        self.assertTrue(self.event.followup.send.call_args.kwargs["ephemeral"])

    async def test_stale_click_and_timeout(self):
        view = await self.weekly().render()
        updated = await self.click(view, "Next")
        await buttons(view)["Next"].callback(self.event)
        self.assertIn("latest controls", self.event.followup.send.call_args.args[0])
        self.event.edit_original_response.assert_awaited_once()
        await updated.on_timeout()
        self.assertTrue(all(b.disabled for b in buttons(updated).values()))

    async def test_personal_changes_and_ties_are_distinct_from_rank(self):
        rows = (weekly.Movement(1, "A", 1, 2000, 15, 2, 2000),
                weekly.Movement(2, "B", 2, 2000, 10, 1, 1950),
                weekly.Movement(3, "C", 3, 1900, 12))
        self.assertIn("You lead", display._personal(rows[0], rows, 5))
        self.assertIn("No rating change", display._personal(rows[0], rows, 5))
        self.assertIn("Tied with #1", display._personal(rows[1], rows, 5))
        self.assertIn("+50 rating", display._personal(rows[1], rows, 5))
        self.assertIn("Down 1 place", display._personal(rows[1], rows, 5))
        self.assertIn("No Monday rank", display._personal(rows[2], rows, 5))
        self.assertIn("unranked", display._personal(None, rows, 5))

    async def test_component_budget_and_mention_safety(self):
        rows = tuple(weekly.Movement(i, "@everyone\n**[X](url)**<@1>" + "😀"*32,
                                     i, 3000-i, 30, 12-i, 2900+i) for i in range(1, 12))
        self.read.return_value = weekly.Report(MONDAY, MONDAY, rows)
        view = await self.weekly().render()
        self.assertLessEqual(len(text(view).encode("utf-16-le")) // 2, 4000)
        self.assertNotIn("@", text(view))
        self.assertNotIn("](url)", text(view))
        self.assertLessEqual(len(list(view.walk_children())), 40)
        self.assertTrue(all(len(c.children) <= 10 for c in view.children))
        self.assertTrue(all(len(i.children) <= 5 for i in view.walk_children() if isinstance(i, ui.ActionRow)))

    async def test_custom_arrows_are_outside_code_spans_and_survive_serialization(self):
        up, down = "<:pcl_weekly_up_v1:123456789012345671>", "<:pcl_weekly_down_v1:123456789012345672>"
        with patch.dict(rank_icons.WEEKLY, {"up": up, "down": down}):
            view = await self.weekly().render()
            payload = view.to_components()
            self.assertIn(down + " Down 3 places", payload[0]["components"][2]["content"])
            listing = payload[1]["components"][2]["content"]
            self.assertIn(up + " Up 1 place", listing)
            self.assertIn(down + " Down 1 place", listing)
            self.assertIn("🔵 Held rank", listing)
            self.assertNotIn("`<:", listing)
            self.assertLessEqual(view.content_length(), 4000)
            new = await self.click(view, "New 1")
            self.assertIn("New to board", text(new))
            self.assertNotIn("🔵", text(new))
            self.read.return_value = weekly.Report(MONDAY + timedelta(days=1), None, report().rows)
            missing = await self.click(new, "Refresh")
            self.assertNotIn("🔵", text(missing))
            self.assertNotIn("<:", text(missing))

    async def test_fallback_is_readable_when_rating_and_rank_move_differently(self):
        with patch.dict(rank_icons.WEEKLY, {}, clear=True):
            for prior, old_rating, label in [(3, 2100, "🟢 ↑ Up 1 place"),
                                             (1, 1900, "🔴 ↓ Down 1 place"),
                                             (2, 1900, "🔵 Held rank")]:
                row = weekly.Movement(2, "Tester", 2, 2000, 6, prior, old_rating)
                self.assertEqual(display._movement(row), label)
                self.assertIn(label, display._personal(row, report().rows, 5))
                self.assertIn(label, display._line(row, 2))
            entrant = weekly.Movement(2, "New", 2, 2000, 6)
            self.assertEqual(display._movement(entrant), "New to board")


class ApplicationArrows(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.entries = [self.emoji(f"pcl_rank_{tier.lower()}_v1", i)
                        for i, tier in enumerate(rank_icons.TIERS, 1)]
        self.bot = Mock(fetch_application_emojis=AsyncMock(return_value=self.entries),
                        create_application_emoji=AsyncMock())
        self.enterContext(patch.dict(rank_icons.WEEKLY, {}, clear=True))

    @staticmethod
    def emoji(name, uid, available=True):
        return discord.Emoji(guild=NS(id=0), state=Mock(),
                             data={"name": name, "id": str(uid), "available": available})

    async def start(self):
        tiers = {}
        rank_icons.start(self.bot, 42, tiers)
        await self.bot.rank_icon_task
        return tiers

    async def test_first_ready_creates_only_missing_assets_then_reuses_them(self):
        up = self.emoji("pcl_weekly_up_v1", 123456789012345671)
        down = self.emoji("pcl_weekly_down_v1", 123456789012345672)
        self.bot.create_application_emoji.side_effect = [up, down]
        tiers = await self.start()
        self.assertEqual(set(tiers), set(rank_icons.TIERS))
        self.assertEqual(rank_icons.WEEKLY, {"up": str(up), "down": str(down)})
        self.bot.fetch_application_emojis.assert_awaited_once()
        self.assertEqual(self.bot.create_application_emoji.await_count, 2)
        for i, direction in enumerate(("up", "down")):
            args = self.bot.create_application_emoji.await_args_list[i].kwargs
            self.assertEqual(args["name"], f"pcl_weekly_{direction}_v1")
            self.assertEqual(args["image"], (rank_icons.ASSETS / f"weekly_{direction}.png").read_bytes())
            self.assertTrue(args["image"].startswith(b"\x89PNG"))
            self.assertLess(len(args["image"]), 256*1024)
        self.entries.extend((up, down))
        self.bot.create_application_emoji.reset_mock()
        rank_icons.WEEKLY.clear()
        await self.start()
        self.bot.create_application_emoji.assert_not_awaited()
        self.assertEqual(rank_icons.WEEKLY, {"up": str(up), "down": str(down)})

    async def test_no_upload_after_failed_lookup(self):
        self.bot.fetch_application_emojis.side_effect = RuntimeError()
        with self.assertLogs("rank_icons", level="WARNING"):
            await self.start()
        self.bot.create_application_emoji.assert_not_awaited()
        self.assertEqual(rank_icons.WEEKLY, {})

    async def test_partial_failure_preserves_other_arrow_and_unavailable_falls_back(self):
        up = self.emoji("pcl_weekly_up_v1", 123456789012345671)
        self.entries.append(up)
        self.bot.create_application_emoji.side_effect = PermissionError()
        with self.assertLogs("rank_icons", level="WARNING"):
            await self.start()
        self.assertEqual(rank_icons.WEEKLY, {"up": str(up)})
        self.assertIn("🔴 ↓ Down", display._movement(report().rows[1]))
        self.entries.append(self.emoji("pcl_weekly_down_v1", 123456789012345672, available=False))
        self.bot.create_application_emoji.reset_mock()
        await self.start()
        self.bot.create_application_emoji.assert_not_awaited()
        self.assertEqual(rank_icons.WEEKLY, {"up": str(up)})


class Publication(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.due = self.enterContext(patch.object(weekly, "due", return_value=True))

    async def test_no_capture_worker_on_ordinary_refresh(self):
        fixture = test_leaderboard_post.PermanentBoard()
        self.addCleanup(fixture.doCleanups)
        await fixture.asyncSetUp()
        self.due.return_value = False
        with patch.object(weekly, "capture_if_due") as capture:
            await fixture.service.update()
            capture.assert_not_called()
        fixture.ch.send.assert_awaited_once()

    async def test_failed_snapshot_is_independent_of_the_public_panel(self):
        fixture = test_leaderboard_post.PermanentBoard()
        self.addCleanup(fixture.doCleanups)
        await fixture.asyncSetUp()
        with patch.object(weekly, "capture_if_due", side_effect=RuntimeError("sensitive")) as capture:
            with self.assertLogs(level="WARNING") as logs:
                await fixture.service.update()
            self.assertEqual(capture.call_args.args, (fixture.db, fixture.scope()))
            self.assertNotIn("sensitive", str(logs.output))
        msg, = fixture.ch.posts
        self.assertNotIn("Weekly movement", buttons(msg.view))
        self.assertIn("Current season", text(msg.view))

    async def test_roster_renewed_after_wait_and_checked_before_capture_and_post(self):
        fixture = test_leaderboard_post.PermanentBoard()
        self.addCleanup(fixture.doCleanups)
        await fixture.asyncSetUp()
        snapshots = [(42, 42, [1, 2]), (42, 42, [1]), (42, 42, [2]),
                     (42, 42, [2]), (42, 42, [1, 2])]
        fixture.scope.side_effect = snapshots
        observed = []

        def capture(conn, scope, *, still_current):
            observed.append((scope, still_current()))

        with patch.object(weekly, "capture_if_due", side_effect=capture):
            await fixture.service.update(force=True)
        self.assertEqual(observed, [(snapshots[1], False)])
        fixture.read.assert_called_once_with(snapshots[3], board.Filters())
        fixture.ch.send.assert_not_awaited()
        self.assertTrue(fixture.service.result)
