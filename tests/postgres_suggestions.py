"""Synthetic end-to-end recovery. Disposable localhost PostgreSQL only."""

import asyncio
import itertools
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
from uuid import uuid4

import discord
import psycopg
from postgres_relationships_smoke import LOCAL
from test_suggestions import CFG, Guild, raw

import database
import suggestion_store as db
from suggestion_delivery import heading, process

ids = itertools.count(100)


def denied(f, *args):
    try:
        f(*args)
    except db.Invalid:
        return
    raise AssertionError("Unexpected acceptance")


async def exercise():
    # Pre-upgrade table with a real completed review before additive initialization.
    with db.tx() as c:
        c.execute(db.SCHEMA.split("ALTER TABLE suggestions")[0])
        c.execute("INSERT INTO suggestion_settings(guild,config) VALUES (4,'{}')")
        c.execute("""INSERT INTO suggestions(guild,num,display,title,status,closed,outcome,yes,no)
            VALUES (4,1,'Member','Legacy poll','AWAITING_FINAL_DECISION',now(),'PASSED',5,2)""")
    db.init()
    db.init()
    assert db.summary(4)["review"] == 1
    db.change_review(4, 22, "dismiss", 1, next(ids), db.preview_reviews(4))
    assert db.summary(4)["review"] == 0 and db.read(4, 1)["total"] == 7
    guild = Guild()
    public = guild.channels[12]
    staff = guild.channels[11]
    public.lost = True
    db.configure(1, 9, CFG, next(ids))
    await process(guild, 0)
    assert db.read(1, 0)["error"] and len(public.messages) == 1
    await asyncio.gather(process(guild, 0), process(guild, 0))
    panel = db.read(1, 0)["delivery"]["review"]
    assert len(guild.channels[10].messages) == 1

    def submit(request):
        return db.submit(
            1, 50, "Fictional @everyone", "Weekly game", "Details", 1, panel, request
        )

    denied(db.submit, 1, 50, "Player", "  ", "sample", 1, panel, 6)
    assert submit(10) == submit(10) == 1
    assert submit(11) == 2
    assert len(db.browse(1, search="fictional")) == 2
    assert db.browse(1, search="PCL-001")[0]["num"] == 1
    await asyncio.gather(process(guild, 1), process(guild, 1))
    assert len(staff.messages) == 1
    assert staff.sent_mentions == [{"parse": [], "roles": [21, 22]}]
    assert not db.take_notification(1, 1, 1)
    # A restart before the first attempt must still deliver quietly.
    db.SESSION = uuid4().hex
    await process(guild, 2)
    assert staff.sent_mentions[-1] == {"parse": []}

    def vote(n, actor, action, note=""):
        db.act(1, n, actor, action, 1, next(ids), note)

    vote(1, 4, "deny")
    vote(1, 4, "approve")
    vote(1, 4, "approve")
    vote(1, 5, "approve")
    assert db.read(1, 1)["approvals"] == [4, 5]
    vote(1, 6, "approve")
    denied(vote, 1, 7, "veto", "too late")
    # Existing native votes started before upgrade still reconcile.
    poll = discord.Poll(question="Legacy", duration=db.timedelta(hours=24))
    poll.add_answer(text="Yes")
    poll.add_answer(text="No")
    msg = await public.send(
        heading(db.read(1, 1)) + "\nLegacy",
        poll=poll,
        allowed_mentions=discord.AllowedMentions.none(),
    )
    mid = msg.id
    db.checkpoint(
        1,
        1,
        dict(db.read(1, 1)["delivery"], mode="native", poll=mid, poll_channel=12),
        "legacy",
        msg.poll.expires_at,
    )

    def expire(n):
        with db.tx() as c:
            c.execute(
                "UPDATE suggestions SET deadline=now()-interval '1 second' WHERE num=%s",
                (n,),
            )

    saved = public.messages.pop(mid)
    await process(guild, 1)
    assert (
        db.read(1, 1)["error"]
        and len(public.messages) == 1
        and db.read(1, 1)["total"] is None
    )
    public.messages[mid] = saved
    expire(1)
    get = AsyncMock(return_value=raw([], False))
    public._state = NS(http=NS(get_message=get))
    await process(guild, 1)
    assert db.read(1, 1)["closed"] is None
    get.return_value = raw([7, 3])
    await process(guild, 1)
    assert db.read(1, 1)["percent"] == 70
    initial = db.read(1, 1)
    targets = db.preview_reviews(1)
    assert len(targets) == 1 and db.summary(1)["review"] == 1

    def compete(actor):
        try:
            db.change_review(1, actor, "dismiss", 1, next(ids), targets)
            return actor
        except db.Invalid:
            return None

    results = await asyncio.gather(*(asyncio.to_thread(compete, a) for a in (21, 22)))
    assert results.count(None) == 1
    db.init()  # fresh connections after idempotent startup
    dismissed = db.read(1, 1)
    assert dismissed["acknowledged_by"] in results and dismissed["acknowledged_at"]
    for key in initial.keys() - {"acknowledged_by", "acknowledged_at", "review_version", "can_dismiss"}:
        assert initial[key] == dismissed[key], key
    assert db.summary(1)["review"] == 0 and db.summary(1)[db.FINAL] == 1
    assert not db.browse(1, "review")
    assert db.browse(1, "acknowledged") == db.browse(1, "results")
    assert db.browse(1, n=1)[0]["action"] == "Review acknowledged"
    db.finish(1, 1, initial["revision"], 30, "Delivery failed")
    assert db.summary(1)["failures"] == 1 and db.browse(1, "errors")[0]["num"] == 1
    db.finish(1, 1, initial["revision"], 30, None)
    restore = ((1, initial["revision"], dismissed["review_version"]),)
    db.change_review(1, 22, "restore_review", 1, next(ids), restore)
    assert db.summary(1)["review"] == 1 and not db.browse(1, "acknowledged")
    denied(db.change_review, 1, 21, "dismiss", 1, next(ids), targets)
    db.change_review(1, 21, "dismiss", 1, next(ids), db.preview_reviews(1))
    vote(1, 7, "defer", "Consider later")
    vote(1, 7, "accept", "Approved")
    vote(1, 8, "note", "Internal")
    vote(1, 7, "implement")
    await process(guild, 1)
    assert db.read(1, 1)["status"] == "IMPLEMENTED"
    vote(2, 4, "approve")
    vote(2, 5, "approve")
    race = await asyncio.gather(
        asyncio.to_thread(vote, 2, 6, "approve"),
        asyncio.to_thread(vote, 2, 7, "veto", "Reason"),
        return_exceptions=True,
    )
    assert race.count(None) == 1 and sum(isinstance(x, db.Invalid) for x in race) == 1
    board = db.read(1, 0)["delivery"]["board"]
    assert len(public.messages) == 2
    for votes, status in [
        ([], "INCONCLUSIVE"),
        (["yes", "no"], "INCONCLUSIVE"),
        (["no"], "COMMUNITY_REJECTED"),
        (["yes"], db.FINAL),
    ]:
        n = submit(next(ids))
        await process(guild, n)
        assert staff.sent_mentions[-1] == {"parse": [], "roles": [21, 22]}
        del staff.messages[db.read(1, n)["delivery"]["review"]]
        await process(guild, n)
        assert db.read(1, n)["delivery"]["review"] in staff.messages
        assert staff.sent_mentions[-1] == {"parse": []}
        for a in range(3):
            vote(n, a, "approve")
        await process(guild, n)
        assert db.read(1, n)["status"] == db.PUBLISH
        await asyncio.gather(process(guild, 0), process(guild, 0))
        assert db.read(1, n)["delivery"]["mode"] == "panel"
        assert db.read(1, n)["status"] == db.ACTIVE
        assert len(public.messages) == 2 and not public.messages[board].poll
        denied(db.act, 1, n, 3, "yes", 1, next(ids), "", mid)
        for a, v in enumerate(votes):
            db.act(1, n, a, "yes", 1, next(ids), mid=board)
            db.act(1, n, a, v, 1, next(ids), mid=board)
        expire(n)
        denied(db.act, 1, n, 999, "yes", 1, next(ids), "", board)
        staff.lost = True
        await process(guild, n)
        assert db.read(1, n)["error"]
        count = len(staff.messages)
        assert staff.sent_mentions[-1] == {"parse": [], "roles": [21, 22]}
        await process(guild, n)
        row = db.read(1, n)
        assert (
            row["status"] == status
            and row["total"] == len(votes)
            and row["delivery"]["result"] in staff.messages
            and len(staff.messages) == count
            and db.browse(1, "results")[0]["num"] == n
            and n not in [p["num"] for p in db.proposals(1)]
        ), row
    vote(n, 7, "reject", "Not possible")
    n = submit(next(ids))
    vote(n, 7, "veto", "Duplicate")
    await process(guild, n)
    assert (
        db.read(1, n)["status"] == "STAFF_REJECTED"
        and "poll" not in db.read(1, n)["delivery"]
    )
    db.configure(1, 9, dict(CFG, cooldown=1000, revision=1), next(ids))
    denied(db.submit, 1, 50, "Player", "new", "test", 2, panel, next(ids))
    assert db.summary(1)["failures"] == 0
    denied(db.configure, 1, 9, CFG, next(ids))
    db.configure(2, 9, CFG, next(ids))
    assert db.summary(2)[db.PENDING] == 0 and not db.browse(2)
    denied(db.read, 2, 1)
    del guild.channels[10].messages[panel]
    await process(guild, 0)
    assert (
        len(guild.channels[10].messages) == 1
        and db.read(1, 0)["delivery"]["review"] != panel
    )
    denied(db.submit, 1, 75, "Player", "new", "test", 2, panel, next(ids))
    print(
        "PASS: concurrent publication, staff race, native recovery, panel outcomes, backlog and cooldown"
    )


