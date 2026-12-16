"""Private Season Management pages inside the staff dashboard."""

import asyncio
import logging
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import discord
import psycopg
from discord.ext import commands

import command_catalog as catalog
import database
import pcl_ui
import rating_sync_recovery
import season_delivery as delivery
import season_management as store
import staff_dashboard_storage as staff
import wrapped_discord
from history_recovery_discord import authorized
from pcl_ratings import ROLES
from seasonal_title_discord import board_embed, holder, members
from seasonal_title_storage import Changed
from seasonal_titles import TITLES
from staff_dashboard_views import Denied, Page, card

CENTER = "Season Management"
STEPS = (
    "Identity",
    "Readiness",
    "Titles",
    "Wrapped",
    "Policy",
    "Ratings",
    "Successor",
    "Ceremony",
    "Summary",
)
FILTERS = {
    "all": "All players",
    "up": "Increasing",
    "down": "Decreasing",
    "same": "Unchanged",
    "missing": "Missing baseline",
}


def runtime(app, *, executing=False):
    if not app.queue_snapshot_restored:
        return ["Queue recovery incomplete • wait for startup"]
    issues = store.queue_issues(app.queue_snapshot())
    if app.ready_check and app.active_queue_type != "mayram" and not any("Ready check" in x for x in issues):
        issues.append("Ready check • wait for completion")
    if app.captain_draft:
        issues.append("Captains Draft • finish or cancel the draft")
    if not executing and (
        app.result_lock.locked()
        or app.team_generation_lock.locked()
        or app.queue_creation_lock.locked()
        or getattr(app.bot, "season_transition", False)
    ):
        issues.append("Result, signup or transition in progress • refresh when idle")
    return issues


async def require(p, i):
    if i.guild_id != p.guild.id or i.user.id != p.actor or not await authorized(p.guild, p.actor):
        raise Denied("Server owner, Administrator or Admin role required.")


def destination(guild, cid):
    channel = guild.get_channel(cid) if cid else None
    if not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id:
        return False
    perms = channel.permissions_for(guild.me)
    return perms.view_channel and perms.send_messages and perms.read_message_history


def warnings(data, plan, guild):
    result = []
    for area, key, label, action in (
        ("Tickets", "open", "open tickets", "Tickets"),
        ("Accounts", "pending", "pending profiles", "Review OP.GG"),
        ("Returns", "pending", "return reviews", "Returning players"),
        ("Moderation", "reviews", "queue reviews", "Queue penalties"),
    ):
        row = data.get(area)
        if row is None:
            result.append(f"⚪ Check {action} • count unavailable")
        elif row[key]:
            result.append(f"🟡 {row[key]} {label} • review {action}")
    if plan.get("failed"):
        result.append(f"🟡 {plan['failed']} failed sync steps • retry in Archives")
    if plan["gaps"]:
        result.append(f"🟡 {plan['gaps']} games without identity data • check History")
    if plan["claimed"] < 10:
        result.append(f"🟡 {10 - plan['claimed']} unclaimed categories • review Titles")
    if not plan["board"]["complete"]:
        result.append("🟡 Partial streak coverage • streak awards unavailable this season")
    if not plan["destination"]:
        result.append("🟡 No Wrapped channel • configure before manual release")
    if not plan["cfg"].get("start"):
        result.append("🟡 Start unknown • enter only if documented")
    if not guild.me.guild_permissions.manage_roles:
        result.append("🟡 Rank sync • check Manage Roles and hierarchy")
    return result


def rating_lines(rows, mode, uid):
    def matches(r):
        if uid:
            return r["uid"] == uid
        if mode == "missing":
            return r["missing"]
        if mode == "all" or not r["after"]:
            return mode == "all"
        d = r["after"][0] - r["before"][0]
        return mode == ("up" if d > 0 else "down" if d < 0 else "same")

    for r in rows:
        if matches(r):
            before, after = r["before"], r["after"] or [None] * 6
            cells = [
                f"{name} {old:,} → " + (f"{new:,}" if new is not None else "—")
                for name, old, new in zip(["Overall", *ROLES], before, after)
            ]
            yield (
                f"<@{r['uid']}> • {cells[0]}"
                + (" • No baseline" if r["missing"] else "")
                + "\n"
                + " · ".join(cells[1:])
            )


