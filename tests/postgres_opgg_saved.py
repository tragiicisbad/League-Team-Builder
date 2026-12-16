"""Run with PYTHONPATH=. on the disposable local OP.GG test cluster."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

import psycopg

import database
from opgg_management import missing_profiles
from opgg_saved import preview_saved, publish_saved
from opgg_submissions import setup_submission_storage
from profile_accounts import approve_profile, approved_profile_url, approved_profile_urls, change_public_profile
import riot_integration
from ticketing import TicketStore


def url(uid):
    return f"https://op.gg/lol/summoners/na/Fixture{uid}-NA1"


def exercise():
    database.setup_database()
    riot_integration.setup()
    store = TicketStore()
    store.setup()
    ids = set(range(1, 21))
    for uid in ids:
        database.save_player(uid, "Fixture", "Silver IV", 800, "Mid", "ADC", "Jungle")
    with database.connect() as conn:
        setup_submission_storage(conn)
        conn.execute("""INSERT INTO opgg_submission_panels (guild_id,role_id,channel_id,review_id)
            VALUES (42,1,2,3)""")
        conn.execute("""INSERT INTO matches (date_played,winner,blue_team,red_team,blue_rating,red_rating,rating_change)
            VALUES ('2026-12-16','blue','[1]','[2]',800,800,10)""")
        for uid in (1, 2, 3, 5, 6, 17, 18, 19, 20, 50):
            conn.execute("INSERT INTO native_tickets (id,guild_id,owner_id) VALUES (%s,42,%s)", (uid, uid))
            conn.execute("INSERT INTO ticket_intake (ticket_id,verified_by) VALUES (%s,98)", (uid,))
        for uid in (2, 5, 6, 18, 19, 20):
            conn.execute("""INSERT INTO ticket_ratings (ticket_id,ratings,revision,manual_override)
                VALUES (%s,'{}',%s,%s)""", (uid, int(uid == 18), uid == 19))
        for uid, account in [(n, n) for n in (1, 2, 3, 5, 6, 17, 18, 19, 20)] + [(3, 30), (50, 16)]:
            conn.execute("""INSERT INTO ticket_profiles
                (ticket_id,identity,original_url,profile_url,game_name,tag_line,message_id,submitted_at)
                VALUES (%s,%s,%s,%s,%s,'NA1',1,now())""",
                         (uid, str(account), url(account), url(account), f"Fixture{account}"))
        for uid in ids - {2, 4, 17, 18, 19, 20}:
            account = {8: 7, 10: 9}.get(uid, uid)
            status = {5: "pending", 6: "rejected"}.get(uid, "approved")
            conn.execute("""INSERT INTO opgg_player_submissions
                (guild_id,player_id,url,account_key,status,consent,reviewer_id,reviewed_at)
                VALUES (42,%s,%s,%s,%s,TRUE,98,now())""",
                         (uid, url(account) if uid != 11 else "https://invalid.example",
                          f"fixture{account}#na1", status))
        conn.execute("UPDATE opgg_player_submissions SET reviewer_id=NULL WHERE player_id=15")
        # A competing submission outside the tracker must block a ticket-only match.
        conn.execute("""INSERT INTO opgg_player_submissions (guild_id,player_id,url,account_key,consent)
            VALUES (42,90,%s,'fixture20#na1',TRUE)""", (url(20),))
        before = snapshot(conn)
    approve_profile(7, 99, url(7), None)
    approve_profile(12, 99, url(12), None)
    change_public_profile(12, 99, url(12), None, 42)
    preview = preview_saved(ids | {100}, 42, 99, None)
    assert {uid for uid, item in preview.items() if item.url} == {1, 2, 13, 14}
    assert preview[2].ticket_review == (2, 0, 98)
    for uid, reason in {17: "No matching", 18: "No matching", 19: "No matching", 20: "conflict", 3: "review", 4: "No saved", 5: "Pending", 6: "Rejected",
                        7: "Already", 8: "conflict", 9: "conflict", 10: "conflict", 11: "Invalid",
                        12: "removed", 15: "No staff", 16: "conflict", 100: "Registration"}.items():
        assert reason in preview[uid].reason, (uid, preview[uid])
    assert len(missing_profiles(ids, 42)[1]) == 19
    with database.connect() as conn:
        conn.execute("UPDATE ticket_intake SET revision=1 WHERE ticket_id=2")
    assert publish_saved({2: preview[2]}, ids, 42, 99, None)[2] == "No matching staff review"
    assert approved_profile_url(2) is None
    with database.connect() as conn:
        conn.execute("UPDATE ticket_intake SET revision=0 WHERE ticket_id=2")
    # An intervening manual assignment must survive even if its URL differs.
    approve_profile(14, 98, url(40), None)

    def interrupted(uid, *args, **kwargs):
        approve_profile(uid, *args, **kwargs)
        if uid == 13:
            raise psycopg.DataError("simulated failure after audit")

    with patch("opgg_saved.approve_profile", side_effect=interrupted):
        result = publish_saved(preview, ids, 42, 99, None)
    assert result[1] == "Published" and result[13] == "Failed" and result[14] == "Already linked"
    assert approved_profile_url(1) == url(1) and approved_profile_url(13) is None
    assert result[2] == "Published" and approved_profile_url(2) == url(2)
    assert approved_profile_urls(ids) == {1: url(1), 2: url(2), 7: url(7), 14: url(40)}
    assert publish_saved(preview, ids - {13}, 42, 99, None)[13].startswith("No longer")
    with database.connect() as conn:
        conn.execute("UPDATE opgg_player_submissions SET status='rejected' WHERE player_id=13")
    assert publish_saved(preview, ids, 42, 99, None)[13] == "Rejected"
    with database.connect() as conn:
        conn.execute("UPDATE opgg_player_submissions SET status='approved' WHERE player_id=13")
    with ThreadPoolExecutor(2) as pool:
        retries = list(pool.map(lambda actor: publish_saved(preview, ids, 42, actor, None), (98, 99)))
    assert sorted(row[13] for row in retries) == ["Already linked", "Published"]
    assert len(missing_profiles(ids, 42)[1]) == 15
    with database.connect() as conn:
        assert snapshot(conn) == before
        assert conn.execute("""SELECT count(*) FROM approved_opgg_profile_audit
            WHERE discord_id IN (1,13)""").fetchone() == (2,)
    print("Saved OP.GG eligibility, privacy, visibility, concurrent retry and preservation passed")


def snapshot(conn):
    return [conn.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
            for table in ("players", "matches", "ticket_intake", "ticket_ratings", "ticket_profiles", "opgg_player_submissions")]


if __name__ == "__main__":
    schema = "saved_" + uuid4().hex
    local = "host=127.0.0.1 port=55479 dbname=postgres user=opgg"
    with psycopg.connect(local, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = local + f" options=-csearch_path={schema}"
            exercise()
        finally:
            conn.execute(f"DROP SCHEMA {schema} CASCADE")
