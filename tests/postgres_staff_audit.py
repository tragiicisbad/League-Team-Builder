"""Run only on a disposable local PostgreSQL cluster."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import psycopg

import database
import mayram_ratings
import staff_audit as audit
import staff_audit_read as read
import staff_dashboard_storage as store
from ticket_activity import record_event
from ticketing import TicketStore


def exercise():
    with patch("discord.ext.commands.Bot.run"):
        import bot
    bot.queue_snapshot_restored = True
    database.setup_database()
    TicketStore().setup()
    store.setup()
    store.setup()
    guild = NS(id=10)
    actor = NS(id=123, guild_permissions=NS(administrator=True))
    check = TestCase()
    _, initial = database.save_player(
        123, "Fixture", "Silver IV", 800, "Mid", "ADC", "Jungle"
    )

    def edit(request, rating):
        bot.apply_player_edit(
            guild,
            actor,
            123,
            request,
            "Rating updated",
            bot.update_player_rating_manual,
            rating,
            reason="Correction",
        )
        return audit.reference(10, f"edit:{request}")

    first = edit(101, 1000)
    edit(101, 2000)
    assert database.get_player(123)["rating"] == 1000
    assert audit.preview(10, first, 123)[1] == {"rating": initial}
    with database.connect() as db:
        from ticket_activity import pending_delivery

        assert pending_delivery(db, 10) == []
        token = audit.REQUEST.set(1001)
        try:
            record_event(
                db,
                "ticket:91:assignment:1001",
                10,
                "Ticket claimed",
                {"Moderator": "<@55>", "Creator": "<@66>"},
            )
        finally:
            audit.REQUEST.reset(token)
        assert len(pending_delivery(db, 10)) == 1
    store.reserve(1001, 10, 55, "Tickets", "claim", 91, None, None)
    store.finish(1001, "success", "done")
    assert read.fetch(10, {"ticket": 91})[0]["total"] == 1
    with database.connect() as db:
        sid = uuid4()
        for n in range(8):
            audit.record(
                db, 10, None, "Matches", "Match result", game=n, key=f"match:{n}"
            )
        audit.record(db, 11, 123, "Players", "Other guild")
        record_event(
            db,
            "ticket:42:staff-close",
            10,
            "Staff confirmed closure",
            {"Moderator": "<@123>", "Creator": "<@991>"},
        )
        record_event(db, "ticket:42:closed", 10, "Ticket closed", {})
        record_event(
            db,
            "ticket:43:staff-close",
            10,
            "Staff confirmed closure",
            {"Moderator": "<@123>"},
        )
        record_event(
            db,
            "ticket:44:staff-close",
            10,
            "Staff confirmed closure",
            {"Moderator": "<@123>"},
        )
        db.execute(
            "UPDATE ticket_activity SET created_at=now()-interval '3 months' WHERE event_key='ticket:44:staff-close'"
        )
        audit.season_event(db, 10, 123, sid, "Rollover", "completed")
        audit.season_event(db, 10, 123, sid, "Rollover", "completed")
    assert read.fetch(10, {"ticket": 42, "actor": 123})[0]["outcome"] == "success"
    assert read.fetch(10, {"ticket": 43})[0]["outcome"] == "unconfirmed"
    assert not read.fetch(10, {"ticket": 44})
    assert len(read.fetch(10, {"category": "Season", "kind": "rollover"})) == 1
    filters = {
        "actor": 123,
        "target": 123,
        "category": "Players",
        "self_action": True,
        "kind": "rating",
        "start": "2020-01-01",
        "end": "2099-01-01",
    }
    assert read.fetch(10, filters)[0]["total"] == 1
    assert read.fetch(10, filters, group=True)[0]["n"] == 1
    assert read.fetch(10, {"game": 3, "automated": True})[0]["action"] == "Match result"
    assert (
        len(
            {
                r["ref"]
                for n in (0, 5)
                for r in read.fetch(10, {"category": "Matches"}, n)
            }
        )
        == 8
    )
    assert b"Correction" not in read.export(10, filters).getvalue()
    mayram_ratings.setup()
    for _ in range(2):
        mayram_ratings.record(
            440,
            list(range(1, 6)),
            list(range(6, 11)),
            "blue",
            database.calculate_streak_rating_change,
            guild=10,
            actor=555,
        )
    assert read.fetch(10, {"game": 440})[0]["total"] == 1
    assert (
        read.fetch(10, {"category": "Season", "actor": 123})[0]["outcome"] == "success"
    )
    assert read.fetch(10, {"rating_history": True, "target": 123})[0]["ref"] == first

    def undo(request):
        try:
            return audit.reverse(bot, guild, actor, 123, first, request, None)
        except audit.Conflict:
            return None

    with ThreadPoolExecutor(2) as pool:
        links = list(pool.map(undo, [200, 201]))
    assert len([x for x in links if x]) == 1 and not undo(201)
    assert read.fetch(10, {"ref": first})[0]["outcome"] == "reversed"
    assert database.get_player(123)["rating"] == initial
    assert len(read.fetch(10, {"kind": "Undo adjustment"})) == 2
    for n, (name, func, args, calc) in enumerate(
        (
            ("Rank updated", bot.update_player_rank_manual, ("Silver II", 920), False),
            (
                "Role rating updated",
                bot.update_player_role_rating_manual,
                ("Mid", 1120),
                True,
            ),
            (
                "Role preferences updated",
                bot.update_player_role_preferences_manual,
                ("Top", "Mid", "Support"),
                True,
            ),
            (
                "Avoided role updated",
                bot.update_player_avoided_role_manual,
                ("Support",),
                False,
            ),
        ),
        300,
    ):
        original = database.get_player(123)
        bot.apply_player_edit(guild, actor, 123, n, name, func, *args, recalculate=calc)
        ref = audit.reference(10, f"edit:{n}")
        with (
            patch.object(bot, "ready_check", {"active": True}),
            check.assertRaises(audit.Conflict),
        ):
            audit.reverse(bot, guild, actor, 123, ref, n + 100, None)
        with check.assertRaises(audit.Conflict):
            audit.reverse(bot, guild, NS(id=123, roles=[]), 123, ref, n + 200, None)
        audit.reverse(bot, guild, actor, 123, ref, n + 300, None)
        if name == 'Role preferences updated':
            assert database.get_player(123)['avoided_role'] == 'Jungle'
        assert database.get_player(123) == original
    second = edit(102, 1200)
    with database.connect() as db:
        db.execute("UPDATE players SET rating=1300")
        db.execute("UPDATE players SET rating=1200")
    with check.assertRaises(audit.Conflict):
        audit.reverse(bot, guild, actor, 123, second, 203, None)
    assert database.get_player(123)["rating"] == 1200
    with database.connect() as db:
        for status in ("pending", "success"):
            audit.record(db, 10, 123, "System", "Old", outcome=status)
        db.execute(
            "UPDATE pcl_audit_events SET created=now()-interval '3 months' WHERE action='Old'"
        )
        for month, day in (("2024-04-30", 29), ("2025-04-30", 28)):
            cutoff = audit.CUTOFF.replace("now()", f"'{month}T00:00:00Z'::timestamptz")
            assert (
                db.execute("SELECT " + cutoff + " AT TIME ZONE 'UTC'").fetchone()[0].day
                == day
            )
    audit.cleanup()
    assert read.diagnostics(10)["removed"] == 1
    with database.connect() as db:
        assert db.execute(
            "SELECT outcome FROM pcl_audit_events WHERE action='Old'"
        ).fetchall() == [("pending",)]
        assert db.execute(
            "SELECT 1 FROM ticket_activity WHERE event_key='ticket:44:staff-close'"
        ).fetchone()
    print("PostgreSQL audit projection, concurrency, reversal and retention passed")


if __name__ == "__main__":
    schema = "audit_" + uuid4().hex
    local = "host=127.0.0.1 port=55471 dbname=postgres user=fixture"
    with psycopg.connect(local, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = local + f" options=-csearch_path={schema}"
            exercise()
        finally:
            conn.execute(f"DROP SCHEMA {schema} CASCADE")
