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
        self.assertIn("!game logs @player [page]", found)
        self.assertIn("!game recent", found)
        logs.enabled = False
        self.assertIn("!game logs", catalog.discover(bot).excluded)
        logs.enabled = True
        logs.extras["directory"] = replace(doc, access=catalog.ADMIN, description="Manage games.")
        self.assertIn("Manage games", str(catalog.discover(bot).entries["staff"]))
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
        self.roles.append(self.role(46, "Admin", 4))
        self.guild._add_role(discord.Role(guild=self.guild, state=self.bot._connection, data=self.roles[-1]))
        self.channels.append(dict(id=51, type=4, name="PCL", position=0))
        self.app = NS(STAFF_ROLE_NAMES=["Moderator", "Admin"], VERIFIED_ROLE_NAME="Verified",
                      membership_guild_id=lambda: 42, native_tickets=None)
        self.plan = dict(mode="create", roles=pub.roles(self.guild, self.app), category=51, token="fixture")
        self.state = {}
        self.save = AsyncMock()
        self.http.edit_channel = AsyncMock(side_effect=self.edit_channel)
        self.http.get_member.side_effect = lambda gid, uid: (
            self.member(9, [44], True) if uid == 9 else self.http.get_member.return_value)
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
        post = next(m for m in f.messages if pub.BUTTON in str(pcl_ui.components(m)))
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
        observed = self.enterContext(patch("staff_audit.observed", new_callable=AsyncMock))
        i = NS(id=443, guild=f.guild, guild_id=42, user=NS(id=10), response=NS(defer=AsyncMock()),
               followup=NS(send=AsyncMock()), edit_original_response=AsyncMock())
        await service.screen(i, dashboard=True)
        panel = i.edit_original_response.await_args.kwargs["view"]
        controls = {b.label: b for b in panel.walk_children() if isinstance(b, discord.ui.Button)}
        self.assertTrue({"Back to Settings", "Fix permissions", "Preview changes", "Repair"} <= controls.keys())
        await controls["Review permissions"].callback(i)
        self.assertIn("No changes", str(i.followup.send.await_args.kwargs["view"].to_components()))
        await controls["Setup / destinations"].callback(i)
        wizard = i.edit_original_response.await_args.kwargs["view"]
        self.assertEqual(sum(isinstance(x, discord.ui.ChannelSelect) for x in wizard.walk_children()), 2)
        self.assertLessEqual(wizard.total_children_count, 40)
        confirm = next(b for b in wizard.walk_children() if getattr(b, "label", "") == "Publish Directory")
        f.state["revision"] += 1
        await confirm.callback(i)
        self.assertIn("Settings changed", i.followup.send.await_args.args[0])
        observed.assert_awaited_once_with(42,10,"System","Command directory publish",key=443,outcome="failed")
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

    async def test_new_category_edits_only_its_panel(self):
        f = self.f
        await f.sync()
        old_ids = [m.id for m in f.messages]
        f.inv.entries["player"]["Accounts"] = ["New account command"]
        await f.sync()
        self.assertEqual(f.edits, 1)
        self.assertEqual(old_ids, [m.id for m in f.messages])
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
        observed = self.enterContext(patch("staff_audit.observed", new_callable=AsyncMock))
        i = NS(id=443, guild=f.guild, guild_id=42, user=NS(id=10), response=NS(defer=AsyncMock()),
               followup=NS(send=AsyncMock()), edit_original_response=AsyncMock())
        await service.screen(i, "setup", new=True)
        self.assertTrue(i.followup.send.await_args.kwargs["ephemeral"])
        wizard = i.followup.send.await_args.kwargs["view"]
        await wizard.run(i, "create")
        wizard = i.edit_original_response.await_args.kwargs["view"]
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


