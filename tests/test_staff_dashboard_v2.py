"""Offline wire and private-session checks using the installed discord.py."""
import asyncio
import copy
import unittest
from unittest.mock import AsyncMock, patch

import discord
from discord.ext import commands

import staff_dashboard as panel
import staff_dashboard_layout as ui
from staff_dashboard_health import PREFIX
from staff_dashboard_views import Dashboard, Page, MODULES
from test_staff_dashboard import fixture
from test_staff_dashboard_lifecycle import interaction


def sample(n=0, prefs=None):
    return ui.snapshot({
        "Attention": {"exceptions": n},
        "Tickets": dict(open=n, unclaimed=n, verification=n),
        "Moderation": dict(cooldowns=0, reviews=0),
        "Games": dict(completed=72, today=6, week=10),
    }, "9/10 players • 0 waiting", ui.registration({1: (True, False), 2: (False, False)}),
        True, [True]*6, prefs or {})


class Layout(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.service, self.guild, _ = fixture()

    def check(self, view):
        self.assertIsInstance(view, discord.ui.LayoutView)
        self.assertEqual(len(view.children), 1)
        self.assertIsInstance(view.children[0], discord.ui.Container)
        self.assertLessEqual(view.total_children_count, 40)
        self.assertLessEqual(view.content_length(), 4000)
        for item in view.walk_children():
            if isinstance(item, discord.ui.Select):
                self.assertLessEqual(len(item.options), 25)
            if isinstance(item, discord.ui.Button):
                self.assertLessEqual(len(item.label), 80)

    async def test_shared_layout_routes_and_conditional_review(self):
        for n in (0, 2, 10**12):
            view = Dashboard(self.service, sample(n))
            self.check(view)
            self.assertTrue(view.is_finished())
            root, = view.children
            self.assertEqual(root.accent_colour, ui.TEAL)
            sections = [c for c in root.children if isinstance(c, discord.ui.Section)]
            self.assertEqual(len(sections), 6 + bool(n))
            if n:
                self.assertIs(root.children[1], sections[0])
                self.assertEqual(sections[0].accessory.label, f"Review ({n:,})")
            else:
                self.assertNotIn("Review (", str(view.to_components()))
            routes = {c.accessory.custom_id.removeprefix(PREFIX) for c in sections}
            menu, = root.children[-1].children
            self.assertEqual(menu.custom_id, PREFIX + "quick")
            self.assertTrue(set(MODULES) - {"Attention"} <= routes | {x.value for x in menu.options})
            self.assertIn("50% registration complete", str(view.to_components()))
            self.assertNotIn(panel.MARK, str(view.to_components()))

    async def test_digest_tracks_nested_structure_without_time_or_generated_ids(self):
        wire = Dashboard(self.service, sample(1)).to_components()
        baseline = ui.digest(wire)
        fresh = copy.deepcopy(wire)
        header = fresh[0]["components"][0]
        header["id"] = 55
        header["content"] = header["content"].split("Updated")[0] + "Updated <t:111:R>"
        self.assertEqual(baseline, ui.digest(fresh))
        fresh[0]["components"][-1]["components"][0]["options"].pop()
        self.assertNotEqual(baseline, ui.digest(fresh))
        self.assertNotEqual(baseline, ui.digest(Dashboard(self.service, sample()).to_components()))

    async def test_preferences_threshold_and_system_signals(self):
        self.assertFalse(sample(10, {"notifications": False}).alerts)
        self.assertFalse(sample(10).critical)
        self.assertTrue(sample(1, {"threshold": 1}).critical)
        self.assertFalse(ui.snapshot({}, None, None, True, [None], {}).alerts)
        failed = ui.snapshot({"Tickets": None}, None, None, False, [False], {})
        self.assertTrue(failed.critical)
        self.assertEqual(failed.alerts[0][-1], "Health")
        self.assertNotIn("0 open", failed.details["Tickets"])

    async def test_private_attention_dispatch_and_sessions(self):
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        self.service.authorize = AsyncMock()
        self.service.open = AsyncMock()
        model = sample()
        model.alerts = [(label, 11, route) for _, _, label, route in ui.CATEGORIES]
        model.alerts.append(("System checks", 1, "Health"))
        calls = []
        for uid in (6, 7):
            i = interaction(uid)
            i.guild = self.guild
            i.message.id = uid + 100
            page = Page(self.service, self.guild, uid, "Attention")
            with patch.object(panel.store, "config", return_value={"preferences": {}}), \
                    patch.object(panel, "overview", AsyncMock(return_value=model)):
                await panel.attention(page, i)
            view = i.edit_original_response.await_args.kwargs["view"]
            self.check(view)
            bot._connection.store_view(view, i.message.id)
            self.addCleanup(view.stop)
            buttons = [b for b in view.walk_children() if getattr(b, "label", "") == "Review"]
            self.assertEqual(len(buttons), 9)
            more = next(b for b in view.walk_children() if getattr(b, "label", "") == "More alerts")
            with patch.object(panel.store, "config", return_value={"preferences": {}}), patch.object(
                    panel, "overview", AsyncMock(return_value=model)):
                await more.callback(i)
            second = i.edit_original_response.await_args.kwargs["view"]
            self.check(second)
            bot._connection.store_view(second, i.message.id)
            self.addCleanup(second.stop)
            buttons.extend(b for b in second.walk_children() if getattr(b, "label", "") == "Review")
            self.assertEqual(len(buttons), len(model.alerts))
            for b in buttons:
                j = interaction(uid)
                j.message.id = i.message.id
                j.data = {"custom_id": b.custom_id}
                bot._connection._view_store.dispatch_view(b.type.value, b.custom_id, j)
                calls.append(j)
        await asyncio.sleep(0)
        self.assertEqual([c.args[2] for c in self.service.open.await_args_list],
                         [route for _, _, route in model.alerts]*2)
        for i in calls:
            i.response.defer.assert_awaited_once_with(ephemeral=True, thinking=False)

    async def test_compact_long_private_card_and_session_close(self):
        page = Page(self.service, self.guild, 6, "Players")
        page.embed.description = "W"*3950
        page.select("Names", {i: "X"*200 for i in range(25)}, AsyncMock(), 0)
        i = interaction()
        await page.show(i)
        view = i.edit_original_response.await_args.kwargs["view"]
        self.check(view)
        self.service.authorize = AsyncMock()
        close = next(b for b in view.walk_children() if getattr(b, "label", None) == "Close")
        await close.callback(i)
        note = i.edit_original_response.await_args.kwargs["view"]
        self.check(note)
        self.assertFalse(note.is_dispatchable())
