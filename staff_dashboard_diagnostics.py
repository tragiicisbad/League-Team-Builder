"""Sanitized, on-demand diagnostics and administrator settings."""
import asyncio
import math
import os
import time
from uuid import uuid4

import discord

from discord_rank_roles import REQUIRED_RANK_ROLES
import queue_enforcement
from staff_dashboard import validate
from staff_dashboard_views import card, Denied, private
import staff_dashboard_storage as store


def indicator(value):
    return "🟢" if value else "🔴" if value is False else "⚪"


def workers(s):
    a = s.app
    tickets = a.native_tickets
    tasks = {
        "Ticket recovery & reminders": getattr(tickets, "recovery_task", None),
        "Completion": getattr(tickets, "completion_task", None),
        "Membership": getattr(a.membership_monitor, "task", None),
        "OP.GG": getattr(a.opgg_submission_service, "task", None),
        "Queue snapshots": a.queue_snapshot_task, "Panel": s.task,
    }
    if hasattr(s.bot, "community_stats"):
        tasks["Community Statistics"] = s.bot.community_stats.task
    if hasattr(s.bot, "suggestions"):
        tasks["Suggestions"] = s.bot.suggestions.task
    if hasattr(s.bot, "achievement_worker"):
        tasks["Achievements"] = s.bot.achievement_worker
    return {name: None if task is None else not task.done() for name, task in tasks.items()}


def probe(gid):
    start = time.monotonic()
    with store.connection() as db, db.transaction():
        db.execute("SET TRANSACTION READ ONLY")
        db.execute("SELECT 1")
        elapsed = (time.monotonic()-start)*1000
        result = db.execute("""SELECT name,has_table_privilege(to_regclass(name),'SELECT') readable
            FROM unnest(%s::text[]) AS name""", (["players", "matches", "pcl_staff_panel", "pcl_staff_actions",
            "pcl_return_reviews", "ticket_activity", "native_tickets", "opgg_submission_panels",
            "pcl_queue_limits"],)).fetchall()
        index = db.execute("SELECT to_regclass('pcl_staff_recent') IS NOT NULL ok").fetchone()["ok"]
        perms = db.execute("""SELECT has_table_privilege('pcl_staff_panel','UPDATE')
            AND has_table_privilege('pcl_staff_panel','INSERT')
            AND has_table_privilege('pcl_staff_actions','INSERT')
            AND has_table_privilege('pcl_staff_actions','UPDATE') ok""").fetchone()["ok"]
        cfg = db.execute("SELECT * FROM pcl_staff_panel WHERE guild=%s", (gid,)).fetchone()
    missing = [row["name"] for row in result if not row["readable"]]
    return (f"🟢 Read {elapsed:.0f} ms including connection · {indicator(index)} recent index · "
            f"{indicator(perms)} panel writes\n" + ("🟡 Missing or unreadable " + ", ".join(missing)
            if missing else "🟢 Required tables readable")), cfg


async def diagnose(s, g):
    a, bot = s.app, s.bot
    now = int(time.time())
    latency = f"{round(bot.latency*1000)} ms" if math.isfinite(bot.latency) else "unavailable"
    e = card("⚙️ PCL system diagnostics", f"Checked <t:{now}:R> · ⚪ disabled or unavailable")
    e.add_field(name="Discord", inline=False, value=(
        f"{indicator(not bot.is_closed())} Client open · {indicator(bot.is_ready())} Ready · Gateway {latency}\n"
        f"{indicator(bool(g.me))} Member · {indicator(bot.intents.members)} Members intent · "
        f"{indicator(bot.intents.message_content)} Message content\n"
        f"{indicator(s.view in bot.persistent_views)} Panel registered · {len(bot.persistent_views)} persistent views"))
    e.add_field(name="Shared panel delivery · this process", value=s.health.summary(), inline=False)
    names = [a.VERIFIED_ROLE_NAME, *REQUIRED_RANK_ROLES]
    blocked = []
    for name in names:
        role = discord.utils.get(g.roles, name=name)
        if not role or not g.me.guild_permissions.manage_roles or not g.me.top_role > role:
            blocked.append(name)
    e.add_field(name="Role hierarchy", inline=False, value="🟡 Check " + ", ".join(blocked)
                if blocked else "🟢 Rank and Verified roles below bot")
    cfg = None
    try:
        result, cfg = await asyncio.to_thread(probe, g.id)
    except Exception:
        result = f"🔴 Check PostgreSQL connectivity and schema · Ref {uuid4().hex[:10]}"
    e.add_field(name="PostgreSQL", value=result, inline=False)
    info = "⚪ Unconfigured or unavailable"
    if cfg and cfg["channel"]:
        try:
            channel = validate(a, g, await g.fetch_channel(cfg["channel"]))
            managed = await s.owned(channel, cfg["message"])
            info = f"🟢 Private · Enabled {cfg['enabled']} · Managed post {bool(managed)}"
        except Exception:
            info = "🔴 Inspect private overrides, managed post and bot permissions"
        info += f"\nLast refresh {cfg['refreshed'] or '—'} · {cfg['failure'] or 'No recorded failure'}"
    e.add_field(name="Destination", value=info, inline=False)
    if a.native_tickets:
        config = a.native_tickets.config
        channels = []
        for key in ("panel_id", "category_id", "archive_id"):
            dest = g.get_channel(getattr(config, key))
            channels.append(f"{indicator(bool(dest and dest.permissions_for(g.me).view_channel))} {key[:-3]}")
        e.add_field(name="Native ticket visibility", value=" · ".join(channels), inline=False)
    e.add_field(name="Task liveness · delivery untested", inline=False,
                value="\n".join(f"{indicator(v)} {k}" for k,v in workers(s).items()))
    riot = ("🟡 Check configuration" if not os.getenv("RIOT_API_KEY") or not os.getenv("RIOT_PROVIDER_ID")
            else "Configured · untested") if a.riot.enabled() else "⚪ disabled"
    e.add_field(name="Environment", inline=False, value=(
        f"Riot · {riot}\nEnforcement · {'enabled' if queue_enforcement.policy().enabled else '⚪ disabled'}"
        "\nWebsite and Railway · ⚪ no independent probe"))
    return e