def paginate(p, lines, offset, go, size=8):
    if offset:
        p.button("Previous", lambda j: go(j, max(0, offset - size)), 3)
    if offset + size < len(lines):
        p.button("More", lambda j: go(j, offset + size), 3)
    return "\n".join(lines[offset : offset + size]) or "No matching records."


def schedule(cfg):
    return f"**{cfg['name']}** • #{cfg.get('number', '—')}\n{store.countdown(cfg)}"


def recap(plan):
    return (
        f"{plan['wrapped']} eligible • {len(plan['rows']) - plan['wrapped']} below threshold or excluded\n"
        f"{store.MIN_GAMES} standard games minimum • private • manual release only\n"
        f"Official records available • {plan['starts']} starts • {plan['observed']} observed players\n"
        + (
            "Prospective tracking active"
            if plan["tracking"]
            else "No complete rating trajectory • tracking begins next season"
        )
        + "\nFinal ranks freeze at rollover for eligible leaderboard members. No game durations.\n"
        + (f"<#{plan['destination']}>" if plan["destination"] else "Announcement destination unset")
    )


def summary(plan):
    c = plan["cfg"]
    return (
        f"{schedule(c)}\n→ **{c['next_name']}** • #{c['next_number']} • three calendar months\n"
        f"{len(plan['rows'])} player records • {plan['matches']} games • {plan['claimed']} titles\n"
        f"Wrapped • {plan['wrapped']} eligible • manual release\n"
        f"Reset • {store.POLICIES[c['policy']]}\n{store.aggregate(plan['rows'])}\n"
        f"Ceremony • {store.CEREMONIES[c['ceremony']]}\nStart and end announcements • <#{c['channel']}>\n"
        "Finalizes awards and archives records, clears competitive counters and immediately starts competition. "
        "Mayrams unchanged. No automatic undo."
    )


def commit_or_check(sid, **kwargs):
    """Run on the rollover thread. Never repeat a possibly committed write."""
    try:
        return database.full_season_rollover(**kwargs)
    except psycopg.Error as exc:
        try:
            status = store.transition_status(kwargs["gid"], sid)
        except psycopg.Error as lookup:
            logging.warning("Rollover receipt lookup failed season=%s sqlstate=%s", sid, lookup.sqlstate)
            status = "unknown"
        code = exc.sqlstate or "connection"
        phase = getattr(exc, "rollover_step", "connection or commit")
        logging.error(
            "Rollover season=%s step=%s sqlstate=%s error=%s table=%s column=%s constraint=%s state=%s",
            sid, phase, code, type(exc).__name__, exc.diag.table_name, exc.diag.column_name,
            exc.diag.constraint_name, status,
        )
        if status == "committed":
            return sid
        prefix = f"Rollover • {phase} ({code}). "
        if status != "active":
            raise Denied(prefix + "Outcome unknown. Do not retry. Check Health and Season Management → Archives.") from None
        advice = {
            "42703": "Check archive column migrations before retrying.",
            "42P01": "Check database setup for missing tables or sequences.",
            "42501": "Check database write and sequence permissions.",
            "55P03": "Wait for other writes to finish, then reopen Readiness.",
            "40P01": "Wait for competing transactions to finish, then reopen Readiness.",
            "40001": "Reopen Readiness and review the latest state.",
        }.get(code, "Check database health and the rollover log before retrying.")
        raise Denied(prefix + "Season still active. No receipt found. " + advice) from None