class Adoption(Fixture):
    """Two independently selected, initially public channels with different parents."""
    def __init__(self):
        super().__init__()
        self.plan.update(mode="existing", player=70, staff=71)
        self.plan.pop("category")
        self.roles[0]["permissions"] = str(discord.Permissions(
            view_channel=True, read_message_history=True, send_messages=True, add_reactions=True).value)
        self.guild.default_role._permissions = int(self.roles[0]["permissions"])
        self.channels.append(dict(id=52, type=4, name="Other", position=1))
        self.dest = []
        for n in range(2):
            row = dict(id=70+n, type=0, name=f"test-{n}", parent_id=51+n,
                       position=0, permission_overwrites=[])
            self.channels.append(row)
            self.dest.append(row)
        self.http.edit_channel_permissions = AsyncMock(side_effect=self.change)
        self.http.delete_channel_permissions = AsyncMock(side_effect=self.remove)

    def remove(self, cid, uid, **kw):
        rows = self.dest[cid-70]["permission_overwrites"]
        rows[:] = [r for r in rows if r["id"] != uid]

    def change(self, cid, uid, allow, deny, kind, **kw):
        self.remove(cid, uid)
        self.dest[cid-70]["permission_overwrites"].append(dict(id=uid, type=kind, allow=allow, deny=deny))

    async def preview(self):
        self.plan["review"] = await pub.review(self.guild, self.plan)


