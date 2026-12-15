"""Queue recovery with a disposable localhost PostgreSQL schema and fictional IDs."""
import json
from datetime import datetime, timezone, timedelta
import queue_enforcement as penalties
import queue_commands as commands
from uuid import uuid4

import psycopg

import queue_recovery as recovery


def exercise(db):
    recovery.setup_activity(db)
    db.execute("CREATE TABLE bot_queue_state (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
    check = dict(id=uuid4().hex, panel=100, guild=10, mode="captains", confirmed=set(range(1, 10)))
    players = dict.fromkeys((9, 7, 2, 5, 4, 6, 8, 3, 1, 10))
    waiting = dict.fromkeys((22, 15, 19))
    recovery.save(db, dict(ready={"id": check["id"], "confirmed": sorted(check["confirmed"])}, players=players, waitlist=waiting))
    result = recovery.recover(players, waiting, check["confirmed"], lambda *_: True)
    snapshot = dict(ready=None, players=result.players, waitlist=result.waiting)
    with db.transaction(force_rollback=True):
        recovery.commit(db, check, snapshot, result)
    assert not db.execute("SELECT 1 FROM ticket_activity").fetchone()
    with db.transaction():
        recovery.commit(db, check, snapshot, result)
    try:
        with db.transaction():
            recovery.commit(db, check, snapshot, result)
    except ValueError:
        pass
    else:
        raise AssertionError("Superseded generation committed twice")
    stored = json.loads(db.execute("SELECT payload FROM bot_queue_state").fetchone()[0])
    assert list(map(int, stored["players"])) == list(players)[:-1] + [22]
    assert list(map(int, stored["waitlist"])) == [15, 19]
    assert db.execute("SELECT count(*) FROM ticket_activity").fetchone() == (3,)
    penalties.setup(db)
    penalties.setup(db)
    now = datetime(2026, 12, 15, tzinfo=timezone.utc)
    config = penalties.Policy(True)
    with db.transaction():
        penalties.record(db, 10, 30, "disabled", "open", penalties.Policy(), now)
        assert not penalties.status(db, 10, 30, now).misses
        for count in range(1, 6):
            when = now + timedelta(hours=count * 2)
            for _ in range(2):
                penalties.record(db, 10, 30, str(count), "open", config, when)
            current = penalties.status(db, 10, 30, when)
            assert len(current.misses) == count and current.review == (count == 5)
            assert current.until == penalties.escalate(count, config, when)[2]
            if current.until:
                assert penalties.status(db, 10, 30, current.until).restriction is None
        later = penalties.status(db, 10, 30, now + timedelta(hours=26))
        assert len(later.misses) == 4 and later.review
        expired = penalties.status(db, 10, 30, now + timedelta(hours=36))
        assert not expired.misses and expired.review
    with db.transaction():
        held = penalties.status(db, 10, 30, when)
        forgiven = commands.apply(db, 10, 30, 90, "forgive", "3", held, "Fixture", when)
        assert forgiven.review and len(forgiven.misses) == 4
        try:
            commands.apply(db, 10, 30, 90, "resolve", None, held, "Stale decision", when)
        except ValueError:
            pass
        else:
            raise AssertionError("Stale staff decision committed")
        current = penalties.status(db, 10, 30, when)
        assert not commands.apply(db, 10, 30, 90, "resolve", None, current, "Reviewed", when).restriction
        for i in range(3):
            penalties.record(db, 10, 31, f"case{i}", "open", config, when + timedelta(hours=i))
        at = when + timedelta(hours=2)
        current = penalties.status(db, 10, 31, at)
        commands.apply(db, 10, 31, 90, "forgive", "case0", current, "Service interruption", at)
        current = penalties.status(db, 10, 31, at)
        assert current.until == at + timedelta(minutes=10)
        assert len(current.misses) == 2
        db.execute("UPDATE pcl_queue_limits SET review=TRUE WHERE player=31")
        current = penalties.status(db, 10, 31, at)
        commands.apply(db, 10, 31, 90, "clear", None, current, "Clear timer only", at)
        current = penalties.status(db, 10, 31, at)
        assert not current.until and current.review and len(current.misses) == 2
        embed, more = commands.dashboard(db, 10, 0, at)
        assert "Review required" in embed.description and more
        assert "activity" not in commands.dashboard(db, 99, 0, at)[0].description
    print("Staff forgiveness, stale preview, cooldown, mandatory review and dashboard passed")
    print("Rolling penalties, expiry, deduplication and mandatory review passed")
    print("Queue generation, FIFO recovery, activity and rollback passed")


if __name__ == "__main__":
    schema = "queue_" + uuid4().hex
    with psycopg.connect("host=127.0.0.1 port=55471 dbname=postgres user=fixture", autocommit=True) as db:
        db.execute(f"CREATE SCHEMA {schema}")
        try:
            db.execute(f"SET search_path TO {schema}")
            exercise(db)
        finally:
            db.execute(f"DROP SCHEMA {schema} CASCADE")
