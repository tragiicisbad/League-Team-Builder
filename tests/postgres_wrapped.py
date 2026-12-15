"""Local disposable schema only. Exercise real rollover, rollback and announcement recovery."""
import asyncio
from datetime import datetime
from unittest.mock import patch
from uuid import uuid4

import psycopg
import database as db
import riot_integration
import seasonal_title_storage as titles
import wrapped_store as store
import wrapped_release as release
from postgres_relationships_smoke import TEAM, NAMES, UID, verify_result_writer
from test_command_directory import Fixture

LOCAL = "host=127.0.0.1 port=55532 dbname=postgres user=opgg"
IDS = [p["discord_id"] for p in TEAM]


def rollover(year):
    name = "Winter"
    board = titles.read(42, IDS)[0]
    with patch.object(db, "datetime") as clock:
        clock.now.return_value = datetime(year, 12, 1, 10, 30)
        db.full_season_rollover(name, gid=42, members=IDS, actor=10, token=titles.rollover_token(name, board))


async def exercise():
    db.setup_database()
    db.setup_database()
    riot_integration.setup()
    for p in TEAM:
        db.save_player(p["discord_id"], p["name"], "Silver IV", 800, "Mid", "ADC")
    with db.connect() as c:
        c.execute("UPDATE players SET wins=3,losses=2")
        c.execute("UPDATE players SET wins=2 WHERE discord_id=%s", (UID+9,))
        assert not c.execute("SELECT * FROM wrapped_observations").fetchall()
    assert "next rollover" in store.readiness()
    rollover(2026)
    assert "10 starting" in store.readiness()
    first, = store.list_seasons(42, False)
    assert not first.active and first.eligible == first.placed == 9
    assert not store.list_seasons(42)
    with db.connect() as c:
        assert c.execute("SELECT DISTINCT overall FROM wrapped_places").fetchall() == [(1,)]
        assert c.execute("SELECT count(*) FROM wrapped_observations").fetchone()[0] == 10
    _, starting = db.save_player(UID+20, "Midseason", "Silver IV", 800, "Mid", "ADC")
    with db.connect() as c:
        assert c.execute("SELECT scores[1] FROM wrapped_observations WHERE player=%s", (UID+20,)).fetchall() == [(starting,)]
    await verify_result_writer()
    with db.connect() as c:
        assert c.execute("SELECT count(*) FROM wrapped_observations WHERE kind='game'").fetchone()[0] == 0
        assert c.execute("SELECT count(*) FROM wrapped_observations WHERE kind='start'").fetchone()[0] == 11
        c.execute("UPDATE players SET rating=2010 WHERE discord_id=%s", (UID,))
    import bot
    for index in range(10):
        with db.connect() as c:
            def save():
                return db.save_match("blue", NAMES[:5], NAMES[5:], 800, 800, 30, assignments=TEAM, mode="open",
                                     result_message_id=90000+index, transaction=c)
            mid = save()
            assert mid and save() is None
            before = store.before_result(c, TEAM)
            for p in TEAM:
                db.update_player_after_match(p["discord_id"], p["assigned_role"],
                    won=p["discord_id"] < UID+5, transaction=c)
                bot.update_overall_rating_from_selected_roles(p["discord_id"], transaction=c)
            store.after_result(c, before, mid)
            store.after_result(c, before, mid)
    rollover(2027)
    second, old = store.list_seasons(42, False)
    assert second.name == old.name and second.sid != old.sid and second.observed == 10
    assert not second.active and not old.active
    f = Fixture()
    with f.transport(), patch.object(db, "membership_guild_id", return_value=42):
        await f.setup()
        cid = f.state["player"]
        release.select_destination(42, cid)
        f.fail = True
        try:
            await release.publish(f.guild, second, "publish", 10, cid)
        except OSError:
            pass
        else:
            raise AssertionError("Expected interrupted send")
        assert not store.list_seasons(42)
        await release.publish(f.guild, second, "publish", 10, cid)
        current, = store.list_seasons(42)
        await release.publish(f.guild, current, "restore")
        assert len(f.messages) == 1
        data = store.load(42, current, UID)
        assert data["games"] == 10 and data["hot"] == 10 and data["roles"]["Top"] == (10,10)
        assert data["peak"] == 2010 and data["adjustments"] >= 1 and data["gain"] > 0
        assert data["daily"] == 10 and data["lane_peaks"][0] == data["scores"][1]
        assert data["people"] and data["titles"]
        assert store.load(42, current, UID+20) == 0
        await release.publish(f.guild, old, "publish", 10, cid)
        current, previous = store.list_seasons(42)
        assert store.load(42, previous, UID+9) == 4
        sparse = store.load(42, previous, UID)
        assert sparse["games"] == 5 and "start" not in sparse and not sparse["series"]
        await release.publish(f.guild, current, "withdraw", 10, cid)
        withdrawn = store.list_seasons(42, False)[0]
        assert not withdrawn.active
        await release.publish(f.guild, withdrawn, "publish", 10, cid)
        assert len(f.messages) == 2
        try:
            store.live(42, current)
        except store.Unavailable:
            pass
        else:
            raise AssertionError("Stale revision authorized")
        assert store.load(42, store.list_seasons(42)[0], UID) == data
    print("Wrapped release, repeated season names, five-game boundary, snapshots, observations and rollback passed")


if __name__ == "__main__":
    schema = "wrapped_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        try:
            db.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
            asyncio.run(exercise())
        finally:
            conn.execute(f"DROP SCHEMA {schema} CASCADE")