class ExistingChannels(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.f = Adoption()
        self.enterContext(self.f.transport())

    async def test_wizard_existing_only_different_categories_permission_preview(self):
        f = self.f
        service = directory.Directory(f.bot, f.app)
        service.inventory = lambda guild: f.inv

        @asynccontextmanager
        async def session(gid):
            yield f.state, f.save

        self.enterContext(patch.object(directory, "journal", session))
        observed = self.enterContext(patch("staff_audit.observed", new_callable=AsyncMock))
        i = NS(id=443, guild=f.guild, guild_id=42, user=NS(id=10), response=NS(defer=AsyncMock()),
               followup=NS(send=AsyncMock()), edit_original_response=AsyncMock())
        await service.screen(i, "setup")

        def current():
            return i.edit_original_response.await_args.kwargs["view"]

        for name, cid in [("player", 70), ("staff", 71)]:
            picker = next(n for n in current().walk_children()
                          if isinstance(n, discord.ui.ChannelSelect) and name in n.placeholder)
            self.assertEqual(picker.channel_types, [discord.ChannelType.text])
            await current().run(i, name, cid)
        wizard = current()
        controls = {b.label: b for b in wizard.walk_children() if isinstance(b, discord.ui.Button)}
        await controls["Review Changes"].callback(i)
        details = i.followup.send.await_args.kwargs
        self.assertTrue(details["ephemeral"])
        self.assertIn("Neutral → Deny", str(details["view"].to_components()))
        self.assertIn("category sync", str(details["view"].to_components()))
        f.http.edit_channel_permissions.assert_not_awaited()
        await controls["Fix Permissions & Publish"].callback(i)
        observed.assert_awaited_once_with(42,10,"System","Command directory publish",key=443,outcome="success")
        self.assertEqual(len(f.messages), 3)
        self.assertEqual([d["parent_id"] for d in f.dest], [51, 52])
        self.assertEqual([d["name"] for d in f.dest], ["test-0", "test-1"])
        f.http.create_channel.assert_not_awaited()
        f.http.edit_channel.assert_not_awaited()
        await service.screen(i, "setup")
        self.assertIn("Publish Directory", str(current().to_components()))
        f.http.edit_channel_permissions.reset_mock()
        await current().run(i, "publish")
        f.http.edit_channel_permissions.assert_not_awaited()
        self.assertEqual(len(f.messages), 3)

    async def test_effective_access_overlaps_member_allow_and_unrelated_bits(self):
        f = self.f
        retained = discord.Permissions(use_external_emojis=True).value
        f.change(71, 43, str(1024 | retained), "0", 0)
        f.change(71, 123, str(1024 | 2048 | retained), "0", 1)
        f.change(70, 45, "2048", "65536", 0)
        await f.preview()
        await f.setup()
        for cid in (70, 71):
            channel = await f.guild.fetch_channel(cid)
            for ids in ([], [43], [45], [46], [43, 45], [45, 46], [43, 46]):
                member = discord.Member(data=f.member(123, ids), guild=f.guild, state=f.bot._connection)
                access = channel.permissions_for(member)
                visible = bool(ids and (cid == 70 or set(ids) & {45, 46}))
                self.assertEqual(access.view_channel, visible)
                self.assertEqual(access.read_message_history, visible)
                self.assertFalse(any(getattr(access, k) for k in pub.DENY))
        raw = pub.permissions.snapshot(channel)
        self.assertEqual(raw["1:123"], [retained, 0])
        self.assertEqual(raw["0:43"], [retained, 0])
        # No explicit denial needed for absent permissions.
        self.assertFalse(raw["0:42"][1] & discord.Permissions.send_polls.flag)
        self.assertEqual(f.state["permission_attempt"]["status"], "verified")

    async def test_bot_without_administrator_keeps_publish_access(self):
        f = self.f
        mask = discord.Permissions(manage_roles=True, embed_links=True).value
        f.guild.get_role(44)._permissions = mask
        f.roles[2]["permissions"] = str(mask)
        await f.preview()
        await f.setup()
        await f.sync()
        for row in f.dest:
            channel = await f.guild.fetch_channel(row["id"])
            access = channel.permissions_for(f.guild.me)
            self.assertFalse(access.administrator)
            self.assertTrue(access.manage_roles and access.send_messages and access.read_message_history)
            self.assertFalse(access.manage_channels)

    async def test_stale_review_and_missing_channel_never_create(self):
        f = self.f
        await f.preview()
        f.change(71, 43, "1024", "0", 0)
        with self.assertRaisesRegex(pub.Unsafe, "changed"):
            await f.setup()
        f.http.edit_channel_permissions.assert_not_awaited()
        with patch.object(pub, "fetch", return_value=None), self.assertRaisesRegex(pub.Unsafe, "missing"):
            await f.setup()
        f.http.create_channel.assert_not_awaited()

    async def test_partial_failure_and_safe_retry(self):
        f = self.f
        await f.preview()
        def fail(cid, *args, **kw):
            if cid == 71:
                raise OSError()
            f.change(cid, *args, **kw)
        f.http.edit_channel_permissions.side_effect = fail
        with self.assertRaisesRegex(pub.Unsafe, "rolled back"):
            await f.setup()
        self.assertFalse(any(d["permission_overwrites"] for d in f.dest))
        self.assertFalse(f.messages)
        f.http.edit_channel_permissions.side_effect = f.change
        await f.preview()
        await f.setup()
        await f.sync()
        self.assertEqual(len(f.messages), 3)
        f.http.create_channel.assert_not_awaited()

    async def test_preserves_concurrent_human_edit_and_stops_publication(self):
        f = self.f
        await f.preview()
        def interrupted(cid, *args, **kw):
            f.change(cid, *args, **kw)
            if cid == 71:
                f.change(70, 43, "0", "1024", 0)
                raise OSError()
        f.http.edit_channel_permissions.side_effect = interrupted
        with self.assertRaisesRegex(pub.Unsafe, "Some changes need review"):
            await f.setup()
        self.assertEqual(f.state["permission_attempt"]["skipped"], [["player", "0:43"]])
        self.assertEqual(pub.permissions.snapshot(await f.guild.fetch_channel(70))["0:43"], [0, 1024])
        self.assertFalse(f.messages)

    async def test_role_boundaries_and_ambiguity(self):
        inventory()
        import bot
        f = self.f
        for name, ok in (("Admin", True), ("Moderator", True), ("Verified", False), ("Customs Admin", False)):
            member = NS(roles=[NS(name=name)], guild_permissions=NS(administrator=False))
            self.assertEqual(bot.is_admin_member(member), ok)
            self.assertEqual(bot.is_admin(NS(author=member)), ok)
        for rid in (43, 45, 46):
            f.http.get_member.return_value = f.member(18, [rid])
            with self.assertRaises(pub.Unsafe):
                await directory.admin(f.guild, f.app, 18)
        f.guild._add_role(discord.Role(guild=f.guild, state=f.bot._connection, data=f.role(47, "Admin", 6)))
        with self.assertRaisesRegex(pub.Unsafe, "Multiple roles named Admin"):
            pub.roles(f.guild, f.app)
        self.assertIn(47, pub.roles(f.guild, f.app, {"Admin": 47}))
        with self.assertRaises(pub.Unsafe):
            pub.roles(f.guild, f.app, {"Admin": 43})
        f.guild.get_role(45).name = "Former Moderator"
        with self.assertRaisesRegex(pub.Unsafe, "Moderator role could not be found"):
            pub.roles(f.guild, f.app, {"Admin": 47})

    async def test_inherited_read_only_access_requires_no_edits(self):
        f = self.f
        for role in f.roles:
            if role["id"] == 42:
                perms = discord.Permissions(read_message_history=True, attach_files=True)
            elif role["id"] in (45, 46):
                perms = discord.Permissions(view_channel=True)
            else:
                continue
            role["permissions"] = str(perms.value)
            f.guild.get_role(role["id"])._permissions = perms.value
        f.change(70, 43, "1024", "0", 0)
        f.change(71, 123, "0", "1024", 1)
        await f.preview()
        await f.setup()
        await f.sync()
        f.http.edit_channel_permissions.assert_not_awaited()
        self.assertEqual(len(f.messages), 3)

    async def test_directory_drift_redacts_without_automatic_repair(self):
        f = self.f
        await f.preview()
        await f.setup()
        await f.sync()
        f.http.edit_channel_permissions.reset_mock()
        f.change(71, 123, "1024", "0", 1)
        with self.assertRaisesRegex(pub.Unsafe, "view channel"):
            await f.sync()
        f.http.edit_channel_permissions.assert_not_awaited()
        self.assertTrue(all(pcl_ui.text(m) == "Directory paused." for m in f.messages if m.channel.id == 71))
        await f.preview()
        await f.setup()
        await f.sync()
        self.assertEqual(len(f.messages), 3)
        self.assertFalse(any("paused" in pcl_ui.text(m) for m in f.messages))

    async def test_insufficient_bot_permissions_no_writes(self):
        f = self.f
        f.guild.get_role(44)._permissions = 0
        f.roles[2]["permissions"] = "0"
        await f.preview()
        with self.assertRaisesRegex(pub.Unsafe, "Manage Roles"):
            await f.setup()
        f.http.edit_channel_permissions.assert_not_awaited()

    async def test_named_staff_dashboard_and_voice_access(self):
        import staff_dashboard
        import voice_access
        import pcl_roles
        f = self.f
        f.app.STAFF_ROLE_NAMES = pcl_roles.STAFF_ROLE_NAMES
        f.app.is_admin_member = lambda m: any(r.name in pcl_roles.STAFF_ROLE_NAMES for r in m.roles)
        verified, staff = voice_access.roles(f.guild, {"verified": 43}, pcl_roles.STAFF_ROLE_NAMES)
        self.assertEqual(verified.id, 43)
        self.assertEqual({r.id for r in staff}, {45, 46})
        self.assertEqual(staff_dashboard.roles(f.app, f.guild), staff)
        service = staff_dashboard.Service(f.bot, f.app)
        for role in (45, 46):
            f.http.get_member.return_value = f.member(18, [role])
            self.assertEqual((await service.authorize(f.guild, 18)).id, 18)
            with self.assertRaises(staff_dashboard.Denied):
                await service.authorize(f.guild, 18, admin=True)
