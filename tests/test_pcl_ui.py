"""Exercise discord.py serialization, registration and dispatch without a gateway."""
import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock

import discord
from discord.ext import commands
from discord.http import handle_message_parameters

import opgg_submissions
import pcl_ui as ui
import ticket_completion
import ticketing
import signup_sandbox


def games():
    tree = ast.parse(Path("bot.py").read_text(encoding="utf8"))
    names = {"ReadyControls", "QueueLauncherView", "QueueTeamsView", "QueueRestartView",
             "MatchResultView", "build_queue_embed", "clean_player_line", "clean_waitlist_line"}
    ns = dict(discord=discord, pcl_ui=ui, queue_locked=False, ready_check=None,
              MAX_QUEUE_SIZE=10, active_queue_type="open", QUEUE_TYPES={"open": "Open"},
              queue_expiration_text=lambda: "<t:1800000000:R>", queue_color=lambda: ui.TEAL,
              calculate_overall_from_selected_roles=lambda p: p["rating"],
              role_emoji=lambda _: "<:support:123456789012345678>",
              rank_emoji=lambda _: "<:emerald:123456789012345678>", rank_for_rating=lambda _: "Emerald")
    nodes = [node for node in tree.body if getattr(node, "name", None) in names]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "bot.py", "exec"), ns)
    return ns


def wire(view):
    with handle_message_parameters(view=view) as params:
        assert params.payload["flags"] & 32768
        nodes = params.payload["components"]
        assert all(c["type"] == 17 for c in nodes)
        assert len(list(ui.walk(nodes))) <= 40
        assert sum(len(c.get("content", "")) for c in ui.walk(nodes)) <= 4000
        for index, item in enumerate(ui.walk(nodes), 1):
            if not item.get("id"):
                item["id"] = index
        return NS(id=40, flags=discord.MessageFlags(components_v2=True), embeds=[],
                  components=[discord.components._component_factory(c) for c in nodes])


def click(uid=9):
    return NS(user=NS(id=uid), channel_id=50, message=NS(id=40), response=NS(defer=AsyncMock(), send_message=AsyncMock()),
              edit_original_response=AsyncMock(), followup=NS(send=AsyncMock()), data={})


