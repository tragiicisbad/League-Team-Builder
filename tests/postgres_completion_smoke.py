"""Run with PYTHONPATH including the root and tests, only on a disposable localhost cluster."""

import asyncio
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import discord
import psycopg

import database
import riot_integration
import ticket_completion as completion
from pcl_ratings import calculate_peak_proposal
from rating_application import RatingApplication
from test_ticketing import Category, Channel, Guild, Message, Role
from ticketing import TicketConfig, TicketError, TicketService


async def exercise(clock):
    database.setup_database()
    riot_integration.setup()
    guild = Guild()
    bot = NS(user=guild.me, get_guild=lambda _: guild)
    config = TicketConfig(guild.id, 11, 12, 13, frozenset({20}))
    service = TicketService(bot, config, Mock())
    store = service.store
    store.setup()
    owner = guild.owner.id
    database.save_player(owner, "Fixture", "Silver IV", 800, "Mid", "ADC", "Jungle")
    await service.manage_panel(NS(guild=guild, author=guild.admin), "publish")
    panel = NS(guild=guild, guild_id=guild.id, channel_id=11, message=NS(id=store.panel(guild.id)), user=guild.owner)
    await service.create(panel)
    ticket, = store.active(guild.id)
    channel = guild.channels[ticket.channel_id]
    message = Message(123, guild.owner, "https://op.gg/lol/summoners/na/Fixture-TEST")
    message.guild, message.channel = guild, channel
    channel.messages[message.id] = message
    await service.submit_message(message)
    click = NS(id=101, guild=guild, guild_id=guild.id, user=guild.staff, channel_id=channel.id)
    app = RatingApplication(guild.id, owner, service, service.is_staff, AsyncMock(return_value=True),
                            AsyncMock(return_value=True), AsyncMock(), editor=True)
    context = await app.peak_context(click, ticket)
    proposal = calculate_peak_proposal(owner, context[0], "Platinum", division="I")
    ratings = {lane.role: lane.rating for lane in proposal.lanes}

    def job():
        with database.connect() as conn:
            return completion.load(conn, ticket)

    native = RatingApplication(guild.id, owner, service, service.is_staff, app.sync_rank, app.assign, app.refresh)
    service.rating_factory = lambda _: native
    card = channel.messages[ticket.welcome_id]
    click.message = card
    check = TestCase()
    with check.assertRaises(TicketError):
        await service.verify_ticket(click)
    await app.apply(click, ticket, context, proposal, ratings, None, False)
    assert not card.control("verify").disabled
    assert "Register Your Roles" not in completion.pcl_ui.text(card)
    assert "Link Your Account" not in completion.pcl_ui.text(card)
    assert not any("accessory" in n for n in completion.pcl_ui.walk(completion.pcl_ui.components(card)))
    with check.assertRaises(TicketError):
        await service.verify_ticket(NS(**{**vars(click), "user": guild.owner}))
    with check.assertRaises(TicketError):
        await service.verify_ticket(NS(**{**vars(click), "user": guild.outsider}))
    await service.claim(click)
    ticket, = store.active(guild.id)
    with check.assertRaises(TicketError):
        await service.verify_ticket(NS(**{**vars(click), "user": guild.other_staff}))
    with patch.object(guild.staff, "roles", ()), check.assertRaises(TicketError):
        await service.verify_ticket(click)
    with database.connect() as conn:
        conn.execute("INSERT INTO ticket_review_reasons VALUES (%s, 'changed')", (ticket.id,))
    with check.assertRaises(TicketError):
        await service.verify_ticket(click)
    with database.connect() as conn:
        conn.execute("DELETE FROM ticket_review_reasons WHERE ticket_id=%s", (ticket.id,))
    app.assign.assert_not_awaited()
    app.assign.side_effect = TicketError("Verified role unavailable")
    with check.assertRaises(TicketError):
        await service.verify_ticket(click)
    app.assign.side_effect = None
    assert job() is None
    guild.owner.roles = (Role(999, "Verified"),)
    await completion.tick(service, guild)
    assert job() is None
    click.response = NS(defer=AsyncMock())
    click.followup = NS(send=AsyncMock())
    entered, release = asyncio.Event(), asyncio.Event()

    async def assign_once(member, actor):
        entered.set()
        await release.wait()
        return False  # The role already exists. Reconcile the incomplete ticket once.

    app.assign.side_effect = assign_once
    first = asyncio.create_task(service.ticket_view.verify.callback(click))
    try:
        await asyncio.wait_for(entered.wait(), 10)
        with check.assertRaisesRegex(TicketError, "in progress"):
            await service.verify_ticket(click)
    finally:
        release.set()
        await first
    assert click.followup.send.await_args.args[0] == "Verification complete."
    assert card.control("verify").disabled
    assert "Automatic closure <t:" in completion.pcl_ui.text(card)
    with check.assertRaises(TicketError):
        await service.verify_ticket(click)
    assert app.assign.await_count == 2  # failed attempt and successful retry
    assert job().deadline == clock.return_value + 300
    # Simulate a crash after sending but before saving the confirmation id.
    send = channel.send

    async def interrupted(**kwargs):
        await send(**kwargs)
        raise OSError("lost acknowledgement")

    with patch.object(channel, "send", side_effect=interrupted):
        await completion.tick(service, guild)
    assert not job().message_id
    service = TicketService(bot, config, Mock())
    service.store.setup()
    clock.return_value += 61
    await completion.tick(service, guild)
    assert job().message_id
    click.message = channel.messages[job().message_id]
    assert sum(completion.pcl_ui.marked(m, completion.marker(ticket))
               for m in channel.messages.values()) == 1
    check = TestCase()
    with store.guard(guild.id), check.assertRaises(TicketError):
        await completion.control(click, service, "cancel")
    await completion.control(click, service, "cancel")
    clock.return_value += 500
    service = TicketService(bot, config, Mock())
    await completion.tick(service, guild)
    assert job().state == "cancelled" and channel.id in guild.channels
    assert "Automatic closure cancelled" in completion.pcl_ui.text(card)
    click.id = 102
    await completion.control(click, service, "resume")
    assert job().deadline == clock.return_value + 300
    clock.return_value += 299
    await completion.tick(service, guild)
    assert not store.close_job(ticket)
    clock.return_value += 1
    with database.connect() as conn:
        conn.execute("INSERT INTO ticket_review_reasons VALUES (%s, 'fixture hold')", (ticket.id,))
    await completion.tick(service, guild)
    assert not store.close_job(ticket)
    with database.connect() as conn:
        conn.execute("DELETE FROM ticket_review_reasons WHERE ticket_id=%s AND reason='fixture hold'", (ticket.id,))
    clock.return_value += 61
    service = TicketService(bot, config, Mock())
    with patch.object(service, "save_transcript", side_effect=TicketError("archive unavailable")):
        await completion.tick(service, guild)
    assert job().state == "closing", job()
    assert channel.id in guild.channels and not guild.channels[13].uploads
    channel.delete_failure = True
    with store.guard(guild.id), check.assertRaises(TicketError):
        await service.restore(guild, store.active(guild.id)[0])
    assert store.close_job(ticket).status == "deleting"
    assert len(guild.channels[13].uploads) == 1 and channel.id in guild.channels
    await service.create(panel)
    replacement, = store.active(guild.id)
    channel.delete_failure = False
    restarted = TicketService(bot, config, Mock())
    closed, = store.pending_deletions(guild.id)
    with store.guard(guild.id):
        await restarted.finish_staff_close(guild, closed)
    await completion.tick(restarted, guild)
    assert channel.id not in guild.channels and replacement.channel_id in guild.channels
    assert len(guild.channels[13].uploads) == 1 and job().state == "deleted"
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) FROM ticket_activity WHERE title='Automatic closure completed'").fetchone() == (1,)
    print("PostgreSQL verification countdown, recovery and guarded deletion passed")


if __name__ == "__main__":
    schema = "completion_" + uuid4().hex
    local = "host=127.0.0.1 port=55471 dbname=postgres user=fixture"
    with psycopg.connect(local, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = local + f" options=-csearch_path={schema}"
            with (patch.object(discord, "TextChannel", Channel), patch.object(discord, "CategoryChannel", Category),
                  patch.object(completion, "time", return_value=1800000000) as clock):
                asyncio.run(exercise(clock))
        finally:
            conn.execute(f"DROP SCHEMA {schema} CASCADE")
