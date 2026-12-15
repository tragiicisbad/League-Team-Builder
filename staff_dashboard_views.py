"""Personal navigation. Shared messages only dispatch, never receive private edits."""
import asyncio

import discord
from staff_dashboard_health import PREFIX

MODULES = ("Queue", "Matches", "Players", "Tickets", "Verification", "OP.GG",
           "Moderation", "Statistics", "Activity", "Health", "Settings", "Refresh")


class Denied(Exception):
    """Only use with fixed, safe instructions."""


async def private(i, content=None, **kwargs):
    kwargs.update(ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
    if i.response.is_done():
        return await i.followup.send(content, wait=True, **kwargs)
    await i.response.send_message(content, **kwargs)
    return await i.original_response()


async def report(i, exc, health=None):
    label = str(exc) if isinstance(exc, Denied) else "Operation interrupted. Refresh and check state before retrying."
    try:
        await private(i, f"{label} · Ref {i.id}")
    except discord.HTTPException as error:
        if health:
            health.event("reply_failed", ref=i.id, failure=True, error=error)


async def handle(service, i, scope, guard, callback, *, modal=False):
    health = service.health
    start = health.dispatch(i, scope)
    stage = "ack"
    try:
        if not modal:
            await i.response.defer(ephemeral=True, thinking=scope == "shared")
            health.event("ack", ref=i.id, start=start, scope=scope)
        stage = "authorization"
        if modal:
            # A modal must be the initial response. Leave time for a private
            # denial if the live permission checks are slow.
            await asyncio.wait_for(guard(), timeout=1.5)
        else:
            await guard()
        stage = "modal_ack" if modal else "callback"
        await callback()
        if modal:
            health.event("ack", ref=i.id, start=start, scope=scope)
        health.event("success", ref=i.id, start=start, scope=scope)
    except Exception as exc:
        health.event(stage + "_failed", ref=i.id, start=start, failure=True, error=exc, scope=scope)
        await report(i, exc, health)


def card(title, body=""):
    return discord.Embed(title=title[:240], description=body[:3950] or None, colour=0x27B6A9)


class Form(discord.ui.Modal):
    def __init__(self, page, title, fields, submit):
        super().__init__(title=title, timeout=300)
        self.page, self.submit = page, submit
        for name, default in fields:
            self.add_item(discord.ui.TextInput(label=name, default=default, required=not name.endswith("?"),
                                               max_length=120))

    async def on_submit(self, i):
        await self.page.run(i, self.submit, *(x.value.strip() for x in self.children))


class Page(discord.ui.View):
    def __init__(self, service, guild, actor, module, *, admin=False, setup=False, parent=None):
        super().__init__(timeout=450)
        self.service, self.guild, self.actor, self.module = service, guild, actor, module
        self.admin, self.setup, self.parent = admin, setup, parent
        self.app = service.app
        self.embed = card("PCL · " + module)
        self.refresh = lambda i: service.open(i, guild, module)
        self.spent = False

    async def guard(self, i):
        if i.user.id != self.actor or self.is_finished() or i.is_expired():
            raise Denied("Session expired or owned by another user.")
        return await self.service.authorize(self.guild, self.actor, self.admin, None if self.setup else i)

    async def run(self, i, callback, *args, immediate=False):
        await handle(self.service, i, "private", lambda: self.guard(i),
                     lambda: callback(i, *args), modal=immediate)

    def button(self, title, callback, row=None, *, immediate=False, danger=False):
        b = discord.ui.Button(label=title, row=row, style=discord.ButtonStyle.danger if danger else
                              discord.ButtonStyle.secondary)
        b.callback = lambda i: self.run(i, callback, immediate=immediate)
        self.add_item(b)

    def form(self, title, fields, submit, row=None):
        async def show(i):
            await i.response.send_modal(Form(self, title, fields, submit))
        self.button(title, show, row, immediate=True)

    def select(self, label, options, callback, row, *, count=1):
        if not options:
            return
        select = discord.ui.Select(placeholder=label, row=row, min_values=count, max_values=count,
                                   options=[discord.SelectOption(label=str(v)[:100], value=str(k))
                                            for k, v in options.items()])
        select.callback = lambda i: self.run(i, callback, *select.values)
        self.add_item(select)

    def member(self, callback, row=0, label="Find a member"):
        select = discord.ui.UserSelect(placeholder=label, row=row)
        select.callback = lambda i: self.run(i, callback, select.values[0].id)
        self.add_item(select)

    async def show(self, i, *, new=False):
        if not self.setup:
            self.button("Back", self.parent or (lambda j: self.service.open(j, self.guild, "Home")), 4)
            self.button("Home", lambda j: self.service.open(j, self.guild, "Home"), 4)
            self.button("Refresh", self.refresh, 4)

        async def close(j):
            self.stop()
            await j.edit_original_response(content="Session closed.", embed=None, view=None)

        self.button("Close", close, 4)
        if new:
            return await private(i, embed=self.embed, view=self)
        return await i.edit_original_response(content=None, embed=self.embed, view=self,
                                              allowed_mentions=discord.AllowedMentions.none())

    async def confirm(self, i, action, preview, execute, target="", previous="", reason=None):
        page = Page(self.service, self.guild, self.actor, self.module, admin=self.admin,
                    setup=self.setup, parent=self.refresh)
        page.embed = card("Confirm · " + action, preview)
        page.refresh = self.refresh

        async def commit(j):
            if page.spent:
                raise Denied("Confirmation already used.")
            page.spent = True
            await self.service.mutate(j, page, action, execute, target, previous, reason)
        page.button("Confirm " + action, commit, 0, danger=True)
        page.button("Cancel", self.refresh, 0)
        await page.show(i)


class Panel(discord.ui.View):
    def __init__(self, service, *, actor=None):
        persistent = actor is None
        self.actor = actor
        prefix = PREFIX if persistent else "pcl:personal:" + str(actor) + ":"
        super().__init__(timeout=None if persistent else 450)
        self.service = service
        for n, name in enumerate(MODULES):
            b = discord.ui.Button(label=name, row=n // 3, custom_id=prefix + name,
                                  style=discord.ButtonStyle.primary if n < 6 else discord.ButtonStyle.secondary)
            b.callback = lambda i, name=name: self.dispatch(i, name)
            self.add_item(b)
        quick = discord.ui.Select(row=4, custom_id=prefix + "quick", placeholder="Quick actions & attention",
            options=[discord.SelectOption(label=x) for x in ("Open queue", "Find player", "Unclaimed tickets",
                     "Review OP.GG", "Returning players", "Queue penalties", "Diagnostics", "History", "Action log",
                     "Awaiting staff", "Exceptions", "Cleanup", "Rank review")])
        quick.callback = lambda i: self.dispatch(i, None)
        self.add_item(quick)
        if not persistent:
            b = discord.ui.Button(label="Close", row=3)
            b.callback = lambda i: self.dispatch(i, "Close")
            self.add_item(b)

    async def dispatch(self, i, name):
        shared = self.actor is None

        async def guard():
            if not shared and (self.actor != i.user.id or self.is_finished()):
                raise Denied("Session expired or owned by another user.")
            await self.service.authorize(i.guild, i.user.id, False, i, shared=shared)

        async def open_page():
            if name == "Close" and not shared:
                self.stop()
                return await i.edit_original_response(content="Session closed.", embed=None, view=None)
            # Read the per-interaction selection after ACK. Select.values is
            # mutable on the single shared view during concurrent clicks.
            target = name if name is not None else i.data["values"][0]
            await self.service.open(i, i.guild, target)

        await handle(self.service, i, "shared" if shared else "private", guard, open_page)
