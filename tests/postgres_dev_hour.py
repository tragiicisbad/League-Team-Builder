"""Disposable local PostgreSQL integration test using the existing test endpoint."""
from uuid import uuid4

import psycopg
from postgres_relationships_smoke import LOCAL
import database
import suggestion_store as polls
import dev_hour_store as db


def exercise():
    polls.init()
    db.init()
    db.init()
    with db.tx() as c:
        c.execute("""INSERT INTO suggestion_settings(guild,config) VALUES (1,'{"enabled":true}');
            INSERT INTO suggestions(guild,num,title,status,delivery,yes,no,outcome,closed)
            SELECT 1,n,'Test','AWAITING_FINAL_DECISION',jsonb_build_object('poll',20+n,'poll_channel',33),6,4,'PASSED',now()
            FROM generate_series(1,4) n""")
    cfg = (12, "Sunday", "18:00", "America/New_York", None)
    s, _ = db.state(1, "configure", 0, 1, cfg)
    db.state(1, "tick")
    assert db.claim(1) is None
    with db.tx() as c:
        c.execute("UPDATE suggestions SET closed=now() WHERE num>1")
        c.execute("UPDATE suggestions SET yes=4 WHERE num=3")
        c.execute("UPDATE suggestions SET yes=NULL WHERE num=4")
    with db.tx() as c:
        c.execute("""UPDATE suggestion_settings SET config='{"enabled":false}'""")
    db.state(1, "tick")
    assert db.claim(1) is None
    with db.tx() as c:
        c.execute("""UPDATE suggestion_settings SET config='{"enabled":true}'""")
    db.state(1, "tick")
    r = db.claim(1)
    assert not r["shortcuts"]
    assert r["key"] == "poll-2" and db.claim(1) is None and db.claim(2) is None
    db.finish(r, 100)
    with db.tx() as c:
        c.execute("UPDATE suggestions SET status='APPROVED' WHERE num=2")
    db.state(1, "tick")
    r = db.claim(1)
    assert r["message"] == 100 and "Approved by Admin" in r["body"]
    db.finish(r, 100)
    s, _ = db.state(1, "add", s["revision"], 1, ("queue", None, "Feature", "Better profiles", "Team", "profile, leaderboard"))
    with db.tx() as c:
        c.execute("""UPDATE dev_hour_settings SET state=jsonb_set(state,'{due}',
                     to_jsonb(extract(epoch from clock_timestamp()))) WHERE guild=1""")
    s, _ = db.state(1, "tick")
    assert s["draft"] and not db.claim(1)
    try:
        db.state(1, "approve", s["revision"]-1, 2)
    except db.Denied:
        pass
    else:
        raise AssertionError("Stale preview accepted")
    db.state(1, "approve", s["revision"], 2)
    r = db.claim(1)
    assert r["key"] == "digest-0.1.0"
    db.finish(r, error="Timeout")
    with db.tx() as c:
        c.execute("UPDATE dev_hour_posts SET due=now() WHERE error IS NOT NULL")
    retry = db.claim(1)
    assert retry["shortcuts"] == ["leaderboard", "profile"]
    assert retry["attempted"] and retry["body"] == r["body"]
    db.finish(retry, 101)
    db.state(1, "tick")
    assert db.claim(1) is None
    with db.tx() as c:
        c.execute("""INSERT INTO suggestions(guild,num,title,status,delivery,yes,no,outcome,closed)
            VALUES (1,5,'Example','APPROVED','{"mode":"panel"}',17,4,'PASSED',now()),
                   (1,6,'Example','COMMUNITY_REJECTED','{"mode":"panel"}',4,17,'COMMUNITY_REJECTED',now()),
                   (1,7,'Example','INCONCLUSIVE','{"mode":"panel"}',0,0,'INCONCLUSIVE',now())""")
    db.state(1, "tick")
    for n, label in enumerate(("Won", "Lost", "Inconclusive"), 5):
        post = db.claim(1)
        assert post["body"] == f"## Community vote \u00b7 PCL-{n:03} \u00b7 {label}\n**Example**", post
        db.finish(post, 200+n)
    with db.tx() as c:
        c.execute("UPDATE suggestions SET status='IMPLEMENTED' WHERE num=5")
    db.state(1, "tick")
    assert not db.claim(1)
    # Existing automatic posts get one silent edit, even after a lost response.
    from unittest.mock import patch
    old = "## PCL Season 2 · Patch Notes v2\n• Example\n• Unmatched"
    with db.tx() as c:
        for key, body, status, mid in [
            ("digest-s2-1", db.SEASON_START, "automatic", 300),
            ("digest-0.2.0", old, "automatic", 301),
            ("digest-manual", old, "approved", 302),
            ("digest-original", old, "automatic", db.FIRST_RECAP[2]),
            ("digest-unknown", "Other", "automatic", 303),
        ]:
            c.execute("""INSERT INTO dev_hour_posts(guild,key,channel,body,status,message,due)
                         VALUES (1,%s,12,%s,%s,%s,NULL)""", (key,body,status,mid))
        c.execute("""UPDATE dev_hour_settings SET state=state || '{"posted_releases":["example"]}'::jsonb""")
    with patch.object(db, "deployed_notes", return_value=(("example", (("Feature", "Example — Developed by cxal"),)),)):
        db.state(1, "tick")
        db.state(1, "tick")
        edits = [db.claim(1), db.claim(1)]
        assert {r["message"] for r in edits} == {300,301}
        for row in edits:
            expected = db.credited_recap() if row["message"] == 300 else old.replace("Example","Example — Developed by cxal")
            assert row["credit_body"] == expected
            db.finish(row, error="Timeout")
            with db.tx() as c:
                c.execute("UPDATE dev_hour_posts SET due=now() WHERE error='Timeout'")
            retry = db.claim(1)
            assert retry["credit_body"] == expected and retry["body"] == row["body"]
            db.finish(retry, retry["message"])
        db.state(1, "tick")
        assert db.claim(1) is None
    print("PASS: retroactive patch credits, exclusions and retry")
    print("PASS: activation, poll edits, guild isolation, held drafts, stale approval and stable retry")


if __name__ == "__main__":
    schema = "devhour_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as control:
        control.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
            exercise()
        finally:
            control.execute(f"DROP SCHEMA {schema} CASCADE")
