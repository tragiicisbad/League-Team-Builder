"""Single-writer management of the public Overview and milestone outbox."""

import asyncio
import hashlib
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import discord
from discord import ui

import community_store as store
import pcl_ui
from community_reports import build, voice_lines
from community_store import Invalid
from pcl_roles import ADMIN_ROLE_NAME, STAFF_ROLE_NAMES, VERIFIED_ROLE_NAME

MARK = "pcl:community:overview:v1"
EXPLORE = "pcl:community:explore:v1"
NONE = discord.AllowedMentions.none()
log = logging.getLogger(__name__)
LABELS = {
    "Games": "Standard games",
    "Verified": "Verified members",
    "Daily": "Games today",
    "Appearances": "Player appearances",
    "Participants": "Season participants",
    "Mayrams": "Mayrams games",
}


def authorized(app, member, cfg, level="player"):
    if member.bot or member.guild.id != app.membership_guild_id():
        return False
    if member.guild_permissions.administrator or member.guild.owner_id == member.id:
        return True
    if app.is_admin_member(member):
        return level != "admin" or any(r.name == ADMIN_ROLE_NAME for r in member.roles)
    return level == "player" and any(
        r.id == cfg.get("verified") and r.name == VERIFIED_ROLE_NAME
        for r in member.roles
    )


def members(guild, cfg):
    role = guild.get_role(cfg["verified"]) if cfg.get("verified") else None
    if not role or role.name != VERIFIED_ROLE_NAME:
        raise Invalid("Select the existing Verified role.")
    if guild.unavailable or not guild.chunked:
        raise Invalid("Waiting for complete guild membership.")
    return {
        m.id: discord.utils.escape_mentions(
            discord.utils.escape_markdown(m.display_name)
        ).replace("<", "‹")
        for m in role.members
        if not m.bot and store.eligible(m.id)
    }


async def destination(guild, cfg, news=False, cid=None):
    key = "news" if news else "channel"
    if not cfg.get(key):
        raise Invalid(
            "Select an announcement channel."
            if news
            else "Select a statistics channel."
        )
    try:
        ch = await guild.fetch_channel(cid or cfg[key])
    except discord.HTTPException:
        raise Invalid(
            f"Cannot access the selected {key} destination. Check View Channel."
        ) from None
    if ch.guild.id != guild.id or ch.type not in (
        discord.ChannelType.text,
        discord.ChannelType.news,
    ):
        raise Invalid("Select an existing server text channel.")
    p = ch.permissions_for(guild.me)
    if not (p.view_channel and p.send_messages and p.read_message_history):
        raise Invalid(
            f"Bot needs View Channel, Send Messages and Read Message History in <#{ch.id}>."
        )
    role = guild.get_role(cfg["verified"]) if cfg.get("verified") else None
    if (
        not role
        or role.name != VERIFIED_ROLE_NAME
        or not (
            ch.permissions_for(role).view_channel
            and ch.permissions_for(role).read_message_history
        )
    ):
        raise Invalid(
            f"Verified needs View Channel and Read Message History in <#{ch.id}>."
        )
    if not news:
        for r in guild.roles:
            if (
                r.id == role.id
                or r.name in STAFF_ROLE_NAMES
                or r.permissions.administrator
            ):
                continue
            if r.is_bot_managed() and r.tags.bot_id == guild.me.id:
                continue
            if ch.permissions_for(r).view_channel:
                raise UnsafeVisibility(
                    "Hide the statistics channel from everyone except Verified, staff and the bot."
                )
        if any(
            not isinstance(r, discord.Role) and r.id != guild.me.id and ow.view_channel
            for r, ow in ch.overwrites.items()
        ):
            raise UnsafeVisibility(
                "Remove individual View Channel grants on the statistics channel."
            )
    return ch


def bar(n, total):
    size = min(12, int(12 * n / max(total, 1)))
    return "▰" * size + "▱" * (12 - size)


def meter(key, n, goal):
    return f"**{LABELS[key]}** · {n:,} / {goal:,}\n{bar(n, goal)} {min(100, int(100 * n / goal))}%"


