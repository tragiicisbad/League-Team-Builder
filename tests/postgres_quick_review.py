"""Run against the same disposable localhost cluster as postgres_history_recovery."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from time import perf_counter
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import psycopg

import database as db
import historical_identity_recovery as h
import history_recovery_discord as ui
from postgres_relationships_smoke import LOCAL, UID, report
from postgres_history_recovery import preserved


def seed():
    db.setup_database()
    for i in range(67):
        db.save_player(UID+i, f"Fictional{i}", "Silver IV", 800, "Mid", "ADC", "Jungle")
    with db.connect() as conn:
        conn.execute("UPDATE players SET wins=4, losses=5")
        for i in range(72):
            names = [f"Mid: Fictional{(10*i+j)%67}" for j in range(10)]
            conn.execute("""INSERT INTO matches(date_played,winner,blue_team,red_team,blue_rating,red_rating,rating_change)
                VALUES ('2026-09-01 12:00','red',%s,%s,800,800,30)""",
                         (json.dumps(names[:5]), json.dumps(names[5:])))


def guarded(plan, challenge="reviewed page"):
    try:
        h.commit(plan, plan.actor, challenge, authorize=lambda actor: actor == plan.actor)
        return True
    except h.ReviewError:
        return False


def exceptions():
    a = h.audit_history()
    groups = list(a.groups)
    # Fullwidth and decorated aliases must not hide a second possible account.
    collision = {UID+1: (False, ("★ [Gold IV] Ｆｉｃｔｉｏｎａｌ０ ★",))}
    disputed = h.audit_history(collision)
    assert disputed.kinds["ambiguous"] == 11
    disputed_group = next(g for g in disputed.groups if g[1] == "Fictional0")
    try:
        h.page_preview(disputed, UID, [(disputed_group, True)])
        raise AssertionError("ambiguous alias passed bulk review")
    except h.ReviewError:
        pass
    obsolete = h.page_preview(a, UID, [(groups[0], True)])
    try:
        h.commit(obsolete, UID, "reviewed page", collision, authorize=lambda actor: True)
        raise AssertionError("stale suggestion")
    except h.ReviewError:
        pass
    for n in (1, 2):
        selected = groups[:10]
        plan = h.page_preview(a, UID, [(g, i >= n) for i, g in enumerate(selected)])
        with ThreadPoolExecutor(2) as pool:
            assert sum(pool.map(guarded, (plan, plan))) == 1
        a = h.audit_history()
        assert all(a.matches[key].decisions[str(i)][0] == ("defer" if j < n else "confirm")
                   for j, group in enumerate(selected) for key, i in plan.slots
                   if a.matches[key].team[i].name == group[1])
        groups = groups[10:]
    assert not report().summary.games and not a.counts["eligible"]
    assert a.kinds["held"] > 0
    # Correct one suggestion, then explicitly reclaim the alias as the acting user.
    key, slot = 1, 0
    correction = h.preview(a, UID, "confirm", slots=[(key,slot)], uid=UID+20)
    assert guarded(correction)
    a = h.audit_history()
    assert a.matches[key].choices[slot].uid == UID+20
    assert guarded(h.preview(a, UID, "confirm", slots=[(key,slot)], uid=UID, note="Fixture verified"))
    a = h.audit_history()
    assert a.matches[key].choices[slot].uid == UID
    assert h.event_detail(a.history[0][0], 0)[2]["self_confirmation"]
    with db.connect() as conn:
        conn.execute("""INSERT INTO matches(date_played,winner,blue_team,red_team,blue_rating,red_rating,rating_change)
            SELECT date_played,winner,blue_team,red_team,blue_rating,red_rating,rating_change
            FROM matches WHERE id=1""")
    a = h.audit_history()
    assert a.matches[1].choices[0].kind == "confirmed" and not a.matches[73].decisions
    print("Concurrent page approvals, holds and overlapping match decisions passed")


async def solo():
    original = preserved()
    members = [NS(id=UID+i, display_name=f"Fictional{i}", name=f"user{i}", global_name=None, nick=None,
                  bot=False, roles=[NS(name="Customs Admin")], guild_permissions=NS(administrator=False))
               for i in range(67)]
    guild = NS(id=42, fetch_member=AsyncMock(return_value=members[0]), members=members, owner_id=42)

    def new_session():
        return ui.Session(guild, UID, AsyncMock())

    async def button(label):
        item = next(b for b in session.current.children if (getattr(b, "label", "") or "").startswith(label))
        click = NS(user=members[0], guild=None, response=AsyncMock(), followup=AsyncMock())
        await item.callback(click)
        return click

    session = new_session()
    start = perf_counter()
    await session.refresh()
    a = session.audit
    assert (a.counts["eligible"], a.counts["potential"], a.kinds["probable"], len(a.groups)) == (0,72,720,67)
    first = h.page_preview(a, UID, [(g, True) for g in list(a.groups)[:10]])
    checks = iter([True, False])
    try:
        h.commit(first, UID, "reviewed page", a.directory, authorize=lambda actor: next(checks))
        raise AssertionError("permission removal must roll back")
    except h.ReviewError:
        assert not h.audit_history().history
    await button("Quick Review")
    for page in range(7):
        assert len(session.message.edit.call_args.kwargs["view"]._presentation["embed"].fields) == min(10, 67-page*10)
        await button("Approve Page")
        click = await button("I reviewed")
        click.response.send_modal.assert_not_called()
        assert ui.progress(session.audit) == (min(10*(page+1),67),67)
        assert session.audit.counts["eligible"] == 0
        if page == 2:
            session = new_session()
            await session.refresh()
            await button("Quick Review")
    elapsed = perf_counter()-start
    assert len(session.audit.ready) == 72 and not report().summary.games
    assert ui.progress(session.audit) == (67,67)
    with db.connect() as conn:
        count = conn.execute("""SELECT count(*) FROM history_events,
            LATERAL jsonb_array_elements(detail->'matches') d
            WHERE actor=%s AND (d->>'self_confirmation')::boolean
            AND d->>'alias'='Fictional0' AND d->>'appearances'='11'""", (UID,)).fetchone()[0]
        assert count == 11
        assert conn.execute("SELECT count(*) FROM history_events WHERE action='page'").fetchone()[0] == 7
    start = perf_counter()
    await button("Preview Recovery")
    assert "100.0%" in session.message.edit.call_args.kwargs["view"]._presentation["embed"].description
    click = await button("Confirm Recovery")
    modal = click.response.send_modal.call_args.args[0]
    modal.children[0]._value = "CONFIRM 72"
    await modal.on_submit(NS(user=members[0], guild=None, response=AsyncMock(), followup=AsyncMock()))
    activation = perf_counter()-start
    a = h.audit_history()
    assert a.counts["eligible"] == 72 and report().summary.games == 11
    assert not a.ready and preserved() == original
    batch = a.history[0][4]
    await session.refresh("undo", batch)
    await session.save(h.preview(session.audit, UID, "undo", batch=batch), "CONFIRM 72")
    assert not h.audit_history().counts["eligible"] and preserved() == original
    print(f"67 groups, 720 appearances, seven DM pages with restart in {elapsed:.3f}s, "
          f"0 -> 72 eligible in {activation:.3f}s, self approvals and undo passed")


if __name__ == "__main__":
    with psycopg.connect(LOCAL, autocommit=True) as control:
        for case in ("solo", "exceptions"):
            schema = "bulk_" + uuid4().hex
            control.execute(f"CREATE SCHEMA {schema}")
            try:
                db.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
                seed()
                with patch.object(db, "membership_guild_id", return_value=42):
                    if case == "solo":
                        asyncio.run(solo())
                    else:
                        exceptions()
            finally:
                control.execute(f"DROP SCHEMA {schema} CASCADE")
