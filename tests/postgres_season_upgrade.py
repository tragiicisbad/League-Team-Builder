"""Disposable local PostgreSQL only. Exercise the original 687edb3 archive layout."""
from datetime import datetime, timezone
from uuid import uuid4

import psycopg
from postgres_relationships_smoke import LOCAL, UID
from season_fixture import prepare

import database as db
import season_management as seasons

GUILD = UID + 500
MEMBERS = list(range(UID, UID + 130))


def snapshot():
    with db.connect() as c:
        return {
            table: c.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall()
            for table in (
                "players", "matches", "title_seasons", "seasonal_awards", "title_events",
                "season_player_history", "season_match_history", "wrapped_places", "wrapped_cycles",
                "wrapped_observations", "season_receipts", "season_delivery", "pcl_audit_events",
            )
        }


def exercise():
    with db.connect() as c:
        c.execute("""CREATE TABLE season_player_history (
            id serial PRIMARY KEY, season_name text NOT NULL, archived_at text NOT NULL,
            discord_id bigint NOT NULL, name text NOT NULL, rank text NOT NULL, rating int NOT NULL,
            top_rating int NOT NULL, jungle_rating int NOT NULL, mid_rating int NOT NULL,
            adc_rating int NOT NULL, support_rating int NOT NULL, primary_role text NOT NULL,
            secondary_role text NOT NULL, avoided_role text DEFAULT 'None', wins int DEFAULT 0,
            losses int DEFAULT 0, streak int DEFAULT 0);
            INSERT INTO season_player_history VALUES
                (DEFAULT,'Legacy','2001-01-01',77,'Fiction','Silver IV',800,800,800,800,800,800,'Mid','Top')""")
    db.setup_database()
    db.setup_database()
    with db.connect() as c:
        c.execute("""INSERT INTO players
            (discord_id,name,rank,rating,top_rating,jungle_rating,mid_rating,adc_rating,support_rating,
             primary_role,secondary_role,wins,losses,season_rating_change,coins)
            SELECT %s+i,'Fiction'||i,'Silver IV',800+i,800,810,820,830,840,'Mid','Top',
             CASE WHEN i<24 THEN 12 WHEN i<36 THEN 11 ELSE 0 END,
             CASE WHEN i<24 THEN 12 WHEN i<36 THEN 11 ELSE 0 END,
             CASE WHEN i<36 THEN i-17 ELSE 0 END,42 FROM generate_series(0,129) i""", (UID,))
        c.execute("""INSERT INTO matches(date_played,winner,blue_team,red_team,blue_rating,red_rating,rating_change)
            SELECT '2026-10-01','blue','[]','[]',800,800,30 FROM generate_series(1,84)""")
    token = prepare(GUILD, MEMBERS, "Season 1", "carry")
    plan = seasons.preview(GUILD, MEMBERS)
    assert not plan["blocks"], plan["blocks"]
    assert (plan["matches"], plan["claimed"], plan["wrapped"]) == (84, 8, 36)
    # Simulate an out-of-date schema appearing after preview. No confirmation
    # should be offered while even one required counter is unavailable.
    with db.connect() as c:
        c.execute("ALTER TABLE season_player_history RENAME COLUMN coins TO old_coins")
    assert any("missing coins" in b for b in seasons.preview(GUILD, MEMBERS)["blocks"])
    with db.connect() as c:
        c.execute("ALTER TABLE season_player_history RENAME COLUMN old_coins TO coins")
    sid = plan["board"]["id"]
    kwargs = dict(gid=GUILD, members=MEMBERS, token=token, actor=UID)
    with db.connect() as c:
        assert c.execute("SELECT season_rating_change,coins FROM season_player_history").fetchall() == [(None, None)]
        before = c.execute("SELECT discord_id,rating,top_rating,jungle_rating,mid_rating,adc_rating,support_rating,coins FROM players ORDER BY 1").fetchall()
        c.execute("ALTER TABLE season_delivery ADD CONSTRAINT fixture_failure CHECK (step <> 'verify')")
    old = snapshot()
    try:
        db.full_season_rollover(**kwargs)
    except psycopg.errors.CheckViolation as exc:
        assert exc.rollover_step == "activation and receipt" and exc.diag.constraint_name == "fixture_failure"
    else:
        raise AssertionError("Expected a failed delivery insert")
    assert snapshot() == old
    assert seasons.transition_status(GUILD, sid) == "active"
    with db.connect() as c:
        c.execute("ALTER TABLE season_delivery DROP CONSTRAINT fixture_failure")
    assert str(db.full_season_rollover(**kwargs)) == str(sid)
    assert seasons.transition_status(GUILD, sid) == "committed"
    assert seasons.transition_status(GUILD + 1, sid) == "unknown"
    with db.connect() as c:
        assert c.execute("SELECT discord_id,rating,top_rating,jungle_rating,mid_rating,adc_rating,support_rating,coins FROM players ORDER BY 1").fetchall() == before
        assert c.execute("SELECT count(*),sum(wins),sum(losses),sum(coins),max(season_rating_change) FROM season_player_history WHERE season_name='Season 1'").fetchone() == (130,420,420,5460,18)
        assert c.execute("SELECT count(*) FROM wrapped_observations WHERE kind='start'").fetchone() == (130,)
        assert c.execute("SELECT count(*) FROM season_receipts").fetchone() == (1,)
    season, _, _, receipt, steps, places, games, _ = seasons.archive(GUILD)
    assert (season.name, len(places), games, receipt[2]["titles"], len(steps)) == ("Season 1",36,84,8,7)
    name, cfg = seasons.public()
    assert name == "Season 2"
    assert cfg["end"] == int(seasons.deadline(datetime.fromtimestamp(cfg["start"], timezone.utc)).timestamp())
    print("Legacy upgrade, late rollback, receipt, archive and full carryover passed")


if __name__ == "__main__":
    schema = "upgrade_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as control:
        control.execute(f"CREATE SCHEMA {schema}")
        try:
            db.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
            exercise()
        finally:
            control.execute(f"DROP SCHEMA {schema} CASCADE")
