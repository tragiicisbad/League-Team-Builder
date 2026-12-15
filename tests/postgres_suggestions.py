"""Synthetic end-to-end recovery. Disposable localhost PostgreSQL only."""

import asyncio
import itertools
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
from uuid import uuid4

import psycopg
from postgres_relationships_smoke import LOCAL
from test_suggestions import CFG, Guild, raw

import database
import suggestion_store as db
from suggestion_delivery import process

ids = itertools.count(100)


def denied(f, *args):
    try:
        f(*args)
    except db.Invalid:
        return
    raise AssertionError("Unexpected acceptance")


async def exercise():
    db.init()
    db.init()
    guild = Guild()
    public = guild.channels[12]
    staff = guild.channels[11]
    db.configure(1, 9, CFG, next(ids))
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
    public.lost = True
    await process(guild, 1)
    assert db.read(1, 1)["error"] and len(public.messages) == 1
    db.init()
    await asyncio.gather(process(guild, 1), process(guild, 1))
    row = db.read(1, 1)
    assert (
        row["status"] == db.ACTIVE and not row["error"] and len(public.messages) == 1
    ), row
    mid = row["delivery"]["poll"]
    assert db.read(1, mid=mid)["num"] == 1
    assert (
        "@everyone" not in public.messages[mid].content
        and "Fictional" in public.messages[mid].content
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
        and not public.messages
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
    public.polls = False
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
        assert db.read(1, n)["delivery"]["mode"] == "buttons"
        for a, v in enumerate(votes):
            vote(n, a, "yes")
            vote(n, a, v)
        expire(n)
        denied(vote, n, 999, "yes")
        await process(guild, n)
        row = db.read(1, n)
        assert (
            row["status"] == status
            and row["total"] == len(votes)
            and row["delivery"]["disabled"]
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
        "PASS: concurrent publication, staff race, native recovery, fallback outcomes, backlog and cooldown"
    )


if __name__ == "__main__":
    schema = "suggest_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as control:
        control.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
            asyncio.run(exercise())
        finally:
            control.execute(f"DROP SCHEMA {schema} CASCADE")
