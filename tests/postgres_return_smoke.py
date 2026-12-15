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
from pcl_ratings import calculate_peak_proposal
import membership
import return_state as state
import returning
import ticket_reminders as reminders
from profile_accounts import approve_profile
from rating_application import RatingApplication
from test_ticketing import Category, Channel, Guild, Role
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
    check = TestCase()
    guild.owner.joined_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
    guild.owner.is_timed_out = Mock(return_value=False)
    guild.owner.name = "Changed"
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
    assert any(getattr(item, "label", None) == "Review Return" for item in pinned.view.walk_children())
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
    card = returning.card(service, initial)
    assert "League of Graphs" in str(card.to_dict())
    assert "2025-05-04" in str(card.to_dict())
    with patch.object(database, "membership_guild_id", return_value=10):
        assert database.get_leaderboard() == []
    controls = returning.Controls(service, ticket, initial, guild.staff.id)
    assert controls.approve.disabled
    assert returning.Preferences(controls).primary.default == "Mid"
    for actor in (guild.owner, guild.outsider):
        click.user = actor
        with check.assertRaises(TicketError):
            await returning.act(service, click, ticket, case(), "rank")
    click.user = guild.staff
    await returning.act(service, click, ticket, initial, "manual", decision="clear", reason="Records checked")
    with check.assertRaises(TicketError):
        await returning.act(service, click, ticket, case(), "approve")
    await returning.act(service, click, ticket, case(), "rank")
    ready = case()
    assert not ready.blockers
    service.return_sync = AsyncMock()
    with check.assertRaises(TicketError):
        await returning.act(service, click, ticket, ready, "approve")
    assert case().review.status == "syncing"

    async def sync(member, actor, player):
        guild.owner.roles = (Role(999, "Verified"),)

    async def remove(role, **kwargs):
        guild.owner.roles = ()

    guild.owner.remove_roles = remove
    service.return_sync = sync
    with patch.object(returning, "finish", side_effect=psycopg.OperationalError("offline")):
        with check.assertRaises(TicketError):
            await returning.act(service, click, ticket, case(), "approve")
    assert not guild.owner.roles
    retry = case()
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
    await returning.act(service, click, ticket, case(), "roles", roles=("ADC", "Top", "None"))
    context = await app.peak_context(click, ticket)
    proposal = calculate_peak_proposal(owner, context[0], "Platinum", division="I")
    ratings = {lane.role: lane.rating for lane in proposal.lanes}
    with check.assertRaises(TicketError):
        await app.apply(click, ticket, context, proposal, ratings, None, True)
    await app.apply(click, ticket, context, proposal, ratings, None, False)
    assert case().context[0]["role_ratings"] == ratings
    await returning.act(service, click, ticket, case(), "decline", reason="Private reason")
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
