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
import command_permissions as permissions
from command_directory_store import Busy, journal
import pcl_ui

from command_publication import Unsafe


async def admin(guild, app, uid):
    if not guild or guild.id != app.membership_guild_id():
        raise Unsafe("Use the configured PCL server.")
    member = await guild.fetch_member(uid)
    if member.id != uid or member.bot or not member.guild_permissions.administrator:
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
            if state.get("staff") != i.channel_id or state["roles"] != publish.roles(i.guild, self.service.app, state.get("choices")):
                raise Unsafe("Use the current staff directory.")
            channel = publish.validate(await i.guild.fetch_channel(i.channel_id), i.guild, state["roles"], "staff")
            if not any(slot.get("viewer") and slot.get("id") == i.message.id
                       and publish.owned(i.message, channel, slot) for slot in state["slots"]["staff"]):
                raise Unsafe("This reference is no longer active.")
            await self.service.preview(i, ["restricted"])
        except Exception as exc:
            await i.followup.send(safe(exc), ephemeral=True, allowed_mentions=pcl_ui.NONE)


    @ui.button(label="Usage Examples", custom_id=publish.EXAMPLES)
    async def examples(self, i, button):
        await i.response.defer(ephemeral=True, thinking=True)

        async def check(j):
            guild = j.guild
            if not guild or guild.id != self.service.app.membership_guild_id():
                raise Unsafe("Use the current directory.")
            state = await self.service.read(guild)
            audience = next((a for a in publish.NAMES if state.get(a) == i.channel_id), None)
            if not audience or state["roles"] != publish.roles(guild, self.service.app, state.get("choices")):
                raise Unsafe("Use the current directory.")
            channel = publish.validate(await guild.fetch_channel(i.channel_id), guild, state["roles"], audience)
            member = await guild.fetch_member(j.user.id)
            access = channel.permissions_for(member)
            if (member.bot or member.id != j.user.id or not access.view_channel or not access.read_message_history
                    or not any(slot.get("examples") and slot.get("id") == i.message.id
                               and publish.owned(i.message, channel, slot) for slot in state["slots"][audience])):
                raise Unsafe("This directory reference is unavailable.")
            return audience

        try:
            audience = await check(i)
            guide = self.service.inventory(i.guild).guides.get(audience)
            if not guide:
                raise Unsafe("Refresh the command directory.")
            pages = [["## PCL | Usage Examples", "\n".join(lines)]
                     for lines in catalog.sections([(audience.title() + " commands", guide)])]
            await i.followup.send(view=Preview(self.service, i, pages, check=check), ephemeral=True,
                                  allowed_mentions=pcl_ui.NONE)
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
        if state.get("roles"):
            mentions = " · ".join(f"<@&{rid}>" for rid in state["roles"])
            box.add_item(ui.TextDisplay(f"**Player role · staff roles**  {mentions}\n" +
                ("⚠️ Check permissions and synchronization" if state.get("error") else "✅ Effective permissions verified")))
        if state.get("plan"):
            attempt = state.get("permission_attempt", {})
            progress = attempt.get("status", "pending")
            box.add_item(ui.TextDisplay(f"Setup interrupted · Permissions {progress}. "
                                        "Reopen setup to review the current destinations and resume."))
        if inv.unknown:
            box.add_item(ui.TextDisplay("Unclassified  " + ", ".join(inv.unknown)[:1000]))
        box.add_item(ui.Separator())
        box.add_item(ui.ActionRow(self.action("Setup / destinations", "setup"),
                                  self.action("Preview changes", "preview"),
                                  self.action("Review permissions", "review")))
        if channels:
            box.add_item(ui.ActionRow(self.action("Sync now", "refresh"), self.action("Repair", "repair"),
                                      self.action("Fix permissions", "setup"),
                                      self.action("Pause updates" if state.get("enabled") else "Resume updates", "toggle")))

        if dashboard:
            box.add_item(ui.ActionRow(self.action("Back to Settings", "settings")))

    def action(self, label, action, primary=False):
        item = ui.Button(label=label, style=discord.ButtonStyle.primary if primary else discord.ButtonStyle.secondary)
        item.callback = lambda i: self.run(i, action)
        return item

    def setup(self, box, inv):
        plan = self.plan
        creating = plan["mode"] == "create"
        names = (self.service.app.VERIFIED_ROLE_NAME, *self.service.app.STAFF_ROLE_NAMES)
        labels = [f"{name} <@&{uid}>" if uid else f"{name} ⚠️ Select below"
                  for name, uid in zip(names, plan["roles"])]
        box.add_item(ui.TextDisplay("**Detected roles**\n" + " · ".join(labels) +
            "\nVerified and staff can read player commands. Only staff read staff commands. "
            "Discord Administrators bypass restrictions."))
        for name in plan["ambiguous"]:
            picker = ui.RoleSelect(placeholder=f"Multiple {name} roles • select the intended {name}")
            picker.callback = lambda i, r=name, p=picker: self.run(i, "role:" + r, p.values[0].id)
            box.add_item(ui.ActionRow(picker))
        if creating:
            category = plan.get("category")
            box.add_item(ui.TextDisplay("**Create two new channels**\n" + " · ".join(publish.NAMES.values())
                                         + (f" in <#{category}>" if category else "")))
            self.picker(box, "category", "Select category for new channels", discord.ChannelType.category)
        else:
            for audience in publish.NAMES:
                cid = plan.get(audience)
                dest = f"<#{cid}>" if cid else "Choose an existing channel"
                box.add_item(ui.TextDisplay(f"**{audience.title()} commands**  {dest}"))
                self.picker(box, audience, f"Select {audience} channel", discord.ChannelType.text)

        items = plan.get("review", {})
        changes = False
        issues = []
        if items:
            lines = ["**Effective permissions**"]
            for name, item in items.items():
                count = sum(1 for _ in permissions.differences(item, self.guild))
                changes |= bool(count)
                lines.append(f"{name.title()} · " + (f"🟡 {count} permission changes" if count else "✅ Read-only"))
                if count and item["synced"] is not False:
                    lines.append("⚠️ Category sync will disconnect if currently synced.")
                if item["problem"]:
                    issues.append(item["problem"])
            box.add_item(ui.TextDisplay("\n".join(lines + (issues or ["✅ Bot access checked"]))))
        if plan.get("error"):
            box.add_item(ui.TextDisplay(plan["error"]))
        row = ui.ActionRow()
        if all(plan["roles"]) and not plan.get("error") and (items or creating and plan.get("category")):
            label = "Create & Publish" if creating else "Fix Permissions & Publish" if changes else "Publish Directory"
            if not issues:
                row.add_item(self.action(label, "publish", True))
            if items:
                row.add_item(self.action("Review Changes", "details"))
        row.add_item(self.action("Use existing channels" if creating else "Create new channels",
                                 "setup" if creating else "create"))
        row.add_item(self.action("Cancel", "back"))
        box.add_item(row)

    async def details(self, i, review):
        pages = []
        for name, item in review.items():
            title = f"**{name.title()} commands** · <#{item['id']}>"
            lines = list(permissions.differences(item, self.guild))
            info = item["problem"] or "Bot access checked."
            if lines and item["synced"] is not False:
                info += " Changes break category sync if active. The parent stays unchanged."
            for n in range(0, max(1, len(lines)), 16):
                pages.append([title, info, "\n".join(lines[n:n+16]) or "Effective access is safe. No changes."])
        await i.followup.send(view=Preview(self.service, i, pages), ephemeral=True, allowed_mentions=pcl_ui.NONE)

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
            if action == "details":
                await self.details(i, plan["review"])
                return
            if action == "review":
                current = await self.service.read(self.guild)
                if current.get("roles"):
                    if publish.roles(self.guild, self.service.app, current.get("choices")) != current["roles"]:
                        raise Unsafe("Directory roles changed. Use Fix permissions to review their replacements.")
                    await self.details(i, await publish.review(self.guild, current))
                    return
                action = "setup"
            if selected:
                if action.startswith("role:"):
                    name = action.split(":", 1)[1]
                    role = self.guild.get_role(selected)
                    if not role or role.name != name or role.managed or role.is_default():
                        raise Unsafe(f"Select a server role named {name}.")
                    plan["choices"][name] = selected
                else:
                    plan[action] = selected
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
        pages, viewer_index, examples = [], None, set()
        for audience in audiences:
            panels = catalog.cards(inv, audience)
            pages.extend(panels.values())
            if panels and inv.guides.get(audience):
                examples.add(len(pages) - 1)
            if audience == "staff" and panels:
                viewer_index = len(pages) - 1
        if not pages:
            raise Unsafe("No commands available.")
        await i.followup.send(view=Preview(self, i, pages, viewer_index=viewer_index, examples=examples),
                              ephemeral=True, allowed_mentions=pcl_ui.NONE)

    async def screen(self, i, action="status", *, plan=None, revision=None, new=False, dashboard=False):
        await admin(i.guild, self.app, i.user.id)
        note = ""
        if action == "back":
            action = "status"
        if action in ("publish", "toggle", "repair", "refresh", "verify", "status"):
            state = await self.sync(i.guild, action, plan, revision, i.user.id)
            if action in ("publish", "toggle", "repair"):
                import staff_audit
                await staff_audit.observed(i.guild.id, i.user.id, "System", "Command directory " + action,
                                           key=i.id, outcome="failed" if state.get("error") else "success")
            if action in ("publish", "refresh", "repair"):
                note = f"Updated {state.get('edits', 0)} cards."
            elif action in ("verify", "status") and state.get("roles") and not state.get("error"):
                note = "Channel permissions verified."
            plan = None
        else:
            state = await self.read(i.guild)
            if action in ("setup", "create"):
                pending = state.get("plan", {})
                plan = dict(mode="create" if action == "create" else "existing",
                            choices=dict(pending.get("choices") or state.get("choices") or {}),
                            token=uuid.uuid4().hex)
                if action == "setup":
                    for name in publish.NAMES:
                        plan[name] = pending.get(name) or state.get(name)
                elif pending.get("mode") == "create":
                    plan.update({k: pending.get(k) for k in ("category", "token", *publish.NAMES)})
            if plan is not None:
                plan.pop("review", None)
                plan.pop("error", None)
                plan["roles"], plan["ambiguous"] = publish.resolve(i.guild, self.app, plan["choices"])
                if plan["mode"] == "existing" and all(plan["roles"]) and all(plan.get(k) for k in publish.NAMES):
                    try:
                        plan["review"] = await publish.review(i.guild, plan)
                    except Unsafe as exc:
                        plan["error"] = str(exc)
        view = Console(self, i.guild, i.user.id, state, self.inventory(i.guild), plan=plan, note=note, dashboard=dashboard)
        send = i.followup.send if new else i.edit_original_response
        await send(view=view, allowed_mentions=pcl_ui.NONE, **({"ephemeral": True} if new else {}))

    async def sync(self, guild, action="auto", plan=None, revision=None, actor=None):
        async with self.lock, journal(guild.id) as (state, save):
            if actor is not None:
                await admin(guild, self.app, actor)
            if action in ("publish", "toggle") and actor is None:
                raise Unsafe("Discord Administrator confirmation required.")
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

    async def member_roles(self, before, after):
        if before.roles != after.roles and after.guild.id == self.app.membership_guild_id():
            self.wake.set()

    async def changed(self, *args):
        self.wake.set()


