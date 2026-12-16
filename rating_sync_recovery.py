"""Admin-only recovery of a saved rating write. Never apply the ratings again."""

import asyncio
import json
import time
from dataclasses import dataclass

import discord

import rating_application as ratings
import return_state
from pcl_roles import VERIFIED_ROLE_NAME
from staff_dashboard_views import Denied, Page, card
from ticket_activity import record_event
from ticketing import Ticket, TicketError, TicketStore

CHANGED = "Operation changed or already resolved. Refresh Rating Sync."


@dataclass(frozen=True)
class Pending:
    guild: int
    uid: int
    key: str
    raw: str
    created: object
    name: str
    total: int
    lanes: tuple
    ticket: Ticket | None
    reason: str
    failed_at: object
    stale: bool
    blocked: str

    @property
    def payload(self):
        return json.loads(self.raw)


def load(conn, gid, offset=0, key=None):
    # Every confirmation targets a specific operation, never a list position.
    row = conn.execute(
        """
        SELECT s.discord_id,s.operation,s.payload,s.created_at,f.details,f.created_at,a.details
        FROM pending_rating_sync s
        LEFT JOIN ticket_activity f ON f.guild_id=s.guild_id AND f.event_key=s.operation||':failed'
        LEFT JOIN ticket_activity a ON a.guild_id=s.guild_id AND a.event_key=s.operation||':saved'
        WHERE s.guild_id=%s AND (%s::text IS NULL OR s.operation=%s)
        ORDER BY s.created_at,s.operation LIMIT 1 OFFSET %s FOR UPDATE OF s
    """,
        (gid, key, key, offset),
    ).fetchone()
    if not row:
        if key:
            raise Denied(CHANGED)
        return None
    uid, operation, raw, created, failure, failed_at, original = row
    payload = json.loads(raw)
    details = payload["details"]
    reason = (
        json.loads(failure).get("Failure")
        if failure
        else "No failure recorded • interrupted or unconfirmed"
    )
    if failure:
        reason += " • " + json.loads(failure).get(
            "Stage", "original stage not recorded"
        )
    blocked = ""
    saved = json.loads(original) if original else {}
    saved.pop("Audit request", None)
    if not saved or saved != details:
        blocked = (
            "Original save audit missing or inconsistent. Investigate before retry."
        )
    player = conn.execute(
        """SELECT name,rating,top_rating,jungle_rating,mid_rating,adc_rating,support_rating
        FROM players WHERE discord_id=%s FOR UPDATE""",
        (uid,),
    ).fetchone()
    if not player:
        blocked = "Registration missing. Restore the original player record first."
        player = ("Unknown", None)
    ticket = None
    tid = details["Ticket"]
    if tid != "None":
        data = conn.execute(
            f"""SELECT {TicketStore.columns} FROM native_tickets
            WHERE id=%s AND guild_id=%s AND owner_id=%s FOR UPDATE""",
            (int(tid), gid, uid),
        ).fetchone()
        if data:
            ticket = Ticket(*data)
        if not ticket or ticket.status not in ("open", "closed", "missing"):
            blocked = "Original ticket unavailable or transitioning. Check Tickets."
    stale = player[1] != payload["total"] or tuple(player[2:]) != tuple(
        payload["ratings"][k] for k in ratings.ROLES
    )
    if (
        not ticket
        and tid == "None"
        and conn.execute("SELECT to_regclass('native_tickets')").fetchone()[0]
        and conn.execute(
            """SELECT 1 FROM native_tickets WHERE guild_id=%s AND owner_id=%s
                AND status IN ('creating','open','closing') FOR UPDATE""",
            (gid, uid),
        ).fetchone()
    ):
        stale = True
    if not blocked and (not ticket or ticket.status == "open"):
        try:
            context = ratings.snapshot(
                conn, uid, ticket, editor=payload["source"] == "!edit"
            )
            stale |= ratings.fingerprint(context) != payload["expected"]
        except TicketError:
            stale = True
            blocked = "Ticket state changed. Finish departure processing in Tickets."
    return Pending(
        gid,
        uid,
        operation,
        raw,
        created,
        player[0],
        player[1],
        tuple(player[2:]),
        ticket,
        reason,
        failed_at,
        stale,
        blocked,
    )


def page_data(conn, gid, offset):
    count = conn.execute(
        "SELECT count(*) FROM pending_rating_sync WHERE guild_id=%s", (gid,)
    ).fetchone()[0]
    offset = min(offset, max(0, count - 1))
    return count, offset, load(conn, gid, offset)


async def lookup(guild, uid):
    try:
        member = await guild.fetch_member(uid)
    except discord.NotFound as exc:
        if exc.code == 10007:  # Only Unknown Member proves departure.
            return None
        raise
    if member.bot or member.id != uid or member.guild.id != guild.id:
        raise Denied("Check the target account and server.")
    return member