def bulk_reviews():
    db.configure(3, 9, CFG, next(ids))
    with db.tx() as c:
        c.execute("""INSERT INTO suggestions(guild,num,display,title,status,closed,outcome,yes,no)
            SELECT 3,n,'Member','Poll','AWAITING_FINAL_DECISION',now(),'PASSED',4,1
            FROM generate_series(1,7) n""")
        c.execute("UPDATE suggestions SET yes=NULL WHERE num=3 AND guild=3")
        c.execute("UPDATE suggestions SET error='failed' WHERE num=4 AND guild=3")
        c.execute("UPDATE suggestions SET status='COMMUNITY_VOTING',closed=NULL WHERE num=5 AND guild=3")
        c.execute("UPDATE suggestions SET status='PENDING_REVIEW',closed=NULL WHERE num=6 AND guild=3")
        c.execute("UPDATE suggestions SET status='APPROVED' WHERE num=7 AND guild=3")
    preview = db.preview_reviews(3)
    assert [x[0] for x in preview] == [1, 2]
    db.act(3, 1, 22, "note", 1, next(ids), "Keep this note")
    denied(db.change_review, 3, 21, "dismiss_all", 1, next(ids), preview)
    assert not db.browse(3, "acknowledged")
    current = db.preview_reviews(3)
    denied(db.change_review, 3, 22, "dismiss_all", 2, next(ids), current)
    db.change_review(3, 22, "dismiss_all", 1, next(ids), current)
    denied(db.change_review, 3, 21, "dismiss_all", 1, next(ids), current)
    assert {r["num"] for r in db.browse(3, "acknowledged")} == {1, 2}
    assert db.browse(3, n=1)[1]["note"] == "Keep this note"
    assert {r["num"] for r in db.browse(3, "review")} == {3, 4}
    assert db.summary(3)["failures"] == 1 and db.summary(3)["eligible"] == 0
    assert db.summary(2)["acknowledged"] == 0
    with db.tx() as c:
        c.execute("UPDATE suggestions SET no=NULL WHERE guild=3 AND num=1")
    assert db.summary(3)["review"] == 3
    print("PASS: review races, restart, restore, stale previews, bulk exclusions and new alerts")


if __name__ == "__main__":
    schema = "suggest_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as control:
        control.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
            asyncio.run(exercise())
            bulk_reviews()
        finally:
            control.execute(f"DROP SCHEMA {schema} CASCADE")
