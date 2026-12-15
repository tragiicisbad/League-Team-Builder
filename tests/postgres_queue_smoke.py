"""Queue recovery with a disposable localhost PostgreSQL schema and fictional IDs."""
import json
from uuid import uuid4

import psycopg

import queue_recovery as recovery


def exercise(db):
    recovery.setup_activity(db)
    db.execute("CREATE TABLE bot_queue_state (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
    check = dict(id=uuid4().hex, panel=100, guild=10, mode="captains", confirmed=set(range(1, 10)))
    players = dict.fromkeys((9, 7, 2, 5, 4, 6, 8, 3, 1, 10))
    waiting = dict.fromkeys((22, 15, 19))
    recovery.save(db, dict(ready={"id": check["id"]}, players=players, waitlist=waiting))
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
