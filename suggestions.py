"""PCL community suggestions: persistent routing and private Components V2 pages."""

import asyncio
import logging
from functools import partial

import discord
from discord import ui

import pcl_ui
import suggestion_store as db
from suggestion_delivery import (
    CHANNELS,
    LABELS,
    NONE,
    PAGE_SIZE,
    ROLES,
    diagnose,
    escape,
    links,
    process,
    review,
    submission,
    tag,
    vote_chart,
    make_charts,
    files,
    gallery,
    reaction,
    production,
)
from suggestion_store import Invalid

log = logging.getLogger(__name__)
ADMIN = {"veto", "implement", "setup", "panel", "save", *db.DECISIONS}
FILTERS = [
    db.PENDING,
    db.PUBLISH,
    db.ACTIVE,
    db.FINAL,
    "review",
    "acknowledged",
    "APPROVED",
    "DEFERRED",
    "STAFF_REJECTED",
    "COMMUNITY_REJECTED",
    "REJECTED",
    "INCONCLUSIVE",
    "IMPLEMENTED",
    "errors",
]


def allow(app, member, cfg, action):
    if not member or member.bot or member.guild.id != app.membership_guild_id():
        raise Invalid("Use your PCL server account.")
    roles = {r.id: r.name for r in member.roles}
    if action == "submit":
        if (
            not cfg.get("enabled")
            or roles.get(cfg.get("verified")) != ROLES["verified"]
        ):
            raise Invalid("Submissions require Verified membership and an open panel.")
        return
    if (
        action in ("yes", "no", "browse")
        or member.guild_permissions.administrator
        or member.guild.owner_id == member.id
    ):
        return
    keys = ("admin",) if action in ADMIN else ("admin", "moderator")
    if not app.is_admin_member(member) or not any(
        roles.get(cfg[k]) == ROLES[k] if cfg.get(k) else ROLES[k] in roles.values()
        for k in keys
    ):
        raise Invalid(
            "PCL Admin required." if action in ADMIN else "PCL staff required."
        )


class Form(ui.Modal):
    def __init__(self, title, fields, submit):
        super().__init__(title=title, timeout=300)
        self.complete = submit
        for label, size, required in fields:
            self.add_item(
                ui.TextInput(
                    label=label,
                    max_length=size,
                    required=required,
                    style=discord.TextStyle.paragraph
                    if size > 100
                    else discord.TextStyle.short,
                )
            )

    async def on_submit(self, i):
        await self.complete(i, *[item.value or "" for item in self.children])


class Screen(ui.LayoutView):
    def __init__(self, title, body, timeout=600):
        super().__init__(timeout=timeout)
        self.box = ui.Container(
            ui.TextDisplay(f"## PCL | {title}\n{body}"), accent_colour=pcl_ui.TEAL
        )
        self.add_item(self.box)

    def row(self, *items):
        self.box.add_item(ui.ActionRow(*items))


def button(label, callback, style=discord.ButtonStyle.secondary):
    item = ui.Button(label=label, style=style)
    item.callback = callback
    return item


async def reply(i, text):
    if i.response.is_done():
        return await i.followup.send(text, ephemeral=True, allowed_mentions=NONE)
    await i.response.send_message(text, ephemeral=True, allowed_mentions=NONE)


