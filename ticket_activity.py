"""Durable staff-only activity delivery, independent of transcript archival."""

import json
import logging
import os

import discord
import pcl_ui
import psycopg
import staff_audit

from database import connect


COLORS = {"Ticket created": 0x57F287, "Verification completed": 0x57F287,
          "Ticket claimed": 0x3498DB, "OP.GG submission received": 0x3498DB,
          "Manual review required": 0xE67E22, "Multiple distinct accounts detected": 0xE67E22,
          "Waiting for player": 0x3498DB, "Waiting for staff": 0x3498DB, "Ticket on hold": 0xE67E22,
          "Inactivity reminder issued": 0x3498DB, "Player reminders stopped": 0x95A5A6,
          "Inactive ticket closure started": 0xE67E22, "Inactive ticket closed": 0x95A5A6,
          "Ticket unclaimed": 0x95A5A6, "Ticket reassigned": 0x3498DB,
          "Ticket rename requested": 0x3498DB, "Ticket renamed": 0x3498DB,
          "Staff confirmed closure": 0x95A5A6, "Ticket deleted": 0x95A5A6}


def setup_activity(conn):
    if isinstance(conn, psycopg.Cursor):  # PostgreSQL core initialization, before editors can run.
        staff_audit.setup(conn)
    conn.execute("""
            CREATE TABLE IF NOT EXISTS ticket_activity (
                event_key TEXT PRIMARY KEY, guild_id BIGINT NOT NULL,
                title TEXT NOT NULL, details TEXT NOT NULL,
                notify_staff BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                delivered_id BIGINT
            )
    """)


def record_event(conn, key, guild_id, title, details, *, notify=False):
    if staff_audit.REQUEST.get():
        details = dict(details, **{"Audit request": staff_audit.REQUEST.get()})
    conn.execute("""INSERT INTO ticket_activity (event_key, guild_id, title, details, notify_staff)
                    VALUES (%s, %s, %s, %s, %s) ON CONFLICT (event_key) DO NOTHING""",
                 (key, guild_id, title, json.dumps(details), notify))


def restrict_staff_channel(channel, guild, support_ids, *, attachments=False):
    """Require a private staff destination before sending sensitive material."""
    for role in guild.roles:
        if (role.id not in support_ids and not role.permissions.administrator
                and not (role.is_bot_managed() and role.tags.bot_id == guild.me.id)
                and channel.permissions_for(role).view_channel):
            raise ValueError("Staff destination is visible to a non-support role")
    for target, overwrite in channel.overwrites.items():
        if not isinstance(target, discord.Role) and target.id != guild.me.id and overwrite.view_channel:
            if not isinstance(target, discord.Member) or not (
                target.guild_permissions.administrator or any(role.id in support_ids for role in target.roles)
            ):
                raise ValueError("Staff destination grants access to an unrelated member")
    perms = channel.permissions_for(guild.me)
    if not (perms.view_channel and perms.read_message_history and perms.send_messages
            and perms.embed_links and (not attachments or perms.attach_files)):
        raise ValueError("Bot permissions are incomplete in the staff destination")


def pending_delivery(conn, guild_id):
    """Self-management and its linked delivery receipts remain private in storage."""
    return conn.execute("""SELECT event_key, title, details, notify_staff, created_at
                FROM ticket_activity WHERE guild_id = %s AND delivered_id IS NULL
                AND coalesce(details::jsonb->>'Administrative self-action','') <> 'Yes'
                AND NOT coalesce(starts_with(details::jsonb->>'Creator',
                     coalesce(details::jsonb->>'Closed by',details::jsonb->>'Verified by',details::jsonb->>'Actor') || ' '),false)
                ORDER BY created_at, event_key LIMIT 25""", (guild_id,)).fetchall()


async def deliver_activity(guild):
    raw_id = os.getenv("TICKET_ACTIVITY_CHANNEL_ID", "")
    if not raw_id:
        return
    try:
        channel = await guild.fetch_channel(int(raw_id))
        support_ids = {int(role) for role in os.getenv("NATIVE_TICKETS_SUPPORT_ROLE_IDS", "").split(",") if role.strip()}
        if not isinstance(channel, discord.TextChannel):
            raise ValueError("Activity destination must be a text channel")
        restrict_staff_channel(channel, guild, support_ids)
        # One sender per guild. Pending events survive outages and lost acknowledgements.
        with connect() as conn:
            if not conn.execute("SELECT pg_try_advisory_xact_lock(%s, %s)", (7754, guild.id % 2147483647)).fetchone()[0]:
                return
            rows = pending_delivery(conn, guild.id)
            if not rows:
                return
            existing = {}
            async for message in channel.history(limit=None, after=rows[0][4]):
                if message.author.id == guild.me.id:
                    for key, *_ in rows:
                        marker = f"PCL activity • {key}"
                        if pcl_ui.marked(message, marker):
                            existing[marker] = message.id
                            break
            for key, title, details, notify, created in rows:
                marker = f"PCL activity • {key}"
                message_id = existing.get(marker)
                if not message_id:
                    embed = discord.Embed(title=title, timestamp=created, color=COLORS.get(title, 0xED4245))
                    for label, value in json.loads(details).items():
                        if label == "Audit request":
                            continue
                        embed.add_field(name=label, value=str(value)[:1024], inline=False)
                    embed.set_footer(text=marker)
                    roles = [discord.Object(role) for role in sorted(support_ids)] if notify else []
                    content = " ".join(f"<@&{role.id}>" for role in roles) or None
                    mentions = discord.AllowedMentions(everyone=False, roles=roles, users=False, replied_user=False)
                    embed.description = discord.utils.format_dt(created, "f")
                    message = await channel.send(**pcl_ui.card(embed, content=content, marker=marker,
                                                               allowed_mentions=mentions))
                    message_id = message.id
                # Commit delivery checkpoints without releasing the sender lock.
                with connect() as delivery:
                    delivery.execute("UPDATE ticket_activity SET delivered_id = %s WHERE event_key = %s", (message_id, key))
    except (ValueError, discord.HTTPException, psycopg.Error) as exc:
        logging.warning("Staff ticket activity delivery pending (%s)", type(exc).__name__)
