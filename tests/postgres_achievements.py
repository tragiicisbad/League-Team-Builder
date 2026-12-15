"""Disposable localhost integration. Run in fresh processes for independent peak RSS."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
import sys
from time import perf_counter
from statistics import median
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import discord
import psycopg

import achievement_discord as ui
import achievement_storage as store
import achievement_recovery as recovery
import achievement_notifications as notices
import historical_identity_recovery as history
import database as db
import riot_integration
from postgres_relationships_smoke import LOCAL, UID, NAMES, TEAM, record, Counted
from relationship_discord import PlayerView

ADMIN = UID + 8000


def players(size):
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO players(discord_id,name,rank,rating,top_rating,jungle_rating,
            mid_rating,adc_rating,support_rating,primary_role,secondary_role)
            SELECT %s::bigint+i,'Fixture'||i,'Gold IV',1000,1000,1000,1000,1000,1000,'Top','Mid'
            FROM generate_series(0,%s) i""",
            (UID, size - 1),
        )


def games(size, count):
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO matches(date_played,winner,blue_team,red_team,blue_rating,red_rating,
            rating_change,relationship_ids,relationship_roles,relationship_mode)
            SELECT to_char(timestamp '2025-01-01' + n*interval '10 min','YYYY-MM-DD HH24:MI'),
                CASE WHEN (n / 7) %% 3=0 THEN 'red' ELSE 'blue' END,
                %s,%s,800,800,25,ARRAY(SELECT %s::bigint + ((n*10+i+n/(%s/10)) %% %s)
                FROM generate_series(0,9) i),%s,'open' FROM generate_series(0,%s) n""",
            (
                json.dumps(NAMES[:5]),
                json.dumps(NAMES[5:]),
                UID,
                size,
                size,
                [v["assigned_role"] for v in TEAM],
                count - 1,
            ),
        )


def scalar(sql):
    with db.connect() as conn:
        return conn.execute(sql).fetchone()[0]


def inventory():
    return ui.read(42, [UID], UID)[0]


def approve(plan):
    return recovery.confirm(plan, ADMIN, lambda: True)


def verify():
    players(10)
    record()
    store.setup()
    store.setup()
    assert store.process() == 0
    plan = recovery.preview(ADMIN)
    assert plan.games == 1 and plan.players == 10 and not inventory()
    assert not scalar("SELECT count(*) FROM ach_events")
    record()
    try:
        approve(plan)
        raise AssertionError("stale approval accepted")
    except store.Changed:
        pass
    plan = recovery.preview(ADMIN)
    calls = iter([True, False])
    try:
        recovery.confirm(plan, ADMIN, lambda: next(calls))
        raise AssertionError("permission loss did not roll back")
    except store.Changed:
        pass
    assert not inventory()
    assert approve(plan) == 10
    assert not scalar("SELECT count(*) FROM ach_outbox")
    assert approve(recovery.preview(ADMIN)) == 0
    assert "games_1" in inventory()["unlocked"]
    for actor, title in [(UID + 1, "The Victor"), (UID, "The Champion")]:
        try:
            ui.read(42, [UID], UID, ("equip", title), actor)
            raise AssertionError("illegal title")
        except store.Changed:
            pass
    ui.read(42, [UID], UID, ("equip", "The Victor"), UID)
    store.setup()
    assert ui.read(42, [UID], UID)[1] == "The Victor"
    with db.connect() as conn:
        conn.execute("UPDATE players SET rating=4000")
        conn.execute("INSERT INTO pcl_membership(guild_id,discord_id,present) VALUES(42,%s,false)", (UID,))
        assert UID not in store.eligible(conn, 42, [UID])
        conn.execute("UPDATE pcl_membership SET present=true")
    assert ui.read(42, [UID], UID)[1] == "The Victor"
    record()

    def race():
        try:
            return store.process()
        except (store.Changed, psycopg.errors.SerializationFailure):
            return 0

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(lambda _: race(), range(2))) == 10
    assert "run_3" in inventory()["unlocked"]
    assert scalar("SELECT count(*) FROM ach_outbox") == 5
    ui.read(42, [UID], UID, ("notice", 6), UID)
    guild = fake_guild(10)
    guild.members[1].send.side_effect = discord.Forbidden(NS(status=403, reason="closed"), {"code": 50007})
    with patch.object(db, "membership_guild_id", return_value=42):
        asyncio.run(notices.deliver(guild))
        asyncio.run(notices.deliver(guild))
    assert not guild.members[0].send.called and guild.members[1].send.await_count == 1
    assert scalar("SELECT count(*) FROM ach_outbox WHERE state='failed'") == 1
    assert scalar("SELECT count(*) FROM ach_outbox WHERE state='sent'") == 3
    with db.connect() as conn:
        conn.execute("DELETE FROM matches WHERE id=3")
    store.process()
    assert "run_3" not in inventory()["unlocked"]
    db.full_season_rollover("Fixture")
    store.process()
    assert ui.read(42, [UID], UID)[1] == "The Victor"
    assert "current" not in inventory()["unlocked"]["season_games_1"]
    record()
    store.process()
    assert len(inventory()["unlocked"]["season_games_1"]) == 2
    assert approve(recovery.preview(ADMIN, UID)) == 0
    with db.connect() as conn:
        conn.execute("DELETE FROM matches")
        conn.execute("DELETE FROM season_match_history")
    store.process()
    assert not inventory().get("unlocked")
    assert ui.read(42, [UID], UID)[1] is None
    assert scalar("SELECT count(*) FROM ach_events WHERE detail->'lost' ? 'wins_1'") > 0
    print("Backfill, stale authorization, replay, delivery, worker race, rollback and season checks passed")


def historical():
    # A real scoped recovery and its independent reversal.
    mid = db.save_match("blue", NAMES[:5], NAMES[5:], 800, 800, 25)
    for i in range(10):
        plan = history.preview(history.audit_history(), ADMIN, "confirm", slots=[(mid, i)], uid=UID + i)
        history.commit(plan, ADMIN, authorize=lambda actor: actor == ADMIN)
    plan = history.preview(history.audit_history(), ADMIN, "apply")
    history.commit(plan, ADMIN, authorize=lambda actor: actor == ADMIN)
    store.process()
    assert not inventory().get("unlocked")
    assert recovery.preview(ADMIN).games == 1
    approve(recovery.preview(ADMIN))
    assert inventory()["sources"][0][-1] == "confirmed"
    ui.read(42, [UID], UID, ("equip", "The Victor"), UID)
    undo = history.preview(history.audit_history(), ADMIN, "undo", batch=plan.batch)
    history.commit(undo, ADMIN, authorize=lambda actor: actor == ADMIN)
    store.process()
    assert not inventory().get("unlocked") and ui.read(42, [UID], UID)[1] is None
    assert scalar("SELECT count(*) FROM matches") == 1
    print("Scoped recovery, approved import and identity reversal passed")


def firsts():
    players(10)
    store.setup()
    for i in range(9):
        record()
    approve(recovery.preview(ADMIN))
    assert not scalar("SELECT count(*) FROM ach_outbox")
    recovery.configure(ADMIN, 123, lambda: True)
    for i in range(5):
        ui.read(42, [UID + i], UID + i, ("public", True), UID + i)
    record()

    def process():
        try:
            store.process()
        except (store.Changed, psycopg.errors.SerializationFailure):
            pass

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: process(), range(2)))
    assert scalar("SELECT cardinality(owners) FROM ach_firsts WHERE award='run_10' AND NOT historical") == 5
    assert scalar("SELECT count(*) FROM ach_outbox WHERE channel=123 AND 'run_10'=ANY(awards)") == 1
    assert not store.process()
    assert approve(recovery.preview(ADMIN)) == 0
    assert scalar("SELECT count(*) FROM ach_firsts WHERE award='run_10'") == 1
    ui.read(42, [UID], UID, ("public", False), UID)
    assert not any(channel for _, channel, _ in notices.claim(42, range(UID, UID + 10)))
    print("Tied firsts, concurrency, consent suppression and uniqueness passed")


def concurrent():
    players(10)
    store.setup()
    record()
    plan = recovery.preview(ADMIN)
    with ThreadPoolExecutor(1) as pool:

        def during(stage):
            if stage.startswith("Saving"):
                pool.submit(record).result(timeout=5)

        recovery.confirm(plan, ADMIN, lambda: True, during)
    assert scalar("SELECT count(*) FROM ach_jobs") == 1
    store.process()
    assert inventory()["progress"]["games_5"] == 2
    assert scalar("SELECT count(*) FROM ach_jobs") == 0
    record()
    db.full_season_rollover("Before worker")
    store.process()
    assert inventory()["progress"]["games_5"] == 3
    assert "current" not in inventory()["unlocked"]["season_games_1"]
    print("Concurrent result survived backfill snapshot and undrained rollover")


def fake_guild(size):
    guild = NS(id=42)
    guild.members = [
        NS(
            id=UID + i,
            display_name=f"Sample{i}",
            guild=guild,
            bot=False,
            roles=[NS(name="Verified")],
            send=AsyncMock(),
        )
        for i in range(size)
    ]
    return guild


def peak():
    if os.name == "nt":
        import subprocess

        return (
            int(
                subprocess.check_output(
                    [
                        "powershell",
                        "-NoProfile",
                        "-Command",
                        f"(Get-Process -Id {os.getpid()}).PeakWorkingSet64",
                    ]
                )
            )
            / 1024**2
        )
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


async def benchmark(size, count):
    players(size)
    games(size, count)
    store.setup()
    guild = fake_guild(size)
    with (
        patch.object(db, "membership_guild_id", return_value=42),
        patch.object(db, "connect", lambda: Counted.connect(db.DATABASE_URL)),
    ):

        def measure(label, fn, runs=1):
            times = []
            for _ in range(runs):
                Counted.statements = 0
                start = perf_counter()
                value = fn()
                times.append((perf_counter() - start) * 1000)
            print(f"{label}: {median(times):.1f}ms / {Counted.statements} direct executes")
            return value

        plan = measure("preview", lambda: recovery.preview(ADMIN))
        assert plan.games == count and plan.players == size
        measure("backfill", lambda: approve(plan))
        member = guild.members[0]
        measure("profile", lambda: ui.profile_text(UID, guild), 5)

        def dashboard():
            view = PlayerView(UID, member)
            output = ui.render(view, "Sample", ui.read(42, ui.members(guild), UID), ui.members(guild))
            assert len(output) < 6000
            view.stop()

        measure("dashboard", dashboard, 5)
        measure("write with enqueue", record)
        measure("worker", store.process)

        # Measure marginal trigger cost with the same connection and rolled-back writes.
        def marginal(enabled):
            with db.connect() as conn:
                conn.execute(
                    f"ALTER TABLE matches {'ENABLE' if enabled else 'DISABLE'} TRIGGER achievement_live"
                )
                samples = []
                for _ in range(31):
                    start = perf_counter()
                    conn.execute("""INSERT INTO matches(date_played,winner,blue_team,red_team,
                        blue_rating,red_rating,rating_change,relationship_ids,relationship_roles,relationship_mode)
                        SELECT date_played,winner,blue_team,red_team,blue_rating,red_rating,rating_change,
                        relationship_ids,relationship_roles,relationship_mode FROM matches WHERE id=1""")
                    samples.append((perf_counter() - start) * 1000)
                conn.rollback()
                return median(samples[1:])

        print(f"Insert with / without enqueue: {marginal(True):.3f} / {marginal(False):.3f} ms")
        print(f"{size} players / {count} games / peak {peak():.1f} MiB")


if __name__ == "__main__":
    with psycopg.connect(LOCAL, autocommit=True) as control:
        for case in ["benchmark"] if len(sys.argv) > 1 else ["verify", "firsts", "concurrent"]:
            namespace = "achievements_" + uuid4().hex
            control.execute(f"CREATE SCHEMA {namespace}")
            try:
                db.DATABASE_URL = LOCAL + f" options=-csearch_path={namespace}"
                db.setup_database()
                riot_integration.setup()
                if case == "benchmark":
                    asyncio.run(benchmark(*map(int, sys.argv[1:])))
                elif case == "verify":
                    verify()
                    historical()
                elif case == "firsts":
                    firsts()
                else:
                    concurrent()
            finally:
                control.execute(f"DROP SCHEMA {namespace} CASCADE")
