"""Manual, preview-bound recovery of Verified. Never provisions roles or channels."""
import asyncio
from dataclasses import dataclass
import io
import logging
import re
import time

from database import connect, membership_guild_id
from opgg_submissions import ROLE_NAME
from pcl_roles import STAFF_ROLE_NAMES, VERIFIED_ROLE_NAME


@dataclass(frozen=True)
class Evidence:
    registered: bool
    present: bool | None
    checked: object
    review: str | None
    restricted: bool
    retired: bool
    submission: str | None
    linked: bool
    ticket: int | None
    created: object
    verified: bool
    marker_id: int | None
    finished: bool
    recovery_cycle: str | None = None
    joined: object = None


def evidence(gid, ids):
    with connect() as db:
        return _read(db, gid, ids)


def _read(db, gid, ids):
    # One read-only snapshot for preview. Re-read each affected player under
    # the native signup guard before applying their exact proposed change.
    rows = db.execute("""
            SELECT u.uid, p.discord_id IS NOT NULL, m.present, m.checked_at,
                   r.status, r.moderation='restricted', x.completed IS FALSE,
                   s.status, EXISTS (SELECT 1 FROM approved_opgg_profiles a WHERE a.discord_id=u.uid),
                   t.id, t.created_at, i.verified_by IS NOT NULL, panel.role_id, done.guild_id IS NOT NULL,
                   -- Only a pristine cutoff-created review can be repaired. The cutoff
                   -- and its new cycle were inserted in the same PostgreSQL transaction.
                   CASE WHEN x.completed IS FALSE AND r.previous_verified AND r.status='pending'
                     AND r.updated_at=x.created_at AND r.version=0 AND r.departed IS NULL
                     AND r.ticket_id IS NULL AND r.reviewer IS NULL AND r.moderation='unchecked'
                     AND NOT r.reassess AND NOT r.undo_verified AND r.sync_attempts=0
                     AND r.joined <= x.created_at AND s.status IS NULL
                     AND NOT EXISTS (SELECT FROM pcl_moderation_signals sig
                         WHERE sig.guild_id=g.guild_id AND sig.discord_id=u.uid)
                     AND (t.id IS NULL OR (t.created_at BETWEEN r.joined AND x.created_at
                         AND i.verified_by IS NOT NULL AND i.verified_by<>u.uid
                         AND NOT EXISTS (SELECT FROM native_ticket_waits w
                             WHERE w.ticket_id=t.id AND w.state='hold')))
                     AND EXISTS (
                         SELECT FROM staff_opgg_evidence e
                         WHERE e.player_id=u.uid AND e.submitted_by<>u.uid
                           AND e.submitted_at BETWEEN r.joined AND x.created_at
                           AND btrim(e.game_name)<>'' AND btrim(e.tag_line)<>''
                           AND btrim(e.profile_url)<>''
                           AND (e.ticket_scope=0 OR (e.ticket_scope=t.id AND EXISTS (
                               SELECT FROM ticket_profiles tp LEFT JOIN ticket_profile_sources src
                                 ON src.ticket_id=tp.ticket_id AND src.message_id=tp.message_id
                               WHERE tp.ticket_id=t.id AND tp.identity=e.identity
                                 AND tp.profile_url=e.profile_url AND tp.submitted_at<=x.created_at
                                 AND NOT COALESCE(src.edited OR src.deleted,FALSE))))
                           AND NOT EXISTS (SELECT FROM approved_opgg_profiles a
                               WHERE a.discord_id<>u.uid AND a.game_name_key=lower(e.game_name)
                                 AND a.tag_line_key=lower(e.tag_line))
                           AND NOT EXISTS (SELECT FROM riot_accounts ra WHERE ra.discord_id<>u.uid
                               AND lower(ra.game_name)=lower(e.game_name) AND lower(ra.tag_line)=lower(e.tag_line))
                           AND NOT EXISTS (SELECT FROM staff_opgg_evidence other
                               WHERE other.player_id=u.uid AND other.ticket_scope IN (0,t.id)
                                 AND other.submitted_at>=r.joined AND other.identity<>e.identity)
                     ) THEN r.cycle END, r.joined
            FROM unnest(%s::bigint[]) AS u(uid)
            CROSS JOIN (SELECT %s::bigint AS guild_id) g
            LEFT JOIN players p ON p.discord_id=u.uid
            LEFT JOIN pcl_membership m ON m.guild_id=g.guild_id AND m.discord_id=u.uid
            LEFT JOIN pcl_return_reviews r ON r.guild_id=g.guild_id AND r.discord_id=u.uid AND r.current_cycle
            LEFT JOIN opgg_retired_members x ON x.guild_id=g.guild_id AND x.discord_id=u.uid
            LEFT JOIN opgg_submission_panels panel ON panel.guild_id=g.guild_id
            LEFT JOIN opgg_sunset_done done ON done.guild_id=g.guild_id
            LEFT JOIN LATERAL (SELECT status FROM opgg_player_submissions
                WHERE guild_id=g.guild_id AND player_id=u.uid ORDER BY id DESC LIMIT 1) s ON TRUE
            LEFT JOIN LATERAL (SELECT id,created_at FROM native_tickets
                WHERE guild_id=g.guild_id AND owner_id=u.uid AND kind='signup'
                ORDER BY id DESC LIMIT 1) t ON TRUE
            LEFT JOIN ticket_intake i ON i.ticket_id=t.id
        """, (ids, gid)).fetchall()
    return {uid: Evidence(*data) for uid, *data in rows}