async def health(p, i):
    p.embed = await diagnose(p.service, p.guild)
    await p.show(i)


def options(interval, offset, threshold):
    try:
        seconds, zone, limit = map(int, (interval, offset, threshold))
        if not (30 <= seconds <= 3600 and -12 <= zone <= 14 and 1 <= limit <= 10):
            raise ValueError
    except ValueError:
        raise Denied("Use 30–3600 seconds, UTC −12 to +14, and 1–10 warning categories.") from None
    return {"interval": seconds, "offset": zone, "threshold": limit}


async def settings(p, i):
    member = await p.guard(i)
    service, guild = p.service, p.guild
    cfg = await asyncio.to_thread(store.config, guild.id)
    prefs = {"interval": 60, "offset": 0, "threshold": 4, "activity": True,
             "notifications": True, "achievements": True, **cfg["preferences"]}
    p.embed.description = (f"Discord managed · <#{cfg['channel']}> · v{cfg['revision']} · Enabled {cfg['enabled']}\n"
        f"Interval {prefs['interval']}s · UTC{prefs['offset']:+} · Alert at {prefs['threshold']} categories\n"
        f"Attention summary {prefs['notifications']} · Team totals {prefs['activity']}\n"
        "Environment managed · membership server, ticket destinations, Riot, enforcement\n"
        "Application policy · staff permissions, verification, queue and season rules")
    extension = getattr(service.bot, "staff_dashboard_achievements", None)
    native = getattr(service.app, "achievement_admin", None)
    if prefs["achievements"] and (callable(extension) or native):
        async def achievement(j):
            await service.authorize(guild, p.actor, True, j)
            current = await asyncio.to_thread(store.config, guild.id)
            if not current["preferences"].get("achievements", True):
                raise Denied("Achievement navigation is disabled.")
            if callable(extension):
                return await extension(j, guild)
            if not await native.allowed(guild, p.actor):
                raise Denied("Achievement administrator access required.")
            baseline, version, healthy, error, channel_id, jobs, players, failed, pending = (
                await asyncio.to_thread(native.recovery.status))
            info = card("Achievement administration", f"Catalog v{native.VERSION} · Stored v{version} · "
                f"Baseline {baseline}\nProfiles {players} · Jobs {jobs} · Last projection {healthy or '—'}\n"
                f"Notifications {pending} pending · {failed} failed or uncertain\n"
                f"Announcements {'configured' if channel_id else 'off'} · Error {bool(error)}\n"
                "Use !achievementadmin for guarded backfill, repairs and notification settings.")
            await private(j, embed=info)
        if member.guild_permissions.administrator:
            p.button("Achievements", achievement, 0)
    else:
        p.embed.add_field(name="Achievements", value="⚪ Hidden or unavailable")

    async def save(j, changes):
        merged = prefs | changes
        await p.confirm(j, "settings", "\n".join(f"{k} → {v}" for k,v in changes.items()),
            lambda k: service.publish(guild, preferences=merged, expected=cfg["revision"], actor=p.actor),
            guild.id, prefs)

    async def channel(j):
        actor = await service.authorize(guild, p.actor, True, j)
        await service.wizard(guild, actor, cfg)
        await private(j, "Check your direct messages for the destination preview.")

    if member.guild_permissions.administrator:
        p.admin = True
        titles = getattr(service.bot, "staff_dashboard_seasonal_titles", None)
        if callable(getattr(titles, "read", None)):
            async def title_status(j):
                boards = await titles.read(guild, save=False)
                await p.guard(j)
                await private(j, embed=titles.diagnostics(boards[0]))

            if prefs.get("titles", True):
                p.button("Seasonal titles", title_status, 0)
            visible = prefs.get("titles", True)
            p.button("Hide titles" if visible else "Show titles", lambda j: save(j, {"titles": not visible}), 2)
        p.form("Refresh & alerts", [("Seconds", str(prefs["interval"])), ("UTC offset hours", str(prefs["offset"])),
               ("Warning categories", str(prefs["threshold"]))], lambda j,*values: save(j, options(*values)), 1)
        for name in ("notifications", "activity", "achievements"):
            p.button(("Hide " if prefs[name] else "Show ") + name,
                     lambda j, key=name: save(j, {key: not prefs[key]}), 2)
        if "Command Directory" in service.routes:
            p.button("Command Directory", lambda j: service.open(j, guild, "Command Directory"), 0)
        p.button("Change channel", channel, 1)
        p.button("Disable", lambda j: p.confirm(j, "disable", "Redact this dashboard and stop refresh?",
            lambda k: service.publish(guild, disable=True, expected=cfg["revision"], actor=p.actor),
            guild.id, cfg["enabled"]), 1, danger=True)
    await p.show(i)


def install(service):
    service.diagnose = lambda guild: diagnose(service, guild)
    service.routes.update({"Health": health, "Diagnostics": health, "Settings": settings})
