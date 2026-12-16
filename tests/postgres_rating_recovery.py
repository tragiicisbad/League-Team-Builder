"""Isolated season readiness checks. No rollover or live Discord calls."""

import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import discord
import psycopg
from postgres_relationships_smoke import LOCAL

import database
import audit_rank_roles
import discord_rank_roles as roles
import rating_application as ratings
import rating_sync_recovery as recovery
import riot_integration
import season_management
from pcl_ratings import calculate_peak_proposal, rank_for_rating
from staff_dashboard_views import Denied
from ticketing import TicketError, TicketStore


async def exercise():
    database.setup_database()
    database.setup_database()
    riot_integration.setup()
    store = TicketStore()
    store.setup()
    gid, uid, actor = 10, 123, 55
    database.save_player(uid, "Fixture", "Silver IV", 800, "Mid", "ADC", "Jungle")
    staff = NS(id=actor, bot=False)
    rank = NS(name="Masters+", is_assignable=lambda: True)
    verified = NS(name="Verified", is_assignable=lambda: True)
    guild = NS(
        id=gid,
        roles=[rank, verified],
        me=NS(guild_permissions=discord.Permissions.all()),
    )
    member = NS(id=uid, bot=False, guild=guild, roles=[])
    guild.fetch_member = AsyncMock(
        side_effect=lambda key: member if key == uid else staff
    )
    tickets = NS(
        config=NS(guild_id=gid),
        store=store,
        channel=AsyncMock(),
        signup_saved=AsyncMock(),
        is_staff=lambda m: m.id == actor,
    )
    i = NS(guild=guild, channel_id=33, user=staff)

    member.add_roles = AsyncMock(side_effect=lambda role, **kw: member.roles.append(role))

    async def assign(m, who):
        assert who == actor
        if verified not in m.roles:
            m.roles.append(verified)

    app = NS(
        native_tickets=tickets,
        rank_for_rating=rank_for_rating,
        rank_role_name=roles.rank_role_name,
        is_admin_member=tickets.is_staff,
        RANK_ROLE_NAMES=roles.RANK_ROLE_NAMES,
        sync_member_rank_role=roles.sync_member_rank_role,
        assign_verified=AsyncMock(side_effect=assign),
    )
    page = NS(guild=guild, actor=actor, app=app)
    auth = AsyncMock()

    def readiness():
        return season_management.preview(gid, [uid])["pending_ratings"]

    def player_version():
        with database.connect() as c:
            return c.execute(
                "SELECT xmin::text,* FROM players WHERE discord_id=%s", (uid,)
            ).fetchone()

    async def legacy_sync(m, total):
        # Reproduce the former first-word lookup in a shared-role-only guild.
        assert rank_for_rating(total) == "Master"
        with patch.object(roles, "rank_role_name", lambda label: label.split()[0]):
            return await roles.sync_member_rank_role(m, total)

    async def save(ticket=None):
        service = ratings.RatingApplication(
            gid,
            uid,
            tickets,
            tickets.is_staff,
            legacy_sync,
            AsyncMock(),
            AsyncMock(),
            editor=ticket is None,
        )
        context = await service.peak_context(i, ticket)
        proposal = calculate_peak_proposal(uid, context[0], "Grandmaster", lp=25)
        try:
            await service.apply(
                i,
                ticket,
                context,
                proposal,
                {r.role: r.rating for r in proposal.lanes},
                "Reviewed peak",
                bool(ticket),
            )
        except TicketError as e:
            assert "Ratings saved" in str(e)
        else:
            raise AssertionError("Missing pending write")
        assert readiness() == 1
        return ratings.transaction(recovery.load, gid)

    ticket = store.update(
        store.reserve(gid, uid), "status='open',channel_id=33,welcome_id=44"
    )
    with database.connect() as c:
        c.execute("INSERT INTO ticket_intake(ticket_id) VALUES (%s)", (ticket.id,))
        c.execute(
            """INSERT INTO ticket_profiles VALUES (%s,'fixture','fixture',
        'https://op.gg/lol/summoners/na/Fixture-TEST','na','Fixture','TEST',99,now())""",
            (ticket.id,),
        )
    item = await save(ticket)
    assert audit_rank_roles.accounts(gid, uid) == [(uid, item.total, True, False)]
    assert (
        "Rank role synchronization" in item.reason and item.failed_at and not item.stale
    )
    assert ratings.transaction(recovery.load, 11) is None
    before = player_version()
    expected = recovery.plan(app, item, member)
    assert expected[0] == "Complete", expected
    with patch.object(recovery, "record_event", side_effect=psycopg.Error()):
        try:
            await recovery.resolve(page, i, item, expected, auth)
        except psycopg.Error:
            pass
        else:
            raise AssertionError("Audit failure must roll back")
    assert readiness() == 1
    expected = recovery.plan(app, item, member)
    await recovery.resolve(page, i, item, expected, auth)
    assert readiness() == 0 and before == player_version()
    assert member.roles == [rank, verified]
    assert audit_rank_roles.accounts(gid, uid) == [(uid, item.total, False, False)]
    try:
        await recovery.resolve(page, i, item, expected, auth)
    except Denied:
        pass
    else:
        raise AssertionError("Replayed confirmation")
    store.update(ticket, "status='closed'")
    second = store.update(
        store.reserve(gid, uid), "status='open',channel_id=34,welcome_id=46"
    )
    i.channel_id = 34
    with database.connect() as c:
        c.execute("INSERT INTO ticket_intake(ticket_id) VALUES (%s)", (second.id,))
        c.execute(
            """INSERT INTO ticket_profiles VALUES (%s,'fixture','fixture',
        'https://op.gg/lol/summoners/na/Fixture-TEST','na','Fixture','TEST',100,now())""",
            (second.id,),
        )
    item = await save(second)
    store.update(second, "status='closed'")
    try:
        await recovery.resolve(page, i, item, recovery.plan(app, item, member), auth)
    except Denied:
        pass
    else:
        raise AssertionError("Stale preview")
    item = ratings.transaction(recovery.load, gid)
    expected = recovery.plan(app, item, member)
    assert expected[0] == "Closed ticket"
    await recovery.resolve(page, i, item, expected, auth)
    assert readiness() == 0
    item = await save()
    with database.connect() as c:
        c.execute(
            "UPDATE players SET mid_rating=mid_rating+5 WHERE discord_id=%s", (uid,)
        )
    item = ratings.transaction(recovery.load, gid)
    before = player_version()
    expected = recovery.plan(app, item, member)
    assert expected[0] == "Superseded"
    await recovery.resolve(page, i, item, expected, auth)
    assert readiness() == 0 and before == player_version()
    item = await save()
    guild.fetch_member.side_effect = discord.NotFound(
        NS(status=404, reason="missing"), {"code": 10007}
    )
    await recovery.resolve(page, i, item, recovery.plan(app, item, None), auth)
    assert readiness() == 0
    with database.connect() as c:
        assert c.execute("SELECT count(*) FROM rating_sync_recovery").fetchone() == (4,)
        assert c.execute(
            "SELECT count(*) FROM ticket_activity WHERE event_key LIKE '%:recovery'"
        ).fetchone() == (4,)
        assert c.execute(
            "SELECT verified_by FROM ticket_intake WHERE ticket_id=%s", (second.id,)
        ).fetchone() == (None,)
    print(
        "PASS: failed audit rollback, exact retry, closed ticket, stale ratings and departed member. Rating blockers 1 -> 0."
    )


if __name__ == "__main__":
    schema = "sync_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
            asyncio.run(exercise())
        finally:
            conn.execute(f"DROP SCHEMA {schema} CASCADE")
