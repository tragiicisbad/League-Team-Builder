"""Owner-bound ephemeral explorer and administrative controls."""

import asyncio
import logging
from copy import deepcopy
from datetime import datetime, timedelta
from functools import partial
from io import BytesIO

import discord
from discord import ui

import community_charts
import voice_time
import community_store as store
from community_reports import DEFAULTS, ET, PAGES, build
from community_service import (
    EXPLORE,
    LABELS,
    NONE,
    Service,
    announcement,
    authorized,
    body,
    destination,
    lock,
    members,
    overview,
)
from community_store import Invalid
from suggestions import Form, Screen, button, reply

OPTIONS = {
    1: {"daily": "Daily chart", "weekdays": "Weekday", "hours": "Peak hours"},
    2: {"tiers": "Rank tiers", "divisions": "Divisions"},
    4: {"all": "All formations", "balanced": "Balanced", "draft": "Captains Draft"},
    5: {"primary": "Primary", "secondary": "Secondary", "avoided": "Avoided"},
}
ADMIN = {
    "edit",
    "settings",
    "channel",
    "news",
    "verified",
    "threshold",
    "minimum",
    "toggle",
    "broadcast",
    "save",
    "repair",
    "retry",
    "limits",
    "category",
}
STAFF = {"status", "history", "preview", "example", "demo", "dashboard"}
LOG = logging.getLogger(__name__)


def sample():
    # Preview-only, never enters PostgreSQL or the delivery worker.
    now = datetime.now(ET)
    players = [
        (i, 900 + i * 75, 12, "Top", "Mid", "Support", 1100, False) for i in range(20)
    ]
    events = []
    for i in range(38):
        events.append(
            {
                "kind": "mayram" if i % 8 == 0 else "game",
                "mode": "mayram" if i % 8 == 0 else "open",
                "sid": "sample",
                "at": now - timedelta(hours=(38 - i) * 6),
                "ref": str(i),
                "ids": [(i + j) % 20 for j in range(10)],
                "seconds": 80,
                "blue": 12000,
                "red": 11500,
                "winner": "blue" if i % 3 else "red",
                "lanes": [],
                "limit": 400,
                "assignments": ["Primary"] * 10,
            }
        )
    return {
        "players": players,
        "cycles": [
            {
                "sid": "sample",
                "start": now - timedelta(days=30),
                "name": "Sample season",
            }
        ],
        "reached": [],
        "events": events,
        "voice": dict(today="84h 16m", week="562h 48m", month="2,348h 12m",
                      season="6,824h 34m", lifetime="12,486h 32m",
                      connected=24, peak=46, since="season launch"),
        "registered": 24,
        "verified": 20,
    }


def select(label, choices, callback, selected=None):
    menu = ui.Select(
        placeholder=label,
        options=[
            discord.SelectOption(
                label=str(v)[:48], value=str(k), default=str(k) == str(selected)
            )
            for k, v in choices.items()
        ],
    )
    menu.callback = callback
    return menu


def parse(value, minimum=False):
    try:
        numbers = (
            sorted({int(v.strip()) for v in value.split(",")}) if value.strip() else []
        )
    except ValueError:
        raise Invalid("Enter whole numbers separated by commas.") from None
    if minimum:
        if len(numbers) != 1 or not 5 <= numbers[0] <= 500:
            raise Invalid("Choose a sample size between 5 and 500.")
        return numbers[0]
    if len(numbers) > 12 or any(n < 1 or n > 10000000 for n in numbers):
        raise Invalid("Enter up to 12 positive thresholds, at most 10 million.")
    return numbers


async def attach(view, report):
    if report["chart"]:
        title, rows = report["chart"]
        try:
            buf = await asyncio.to_thread(community_charts.draw, title, tuple(rows))
            if buf:
                view.box.add_item(
                    ui.MediaGallery(
                        discord.MediaGalleryItem(
                            "attachment://community.png", description=title
                        )
                    )
                )
                return [discord.File(BytesIO(buf), filename="community.png")]
        except (ValueError, OSError, RuntimeError):
            LOG.warning("Community chart unavailable")
    return []


