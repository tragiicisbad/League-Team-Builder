"""Exercise !matches and the real Components V2 controls without a Discord connection."""

import asyncio
from dataclasses import replace
from datetime import date
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

import discord
from discord.ext import commands
from discord.http import handle_message_parameters

from match_explorer import ALL, CURRENT, NO_MENTIONS, Explorer, Search, data, detail_key, open_matches

PAST = ("Autumn", "2026-11-30 12:00")
DAY = date(2026, 12, 25)
TEAM = tuple(data.Player(f"Player {uid}", role, uid) for uid, role in
             enumerate(("Top", "Jungle", "Mid", "ADC", "Support") * 2, 1))
GAMES = tuple(data.Match(n, f"2026-12-{19+n:02d} 09:13", "blue" if n % 2 else "red",
                         CURRENT, TEAM[:5], TEAM[5:], 8420, 8510, 30) for n in range(7, 0, -1))
REPORT = data.Report((PAST,), GAMES, True)


def click(uid=42, guild=10, message=77):
    return NS(id=80, user=NS(id=uid), guild_id=guild, message=NS(id=message), data={}, extras={},
              response=AsyncMock(), edit_original_response=AsyncMock(), followup=AsyncMock())


def text(view):
    return "\n".join(x.content for x in view.walk_children() if isinstance(x, discord.ui.TextDisplay))


def control(view, label, index=0):
    return [c for c in view.walk_children() if label in (getattr(c, "placeholder", None),
                                                         getattr(c, "label", None))][index]


class ExplorerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.load = self.enterContext(patch("match_explorer.data.load", return_value=REPORT))
        self.guild = NS(id=10, members=[NS(id=i, bot=i == 11) for i in range(1, 12)])
        self.card = Explorer(self.guild, 42)
        self.card.message = NS(id=77, edit=AsyncMock())
        self.card.render(Search(), REPORT)
        self.addCleanup(self.card.stop)

    def check_wire(self):
        v = self.card
        with handle_message_parameters(view=v, allowed_mentions=NO_MENTIONS) as message:
            p = message.payload
            self.assertTrue(p["flags"] & (1 << 15))
            self.assertEqual(p["allowed_mentions"]["parse"], [])
            self.assertNotIn("embeds", p)
            self.assertEqual([c["type"] for c in p["components"]], [17])
        self.assertLessEqual(len(list(v.walk_children())), 40)
        self.assertLessEqual(len(text(v).encode("utf-16-le")) // 2, 4000)
        for item in v.walk_children():
            if isinstance(item, discord.ui.Select):
                self.assertLessEqual(len(item.options), 25)
                self.assertTrue(all(len(o.label.encode("utf-16-le")) // 2 <= 100 for o in item.options))

    async def change(self, label, index=0, value=None):
        item = control(self.card, label, index)
        i = click()
        if value is not None:
            i.data = {"values": [value]}
            item._refresh_state(i, i.data)
        await item.callback(i)
        i.response.defer.assert_awaited_once()
        i.edit_original_response.assert_awaited_once_with(view=self.card, allowed_mentions=NO_MENTIONS)
        self.check_wire()
        return i

    async def dates(self, first, last):
        i = click()
        await control(self.card, "Edit dates" if self.card.state.start else "Dates").callback(i)
        modal = i.response.send_modal.await_args.args[0]
        for label, value in zip(modal.children, [first, last], strict=True):
            label.component._value = value
        submit = click()
        await modal.on_submit(submit)
        return submit

    async def test_guild_and_arguments_before_read(self):
        ctx = NS(author=NS(id=42), send=AsyncMock())
        for guild, target in ((None, ""), (NS(id=99), ""), (self.guild, "@everyone"),
                              (self.guild, "0"), (self.guild, "9223372036854775808")):
            ctx.guild = guild
            await open_matches(ctx, target, 10)
            self.assertNotIn("view", ctx.send.await_args.kwargs)
        self.load.assert_not_called()
        for target, expected in (("", None), ("<@!3>", 3), ("<@3>", 3), ("3", 3)):
            await open_matches(ctx, target, 10)
            kwargs = ctx.send.await_args.kwargs
            self.assertEqual(kwargs["view"].state, Search(player_id=expected))
            self.assertEqual(kwargs["allowed_mentions"].to_dict()["parse"], [])
            self.load.assert_called_with(10, season=CURRENT, player_id=expected, start=None,
                                         end=None, member_ids=frozenset(range(1, 11)))

    async def test_nested_view_dispatch_and_cross_page_details(self):
        v = self.card
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        bot._connection.store_view(v, 77)
        item = control(v, "View", 4)
        i = click()
        i.data["custom_id"] = item.custom_id
        bot._connection._view_store.dispatch_view(item.type.value, item.custom_id, i)
        for _ in range(100):
            if i.edit_original_response.await_count:
                break
            await asyncio.sleep(.005)
        i.edit_original_response.assert_awaited_once()
        self.assertIn("MATCH #3", text(v))
        self.assertIn("Blue victory", text(v))
        self.assertIn("Team base change   **±30**", text(v))
        self.assertIn("Personal rating changes can differ", text(v))
        await self.change("Older")
        self.assertIn("MATCH #2", text(v))
        self.assertEqual(v.state.page, 1)
        await self.change("Older")
        self.assertTrue(control(v, "Older").disabled)
        await self.change("Newer")
        await self.change("Back to list")
        self.assertIn("Page 2 of 2", text(v))
        self.assertTrue(control(v, "Next").disabled)
        await self.change("Previous")
        self.assertTrue(control(v, "Previous").disabled)
        await self.change("Next")
        self.assertEqual(v.state.page, 1)

    async def test_filter_combination_win_counts_roles_and_reset(self):
        await self.change("Next")
        await self.change("Filter by player", value="3")
        self.assertEqual(self.card.state.page, 0)
        self.assertIn("4W / 3L", text(self.card))
        self.assertIn("Loss · Blue · Mid", text(self.card))
        await self.change("Choose a season", value="1")
        result = await self.dates("2026-12-25", "2026-12-26")
        result.edit_original_response.assert_awaited_once()
        self.assertEqual(self.card.state, Search(ALL, 3, DAY, date(2026, 12, 26)))
        self.assertEqual(self.load.call_args.kwargs["start"], DAY)
        await self.change("View")
        self.assertIn("**Player 3**", text(self.card))
        await self.change("Back to list")
        await self.change("All dates")
        self.assertEqual(self.card.state, Search(ALL, 3))
        await self.change("All players")
        self.assertEqual(self.card.state, Search(ALL))
        await self.change("Reset")
        self.assertEqual(self.card.state, Search())

    async def test_duplicate_click_during_http_edit_is_acknowledged_once(self):
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        store = bot._connection
        store.store_view(self.card, 77)
        button = control(self.card, "Next")
        first, second = click(), click()

        async def slow_edit(**kwargs):
            second.data["custom_id"] = button.custom_id
            store._view_store.dispatch_view(button.type.value, button.custom_id, second)
            for _ in range(100):
                if second.response.send_message.await_count:
                    break
                await asyncio.sleep(.005)
            store.store_view(self.card, 77)

        first.edit_original_response.side_effect = slow_edit
        await button.callback(first)
        self.assertTrue(second.response.send_message.await_args.kwargs["ephemeral"])
        self.assertEqual(self.card.state.page, 1)
        self.load.assert_called_once()

    async def test_old_date_modal_cannot_overwrite_a_new_page(self):
        opened = click()
        await control(self.card, "Dates").callback(opened)
        modal = opened.response.send_modal.await_args.args[0]
        await self.change("Next")
        i = click()
        await modal.on_submit(i)
        self.assertTrue(i.response.send_message.await_args.kwargs["ephemeral"])
        self.assertEqual(self.card.state, Search(page=1))
        self.load.assert_called_once()

    async def test_reused_archive_labels_show_precise_timestamps(self):
        archives = tuple(("🌊" * 64, f"2026-11-30 12:01:03.0000{i:02}") for i in range(2))
        self.card.render(Search(), replace(REPORT, archives=archives))
        options = control(self.card, "Choose a season").options
        self.assertNotEqual(options[2].label, options[3].label)
        self.assertIn(archives[1][1], options[3].label)
        self.check_wire()

    async def test_single_day_empty_results_invalid_dates_and_clear(self):
        for first, last in [("2026-02-29", ""), ("", "2026-12-25"),
                            ("2026-12-26", "2026-12-25"), ("20261225", "")]:
            result = await self.dates(first, last)
            self.assertTrue(result.response.send_message.await_args.kwargs["ephemeral"])
        self.load.assert_not_called()
        self.load.return_value = replace(REPORT, matches=())
        await self.dates("2026-12-25", "")
        self.assertEqual(self.card.state, Search(start=DAY, end=DAY))
        self.assertIn("No matches on these dates", text(self.card))
        await self.dates("", "")
        self.assertEqual(self.card.state, Search())

    async def test_archives_are_distinct_and_dropdown_pages_bounded(self):
        archives = tuple(("Autumn", f"2026-{m:02}-{d:02}") for m in (2, 1) for d in range(25, 0, -1))
        later = replace(GAMES[0], season=archives[0])
        earlier = replace(GAMES[0], season=archives[21], winner="red")
        report = data.Report(archives, (later, earlier), True)
        self.card.render(Search(ALL), report)
        self.load.return_value = report
        await self.change("View", 1)
        self.assertIn(archives[21][1], text(self.card))
        self.assertIn("Red victory", text(self.card))
        await self.change("Back to list")
        await self.change("Choose a season", value="older")
        self.load.return_value = replace(report, matches=(earlier,))
        await self.change("Choose a season", value="2")
        self.assertEqual(self.card.state.season, archives[21])
        await self.change("Choose a season", value="newer")
        self.assertEqual(self.card.state.offset, 0)

    async def test_rollover_or_removed_result_never_opens_another_match(self):
        self.load.return_value = replace(REPORT, matches=(replace(GAMES[0], played="2027-01-01"),))
        await self.change("View")
        self.assertIsNone(self.card.state.detail)
        self.assertIn("no longer available", text(self.card))
        self.load.return_value = data.Report((), (), False)
        await self.change("Filter by player", value="3")
        self.assertIn("player is unavailable", text(self.card))
        self.assertNotIn("Player 3", text(self.card))
        self.assertNotIn("0 completed", text(self.card))

    async def test_unknown_fields_and_escaped_names(self):
        game = replace(GAMES[0], played=None, base_change=None, blue_rating=None, red_rating=None,
                       blue=(data.Player("<@42> @everyone *name*", None, 3), *TEAM[1:5]))
        self.card.render(Search(detail=detail_key(game)), replace(REPORT, matches=(game,)))
        self.check_wire()
        self.assertIn("Date unavailable", text(self.card))
        self.assertIn("`—", text(self.card))
        for value in ("@everyone", "<@42>", "*name*", "rating"):
            self.assertNotIn(value, text(self.card))

    async def test_owner_guild_message_busy_timeout_and_stale_controls(self):
        v = self.card
        item = control(v, "Next")
        for i in (click(uid=8), click(guild=2), click(message=2)):
            await item.callback(i)
            self.assertTrue(i.response.send_message.await_args.kwargs["ephemeral"])
        async with v.lock:
            await item.callback(click())
        await control(v, "Previous").callback(click())
        self.load.assert_not_called()
        await self.change("Next")
        await item.callback(click())
        await v.on_timeout()
        self.assertTrue(all(c.disabled for c in v.walk_children() if hasattr(c, "disabled")))
        v.message.edit.assert_awaited_once()
        await control(v, "Previous").callback(click())
        self.load.assert_called_once()

    async def test_malformed_and_stale_selects_do_not_read(self):
        for label, values in (("Choose a season", ["-1"]), ("Choose a season", ["older"]),
                              ("Filter by player", []), ("Filter by player", ["unknown"])):
            item = control(self.card, label)
            i = click()
            item._refresh_state(i, {"values": values})
            await item.callback(i)
            self.assertTrue(i.response.send_message.await_args.kwargs["ephemeral"])
        self.load.assert_not_called()

    async def test_failed_read_or_edit_keeps_controls_usable_and_errors_private(self):
        original = control(self.card, "Next")
        for fail_read in (True, False):
            i = click()
            failure = OSError("confidential")
            self.load.side_effect = failure if fail_read else None
            if not fail_read:
                i.edit_original_response.side_effect = failure
            with self.assertLogs(level="WARNING") as logs:
                await original.callback(i)
            self.assertNotIn("confidential", str(logs.output) + str(i.followup.send.await_args))
            self.assertTrue(i.followup.send.await_args.kwargs["ephemeral"])
            self.assertEqual(self.card.state, Search())
            self.assertIs(original, control(self.card, "Next"))
        await self.change("Next")
