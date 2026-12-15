"""Administrator-only configuration and low-frequency directory synchronization."""
import asyncio
import copy
import logging
import time
import uuid

import discord
from discord import ui
from discord.ext import commands

import command_catalog as catalog
import command_publication as publish
from command_directory_store import Busy, journal
import pcl_ui

from command_publication import Unsafe


async def admin(guild, app, uid):
    if not guild or guild.id != app.membership_guild_id():
        raise Unsafe("Use the configured PCL server.")
    member = await guild.fetch_member(uid)
    if member.bot or not member.guild_permissions.administrator:
        raise Unsafe("Discord Administrator permission required.")
    return member


def counts(inv):
    return (f"{inv.count('player')} player • {inv.count('staff')} staff • "
            f"{inv.count('restricted')} restricted • {len(inv.unknown)} unclassified")


def safe(exc):
    if isinstance(exc, Unsafe):
        return str(exc)
    if isinstance(exc, Busy):
        return "Sync in progress. Try again shortly."
    logging.warning("Directory operation interrupted (%s)", type(exc).__name__)
    return "Directory unavailable. Check database, channel access and bot permissions."


class Restricted(ui.View):
    def __init__(self, service):
        super().__init__(timeout=None)
        self.service = service

    @ui.button(label="View Restricted Commands", custom_id=publish.BUTTON)
    async def reference(self, i, button):
        await i.response.defer(ephemeral=True, thinking=True)
        try:
            await admin(i.guild, self.service.app, i.user.id)
            state = await self.service.read(i.guild)
            if state.get("staff") != i.channel_id or state["roles"] != publish.roles(i.guild, self.service.app):
                raise Unsafe("Use the current staff directory.")
            channel = publish.validate(await i.guild.fetch_channel(i.channel_id), i.guild, state["roles"], "staff")
            if not any(slot.get("viewer") and slot.get("id") == i.message.id
                       and publish.owned(i.message, channel, slot) for slot in state["slots"]["staff"]):
                raise Unsafe("This reference is no longer active.")
            await self.service.preview(i, ["restricted"])
        except Exception as exc:
            await i.followup.send(safe(exc), ephemeral=True, allowed_mentions=pcl_ui.NONE)


