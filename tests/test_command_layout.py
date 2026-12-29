"""Offline directory inventory, UI payloads and consolidation of existing managed posts."""
from collections import Counter
from copy import deepcopy
import re
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

import discord
from discord.ext import commands
from discord.http import handle_message_parameters

import command_catalog as catalog
import command_directory as directory
import command_publication as pub
import pcl_ui
from test_command_directory import Fixture, inventory


OMISSIONS = {"!signup", "/signup", "!help", "!ping", "!leaderboard2", "!leaderboard3",
             "/changeroles", "/cooldown"}


def content(inv, audience):
    return "\n".join(text for page in catalog.cards(inv, audience).values() for text in page)


class Layout(unittest.IsolatedAsyncioTestCase):
    async def test_twitch_prefix_shortcut(self):
        client = inventory()
        command = client.get_command("twitch")
        import bot
        self.assertIsNone(client.tree.get_command("twitch"))
        self.assertEqual(command.extras["directory"].access, catalog.PLAYER)
        ctx = NS(send=AsyncMock())
        with patch.object(bot, "tournament_service", None):
            await command.callback(ctx)
        ctx.send.assert_awaited_once()
        disabled = ctx.send.await_args.kwargs["view"]
        self.assertFalse(any(isinstance(b, discord.ui.Button) for b in disabled.walk_children()))
        ctx.send.reset_mock()
        with patch.object(bot, "tournament_service", NS(live_origin="https://example.org")):
            await command.callback(ctx)
        ctx.send.assert_awaited_once()
        panel = ctx.send.await_args.kwargs["view"]
        self.assertEqual([b.url for b in panel.walk_children() if isinstance(b, discord.ui.Button)],
                         ["https://example.org/#profile", "https://example.org/live"])

    async def test_every_visible_registration_and_alias_appears_once(self):
        bot = inventory()
        inv = catalog.discover(bot, tickets=True, riot=True)
        self.assertFalse(inv.unknown)
        self.assertEqual(set(inv.excluded), OMISSIONS | {"!addtestplayers", "!testsignup"})
        for retired in ("opggpanel", "syncopggroles", "pendingopgg"):
            self.assertIsNone(bot.get_command(retired))
        self.assertEqual(inv.total, 110)
        self.assertEqual(bot.get_command("fixresult").extras["directory"].access, catalog.NAMED_ADMIN)
        self.assertEqual(bot.get_command("mutenato").extras["directory"].access, catalog.PLAYER)
        self.assertEqual(bot.get_command("mutetravo").extras["directory"].access, catalog.PLAYER)
        self.assertEqual(bot.get_command("syncroles").extras["directory"].access, catalog.PRIVATE)
        self.assertIs(bot.get_command("syncprimaryroles"), bot.get_command("syncqueueroles"))
        self.assertIsNot(bot.get_command("syncroles"), bot.get_command("syncqueueroles"))
        expected = {key: [] for key in inv.entries}
        for prefix, commands_ in (("!", bot.walk_commands()), ("/", bot.tree.walk_commands())):
            for cmd in commands_:
                name = prefix + cmd.qualified_name
                if name in inv.excluded:
                    continue
                access = cmd.extras["directory"].access
                audience = access if access in ("player", "restricted") else "staff"
                expected[audience].extend([name, *(prefix + a for a in getattr(cmd, "aliases", ()))])
        for key, published, panels in (("player", 25, 1), ("staff", 58, 3), ("restricted", 17, 1)):
            self.assertEqual(inv.count(key), published)
            self.assertEqual(len(catalog.cards(inv, key)), panels)
            raw = content(inv, key)
            actual = re.findall(r"`([!/][^\s`]+)", raw)
            self.assertEqual(Counter(actual), Counter(expected[key]))
            self.assertEqual(len(actual), len(set(actual)))
            self.assertNotIn("Examples ", raw)
            self.assertNotIn("Aliases ", raw)
            self.assertEqual(sum(" — " in line for line in raw.splitlines()), published)
        player = content(inv, "player")
        self.assertNotIn("Utilities", player)
        for text in ("`!profile [@player]`", "`!matches [@player]`", "`!cooldown`", "`!leaderboard [page]`", "`/linkriot ", "`/sharehistory ", "`!twitch`"):
            self.assertIn(text, player)
        games, people, admin = ["\n".join(p) for p in catalog.cards(inv, "staff").values()]
        self.assertIn("`!result blue`", games)
        for name in ("communitysetup", "communitypanel", "communityrefresh", "communitystatus", "suggestionsetup", "suggestionstatus", "suggestionpanel"):
            self.assertIn(f"`!{name}`", admin)
        self.assertIn("🔒 `!vcsetup`", games)
        self.assertIn("`!setrating @player 2100`", people)
        self.assertIn("◆ `!setroles @player Mid Jungle Top`", people)
        self.assertIn("◆ `!seasonalaudit [@player]`", admin)
        self.assertIn("🔒 `!commandsetup`", admin)
        private = content(inv, "restricted")
        for phrase in ("No built-in undo", "immediate", "requires CONFIRM", "guarded batch undo available"):
            self.assertIn(phrase, private)

    async def test_winner_help_is_staff_only_with_required_arguments(self):
        for enabled in (True, False):
            inv = catalog.discover(inventory(), tickets=enabled, riot=enabled)
            games = "\n".join(catalog.cards(inv, "staff")["Game Operations/1"])
            entry, = [line for line in games.splitlines() if "!fixresult" in line]
            self.assertTrue(entry.startswith("◆ `!fixresult 42 blue`"))
            self.assertIn("◆ = Admin role or Administrator", games)
            for text in ("Reply", "#match-history", "game number", "blue or red", "idle", "rematch",
                         "DM", "confirm", "90 seconds", "ratings and coins", "Keeps signups"):
                self.assertIn(text, entry)
            self.assertNotIn("!fixresult", content(inv, "player"))
            self.assertNotIn("!rollback", games)

    async def test_new_hybrid_and_independent_slash_command(self):
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none(), help_command=None)
        doc = catalog.Reference("New category", catalog.PLAYER, "Show current form.")

        @bot.hybrid_command(extras={"directory": doc})
        async def form(ctx):
            pass

        @bot.command(extras={"directory": doc})
        async def separate(ctx):
            pass

        @bot.tree.command(name="separate", extras={"directory": doc})
        async def distinct(i: discord.Interaction):
            pass

        inv = catalog.discover(bot)
        self.assertEqual(inv.count("player"), 3)
        self.assertFalse(inv.unknown)
        self.assertEqual(set(inv.excluded), {"/form"})
        self.assertEqual(pub.invocations(content(inv, "player")), {"!form", "!separate", "/separate"})
        self.assertIn("**New category**", content(inv, "player"))
        bot.remove_command("form")
        self.assertNotIn("!form", content(catalog.discover(bot), "player"))

    async def test_page_boundaries_and_unicode(self):
        records = [f"`!game{i}` — " + "🎮" * 216 for i in range(17)]
        inv = catalog.Inventory({"staff": {"Future": records}}, [], {})
        pages = list(catalog.cards(inv, "staff").values())
        self.assertEqual(len(pages), 3)
        self.assertLessEqual(max(len(p[1]) for p in pages) - min(len(p[1]) for p in pages), 300)
        for entry in records:
            self.assertEqual(sum(p[1].count(entry) for p in pages), 1)
        for page in pages:
            view = catalog.render(page, "fixture", pub.viewer())
            with handle_message_parameters(view=view) as params:
                root, = params.payload["components"]
                self.assertEqual(root["accent_color"], pcl_ui.TEAL)
                self.assertEqual(root["type"], 17)
                self.assertLessEqual(len(list(pcl_ui.walk([root]))), 40)
                self.assertLessEqual(sum(catalog.units(n.get("content", "")) for n in pcl_ui.walk([root])), 4000)
                self.assertFalse(any(n.get("divider") is False for n in pcl_ui.walk([root])))
        inv.entries["staff"] = {"A": records[:5], "B": records[5:10]}
        pages = list(catalog.cards(inv, "staff").values())
        self.assertEqual(len(pages), 2)
        self.assertNotIn("**B**", pages[0][1])
        self.assertNotIn("**A**", pages[1][1])


