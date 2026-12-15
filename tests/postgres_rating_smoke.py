"""Run explicitly with a disposable local PostgreSQL cluster. Never use the bot DSN."""

import asyncio
import threading

import discord
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import psycopg

import database
import riot_integration
from pcl_ratings import calculate_peak_proposal
from rating_application import RatingApplication
from ticketing import TicketError, TicketStore


async def exercise_preview(store, tickets, guild, staff):
    from test_peak_dispatch import Preview

    for owner, label in ((301, "Apply Ratings"), (302, "Apply & Verify"),
                         (303, "Apply Ratings"), (304, "Apply & Verify")):
        database.save_player(owner, "Fixture", "Iron IV", 0, "Mid", "Fill", "ADC")
        ticket = store.update(store.reserve(10, owner), f"status='open',channel_id={owner},welcome_id={owner+1000}")
        member = NS(id=owner, bot=False)
        server = NS(id=guild.id, fetch_member=AsyncMock(side_effect=lambda uid: member if uid == owner else staff))
        click = NS(guild=server, user=staff, channel_id=owner, id=owner)
        rank, assign = AsyncMock(return_value=True), AsyncMock()
        app = RatingApplication(10, owner, tickets, lambda actor: actor.id == 55, rank, assign, AsyncMock())
        initial = await app.peak_context(click, ticket)
        context = await app.submit_opgg(click, ticket, initial, f"https://op.gg/lol/summoners/na/Fixture{owner}-NA1")
        preview = Preview(app, ticket, context, server)
        await preview.select()
        verify = label == "Apply & Verify"
        interrupted = owner >= 303
        if interrupted:
            rank.side_effect = discord.Forbidden(NS(status=403, reason="fixture"), "missing permission")
        entered, release = asyncio.Event(), threading.Event()
        loop = asyncio.get_running_loop()
        prepare = app.prepare

        def slow_prepare(*args):
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(5), "PostgreSQL work blocked the interaction loop"
            return prepare(*args)

        with patch.object(app, "prepare", slow_prepare):
            first = preview.dispatch(label)
            try:
                await asyncio.wait_for(entered.wait(), timeout=5)
                assert first.response.is_done()
                second = preview.dispatch(label)
                await asyncio.sleep(0)
                assert second.response.is_done()
                second.followup.send.assert_awaited_once()
                assert second.followup.send.await_args.kwargs["ephemeral"]
            finally:
                release.set()
            await preview.wait()
        rank.assert_awaited_once_with(member, 2420)
        assert database.get_player(owner)["rating"] == 2420
        if interrupted:
            assert "Ratings saved" in first.followup.send.await_args.args[0]
            assert first.followup.send.await_args.kwargs["ephemeral"]
            with database.connect() as conn:
                version = conn.execute("SELECT xmin::text FROM players WHERE discord_id=%s", (owner,)).fetchone()
            rank.side_effect = None
            preview.view.stop()
            retry = RatingApplication(10, owner, tickets, app.staff_check, rank, assign, AsyncMock())
            reopened = Preview(retry, ticket, await retry.peak_context(click, ticket), server)
            first = reopened.dispatch("Retry Discord Sync")
            await reopened.wait()
            with database.connect() as conn:
                assert version == conn.execute("SELECT xmin::text FROM players WHERE discord_id=%s", (owner,)).fetchone()
        first.edit_original_response.assert_awaited_once()
        assert "Ratings saved" in str(first.edit_original_response.await_args.kwargs["view"].to_components())
        assert assign.await_count == int(verify)
        with database.connect() as conn:
            assert conn.execute("SELECT count(*) FROM native_ticket_completion WHERE ticket_id=%s",
                                (ticket.id,)).fetchone() == (int(verify),)
        store.update(ticket, "status='closed'")