def plan(app, item, member):
    if item.blocked:
        return None, item.blocked
    if member is None:
        return (
            "Departed",
            "Discord confirmed departure. Archive the unfinished sync. No roles or verification.",
        )
    closed = item.ticket and item.ticket.status in ("closed", "missing")
    action = "Closed ticket" if closed else "Superseded" if item.stale else "Complete"
    expected = app.rank_role_name(app.rank_for_rating(item.total))
    required = [expected]
    verify = action == "Complete" and item.payload["verify"]
    if verify:
        required.append(VERIFIED_ROLE_NAME)
    changes = []
    for name in required:
        matches = [role for role in member.guild.roles if role.name == name]
        if len(matches) != 1:
            return (
                None,
                f"Expected one {name} role, found {len(matches)}. Check server roles.",
            )
        if matches[0] not in member.roles:
            changes.append(matches[0])
    changes.extend(
        role
        for role in member.roles
        if role.name in app.RANK_ROLE_NAMES and role.name != expected
    )
    if changes and any(not role.is_assignable() for role in changes):
        return None, "Check bot hierarchy and managed roles • " + ", ".join(
            r.name for r in changes
        )
    if changes and not member.guild.me.guild_permissions.manage_roles:
        return None, "Grant the bot Manage Roles before retrying."
    message = f"Current rank • {expected} • " + (
        "repair required" if changes else "already synchronized"
    )
    if action != "Complete":
        message += f"\n{action} • retire the old request after checking current rank. No verification or ticket changes."
    elif verify:
        message += "\nConfirm Verified and finish the saved approval. Normal ticket closure rules apply."
        if item.payload.get("override"):
            message += " Original manual OP.GG override applies."
    else:
        message += "\nFinish saved operation. Verification unchanged."
    return action, message


def synchronized(app, item, member, action):
    rank = app.rank_role_name(app.rank_for_rating(item.total))
    current = [r.name for r in member.roles if r.name in app.RANK_ROLE_NAMES]
    return current == [rank] and (
        action != "Complete"
        or not item.payload["verify"]
        or any(r.name == VERIFIED_ROLE_NAME for r in member.roles)
    )


def check(conn, item, action):
    if load(conn, item.guild, key=item.key) != item:
        raise Denied(CHANGED)
    if item.blocked:
        raise Denied(item.blocked)
    if action != "Departed":
        cycle = return_state.current(conn, item.guild, item.uid, lock=True)
        if (
            cycle
            and cycle.status != "approved"
            and (
                item.payload["verify"]
                or not item.ticket
                or cycle.ticket_id != item.ticket.id
                or cycle.status in ("away", "declined")
            )
        ):
            raise Denied("Resolve the return restriction in Returning Players first.")


def finish(conn, item, actor, action, service):
    check(conn, item, action)
    conn.execute(
        """INSERT INTO rating_sync_recovery
        (operation,guild_id,discord_id,actor,outcome,payload,original_at)
        VALUES (%s,%s,%s,%s,%s,%s,%s)""",
        (item.key, item.guild, item.uid, actor, action, item.raw, item.created),
    )
    if action == "Complete":
        service.finish(conn, item.ticket, actor, item.key, item.payload)
    elif action in ("Closed ticket", "Superseded", "Departed"):
        if (
            conn.execute(
                """DELETE FROM pending_rating_sync
            WHERE operation=%s AND guild_id=%s AND discord_id=%s AND payload=%s""",
                (item.key, item.guild, item.uid, item.raw),
            ).rowcount
            != 1
        ):
            raise Denied(CHANGED)
    else:
        raise Denied(CHANGED)
    record_event(
        conn,
        item.key + ":recovery",
        item.guild,
        "Season readiness • rating sync",
        {
            "Player": f"<@{item.uid}>",
            "Staff": f"<@{actor}>",
            "Outcome": action,
            "Operation": item.key,
            "Ticket": item.payload["details"]["Ticket"],
            "Ratings": "Unchanged",
            "Source": item.payload["source"],
        },
    )


