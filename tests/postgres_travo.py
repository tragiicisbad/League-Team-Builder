"""Local PostgreSQL only. Prove durable intent, unique events and season boundaries."""
from datetime import datetime, timedelta
from uuid import uuid4
from unittest.mock import patch

import psycopg
import database
import travo_store as store
from postgres_relationships_smoke import LOCAL


def exercise():
    sid = uuid4()
    now = datetime(2026, 12, 22, 12, tzinfo=store.ET)
    with database.connect() as db:
        db.execute("CREATE TABLE title_seasons(id uuid PRIMARY KEY, finalized timestamptz)")
        db.execute("INSERT INTO title_seasons VALUES (%s,NULL)", (sid,))
        db.execute(store.SCHEMA)
        db.execute(store.SCHEMA)
    state = dict(phase="applying", post=111, started=now.timestamp(), season=store.current())
    assert state["season"] == str(sid)
    store.save(42, state)
    assert store.load(42) == state
    assert "0 all-time" in store.summary(42, now)
    state["phase"] = "muted"
    store.save(42, state)
    store.save(42, state)
    store.save(42, dict(state, post=112, started=(now - timedelta(days=1)).timestamp()))
    store.save(42, dict(state, post=113, season=None, started=(now - timedelta(days=5)).timestamp()))
    store.save(43, dict(state, post=114))
    store.save(42, {"cooldown": 123})
    assert "1 today · 2 this week · 2 this season · 3 all-time" in store.summary(42, now)
    assert not store.load(42, "Nato")
    for _ in range(2):
        store.save(42, dict(state, post=115), "Nato")
    assert store.load(42, "Nato")["post"] == 115
    assert store.load(42) == {"cooldown": 123}
    assert "Nato vote mutes** · 1 today · 1 this week · 1 this season · 1 all-time" in store.summary(42, now)
    with database.connect() as db, patch.object(store, "target", lambda uid: uid == 8):
        assert store.personal(db, 42, sid, 8) == 2
        assert store.personal(db, 42, sid, 9) is None
        db.execute("UPDATE title_seasons SET finalized=now()")
    assert "0 this season · 3 all-time" in store.summary(42, now)
    print("PASS voice vote recovery, idempotence and seasonal totals")


if __name__ == "__main__":
    schema = "travo_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as control:
        control.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
            exercise()
        finally:
            control.execute(f"DROP SCHEMA {schema} CASCADE")
