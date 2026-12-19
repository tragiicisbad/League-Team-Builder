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


def evidence(gid, ids):
    # One read-only snapshot for preview. Re-read each affected player under
    # the native signup guard before applying their exact proposed change.
    with connect() as db:
        rows = db.execute("""
            SELECT u.uid, p.discord_id IS NOT NULL, m.present, m.checked_at,
                   r.status, r.moderation='restricted', x.completed IS FALSE,
                   s.status, EXISTS (SELECT 1 FROM approved_opgg_profiles a WHERE a.discord_id=u.uid),
                   t.id, t.created_at, i.verified_by IS NOT NULL, panel.role_id, done.guild_id IS NOT NULL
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


async def apply_one(app, guild, actor, uid, expected, pair):
    tickets = app.native_tickets
    with tickets.store.guard(guild.id):
        member = await guild.fetch_member(uid)
        state = await asyncio.to_thread(evidence, guild.id, [uid])
        if not app.queue_snapshot_restored or plan_for(app, member, state[uid], pair) != expected:
            return "changed, skipped"
        actions, reason = expected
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


def register(bot, app):
    from discord.ext import commands

    previews = {}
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
            mode, target = parse(request)
        except ValueError:
            return await ctx.send("Usage: !syncroles preview [@player] or !syncroles apply [@player]")
        if lock.locked():
            return await ctx.send("Role recovery is busy. Try again shortly.")
        async with lock:
            key = (guild.id, author.id)
            saved = previews.pop(key, None)
            try:
                pair = roles(guild, await guild.fetch_roles())
                if mode == "preview":
                    members = ([await guild.fetch_member(target)] if target else
                               [m async for m in guild.fetch_members(limit=None) if not m.bot])
                    states = await asyncio.to_thread(evidence, guild.id, [m.id for m in members])
                    changes, rows = {}, []
                    for m in members:
                        ops, reason = plan_for(app, m, states[m.id], pair)
                        if ops:
                            changes[m.id] = (ops, reason)
                        if ops or target or reason in ("legacy record without decision", "conflicting account evidence",
                                                        "retirement incomplete or marker mismatch", "unknown review state"):
                            rows.append(f"{m.id}: {', '.join(ops) or 'unchanged'} - {reason}")
                    scope = f" {target}" if target else ""
                    title = (f"{len(changes)} proposed member changes. Add/remove affects Verified. "
                             "Clear removes Missing OP.GG.")
                    if changes:
                        title += f" Within 5 minutes run !syncroles apply{scope} in the same channel."
                    await report(author, title, rows)
                    if changes:
                        previews[key] = (time.monotonic()+300, ctx.channel.id, target, pair, changes)
                    return await ctx.send("Private role preview sent. No roles changed.")
                if not saved or time.monotonic() >= saved[0] or saved[1:4] != (ctx.channel.id, target, pair):
                    return await ctx.send("Run a fresh preview for this scope in this channel first.")
                rows = []
                for uid, expected in saved[4].items():
                    if (not (await guild.fetch_member(author.id)).guild_permissions.administrator
                            or roles(guild, guild.roles) != pair):
                        break
                    try:
                        outcome = await apply_one(app, guild, author.id, uid, expected, pair)
                    except Exception as exc:
                        logging.warning("syncroles member=%s error=%s", uid, type(exc).__name__)
                        outcome = "incomplete, preview again"
                    rows.append(f"{uid}: {outcome} - {expected[1]}")
                await report(author, f"Processed {len(rows)} of {len(saved[4])} proposed changes.", rows)
                await ctx.send("Role recovery report sent privately. Preview again to verify.")
            except Exception as exc:
                logging.warning("syncroles stopped (%s)", type(exc).__name__)
                await ctx.send("Recovery stopped. Check DMs, member access and role hierarchy. Preview again before retrying.")