class Console(ui.LayoutView):
    """Private setup and maintenance. Native channel pickers search the current guild."""
    def __init__(self, service, guild, uid, state, inv, *, plan=None, note="", dashboard=False):
        super().__init__(timeout=480)
        self.service, self.guild, self.uid = service, guild, uid
        self.dashboard = dashboard
        self.plan, self.revision = plan, state.get("revision", 0)
        box = ui.Container(accent_colour=pcl_ui.TEAL)
        self.add_item(box)
        box.add_item(ui.TextDisplay("## PCL | Command Directory\n" + counts(inv)))
        if note:
            box.add_item(ui.TextDisplay(note))
        if plan is not None:
            self.setup(box, inv)
            return
        last = pcl_ui.relative(state["last"]) if state.get("last") else "Never"
        channels = [f"{a.title()}  <#{state[a]}>" for a in publish.NAMES if state.get(a)]
        total = sum(len(v) for v in state.get("slots", {}).values())
        status = state.get("error") or ("Configured" if channels else "Awaiting setup")
        box.add_item(ui.TextDisplay("\n".join(channels + [
            f"**{status}** • {total} managed cards", f"Last sync {last} • Automatic updates "
            + ("on" if state.get("enabled") else "off")])))
        if state.get("plan"):
            box.add_item(ui.TextDisplay("Setup interrupted. Reopen setup to review the destinations and resume."))
        if inv.unknown:
            box.add_item(ui.TextDisplay("Unclassified  " + ", ".join(inv.unknown)[:1000]))
        box.add_item(ui.Separator())
        box.add_item(ui.ActionRow(self.action("Setup / destinations", "setup"),
                                  self.action("Preview changes", "preview"),
                                  self.action("Diagnostics", "status")))
        if channels:
            box.add_item(ui.ActionRow(self.action("Sync now", "refresh"), self.action("Repair", "repair"),
                                      self.action("Verify permissions", "verify"),
                                      self.action("Pause updates" if state.get("enabled") else "Resume updates", "toggle")))

        if dashboard:
            box.add_item(ui.ActionRow(self.action("Back to Settings", "settings")))

    def action(self, label, action, primary=False):
        item = ui.Button(label=label, style=discord.ButtonStyle.primary if primary else discord.ButtonStyle.secondary)
        item.callback = lambda i: self.run(i, action)
        return item

    def setup(self, box, inv):
        plan = self.plan
        role_names = " • ".join(f"<@&{rid}>" for rid in plan["roles"])
        box.add_item(ui.TextDisplay(f"**Confirm roles**\n{role_names}\n"
            "Verified and staff can read player commands. Staff only for staff commands. "
            "No ordinary posting, threads, reactions, polls or uploads. Administrators bypass overrides."))
        box.add_item(ui.TextDisplay("**Category**  " + (f"<#{plan['category']}>" if plan.get("category") else "Choose below")))
        self.picker(box, "category", "Select category", discord.ChannelType.category)
        for audience, name in publish.NAMES.items():
            cid = plan.get(audience)
            dest = f"<#{cid}>" if cid else "Create " + name
            box.add_item(ui.TextDisplay(f"**{audience.title()}**  {dest}\n-# " +
                " • ".join(sorted(inv.entries[audience]))[:600]))
            self.picker(box, audience, f"Optional • select existing {audience} channel", discord.ChannelType.text)
        box.add_item(ui.ActionRow(self.action("Confirm roles & publish", "publish", True),
                                  self.action("Clear channel picks", "clear"), self.action("Cancel", "back")))

    def picker(self, box, key, title, kind):
        picker = ui.ChannelSelect(placeholder=title, channel_types=[kind])
        picker.callback = lambda i: self.run(i, key, picker.values[0].id)
        box.add_item(ui.ActionRow(picker))

    async def run(self, i, action, selected=None):
        await i.response.defer(ephemeral=True)
        try:
            if i.guild_id != self.guild.id or i.user.id != self.uid or self.is_finished():
                raise Unsafe("Open your own current directory session.")
            await admin(self.guild, self.service.app, self.uid)
            if action == "settings" and self.dashboard:
                dashboard = self.service.bot.staff_dashboard
                await dashboard.authorize(self.guild, self.uid, True, i)
                await dashboard.open(i, self.guild, "Settings")
                self.stop()
                return
            plan = copy.deepcopy(self.plan)
            if selected:
                plan[action] = selected
                if action == "category":
                    for a in publish.NAMES:
                        plan.pop(a, None)
            if action == "clear":
                for a in publish.NAMES:
                    plan.pop(a, None)
            if action == "publish" and not plan.get("category"):
                raise Unsafe("Choose a category before confirming.")
            if action == "preview":
                await self.service.preview(i, ["player", "staff", "restricted"])
                return
            await self.service.screen(i, action, plan=plan, revision=self.revision, dashboard=self.dashboard)
            self.stop()
        except Exception as exc:
            await i.followup.send(safe(exc), ephemeral=True, allowed_mentions=pcl_ui.NONE)


