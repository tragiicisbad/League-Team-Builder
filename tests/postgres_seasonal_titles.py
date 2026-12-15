"""Disposable PostgreSQL only. Synthetic, fixed localhost, schema isolated."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from unittest.mock import patch
import psycopg
import database as db
from postgres_relationships_smoke import LOCAL, TEAM, UID, record
import seasonal_title_storage as store

IDS = [p["discord_id"] for p in TEAM]


def read(ids=IDS):
    return store.read(10, ids)


def refused(fn):
    try:
        fn()
    except store.Changed:
        return True
    return False


def run():
    db.setup_database()
    with db.connect() as c:
        c.execute("""CREATE TABLE ach_profiles(uid bigint,equipped text);
            CREATE TABLE ach_jobs(job int);
            CREATE FUNCTION enqueue_achievement() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN INSERT INTO ach_jobs VALUES(1); RETURN NULL; END $$;
            CREATE TRIGGER achievement_live AFTER INSERT ON matches FOR EACH ROW EXECUTE FUNCTION enqueue_achievement()""")
        c.execute("INSERT INTO ach_profiles VALUES(%s,'Obsolete')", (UID,))
    db.setup_database()
    db.setup_database()
    for p in TEAM:
        db.save_player(p["discord_id"], p["name"], "Silver IV", 800, "Mid", "ADC", "Jungle")
    assert not any(a["uid"] for a in read()[0]["awards"].values())
    for n in range(1, 4):
        name = f"Season {n}"
        for _ in range(20):
            record()
        with db.connect() as c:
            c.execute(
                """UPDATE players SET rating=1000, wins=20,season_rating_change=950 WHERE discord_id<%s""",
                (UID + 5,),
            )
            c.execute(
                """UPDATE players SET rating=800, losses=20,season_rating_change=-950 WHERE discord_id>=%s""",
                (UID + 5,),
            )
        first = read()[0]
        assert first["awards"]["champion"]["uid"] == UID and first["awards"]["cursed"]["uid"] == UID + 5
        assert (
            first["games"] == 20
            and len(first["awards"]) == 10
            and all(a["uid"] for a in first["awards"].values())
        )
        assert read()[0] == first
        assert read(IDS[1:])[0]["awards"]["champion"]["uid"] == UID + 1
        assert read()[0]["awards"]["champion"]["uid"] == UID + 1
        with db.connect() as c:
            c.execute("UPDATE players SET rating=1200 WHERE discord_id=%s", (UID,))
        assert read()[0]["awards"]["champion"]["uid"] == UID
        with db.connect() as c:
            c.execute("INSERT INTO pcl_membership(guild_id,discord_id,present) VALUES (10,%s,FALSE)", (UID,))
        assert read()[0]["awards"]["champion"]["uid"] == UID + 1
        with db.connect() as c:
            c.execute("UPDATE pcl_membership SET present=TRUE")
            c.execute(
                "INSERT INTO pcl_return_reviews(cycle,guild_id,discord_id,status) VALUES ('pending',10,%s,'pending')",
                (UID,),
            )
        assert read()[0]["awards"]["champion"]["uid"] == UID + 1
        with db.connect() as c:
            c.execute("DELETE FROM pcl_return_reviews")
            c.execute("DELETE FROM pcl_membership")
        live = read()[0]
        assert live["awards"]["champion"]["uid"] == UID
        token = store.rollover_token(name, live)

        def roll():
            db.full_season_rollover(name, actor=UID, gid=10, members=IDS, token=token)

        extra = record()
        assert refused(roll)
        with db.connect() as c:
            assert c.execute("DELETE FROM matches WHERE id=%s", (extra,)).rowcount == 1
        with patch.object(db, "_archive_season", side_effect=RuntimeError("interruption")):
            try:
                roll()
            except RuntimeError:
                pass
            else:
                raise AssertionError()
        assert len(read()) == n and read()[0]["games"] == 20
        with ThreadPoolExecutor(2) as pool:
            assert sum(pool.map(lambda _: refused(roll), range(2))) == 1
        db.setup_database()
        boards = read()
        assert boards[0]["games"] == 0 and len(boards) == n + 1
        assert all(b["awards"]["champion"]["uid"] == UID for b in read(IDS[1:])[1:])
        assert not store.preview()
        with db.connect() as c:
            assert c.execute("SELECT count(*) FROM seasonal_awards WHERE holder IS NOT NULL").fetchone() == (
                10 * n,
            )
            assert c.execute("SELECT count(*) FROM matches").fetchone() == (0,)
            assert c.execute("SELECT count(*) FROM ach_jobs").fetchone() == (0,)
            assert c.execute("SELECT equipped FROM ach_profiles").fetchone() == ("Obsolete",)
    b = boards[1]
    assert store.reserve(b, 12, UID) is None
    assert refused(lambda: store.reserve(b, 12, UID))
    store.delivered(b["id"], 98)
    assert store.reserve(b, 12, UID) == 98
    assert refused(lambda: store.reserve(b, 99, UID))
    print(
        "Three seasons, 30 exclusive holders, retired triggers, stale and concurrent rollover, transactional failure and ceremony reservation passed"
    )
    with db.connect() as c:
        c.execute("""INSERT INTO season_player_history(season_name,archived_at,discord_id,name,rank,rating,
            top_rating,jungle_rating,mid_rating,adc_rating,support_rating,primary_role,secondary_role,wins,losses,season_rating_change)
            SELECT 'Legacy','2020-01-01',discord_id,name,rank,rating,top_rating,jungle_rating,mid_rating,adc_rating,
            support_rating,primary_role,secondary_role,wins,losses,season_rating_change FROM season_player_history WHERE season_name='Season 1';
            INSERT INTO season_match_history(season_name,archived_at,original_match_id,date_played,winner,blue_team,
            red_team,blue_rating,red_rating,rating_change,relationship_ids,relationship_roles,relationship_mode)
            SELECT 'Legacy','2020-01-01',original_match_id,date_played,winner,blue_team,red_team,blue_rating,red_rating,
            rating_change,relationship_ids,relationship_roles,relationship_mode FROM season_match_history WHERE season_name='Season 1'""")

    def apply():
        plan = store.preview()
        assert len(plan) == 1 and plan[0][0]["games"] == 20
        token = store.digest(plan)
        action = lambda: store.apply(token, UID, ("Legacy", "2020-01-01"))
        assert action() == 1 and refused(action)

    apply()
    with db.connect() as c:
        c.execute(
            "UPDATE season_player_history SET rating=2000 WHERE season_name='Legacy' AND discord_id=%s",
            (UID + 1,),
        )
    apply()
    assert read()[-1]["awards"]["champion"]["uid"] == UID + 1
    assert store.health() == (4, 0, 7)
    with db.connect() as c:
        c.execute("DELETE FROM season_match_history WHERE season_name='Legacy' AND original_match_id=1")
    assert not store.preview() and store.preview(True)[0][0]["unavailable"]
    assert read()[-1]["awards"]["champion"]["uid"] == UID + 1
    print("Legacy preview, idempotency, archived correction and audit trail passed")


if __name__ == "__main__":
    schema = "seasonal_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as control:
        control.execute(f"CREATE SCHEMA {schema}")
        try:
            db.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
            run()
        finally:
            control.execute(f"DROP SCHEMA {schema} CASCADE")
