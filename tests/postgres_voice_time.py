"""Run with PYTHONPATH=. on a disposable localhost PostgreSQL port 55683."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg

import community_store
import database
import voice_time as voice

LOCAL = "host=127.0.0.1 port=55683 dbname=postgres user=opgg"


def exercise():
    database.setup_database()
    database.setup_database()
    guild = 42
    start = datetime(2026, 1, 5, 4, 59, tzinfo=UTC)
    boundary = start + timedelta(seconds=90)
    successor = uuid4()
    community_store.save(guild, 0, {"enabled": True})
    with database.connect() as db:
        season = db.execute("SELECT id FROM title_seasons WHERE finalized IS NULL").fetchone()[0]
    batch = [(start, {1: start, 2: start}), (start + timedelta(seconds=75), {1: start})]
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: voice.persist(guild, batch), range(2)))
    with database.connect() as db:
        one = voice.personal(db, guild, season, 1)
        assert one == dict(total="0h 01m", longest="0h 01m", days=2, streak=2)
        assert voice.personal(db, guild, season, 3) is None
        assert voice.personal(db, 43, season, 1) is None
        panel = voice.community(db, guild, season, batch[-1][0])
        assert panel["connected"] == 1 and panel["peak"] == 2
        assert panel["today"] == panel["week"] == "<1m"
        assert panel["month"] == panel["lifetime"] == "0h 02m"
        db.execute("UPDATE title_seasons SET archived='fixture', finalized=%s WHERE id=%s",
                   (boundary, season))
        db.execute("INSERT INTO title_seasons(id,name,archived) VALUES (%s,'Fixture','')", (successor,))
    waiting = community_store.load(guild, [])
    assert set(waiting) == {"voice"} and waiting["voice"]["lifetime"] == "0h 02m"
    end = boundary + timedelta(seconds=60)
    voice.persist(guild, [batch[-1], (end, {})])
    # Simulate a new process with a fresh baseline, skipping offline hours.
    restart = end + timedelta(hours=5)
    voice.persist(guild, [(restart, {1: restart}), (restart + timedelta(seconds=35), {})])
    with database.connect() as db:
        assert db.execute("SELECT sum(seconds) FROM voice_days").fetchone()[0] == 260
        assert db.execute("SELECT sum(seconds) FROM wrapped_voice").fetchone()[0] == 260
        assert db.execute("SELECT seconds,longest FROM wrapped_voice WHERE season=%s AND member_id=1",
                          (successor,)).fetchone() == (95, 60)
        assert voice.personal(db, guild, successor, 2) is None
        panel = voice.community(db, guild, successor, restart + timedelta(hours=1))
        assert panel["connected"] is None and panel["season"] == "0h 01m"
        assert panel["lifetime"] == "0h 04m"
    print("PASS: duplicate writers, midnight, season split, private reads, totals and cold restart")


if __name__ == "__main__":
    schema = "voice_time_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as control:
        control.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
            exercise()
        finally:
            control.execute(f"DROP SCHEMA {schema} CASCADE")