class Directory:
    def __init__(self, bot, app):
        self.bot, self.app = bot, app
        self.worker = self.viewer = None
        self.wake = asyncio.Event()
        self.lock = asyncio.Lock()
        self.failure = ""
        self.last_alert = None
        self.managed = set()

    def inventory(self, guild):
        return catalog.discover(self.bot, guild=guild, tickets=self.app.native_tickets is not None)

    async def read(self, guild):
        async with journal(guild.id) as (state, _):
            return state

    async def preview(self, i, audiences):
        inv = self.inventory(i.guild)
        pages = [lines for a in audiences for lines in catalog.cards(inv, a).values()]
        if not pages:
            raise Unsafe("No commands available.")
        await i.followup.send(view=Preview(self, i, pages), ephemeral=True, allowed_mentions=pcl_ui.NONE)

    async def screen(self, i, action="status", *, plan=None, revision=None, new=False, dashboard=False):
        await admin(i.guild, self.app, i.user.id)
        note = ""
        if action in ("publish", "toggle", "repair", "refresh", "verify", "status"):
            state = await self.sync(i.guild, action, plan, revision, i.user.id)
            if action in ("publish", "refresh", "repair"):
                note = f"Updated {state.get('edits', 0)} cards."
            elif action in ("verify", "status") and state.get("roles") and not state.get("error"):
                note = "Channel permissions verified."
            plan = None
        else:
            state = await self.read(i.guild)
            if action == "setup":
                plan = dict(roles=publish.roles(i.guild, self.app),
                            token=state.get("plan", {}).get("token", uuid.uuid4().hex))
                for name in ("category", *publish.NAMES):
                    cid = state.get("plan", {}).get(name) or state.get(name)
                    if cid and await publish.fetch(i.guild, cid):
                        plan[name] = cid
            elif action == "back":
                plan = None
        view = Console(self, i.guild, i.user.id, state, self.inventory(i.guild), plan=plan, note=note, dashboard=dashboard)
        send = i.followup.send if new else i.edit_original_response
        await send(view=view, allowed_mentions=pcl_ui.NONE, **({"ephemeral": True} if new else {}))

    async def sync(self, guild, action="auto", plan=None, revision=None, actor=None):
        async with self.lock, journal(guild.id) as (state, save):
            if actor is not None:
                await admin(guild, self.app, actor)
            if action in ("publish", "toggle") and revision != state.get("revision", 0):
                raise Unsafe("Settings changed. Reopen the directory.")
            if action == "toggle":
                state.update(enabled=not state["enabled"], revision=revision+1)
                await save()
            if action != "publish" and not state.get("roles"):
                self.failure = state.get("error", "")
                if action in ("repair", "refresh"):
                    raise Unsafe("Run !commandsetup to configure both destinations.")
                return state
            try:
                if action == "publish":
                    await publish.configure(guild, self.app, state, plan, save)
                inv = self.inventory(guild)
                audit = action in ("status", "verify") or (action in ("auto", "toggle") and not state["enabled"])
                await publish.reconcile(guild, self.app, state, inv, save, audit=audit)
                self.managed = {slot["id"] for slots in state["slots"].values() for slot in slots if slot.get("id")}
                self.failure = state.get("error") or ("Unclassified commands" if inv.unknown else "")
                if not self.failure:
                    self.last_alert = None
            except Exception as exc:
                self.failure = safe(exc)
                state.update(error=self.failure, failed=int(time.time()))
                await save()
                if action != "status":
                    raise
            return state

    async def monitor(self):
        prior, deadline, guild = None, 0, None
        while not self.bot.is_closed():
            try:
                await self.bot.wait_until_ready()
                guild = self.bot.get_guild(self.app.membership_guild_id())
                if guild:
                    inv = self.inventory(guild)
                    signature = repr(inv)
                    if self.wake.is_set() or signature != prior or time.monotonic() >= deadline:
                        self.wake.clear()
                        await self.sync(guild)
                        prior, deadline = signature, time.monotonic() + 900
            except Busy:
                prior = None
            except Exception as exc:
                self.failure = safe(exc)
                prior = None
            if self.failure and self.failure != self.last_alert and guild and guild.owner:
                self.last_alert = self.failure
                try:
                    await guild.owner.send("PCL command directory needs attention. Check !commandstatus.",
                                           allowed_mentions=pcl_ui.NONE)
                except discord.HTTPException:
                    pass
            try:
                await asyncio.wait_for(self.wake.wait(), 45)
                await asyncio.sleep(2)
            except asyncio.TimeoutError:
                pass

    async def startup(self):
        if self.viewer is None:
            viewer = Restricted(self)
            self.bot.add_view(viewer)
            self.viewer = viewer
        self.wake.set()
        if self.worker is None or self.worker.done():
            self.worker = asyncio.create_task(self.monitor(), name="PCL command directory")

    async def deleted(self, event):
        if self.managed.intersection(getattr(event, "message_ids", (getattr(event, "message_id", None),))):
            self.wake.set()

    async def changed(self, *args):
        self.wake.set()