async def execute(p, i, plan, phrase, expiry):
    await require(p, i)
    app = p.app
    if time.monotonic() >= expiry or phrase != f"ROLLOVER SEASON {plan['cfg']['number']}":
        raise Denied("Confirmation expired or incorrect. Reopen the summary.")
    if runtime(app):
        raise Changed()
    try:
        channel = await p.guild.fetch_channel(plan["cfg"]["channel"])
    except discord.HTTPException as exc:
        raise Changed("Check announcement destination") from exc
    if not isinstance(channel, discord.TextChannel) or channel.guild.id != p.guild.id:
        raise Changed()
    perms = channel.permissions_for(p.guild.me)
    if not (perms.view_channel and perms.send_messages and perms.read_message_history):
        raise Changed()
    async with app.result_lock, app.team_generation_lock, app.queue_creation_lock:
        await require(p, i)
        if (
            time.monotonic() >= expiry
            or runtime(app, executing=True)
            or not destination(p.guild, plan["cfg"]["channel"])
        ):
            raise Changed()
        app.bot.season_transition = True
        try:
            task = asyncio.create_task(
                asyncio.to_thread(
                    commit_or_check,
                    plan["board"]["id"],
                    gid=p.guild.id,
                    members=members(p.guild),
                    token=plan["token"],
                    actor=p.actor,
                )
            )
            try:
                sid = await asyncio.shield(task)
            except asyncio.CancelledError:
                # A thread may still commit. Keep queue/result guards until the transaction settles.
                await task
                app.last_result_rollback = None
                raise
            app.last_result_rollback = None
        finally:
            app.bot.season_transition = False
    p.service.season_wake.set()
    p.service.wake.set()
    return sid


class Confirm(discord.ui.Modal):
    def __init__(self, p, plan, expiry, done):
        super().__init__(title="Confirm season rollover", timeout=180)
        self.page, self.plan, self.expiry, self.done = p, plan, expiry, done
        self.phrase = discord.ui.TextInput(
            label=f"Type ROLLOVER SEASON {plan['cfg']['number']}", max_length=50
        )
        self.add_item(self.phrase)

    async def on_submit(self, i):
        async def submit(j):
            try:
                sid = await execute(self.page, j, self.plan, self.phrase.value, self.expiry)
            except Changed:
                return await self.done(j, "Readiness", note="State changed. Review the refreshed checks.")
            await self.done(j, "Archives", note=f"Committed • {sid}. Follow-up work queued.")

        await self.page.run(i, submit)


