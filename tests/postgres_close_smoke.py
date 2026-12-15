"""Explicit localhost-only acceptance check. Run with the repo root and tests/ on sys.path."""

import asyncio
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

import discord
import psycopg

import database
import riot_integration
from test_ticketing import Category, Channel, Guild, Message
from ticketing import TicketConfig, TicketError, TicketService, TicketStore


async def exercise():
    database.setup_database()
    riot_integration.setup()
    guild = Guild()
    config = TicketConfig(guild.id, 11, 12, 13, frozenset({20}))
    bot = NS(user=guild.me, get_guild=lambda _: guild)
    service = TicketService(bot, config, Mock())
    store = service.store
    store.setup()
    owner = guild.owner.id
    database.save_player(owner, "Fixture", "Silver IV", 800, "Mid", "ADC", "Jungle")
    with database.connect() as conn:
        conn.execute("UPDATE players SET season_rating_change=200, wins=4, losses=2 WHERE discord_id=%s", (owner,))
    before = database.get_player(owner)
    await service.manage_panel(NS(guild=guild, author=guild.admin), "publish")
    panel = NS(guild=guild, guild_id=guild.id, channel_id=11, message=NS(id=store.panel(guild.id)), user=guild.owner)
    await service.create(panel)
    ticket = store.active(guild.id)[0]
    channel = guild.channels[ticket.channel_id]
    message = Message(123, guild.owner, "https://op.gg/lol/summoners/na/Fixture-TEST")
    message.guild, message.channel = guild, channel
    channel.messages[message.id] = message
    await service.submit_message(message)
    await service.verification_completed(guild.id, owner, guild.staff.id)
    click = NS(id=100, guild=guild, guild_id=guild.id, user=guild.staff, channel_id=channel.id,
               message=channel.messages[ticket.welcome_id])
    await service.claim(click)
    _, menu = await service.open_management(click)
    _, stale = await service.open_management(click)
    click.id += 1
    await service.manage_ticket(click, menu, "assign", guild.other_staff.id)
    with TestCase().assertRaises(TicketError):
        await service.manage_ticket(click, stale, "unclaim")
    click.user = guild.other_staff
    _, menu = await service.open_management(click)
    click.id += 1
    await service.manage_ticket(click, menu, "rename", "signup-reviewed")
    assert channel.name == "signup-reviewed"
    _, menu = await service.open_management(click)
    click.id += 1
    await service.manage_ticket(click, menu, "unclaim")
    assert store.active(guild.id)[0].claimed_by is None
    click.user = guild.staff
    channel.delete_failure = True
    with TestCase().assertRaisesRegex(TicketError, "pending"):
        await service.close(click, ticket, "Private fixture reason")
    assert store.close_job(ticket).status == "deleting"
    assert len(guild.channels[13].uploads) == 1 and channel.id in guild.channels
    assert not store.active(guild.id)
    await service.create(panel)
    replacement = store.active(guild.id)[0]
    restarted = TicketService(bot, config, Mock(), TicketStore())
    restarted.store.setup()
    closed, = restarted.store.pending_deletions(guild.id)
    channel.delete_failure = False
    with restarted.store.guard(guild.id):
        await restarted.finish_staff_close(guild, closed)
    assert channel.id not in guild.channels and replacement.channel_id in guild.channels
    assert not store.pending_deletions(guild.id)
    assert len(guild.channels[13].uploads) == 1
    assert database.get_player(owner) == before
    assert closed.closed_by == guild.staff.id and closed.closed_at
    assert store.close_job(ticket).status == "deleted"
    with database.connect() as conn:
        assert conn.execute("SELECT verified_by FROM ticket_intake WHERE ticket_id=%s", (ticket.id,)).fetchone() == (guild.staff.id,)
        assert conn.execute("SELECT count(*) FROM ticket_profiles WHERE ticket_id=%s", (ticket.id,)).fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM ticket_activity WHERE title='Ticket deleted'").fetchone() == (1,)
        for title in ("Ticket claimed", "Ticket reassigned", "Ticket renamed", "Ticket unclaimed", "Staff confirmed closure"):
            assert conn.execute("SELECT count(*) FROM ticket_activity WHERE title=%s", (title,)).fetchone() == (1,)
    assert "Private fixture reason" not in guild.channels[13].uploads[0]
    print("PostgreSQL staff management, closure and restart checks passed")


if __name__ == "__main__":
    schema = "close_" + uuid4().hex
    local = "host=127.0.0.1 port=55471 dbname=postgres user=fixture"
    with psycopg.connect(local, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = local + f" options=-csearch_path={schema}"
            with patch.object(discord, "TextChannel", Channel), patch.object(discord, "CategoryChannel", Category):
                asyncio.run(exercise())
        finally:
            conn.execute(f"DROP SCHEMA {schema} CASCADE")