class Preview(ui.LayoutView):
    def __init__(self, service, i, pages, index=0):
        super().__init__(timeout=300)
        card = catalog.render(pages[index])
        box = card.children[0]
        card.remove_item(box)
        self.add_item(box)
        if len(pages) == 1:
            return

        def item(label, step):
            target = index + step
            button = ui.Button(label=label, disabled=not 0 <= target < len(pages))

            async def go(j):
                await j.response.defer(ephemeral=True)
                try:
                    if (j.user.id != i.user.id or j.guild_id != i.guild_id or self.is_finished()
                            or not 0 <= target < len(pages)):
                        raise Unsafe("Open your own preview.")
                    await admin(j.guild, service.app, j.user.id)
                    await j.edit_original_response(view=Preview(service, j, pages, target),
                                                   allowed_mentions=pcl_ui.NONE)
                    self.stop()
                except Exception as exc:
                    await j.followup.send(safe(exc), ephemeral=True, allowed_mentions=pcl_ui.NONE)
            button.callback = go
            return button

        box.add_item(ui.TextDisplay(f"-# Page {index+1}/{len(pages)}"))
        box.add_item(ui.ActionRow(item("Previous", -1), item("Next", 1)))


class Launch(ui.LayoutView):
    """Prefix commands cannot send ephemeral messages until a component interaction."""
    def __init__(self, service, ctx, action):
        super().__init__(timeout=120)
        button = ui.Button(label="Open privately", style=discord.ButtonStyle.primary)

        async def start(i):
            await i.response.defer(ephemeral=True, thinking=True)
            try:
                if i.user.id != ctx.author.id or i.guild_id != ctx.guild.id:
                    raise Unsafe("Open your own session.")
                await admin(i.guild, service.app, i.user.id)
                if action == "preview":
                    await service.preview(i, ["player", "staff", "restricted"])
                else:
                    await service.screen(i, action, new=True)
            except Exception as exc:
                await i.followup.send(safe(exc), ephemeral=True, allowed_mentions=pcl_ui.NONE)

        button.callback = start
        self.add_item(ui.Container(ui.Section("**PCL | Command Directory**\nAdministrator session",
                                              accessory=button), accent_colour=pcl_ui.TEAL))


def register(bot, app):
    service = bot.command_directory = Directory(bot, app)

    def install(action):
        @bot.command(name="command" + action)
        @commands.guild_only()
        @commands.has_guild_permissions(administrator=True)
        async def directory(ctx):
            try:
                actor = await admin(ctx.guild, app, ctx.author.id)
                if action in ("refresh", "repair"):
                    state = await service.sync(ctx.guild, action, actor=actor.id)
                    await ctx.send(f"Directory synchronized • {state['edits']} cards updated.",
                                   delete_after=12, allowed_mentions=pcl_ui.NONE)
                else:
                    await ctx.send(view=Launch(service, ctx, action), delete_after=120,
                                   allowed_mentions=pcl_ui.NONE)
            except Exception as exc:
                await ctx.send(safe(exc), delete_after=15, allowed_mentions=pcl_ui.NONE)

    for action in ("setup", "refresh", "status", "repair", "preview"):
        install(action)
    catalog.bind(bot)
    for event in ("on_ready", "on_resumed"):
        bot.add_listener(service.startup, event)
    for event in ("on_raw_message_delete", "on_raw_bulk_message_delete"):
        bot.add_listener(service.deleted, event)
    for event in ("on_guild_channel_update", "on_guild_channel_delete", "on_guild_role_update",
                  "on_guild_role_delete", "on_guild_role_create"):
        bot.add_listener(service.changed, event)

    async def route(page, i):
        from staff_dashboard_views import private
        try:
            await service.screen(i, dashboard=True)
        except Exception as exc:
            await private(i, safe(exc))

    bot.staff_dashboard.routes["Command Directory"] = route
