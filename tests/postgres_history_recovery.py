"""Synthetic integration and timing checks. Fixed localhost DSN, isolated schema."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import gc
import json
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

import psycopg

import database as db
import historical_identity_recovery as h
from postgres_relationships_smoke import LOCAL, NAMES, TEAM, UID, report, record
import riot_integration

ACTOR = UID + 99


def commit(plan, actor, challenge=""):
    h.commit(plan, actor, challenge, authorize=lambda uid: uid == ACTOR)


def legacy():
    return db.save_match("blue", NAMES[:5], NAMES[5:], 800, 800, 25)


def preserved():
    with db.connect() as conn:
        return [conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()
                for t in ("players", "matches", "season_match_history", "season_player_history")]


def attempt(plan):
    try:
        commit(plan, ACTOR)
        return True
    except h.ReviewError:
        return False


def verify():
    db.setup_database()
    riot_integration.setup()
    for p in TEAM:
        db.save_player(p["discord_id"], p["name"], "Silver IV", 800, "Mid", "ADC", "Jungle")
    one, two = legacy(), legacy()
    with db.connect() as conn:
        conn.execute("UPDATE players SET wins=15,losses=6 WHERE discord_id=%s", (UID,))
    original = preserved()
    a = h.audit_history()
    assert not a.history and a.counts["potential"] == 2 and a.kinds["probable"] == 20
    assert report().summary.games == 0
    import seasonal_title_storage as titles
    ids = [p["discord_id"] for p in TEAM]
    assert titles.read(10, ids)[0]["awards"]["grinder"]["text"] == "21 games"
    plan = h.preview(a, ACTOR, "reject", slots=[(one, 0)])
    assert not h.audit_history().history and original == preserved()
    assert not attempt(replace(plan, expires=0))
    commit(plan, ACTOR)
    assert h.audit_history().kinds["unresolved"] == 1
    try:
        with db.connect() as conn:
            conn.execute("DELETE FROM history_events")
        raise AssertionError("audit events must be immutable")
    except psycopg.errors.RaiseException:
        pass
    for i in range(10):
        a = h.audit_history()
        assert not a.ready
        scopes = [[(one, i)], [(two, i)]] if i == 0 else [[(one, i), (two, i)]]
        for slots in scopes:
            commit(h.preview(h.audit_history(), ACTOR, "confirm", slots=slots,
                               uid=UID+i, note="Fictional evidence"), ACTOR)
        assert report().summary.games == 0
    a = h.audit_history()
    plan = h.preview(a, ACTOR, "apply")
    with db.connect() as conn:
        conn.execute("UPDATE players SET name='Changed' WHERE discord_id=%s", (UID,))
    assert not attempt(plan)
    with db.connect() as conn:
        conn.execute("UPDATE players SET name='Test0' WHERE discord_id=%s", (UID,))
    plan = h.preview(h.audit_history(), ACTOR, "apply")
    # The third JSON encoding is the audit entry, after both projection writes.
    with patch.object(h, "Jsonb", side_effect=[h.Jsonb({}), h.Jsonb({}), RuntimeError("interrupted")]):
        try:
            attempt(plan)
            raise AssertionError("failure expected")
        except RuntimeError:
            pass
    assert not report().summary.games
    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(attempt, [plan, plan])) == 1
    assert not attempt(plan)
    assert report().summary.games == 2 and original == preserved()
    assert titles.read(10, ids)[0]["awards"]["grinder"]["text"] == "21 games"
    db.setup_database()
    a = h.audit_history()
    assert a.counts["eligible"] == 2 and not a.ready
    assert h.event_detail(a.history[0][0], 0)[2]["links"][0][3] == ACTOR
    commit(h.preview(a, ACTOR, "revoke", slots=[(one, 0)]), ACTOR)
    assert report().summary.games == 1
    commit(h.preview(h.audit_history(), ACTOR, "confirm", slots=[(one, 0)], uid=UID), ACTOR)
    newer = h.preview(h.audit_history(), ACTOR, "apply")
    commit(newer, ACTOR)
    assert report().summary.games == 2
    undo = h.preview(h.audit_history(), ACTOR, "undo", batch=plan.batch)
    assert undo.slots == ((two, None),)
    commit(undo, ACTOR)
    assert report().summary.games == 1 and original == preserved()
    assert titles.read(10, ids)[0]["awards"]["grinder"]["text"] == "21 games"
    board = titles.read(10, ids, False)[0]
    db.full_season_rollover("Archive", gid=10, members=ids,
        token=titles.rollover_token("Archive", board), actor=UID)
    assert legacy() == one and report().summary.games == 1
    assert report().archives[0][0] == "Archive"
    a = h.audit_history()
    assert len(a.ready) == 1 and a.ready[0].key < 0
    stale = h.preview(a, ACTOR, "apply")
    with ThreadPoolExecutor(1) as pool:
        with db.connect() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            before = h.scan(conn)
            pool.submit(record).result(timeout=5)
            assert h.scan(conn).token == before.token
    assert not attempt(stale)
    old = h.preview(h.audit_history(), ACTOR, "apply")
    commit(old, ACTOR)
    assert report().summary.games == 3
    commit(h.preview(h.audit_history(), ACTOR, "undo", batch=newer.batch), ACTOR)
    assert report().summary.games == 2
    with db.connect() as conn:
        conn.execute("DELETE FROM season_match_history")
    assert report().summary.games == 1 and h.audit_history().history
    # A changed source is quarantined, but remains undoable even while hidden.
    with db.connect() as conn:
        conn.execute("DELETE FROM matches")
    mixed = [TEAM[0], *NAMES[1:5]]
    number = db.save_match("blue", mixed, NAMES[5:], 800, 800, 25)
    with db.connect() as conn:
        conn.execute("UPDATE matches SET date_played='2026-09-01 12:00'")
        conn.execute("""INSERT INTO riot_games(code,token,snapshot,status,winner,local_match_id,created_at)
            VALUES ('demo','fixture',%s::jsonb,'completed','blue',%s,'2026-09-01 11:15+00')""",
                     (json.dumps({"blue": TEAM[:5], "red": TEAM[5:]}), number))
    a = h.audit_history()
    assert len(a.ready) == 1 and a.kinds["verified"] == 9 and not report().summary.games
    verified = h.preview(a, ACTOR, "apply")
    commit(verified, ACTOR)
    assert report().summary.games == 1
    with db.connect() as conn:
        conn.execute("UPDATE matches SET winner='red'")
    assert not report().summary.games
    a = h.audit_history()
    assert a.matches[number].dormant
    commit(h.preview(a, ACTOR, "undo", batch=verified.batch), ACTOR)
    with db.connect() as conn:
        conn.execute("UPDATE matches SET winner='blue'")
    assert not report().summary.games
    with db.connect() as conn:
        conn.execute("DELETE FROM riot_games")
    print("Review, evidence freshness, interruption, concurrent approval, revocation, rollover and preservation passed")


def benchmark(size):
    with db.connect() as conn:
        conn.execute("TRUNCATE history_links,matches,season_match_history")
        conn.execute("""INSERT INTO matches(date_played,winner,blue_team,red_team,blue_rating,red_rating,rating_change)
            SELECT '2026-09-01 12:00','red',%s,%s,800,800,30 FROM generate_series(1,%s)""",
                     (json.dumps(NAMES[:5]), json.dumps(NAMES[5:]), size))
    gc.collect()
    start = perf_counter()
    a = h.audit_history()
    elapsed = perf_counter()-start
    assert a.counts["potential"] == size and not a.ready and a.kinds["probable"] == size*10
    print(f"{size:,} legacy matches / {size*10:,} occurrences · {elapsed:.3f}s read-only audit")
    if size == 1000:
        plan = h.preview(a, ACTOR, "confirm", slots=[(key, 0) for key in a.matches], uid=UID)
        assert not attempt(plan)
        commit(plan, ACTOR, "CONFIRM 1000")
        assert h.audit_history().kinds["confirmed"] == 1000


if __name__ == "__main__":
    schema = "recovery_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as control:
        control.execute(f"CREATE SCHEMA {schema}")
        try:
            db.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
            verify()
            for size in (1000, 10000, 50000):
                benchmark(size)
        finally:
            control.execute(f"DROP SCHEMA {schema} CASCADE")