async def resolve(p, i, item, expected, require):
    app, guild = p.app, p.guild
    if item.guild != guild.id:
        raise Denied(CHANGED)
    async with ratings.rating_guard(guild.id):
        await require(p, i)
        member = await lookup(guild, item.uid)
        action, message = plan(app, item, member)
        if not action or (action, message) != expected:
            raise Denied(CHANGED)
        service = ratings.RatingApplication(
            guild.id,
            item.uid,
            app.native_tickets,
            app.is_admin_member,
            app.sync_member_rank_role,
            app.assign_verified,
            None,
            editor=item.payload["source"] == "!edit",
        )
        if action == "Complete" and item.ticket:
            if not service.tickets:
                raise Denied(
                    "Restore the ticket service before completing this operation."
                )
            actor = await guild.fetch_member(p.actor)
            if not ratings.self_mgmt.allowed(
                guild, actor, item.uid, service.tickets.is_staff
            ):
                raise Denied("Ticket support access required for this approval.")
            await service.tickets.channel(
                guild, item.ticket.channel_id, discord.TextChannel
            )
        await asyncio.to_thread(ratings.transaction, check, item, action)
        if member:
            if not synchronized(
                app, item, member, "Rank"
            ) and not await app.sync_member_rank_role(member, item.total):
                raise Denied(
                    "Rank sync failed. Check Manage Roles and hierarchy. Operation retained."
                )
            member = await lookup(guild, item.uid)
            if not member or not synchronized(app, item, member, "Rank"):
                raise Denied(CHANGED)
            if action == "Complete" and item.payload["verify"]:
                await require(p, i)
                await asyncio.to_thread(ratings.transaction, check, item, action)
                await app.assign_verified(member, p.actor)
        member = await lookup(guild, item.uid)
        await require(p, i)
        final, _ = plan(app, item, member)
        if final != action or (member and not synchronized(app, item, member, action)):
            raise Denied("Role state unconfirmed. Check the member and refresh.")
        await asyncio.to_thread(
            ratings.transaction, finish, item, p.actor, action, service
        )
    if action == "Complete" and item.ticket:
        try:
            await service.tickets.signup_saved(item.uid)
        except (discord.HTTPException, TicketError):
            raise Denied(
                "Recovery committed. Refresh the ticket and recheck Readiness."
            ) from None


async def panel(p, i, go, require, offset, guided, note):
    count, offset, item = await asyncio.to_thread(
        ratings.transaction, page_data, p.guild.id, offset
    )

    def browse(j, pos=offset, text=""):
        return go(j, "Rating Sync", offset=pos, guided=guided, note=text)

    p.refresh = browse
    p.button("Readiness", lambda j: go(j, "Readiness", guided=guided), 1)
    p.button("Reload", browse, 1)
    if not item:
        p.embed = card(
            "Rating Sync",
            note
            + "\n0 unfinished rating writes • return to Readiness to recheck all blockers.",
        )
        return await p.show(i)
    if offset:
        p.button("Previous", lambda j: browse(j, offset - 1), 1)
    if offset + 1 < count:
        p.button("Next", lambda j: browse(j, offset + 1), 1)
    try:
        member = await lookup(p.guild, item.uid)
        expected = plan(p.app, item, member)
        message = expected[1]
        name = member.display_name if member else item.name
        if member:
            present = [
                r.name
                for r in member.roles
                if r.name in p.app.RANK_ROLE_NAMES or r.name == VERIFIED_ROLE_NAME
            ]
            message = (
                "Current Discord roles • "
                + (", ".join(present) or "No rank or Verified")
                + "\n"
                + message
            )
        else:
            message = "Member departed\n" + message
    except discord.HTTPException:
        expected = None, "Membership unavailable. Restore Discord access and reload."
        name = item.name
        message = expected[1]
    action = expected[0]
    payload = item.payload
    ticket = (
        f"#{item.ticket.id} • {item.ticket.status}"
        if item.ticket
        else payload["details"]["Ticket"]
    )
    failure = item.reason + (
        f" <t:{int(item.failed_at.timestamp())}:f>" if item.failed_at else ""
    )
    title = f"Rating Sync • {offset + 1}/{count}"
    body = (
        f"**{discord.utils.escape_markdown(discord.utils.escape_mentions(name))}** • {item.uid}\n"
        f"{payload['source']} • {payload['details']['Staff']} • <t:{int(item.created.timestamp())}:f>\n"
        f"Operation `{item.key}` • Ticket {ticket}\n"
        f"Saved {payload['total']} • Current {item.total} • Verification requested: {payload['verify']}\n"
        f"Failure • {failure}\nSnapshot • {'changed' if item.stale else 'ticket inactive' if item.ticket and item.ticket.status != 'open' else 'matches'}\n\n{message}"
    )
    p.embed = card(title, note + "\n" + body)
    if action:

        async def preview(j):
            await require(p, j)

            confirm = Page(
                p.service, p.guild, p.actor, p.module, setup=p.setup, parent=p.parent
            )
            confirm.embed = card(
                "Confirm rating sync",
                body + "\n\nPreserve ratings and archive this operation. No rollover.",
            )
            expires = time.monotonic() + 120

            async def apply(event):
                if time.monotonic() >= expires:
                    raise Denied("Confirmation expired. Refresh Rating Sync.")
                if confirm.spent:
                    raise Denied("Confirmation already used.")
                confirm.spent = True
                try:
                    await resolve(confirm, event, item, expected, require)
                except TicketError as exc:
                    raise Denied(str(exc)) from None
                await browse(event, text="Recovery recorded • " + action)

            confirm.refresh = browse
            confirm.button("Confirm recovery", apply, 0, danger=True)
            confirm.button("Cancel", browse, 0)
            await confirm.show(j)

        p.button("Review recovery", preview, 0)
    return await p.show(i)
