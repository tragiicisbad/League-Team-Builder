"""Personal navigation. Shared messages only dispatch, never receive private edits."""
import asyncio
import pcl_ui
from uuid import uuid4
from discord import ui
from staff_dashboard_layout import ACTIONS, ROOT, TEAL, note

import discord
from staff_dashboard_health import PREFIX

MODULES = ("Queue", "Matches", "Players", "Tickets", "Verification", "OP.GG",
           "Moderation", "Statistics", "Activity", "Health", "Settings", "Refresh", "Attention")


class Denied(Exception):
    """Only use with fixed, safe instructions."""


async def private(i, content=None, **kwargs):
    # Domain controllers can also be opened from the dashboard.
    if isinstance(kwargs.get("view"), pcl_ui.Integrated):
        kwargs.update(pcl_ui.card(kwargs.pop("embed", None), kwargs["view"], content))
        content = None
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
        self.layout = None
        self.context = []

    async def guard(self, i):
        if i.user.id != self.actor or self.is_finished() or i.is_expired() or (
                self.layout is not None and self.layout.is_finished()):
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

    def section(self, text, label, callback):
        button = ui.Button(label=label)
        button.callback = lambda i: self.run(i, callback)
        self.context.append(ui.Section(text, accessory=button))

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
            await j.edit_original_response(view=note("Session closed."))

        self.button("Close", close, 4)
        layout = self.render()
        if new:
            return await private(i, view=layout)
        return await i.edit_original_response(view=layout, allowed_mentions=discord.AllowedMentions.none())

    def render(self):
        # Existing feature builders author a card and use View's row packing.
        # Only this LayoutView goes on the wire. Keep the original callbacks,
        # including select state and the live Page.guard authorization.
        self.layout = ui.LayoutView(timeout=self.timeout)
        e = self.embed
        blocks = [e.description or ""]
        blocks.extend(f"**{f.name}**\n{f.value}" for f in e.fields)
        if e.footer.text:
            blocks.append("-# " + e.footer.text)
        body = "\n\n".join(filter(None, blocks))
        title = f"## {e.title or self.module}"
        box = ui.Container(ui.TextDisplay(title), accent_colour=TEAL)
        if body:
            if len(body) > 3600:
                # Keep the full data available privately, including long team
                # cards. Never truncate the preview of a destructive operation.
                if title.startswith("## Confirm"):
                    raise Denied("Preview too long. Use the dedicated workflow.")
                async def details(j):
                    for start in range(0, len(body), 3500):
                        await private(j, view=note(body[start:start+3500]))
                box.add_item(ui.Section(body[:3350] + "…", accessory=self.detail_button(details)))
            else:
                box.add_item(ui.TextDisplay(body))
        for section in self.context:
            box.add_item(section)
        rows = {}
        for item in self.children:
            rows.setdefault(item._rendered_row or 0, []).append(item)
        for row, items in sorted(rows.items()):
            # Preserve all alert actions at Discord's 40-component limit.
            if row == 4 and box._total_count + 2 + len(items) <= 40:
                box.add_item(ui.Separator())
            if (row != 4 and len(items) == 1 and isinstance(items[0], ui.Button)
                    and len(box.children) == 2 and isinstance(box.children[1], ui.TextDisplay)):
                text = box.children[1]
                box.remove_item(text)
                box.add_item(ui.Section(text, accessory=items[0]))
            else:
                box.add_item(ui.ActionRow(*items))
        self.layout.add_item(box)
        return self.layout

    def detail_button(self, callback):
        button = ui.Button(label="Full details")
        button.callback = lambda i: self.run(i, callback)
        return button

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


class Dispatch:
    async def dispatch(self, i, name):
        shared = self.actor is None

        async def guard():
            if not shared and (self.actor != i.user.id or self.is_finished() or i.is_expired()):
                raise Denied("Session expired or owned by another user.")
            await self.service.authorize(i.guild, i.user.id, False, i, shared=shared)

        async def open_page():
            # Read the per-interaction selection after ACK, never shared Select.values.
            target = name if name is not None else i.data["values"][0]
            if target == "Close" and not shared:
                self.stop()
                return await i.edit_original_response(view=note("Session closed."))
            await self.service.open(i, i.guild, target)

        await handle(self.service, i, "shared" if shared else "private", guard, open_page)


def menu(prefix, callback, *, personal=False):
    choices = dict(ACTIONS)
    if personal:
        choices["Close"] = "Close session"
    item = ui.Select(custom_id=prefix + "quick", placeholder="Administration & Settings",
                     options=[discord.SelectOption(label=label, value=route) for route, label in choices.items()])
    item.callback = lambda i: callback(i, None)
    return item


class Panel(Dispatch, ui.View):
    """Never sent. One global ID registry covers both legacy and nested controls."""
    def __init__(self, service):
        super().__init__(timeout=None)
        self.service, self.actor = service, None
        for n, name in enumerate(MODULES):
            b = ui.Button(label=name, row=n // 4, custom_id=PREFIX + name)
            b.callback = lambda i, name=name: self.dispatch(i, name)
            self.add_item(b)
        quick = menu(PREFIX, self.dispatch)
        quick.row = 4
        self.add_item(quick)


class Dashboard(Dispatch, ui.LayoutView):
    def __init__(self, service, model, *, actor=None):
        personal = actor is not None
        super().__init__(timeout=450 if personal else None)
        self.service, self.actor = service, actor
        prefix = f"pcl:personal:{uuid4().hex}:" if personal else PREFIX
        now = int(discord.utils.utcnow().timestamp())
        box = ui.Container(ui.TextDisplay(f"## PCL | STAFF DASHBOARD\n{model.status} • Updated <t:{now}:R>"),
                           accent_colour=TEAL, id=None if personal else ROOT)
        for name, title, text, label in model.sections():
            if name == "Queue":
                box.add_item(ui.Separator())
            button = ui.Button(label=label, custom_id=prefix + name,
                               style=discord.ButtonStyle.primary if name == "Attention" else discord.ButtonStyle.secondary)
            button.callback = lambda i, key=name: self.dispatch(i, key)
            box.add_item(ui.Section(f"**{title}**\n{text}", accessory=button))
        box.add_item(ui.ActionRow(menu(prefix, self.dispatch, personal=personal)))
        self.add_item(box)
        if not personal:
            # Never shadow the global registry with a per-message listener.
            self.stop()
