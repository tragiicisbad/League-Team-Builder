"""Verified signup completion. Only a new staff verification can create a job."""

import asyncio
from dataclasses import dataclass
import json
from time import time

import discord
import pcl_ui
import psycopg

from database import connect
from pcl_ratings import normalized_preference
from rating_review import changes, label
from ticket_intake import ticket_event


class TicketError(Exception):
    """A ticket operation that can be explained to a Discord user."""


DELAY = 300


def setup(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS native_ticket_completion (
        ticket_id BIGINT PRIMARY KEY REFERENCES native_tickets(id),
        guild_id BIGINT NOT NULL, channel_id BIGINT NOT NULL, owner_id BIGINT NOT NULL,
        welcome_id BIGINT NOT NULL, moderator BIGINT NOT NULL, review_key TEXT NOT NULL,
        summary TEXT NOT NULL, verified_at DOUBLE PRECISION NOT NULL, deadline DOUBLE PRECISION NOT NULL,
        message_id BIGINT, last_interaction BIGINT, state TEXT NOT NULL DEFAULT 'scheduled', dirty BOOLEAN NOT NULL DEFAULT TRUE,
        generation INTEGER NOT NULL DEFAULT 0, retry_at DOUBLE PRECISION NOT NULL DEFAULT 0,
        failures INTEGER NOT NULL DEFAULT 0, reason TEXT NOT NULL DEFAULT 'Verification complete'
    )""")
    columns = conn.execute("SELECT * FROM native_ticket_completion LIMIT 0").description
    if "last_interaction" not in {column[0] for column in columns}:
        conn.execute("ALTER TABLE native_ticket_completion ADD COLUMN IF NOT EXISTS last_interaction BIGINT")
    conn.execute("""CREATE INDEX IF NOT EXISTS native_completion_due
        ON native_ticket_completion(guild_id, state, deadline)""")


def schedule(conn, ticket, actor, player, review_key, *, returning=False):
    now = time()
    summary = {k: player[k] for k in ("rating", "role_ratings", "primary_role", "secondary_role")}
    if returning:
        summary["returning"] = True
    inserted = conn.execute("""INSERT INTO native_ticket_completion
        (ticket_id,guild_id,channel_id,owner_id,welcome_id,moderator,review_key,summary,verified_at,deadline)
        SELECT id,guild_id,channel_id,owner_id,welcome_id,%s,%s,%s,%s,%s FROM native_tickets
        WHERE id=%s AND kind='signup' AND status='open' AND welcome_id IS NOT NULL
        AND channel_id IS NOT NULL ON CONFLICT DO NOTHING""",
        (actor, review_key, json.dumps(summary), now, now + DELAY, ticket.id)).rowcount
    if returning and not inserted:
        raise TicketError("This ticket already has a completion record. Close it manually and open a new ticket.")
    if inserted:
        ticket_event(conn, ticket, "auto-scheduled", "Automatic closure scheduled",
                     {"Verified by": f"<@{actor}>", "Deadline": f"<t:{int(now + DELAY)}:R>"})


@dataclass(frozen=True)
class Job:
    moderator: int
    review_key: str
    summary: str
    deadline: float
    message_id: int | None
    state: str
    dirty: bool
    generation: int
    verified_at: float


def load(conn, ticket):
    row = conn.execute("""SELECT moderator,review_key,summary,deadline,message_id,state,dirty,generation,verified_at
        FROM native_ticket_completion WHERE ticket_id=%s AND guild_id=%s AND owner_id=%s
        AND channel_id=%s AND welcome_id=%s""",
        (ticket.id, ticket.guild_id, ticket.owner_id, ticket.channel_id, ticket.welcome_id)).fetchone()
    return Job(*row) if row else None


def supersede(conn, ticket, reason, actor=None):
    if conn.execute("""UPDATE native_ticket_completion SET state='superseded',reason=%s,dirty=FALSE
            WHERE ticket_id=%s AND state IN ('scheduled','cancelled')""", (reason, ticket.id)).rowcount:
        ticket_event(conn, ticket, "auto-superseded", "Automatic closure superseded",
                     {"Reason": reason, "Actor": f"<@{actor}>" if actor else "System"})


def commit_due(conn, ticket, job):
    # Called inside begin_close, after Discord checks, under the same guild guard.
    from rating_application import fingerprint, snapshot

    current = load(conn, ticket)
    if (current != job or not job.message_id or job.dirty or job.state != "scheduled"
            or time() < job.deadline):
        raise TicketError("Countdown changed or confirmation is pending.")
    context = snapshot(conn, ticket.owner_id, ticket, editor=True)
    import return_state
    if (return_state.blocked(conn, ticket.guild_id, ticket.owner_id) or fingerprint(context) != job.review_key or context[0]["conflicts"]
            or context[0]["verified_by"] != job.moderator
            or conn.execute("SELECT 1 FROM pending_rating_sync WHERE discord_id=%s",
                            (ticket.owner_id,)).fetchone()
            or not conn.execute("""SELECT 1 FROM ticket_ratings r JOIN ticket_intake i USING(ticket_id)
                WHERE r.ticket_id=%s AND r.revision=i.revision""", (ticket.id,)).fetchone()):
        raise TicketError("Registration, ratings or review changed. Staff review required.")
    if not conn.execute("""UPDATE native_ticket_completion SET state='closing'
            WHERE ticket_id=%s AND state='scheduled' AND generation=%s AND deadline<=%s""",
            (ticket.id, job.generation, time())).rowcount:
        raise TicketError("The countdown changed.")
    ticket_event(conn, ticket, "auto-closing", "Automatic closure started",
                 {"Actor": "System", "Verified by": f"<@{job.moderator}>"})


def marker(ticket):
    return f"PCL verification • Ticket #{ticket.id}"


def confirmation(ticket, job):
    data = json.loads(job.summary)
    embed = discord.Embed(title="✅ Verification Complete", color=discord.Color.blue(),
        description="Welcome to **Prim Customs League**!\n\nYour registration and verification are complete. "
                    "You’re now eligible to play in PCL games.")
    if data.get("returning"):
        embed.title = "✅ Welcome Back to PCL!"
        embed.description = ("Your return has been approved. Your registration and match history have been "
                             "preserved. You’re now eligible to play in PCL games.")
    embed.add_field(name="Current Ratings" if data.get("returning") else "Your Assigned Ratings", inline=False,
                    value=f"Overall — {label(data['rating'])}\n" + changes({}, data["role_ratings"]))
    for key in ("primary_role", "secondary_role"):
        embed.add_field(name=key.replace("_", " ").title(), value=normalized_preference(data[key]) or "None")
    notice = (f"This ticket will automatically close <t:{int(job.deadline)}:R>."
              if job.state == "scheduled" else "Staff cancelled automatic closure. This ticket will stay open.")
    embed.add_field(name="Ticket status", inline=False, value=notice +
                    "\nPlease tell staff before the ticket closes if any rating or registration detail looks incorrect.")
    return embed.set_footer(text=marker(ticket))


class CompletionView(discord.ui.View):
    def __init__(self, service, cancelled=None):
        super().__init__(timeout=None)
        self.service = service
        if cancelled is not None:
            self.remove_item(self.cancel if cancelled else self.resume)

    @discord.ui.button(label="Cancel Auto-Close", custom_id="pcl:completion:cancel")
    async def cancel(self, interaction, button):
        await self.service.run_action(interaction, control, self.service, "cancel")

    @discord.ui.button(label="Resume Auto-Close", custom_id="pcl:completion:resume", style=discord.ButtonStyle.primary)
    async def resume(self, interaction, button):
        await self.service.run_action(interaction, control, self.service, "resume")

    @discord.ui.button(label="Close Now", custom_id="pcl:completion:close", style=discord.ButtonStyle.danger)
    async def close_now(self, interaction, button):
        await self.service.run_action(interaction, control, self.service, "close")


async def control(interaction, service, action, *, selected=None, expected_job=None):
    from ticketing import CloseConfirmation

    guild = service.guild_for(interaction)
    actor = interaction.user.id
    with service.store.guard(guild.id):
        if selected:
            ticket = await service.dashboard_ticket(interaction, selected)
            channel_id = ticket.channel_id
            message_id = expected_job.message_id
        else:
            channel_id, message_id = interaction.channel_id, interaction.message.id
        matches = service.store.find("guild_id=%s AND channel_id=%s", guild.id, channel_id)
        if not matches:
            raise TicketError("This ticket is no longer active.")
        ticket = matches[0]
        await service.authorize_close(guild, actor, ticket)
        channel = await service.managed_ticket_channel(guild, ticket)
        if not channel or service.store.departure_state(ticket) in ("pending", "deleting"):
            raise TicketError("This ticket is unavailable.")
        with connect() as conn:
            job = load(conn, ticket)
        if selected:
            if not job or not message_id or job != expected_job:
                raise TicketError("The countdown changed. Refresh before continuing.")
            check_message(service, await channel.fetch_message(message_id), ticket)
        # A visible button may arrive before recovery checkpoints a lost send.
        # Only adopt the bot-authored marker from the original managed channel.
        if job and not job.message_id and job.state == "scheduled" and job.dirty:
            message = await channel.fetch_message(message_id)
            check_message(service, message, ticket)
            with connect() as conn:
                conn.execute("""UPDATE native_ticket_completion SET message_id=%s
                    WHERE ticket_id=%s AND message_id IS NULL AND state='scheduled' AND dirty""",
                    (message.id, ticket.id))
        with connect() as conn:
            job = load(conn, ticket)
            if (not job or job.message_id != message_id
                    or job.state not in ("scheduled", "cancelled")):
                raise TicketError("This confirmation is out of date.")
            if action == "close":
                return ("Close and delete this ticket after private archival?",
                        CloseConfirmation(service, ticket, actor))
            cancel = action == "cancel"
            if (job.state == "scheduled") != cancel:
                raise TicketError("The countdown has already changed.")
            state = "cancelled" if cancel else "scheduled"
            deadline = job.deadline if cancel else time() + DELAY
            # Discord interaction snowflakes let us reject delayed duplicate
            # clicks even after the opposite action has restored the old state.
            if not conn.execute("""UPDATE native_ticket_completion SET state=%s,deadline=%s,
                    last_interaction=%s,dirty=TRUE,generation=generation+1,retry_at=0
                    WHERE ticket_id=%s AND generation=%s AND state=%s
                    AND (last_interaction IS NULL OR last_interaction<%s)""",
                    (state, deadline, interaction.id, ticket.id, job.generation, job.state, interaction.id)).rowcount:
                raise TicketError("The countdown changed.")
            title = "Automatic closure cancelled" if cancel else "Automatic closure resumed"
            ticket_event(conn, ticket, f"auto-{action}:{job.generation}", title,
                         {"Moderator": f"<@{actor}>", "Previous": job.state, "Updated": state})
            updated = load(conn, ticket)
        try:
            await render(service, channel, ticket, updated)
            await service.refresh(guild, channel, ticket)
        except (TicketError, discord.HTTPException, psycopg.Error, OSError):
            # The durable decision already committed. Recovery retries the edit.
            return title + ". The ticket message update is pending.", None
        return title + ".", None


def check_private(service, channel, ticket):
    guild = channel.guild
    allowed = {guild.me.id, ticket.owner_id, *service.config.support_ids}
    if (channel.permissions_for(guild.default_role).view_channel
            or any(overwrite.view_channel and target.id not in allowed
                   for target, overwrite in channel.overwrites.items())):
        raise TicketError("Check private ticket access before completion.")


async def render(service, channel, ticket, job):
    check_private(service, channel, ticket)
    embed = confirmation(ticket, job)
    view = CompletionView(service, job.state == "cancelled")
    if job.message_id:
        message = await channel.fetch_message(job.message_id)
    else:
        message = await service.find_message(channel, None, marker(ticket))
        if not message and job.deadline <= time():
            # Never deliver an expired first notice and immediately delete it.
            # Give the player a fresh window after a prolonged delivery outage.
            with connect() as conn:
                conn.execute("""UPDATE native_ticket_completion SET deadline=%s
                    WHERE ticket_id=%s AND generation=%s AND message_id IS NULL""",
                    (time() + DELAY, ticket.id, job.generation))
                job = load(conn, ticket)
                ticket_event(conn, ticket, "auto-delayed", "Automatic closure rescheduled",
                             {"Actor": "System", "Reason": "First confirmation delayed",
                              "Deadline": f"<t:{int(job.deadline)}:R>"})
            embed = confirmation(ticket, job)
    if message:
        check_message(service, message, ticket)
        await message.edit(**pcl_ui.card(embed, view, marker=marker(ticket), edit=True))
    else:
        # Discord enforces the nonce for recent sends. A bot-only marker covers
        # recovery beyond that window after a lost send acknowledgement.
        message = await channel.send(nonce=f"v{ticket.channel_id}", **pcl_ui.card(embed, view, marker=marker(ticket)))
    with connect() as conn:
        conn.execute("""UPDATE native_ticket_completion SET message_id=%s,dirty=FALSE,retry_at=0
            WHERE ticket_id=%s AND generation=%s AND state=%s""",
            (message.id, ticket.id, job.generation, job.state))


def check_message(service, message, ticket):
    if message.author.id != service.bot.user.id or not pcl_ui.marked(message, marker(ticket)):
        raise TicketError("Verification confirmation identity changed.")


async def process(service, guild, ticket):
    with connect() as conn:
        job = load(conn, ticket)
    if not job or ticket.status != "open":
        raise TicketError("The original ticket changed.")
    if job.state not in ("scheduled", "cancelled"):
        return
    channel = await service.managed_ticket_channel(guild, ticket)
    if channel is None or service.store.departure_state(ticket) in ("pending", "deleting"):
        raise TicketError("Ticket unavailable or departure pending.")
    check_private(service, channel, ticket)
    if not channel.permissions_for(guild.me).read_message_history:
        raise TicketError("Cannot verify ticket history.")
    summary = json.loads(job.summary)
    if job.dirty:
        if not job.message_id:
            refreshed = await service.refresh(guild, channel, ticket)
            if refreshed.welcome_id != ticket.welcome_id:
                raise TicketError("The original checklist changed.")
        if summary.get("returning"):
            import return_roles
            return_roles.confirm(await guild.fetch_member(ticket.owner_id), summary)
            with connect() as conn:
                if load(conn, ticket) != job:
                    raise TicketError("Completion changed during refresh.")
        await render(service, channel, ticket, job)
        return
    if job.state != "scheduled" or time() < job.deadline:
        return
    welcome = await channel.fetch_message(ticket.welcome_id)
    if welcome.author.id != service.bot.user.id or not pcl_ui.marked(welcome, ticket.marker):
        raise TicketError("The original checklist changed.")
    check_message(service, await channel.fetch_message(job.message_id), ticket)
    await service.scan_submissions(guild, ticket, complete=True)
    member = await guild.fetch_member(ticket.owner_id)
    if (member.id != ticket.owner_id or member.bot or not discord.utils.get(member.roles, name="Verified")
            or (getattr(member, "joined_at", None) and member.joined_at.timestamp() > job.verified_at)):
        raise TicketError("Member verification needs review.")
    if summary.get("returning"):
        import return_roles
        return_roles.confirm(member, summary)
    channel = await service.managed_ticket_channel(guild, ticket)
    if not channel:
        raise TicketError("The original channel is unavailable.")
    check_private(service, channel, ticket)
    closing = service.store.begin_close(ticket, guild.me.id, service.config.archive_id, automatic=job)
    await service.finish_staff_close(guild, closing)


async def tick(service, guild):
    candidates = service.store.find("""guild_id=%s AND EXISTS (
        SELECT 1 FROM native_ticket_completion j WHERE j.ticket_id=native_tickets.id
        AND j.guild_id=native_tickets.guild_id AND retry_at<=%s AND
        (dirty OR (state='scheduled' AND deadline<=%s)))""", guild.id, time(), time())
    for candidate in candidates:
        try:
            with service.store.guard(guild.id):
                ticket, = service.store.find("id=%s AND guild_id=%s", candidate.id, guild.id)
                try:
                    await process(service, guild, ticket)
                except (TicketError, discord.HTTPException, psycopg.Error, OSError) as exc:
                    with connect() as conn:
                        if conn.execute("""UPDATE native_ticket_completion SET retry_at=%s,failures=failures+1
                                WHERE ticket_id=%s AND state IN ('scheduled','cancelled')""",
                                (time() + 60, ticket.id)).rowcount:
                            ticket_event(conn, ticket, f"auto-blocked:{type(exc).__name__}",
                                         "Automatic closure blocked", {"Actor": "System",
                                         "Check": str(exc) if isinstance(exc, TicketError) else type(exc).__name__},
                                         notify=True)
        except TicketError:
            continue  # Another worker or moderator holds the guild guard.


async def recover(service):
    await service.bot.wait_until_ready()
    while not service.bot.is_closed():
        try:
            guild = service.bot.get_guild(service.config.guild_id)
            if guild and service.bot.is_ready():
                await tick(service, guild)
        except Exception as exc:
            service.error_message(exc)
        await asyncio.sleep(5)