def decision(member, state, verified, marker):
    """Return exact role operations and a reason. Unknown legacy records stay unchanged."""
    has = verified in member.roles
    marked = marker is not None and marker in member.roles
    if marked and (not state.finished or state.marker_id != marker.id):
        return (), "retirement incomplete or marker mismatch"
    cleanup = ("clear",) if marked else ()
    if state.review in ("away", "syncing"):
        return (), "membership transition"
    if (state.recovery_cycle and state.retired and state.finished and state.registered
            and state.review == "pending" and not state.restricted and state.submission is None
            and state.present is not False and member.joined_at and member.joined_at == state.joined
            and (not state.checked or state.checked >= member.joined_at)):
        return (("resolve",) if has else ("restore",)) + cleanup, "staff OP.GG verified before cutoff"
    if state.retired or state.restricted or state.review in ("pending", "declined", "hold"):
        return (("remove",) if has else ()) + cleanup, "return review or restriction"
    if state.review not in (None, "approved"):
        return (), "unknown review state"
    if state.submission == "pending":
        return cleanup, "pending legacy review"
    if state.present is False or not member.joined_at or (state.checked and member.joined_at > state.checked):
        return (), "membership needs review"
    if not state.registered:
        if state.linked or state.submission in ("approved", "linked"):
            return (), "conflicting account evidence"
        return (("remove",) if has else ()) + cleanup, "no registration"
    if state.submission == "rejected" and not state.linked and state.review != "approved":
        return (("remove",) if has else ()) + cleanup, "rejected submission"
    if state.verified and state.created and state.created >= member.joined_at:
        return (() if has else ("add",)) + cleanup, "staff verified current signup"
    if state.linked or state.submission in ("approved", "linked"):
        return cleanup, "preserve legacy approval"
    if state.ticket and not state.verified:
        return (("remove",) if has else ()) + cleanup, "rejected or unverified signup"
    return cleanup, "legacy record without decision"


def protected(member, tickets):
    perms = member.guild_permissions
    return (member.bot or member.id == member.guild.owner_id or tickets.is_staff(member)
            or perms.administrator or perms.manage_roles or perms.manage_guild
            or perms.moderate_members or perms.ban_members or perms.kick_members
            or any(r.name in STAFF_ROLE_NAMES for r in member.roles)
            or member.is_timed_out() or member.pending or member.top_role >= member.guild.me.top_role)


def roles(guild, live):
    def unique(name, optional=False):
        matches = [r for r in live if r.name == name]
        if not matches and optional:
            return None
        if len(matches) != 1 or not matches[0].is_assignable():
            raise ValueError("Check role names and hierarchy")
        role = matches[0]
        if guild.get_role(role.id) is None:
            raise ValueError("Role cache is stale")
        return role

    verified = unique(VERIFIED_ROLE_NAME)
    if verified.permissions.administrator or any(
            getattr(verified.permissions, name) for name in (
                "manage_guild", "manage_channels", "manage_roles", "ban_members",
                "kick_members", "moderate_members", "manage_webhooks", "manage_messages")):
        raise ValueError("Privileged Verified role")
    return verified, unique(ROLE_NAME, optional=True)


def parse(raw):
    parts = raw.strip().split()
    mode = parts.pop(0) if parts and parts[0] in ("preview", "apply") else "preview"
    if not parts:
        return mode, None
    match = re.fullmatch(r"<@!?([1-9][0-9]{0,18})>|([1-9][0-9]{0,18})", " ".join(parts))
    if not match or int(match[1] or match[2]) >= 2**63:
        raise ValueError("Expected one member")
    return mode, int(match[1] or match[2])


def plan_for(app, member, state, pair):
    if protected(member, app.native_tickets) or app.in_active_game(member.id):
        return (), "protected or active"
    return decision(member, state, *pair)