class Modernization(unittest.IsolatedAsyncioTestCase):
    async def test_queue_empty_full_unicode_and_long_waitlist(self):
        game = games()
        player = dict(name="星⚔️"*80, rating=2710, primary_role="Mid", secondary_role="Fill",
                      avoided_role="Support", forced_fill_secondary=True)
        for size, waiting in [(0, 0), (9, 0), (10, 3), (10, 1000)]:
            game.update(coverage_blocked=lambda: False, player_queue=dict.fromkeys(range(size), player),
                        waitlist_queue=dict.fromkeys(range(waiting), player))
            layout = ui.layout(game["build_queue_embed"](), game["QueueTeamsView"]())
            post = wire(layout)
            header_row = ui.components(post)[0]["components"][1]
            self.assertEqual([c["label"] for c in header_row["components"]], ["JOIN", "LEAVE"])
            self.assertEqual([c["style"] for c in header_row["components"]], [3, 4])
            self.assertIn(f"{size}/10 registered", ui.text(post))
            self.assertIn(f"Waitlist · {waiting}", ui.text(post))
            self.assertEqual(ui.text(post).count("Available"), 10-size)
            self.assertTrue(ui.current(post, layout))

    async def test_persistent_routes_across_two_processes(self):
        game = games()
        game.update(queue_snapshot_restored=True, queue_message_id=40, queue_channel_id=50)
        factories = [game[k] for k in ("QueueTeamsView", "QueueLauncherView", "QueueRestartView",
                                        "ReadyControls", "MatchResultView")]
        factories += [lambda cls=cls: cls(NS()) for cls in (
            ticketing.PanelView, ticketing.TicketView, ticketing.ReturnLauncher,
            ticket_completion.CompletionView, opgg_submissions.PlayerPanel,
            opgg_submissions.ReviewPanel, signup_sandbox.SandboxView)]
        previous = {}
        for restart in range(2):
            client = commands.Bot(command_prefix="!", intents=discord.Intents.none())
            callbacks = {}
            for factory in factories:
                controller = factory()
                client.add_view(controller)
                for button in controller.children:
                    self.assertNotIn(button.custom_id, callbacks)
                    button.callback = callbacks[button.custom_id] = AsyncMock()
                if isinstance(controller, opgg_submissions.PlayerPanel):
                    layout = opgg_submissions.panel_layout(NS(), NS(enabled=True), {})
                else:
                    layout = ui.layout(content="PCL", controller=controller)
                self.assertTrue(layout.is_finished())
                for item in ui.walk(ui.components(wire(layout))):
                    if "custom_id" in item:
                        previous.setdefault(item["custom_id"], item["type"])
            self.assertEqual(set(previous), set(callbacks))
            for uid in (9, 10):
                for key, kind in previous.items():
                    client._connection._view_store.dispatch_view(kind, key, click(uid))
            await asyncio.sleep(0)
            self.assertTrue(all(cb.await_count == 2 for cb in callbacks.values()))
            expired = click()
            expired.message.id = 39
            client._connection._view_store.dispatch_view(previous["queue_clear"], "queue_clear", expired)
            await asyncio.sleep(0)
            self.assertEqual(callbacks["queue_clear"].await_count, 2)
            self.assertTrue(expired.response.send_message.await_args.kwargs["ephemeral"])

    async def test_nested_select_keeps_original_controller_and_values(self):
        client = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        selections = []

        class Picker(ui.View):
            @discord.ui.select(options=[discord.SelectOption(label=name) for name in ("Top", "Mid")])
            async def pick(self, interaction, select):
                selections.append((interaction.user.id, select.values[0]))
                await interaction.response.defer()

        picker = Picker()
        post = wire(ui.card(content="Role", view=picker)["view"])
        key = next(c["custom_id"] for c in ui.walk(ui.components(post)) if c["type"] == 3)
        store = client._connection._view_store
        store.add_view(picker, post.id)
        for uid, role in ((9, "Mid"), (10, "Top")):
            interaction = click(uid)
            interaction.data = dict(component_type=3, custom_id=key, values=[role])
            store.dispatch_view(3, key, interaction)
        await asyncio.sleep(0)
        self.assertEqual(selections, [(9, "Mid"), (10, "Top")])
        picker.stop()

    async def test_legacy_v2_ownership_and_inert_redaction(self):
        marker = "PCL signup ticket #19"
        legacy = NS(embeds=[discord.Embed().set_footer(text=marker)], components=[])
        self.assertTrue(ui.marked(legacy, marker))
        for body in ("First", "Refreshed", "Inactive"):
            layout = ui.layout(content=body, marker=marker)
            post = wire(layout)
            self.assertTrue(ui.marked(post, marker))
            self.assertFalse(ui.marked(post, marker+"0"))
            self.assertNotIn(marker, ui.text(post))
            self.assertEqual(ui.text(post), body)
            self.assertFalse(layout.is_dispatchable())

    async def test_live_pager_authorization_timeout_and_edit(self):
        client = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        page = AsyncMock(return_value=discord.Embed(title="Page two"))
        view = ui.Pager(9, 1, page)
        post = wire(ui.card(discord.Embed(title="Page one"), view)["view"])
        client._connection.store_view(view, post.id)
        self.addCleanup(view.stop)
        outsider, owner = click(10), click()
        for interaction in (outsider, owner):
            client._connection._view_store.dispatch_view(2, view.following.custom_id, interaction)
            await asyncio.sleep(0)
        outsider.response.send_message.assert_awaited_once()
        owner.response.defer.assert_awaited_once()
        page.assert_awaited_once_with(2)
        self.assertIn("Page two", ui.text(wire(owner.edit_original_response.await_args.kwargs["view"])))
        view.message = NS(edit=AsyncMock())
        await view.on_timeout()
        self.assertTrue(all(c.disabled for c in view.children))

    async def test_result_controls_preserve_teams_and_code(self):
        game = games()
        e = discord.Embed(title="Match Ready", description="Fictional lobby")
        for side in ("Blue", "Red"):
            e.add_field(name=side+" Team", value="Test roster")
        post = wire(ui.layout(e, game["MatchResultView"](), split=True))
        original = ui.text(post)
        for controls in (game["MatchResultView"](), None):
            post = wire(ui.result_controls(post, controls))
            self.assertEqual(ui.text(post), original)
            ids = [c for c in ui.walk(ui.components(post)) if c.get("custom_id")]
            self.assertEqual(len(ids), 2 if controls else 0)
