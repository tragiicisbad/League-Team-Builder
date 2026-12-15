"""Disposable localhost integration & benchmark. Never reads a configured database."""
import asyncio
from datetime import datetime, timezone
from time import perf_counter
from statistics import median
from uuid import uuid4
import psycopg

import database
import opgg_submissions
import queue_enforcement
from ticketing import TicketStore
from ticket_activity import record_event
import staff_dashboard_storage as panel
import staff_dashboard_analytics as analytics
import staff_dashboard_tickets as tickets


async def exercise():
    database.setup_database()
    TicketStore().setup()
    with database.connect() as db:
        queue_enforcement.setup(db)
        opgg_submissions.setup_submission_storage(db)
        db.execute("""INSERT INTO players(discord_id,name,rank,rating,top_rating,jungle_rating,mid_rating,
            adc_rating,support_rating,primary_role,secondary_role)
            SELECT n,'Fixture '||n,'Silver IV',800,800,800,800,800,800,'Mid','Top' FROM generate_series(1,5000) n""")
        db.execute("""INSERT INTO matches(date_played,winner,blue_team,red_team,blue_rating,red_rating,rating_change)
            SELECT '2026-01-01 12:00','blue','[]','[]',800,800,5 FROM generate_series(1,10000)""")
        db.execute("""INSERT INTO native_tickets(guild_id,owner_id,status) SELECT 1,n,'open'
            FROM generate_series(1,200) n""")
        for actor in ("System", "<@9>", "<@10>"):
            record_event(db, actor, 1, "Ticket claimed", {"Moderator": actor, "Claimed by": "<@9>"})
        db.execute("""INSERT INTO ticket_activity(event_key,guild_id,title,details,notify_staff)
            SELECT 'ticket:'||n||':event',1,'System','{}',false FROM generate_series(1,10000) n""")
        db.execute("ANALYZE native_tickets, ticket_activity, players, matches")
    panel.setup()
    panel.setup()
    async with panel.exclusive(1) as (cfg, save):
        assert not cfg["enabled"]
        await save(channel=5, message=8, preferences={"interval": 65}, enabled=True)
        try:
            async with panel.exclusive(1):
                raise AssertionError("second publisher admitted")
        except RuntimeError:
            pass
    from staff_dashboard_diagnostics import probe
    assert probe(1)[1]["message"] == 8
    assert panel.config(1)["preferences"]["interval"] == 65
    panel.reserve(1, 1, 9, "Test", "Test", 55, None, None)
    panel.finish(1, "success", "Updated")
    panel.finish(1, "failed", "Ignored")
    try:
        panel.reserve(1, 1, 9, "Test", "Test", 55, None, None)
        raise AssertionError("duplicate action")
    except RuntimeError:
        pass
    since = datetime(2020, 1, 1, tzinfo=timezone.utc)
    data, pending = analytics.metrics(1, 9, since)
    assert {r["title"]: r["n"] for r in data} == {"Dashboard operations": 1, "Ticket claimed": 1}
    assert pending == 0
    assert len(panel.rows(analytics.NATIVE_LOG, 1)) == 2
    totals = panel.summary(1,verified=list(range(1,5001)))
    assert all(totals.values()), totals
    assert totals["Tickets"]["open"] == 200 and totals["Season"]["registered"] == 5000
    assert totals["Games"]["completed"] == 10000
    assert totals["Attention"]["unclaimed"] == 200
    with panel.connection() as db:
        db.execute("""INSERT INTO ticket_review_reasons(ticket_id,reason)
            VALUES (1,'fixture A'),(1,'fixture B')""")
        db.execute("UPDATE native_tickets SET claimed_by=9 WHERE id=2")
    buckets = panel.summary(1, verified=[1])["Attention"]
    assert sum(buckets.values()) == 200 and buckets["exceptions"] == 1, buckets
    assert buckets["unclaimed"] == 198 and buckets["verification"] == 1
    with panel.connection() as db:
        db.execute("DELETE FROM ticket_review_reasons WHERE ticket_id=1")
    assert panel.summary(1, verified=[1])["Attention"]["exceptions"] == 0
    for category in tickets.FILTERS:
        tickets.listing(1, category, "Oldest", None, None, 0)
    assert tickets.listing(1, "All", "Newest", None, None, 0)[0]["total"] == 200

    def refresh():
        panel.summary(1,verified=list(range(1,5001)))
        opgg_submissions.player_state(1, range(1, 5001))

    for name, task in (("overview SQL + profiles", refresh),
                       ("ticket list SQL", lambda: tickets.listing(1, "All", "Newest", None, None, 0)),
                       ("staff metrics", lambda: analytics.metrics(1, None, since))):
        times = []
        for _ in range(10):
            start = perf_counter()
            task()
            times.append((perf_counter()-start)*1000)
        print(f"{name} median {median(times):.1f} ms, max {max(times):.1f} ms")
    import dashboard_routes_fixture
    await dashboard_routes_fixture.exercise()
    with panel.connection() as db:
        db.execute("DROP TABLE pcl_queue_limits")
    partial = panel.summary(1,verified=list(range(1,5001)))
    assert partial["Moderation"] is None and partial["Tickets"]["open"] == 200
    print("PostgreSQL dashboard checks passed")


if __name__ == "__main__":
    schema = "panel_" + uuid4().hex
    local = "host=127.0.0.1 port=55471 dbname=postgres user=fixture"
    with psycopg.connect(local, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = local + f" options=-csearch_path={schema}"
            asyncio.run(exercise())
        finally:
            conn.execute(f"DROP SCHEMA {schema} CASCADE")
