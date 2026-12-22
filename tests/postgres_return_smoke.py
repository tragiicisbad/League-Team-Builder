"""Run with PYTHONPATH including the root and tests, only on a disposable localhost cluster."""

import asyncio
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import discord
import pcl_ui
import psycopg

import database
import riot_integration
import ticket_completion as completion
from datetime import datetime, timedelta, timezone
from pcl_ratings import calculate_peak_proposal, rank_for_rating
from discord_rank_roles import rank_role_name
import membership
import return_state as state
import returning
import ticket_reminders as reminders
from profile_accounts import approve_profile
from rating_application import RatingApplication
from test_ticketing import Category, Channel, Guild, Role
from ticketing import ReturnLauncher, TicketConfig, TicketError, TicketService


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
    check = TestCase()
    guild.owner.joined_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
    guild.owner.is_timed_out = Mock(return_value=False)
    guild.owner.name = "Changed"
    guild.owner.guild = guild
    managed = (Role(997, rank_role_name(rank_for_rating(1275))), Role(998, "Mid"), Role(999, "Verified"))
    guild.roles.extend(managed)
    url = approve_profile(owner, guild.staff.id, "https://op.gg/lol/summoners/na/Fixture-TEST", None)
    left = guild.owner.joined_at - timedelta(days=90)
    membership.observe(10, owner, False, True, False, departed=left, verified=True)
    with database.connect() as db:
        db.execute("""INSERT INTO matches(date_played,winner,blue_team,red_team,blue_rating,red_rating,rating_change)
            VALUES ('2025-05-04','blue','[{"discord_id":30,"name":"Old Name"}]','[]',800,900,12)""")
        matches = db.execute("SELECT * FROM matches").fetchall()
        db.execute("UPDATE players SET wins=6,losses=4,rating=1275,season_rating_change=19")
        before = db.execute("SELECT * FROM players").fetchall()
    membership.observe(10, owner, True, True, False, joined=guild.owner.joined_at)
    await service.manage_panel(NS(guild=guild, author=guild.admin), "publish")
    panel = NS(guild=guild, guild_id=guild.id, channel_id=11, message=NS(id=store.panel(guild.id)), user=guild.owner)
    await service.create(panel)
    ticket, = store.active(guild.id)
    channel = guild.channels[ticket.channel_id]
    await service.create(panel, returning=True)
    assert len(store.active(10)) == 1
    pinned = channel.messages[ticket.welcome_id]
    assert "Welcome Back" in pcl_ui.text(pinned)
    # Simulate an existing open ticket with an obsolete checklist and previous countdown.
    pinned.control("approve").label = "Legacy"
    with database.connect() as db:
        returning.mark_verified(db, ticket, guild.staff.id)
        completion.schedule(db, ticket, guild.staff.id, database.get_player(owner), "old")
    await service.restore(guild, ticket)
    assert channel.messages[ticket.welcome_id] is pinned
    assert {"Approve", "Deny", "Review Return", "Edit Ratings"} <= {
        getattr(item, "label", None) for item in pinned.view.walk_children()}
    with database.connect() as db:
        assert completion.load(db, ticket).state == "superseded"
    click = NS(id=101, guild=guild, guild_id=10, user=guild.staff, channel_id=channel.id, message=pinned)
    app = RatingApplication(10, owner, service, service.is_staff, AsyncMock(return_value=True),
                            AsyncMock(return_value=True), AsyncMock(), editor=True)
    with check.assertRaises(TicketError):
        await app.verify_only(click)

    def case():
        with database.connect() as db:
            assert state.blocked(db, 10, owner)
            assert reminders.eligible_revision(db, ticket) is None
            return returning.read_case(db, ticket, guild.owner)

    initial = case()
    assert initial.review.reassess and initial.review.previous_verified
    service = TicketService(bot, config, Mock())
    service.store.setup()
    service.role_emoji = lambda role: ""
    service.return_refresh = AsyncMock()
    assert initial == case()
    click.response, click.followup = AsyncMock(), AsyncMock()
    await ReturnLauncher(service).review.callback(click)
    payload = click.followup.send.await_args.kwargs
    assert payload["ephemeral"] and not payload["view"].approve.disabled
    card = returning.card(service, initial)
    assert "League of Graphs" in str(card.to_dict())
    assert "2025-05-04" in str(card.to_dict())
    with patch.object(database, "membership_guild_id", return_value=10):
        assert database.get_leaderboard() == []
    controls = returning.Controls(service, ticket, initial, guild.staff.id)
    assert not controls.approve.disabled
    assert returning.Preferences(controls).primary.default == "Mid"
    for actor in (guild.owner, guild.outsider):
        click.user = actor
        with check.assertRaises(TicketError):
            await returning.act(service, click, ticket, case(), "rank")
    click.user = guild.staff
    ready = case()
    assert not ready.approval_blockers and not ready.review.reviewed_key

    # A manual close must not silently strand an undecided review.
    with check.assertRaisesRegex(TicketError, "Return review unfinished"):
        store.begin_close(ticket, guild.staff.id, 13)
    original_roles = guild.owner.roles
    guild.owner.roles = managed
    with database.connect() as db:
        db.execute("INSERT INTO opgg_retired_members(guild_id,discord_id) VALUES (10,%s)", (owner,))
        assert returning.read_case(db, ticket, guild.owner).retirement_evidence is False
        approve_profile(owner, guild.staff.id, url, url, guild_id=10, conn=db, ticket_id=ticket.id)
        assert returning.read_case(db, ticket, guild.owner).retirement_evidence is True
        db.execute("UPDATE approved_opgg_profiles SET approved_at=now()-interval '1 day'")
        db.execute("""INSERT INTO staff_opgg_evidence(player_id,ticket_scope,identity,original_url,
            profile_url,region,game_name,tag_line,submitted_by) VALUES (%s,0,'fixture',%s,%s,'na','Fixture','TEST',31)""",
            (owner, url, url))
        assert not returning.read_case(db, ticket, guild.owner).approval_blockers
        with check.assertRaisesRegex(TicketError, "open"):
            returning.repair_closed_return(db, guild.owner, 31)
        db.execute("UPDATE native_tickets SET status='closed',closed_by=31,closed_at=now() WHERE id=%s", (ticket.id,))
        # A withdrawn profile cannot stand in for independent evidence. It must
        # also never veto the administrator's decision on the public account.
        db.execute("""INSERT INTO ticket_profiles(ticket_id,identity,original_url,profile_url,region,
                      game_name,tag_line,message_id,submitted_at)
                      VALUES(%s,'withdrawn',%s,%s,'na','Fixture','TEST',789,now())""", (ticket.id, url, url))
        db.execute("INSERT INTO ticket_profile_sources(ticket_id,message_id,edited,deleted) VALUES(%s,789,TRUE,TRUE)",
                   (ticket.id,))
        with db.transaction(force_rollback=True):
            db.execute("DELETE FROM approved_opgg_profiles WHERE discord_id=%s", (owner,))
            staff_case = returning.repair_closed_return(db, guild.owner, 31)
            assert "Independent staff OP.GG" in staff_case.context[2]
            db.execute("DELETE FROM staff_opgg_evidence WHERE player_id=%s", (owner,))
            with check.assertRaisesRegex(TicketError, "No intact submission"):
                returning.repair_closed_return(db, guild.owner, 31)
        assert "Staff-approved public OP.GG" in returning.repair_closed_return(db, guild.owner, 31).context[2]
        with db.transaction(force_rollback=True):
            db.execute("UPDATE pcl_return_reviews SET ticket_id=NULL WHERE current_cycle")
            for _ in range(3):
                db.execute("INSERT INTO native_tickets(guild_id,owner_id,status) VALUES (10,%s,'closed')", (owner,))
            preview = returning.repair_closed_return(db, guild.owner, 31)
            assert preview.review.ticket_id is None
            db.execute("UPDATE approved_opgg_profiles SET approved_at=approved_at+interval '1 second'")
            with check.assertRaisesRegex(TicketError, "changed"):
                returning.repair_closed_return(db, guild.owner, 31, preview)
            preview = returning.repair_closed_return(db, guild.owner, 31)
            returning.repair_closed_return(db, guild.owner, 31, preview)
            assert not state.blocked(db, 10, owner)
            assert db.execute("SELECT count(*) FROM native_tickets").fetchone() == (4,)
            assert db.execute("SELECT * FROM players").fetchall() == before
        preview = returning.repair_closed_return(db, guild.owner, 31)
        assert state.blocked(db, 10, owner)
        db.execute("UPDATE pcl_return_reviews SET status='hold' WHERE current_cycle")
        with check.assertRaises(TicketError):
            returning.repair_closed_return(db, guild.owner, 31, preview)
        db.execute("UPDATE pcl_return_reviews SET status='pending',version=version+1 WHERE current_cycle")
        with check.assertRaisesRegex(TicketError, "changed"):
            returning.repair_closed_return(db, guild.owner, 31, preview)
        preview = returning.repair_closed_return(db, guild.owner, 31)
        returning.repair_closed_return(db, guild.owner, 31, preview)
        assert not state.blocked(db, 10, owner)
        assert db.execute("SELECT completed FROM opgg_retired_members").fetchone() == (True,)
        assert db.execute("SELECT * FROM players").fetchall() == before
        assert db.execute("SELECT * FROM matches").fetchall() == matches
        with check.assertRaises(TicketError):
            returning.repair_closed_return(db, guild.owner, 31, preview)
        db.rollback()
    guild.owner.roles = original_roles

    async def incomplete(member, actor, player):
        member.roles = managed[1:]  # Verified present, rank silently missing.

    async def remove(role, **kwargs):
        guild.owner.roles = tuple(r for r in guild.owner.roles if r != role)

    guild.owner.remove_roles = remove
    click.user = guild.outsider
    service.return_sync = AsyncMock()
    await ReturnLauncher(service).approve.callback(click)
    await ReturnLauncher(service).deny.callback(click)
    service.return_sync.assert_not_awaited()
    assert case() == ready
    click.user = guild.staff
    service.return_sync = incomplete
    await ReturnLauncher(service).approve.callback(click)
    assert "pending" in click.followup.send.await_args.args[0]
    assert case().review.status == "syncing"

    async def sync(member, actor, player):
        guild.owner.roles = managed

    assert guild.owner.roles == (managed[1],)
    with database.connect() as db:
        assert completion.load(db, ticket).state == "superseded"
        assert db.execute("SELECT verified_by FROM ticket_intake WHERE ticket_id=%s", (ticket.id,)).fetchone() == (None,)
    # Simulate process loss after Discord grants Verified but before the commit.
    async def interrupted(member, actor, player):
        member.roles = managed
        raise asyncio.CancelledError()

    service.return_sync = interrupted
    with check.assertRaises(asyncio.CancelledError):
        await returning.act(service, click, ticket, case(), "approve")
    assert case().review.undo_verified
    service = TicketService(bot, config, Mock())
    service.store.setup()
    service.return_refresh = AsyncMock()
    with service.store.guard(guild.id):
        await state.recover_role(guild, owner)
    assert not case().review.undo_verified and guild.owner.roles == managed[:2]
    service.return_sync = sync
    with patch.object(returning, "finish", side_effect=psycopg.OperationalError("offline")):
        with check.assertRaises(TicketError):
            await returning.act(service, click, ticket, case(), "approve")
    assert guild.owner.roles == managed[:2]
    # No new player submission in this ticket. A fresh public approval must survive
    # the final snapshot comparison, role confirmation and concurrent Approve clicks.
    with database.connect() as db:
        db.execute("INSERT INTO opgg_retired_members(guild_id,discord_id) VALUES (10,%s)", (owner,))
        approve_profile(owner, guild.staff.id, url, url, guild_id=10, conn=db, ticket_id=ticket.id)
    retry = case()
    assert retry.retirement_evidence and not retry.approval_blockers
    guild.owner_id = owner
    click.user = guild.owner
    outcomes = await asyncio.gather(*(returning.act(service, click, ticket, retry, "approve")
                                      for _ in range(2)), return_exceptions=True)
    assert sum(isinstance(result, TicketError) for result in outcomes) == 1, outcomes
    assert sum(isinstance(result, str) for result in outcomes) == 1, outcomes
    await completion.tick(service, guild)
    await completion.tick(service, guild)
    with database.connect() as db:
        job = completion.load(db, ticket)
        assert job.moderator == owner
        assert db.execute("SELECT completed FROM opgg_retired_members").fetchone() == (True,)
        assert db.execute("""SELECT details::jsonb->>'Administrative self-action' FROM ticket_activity
            WHERE title='Returning player approved'""").fetchone() == ("Yes",)
        assert job.deadline == clock.return_value + 300
        assert "Welcome Back" in pcl_ui.text(channel.messages[job.message_id])
        assert not state.blocked(db, 10, owner)
        assert db.execute("SELECT * FROM players").fetchall() == before
        assert db.execute("SELECT * FROM matches").fetchall() == matches
        with patch.object(database, "membership_guild_id", return_value=10):
            assert len(database.get_leaderboard()) == 1
        assert db.execute("SELECT profile_url FROM approved_opgg_profiles").fetchone() == (url,)
        assert db.execute("SELECT count(*) FROM ticket_activity WHERE title='Verification successfully recovered'").fetchone() == (1,)
    click.user = guild.staff
    guild.owner_id = None
    # A previously approved open ticket is recoverable without another signup.
    guild.owner.roles = managed[1:]
    clock.return_value += 301
    await completion.tick(service, guild)
    assert channel.id in guild.channels and not guild.channels[13].uploads
    await service.restore(guild, ticket)
    assert case().review.status == "pending"
    confirmation = channel.messages[job.message_id]
    assert "superseded" in pcl_ui.text(confirmation)
    assert pinned.control("approve").label == "Approve"
    # Legacy return with unknown absence and edited evidence, no extra form.
    with database.connect() as db:
        db.execute("UPDATE pcl_return_reviews SET departed=NULL,reassess=FALSE WHERE current_cycle")
        db.execute("INSERT INTO ticket_review_reasons VALUES (%s,%s)",
                   (ticket.id, "Profile submission message was edited or deleted"))
    assert case().review.away is None and case().context[2]
    service.return_sync = AsyncMock(side_effect=sync)
    await ReturnLauncher(service).approve.callback(click)
    assert click.followup.send.await_args.args == ("Approved.",), click.followup.send.await_args
    click.response.send_modal.assert_not_awaited()
    await ReturnLauncher(service).approve.callback(click)
    service.return_sync.assert_awaited_once()
    await completion.tick(service, guild)
    with database.connect() as db:
        assert completion.load(db, ticket).message_id == job.message_id
    click.message = confirmation
    await completion.control(click, service, "cancel")
    clock.return_value += 301
    await completion.tick(service, guild)
    assert channel.id in guild.channels and not guild.channels[13].uploads
    click.id += 1
    await completion.control(click, service, "resume")
    clock.return_value += 301
    await completion.tick(service, guild)
    assert len(guild.channels[13].uploads) == 1 and channel.id not in guild.channels
    membership.observe(10, owner, False, True, False)
    membership.observe(10, owner, True, True, False, joined=guild.owner.joined_at)
    with database.connect() as db:
        assert state.blocked(db, 10, owner)
        assert db.execute("SELECT count(*) FROM pcl_return_reviews").fetchone() == (2,)
    guild.owner.roles = ()
    await service.create(panel)
    ticket, = store.active(10)
    click.channel_id = ticket.channel_id
    click.message = guild.channels[ticket.channel_id].messages[ticket.welcome_id]
    stale = case()
    approve_profile(owner, guild.staff.id, "https://op.gg/lol/summoners/na/Change-TEST", url)
    with check.assertRaises(TicketError):
        await returning.act(service, click, ticket, stale, "manual", decision="clear", reason="Checked")
    await returning.act(service, click, ticket, case(), "roles", roles=("ADC", "Top", "Mid"))
    context = await app.peak_context(click, ticket)
    proposal = calculate_peak_proposal(owner, context[0], "Platinum", division="I")
    ratings = {lane.role: lane.rating for lane in proposal.lanes}
    with check.assertRaises(TicketError):
        await app.apply(click, ticket, context, proposal, ratings, None, True)
    await app.apply(click, ticket, context, proposal, ratings, None, False)
    assert case().context[0]["role_ratings"] == ratings
    await ReturnLauncher(service).deny.callback(click)
    assert click.followup.send.await_args.args == ("Denied.",)
    click.response.send_modal.assert_not_awaited()
    await ReturnLauncher(service).approve.callback(click)
    service.return_sync.assert_awaited_once()
    with database.connect() as db:
        assert state.current(db, 10, owner).status == "declined"
        assert not completion.load(db, ticket)
        assert db.execute("SELECT * FROM matches").fetchall() == matches
    print("PostgreSQL return cycle, review, role retry, concurrent approval and archival passed")


if __name__ == "__main__":
    schema = "return_" + uuid4().hex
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
