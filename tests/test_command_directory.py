"""Real discord.py registration, permission resolution and V2 payloads. No Discord network."""
import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
from dataclasses import replace
import os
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
from test_opgg_setup import Server


def inventory():
    with patch.dict(os.environ, PYTHON_DOTENV_DISABLED="1", DISCORD_TOKEN="offline"), patch.object(commands.Bot, "run"):
        import bot
    return bot.bot


class Discovery(unittest.IsolatedAsyncioTestCase):
    async def test_all_registered_commands_have_directory_metadata(self):
        bot = inventory()
        inv = catalog.discover(bot, tickets=True, riot=True)
        self.assertFalse(inv.unknown, f"Add directory metadata for {inv.unknown}")
        self.assertEqual(inv.total, len(list(bot.walk_commands())) + len(list(bot.tree.walk_commands())))
        normal = str(inv.entries["player"]) + str(inv.entries["staff"])
        for cmd in bot.walk_commands():
            if cmd.extras["directory"].access == catalog.PRIVATE:
                for name in [cmd.name, *cmd.aliases]:
                    self.assertNotIn("!" + name, normal)
        self.assertIn("!commandsetup", normal)
        self.assertIn("!vcsetup", normal)
        self.assertIn("/linkriot", normal)
        self.assertIn("!strikes", normal)
        self.assertNotIn("!testsignup", normal)
        self.assertFalse(bot.get_command("coins"))
        self.assertIn("Command Directory", bot.staff_dashboard.routes)
        for action in ("setup", "status", "preview", "refresh", "repair"):
            cmd = bot.get_command("command" + action)
            self.assertEqual(cmd.extras["directory"].access, catalog.ADMIN)
            self.assertEqual(len(cmd.checks), 2)
        off = catalog.discover(bot, tickets=False, riot=False)
        self.assertTrue({"!ticketpanel", "/linkriot"} <= off.excluded.keys())
        for audience in inv.entries:
            for lines in catalog.cards(inv, audience).values():
                self.check(catalog.render(lines, "marker", pub.viewer()))

    def check(self, view):
        with handle_message_parameters(view=view) as params:
            self.assertTrue(params.payload["flags"] & 32768)
            self.assertEqual([c["type"] for c in params.payload["components"]], [17])
        self.assertLessEqual(view.content_length(), 4000)
        self.assertLessEqual(view.total_children_count, 40)

    async def test_runtime_group_aliases_signatures_reclassification_and_removal(self):
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none(), help_command=None)
        doc = catalog.Reference("Games", "player", "See games.", ("2",))

        @bot.group(extras={"directory": doc})
        async def game(ctx):
            pass

        @game.command(aliases=["recent"])
        async def logs(ctx, member: str, page: int = 1):
            pass

        self.assertIn("!game logs", catalog.discover(bot).unknown)
        logs.extras["directory"] = replace(doc, access="invalid")
        self.assertIn("!game logs", catalog.discover(bot).unknown)
        logs.extras["directory"] = doc
        found = str(catalog.discover(bot).entries["player"])
        self.assertIn("!game logs <member> [page=1]", found)
        self.assertIn("!game recent", found)
        logs.enabled = False
        self.assertIn("!game logs", catalog.discover(bot).excluded)
        logs.enabled = True
        logs.extras["directory"] = replace(doc, access=catalog.ADMIN, description="Manage games.")
        self.assertIn("Manage games.", str(catalog.discover(bot).entries["staff"]))
        game.remove_command("logs")
        logs.name = "renamed"
        logs.aliases = []
        game.add_command(logs)
        self.assertIn("!game renamed", str(catalog.discover(bot).entries))
        self.assertNotIn("!game logs", str(catalog.discover(bot).entries))
        game.remove_command("renamed")
        self.assertNotIn("renamed", str(catalog.discover(bot).entries))

    async def test_long_category_continues_without_detached_controls(self):
        inv = catalog.Inventory({"player": {"Games": ["x" * 500] * 75}}, [], {})
        pages = catalog.cards(inv, "player")
        self.assertGreater(len(pages), 1)
        for n, lines in enumerate(pages.values(), 1):
            self.assertIn(f"{n}/{len(pages)}", lines[0])
            self.check(catalog.render(lines))