def parse_date(raw):
    return int(datetime.strptime(raw, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()) if raw else None


async def show(
    root, i, screen="Center", *, draft=None, offset=0, mode="all", uid=None, index=0, note="", guided=False
):
    service, guild = root.service, root.guild
    p = Page(service, guild, root.actor, CENTER, setup=root.setup, parent=root.parent)
    admin = await authorized(guild, p.actor)

    def go(j, name="Center", **kw):
        return show(root, j, name, **kw)

    p.refresh = lambda j: go(j, screen, index=index, guided=guided)
    if root.setup and screen == "Center":
        p.button("Refresh", p.refresh, 2)
    if screen != "Center":
        p.button("Center", lambda j: go(j), 2)
        if root.setup and screen == "Archives":
            p.button("Refresh", p.refresh, 2)
    if screen in ("Center", "Summary", "Readiness"):
        p.button("Archives", lambda j: go(j, "Archives"), 0)
    if screen == "Rating Sync":
        await require(p, i)
        return await rating_sync_recovery.panel(p, i, go, require, offset, guided, note)
    if screen == "Archives":
        return await archives(p, i, go, index, offset, admin, note)
    if screen in ("Identity", "Policy", "Successor", "Ceremony", "Summary", "Ratings"):
        await require(p, i)
    try:
        scope = members(guild)
        plan = await asyncio.to_thread(store.preview, guild.id, scope, (draft or {}).get("policy"))
    except (Changed, psycopg.Error, TypeError, IndexError, ValueError) as exc:
        logging.warning("Season readiness unavailable (%s)", type(exc).__name__)
        p.embed = card(
            "Season Management",
            "🔴 Unable to verify membership, active season or archive access. "
            "Check Verified, member loading and database health before rollover.",
        )
        p.button("Retry", p.refresh, 0)
        return await p.show(i)
    board = plan["board"]
    saved = plan["cfg"]
    cfg = {"name": board["name"], "policy": "standard", "ceremony": "manual", **saved}
    if draft:
        if draft.get("_revision") != (board["id"], plan["revision"]):
            raise Denied("Settings changed. Reopen Season Management.")
        cfg.update(draft)
    cfg["_revision"] = (board["id"], plan["revision"])
    blocks = list(dict.fromkeys(plan["blocks"] + runtime(p.app)))
    if not destination(guild, saved.get("channel")):
        blocks.append("Select an accessible announcement channel with send and history permissions")
    alerts = []
    if screen in ("Center", "Readiness", "Summary"):
        try:
            data = await asyncio.to_thread(staff.summary, guild.id, 0, scope)
        except psycopg.Error:
            data = {}
            blocks.append("Database unavailable • check Health before proceeding")
        alerts = warnings(data, plan, guild)
    status = f"{len(blocks)} blockers • {len(alerts)} warnings" if blocks or alerts else "🟢 Ready"
    prefix = f"{STEPS.index(screen) + 1}/10 • " if guided and screen in STEPS else ""
    p.embed = card("PCL | " + prefix + (CENTER if screen == "Center" else screen))
    if guided and screen in STEPS[:-1]:
        following = STEPS[STEPS.index(screen) + 1]
        if (
            screen not in ("Identity", "Successor", "Policy", "Ceremony")
            and not (screen == "Readiness" and blocks)
            and not (screen == "Ratings" and plan["policy"] != saved.get("policy"))
        ):
            p.button("Next • " + following, lambda j: go(j, following, guided=True), 2)

    def edit(j, **changes):
        return go(j, screen, draft={**cfg, **changes}, guided=guided)

    async def save(j):
        await require(p, j)
        if not destination(guild, cfg.get("channel")):
            raise Denied("Choose a text channel the bot can view, post to and read.")
        try:
            await asyncio.to_thread(
                store.configure,
                guild.id,
                board["id"],
                plan["revision"],
                {k: v for k, v in cfg.items() if not k.startswith("_")},
                p.actor,
            )
        except Changed as exc:
            raise Denied(str(exc))
        service.wake.set()
        await go(j, following if guided else "Center", guided=guided, note="Settings saved.")

    def channel_picker():
        select = discord.ui.ChannelSelect(
            channel_types=[discord.ChannelType.text], placeholder="Announcement destination", row=1
        )
        select.callback = lambda j: p.run(j, lambda event: edit(event, channel=int(j.data["values"][0])))
        p.add_item(select)

    if screen == "Center":
        p.embed.description = (
            schedule(cfg) + f"\n{board['registered']} registered • {len(board['eligible'])} eligible • "
            f"{board['participants']} active • {plan['matches']} games"
        )
        for name, details, label in [
            ("Readiness", status, "Review"),
            ("Titles", f"{plan['claimed']}/10 claimed", "Preview"),
            ("Wrapped", f"{plan['wrapped']} eligible • manual release", "Manage"),
        ]:
            p.section(f"**{name}**\n{details}", label, lambda j, name=name: go(j, name))
        if "Season activity" in service.routes:
            p.button("Season activity", lambda j: service.open(j, guild, "Season activity"), 1)
        if admin:
            p.section(
                f"**Rating reset**\n{store.POLICIES[cfg['policy']]}", "Configure", lambda j: go(j, "Policy")
            )
            p.button("Season setup", lambda j: go(j, "Identity"), 0)
            p.button("Guided rollover", lambda j: go(j, "Identity", guided=True), 0)
            p.button("Ceremony", lambda j: go(j, "Ceremony"), 0)
    elif screen == "Readiness":
        p.embed.description = "\n".join(
            [
                status,
                *("🔴 " + b for b in blocks),
                *alerts,
                "🟢 Membership and official records loaded • archive and result locks checked again at confirmation",
            ]
        )
        if admin:
            if plan.get("pending_ratings"):
                p.button("Resolve Rating Sync", lambda j: go(j, "Rating Sync", guided=guided), 1)
            p.button("Setup", lambda j: go(j, "Identity"), 1)
        if guided and blocks:
            p.button("Review again", lambda j: go(j, "Identity", guided=True), 2)
        if not root.setup:
            routes = [
                "Queue",
                "Matches",
                "Tickets",
                "Review OP.GG",
                "Returning players",
                "Queue penalties",
                "History",
                "Voice Management",
                "Health",
            ]
            p.select(
                "Resolve an issue",
                {k: k for k in routes if k in service.routes},
                lambda j, k: service.open(j, guild, k),
                0,
            )
        p.button("Check again", p.refresh, 1)
    elif screen == "Identity":
        p.embed.description = (
            schedule(cfg) + "\nUTC dates • leave unknown start blank. Saving never ends a season."
        )

        def date(key):
            return datetime.fromtimestamp(cfg[key], timezone.utc).date().isoformat() if cfg.get(key) else ""

        async def identity(j, name, num, start, end):
            if not num.isdecimal() or len(num) > 8:
                raise Denied("Enter a positive season number.")
            try:
                dates = {
                    key: cfg.get(key) if raw == date(key) else parse_date(raw)
                    for key, raw in (("start", start), ("end", end))
                }
            except ValueError:
                raise Denied("Use YYYY-MM-DD in UTC.")
            n = int(num)
            if n != cfg.get("number"):
                dates.update(next_number=n + 1, next_name=f"Season {n + 1}")
            await edit(j, name=name, number=n, **dates)

        p.form(
            "Season details",
            [
                ("Name", cfg["name"]),
                ("Number", str(cfg.get("number", ""))),
                ("Start YYYY-MM-DD?", date("start")),
                ("Scheduled end YYYY-MM-DD", date("end")),
            ],
            identity,
            0,
        )
        channel_picker()
    elif screen == "Successor":
        p.embed.description = (
            f"**{cfg['next_name']}** • #{cfg['next_number']}\nThree calendar months from actual activation. "
            f"If activated now, ends <t:{int(store.deadline(datetime.now(timezone.utc)).timestamp())}:F>."
        )

        async def successor(j, name, n):
            if not n.isdecimal() or len(n) > 8 or int(n) <= cfg["number"]:
                raise Denied("Choose a higher season number.")
            await edit(j, next_name=name, next_number=int(n))

        p.form("Next season", [("Name", cfg["next_name"]), ("Number", str(cfg["next_number"]))], successor, 0)
    elif screen in ("Policy", "Ratings"):
        missing = sum(r["missing"] for r in plan["rows"])
        p.embed.description = (
            f"**{store.POLICIES[plan['policy']]}** • {missing} missing baselines\n"
            + store.aggregate(plan["rows"])
        )
        if screen == "Policy":
            p.select("Preview a reset", store.POLICIES, lambda j, v: edit(j, policy=v), 0)
            p.button(
                "Inspect players", lambda j: go(j, "Ratings", draft=cfg, guided=guided, mode="inspect"), 1
            )
            if any(not r["after"] for r in plan["rows"]):
                p.embed.description += "\n🔴 Incomplete projection • choose another policy."
        else:

            def ratings(j, start=0, kind=mode, player=uid):
                return go(j, "Ratings", draft=cfg, offset=start, mode=kind, uid=player, guided=guided)

            lines = list(rating_lines(plan["rows"], "all" if mode == "inspect" else mode, uid))
            p.embed.description += "\n\n" + paginate(p, lines, offset, ratings, 5)
            p.select("Filter projections", FILTERS, lambda j, k: ratings(j, 0, k, None), 0)
            p.member(lambda j, u: ratings(j, 0, mode, u), 1)
            p.button("Reset options", lambda j: go(j, "Policy", draft=cfg, guided=guided), 2)
    elif screen == "Titles":
        p.embed.description = "\n".join(
            f"**{title}** • {holder(board['awards'][key])}\n-# {rule}"
            for key, (title, rule, _) in TITLES.items()
        )
        p.button("Final standings preview", lambda j: go(j, "Leaderboard", guided=guided), 0)
    elif screen == "Leaderboard":
        p.button("Return to titles", lambda j: go(j, "Titles", guided=guided), 2)
        rows = sorted(
            (
                r
                for r in plan["rows"]
                if r["uid"] in board["eligible"] and (r["wins"] or 0) + (r["losses"] or 0) >= store.MIN_GAMES
            ),
            key=lambda r: (-r["before"][0], r["uid"]),
        )
        ranks = {r["before"][0]: n for n, r in reversed(list(enumerate(rows, 1)))}
        p.embed.description = "Five games minimum • ties share placement\n" + paginate(
            p,
            [
                f"#{ranks[r['before'][0]]} <@{r['uid']}> • {r['before'][0]:,} • {r['wins']}W / {r['losses']}L"
                for r in rows
            ],
            offset,
            lambda j, n: go(j, screen, offset=n, guided=guided),
        )
    elif screen == "Wrapped":
        p.embed.description = recap(plan)
        if (await p.guard(i)).guild_permissions.administrator:
            p.button("Demo and release", lambda j: service.routes["PCL Wrapped"](p, j), 0)

            async def demo(j):
                await j.edit_original_response(
                    view=wrapped_discord.Story(j, wrapped_discord.sample(), [], 0, demo=True)
                )

            p.button("Synthetic preview", demo, 0)
    elif screen == "Ceremony":
        p.embed = board_embed(board, True)
        p.embed.title = "Private ceremony preview • " + store.CEREMONIES[cfg["ceremony"]]
        p.select("Publication policy", store.CEREMONIES, lambda j, v: edit(j, ceremony=v), 0)
        channel_picker()
        p.button("Preview announcements", lambda j: go(j, "Announcements", draft=cfg, guided=guided), 2)
    elif screen == "Announcements":
        nxt = dict(
            name=cfg.get("next_name", "Next season"),
            end=int(store.deadline(datetime.now(timezone.utc)).timestamp()),
        )
        detail = dict(
            ending=cfg,
            beginning=nxt,
            participants=board["participants"],
            matches=plan["matches"],
            titles=plan["claimed"],
            holders=len({v["uid"] for v in board["awards"].values() if v["uid"]}),
        )
        p.button("Return to ceremony", lambda j: go(j, "Ceremony", draft=cfg, guided=guided), 2)
        p.embed.description = "Preview assuming activation now"
        for step in ("end", "start"):
            msg = delivery.announcement(detail, step)
            p.embed.add_field(name=msg.title, value=msg.description)
    elif screen == "Summary":
        if blocks:
            return await go(i, "Readiness", guided=True, note="Resolve blockers first.")
        p.embed.description = summary(plan) + "\n" + "\n".join(alerts)
        expiry = time.monotonic() + 180

        async def confirm(j):
            await j.response.send_modal(Confirm(p, plan, expiry, go))

        p.button("10 • Type confirmation", confirm, 0, immediate=True, danger=True)
    if screen in ("Identity", "Successor", "Policy", "Ceremony"):
        if screen in ("Identity", "Ceremony"):
            p.embed.description += "\nDestination • " + (
                f"<#{cfg['channel']}>" if cfg.get("channel") else "Choose below"
            )
        if store.valid(cfg) and (screen != "Policy" or not any(not r["after"] for r in plan["rows"])):
            p.button("Save and continue" if guided else "Save settings", save, 2)
    if note:
        p.embed.description = note + "\n" + (p.embed.description or "")
    await p.show(i)


async def archives(p, i, go, index, offset, admin, note):
    result = await asyncio.to_thread(store.archive, p.guild.id, index)
    p.embed = card("PCL | Season archives", note)
    if not result:
        p.embed.description = note or "No completed seasons found. No archived receipt to display."
        return await p.show(i)
    season, count, board, receipt, steps, places, games, status = result

    def browse(j, n=index, start=0):
        return go(j, "Archives", index=n, offset=start)

    if index:
        p.button("Newer", lambda j: browse(j, index - 1), 0)
    if index + 1 < count:
        p.button("Older", lambda j: browse(j, index + 1), 0)
    ceremony = "Published" if status and status[1] else "Unpublished"
    lines = [
        note,
        f"**{season.name}** • {season.stamp} • {games} games",
        f"{season.placed} ranked • {season.eligible} eligible for Wrapped • Wrapped {'released' if season.active else 'private'}",
        f"Ceremony • {ceremony}",
    ]
    if receipt:
        actor, completed, detail, successor = receipt
        cfg = detail["ending"]
        lines.append(
            (f"<t:{cfg['start']}:D> → " if cfg.get("start") else "Unknown start → ")
            + f"<t:{int(completed.timestamp())}:f> • {store.POLICIES[cfg['policy']]}"
        )
        if admin:
            lines.extend(
                [
                    f"**Receipt** • <@{actor}> • {season.sid} → {successor}",
                    f"{detail['beginning']['name']} • {detail['players']} archived • {detail['wrapped']} Wrapped eligible",
                    f"{detail['participants']} competitors • {detail['titles']} titles • {store.CEREMONIES[cfg['ceremony']]}",
                ]
            )
            lines.append(" · ".join(f"{step} {state} {error or ''}" for step, state, error, _ in steps))

            async def retry(j, step):
                await require(p, j)
                await delivery.process(p.service, p.guild, season.sid, step)
                await browse(j)

            p.select(
                "Retry a failed step", {k: f"Repair {k}" for k, v, _, _ in steps if v == "failed"}, retry, 1
            )
    if not board or not board["awards"]:
        lines.append("No verified awards recorded for this archive.")
    if board and board["awards"]:
        lines.extend(f"{title} • {holder(board['awards'][key])}" for key, (title, _, _) in TITLES.items())
        if admin and status and status[2].get("ceremony", "manual") == "manual" and status[2].get("channel"):

            async def review(j):
                await require(p, j)
                page = Page(p.service, p.guild, p.actor, CENTER, setup=p.setup)
                page.embed = board_embed(board, True)
                cid = status[0] or status[2]["channel"]

                async def publish(event):
                    await require(page, event)
                    from seasonal_title_admin import publish as send

                    ctx = SimpleNamespace(
                        guild=p.guild,
                        bot=p.service.bot,
                        channel=await p.guild.fetch_channel(cid),
                        author=event.user,
                    )
                    await send(ctx, board)
                    await browse(event)

                page.button(
                    f"Publish in {getattr(p.guild.get_channel(cid), 'name', 'configured channel')}"[:80],
                    publish,
                    0,
                )
                page.button("Cancel", lambda event: browse(event), 0)
                await page.show(j)

            p.button("Review ceremony", review, 0)
    lines.append("**Final standings**")
    lines.append(
        paginate(
            p,
            [f"#{rank} <@{uid}> • {rating:,}" for rank, uid, rating in places],
            offset,
            lambda j, n: browse(j, index, n),
        )
    )
    p.embed.description = "\n".join(filter(None, lines))
    await p.show(i)


def register(bot, app):
    service = bot.staff_dashboard
    service.routes[CENTER] = show
    service.season_wake = asyncio.Event()

    async def ready():
        task = getattr(service, "season_worker", None)
        if task is None or task.done():
            service.season_worker = asyncio.create_task(delivery.worker(service))

    bot.add_listener(ready, "on_ready")

    @bot.command(
        extras={
            "directory": catalog.Reference("Seasonal Titles", catalog.PLAYER, "View the season countdown.")
        }
    )
    @commands.guild_only()
    async def season(ctx):
        if ctx.guild.id == database.membership_guild_id():
            name, settings = await asyncio.to_thread(store.public)
            await ctx.send(
                **pcl_ui.card(card("PCL | " + name, store.countdown(settings)), allowed_mentions=pcl_ui.NONE)
            )

    def install(name, screen, description, guided=False):
        ref = catalog.Reference(
            "Season Management",
            catalog.PRIVATE if guided else catalog.NAMED_ADMIN,
            description,
            impact="Admin role or Administrator • typed rollover" if guided else "",
        )

        @bot.command(name=name, extras={"directory": ref})
        @commands.guild_only()
        async def launch(ctx):
            if not await authorized(ctx.guild, ctx.author.id):
                return
            p = Page(service, ctx.guild, ctx.author.id, CENTER, setup=True)
            view = discord.ui.LayoutView(timeout=120)
            button = discord.ui.Button(label="Open privately")

            async def click(i):
                await i.response.defer(ephemeral=True, thinking=True)
                if (
                    view.is_finished()
                    or i.guild_id != ctx.guild.id
                    or i.user.id != p.actor
                    or not await authorized(ctx.guild, p.actor)
                ):
                    return await i.edit_original_response(content="Access denied or session expired.")
                await show(p, i, screen, guided=guided)

            button.callback = click
            view.add_item(
                discord.ui.Container(
                    discord.ui.Section("**PCL | Season Management**", accessory=button),
                    accent_colour=pcl_ui.TEAL,
                )
            )
            await ctx.send(view=view, delete_after=120, allowed_mentions=pcl_ui.NONE)

    install("seasonsetup", "Identity", "Configure season dates and announcements.")
    install("seasoncheck", "Readiness", "Review rollover readiness privately.")
    for name in ("seasonrollover", "season2ratings", "fullseasonreset"):
        install(name, "Identity", "Preview archival and the next season reset.", True)