def body(report):
    lines = [f"-# {report['period']} • Eastern time"]
    for title, items in report["sections"]:
        lines.append(f"**{title}**\n" + "\n".join(items))
    if report["bars"]:
        rows = report["bars"]
        maximum = max([v or 0 for _, v, _ in rows] + [1])
        lines.append(
            "\n".join(
                f"{k}  {bar(v, maximum)}  {v} · {p}"
                if v is not None
                else f"{k} · Small sample"
                for k, v, p in rows
            )
        )
    lines.extend(meter(*x) for x in report["progress"])
    return "\n\n".join(lines)


def overview(data, cfg):
    if not cfg["enabled"]:
        return "Statistics paused by staff."
    if data is None or "cycles" not in data:
        prefix = ""
        if data and data.get("voice"):
            prefix = "**Community voice activity • Eastern time**\n" + "\n".join(voice_lines(data["voice"])) + "\n\n"
        return prefix + (
            "Match tracking begins with the next PCL season.\n"
            "Explore participation, match activity, server rankings and records after launch.\n\n**Awaiting season launch**"
        )
    return body(build(data, cfg))


def announcement(key, target, scope, limits):
    label = LABELS[key]
    when = (
        f" • {scope} ET"
        if key == "Daily"
        else " • Seasonal"
        if key == "Participants"
        else " • Since launch"
    )
    next_goal = next((v for v in limits.get(key, []) if v > target), None)
    text = f"**{target:,} {label.lower()}**{when}\nThank you for helping Prim Customs League grow."
    if next_goal:
        text += "\n\nNext milestone\n" + meter(key, target, next_goal)
    return text


def card(marker, text, stamp=None, enabled=True):
    view = ui.LayoutView(timeout=None)
    root, head = pcl_ui.identity(marker)
    title = "Statistics" if marker == MARK else "Milestone"
    box = ui.Container(
        ui.TextDisplay(f"## PCL | Community {title}\n{text}", id=head),
        id=root,
        accent_colour=pcl_ui.TEAL,
    )
    if marker == MARK:
        box.add_item(
            ui.ActionRow(
                ui.Button(
                    label="Explore Statistics",
                    custom_id=EXPLORE,
                    disabled=not enabled,
                    style=discord.ButtonStyle.primary,
                )
            )
        )
        box.add_item(ui.TextDisplay(f"-# Updated <t:{stamp}:R>"))
    view.add_item(box)
    view.stop()
    return view


async def recover(ch, marker, message, after):
    def owned(m):
        return m.author.id == ch.guild.me.id and pcl_ui.marked(m, marker)

    if message:
        try:
            post = await ch.fetch_message(message)
        except discord.NotFound as exc:
            if exc.code == 10008:
                return None
            raise
        if not owned(post):
            raise Invalid("Managed message ownership mismatch.")
        return post
    if after:
        async for post in ch.history(limit=None, after=after - timedelta(minutes=1)):
            if owned(post):
                return post
    return None


def nonce(marker):
    return hashlib.sha256(marker.encode()).hexdigest()[:24]


@asynccontextmanager
async def lock(g):
    manager = store.exclusive(g)
    await asyncio.to_thread(manager.__enter__)
    try:
        yield
    finally:
        await asyncio.to_thread(manager.__exit__, None, None, None)


async def publish(guild, state):
    cfg = state["settings"]
    g = guild.id
    rev = state["revision"]
    panel = state["panel"]
    if not cfg["enabled"] and not panel:
        await asyncio.to_thread(store.finish, g, rev, None)
        return
    ch = await destination(guild, cfg)
    data = await asyncio.to_thread(store.load, g, members(guild, cfg))
    text = await asyncio.to_thread(overview, data, cfg)
    if cfg["enabled"]:
        text += "\n\n" + await asyncio.to_thread(store.travo_store.summary, g)
    now = int(datetime.now(UTC).timestamp())
    old = ch
    if panel and panel["channel"] != ch.id:
        try:
            old = await guild.fetch_channel(panel["channel"])
        except discord.NotFound as exc:
            if exc.code != 10003:
                raise
            old = None
    after = (
        datetime.fromtimestamp(panel["intent"], UTC) if panel.get("intent") else None
    )
    post = await recover(old, MARK, panel.get("message"), after) if old else None
    if post and old.id != ch.id:
        await post.delete()
        post = None
    if post:
        if not pcl_ui.current(
            post, card(MARK, text, panel.get("stamp", now), cfg["enabled"])
        ):
            await post.edit(
                view=card(MARK, text, now, cfg["enabled"]), allowed_mentions=NONE
            )
        else:
            now = panel.get("stamp", now)
    else:
        intent = panel.get("intent") or now
        await asyncio.to_thread(store.remember, g, {"channel": ch.id, "intent": intent})
        post = await ch.send(
            view=card(MARK, text, now, cfg["enabled"]),
            nonce=nonce(f"{MARK}:{ch.id}:{intent}"),
            allowed_mentions=NONE,
        )
    await asyncio.to_thread(
        store.remember, g, {"channel": ch.id, "message": post.id, "stamp": now}
    )
    await asyncio.to_thread(store.finish, g, rev, text)