class Fixture(Server):
    def __init__(self):
        super().__init__()
        self.guild._add_role(discord.Role(guild=self.guild, state=self.bot._connection,
                                          data=self.role(46, "Customs Admin", 4)))
        self.channels.append(dict(id=51, type=4, name="PCL", position=0))
        self.app = NS(STAFF_ROLE_NAMES=["Moderator", "Customs Admin"], VERIFIED_ROLE_NAME="Verified",
                      membership_guild_id=lambda: 42, native_tickets=None)
        self.plan = dict(roles=pub.roles(self.guild, self.app), category=51, token="fixture")
        self.state = {}
        self.save = AsyncMock()
        self.http.edit_channel = AsyncMock(side_effect=self.edit_channel)
        self.inv = catalog.Inventory({"staff": {"Administration": ["`!staffpanel`\nOpen."],
                                               "Games": ["`!teams`\nGenerate."]},
                                      "player": {"Games": ["`!queue`\nInspect."]},
                                      "restricted": {"Private": ["Sensitive."]}}, [], {})
        self.edits = 0
        self.seq = 100
        self.fail = False

    def edit_channel(self, cid, **kw):
        row = next(c for c in self.channels if c["id"] == cid)
        row["topic"] = kw["topic"]
        return row

    def transport(self):
        fixture = self

        async def history(channel, **kwargs):
            for m in fixture.messages:
                if m.channel.id == channel.id:
                    yield m

        async def fetch(channel, mid):
            for m in fixture.messages:
                if m.id == mid and m.channel.id == channel.id:
                    return m
            raise discord.NotFound(NS(status=404, reason="missing"), {"code": 10008})

        async def send(channel, **kwargs):
            fixture.seq += 1
            post = NS(id=fixture.seq, channel=channel, author=fixture.bot.user, webhook_id=None, embeds=[])

            def update(view, allowed_mentions):
                assert not allowed_mentions.everyone and not allowed_mentions.users and not allowed_mentions.roles
                post.components = [discord.components._component_factory(c) for c in view.to_components()]

            async def edit(**options):
                fixture.edits += 1
                update(**options)
                return post

            async def delete():
                fixture.messages.remove(post)

            post.edit, post.delete = edit, delete
            update(**kwargs)
            fixture.messages.append(post)
            if fixture.fail:
                fixture.fail = False
                raise OSError("lost response")
            return post

        return patch.multiple(discord.TextChannel, history=history, send=send, fetch_message=fetch)

    async def setup(self):
        await pub.configure(self.guild, self.app, self.state, deepcopy(self.plan), self.save)

    async def sync(self):
        await pub.reconcile(self.guild, self.app, self.state, self.inv, self.save)