def complete_recovery(gid, uid, actor, cycle, member, pair):
    """Record both changes atomically, only after Discord confirms Verified."""
    from profile_accounts import lock_account_links
    with connect() as db:
        lock_account_links(db)
        db.execute("""SELECT 1 FROM pcl_return_reviews WHERE guild_id=%s AND discord_id=%s
                      AND cycle=%s AND current_cycle FOR UPDATE""", (gid, uid, cycle))
        fresh = _read(db, gid, [uid])[uid]
        actions, _ = decision(member, fresh, *pair)
        if fresh.recovery_cycle != cycle or not actions or actions[0] != "resolve":
            return False
        if db.execute("""UPDATE pcl_return_reviews SET status='approved', reviewer=%s,
                         version=version+1, updated_at=CURRENT_TIMESTAMP
                         WHERE cycle=%s AND current_cycle AND version=0 AND status='pending'""",
                      (actor, cycle)).rowcount != 1:
            raise RuntimeError("Review changed")
        if db.execute("""UPDATE opgg_retired_members SET completed=TRUE
                         WHERE guild_id=%s AND discord_id=%s AND NOT completed""",
                      (gid, uid)).rowcount != 1:
            raise RuntimeError("Retirement changed")
    return True


async def apply_one(app, guild, actor, uid, expected, pair, cycle=None):
    tickets = app.native_tickets
    with tickets.store.guard(guild.id):
        member = await guild.fetch_member(uid)
        state = await asyncio.to_thread(evidence, guild.id, [uid])
        if not app.queue_snapshot_restored or plan_for(app, member, state[uid], pair) != expected:
            return "changed, skipped"
        actions, reason = expected
        if actions[0] in ("restore", "resolve"):
            if not cycle or state[uid].recovery_cycle != cycle:
                return "changed, skipped"
            added = actions[0] == "restore"
            if added:
                await member.add_roles(pair[0], reason=f"PCL syncroles by {actor} - {reason}")
            try:
                member = await guild.fetch_member(uid)
                if pair[0] not in member.roles:
                    return "role unconfirmed, preview again"
                if (not app.queue_snapshot_restored or protected(member, tickets) or app.in_active_game(uid)
                        or not await asyncio.to_thread(complete_recovery, guild.id, uid, actor, cycle, member, pair)):
                    raise RuntimeError("Recovery changed")
            except Exception:
                if added and member.joined_at == state[uid].joined:
                    await member.remove_roles(pair[0], reason="PCL role recovery could not be confirmed")
                raise
            logging.info("syncroles recovered staff verification guild=%s member=%s actor=%s", guild.id, uid, actor)
            actions = actions[1:]
        for action in actions:
            role = pair[1] if action == "clear" else pair[0]
            method = member.add_roles if action == "add" else member.remove_roles
            await method(role, reason=f"PCL syncroles by {actor}: {action} {role.name} - {reason}")
            logging.info("syncroles guild=%s actor=%s member=%s action=%s reason=%s",
                         guild.id, actor, uid, action, reason)
            member = await guild.fetch_member(uid)
            if (role in member.roles) != (action == "add"):
                return "verify manually"
        return "applied"


async def report(author, title, rows):
    import discord
    if not rows:
        return await author.send(title + " No changes.")
    data = io.BytesIO("\n".join(rows).encode())
    await author.send(title, file=discord.File(data, filename="role-review.txt"))


async def repair_return(ctx, app, mode, target, previews):
    from returning import repair_closed_return, TicketError

    guild, author = ctx.guild, ctx.author
    key = guild.id, author.id
    saved = previews.pop(key, None)
    if mode == "apply" and (not saved or saved[0] < time.monotonic() or saved[1:3] != (ctx.channel.id, target)):
        return await ctx.send("Preview this return first in the same channel. Previews last five minutes.")
    try:
        with app.native_tickets.store.guard(guild.id):
            member = await guild.fetch_member(target)
            admin = await guild.fetch_member(author.id)
            if not admin.guild_permissions.administrator or not app.queue_snapshot_restored or app.in_active_game(target):
                raise TicketError("Administrator access, restored queues and an inactive player are required.")
            with connect() as db:
                case = repair_closed_return(db, member, author.id, saved[3] if mode == "apply" else None)
    except TicketError as exc:
        await author.send(f"Return review for {target} — {exc}")
        return await ctx.send("Return blocked. Check your DMs for the next step.")
    if mode == "apply":
        return await ctx.send(f"Return review approved for {target}. Roles, ratings and penalties unchanged.")
    player = case.context[0]
    flags = ", ".join((*case.history, *case.context[2]))[:500] or "None recorded"
    await author.send(f"Return approval for {target} · {case.review.status} · no new ticket required\n"
                      f"OP.GG {player['approved'] or case.context[1][0][0]} · {player['rating']} · {player['primary_role']}\n"
                      f"Rank reassessment requested: {case.review.reassess} · Review flags: {flags}\n"
                      f"Confirm these ratings and the return with !syncroles apply return {target} "
                      "within five minutes in the original channel. Only return eligibility changes.")
    previews[key] = time.monotonic() + 300, ctx.channel.id, target, case
    await ctx.send("Return preview sent privately. Nothing changed.")


