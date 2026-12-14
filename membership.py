"""Membership observations for active rankings. Player history stays in players."""

import asyncio
import logging

import discord
import psycopg

from database import connect
from ticket_activity import deliver_activity, record_event


async def is_present(guild, discord_id):
    try:
        await guild.fetch_member(discord_id)
    except discord.NotFound as exc:
        if exc.code == 10007:  # Discord Unknown Member, not Unknown Guild or channel.
            return False
        raise
    return True


def has_player(discord_id):
    with connect() as conn:
        return conn.execute("SELECT 1 FROM players WHERE discord_id = %s", (discord_id,)).fetchone() is not None


def observe(guild_id, discord_id, present, player, has_tickets):
    with connect() as conn:
        previous = conn.execute("SELECT present FROM pcl_membership WHERE guild_id = %s AND discord_id = %s",
                                (guild_id, discord_id)).fetchone()
        generation = conn.execute("""INSERT INTO pcl_membership (guild_id, discord_id, present) VALUES (%s, %s, %s)
            ON CONFLICT (guild_id, discord_id) DO UPDATE SET checked_at = CURRENT_TIMESTAMP,
                generation = pcl_membership.generation + CASE WHEN pcl_membership.present <> EXCLUDED.present THEN 1 ELSE 0 END,
                present = EXCLUDED.present RETURNING generation""", (guild_id, discord_id, present)).fetchone()[0]
        if not present:
            record_event(conn, f"membership:{guild_id}:{discord_id}:{generation}:left", guild_id, "Player left server", {
                "Player": f"<@{discord_id}> (`{discord_id}`)",
                "Leaderboard": "Excluded from active rankings; player history retained" if player else "No player record",
                "Tickets": "Departure cleanup queued; see ticket outcomes" if has_tickets else "No managed ticket to clean up",
                "Reason": "Discord confirmed that the member left the configured guild",
            })
        return (previous[0] if previous else True) != present


def candidates(guild_id, ticket_owners, deferred):
    with connect() as conn:
        # Batch confirmed candidates from player records, plus native-ticket owners.
        return [row[0] for row in conn.execute("""SELECT candidate.discord_id FROM (
            SELECT discord_id FROM players UNION SELECT unnest(%s::bigint[])
        ) candidate LEFT JOIN pcl_membership m ON m.guild_id = %s AND m.discord_id = candidate.discord_id
        WHERE NOT (candidate.discord_id = ANY(%s::bigint[]))
        ORDER BY m.checked_at NULLS FIRST, candidate.discord_id LIMIT 10""", (ticket_owners, guild_id, deferred)).fetchall()]


class MembershipMonitor:
    def __init__(self, bot, guild_id, ticket_service, refresh):
        self.bot = bot
        self.guild_id = guild_id
        self.ticket_service = ticket_service
        self.refresh = refresh
        self.lock = asyncio.Lock()
        self.refresh_pending = True
        self.deferred = {}

    async def check(self, guild, discord_id):
        if guild is None or guild.id != self.guild_id or guild.unavailable:
            return
        async with self.lock:
            try:
                service = self.ticket_service()
                tickets = service.departure_tickets(guild.id, discord_id) if service else []
                player = has_player(discord_id)
                if not tickets and not player:
                    return
                present = await is_present(guild, discord_id)
                if observe(guild.id, discord_id, present, player, bool(tickets)) and player:
                    self.refresh_pending = True
                if tickets:
                    await service.handle_membership(guild, tickets, present)
            except (discord.HTTPException, psycopg.Error) as exc:
                self.deferred[discord_id] = asyncio.get_running_loop().time() + 300
                logging.warning("Membership observation pending (%s)", type(exc).__name__)

    async def flush(self, guild):
        if self.refresh_pending:
            self.refresh_pending = False
            try:
                if await self.refresh(guild) is False:
                    self.refresh_pending = True
            except Exception:
                self.refresh_pending = True
                logging.exception("Membership leaderboard refresh pending")
        await deliver_activity(guild)

    async def run(self):
        await self.bot.wait_until_ready()
        while not self.bot.is_closed():
            guild = self.bot.get_guild(self.guild_id)
            if guild is not None and not guild.unavailable and self.bot.is_ready():
                try:
                    service = self.ticket_service()
                    owners = service.departure_owners(guild.id) if service else []
                    now = asyncio.get_running_loop().time()
                    self.deferred = {uid: until for uid, until in self.deferred.items() if until > now}
                    for discord_id in candidates(guild.id, owners, list(self.deferred)):
                        await self.check(guild, discord_id)
                        await asyncio.sleep(0.5)
                    await self.flush(guild)
                except psycopg.Error as exc:
                    logging.warning("Membership reconciliation pending (%s)", type(exc).__name__)
            await asyncio.sleep(120)