class Session:
    def __init__(self, service, actor, *, staff=False, dashboard=False):
        self.svc = service
        self.actor = actor
        self.staff = staff
        self.dashboard = dashboard
        self.demo = False
        self.page = self.days = self.offset = self.history = 0
        self.sid = self.option = ""
        self.previous = []
        self.draft = None
        self.category = "Games"
        self.closed = False
        self.busy = asyncio.Lock()

    def btn(self, label, action, value=None, style=discord.ButtonStyle.secondary):
        return button(label, partial(self.go, action, value=value), style)

    def form(self, label, action, prompt):
        async def open_form(i):
            if (
                self.closed
                or i.user.id != self.actor
                or not authorized(self.svc.app, i.user, {}, "admin")
            ):
                return await reply(i, "Admin access required.")
            category = self.category

            async def submit(j, text):
                await self.go(action, j, value=(category, text))

            await i.response.send_modal(
                Form(label, [(prompt, 100, action == "minimum")], submit)
            )

        return button(label, open_form)

    async def go(self, action, i, *, value=None, new=False, acked=False):
        if not acked:
            await i.response.defer(ephemeral=True, thinking=new)
        try:
            async with self.busy:
                if (
                    self.closed
                    or i.user.id != self.actor
                    or not i.guild
                    or i.guild.id != self.svc.app.membership_guild_id()
                ):
                    raise Invalid("This session is closed or belongs to someone else.")
                if self.dashboard:
                    await self.svc.dashboard.authorize(i.guild, i.user.id, False, i)
                state, member = await asyncio.gather(
                    asyncio.to_thread(store.config, i.guild.id),
                    i.guild.fetch_member(self.actor),
                )
                cfg = state["settings"]
                level = (
                    "admin"
                    if action in ADMIN
                    else "staff"
                    if self.staff or action in STAFF
                    else "player"
                )
                if not authorized(self.svc.app, member, cfg, level):
                    raise Invalid("Your current PCL role cannot use this control.")
                if action == "close":
                    self.closed = True
                    return await i.edit_original_response(
                        view=Screen("Community Statistics", "Session closed."),
                        attachments=[],
                    )
                if not self.staff:
                    if (
                        not cfg["enabled"]
                        or i.channel_id != cfg.get("channel")
                        or (new and i.message.id != state["panel"].get("message"))
                    ):
                        raise Invalid("Open the current statistics panel.")
                    ch = await destination(i.guild, cfg)
                    if not ch.permissions_for(member).view_channel:
                        raise Invalid("Channel access required.")
                if action == "dashboard":
                    return await self.svc.dashboard.open(i, i.guild, "Home")
                files = []
                if action in ADMIN | STAFF and action != "demo":
                    self.demo = False
                    view = await self.admin(i, state, action, value)
                else:
                    if action == "demo":
                        self.demo = True
                    view, files = await self.explore(i, state, action, value)
                try:
                    await i.edit_original_response(
                        view=view, attachments=files, allowed_mentions=NONE
                    )
                except discord.HTTPException:
                    if not files:
                        raise
                    view.box.remove_item(
                        next(
                            item
                            for item in view.box.children
                            if isinstance(item, ui.MediaGallery)
                        )
                    )
                    await i.edit_original_response(
                        view=view, attachments=[], allowed_mentions=NONE
                    )
        except Exception as exc:  # noqa: BLE001 - never leak details to channel
            LOG.warning("Community interaction %s %s", i.id, type(exc).__name__)
            await reply(
                i,
                (
                    str(exc)
                    if isinstance(exc, Invalid)
                    else "Temporarily unavailable. Retry or check staff diagnostics."
                )
                + f" • Ref {i.id}",
            )

    async def explore(self, i, state, action, value):
        cfg = state["settings"]
        if self.demo:
            data = sample()
            names = {}
        else:
            names = members(i.guild, cfg)
            data = await asyncio.to_thread(store.load, i.guild.id, names)
        if not data or "cycles" not in data:
            view = Screen("Community Statistics", overview(data, cfg))
            view.row(self.btn("Refresh", "refresh"), self.btn("Close", "close"))
            return view, []
        if action in ("page", "home", "demo"):
            if action != "demo":
                self.previous = (
                    self.previous + [(self.page, self.days, self.sid, self.option)]
                )[-12:]
            self.page = int(i.data["values"][0]) if action == "page" else 0
            self.days = self.offset = 0
            self.sid = self.option = ""
        if action == "back" and self.previous:
            self.page, self.days, self.sid, self.option = self.previous.pop()
            self.offset = 0
        if action == "period":
            period = i.data["values"][0]
            self.days = int(period) if period.isdecimal() else 0
            self.sid = "" if period.isdecimal() else period
        if action == "option":
            self.option = i.data["values"][0]
            if self.option == "all":
                self.option = ""
        if action == "scroll":
            self.offset = max(0, self.offset + value)
        report = await asyncio.to_thread(
            build, data, cfg, self.page, self.days, self.sid, self.option, names=names
        )
        if self.page == 6:
            report["sections"] = report["sections"][self.offset : self.offset + 5]
        title = ("SAMPLE • " if self.demo else "") + report["title"]
        view = Screen(title, body(report))
        files = await attach(view, report)
        view.row(
            select(
                "Explore statistics",
                dict(enumerate(PAGES)),
                partial(self.go, "page"),
                self.page,
            )
        )
        cycles = data["cycles"]
        if self.page in (1, 3, 4, 5, 7, 9):
            choices = {
                "0": "Current season",
                "1": "Today",
                "7": "Last 7 days",
                "14": "Last 14 days",
                "30": "Last 30 days",
                "*": "All tracked history",
            }
            choices.update(
                {
                    c["sid"]: f"{c['start']:%Y-%m} • {c['name']}"
                    for c in cycles[1 + self.offset : 20 + self.offset]
                }
            )
            view.row(
                select(
                    "Reporting period",
                    choices,
                    partial(self.go, "period"),
                    self.sid or self.days,
                )
            )
        if self.page in OPTIONS:
            view.row(
                select(
                    "Breakdown",
                    OPTIONS[self.page],
                    partial(self.go, "option"),
                    self.option or next(iter(OPTIONS[self.page])),
                )
            )
        size = 5 if self.page == 6 else 19
        if self.page in (1, 3, 4, 5, 6, 7, 9) and (
            self.offset or len(cycles) + (1 if self.page == 6 else -1) > size
        ):
            buttons = []
            if self.offset:
                buttons.append(self.btn("Newer seasons", "scroll", -size))
            if self.offset + size < len(cycles) + (1 if self.page == 6 else -1):
                buttons.append(self.btn("Older seasons", "scroll", size))
            if buttons:
                view.row(*buttons)
        controls = [
            self.btn("Home", "home"),
            self.btn("Back", "back"),
            self.btn("Refresh", "refresh"),
            self.btn("Close", "close"),
        ]
        if self.staff:
            controls.append(self.btn("Settings", "status"))
        view.row(*controls)
        return view, files

    async def admin(self, i, state, action, value):
        guild = i.guild
        g = guild.id
        cfg = state["settings"]
        if action == "settings":
            self.draft = deepcopy(cfg)
            self.rev = state["revision"]
        d = self.draft
        if action in ("channel", "news", "verified"):
            d[action] = int(i.data["values"][0])
        if action in ("toggle", "broadcast"):
            key = "enabled" if action == "toggle" else "announce"
            d[key] = not d[key]
        if action == "minimum":
            d["minimum"] = parse(value[1], True)
        if action == "category":
            self.category = i.data["values"][0]
        if action == "threshold":
            d["limits"][value[0]] = parse(value[1])
        if action in ("category", "limits", "threshold"):
            v = Screen(
                "Milestones",
                "Thresholds • blank disables a category\n"
                + "\n".join(
                    f"**{LABELS[k]}** · {', '.join(map(str, steps)) or 'Off'}"
                    for k, steps in d["limits"].items()
                ),
            )
            v.row(
                select(
                    "Choose category",
                    LABELS,
                    partial(self.go, "category"),
                    self.category,
                )
            )
            v.row(
                self.form(
                    "Edit thresholds", "threshold", "Comma-separated • blank disables"
                ),
                self.btn("Preview", "example"),
                self.btn("Back", "edit"),
            )
            return v
        if action == "example":
            steps = (d or cfg)["limits"]
            key = self.category
            v = Screen(
                "SAMPLE • Community Milestone",
                announcement(key, (steps[key] or DEFAULTS[key])[0], "Sample", steps),
            )
            v.row(self.btn("Back", "limits" if d else "status"))
            return v
        if action == "save":
            if self.rev != state["revision"]:
                raise Invalid("Settings changed. Reopen configuration.")
            if d["enabled"] or d["announce"] or not self.rev:
                members(guild, d)
                await destination(guild, d)
                if d.get("news") or d["announce"]:
                    await destination(guild, d, True)
            if not authorized(
                self.svc.app, await guild.fetch_member(self.actor), cfg, "admin"
            ):
                raise Invalid("Admin required.")
            async with lock(g):
                await asyncio.to_thread(store.save, g, self.rev, d)
            self.svc.wake.set()
            self.draft = None
            state = await asyncio.to_thread(store.config, g)
            cfg = state["settings"]
        elif action in (
            "settings",
            "edit",
            "channel",
            "news",
            "verified",
            "minimum",
            "toggle",
            "broadcast",
        ):
            v = Screen(
                "Community configuration",
                description(d)
                + "\nSave validates access. Tracking starts at the next rollover.",
            )
            for key, label in (
                ("channel", "Dashboard channel"),
                ("news", "Announcement channel"),
                ("verified", "Verified role"),
            ):
                control = (
                    ui.RoleSelect(placeholder=label)
                    if key == "verified"
                    else ui.ChannelSelect(
                        placeholder=label,
                        channel_types=[
                            discord.ChannelType.text,
                            discord.ChannelType.news,
                        ],
                    )
                )
                control.callback = partial(self.go, key)
                v.row(control)
            v.row(
                self.btn("Pause panel" if d["enabled"] else "Enable panel", "toggle"),
                self.btn("Pause news" if d["announce"] else "Enable news", "broadcast"),
                self.btn("Milestones", "limits"),
                self.form("Privacy", "minimum", "Minimum distinct players (5–500)"),
            )
            v.row(
                self.btn(
                    "Save configuration", "save", style=discord.ButtonStyle.success
                ),
                self.btn("Cancel", "status"),
            )
            return v
        if action == "preview":
            v = Screen(
                "SAMPLE • PCL | Community Statistics",
                overview(sample(), dict(cfg, enabled=True)),
            )
            v.row(self.btn("Explore sample", "demo"), self.btn("Back", "status"))
            return v
        if action == "history":
            self.history = max(0, self.history + (value or 0))
            rows = await asyncio.to_thread(store.deliveries, g, True, self.history)
            lines = []
            for scope, key, target, cid, at, mid, tries, error in rows:
                outcome = (
                    f"[Delivered](https://discord.com/channels/{g}/{cid}/{mid})"
                    if mid
                    else error or "Queued"
                )
                lines.append(
                    f"{LABELS[key]} • {target} · <t:{int(at.timestamp())}:d> • {outcome} · {tries} attempts"
                )
            v = Screen("Announcement history", "\n".join(lines) or "No deliveries.")
            v.row(
                self.btn("Previous", "history", -1),
                self.btn("Next", "history", 1),
                self.btn("Retry failed", "retry"),
                self.btn("Back", "status"),
            )
            return v
        if action in ("repair", "retry"):
            if not state["revision"]:
                raise Invalid("Save configuration first.")
            if action == "retry":
                await asyncio.to_thread(store.retry, g)
            await self.svc.tick(guild, True)
            state = await asyncio.to_thread(store.config, g)
        try:
            members(guild, cfg)
            await destination(guild, cfg)
            if cfg.get("news") or cfg["announce"]:
                await destination(guild, cfg, True)
            check = "Channel access verified"
        except Invalid as exc:
            check = str(exc)
        started = state.get("started")
        tracking = (
            f"Tracked since <t:{int(started.timestamp())}:d>"
            if started
            else "Waiting for rollover"
            if state["revision"]
            else "Setup required"
        )
        stamp = state["updated"]
        updated = f"<t:{int(stamp.timestamp())}:R>" if stamp else "Pending"
        v = Screen(
            "Community Statistics",
            f"**{state['state']}** • Updated {updated}\n"
            + description(cfg)
            + f"\n\n**Diagnostics**\n{tracking} • Storage online • Worker {self.svc.health}\n{check}\n{state['failures']} delivery errors • {state['error'] or 'No refresh errors'}",
        )
        v.row(
            self.btn("Configure", "settings"),
            self.btn("Publish / repair", "repair"),
            self.btn("Refresh", "status"),
        )
        v.row(
            self.btn("Preview", "preview"),
            self.btn("Milestone preview", "example"),
            self.btn("Announcement history", "history"),
        )
        v.row(
            *([self.btn("Staff home", "dashboard")] if self.dashboard else []),
            self.btn("Close", "close"),
        )
        return v