def register(bot, app):
    from discord.ext import commands

    previews = {}
    returns = {}
    lock = asyncio.Lock()

    @bot.command(ignore_extra=False)
    @commands.guild_only()
    @commands.has_guild_permissions(administrator=True)
    async def syncroles(ctx, *, request=""):
        guild, author = ctx.guild, ctx.author
        tickets = app.native_tickets
        if (not guild or guild.id != membership_guild_id() or not author.guild_permissions.administrator
                or not tickets or tickets.config.guild_id != guild.id or not app.queue_snapshot_restored):
            return await ctx.send("Role recovery needs the configured server, Administrator and ready signup service.")
        try:
            parts = request.split()
            repair = len(parts) == 3 and parts[0] in ("preview", "apply") and parts[1] == "return"
            if repair:
                request = f"{parts[0]} {parts[2]}"
            recovery = not repair and request.strip() in ("recover", "preview recover", "apply recover")
            mode, target = parse(request.replace("recover", "").strip() if recovery else request)
            if repair and not target:
                raise ValueError
        except ValueError:
            return await ctx.send("Use !syncroles preview return @player for a return. Other scopes: preview or apply with @player or recover.")
        if lock.locked():
            return await ctx.send("Role recovery is busy. Try again shortly.")
        async with lock:
            key = (guild.id, author.id)
            saved = previews.pop(key, None)
            try:
                if repair:
                    return await repair_return(ctx, app, mode, target, returns)
                returns.pop(key, None)
                pair = roles(guild, await guild.fetch_roles())
                if mode == "preview":
                    members = ([await guild.fetch_member(target)] if target else
                               [m async for m in guild.fetch_members(limit=None) if not m.bot])
                    states = await asyncio.to_thread(evidence, guild.id, [m.id for m in members])
                    changes, rows = {}, []
                    for m in members:
                        ops, reason = plan_for(app, m, states[m.id], pair)
                        if recovery and (not ops or ops[0] not in ("restore", "resolve")):
                            if states[m.id].retired:
                                rows.append(f"{m.id}: skipped - {reason}")
                            continue
                        if ops:
                            changes[m.id] = ((ops, reason), states[m.id].recovery_cycle)
                        if ops or target or reason in ("legacy record without decision", "conflicting account evidence",
                                                        "retirement incomplete or marker mismatch", "unknown review state"):
                            rows.append(f"{m.id}: {', '.join(ops) or 'unchanged'} - {reason}")
                    scope = " recover" if recovery else (f" {target}" if target else "")
                    title = (f"{len(changes)} proposed member changes. Add/remove affects Verified. "
                             "Restore adds Verified and closes the cutoff review. Resolve closes it for an already Verified member. Clear removes Missing OP.GG.")
                    if changes:
                        title += f" Within 5 minutes run !syncroles apply{scope} in the same channel."
                    await report(author, title, rows)
                    if changes:
                        previews[key] = (time.monotonic()+300, ctx.channel.id, target, pair, changes, recovery)
                    return await ctx.send("Private role preview sent. No roles changed.")
                if not saved or saved[5] != recovery or time.monotonic() >= saved[0] or saved[1:4] != (ctx.channel.id, target, pair):
                    return await ctx.send("Run a fresh preview for this scope in this channel first.")
                rows = []
                for uid, (expected, cycle) in saved[4].items():
                    if (not (await guild.fetch_member(author.id)).guild_permissions.administrator
                            or roles(guild, guild.roles) != pair):
                        break
                    try:
                        outcome = await apply_one(app, guild, author.id, uid, expected, pair, cycle)
                    except Exception as exc:
                        logging.warning("syncroles member=%s error=%s", uid, type(exc).__name__)
                        outcome = "incomplete, preview again"
                    rows.append(f"{uid}: {outcome} - {expected[1]}")
                await report(author, f"Processed {len(rows)} of {len(saved[4])} proposed changes.", rows)
                await ctx.send("Role recovery report sent privately. Preview again to verify.")
            except Exception as exc:
                logging.warning("syncroles stopped (%s)", type(exc).__name__)
                await ctx.send("Recovery stopped. Check DMs, member access and role hierarchy. Preview again before retrying.")