async def exercise():
    check = TestCase()
    database.setup_database()
    riot_integration.setup()
    with database.connect() as conn:
        conn.execute("""CREATE TABLE ticket_ratings (ticket_id BIGINT PRIMARY KEY, peak TEXT,
                     ratings TEXT NOT NULL, revision INTEGER NOT NULL)""")
    store = TicketStore()
    store.setup()
    database.setup_database()
    store.setup()
    database.save_player(123, "Fixture", "Silver IV", 800, "Mid", "ADC", "Jungle")
    with database.connect() as conn:
        conn.execute("UPDATE players SET season_rating_change=210,wins=9,losses=8,coins=75")
    staff = NS(id=55, bot=False)
    member = NS(id=123, bot=False)
    guild = NS(id=10, fetch_member=AsyncMock(side_effect=lambda uid: member if uid == 123 else staff))
    click = NS(guild=guild, user=staff, channel_id=33, id=101)
    rank, assign, refresh = AsyncMock(return_value=True), AsyncMock(), AsyncMock()
    tickets = NS(config=NS(guild_id=10), store=store, channel=AsyncMock(), signup_saved=AsyncMock(),
                 refresh=AsyncMock())

    def application(editor=True):
        return RatingApplication(10, 123, tickets, lambda actor: actor.id == 55, rank, assign, refresh, editor=editor)

    app = application()
    first = await app.peak_context(click, None)
    assert first[0]["approved"] is None
    proposal = calculate_peak_proposal(123, first[0], "Platinum", division="I")
    ratings = {lane.role: lane.rating for lane in proposal.lanes}
    args = (click, None, first, proposal, ratings, None, False)
    with patch("rating_application.record_event", side_effect=psycopg.Error("rollback")):
        with check.assertRaises(psycopg.Error):
            await app.apply(*args)
    assert first == await app.peak_context(click, None)
    with store.guard(10), check.assertRaises(TicketError):
        await app.apply(*args)
    await app.apply(*args)
    rank.assert_awaited_once_with(member, 1800)
    refresh.assert_awaited_once_with(member)
    assign.assert_not_awaited()
    with check.assertRaises(TicketError):
        await app.apply(*args)
    player = database.get_player(123)
    assert player["role_ratings"] == ratings and player["rating"] == 1800
    assert (player["wins"], player["losses"], player["coins"], player["season_rating_change"]) == (9, 8, 75, 210)
    ticket = store.update(store.reserve(10, 123), "status='open',channel_id=33,welcome_id=44")
    app = application(False)
    context = await app.peak_context(click, ticket)
    with check.assertRaises(ValueError):
        await app.apply(click, ticket, context, proposal, ratings, None, True)
    with database.connect() as conn:
        conn.execute("INSERT INTO ticket_intake(ticket_id) VALUES (%s)", (ticket.id,))
        conn.execute("""INSERT INTO ticket_profiles VALUES (%s,'fixture','fixture',
            'https://op.gg/lol/summoners/na/Fixture-TEST','na','Fixture','TEST',99,now())""", (ticket.id,))
    context = await app.peak_context(click, ticket)
    with database.connect() as conn:
        conn.execute("UPDATE ticket_intake SET revision=revision+1")
    with check.assertRaises(TicketError):
        await app.apply(click, ticket, context, proposal, ratings, None, True)
    context = await app.peak_context(click, ticket)
    assign.side_effect = TicketError("missing role")
    with check.assertRaisesRegex(TicketError, "Ratings saved"):
        await app.apply(click, ticket, context, proposal, ratings, None, True)
    with database.connect() as conn:
        version = conn.execute("SELECT xmin::text FROM players").fetchone()
        assert conn.execute("SELECT verified_by FROM ticket_intake").fetchone() == (None,)
        assert conn.execute("SELECT count(*) FROM native_ticket_completion").fetchone() == (0,)
    assign.side_effect = None
    restarted = application()
    pending = await restarted.peak_context(click, ticket)
    assert pending[0]["retry"]
    await restarted.apply(click, ticket, pending, None, {}, None, True)
    tickets.signup_saved.assert_awaited_once_with(123)
    assign.return_value = False  # Discord already has Verified after the retry.
    await restarted.verify_only(click)
    with database.connect() as conn:
        assert conn.execute("SELECT xmin::text FROM players").fetchone() == version
        assert conn.execute("SELECT verified_by FROM ticket_intake").fetchone() == (55,)
        assert conn.execute("SELECT ticket_id, deadline-verified_at FROM native_ticket_completion").fetchall() == [(ticket.id, 300)]
        assert conn.execute("SELECT peak FROM ticket_ratings").fetchone() == ("Platinum I",)
        assert conn.execute("SELECT count(*) FROM pending_rating_sync").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM ticket_activity WHERE title='Verification completed'").fetchone() == (1,)
    with check.assertRaises(TicketError):
        await app.peak_context(click, ticket)
    with check.assertRaises(TicketError):
        await restarted.apply(click, ticket, pending, None, {}, None, True)
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) FROM ticket_activity WHERE title='Rating sync needs retry'").fetchone() == (1,)
    store.update(ticket, "status='closed'")
    with check.assertRaises(TicketError):
        await app.peak_context(click, ticket)
    second = store.update(store.reserve(10, 123), "status='open',channel_id=34,welcome_id=45")
    with database.connect() as conn:
        conn.execute("INSERT INTO ticket_intake(ticket_id) VALUES (%s)", (second.id,))
        conn.execute("""INSERT INTO ticket_profiles VALUES (%s,'fixture','fixture',
            'https://op.gg/lol/summoners/na/Fixture-TEST','na','Fixture','TEST',100,now())""", (second.id,))
    # A new conflict after Apply Ratings must invalidate the earlier review, even
    # when the ticket revision and every lane rating are unchanged.
    context = await restarted.peak_context(click, second)
    await restarted.apply(click, second, context, proposal, ratings, None, False)
    database.save_player(456, "Other", "Silver IV", 800, "Mid", "ADC", "Jungle")
    riot_integration.save_account(456, {"puuid": "test", "gameName": "Fixture", "tagLine": "TEST"}, False)
    assigned = assign.await_count
    with check.assertRaisesRegex(TicketError, "manual review"):
        await restarted.verify_only(click)
    assert assign.await_count == assigned
    flagged = await restarted.peak_context(click, second)
    assert flagged[2]
    await restarted.apply(click, second, flagged, proposal, ratings, "Reviewed fixture association", False)
    await restarted.verify_only(click)
    with database.connect() as conn:
        assert conn.execute("SELECT verified_by FROM ticket_intake WHERE ticket_id=%s", (second.id,)).fetchone() == (55,)
    store.update(second, "status='closed'")
    context = await restarted.peak_context(click, None)
    rank.return_value = False
    with check.assertRaisesRegex(TicketError, "Ratings saved"):
        await restarted.apply(click, None, context, proposal, ratings, None, False)
    rank.return_value = True
    with database.connect() as conn:
        version = conn.execute("UPDATE players SET coins=coins+1 WHERE discord_id=123 RETURNING xmin::text").fetchone()
    pending = await restarted.peak_context(click, None)
    assert pending[0]["retry"], "An unrelated coin change must allow Discord-only recovery"
    await restarted.apply(click, None, pending, None, {}, None, False)
    with database.connect() as conn:
        assert conn.execute("SELECT xmin::text FROM players WHERE discord_id=123").fetchone() == version
    await restarted.verify_only(click)
    with database.connect() as conn:
        # One successful verification per ticket, no extra event for the editor click.
        assert conn.execute("SELECT count(*) FROM ticket_activity WHERE title='Verification completed'").fetchone() == (2,)
    override_ticket = store.update(store.reserve(10, 123), "status='open',channel_id=35,welcome_id=46")
    context = await restarted.peak_context(click, override_ticket)
    await restarted.apply(click, override_ticket, context, proposal, ratings, None, False)
    with database.connect() as conn:
        assert not conn.execute("SELECT 1 FROM native_ticket_completion WHERE ticket_id=%s", (override_ticket.id,)).fetchone()
    context = await restarted.peak_context(click, override_ticket)
    with check.assertRaisesRegex(ValueError, "Confirm manual verification"):
        await restarted.apply(click, override_ticket, context, proposal, ratings, None, True)
    assign.side_effect = TicketError("role temporarily above bot")
    with check.assertRaisesRegex(TicketError, "Ratings saved"):
        await restarted.apply(click, override_ticket, context, proposal, ratings, None, True, override=True)
    with database.connect() as conn:
        before_retry = conn.execute("SELECT xmin::text FROM players WHERE discord_id=123").fetchone()
        assert conn.execute("SELECT verified_by FROM ticket_intake WHERE ticket_id=%s",
                            (override_ticket.id,)).fetchone() == (None,)
    assign.side_effect = None
    pending = await application().peak_context(click, override_ticket)
    await application().apply(click, override_ticket, pending, None, {}, None, True)
    with database.connect() as conn:
        assert conn.execute("SELECT xmin::text FROM players WHERE discord_id=123").fetchone() == before_retry
        assert conn.execute("SELECT moderator FROM native_ticket_completion WHERE ticket_id=%s",
                            (override_ticket.id,)).fetchone() == (55,)
        assert conn.execute("SELECT manual_override FROM ticket_ratings WHERE ticket_id=%s",
                            (override_ticket.id,)).fetchone() == (True,)
        assert conn.execute("SELECT count(*) FROM ticket_activity WHERE title='Manual Verification Override'").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM ticket_profiles WHERE ticket_id=%s",
                            (override_ticket.id,)).fetchone() == (0,)
    store.update(override_ticket, "status='closed'")

    evidence_ticket = store.update(store.reserve(10, 123), "status='open',channel_id=36,welcome_id=47")
    initial = await restarted.peak_context(click, evidence_ticket)
    with check.assertRaisesRegex(TicketError, "another player"):
        await restarted.submit_opgg(click, evidence_ticket, initial, "https://op.gg/lol/summoners/na/Fixture-TEST")
    submitted = "https://op.gg/lol/summoners/na/NewFixture-NA1"
    context = await restarted.submit_opgg(click, evidence_ticket, initial, submitted)
    assert context[0]["approved"] is None and context[0]["staff_profiles"] == [submitted]
    with check.assertRaisesRegex(TicketError, "changed"):
        await restarted.apply(click, evidence_ticket, initial, proposal, ratings, None, True, override=True)
    duplicate = await restarted.submit_opgg(click, evidence_ticket, context, submitted + "/?view=ranked")
    assert context == duplicate
    context = await restarted.approve_opgg(click, evidence_ticket, context, submitted)
    assert context[0]["approved"] == submitted
    with database.connect() as conn:
        assert conn.execute("SELECT submitted_by FROM staff_opgg_evidence WHERE ticket_scope=%s",
                            (evidence_ticket.id,)).fetchone() == (55,)
        assert conn.execute("SELECT count(*) FROM ticket_profiles WHERE ticket_id=%s",
                            (evidence_ticket.id,)).fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM ticket_activity WHERE title='OP.GG submitted by staff'").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM ticket_activity WHERE title='Public OP.GG profile approved'").fetchone() == (1,)
    # Existing ticket, private evidence and consent checks still apply on a self-review.
    click.user = member
    member.roles = [NS(id=222, name="Moderator")]
    with check.assertRaises(TicketError):
        await restarted.apply(click, evidence_ticket, context, proposal, ratings, None, True)
    member.roles = [NS(id=223, name="Admin")]
    await restarted.apply(click, evidence_ticket, context, proposal, ratings, None, True)
    with database.connect() as conn:
        assert conn.execute("SELECT verified_by FROM ticket_intake WHERE ticket_id=%s",
                            (evidence_ticket.id,)).fetchone() == (123,)
        assert conn.execute("SELECT deadline-verified_at FROM native_ticket_completion WHERE ticket_id=%s",
                            (evidence_ticket.id,)).fetchall() == [(300,)]
        assert conn.execute("""SELECT count(*) FROM ticket_activity WHERE title='Verification completed'
            AND details::jsonb->>'Administrative self-action'='Yes'""").fetchone() == (1,)
    with patch("discord.ext.commands.Bot.run"):
        import bot
    member.guild_permissions = NS(administrator=True)
    bot.apply_player_edit(guild, member, 123, 888, "Rating updated",
                          bot.update_player_rating_manual, 2020)
    assert not bot.apply_player_edit(guild, member, 123, 888, "Rating updated",
                                     bot.update_player_rating_manual, 2100)
    assert database.get_player(123)["rating"] == 2020
    bot.apply_player_edit(guild, member, 123, 889, "Role rating updated",
                          bot.update_player_role_rating_manual, "Mid", 2080, recalculate=True)
    assert database.get_player(123)["role_ratings"]["Mid"] == 2080
    with database.connect() as conn:
        assert conn.execute("""SELECT count(*) FROM ticket_activity WHERE event_key LIKE 'player-edit:%'
            AND details::jsonb->>'Administrative self-action'='Yes'""").fetchone() == (2,)
    assert database.get_player(123)["season_rating_change"] == 210
    await exercise_preview(store, tickets, guild, staff)
    print("PostgreSQL onboarding, manual verification override and private evidence checks passed")


if __name__ == "__main__":
    schema = "ratings_" + uuid4().hex
    local = "host=127.0.0.1 port=55471 dbname=postgres user=fixture"
    with psycopg.connect(local, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = local + f" options=-csearch_path={schema}"
            asyncio.run(exercise())
        finally:
            conn.execute(f"DROP SCHEMA {schema} CASCADE")