def description(d):
    lines = [
        f"{name} · <#{d[key]}>" if d.get(key) else f"{name} · Choose channel"
        for key, name in (("channel", "Panel"), ("news", "Milestones"))
    ]
    return (
        "\n".join(lines)
        + (
            "\nVerified • <@&" + str(d["verified"]) + ">"
            if d.get("verified")
            else "\nChoose Verified role"
        )
        + f"\nPanel {'on' if d['enabled'] else 'off'} • News {'on' if d['announce'] else 'off'} • Minimum sample {d['minimum']}"
    )


def install(dashboard):
    bot = dashboard.bot
    svc = bot.community_stats = Service(dashboard)

    async def launch(i):
        await Session(svc, i.user.id).go("home", i, new=True)

    async def start():
        if not getattr(svc, "registered", False):
            registry = ui.View(timeout=None)
            control = ui.Button(label="Explore Statistics", custom_id=EXPLORE)
            control.callback = launch
            registry.add_item(control)
            bot.add_view(registry)
            svc.registered = True
        await svc.ready()

    async def ready_outcome(check, passed):
        await asyncio.to_thread(store.readiness, check, passed)

    async def permissions_changed(before, after):
        if after.guild.id != svc.app.membership_guild_id() or not isinstance(
            after, (discord.TextChannel, discord.Role)
        ):
            return
        state = await asyncio.to_thread(store.config, after.guild.id)
        if state["revision"] and (
            isinstance(after, discord.Role) or after.id == state["panel"].get("channel")
        ):
            svc.revalidate = True
            svc.wake.set()

    bot.add_listener(permissions_changed, "on_guild_channel_update")
    bot.add_listener(permissions_changed, "on_guild_role_update")
    bot.add_listener(ready_outcome, "on_community_ready")
    bot.add_listener(start, "on_ready")
    bot.add_listener(start, "on_resumed")
    voice_time.install(bot, svc.app.membership_guild_id)

    async def route(page, i):
        await Session(svc, page.actor, staff=True, dashboard=True).go(
            "status", i, acked=True
        )

    dashboard.routes["Community Statistics"] = route

    async def command(ctx, action):
        if not ctx.guild or not authorized(
            svc.app, ctx.author, {}, "staff" if action == "status" else "admin"
        ):
            return await ctx.send("Authorized staff only.", delete_after=10)
        v = Screen("Community Statistics", "Open private staff controls.", 90)

        async def open_session(i):
            await Session(svc, ctx.author.id, staff=True).go(action, i, new=True)

        v.row(
            button(
                {
                    "status": "Diagnostics",
                    "settings": "Configure",
                    "repair": "Refresh / repair",
                }[action],
                open_session,
            )
        )
        await ctx.send(view=v, delete_after=90, allowed_mentions=NONE)

    @bot.command()
    async def communitysetup(ctx):
        await command(ctx, "settings")

    @bot.command()
    async def communitystatus(ctx):
        await command(ctx, "status")

    @bot.command()
    async def communitypanel(ctx):
        await command(ctx, "repair")

    @bot.command()
    async def communityrefresh(ctx):
        await command(ctx, "repair")