class Publication(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.f = Fixture()
        self.enterContext(self.f.transport())
        await self.f.setup()

    async def test_permissions_and_stable_adoption(self):
        f = self.f
        for audience in ("staff", "player"):
            channel = await f.guild.fetch_channel(f.state[audience])
            for ids in ([], [43], [45], [46], [43, 45], [44]):
                m = discord.Member(data=f.member(18, ids), guild=f.guild, state=f.bot._connection)
                perms = channel.permissions_for(m)
                visible = bool({44, 45, 46}.intersection(ids) or (audience == "player" and 43 in ids))
                self.assertEqual(perms.view_channel, visible)
                if 44 not in ids:
                    self.assertFalse(any(getattr(perms, k) for k in pub.DENY))
        with self.assertRaises(pub.Unsafe):
            await f.setup()
        await pub.configure(f.guild, f.app, f.state, dict(f.plan, player=f.state["player"],
                                                         staff=f.state["staff"]), f.save)
        self.assertEqual(f.http.create_channel.await_count, 2)
        await f.sync()
        await f.sync()
        self.assertEqual((len(f.messages), f.edits), (3, 0))

    async def test_reconcile_repair_restart_and_no_foreign_writes(self):
        f = self.f
        f.fail = True
        with self.assertRaises(OSError):
            await f.sync()
        f.state = deepcopy(f.state)
        await f.sync()
        self.assertEqual(len(f.messages), 3)
        f.messages.pop(0)
        await f.sync()
        self.assertEqual(len(f.messages), 3)
        f.inv.entries["staff"].pop("Games")
        await f.sync()
        self.assertEqual(len(f.messages), 2)
        f.inv.entries["player"]["Games"][0] += " Updated."
        await f.sync()
        self.assertEqual(f.state["edits"], 1)
        f.messages[0].author = NS(id=777)
        with self.assertRaises(pub.Unsafe):
            await f.sync()

    async def test_unsafe_permissions_redact_staff(self):
        f = self.f
        await f.sync()
        staff = next(c for c in f.channels if c["id"] == f.state["staff"])
        staff["permission_overwrites"] = []
        with self.assertRaises(pub.Unsafe):
            await f.sync()
        self.assertTrue(all(pcl_ui.text(m) == "Directory paused." for m in f.messages
                            if m.channel.id == f.state["staff"]))

    async def test_private_persistent_dispatch_and_permission_revocation(self):
        f = self.f
        await f.sync()
        service = directory.Directory(f.bot, f.app)
        service.read = AsyncMock(return_value=f.state)
        service.inventory = lambda guild: f.inv
        controller = directory.Restricted(service)
        f.bot.add_view(controller)
        post = f.messages[0]
        self.assertIn(pub.BUTTON, str(pcl_ui.components(post)))
        for allowed in (True, False):
            f.http.get_member.return_value = f.member(18, [44] if allowed else [45])
            i = NS(user=NS(id=18), guild=f.guild, guild_id=42, channel_id=post.channel.id, message=post,
                   data={}, response=NS(defer=AsyncMock()), followup=NS(send=AsyncMock()))
            f.bot._connection._view_store.dispatch_view(2, pub.BUTTON, i)
            await asyncio.sleep(0)
            i.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
            args = i.followup.send.await_args
            self.assertTrue(args.kwargs["ephemeral"])
            self.assertEqual("view" in args.kwargs, allowed)

    async def test_adopt_rejects_unexpected_allow_and_role_changes(self):
        f = self.f
        staff = await f.guild.fetch_channel(f.state["staff"])
        raw = next(c for c in f.channels if c["id"] == staff.id)
        raw["permission_overwrites"].append(dict(type=0, id=43, allow=str(1 << 10), deny="0"))
        with self.assertRaises(pub.Unsafe):
            pub.validate(await f.guild.fetch_channel(staff.id), f.guild, f.plan["roles"], "staff")
        raw["permission_overwrites"].pop()
        await f.sync()
        f.guild.get_role(45).name = "Former staff"
        with self.assertRaises(pub.Unsafe):
            await f.sync()
        self.assertTrue(all(pcl_ui.text(m) == "Directory paused." for m in f.messages))

    async def test_reclassify_before_publish_and_remove_empty(self):
        f = self.f
        await f.sync()
        f.inv.entries["staff"]["Games"].append(f.inv.entries["player"].pop("Games")[0])
        await f.sync()
        self.assertFalse(any(m.channel.id == f.state["player"] for m in f.messages))
        self.assertTrue(any("!queue" in pcl_ui.text(m) for m in f.messages))
        f.inv.entries["staff"]["Games"].pop()
        await f.sync()
        self.assertFalse(any("!queue" in pcl_ui.text(m) for m in f.messages))

    async def test_dashboard_console_wizard_and_stale_confirmation(self):
        f = self.f
        service = directory.Directory(f.bot, f.app)
        service.inventory = lambda guild: f.inv

        @asynccontextmanager
        async def session(gid):
            yield f.state, f.save

        self.enterContext(patch.object(directory, "journal", session))
        i = NS(guild=f.guild, guild_id=42, user=NS(id=10), response=NS(defer=AsyncMock()),
               followup=NS(send=AsyncMock()), edit_original_response=AsyncMock())
        await service.screen(i, dashboard=True)
        panel = i.edit_original_response.await_args.kwargs["view"]
        controls = {b.label: b for b in panel.walk_children() if isinstance(b, discord.ui.Button)}
        self.assertTrue({"Back to Settings", "Verify permissions", "Preview changes", "Repair"} <= controls.keys())
        await controls["Setup / destinations"].callback(i)
        wizard = i.edit_original_response.await_args.kwargs["view"]
        self.assertEqual(sum(isinstance(x, discord.ui.ChannelSelect) for x in wizard.walk_children()), 3)
        self.assertLessEqual(wizard.total_children_count, 40)
        confirm = next(b for b in wizard.walk_children() if getattr(b, "label", "") == "Confirm roles & publish")
        f.state["revision"] += 1
        await confirm.callback(i)
        self.assertIn("Settings changed", i.followup.send.await_args.args[0])
        f.http.get_member.return_value = f.member(18, [43])
        await confirm.callback(i)
        self.assertIn("Administrator", i.followup.send.await_args.args[0])
        self.assertEqual(f.http.create_channel.await_count, 2)

    async def test_worker_reconnect_and_registry_wakeup(self):
        f = self.f
        service = directory.Directory(f.bot, f.app)
        service.monitor = AsyncMock(side_effect=asyncio.Event().wait)
        await service.startup()
        task = service.worker
        await service.startup()
        self.assertIs(task, service.worker)
        self.assertEqual(f.bot.persistent_views.count(service.viewer), 1)
        service.wake.clear()
        await service.changed()
        self.assertTrue(service.wake.is_set())
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def test_missing_channel_does_not_trigger_creation(self):
        f = self.f
        await f.sync()
        original = f.get_channel

        def lost(uid):
            if uid == f.state["staff"]:
                raise discord.NotFound(NS(status=404, reason="missing"), {"code": 10003})
            return original(uid)

        f.http.get_channel.side_effect = lost
        with self.assertRaisesRegex(pub.Unsafe, "Channel missing"):
            await f.sync()
        self.assertEqual(f.http.create_channel.await_count, 2)

    async def test_new_category_appends_without_rewriting_old_cards(self):
        f = self.f
        await f.sync()
        old_ids = [m.id for m in f.messages]
        f.inv.entries["player"]["Accounts"] = ["New account command"]
        await f.sync()
        self.assertEqual(f.edits, 0)
        self.assertEqual(old_ids, [m.id for m in f.messages[:3]])
        self.assertIn("Accounts", pcl_ui.text(f.messages[-1]))

    async def test_first_setup_confirmation_and_private_preview(self):
        f = self.f
        f.channels[:] = f.channels[:1]
        f.state.clear()
        service = directory.Directory(f.bot, f.app)
        service.inventory = lambda guild: f.inv

        @asynccontextmanager
        async def session(gid):
            yield f.state, f.save

        self.enterContext(patch.object(directory, "journal", session))
        i = NS(guild=f.guild, guild_id=42, user=NS(id=10), response=NS(defer=AsyncMock()),
               followup=NS(send=AsyncMock()), edit_original_response=AsyncMock())
        await service.screen(i, "setup", new=True)
        self.assertTrue(i.followup.send.await_args.kwargs["ephemeral"])
        wizard = i.followup.send.await_args.kwargs["view"]
        await wizard.run(i, "category", 51)
        wizard = i.edit_original_response.await_args.kwargs["view"]
        self.assertFalse(f.messages)
        await wizard.run(i, "publish")
        self.assertEqual(len(f.messages), 3)
        self.assertTrue(f.state["enabled"])
        self.assertFalse(any("Sensitive." in pcl_ui.text(post) for post in f.messages))
        await service.preview(i, ["player", "staff", "restricted"])
        preview = i.followup.send.await_args.kwargs["view"]
        self.assertTrue(i.followup.send.await_args.kwargs["ephemeral"])
        await next(b for b in preview.walk_children() if getattr(b, "label", "") == "Next").callback(i)
        self.assertTrue(preview.is_finished())
        self.assertFalse(service.wake.is_set())
        await service.deleted(NS(message_id=f.messages[0].id))
        self.assertTrue(service.wake.is_set())