class Migration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.f = f = Fixture()
        self.enterContext(f.transport())
        await f.setup()
        f.inv = catalog.discover(inventory(), tickets=True, riot=True)
        self.channels = deepcopy(f.channels)
        self.ids = {}
        self.foreign = []
        for audience in ("player", "staff"):
            channel = await f.guild.fetch_channel(f.state[audience])
            self.ids[audience] = []
            groups = dict(f.inv.entries[audience])
            if audience == "player":
                groups["Utilities"] = ["`!ping`", "`!help [command]`"]
                groups["Account Management"] = [*groups["Account Management"], "`!signup`", "`/signup`",
                                                "`/changeroles`"]
                groups["Queue & Games"] = [*groups["Queue & Games"], "`/cooldown`"]
                groups["Rankings & Standings"] = [*groups["Rankings & Standings"], "`!leaderboard2`", "`!leaderboard3`"]
            f.state.setdefault("order", {})[audience] = sorted(groups)
            for key in sorted(groups):
                slot = dict(category=key + "/1", token=audience + key, viewer=key == "Administration")
                root, header = pcl_ui.identity(pub.marker(channel, slot))
                old = discord.ui.LayoutView(timeout=None)
                box = discord.ui.Container(discord.ui.TextDisplay(f"## PCL\n### {key}", id=header), id=root)
                for entry in groups[key]:
                    box.add_item(discord.ui.Separator(visible=False))
                    box.add_item(discord.ui.TextDisplay(entry.replace(" — ", "\n")))
                if slot["viewer"]:
                    box.add_item(discord.ui.Section("Private", accessory=pub.viewer()))
                old.add_item(box)
                msg = await channel.send(view=old, allowed_mentions=pcl_ui.NONE)
                slot["id"] = msg.id
                self.ids[audience].append(msg.id)
                f.state["slots"][audience].append(slot)
            foreign = await channel.send(view=catalog.render(["Unrelated message"]), allowed_mentions=pcl_ui.NONE)
            self.foreign.append(foreign)

    def assert_migrated(self):
        f = self.f
        self.assertEqual(f.channels, self.channels)
        self.assertEqual(len(f.messages), 6)
        for msg in self.foreign:
            self.assertIn(msg, f.messages)
            self.assertEqual(pcl_ui.text(msg), "Unrelated message")
        for audience, count in (("staff", 3), ("player", 1)):
            slots = f.state["slots"][audience]
            self.assertEqual([s["id"] for s in slots], self.ids[audience][:count])
            self.assertEqual(f.state["order"][audience], list(catalog.cards(f.inv, audience)))
            for index, slot in enumerate(slots):
                msg = next(m for m in f.messages if m.id == slot["id"])
                self.assertTrue(pub.owned(msg, msg.channel, slot))
                self.assertEqual(pub.BUTTON in str(pcl_ui.components(msg)), audience == "staff" and index == 2)
                self.assertFalse(pub.invocations(pcl_ui.text(msg)) & OMISSIONS)
        f.http.edit_channel_permissions.assert_not_called()
        f.http.delete_channel_permissions.assert_not_called()
        self.assertEqual(f.http.create_channel.await_count, 2)

    async def test_migrate_restart_and_preview(self):
        f = self.f
        self.assertEqual([len(self.ids[k]) for k in ("player", "staff")], [7, 11])
        f.state["enabled"] = False
        await pub.reconcile(f.guild, f.app, f.state, f.inv, f.save, audit=True)
        self.assertEqual(f.edits, 0)
        await f.sync()
        self.assert_migrated()
        self.assertFalse(f.state["enabled"])
        f.state = deepcopy(f.state)
        await f.sync()
        self.assertEqual(f.state["edits"], 0)
        self.assert_migrated()
        service = directory.Directory(f.bot, f.app)
        service.inventory = lambda guild: f.inv
        i = NS(guild=f.guild, guild_id=42, user=NS(id=10), response=NS(defer=AsyncMock()),
               followup=NS(send=AsyncMock()), edit_original_response=AsyncMock())
        await service.preview(i, ["player", "staff", "restricted"])
        view = i.followup.send.await_args.kwargs["view"]
        for index, expected in enumerate(["Player Commands", "Game Operations", "Player Management",
                                          "Administration", "Restricted Commands"]):
            if index:
                await next(b for b in view.walk_children() if getattr(b, "label", "") == "Next").callback(i)
                view = i.edit_original_response.await_args.kwargs["view"]
            self.assertIn("PCL | " + expected, str(view.to_components()))
            self.assertEqual(pub.BUTTON in str(view.to_components()), index == 3)
            self.assertLessEqual(view.total_children_count, 40)

    async def test_interrupted_replacement_preserves_surplus_until_validated(self):
        f = self.f
        msg = next(m for m in f.messages if m.id == self.ids["staff"][2])
        edit = msg.edit
        msg.edit = AsyncMock(side_effect=OSError("lost edit"))
        with self.assertRaises(OSError):
            await f.sync()
        self.assertEqual(len(f.messages), 20)
        msg.edit = edit
        f.state = deepcopy(f.state)
        await f.sync()
        self.assert_migrated()

    async def test_interrupted_delete_recovers_lost_ack(self):
        f = self.f
        extra = next(m for m in f.messages if m.id == self.ids["staff"][3])
        async def lost():
            f.messages.remove(extra)
            raise OSError("lost delete")
        extra.delete = lost
        with self.assertRaises(OSError):
            await f.sync()
        f.state = deepcopy(f.state)
        await f.sync()
        self.assert_migrated()

    async def test_examples_registry_respects_current_audience_and_ownership(self):
        import asyncio
        f = self.f
        await f.sync()
        service = directory.Directory(f.bot, f.app)
        service.inventory = lambda guild: f.inv
        service.read = AsyncMock(return_value=f.state)
        controller = directory.Restricted(service)
        f.bot.add_view(controller)
        for audience, roles, allowed in (("player", [43], True), ("staff", [45], True),
                                         ("staff", [43], False), ("player", [], False)):
            slot = f.state["slots"][audience][-1]
            post = next(m for m in f.messages if m.id == slot["id"])
            self.assertIn(pub.EXAMPLES, str(pcl_ui.components(post)))
            f.http.get_member.return_value = f.member(18, roles)
            i = NS(user=NS(id=18), guild=f.guild, guild_id=42, channel_id=post.channel.id, message=post,
                   data={}, response=NS(defer=AsyncMock()), followup=NS(send=AsyncMock()))
            f.bot._connection._view_store.dispatch_view(2, pub.EXAMPLES, i)
            await asyncio.sleep(0)
            payload = i.followup.send.await_args.kwargs
            self.assertTrue(payload["ephemeral"])
            self.assertEqual("view" in payload, allowed)
            if allowed:
                example = str(payload["view"].to_components())
                self.assertNotIn("!factoryreset", example)
                self.assertIn("!duo" if audience == "player" else "!result", example)
                if audience == "player":
                    self.assertNotIn("!result", example)
                    self.assertNotIn("!fixresult", example)
                else:
                    self.assertIn("◆ `!fixresult 42 blue` · `!fixresult 42 red`", example)
                    self.assertIn("90 seconds", example)
            i.message = self.foreign[0]
            await controller.examples.callback(i)
            self.assertNotIn("view", i.followup.send.await_args.kwargs)

    async def test_refetch_must_match_before_cleanup(self):
        f = self.f
        msg = next(m for m in f.messages if m.id == self.ids["staff"][1])

        async def lost_edit(view, **kwargs):
            # Discord responds with the new payload but a subsequent fetch has stale content.
            return NS(id=msg.id, channel=msg.channel, author=msg.author, webhook_id=None, embeds=[],
                      components=[discord.components._component_factory(c) for c in view.to_components()])

        msg.edit = lost_edit
        with self.assertRaisesRegex(pub.Unsafe, "Replacement changed"):
            await f.sync()
        self.assertEqual(len(f.messages), 20)
        self.assertFalse(any(pcl_ui.text(m) == "Directory paused." for m in f.messages))

    async def test_future_growth_moves_viewer_to_last_admin_panel(self):
        f = self.f
        f.inv.entries["staff"]["New tools"] = [f"`!tool{i}` — " + "x" * 340 for i in range(20)]
        await f.sync()
        slots = f.state["slots"]["staff"]
        self.assertGreater(len(slots), 3)
        self.assertEqual([s["id"] for s in slots if s["viewer"]], [slots[-1]["id"]])
        self.assertTrue(slots[-1]["category"].startswith("Administration/"))
        del f.inv.entries["staff"]["New tools"]
        await f.sync()
        self.assert_migrated()
