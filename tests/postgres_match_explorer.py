"""Run with PYTHONPATH=. against disposable localhost PostgreSQL, port 55479, user opgg."""

from datetime import date
import json
import os
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg.conninfo import make_conninfo

import database as db
import historical_identity_recovery as recovery
import match_explorer_data as explorer
import riot_integration
from player_analytics import ALL, CURRENT
from postgres_relationships_smoke import LOCAL, NAMES, TEAM, UID, record
from season_fixture import prepare


GUILD = 10
MEMBERS = frozenset(p["discord_id"] for p in TEAM)
ACTOR = UID + 99


def review(action, **kwargs):
    plan = recovery.preview(recovery.audit_history(), ACTOR, action, **kwargs)
    recovery.commit(plan, ACTOR, "", authorize=lambda uid: uid == ACTOR)


def saved():
    with db.connect() as conn:
        return [conn.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
                for table in ("matches", "season_match_history", "players", "season_player_history",
                              "history_links", "history_events")]


def verify(schema):
    # Force PostgreSQL itself to reject unintended writes on every explorer connection.
    readonly = make_conninfo(LOCAL, options=f"-csearch_path={schema} -cdefault_transaction_read_only=on")

    def browse(member_ids=MEMBERS, **filters):
        with patch.object(db, "DATABASE_URL", readonly):
            return explorer.load(GUILD, member_ids=member_ids, **filters)

    db.setup_database()
    for p in TEAM:
        db.save_player(p["discord_id"], p["name"], "Silver IV", 800, "Mid", "ADC", "Jungle")
    assert not browse().matches

    legacy = db.save_match("red", NAMES[:5], NAMES[5:], 4050, 3990, 25)
    # Matching display names alone and even staged staff approvals cannot identify a player.
    assert not browse(player_id=UID).matches
    for i in range(10):
        review("confirm", slots=[(legacy, i)], uid=UID + i, note="Private evidence")
    assert not browse(player_id=UID).matches
    review("apply")
    recovered, = browse(player_id=UID).matches
    assert recovered.blue[0].discord_id == UID and recovered.winner == "red"
    assert "Private evidence" not in repr(recovered)
    with db.connect() as conn:
        conn.execute("UPDATE matches SET winner='blue' WHERE id=%s", (legacy,))
    assert not browse(player_id=UID).matches
    with db.connect() as conn:
        conn.execute("UPDATE matches SET winner='red' WHERE id=%s", (legacy,))

    for index, player in enumerate(TEAM):
        db.update_player_after_match(player["discord_id"], player["assigned_role"], won=index >= 5)
    ids = sorted(MEMBERS)
    db.full_season_rollover(gid=GUILD, members=ids, token=prepare(GUILD, ids, "Archive"), actor=UID)
    archive, = browse(season=ALL).archives
    assert archive[0] == "Archive" and archive[1]
    assert not browse().matches
    assert record("captains") == legacy
    before = saved()
    current, = browse(player_id=UID).matches
    previous, = browse(season=archive, player_id=UID).matches
    assert previous.key == (archive, legacy) and current.key == (CURRENT, legacy)
    assert previous.winner == "red" and current.winner == "blue"
    assert (previous.blue_rating, previous.red_rating, previous.base_change) == (4050, 3990, 25)
    assert current.blue[0].role == "Top" and current.red[3].role == "ADC"
    assert len(browse(season=ALL, player_id=UID).matches) == 2
    assert saved() == before
    with db.connect() as conn:
        key, = conn.execute("SELECT source_key FROM history_links").fetchone()
    review("revoke", slots=[(key, 0)])
    assert not browse(season=archive, player_id=UID).matches
    assert browse(season=ALL, player_id=UID).matches == (current,)

    last, after = record(), record()
    with db.connect() as conn:
        conn.execute("UPDATE matches SET date_played='2026-05-01 00:00' WHERE id=%s", (legacy,))
        conn.execute("UPDATE matches SET date_played='2026-05-01 23:59' WHERE id=%s", (last,))
        conn.execute("UPDATE matches SET date_played='2026-05-02 00:00' WHERE id=%s", (after,))
    day = date(2026, 5, 1)
    assert [m.match_id for m in browse(start=day, end=day, player_id=UID).matches] == [last, legacy]
    with db.connect() as conn:
        conn.execute("UPDATE matches SET date_played='unknown' WHERE id=%s", (after,))
        conn.execute("UPDATE matches SET relationship_ids[2]=relationship_ids[1] WHERE id=%s", (last,))
    assert [m.match_id for m in browse(start=day).matches] == [legacy]
    assert any(m.match_id == after and m.played is None for m in browse().matches)

    # Archival retries may leave copies. Conflicting base changes must not become a trusted delta.
    with db.connect() as conn:
        for _ in range(2):
            conn.execute("""INSERT INTO season_match_history
                    (season_name, archived_at, original_match_id, date_played, winner, blue_team, red_team,
                     blue_rating, red_rating, rating_change, relationship_ids, relationship_roles, relationship_mode)
                SELECT %s, %s, 42, date_played, winner, blue_team, red_team,
                       blue_rating, red_rating, rating_change, relationship_ids, relationship_roles, relationship_mode
                FROM matches WHERE id=%s""", (*archive, legacy))
    assert [m.match_id for m in browse(season=archive).matches] == [42]
    with db.connect() as conn:
        conn.execute("""UPDATE season_match_history SET rating_change=37
                        WHERE id=(SELECT max(id) FROM season_match_history)""")
    assert not browse(season=archive, player_id=UID).matches

    # A local tournament ID can be reused across seasons. Require one corroborated source.
    riot_integration.setup()
    tournament = db.save_match("blue", NAMES[:5], NAMES[5:], 3900, 4200, 30)
    with db.connect() as conn:
        conn.execute("UPDATE matches SET date_played='2026-05-02 15:00' WHERE id=%s", (tournament,))
        conn.execute("""INSERT INTO riot_games(code,token,snapshot,status,winner,local_match_id,created_at)
            VALUES ('fixture','private-value',%s::jsonb,'completed','blue',%s,'2026-05-02 14:15+00')""",
                     (json.dumps({"blue": TEAM[:5], "red": TEAM[5:]}), tournament))
    report = browse(start=date(2026, 5, 2), player_id=UID)
    assert [m.match_id for m in report.matches] == [tournament] and "private-value" not in repr(report)
    with db.connect() as conn:
        conn.execute("""INSERT INTO season_match_history
                (season_name, archived_at, original_match_id, date_played, winner, blue_team, red_team,
                 blue_rating, red_rating, rating_change)
            SELECT %s, %s, id, date_played, winner, blue_team, red_team, blue_rating, red_rating, rating_change
            FROM matches WHERE id=%s""", (*archive, tournament))
    assert not browse(start=date(2026, 5, 2), player_id=UID).matches

    def hidden(members=MEMBERS):
        report = browse(members, player_id=UID)
        assert not report.player_available and not report.matches
        report = browse(members, player_id=UID + 1)
        assert report.matches and all(m.blue[0].discord_id is None for m in report.matches)
        assert "Test0" not in repr(report) and str(UID) not in repr(report)

    hidden(MEMBERS - {UID})
    with db.connect() as conn:
        conn.execute("INSERT INTO pcl_membership(guild_id, discord_id, present) VALUES(%s,%s,false)", (GUILD, UID))
    hidden()
    with db.connect() as conn:
        conn.execute("UPDATE pcl_membership SET present=true")
        conn.execute("""INSERT INTO pcl_return_reviews(cycle, guild_id, discord_id, status)
                        VALUES('fixture',%s,%s,'pending')""", (GUILD, UID))
    hidden()
    print("Read-only browsing, recovery, revocation, rollover, date filters, identity and membership checks passed")


if __name__ == "__main__":
    schema = "explorer_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as control:
        control.execute(f"CREATE SCHEMA {schema}")
        try:
            with patch.dict(os.environ, PCL_MEMBERSHIP_GUILD_ID=str(GUILD)), patch.object(
                db, "DATABASE_URL", make_conninfo(LOCAL, options=f"-csearch_path={schema}")
            ):
                verify(schema)
        finally:
            control.execute(f"DROP SCHEMA {schema} CASCADE")
