"""Inactivity begins only with an explicit staff request after a staff message."""

from dataclasses import dataclass
import os
from time import time

import discord
import self_management as self_mgmt
import pcl_ui

from database import connect
from ticket_completion import TicketError, check_private
from ticket_intake import ticket_event


@dataclass(frozen=True)
class Policy:
    first: int
    second: int
    close: int
    enabled: bool


def policy():
    try:
        hours = [int(os.getenv(f"NATIVE_TICKETS_{key}_HOURS", str(default)))
                 for key, default in (("REMINDER_FIRST", 24), ("REMINDER_SECOND", 48), ("INACTIVE_CLOSE", 72))]
        if not 0 < hours[0] < hours[1] < hours[2] <= 8760:
            raise ValueError
    except ValueError:
        raise TicketError("Check the three increasing ticket reminder hour settings.") from None
    return Policy(*(h * 3600 for h in hours),
                  enabled=os.getenv("NATIVE_TICKETS_INACTIVE_CLOSE_ENABLED", "false").lower() == "true")


def setup(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS native_ticket_waits (
        ticket_id BIGINT PRIMARY KEY REFERENCES native_tickets(id),
        guild_id BIGINT NOT NULL, channel_id BIGINT NOT NULL, welcome_id BIGINT NOT NULL,
        owner_id BIGINT NOT NULL, moderator BIGINT NOT NULL, cycle BIGINT NOT NULL,
        prompt_id BIGINT NOT NULL, started DOUBLE PRECISION NOT NULL, revision INTEGER NOT NULL,
        state TEXT NOT NULL, stage INTEGER NOT NULL DEFAULT 0, due DOUBLE PRECISION NOT NULL,
        first_id BIGINT, second_id BIGINT, allow_close BOOLEAN NOT NULL
    )""")


@dataclass(frozen=True)
class Wait:
    cycle: int
    prompt: int
    started: float
    revision: int
    stage: int
    due: float
    first: int | None
    second: int | None
    allow_close: bool
    moderator: int


def waiting(conn, ticket):
    row = conn.execute("""SELECT cycle,prompt_id,started,revision,stage,due,first_id,second_id,allow_close,moderator
        FROM native_ticket_waits WHERE ticket_id=%s AND guild_id=%s AND channel_id=%s
        AND welcome_id=%s AND owner_id=%s AND state='player'""",
        (ticket.id, ticket.guild_id, ticket.channel_id, ticket.welcome_id, ticket.owner_id)).fetchone()
    return Wait(*row) if row else None


def stop(conn, ticket, reason):
    row = conn.execute("""UPDATE native_ticket_waits SET state='staff'
        WHERE ticket_id=%s AND state='player' RETURNING cycle""", (ticket.id,)).fetchone()
    if row:
        ticket_event(conn, ticket, f"wait-end:{row[0]}", "Player reminders stopped",
                     {"Actor": "System", "Reason": reason})


def eligible_revision(conn, ticket):
    import return_state
    if return_state.blocked(conn, ticket.guild_id, ticket.owner_id):
        return None
    # An outstanding review, verification or rating decision is staff work.
    row = conn.execute("""SELECT i.revision FROM native_tickets t
        JOIN ticket_intake i ON i.ticket_id=t.id
        WHERE t.id=%s AND t.guild_id=%s AND t.owner_id=%s AND t.channel_id=%s AND t.welcome_id=%s
        AND t.status='open' AND t.kind='signup' AND t.claimed_by=%s AND i.verified_by IS NULL
        AND NOT EXISTS (SELECT 1 FROM native_ticket_departures WHERE ticket_id=t.id AND status<>'cancelled')
        AND NOT EXISTS (SELECT 1 FROM native_ticket_close_cleanup WHERE ticket_id=t.id)
        AND NOT EXISTS (SELECT 1 FROM native_ticket_completion WHERE ticket_id=t.id)
        AND NOT EXISTS (SELECT 1 FROM ticket_review_reasons WHERE ticket_id=t.id)
        AND NOT EXISTS (SELECT 1 FROM ticket_ratings WHERE ticket_id=t.id)
        AND NOT EXISTS (SELECT 1 FROM pending_rating_sync WHERE discord_id=t.owner_id)
        AND NOT EXISTS (SELECT 1 FROM native_ticket_management WHERE ticket_id=t.id AND requested_name IS NOT NULL)
        FOR UPDATE""", (ticket.id, ticket.guild_id, ticket.owner_id, ticket.channel_id,
                         ticket.welcome_id, ticket.claimed_by)).fetchone()
    if not row:
        return None
    from rating_application import account_conflict
    from opgg_profiles import parse_profile

    profiles = conn.execute("SELECT game_name, tag_line, region FROM ticket_profiles WHERE ticket_id=%s",
                            (ticket.id,)).fetchall()
    if len(profiles) > 1:
        return None
    if profiles:
        name, tag, region = profiles[0]
        if not name or not tag or account_conflict(conn, ticket.owner_id, name, tag):
            return None
        approved = conn.execute("SELECT profile_url FROM approved_opgg_profiles WHERE discord_id=%s",
                                (ticket.owner_id,)).fetchone()
        if approved:
            profile = parse_profile(approved[0])
            if not profile or not profile.name or not profile.tag or (profile.name.lower(), profile.tag.lower(), profile.region) != (
                    name.lower(), tag.lower(), region):
                return None
    return row[0]


async def check_members(service, channel, ticket, since):
    check_private(service, channel, ticket)
    guild = channel.guild
    perms = channel.permissions_for(guild.me)
    if not (perms.view_channel and perms.read_message_history and perms.send_messages and perms.embed_links):
        raise TicketError("Check ticket history and message permissions.")
    player = await guild.fetch_member(ticket.owner_id)
    staff = await guild.fetch_member(ticket.claimed_by)
    access = channel.permissions_for(player)
    if not (access.view_channel and access.read_message_history and access.send_messages):
        raise TicketError("The player cannot read and reply in this channel.")
    if (player.id != ticket.owner_id or player.bot or discord.utils.get(player.roles, name="Verified")
            or (getattr(player, "joined_at", None) and player.joined_at.timestamp() > since)
            or staff.id != ticket.claimed_by or staff.bot or not self_mgmt.allowed(guild, staff, ticket.owner_id, service.is_staff)):
        raise TicketError("Member or staff status needs review.")


async def set_wait(service, ticket, channel, interaction, state):
    now = time()
    prompt = 0
    revision = 0
    settings = policy() if state == "player" else None
    if settings:
        await check_members(service, channel, ticket, now)
        async for message in channel.history(limit=100, oldest_first=False):
            if not message.author.bot and message.author.id != channel.guild.me.id:
                if message.author.id == interaction.user.id and not message.edited_at:
                    prompt = message.id
                break
        if not prompt:
            raise TicketError("Post a new request for the player in this channel first.")
    with connect() as conn:
        if settings:
            revision = eligible_revision(conn, ticket)
            if revision is None:
                raise TicketError("A review, verification or cleanup needs staff attention.")
            if conn.execute("""SELECT 1 FROM native_ticket_waits WHERE ticket_id=%s AND prompt_id>=%s""",
                            (ticket.id, prompt)).fetchone():
                raise TicketError("Post a new staff request before starting another wait.")
        # Tickets claimed before the management migration have no version row.
        if not conn.execute("""INSERT INTO native_ticket_management
                (ticket_id,last_action,moderator,channel_id) VALUES (%s,%s,%s,%s)
                ON CONFLICT(ticket_id) DO UPDATE SET last_action=excluded.last_action,moderator=excluded.moderator
                WHERE native_ticket_management.last_action<excluded.last_action
                AND native_ticket_management.channel_id=excluded.channel_id
                AND native_ticket_management.requested_name IS NULL""",
                (ticket.id, interaction.id, interaction.user.id, ticket.channel_id)).rowcount:
            raise TicketError("Reopen Manage Ticket to change the waiting status.")
        conn.execute("""INSERT INTO native_ticket_waits
            (ticket_id,guild_id,channel_id,welcome_id,owner_id,moderator,cycle,prompt_id,
             started,revision,state,due,allow_close)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT(ticket_id) DO UPDATE SET moderator=excluded.moderator,cycle=excluded.cycle,
            prompt_id=CASE WHEN excluded.state='player' THEN excluded.prompt_id ELSE native_ticket_waits.prompt_id END,
            started=excluded.started,revision=excluded.revision,
            state=excluded.state,due=excluded.due,allow_close=excluded.allow_close,
            stage=0,first_id=NULL,second_id=NULL""",
            (ticket.id, ticket.guild_id, ticket.channel_id, ticket.welcome_id, ticket.owner_id,
             interaction.user.id, interaction.id, prompt, now, revision, state,
             now + settings.first if settings else 0, bool(settings and settings.enabled)))
        title = {"player": "Waiting for player", "staff": "Waiting for staff", "hold": "Ticket on hold"}[state]
        ticket_event(conn, ticket, f"wait:{interaction.id}", title, {"Moderator": f"<@{interaction.user.id}>"})
    return title + (". Reminders scheduled." if settings else ". Player reminders are off."), None


def marker(ticket, job, stage):
    return f"PCL reminder • {ticket.id}/{job.cycle}/{stage}"


async def history(channel, ticket, job):
    prompt = await channel.fetch_message(job.prompt)
    if prompt.author.id != job.moderator or prompt.edited_at:
        raise TicketError("The original staff request changed.")
    notices = {}
    async for message in channel.history(limit=None, after=discord.Object(job.prompt)):
        if message.id <= job.prompt:
            continue
        if message.author.id == channel.guild.me.id:
            for stage in (1, 2):
                if pcl_ui.marked(message, marker(ticket, job, stage)):
                    notices[stage] = message
        elif not message.author.bot:
            return None
    return notices


def commit_due(conn, ticket, job):
    if (not policy().enabled or not job.allow_close or job.stage != 2 or time() < job.due
            or not job.first or not job.second or ticket.claimed_by != job.moderator
            or eligible_revision(conn, ticket) != job.revision or waiting(conn, ticket) != job):
        raise TicketError("Inactivity closure requires a current player wait and two reminders.")
    if not conn.execute("""UPDATE native_ticket_waits SET state='closing'
            WHERE ticket_id=%s AND cycle=%s AND state='player' AND stage=2""", (ticket.id, job.cycle)).rowcount:
        raise TicketError("Player wait changed.")
    ticket_event(conn, ticket, "inactive-closing", "Inactive ticket closure started",
                 {"Actor": "System", "Requested by": f"<@{job.moderator}>"})


async def process(service, guild, ticket):
    """Called by ticket recovery under the original guild guard."""
    if ticket.status != "open":
        return
    with connect() as conn:
        job = waiting(conn, ticket)
    if not job or time() < job.due:
        return
    settings = policy()
    if job.stage == 2 and not (settings.enabled and job.allow_close):
        with connect() as conn:
            stop(conn, ticket, "Reminder sequence finished. Inactivity closure disabled.")
        return
    if ticket.claimed_by != job.moderator:
        raise TicketError("Ticket assignment changed.")
    channel = await service.managed_ticket_channel(guild, ticket)
    if not channel:
        raise TicketError("Original channel unavailable.")
    await check_members(service, channel, ticket, job.started)
    await service.scan_submissions(guild, ticket, complete=True)
    notices = await history(channel, ticket, job)
    if notices is None:
        with connect() as conn:
            stop(conn, ticket, "Conversation resumed")
        return
    if any(stage not in notices or notices[stage].id != saved
           for stage, saved in enumerate((job.first, job.second), 1) if saved):
        raise TicketError("Earlier reminder unavailable.")
    with connect() as conn:
        if waiting(conn, ticket) != job:
            return
        if eligible_revision(conn, ticket) != job.revision:
            stop(conn, ticket, "Eligibility changed. Staff review required.")
            return
    if job.stage == 2:
        closing = service.store.begin_close(ticket, guild.me.id, service.config.archive_id, inactive=job)
        await service.finish_staff_close(guild, closing)
        return
    stage = job.stage + 1
    message = notices.get(stage)
    if not message:
        embed = discord.Embed(title="Signup reminder", color=discord.Color.blue(),
                              description="Staff are waiting for your reply. Please check their request above "
                                          "and respond here, even if you need more time.")
        if stage == 2 and settings.enabled and job.allow_close:
            embed.add_field(name="Response window", value=(
                f"Without a reply, this ticket may close <t:{int(time() + settings.close - settings.second)}:R>."))
        embed.set_footer(text=marker(ticket, job, stage))
        mentions = discord.AllowedMentions(users=[discord.Object(ticket.owner_id)], roles=False,
                                           everyone=False, replied_user=False)
        message = await channel.send(nonce=f"r{stage}{job.cycle}", **pcl_ui.card(
            embed, content=f"<@{ticket.owner_id}>", marker=marker(ticket, job, stage), allowed_mentions=mentions))
    # Never bunch overdue reminders together or close immediately after a late notice.
    gap = settings.second - settings.first if stage == 1 else settings.close - settings.second
    due = time() + gap
    column = "first_id" if stage == 1 else "second_id"
    with connect() as conn:
        conn.execute(f"""UPDATE native_ticket_waits SET stage=%s,{column}=%s,due=%s
            WHERE ticket_id=%s AND cycle=%s AND state='player' AND stage=%s""",
            (stage, message.id, due, ticket.id, job.cycle, job.stage))
        ticket_event(conn, ticket, f"reminder:{job.cycle}:{stage}", "Inactivity reminder issued",
                     {"Actor": "System", "Reminder": str(stage), "Message": str(message.id)})
