"""Retire the configured grace panel once, after native tickets and queues recover."""
import asyncio
import logging

import discord
import pcl_ui
from database import connect, membership_guild_id
from opgg_migration import enroll
from profile_accounts import lock_account_links
from opgg_submissions import (PANEL_MARK, PANEL_NAME, ROLE_NAME, panels, board_work,
                              SubmissionService, ReviewPanel, pending_list, reconcile_external_approvals)
from ticketing import PANEL_MARKER

REASON = "PCL OP.GG grace period ended"
_task = None
_reviews = None


def start(app):
    global _task, _reviews
    if _reviews is None or _reviews.done():
        _reviews = asyncio.create_task(finish_pending(app))
    if _task is None or _task.done():
        _task = asyncio.create_task(run(app))


async def finish_pending(app):
    """Only deliver decisions on pre-cutoff submissions. Never start intake or role sync."""
    service = SubmissionService(app.bot, app.is_admin_member, app.STAFF_ROLE_NAMES, app.VERIFIED_ROLE_NAME)
    registered = False
    while True:
        service.wakeup.clear()
        try:
            gid = membership_guild_id()
            if not gid or not panels(gid):
                return
            guild = app.bot.get_guild(gid)
            if guild and not guild.unavailable:
                if not registered:
                    app.bot.add_view(ReviewPanel(service))
                    registered = True
                await asyncio.to_thread(reconcile_external_approvals, gid)
                if await asyncio.to_thread(board_work, gid):
                    await service.deliver_reviews(guild, await service.config(guild))
                if not await asyncio.to_thread(pending_list, gid, 0) and not await asyncio.to_thread(board_work, gid):
                    return
        except Exception as exc:
            logging.warning("Outstanding OP.GG review delivery delayed (%s)", type(exc).__name__)
        try:
            await asyncio.wait_for(service.wakeup.wait(), timeout=60)
        except asyncio.TimeoutError:
            pass


async def run(app):
    for delay in (0, 30, 60, 120, 300, 600, 900):
        await asyncio.sleep(delay)
        try:
            if await retire(app):
                return
        except Exception as exc:
            logging.warning("OP.GG retirement incomplete (%s). Check signup, panel and role permissions.",
                            type(exc).__name__)
    logging.error("OP.GG retirement paused. Check configuration and restart the worker to resume.")


def active(app, uid):
    return (not app.queue_snapshot_restored or
            (app.queue_locked and uid in app.player_queue) or
            (app.other_game and uid in app.other_game.get("players", [])))


async def revoke(guild, uid, marker, verified, tickets, app):
    with tickets.store.guard(guild.id):
        member = await guild.fetch_member(uid)
        if member.bot or marker not in member.roles:
            return True
        if active(app, uid) or not tickets.store.panel(guild.id):
            return False
        with connect() as db:
            lock_account_links(db)
            revoke_verified = enroll(db, member, verified in member.roles)
        # The transaction must commit before Discord changes. Keep the marker
        # through partial failures so a later pass can find the member again.
        if revoke_verified and verified in member.roles:
            await member.remove_roles(verified, reason=REASON)
            member = await guild.fetch_member(uid)
            if verified in member.roles:
                return False
        if marker in member.roles:
            await member.remove_roles(marker, reason=REASON)
        fresh = await guild.fetch_member(uid)
        if revoke_verified:
            if verified in fresh.roles:
                logging.error("Verified restored unexpectedly during OP.GG retirement")
                return False
            if any(c.overwrites_for(verified).view_channel is True and
                   not c.permissions_for(guild.default_role).view_channel and
                   c.permissions_for(fresh).view_channel for c in guild.channels):
                logging.warning("Alternate channel access remains after retirement. Review role overrides.")
        return marker not in fresh.roles


async def retire(app):
    gid = membership_guild_id()
    if not gid:
        logging.warning("OP.GG retirement requires a membership guild")
        return False
    configs = panels(gid)
    if not configs:
        return True
    panel = configs[0]
    with connect() as db:
        if db.execute("SELECT 1 FROM opgg_sunset_done WHERE guild_id=%s", (gid,)).fetchone():
            return True
        db.execute("UPDATE opgg_submission_panels SET enabled=FALSE WHERE guild_id=%s AND enabled", (gid,))
    tickets = app.native_tickets
    guild = app.bot.get_guild(gid)
    if not tickets or tickets.config.guild_id != gid or not guild or guild.unavailable:
        return False
    signup_id = tickets.store.panel(gid)
    if not signup_id or panel.channel_id in (tickets.config.panel_id, panel.review_id):
        return False
    signup = await guild.fetch_channel(tickets.config.panel_id)
    message = await signup.fetch_message(signup_id)
    access = signup.permissions_for(guild.default_role)
    if (message.author.id != app.bot.user.id or not pcl_ui.marked(message, PANEL_MARKER)
            or not access.view_channel or not access.read_message_history):
        logging.error("Verify public signup panel visibility before retiring OP.GG access")
        return False
    roles = await guild.fetch_roles()
    marker = next((r for r in roles if r.id == panel.role_id and r.name == ROLE_NAME), None)
    verified = [r for r in roles if r.name == app.VERIFIED_ROLE_NAME]
    if not marker or len(verified) != 1 or marker == verified[0]:
        raise ValueError("Check Missing OP.GG and Verified roles")
    # Finish pagination before mutating any role. Never use the member cache as the roster.
    ids = [m.id async for m in guild.fetch_members(limit=None) if not m.bot and marker in m.roles]
    failures = 0
    for uid in ids:
        try:
            if not await revoke(guild, uid, marker, verified[0], tickets, app):
                failures += 1
        except Exception as exc:
            failures += 1
            logging.warning("OP.GG role cleanup deferred (%s)", type(exc).__name__)
    if ids:
        await app.refresh_return(guild)
    logging.info("OP.GG retirement scanned %d marked members, %d deferred", len(ids), failures)
    if failures or any([marker in m.roles async for m in guild.fetch_members(limit=None) if not m.bot]):
        return False
    try:
        channel = await guild.fetch_channel(panel.channel_id)
    except discord.NotFound as exc:
        if exc.code != 10003:
            raise
    else:
        if not isinstance(channel, discord.TextChannel) or channel.name != PANEL_NAME:
            raise ValueError("Unexpected panel channel")
        messages = [m async for m in channel.history(limit=2)]
        if (len(messages) != 1 or messages[0].id != panel.message_id
                or messages[0].author.id != app.bot.user.id or not pcl_ui.marked(messages[0], PANEL_MARK)
                or channel.threads):
            logging.error("Preserving OP.GG channel with unconfirmed contents for staff review")
            return False
        for private in (False, True):
            async for _ in channel.archived_threads(limit=1, private=private):
                logging.error("Preserving OP.GG channel with archived threads")
                return False
        await channel.delete(reason=REASON)
    with connect() as db:
        db.execute("INSERT INTO opgg_sunset_done(guild_id) VALUES (%s) ON CONFLICT DO NOTHING", (gid,))
    logging.info("OP.GG retirement complete for configured panel")
    return True