class Suggestions:
    def __init__(self, dashboard):
        self.dashboard = dashboard
        self.app = dashboard.app
        self.bot = dashboard.bot
        self.task = None
        self.wake = asyncio.Event()
        self.alert_lock = asyncio.Lock()
        self.registered = False
        self.health = "Starting"
        self.cache = {}

    async def ready(self):
        if not self.registered:
            registry = ui.View(timeout=None)
            for action, label in LABELS.items():
                b = ui.Button(label=label, custom_id="pcl:suggest:" + action)
                b.callback = partial(self.public, action)
                registry.add_item(b)
            self.bot.add_view(registry)
            self.registered = True
        if not self.task or self.task.done():
            self.task = asyncio.create_task(self.worker(), name="suggestions")
        self.wake.set()

    async def worker(self):
        initialized = False
        while not self.bot.is_closed():
            await self.bot.wait_until_ready()
            self.wake.clear()
            try:
                if not initialized:
                    await asyncio.to_thread(db.init)
                    gid = self.app.membership_guild_id()
                    if production(gid):
                        await asyncio.to_thread(db.queue_board, gid)
                    initialized = True
                g = self.app.membership_guild_id()
                guild = self.bot.get_guild(g)
                if guild:
                    self.cache[g] = await asyncio.to_thread(db.settings, g)
                    jobs = await asyncio.to_thread(db.due, g)
                    for n in jobs:
                        await process(guild, n)
                        if n and hasattr(self.dashboard, "dev_hour_wake"):
                            self.dashboard.dev_hour_wake.set()
                    if jobs:
                        self.dashboard.wake.set()
                    if len(jobs) == 25:
                        self.wake.set()
                    self.health = "Running"
                else:
                    self.health = "PCL guild unavailable"
            except Exception as e:  # noqa: BLE001 - sanitize at the Discord boundary
                self.health = f"Retrying • {type(e).__name__}"
                log.warning("Suggestions worker %s", self.health)
                initialized = False
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=20)
            except TimeoutError:
                pass

    async def summary(self, g):
        data = await asyncio.to_thread(db.summary, g)
        if self.health != "Running":
            data["failures"] = data.get("failures", 0) + 1
        return data

    async def guard(self, i, action):
        if not i.guild or i.guild_id != self.app.membership_guild_id():
            raise Invalid("Use the PCL server.")
        cfg, member = await asyncio.gather(
            asyncio.to_thread(db.settings, i.guild_id), i.guild.fetch_member(i.user.id)
        )
        allow(self.app, member, cfg, action)
        self.cache[i.guild_id] = cfg
        return cfg, member

    async def error(self, i, e):
        log.warning("Suggestion interaction %s: %s", i.id, type(e).__name__)
        await reply(
            i,
            (
                str(e)
                if isinstance(e, Invalid)
                else "Unable to confirm. Check status before retrying."
            )
            + f" • Ref {i.id}",
        )

    async def public(self, action, i):
        try:
            mid = i.message.id
            if action == "browse":
                return await self.ballot(mid, i.user.id, i, new=True)
            if action in ("submit", "veto", *db.DECISIONS):
                cfg = self.cache.get(i.guild_id, {})
                if action != "submit" or cfg:
                    allow(self.app, i.user, cfg, action)
                if action == "submit":
                    title = "Submit suggestion"
                    fields = [
                        ("Suggestion title", 80, True),
                        ("Details • How would this improve PCL?", 700, True),
                    ]
                else:
                    title = "Confirm " + LABELS[action]
                    fields = [
                        (
                            "Private veto reason"
                            if action == "veto"
                            else "Internal notes (optional)",
                            400,
                            action == "veto",
                        )
                    ]
                return await i.response.send_modal(
                    Form(title, fields, partial(self.commit, action, mid, i.user.id))
                )
            await self.commit(action, mid, i.user.id, i)
        except Exception as e:  # noqa: BLE001 - sanitize at the Discord boundary
            await self.error(i, e)

    async def ballot(
        self, mid, uid, i, *, new=False, page=0, pick=False, number=None, vote=None
    ):
        await i.response.defer(ephemeral=True, thinking=new)
        try:
            if uid != i.user.id:
                raise Invalid("Open your own ballot.")
            cfg, member = await self.guard(i, "browse")
            g = i.guild_id
            board = (await asyncio.to_thread(db.read, g, 0))["delivery"]
            if (
                board.get("board") != mid
                or board.get("board_channel") != cfg["public"]
                or i.channel_id != cfg["public"]
                or not i.channel.permissions_for(member).view_channel
            ):
                raise Invalid("Use the current Proposed Changes panel.")
            callback = partial(self.ballot, mid, uid)
            charts = []
            if pick:
                number = int(i.data["values"][0])
            if number:
                row = await asyncio.to_thread(db.read, g, number)
                if (
                    row["status"] != db.ACTIVE
                    or row["delivery"].get("mode") != "panel"
                    or row["deadline"] <= discord.utils.utcnow()
                ):
                    raise Invalid("Voting has ended. Reopen Proposed Changes.")
                body = (
                    submission(row)
                    + f"\n\nShould PCL implement this change?\nEnds <t:{int(row['deadline'].timestamp())}:R>"
                )
                if vote:
                    await asyncio.to_thread(
                        db.act, g, number, uid, vote, cfg["revision"], i.id, mid=mid
                    )
                    self.wake.set()
                    row = await asyncio.to_thread(db.read, g, number)
                    body += (
                        f"\n**Your vote: {LABELS[vote]}**. Choose again to change it."
                    )
                if row["status"] == db.ACTIVE:
                    body += "\n\n**Live vote**\n" + vote_chart(row.get("live", {}))
                if getattr(i, "app_permissions", discord.Permissions.none()).attach_files:
                    charts = await asyncio.to_thread(make_charts, [dict(row, **row.get("live", {}))])
                view = Screen(tag(number), body)
                for name, _, alt in charts:
                    view.box.add_item(gallery(name, alt))
                view.row(
                    *[
                        button(
                            LABELS[key],
                            partial(callback, number=number, vote=key, page=page),
                            style,
                        )
                        for key, style in (
                            ("yes", discord.ButtonStyle.success),
                            ("no", discord.ButtonStyle.danger),
                        )
                    ],
                    button("Back", partial(callback, page=page)),
                )
            else:
                rows = await asyncio.to_thread(db.proposals, g)
                page = min(page, max(0, (len(rows) - 1) // PAGE_SIZE))
                start = page * PAGE_SIZE
                view = Screen(
                    "Proposed Changes",
                    f"Choose a proposal to vote privately. Page {page + 1}"
                    if rows
                    else "No open proposals.",
                )
                if rows:
                    menu = ui.Select(
                        placeholder="Choose a proposal",
                        options=[
                            discord.SelectOption(
                                label=f"{tag(r['num'])} - {r['title']}"[:100],
                                value=str(r["num"]),
                            )
                            for r in rows[start : start + PAGE_SIZE]
                        ],
                    )
                    menu.callback = partial(callback, page=page, pick=True)
                    view.row(menu)
                    controls = []
                    if page:
                        controls.append(
                            button("Previous", partial(callback, page=page - 1))
                        )
                    if start + PAGE_SIZE < len(rows):
                        controls.append(
                            button("Next", partial(callback, page=page + 1))
                        )
                    if controls:
                        view.row(*controls)
            await i.edit_original_response(view=view, attachments=files(charts), allowed_mentions=NONE)
        except Exception as e:  # noqa: BLE001 - private interaction boundary
            await self.error(i, e)

    async def commit(self, action, mid, uid, i, *inputs):
        await i.response.defer(ephemeral=True, thinking=True)
        try:
            if uid != i.user.id:
                raise Invalid("Open your own form.")
            cfg, m = await self.guard(i, action)
            g = i.guild_id
            if action == "submit":
                n = await asyncio.to_thread(
                    db.submit,
                    g,
                    uid,
                    m.display_name,
                    *inputs,
                    cfg["revision"],
                    mid,
                    i.id,
                )
                message = f"{tag(n)} received for private staff review. Thank you!"
            else:
                r = await asyncio.to_thread(db.read, g, mid=mid)
                await asyncio.to_thread(
                    db.act,
                    g,
                    r["num"],
                    uid,
                    action,
                    cfg["revision"],
                    i.id,
                    inputs[0] if inputs else "",
                    mid,
                )
                if action in db.DECISIONS and hasattr(self.dashboard, "dev_hour_wake"):
                    self.dashboard.dev_hour_wake.set()
                message = f"{tag(r['num'])} • {LABELS[action]} recorded."
            self.wake.set()
            await i.edit_original_response(content=message, allowed_mentions=NONE)
        except Exception as e:  # noqa: BLE001 - sanitize at the Discord boundary
            await self.error(i, e)

    async def command(self, ctx, action):
        try:
            if not ctx.guild or ctx.guild.id != self.app.membership_guild_id():
                raise Invalid("Use the PCL server.")
            cfg = await asyncio.to_thread(db.settings, ctx.guild.id)
            allow(self.app, ctx.author, cfg, action)
        except Exception:  # noqa: BLE001 - fail closed on unavailable configuration
            return await ctx.send(
                "Authorized PCL staff only. Check server access and storage.",
                delete_after=10,
            )
        page = Screen("Community Suggestions", "Open your private controls.", 90)

        async def launch(i):
            await Session(self, ctx.author.id).go(action, i, new=True)

        page.row(
            button(
                {
                    "panel": "Review panel repair",
                    "setup": "Open setup",
                    "status": "View status",
                }[action],
                launch,
            )
        )
        await ctx.send(view=page, delete_after=90, allowed_mentions=NONE)

    async def dashboard_page(self, page, i):
        await Session(self, page.actor, True).go("list", i, acked=True)


class Session:
    def __init__(self, service, actor, dashboard=False):
        self.service = service
        self.actor = actor
        self.dashboard = dashboard
        self.draft = None
        self.original = None
        self.filter = self.query = ""
        self.page = self.history = 0
        self.num = 0

    def btn(self, label, action, style=discord.ButtonStyle.secondary, **kwargs):
        return button(label, partial(self.go, action, **kwargs), style)

    def modal(self, label, action, field, size, required=True):
        async def show(i):
            try:
                if self.actor != i.user.id:
                    raise Invalid("Open your own session.")
                allow(
                    self.service.app,
                    i.user,
                    self.service.cache.get(i.guild_id, {}),
                    action,
                )
                num = self.num

                async def submit(j, value):
                    await self.go(action, j, value=value, target=num)

                await i.response.send_modal(
                    Form(label, [(field, size, required)], submit)
                )
            except Exception as e:  # noqa: BLE001 - sanitize at the Discord boundary
                await self.service.error(i, e)

        return button(label, show)

    async def go(self, action, i, *, new=False, acked=False, value="", target=None):
        try:
            if not acked:
                await i.response.defer(ephemeral=True, thinking=new)
            if self.actor != i.user.id:
                raise Invalid("Open your own session.")
            svc = self.service
            if self.dashboard:
                await svc.dashboard.authorize(i.guild, self.actor, False, i)
            cfg, member = await svc.guard(i, action)
            g = i.guild_id
            if action == "preview_dismiss":
                expected = await asyncio.to_thread(db.preview_reviews, g)
                if not expected:
                    raise Invalid("No completed reviews to dismiss. Refresh the list.")
                view = Screen(
                    "Dismiss completed reviews?",
                    f"**{len(expected)}** eligible notifications across all filters will be "
                    "dismissed for all staff. Decisions and results stay unchanged.",
                )
                view.row(
                    self.btn("Confirm dismissal", "dismiss_all", discord.ButtonStyle.success,
                             target=(cfg["revision"], expected)),
                    self.btn("Cancel", "list"),
                )
                return await i.edit_original_response(view=view, allowed_mentions=NONE)
            if action in ("dismiss", "restore_review", "dismiss_all"):
                bulk = action == "dismiss_all"
                if bulk:
                    revision, expected = target
                else:
                    revision, expected = cfg["revision"], (target,)
                await asyncio.to_thread(
                    db.change_review, g, self.actor, action, revision, i.id, expected
                )
                try:
                    if bulk:
                        self.filter, self.query, self.page = "results", "", 0
                        view = await self.listing(g)
                    else:
                        self.num, self.history = target[0], 0
                        view = await self.detail(g)
                    await i.edit_original_response(view=view, allowed_mentions=NONE)
                finally:
                    # Use the dashboard's serialized, digest-checked refresh path.
                    try:
                        await svc.dashboard.publish(i.guild)
                    except Exception as exc:
                        svc.dashboard.wake.set()
                        log.warning("Dashboard refresh %s: %s", i.id, type(exc).__name__)
                        await reply(i, "Review saved. Dashboard refresh queued for retry.")
                return
            if action == "home":
                return await svc.dashboard.open(i, i.guild, "Home")
            if action in (
                "setup",
                "roles",
                "channels",
                "cooldown",
                "toggle",
                "select",
                "save",
            ):
                allow(svc.app, member, cfg, "setup")
                if action == "setup":
                    self.draft = cfg.copy()
                    self.original = cfg.copy()
                if action == "save":
                    proposed = self.draft.copy()
                    if proposed != dict(cfg, enabled=False):
                        await diagnose(i.guild, proposed)
                    await svc.guard(i, "save")
                    await asyncio.to_thread(db.configure, g, self.actor, proposed, i.id)
                    svc.wake.set()
                    cfg = await asyncio.to_thread(db.settings, g)
                    svc.cache[g] = cfg
                    action = "status"
                else:
                    view = await self.setup(i, action, value)
                    return await i.edit_original_response(
                        view=view, allowed_mentions=NONE
                    )
            if action in ("note", "implement", "retry", "panel"):
                if action == "panel":
                    if not cfg["revision"]:
                        raise Invalid("Configure suggestions first.")
                    await diagnose(i.guild, cfg)
                    target = 0
                    action = "retry"
                await asyncio.to_thread(
                    db.act, g, target, self.actor, action, cfg["revision"], i.id, value
                )
                svc.wake.set()
                self.history = 0
                self.num = target
                action = "detail" if target else "status"
            if action == "status":
                view = await self.status(i.guild, cfg)
            elif action in ("detail", "history", "pick"):
                if action == "pick":
                    self.num = int(i.data["values"][0])
                    self.history = 0
                if action == "history":
                    self.history = max(0, self.history + int(value))
                view = await self.detail(g)
            else:
                if action == "results":
                    self.filter, self.query, self.page = "results", "", 0
                elif action in ("search", "filter"):
                    self.query = value.strip()
                    self.filter = i.data["values"][0] if action == "filter" else ""
                    if self.filter == "all":
                        self.filter = ""
                    self.page = 0
                elif action == "turn":
                    self.page = max(0, self.page + int(value))
                view = await self.listing(g)
            await i.edit_original_response(view=view, allowed_mentions=NONE)
        except Exception as e:  # noqa: BLE001 - sanitize at the Discord boundary
            await self.service.error(i, e)

    async def setup(self, i, action, value):
        d = self.draft
        if action == "select":
            d[value] = int(i.data["values"][0])
        if action == "toggle":
            d["enabled"] = not d["enabled"]
        if action == "cooldown":
            if not value.isascii() or not value.isdigit() or int(value) > 604800:
                raise Invalid("Enter 0–604800 seconds.")
            d["cooldown"] = int(value)
        try:
            report = await diagnose(i.guild, d)
            valid = True
        except Invalid as exc:
            report = str(exc)
            valid = False
        view = Screen(
            "Suggestion setup",
            description(d) + "\n" + report + "\nChanges apply only on save.",
        )
        roles = action == "roles" or value in ROLES
        for k, name in (ROLES if roles else CHANNELS).items():
            item = (
                ui.RoleSelect(placeholder=name)
                if roles
                else ui.ChannelSelect(
                    placeholder=name,
                    channel_types=[discord.ChannelType.text, discord.ChannelType.news],
                )
            )
            item.callback = partial(self.go, "select", value=k)
            view.row(item)
        save = self.btn("Save & sync", "save", discord.ButtonStyle.success)
        save.disabled = not valid and not (
            d["revision"]
            and not d["enabled"]
            and d == dict(self.original or {}, enabled=False)
        )
        view.row(
            self.btn(
                "Channels" if roles else "Roles", "channels" if roles else "roles"
            ),
            self.modal(
                "Cooldown", "cooldown", "Seconds between submissions • 0 disables", 6
            ),
            self.btn("Pause" if d["enabled"] else "Enable", "toggle"),
            save,
        )
        view.row(self.btn("Cancel", "status"))
        return view

    async def status(self, guild, cfg):
        data = await self.service.summary(guild.id)
        panel = ""
        if cfg["revision"]:
            row = await asyncio.to_thread(db.read, guild.id, 0)
            panel = row["error"] or (
                "Panel published" if row["delivery"].get("review") else "Panel queued"
            )
        try:
            report = await diagnose(guild, cfg)
        except Invalid as e:
            report = str(e)
        view = Screen(
            "Suggestion status",
            description(cfg)
            + f"\n{report}\n{panel}\nStorage online • Worker {self.service.health}\nDelivery issues {data.get('failures', 0)}",
        )
        view.row(
            self.btn("Setup", "setup"),
            self.btn("Publish / repair", "panel"),
            self.btn("Browse", "list"),
        )
        return view

    async def listing(self, g):
        data = await self.service.summary(g)
        rows = await asyncio.to_thread(db.browse, g, self.filter, self.query, self.page)
        text = f"Pending review {data.get(db.PENDING, 0)} • Open votes {data.get(db.ACTIVE, 0)} • Awaiting decision {data.get(db.FINAL, 0)}"
        text += f"\nCompleted reviews {data.get('review', 0)} • Acknowledged {data.get('acknowledged', 0)}"
        text += f"\n**{self.filter.replace('_', ' ').title() or escape(self.query) or 'All'}** • Page {self.page + 1}\n"
        text += (
            "\n".join(
                f"{tag(r['num'])} · {escape(r['title'])} — {r['status'].replace('_', ' ').title()}"
                + (
                    f" | {r['outcome'].replace('_', ' ').title()} | Yes {r['yes']} / No {r['no']}"
                    if self.filter in ("results", "acknowledged") and r.get("outcome")
                    else ""
                )
                + (" • Acknowledged" if r.get("acknowledged_at") else "")
                + (" • Delivery error" if r.get("error") else "")
                for r in rows[:6]
            )
            or "No matches."
        )
        view = Screen(
            "Results" if self.filter == "results" else "Community Suggestions", text
        )
        navigation = [
            self.btn("Results", "results")
            if self.filter != "results"
            else self.btn("All suggestions", "search")
        ]
        if data.get("eligible"):
            navigation.append(self.btn("Acknowledge All Completed", "preview_dismiss"))
        view.row(*navigation)
        menu = ui.Select(
            placeholder="Filter suggestions",
            options=[discord.SelectOption(label="All", value="all")]
            + [
                discord.SelectOption(
                    label=f"{k.replace('_', ' ').title()} · {data.get('failures' if k == 'errors' else k, 0)}",
                    value=k,
                )
                for k in FILTERS
            ],
        )
        menu.callback = partial(self.go, "filter")
        view.row(menu)
        if rows:
            pick = ui.Select(
                placeholder="View original and history",
                options=[
                    discord.SelectOption(
                        label=f"{tag(r['num'])} • {r['title'][:43]}",
                        value=str(r["num"]),
                    )
                    for r in rows[:6]
                ],
            )
            pick.callback = partial(self.go, "pick")
            view.row(pick)
        controls = [
            self.modal("Search", "search", "PCL number, submitter name or ID", 80),
            self.btn("Status & setup", "status"),
        ]
        if self.page:
            controls.append(self.btn("Previous", "turn", value=-1))
        if len(rows) > 6:
            controls.append(self.btn("Next", "turn", value=1))
        if self.dashboard:
            controls.append(self.btn("Dashboard", "home"))
        view.row(*controls)
        return view

    async def detail(self, g):
        r = await asyncio.to_thread(db.read, g, self.num)
        events = await asyncio.to_thread(db.browse, g, page=self.history, n=self.num)
        text = (
            review(r)
            + "\n"
            + ("" if r["deadline"] else links(r))
            + "\n"
            + (r["error"] or "")
            + "\n**Private history**"
        )
        for e in events[:6]:
            who = f"<@{e['actor']}>" if e["actor"] else "Bot"
            text += f"\n<t:{int(e['at'].timestamp())}:f> {who} • {e['action']} {escape(e['note'] or '')[:140]}"
        if r.get("acknowledged_at"):
            stamp = int(r["acknowledged_at"].timestamp())
            text += f"\n**Acknowledged** by <@{r['acknowledged_by']}> <t:{stamp}:R>"
        view = Screen("Suggestion details", text)
        controls = [
            self.btn("Back", "list"),
            self.modal("Add note", "note", "Private staff note", 400),
            self.btn("Retry / repair", "retry", target=self.num),
        ]
        if r.get("can_dismiss"):
            controls.append(self.btn(
                "Acknowledge & Dismiss", "dismiss", discord.ButtonStyle.success,
                target=(r["num"], r["revision"], r["review_version"]),
            ))
        elif r["status"] == db.FINAL and r.get("acknowledged_at"):
            controls.append(self.btn(
                "Restore to Review", "restore_review",
                target=(r["num"], r["revision"], r["review_version"]),
            ))
        if r["status"] == "APPROVED":
            controls.append(
                self.modal(
                    "Confirm implemented",
                    "implement",
                    "Internal notes (optional)",
                    400,
                    False,
                )
            )
        view.row(*controls)
        notes = [(index, e) for index, e in enumerate(events[:6]) if e["note"]]
        if notes:
            select = ui.Select(
                placeholder="Read full private note",
                options=[
                    discord.SelectOption(
                        label=f"{index + 1} • {e['action']} • {e['at']:%Y-%m-%d %H:%M UTC}",
                        value=str(index),
                    )
                    for index, e in notes
                ],
            )

            async def show_note(j):
                await j.response.defer(ephemeral=True, thinking=True)
                try:
                    if j.user.id != self.actor:
                        raise Invalid("Open your own session.")
                    if self.dashboard:
                        await self.service.dashboard.authorize(
                            j.guild, self.actor, False, j
                        )
                    await self.service.guard(j, "note")
                    await reply(j, escape(events[int(j.data["values"][0])]["note"]))
                except Exception as e:  # noqa: BLE001 - private interaction boundary
                    await self.service.error(j, e)

            select.callback = show_note
            view.row(select)
        if self.history or len(events) > 6:
            buttons = []
            if self.history:
                buttons.append(self.btn("Newer", "history", value=-1))
            if len(events) > 6:
                buttons.append(self.btn("Older", "history", value=1))
            view.row(*buttons)
        return view


def description(cfg):
    lines = [
        f"{label} • <#{cfg[key]}>" if cfg.get(key) else f"{label} • Choose channel"
        for key, label in CHANNELS.items()
    ]
    lines += [
        " • ".join(
            f"<@&{cfg[k]}>" if cfg.get(k) else label for k, label in ROLES.items()
        ),
        f"{'Enabled' if cfg['enabled'] else 'Paused'} • Cooldown {cfg['cooldown']}s",
    ]
    return "\n".join(lines)


def install(dashboard):
    bot = dashboard.bot
    service = bot.suggestions = Suggestions(dashboard)
    dashboard.routes["Suggestions"] = service.dashboard_page
    async def subscribe(payload):
        await reaction(service, payload, True)

    async def unsubscribe(payload):
        await reaction(service, payload, False)

    bot.add_listener(subscribe, "on_raw_reaction_add")
    bot.add_listener(unsubscribe, "on_raw_reaction_remove")
    bot.add_listener(service.ready, "on_ready")
    bot.add_listener(service.ready, "on_resumed")

    @bot.command()
    async def suggestionsetup(ctx):
        await service.command(ctx, "setup")

    @bot.command()
    async def suggestionstatus(ctx):
        await service.command(ctx, "status")

    @bot.command()
    async def suggestionpanel(ctx):
        await service.command(ctx, "panel")