async def deliver(guild, cfg, row):
    scope, key, target, cid, at, _, prior, _ = row
    ident = (scope, key, target)
    g = guild.id
    marker = f"pcl:community:{g}:{scope}:{key}:{target}"
    try:
        ch = await destination(guild, cfg, True, cid if prior else None)
        post = await recover(ch, marker, None, at) if prior else None
        if not post:
            if target not in cfg["limits"].get(key, []):
                return
            if not await asyncio.to_thread(store.attempt, g, ident, channel=ch.id):
                return
            text = announcement(key, target, scope, cfg["limits"])
            post = await ch.send(
                view=card(marker, text), allowed_mentions=NONE, nonce=nonce(marker)
            )
        await asyncio.to_thread(store.attempt, g, ident, post.id)
    except (TimeoutError, discord.HTTPException, Invalid, OSError) as exc:
        await asyncio.to_thread(
            store.attempt,
            g,
            ident,
            None,
            str(exc) if isinstance(exc, Invalid) else type(exc).__name__,
        )


class UnsafeVisibility(Invalid):
    """An access grant is broader than the public statistics policy."""


async def redact(guild, panel):
    if not panel.get("message"):
        return
    ch = await guild.fetch_channel(panel["channel"])
    msg = await recover(ch, MARK, panel["message"], None)
    if msg:
        await msg.edit(
            view=card(
                MARK,
                "Unavailable while staff review channel access.",
                int(datetime.now(UTC).timestamp()),
                False,
            ),
            allowed_mentions=NONE,
        )


class Service:
    def __init__(self, dashboard):
        self.dashboard = dashboard
        self.bot = dashboard.bot
        self.app = dashboard.app
        self.task = None
        self.wake = asyncio.Event()
        self.health = "Starting"
        self.revalidate = True

    async def ready(self):
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(
                self.worker(), name="PCL Community Statistics"
            )
        self.wake.set()

    async def tick(self, guild, force=False):
        g = guild.id
        async with lock(g):
            state = await asyncio.to_thread(store.config, g)
            if not state["revision"]:
                return
            cfg = state["settings"]
            try:
                if (
                    force
                    and state["panel"].get("channel") == cfg.get("channel")
                    and state["panel"].get("message")
                ):
                    await destination(guild, cfg, cid=state["panel"]["channel"])
                roster = members(guild, cfg)
                await asyncio.to_thread(store.verified, g, len(roster))
                if cfg["announce"]:
                    for row in await asyncio.to_thread(store.deliveries, g):
                        await deliver(guild, cfg, row)
                if state["due"] or force:
                    await publish(guild, state)
            except Exception as exc:
                await asyncio.to_thread(
                    store.finish,
                    g,
                    state["revision"],
                    None,
                    str(exc) if isinstance(exc, Invalid) else type(exc).__name__,
                )
                if isinstance(exc, UnsafeVisibility):
                    await redact(guild, state["panel"])
                raise

    async def worker(self):
        while not self.bot.is_closed():
            await self.bot.wait_until_ready()
            self.wake.clear()
            try:
                guild = self.bot.get_guild(self.app.membership_guild_id())
                if guild:
                    force, self.revalidate = self.revalidate, False
                    await self.tick(guild, force)
                self.health = "Running" if guild else "Waiting for guild"
            except Exception as exc:  # noqa: BLE001 - keep the worker alive
                self.health = f"Retrying • {type(exc).__name__}"
                log.warning("Community statistics %s", self.health)
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=60)
            except TimeoutError:
                pass

    async def attention(self, g):
        state = await asyncio.to_thread(store.config, g)
        return state["failures"] + int(bool(state["error"]))