class Preview(ui.LayoutView):
    def __init__(self, service, i, pages, index=0, *, viewer_index=None, examples=(), check=None):
        super().__init__(timeout=300)
        viewer = None
        if index == viewer_index:
            viewer = publish.viewer()
            viewer.disabled = True  # Only the owned staff post can open this reference.
        guide = publish.examples_button() if index in examples else None
        if guide:
            guide.disabled = True
        card = catalog.render(pages[index], viewer=viewer, examples=guide)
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
                    if check:
                        await check(j)
                    else:
                        await admin(j.guild, service.app, j.user.id)
                    page = Preview(service, j, pages, target, viewer_index=viewer_index, examples=examples, check=check)
                    await j.edit_original_response(view=page, allowed_mentions=pcl_ui.NONE)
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
                    if action == "repair":
                        import staff_audit
                        await staff_audit.observed(ctx.guild.id, actor.id, "System", "Command directory repair",
                                                   key=ctx.message.id, outcome="failed" if state.get("error") else "success")
                    await ctx.send(f"Directory synchronized • {state['edits']} cards updated.",
                                   delete_after=12, allowed_mentions=pcl_ui.NONE)
                else:
                    await ctx.send(view=Launch(service, ctx, action), delete_after=120,
                                   allowed_mentions=pcl_ui.NONE)
            except Exception as exc:
                await ctx.send("Directory unavailable. Open !commandstatus for private diagnostics.",
                               delete_after=15, allowed_mentions=pcl_ui.NONE)

    for action in ("setup", "refresh", "status", "repair", "preview"):
        install(action)
    catalog.bind(bot)
    for event in ("on_ready", "on_resumed"):
        bot.add_listener(service.startup, event)
    for event in ("on_raw_message_delete", "on_raw_bulk_message_delete"):
        bot.add_listener(service.deleted, event)
    bot.add_listener(service.member_roles, "on_member_update")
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
