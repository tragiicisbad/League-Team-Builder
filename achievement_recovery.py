"""Read-only administrator plans and atomic projection replacement."""

from dataclasses import dataclass
from hashlib import sha256
import secrets
import time

import achievement_storage as store
from achievement_catalog import CATALOG, VERSION
from achievement_engine import project
import database


@dataclass(frozen=True)
class Plan:
    token: str
    actor: int
    target: int | None
    registered: int
    games: int
    excluded: int
    players: int
    awards: int
    titles: int
    added: int
    lost: int
    batch: str
    expires: float


def calculate(db, actor, target=None, progress=None):
    ids = store.registered(db)
    if target is not None and target not in ids:
        raise store.Changed("Choose a registered player.")
    if progress:
        progress("Checking eligible results and identity evidence…")
    rows = store.sources(db)
    if target is not None:
        # A targeted repair never imports unapproved historical evidence.
        rows = store.retained(rows, store.facts(db), set())
    selected = ids if target is None else {target}
    old = store.profiles(db, selected)
    if progress:
        progress(f"Calculating progress across {len(rows):,} saved match keys…")
    baseline = target is None or db.execute("SELECT baseline FROM ach_config").fetchone()[0]
    projected = project(rows, selected, baseline)
    digest = sha256(repr((VERSION, tuple(CATALOG.values()), sorted(selected), target)).encode())
    for item in rows:
        digest.update(repr(item).encode())
    digest.update(repr(db.execute("SELECT max(seq) FROM ach_events").fetchone()).encode())
    eligible = sum(game is not None for *_, game in rows)
    new = lost = awards = titles = 0
    for uid in selected:
        data = projected.get(uid, {})
        before = old.get(uid, ({},))[0].get("unlocked", {})
        after = data.get("unlocked", {})
        awards += len(after)
        titles += len(store.ownership(data))
        new += len(after.keys() - before.keys())
        lost += len(before.keys() - after.keys())
    plan = Plan(
        digest.hexdigest(),
        actor,
        target,
        len(ids),
        eligible,
        len(rows) - eligible,
        len(projected),
        awards,
        titles,
        new,
        lost,
        secrets.token_hex(8),
        time.monotonic() + 300,
    )
    return plan, rows, old, projected


def preview(actor, target=None, progress=None):
    with database.connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        return calculate(db, actor, target, progress)[0]


def confirm(plan, actor, authorize, progress=None):
    if plan.actor != actor or plan.expires < time.monotonic() or not authorize():
        raise store.Changed("Preview expired or access changed.")
    with database.connect() as db:
        store.transaction(db)
        actual, rows, old, projected = calculate(db, actor, plan.target, progress)
        if actual.token != plan.token or plan.expires < time.monotonic():
            raise store.Changed("Evidence or inventory changed. Preview again.")
        if progress:
            progress("Saving the reviewed batch and checking title ownership…")
        if plan.target is None:
            store.store_games(db, rows, True)
            # Rows committed after our snapshot remain queued for the live worker.
            db.execute("DELETE FROM ach_jobs")
            db.execute(
                "UPDATE ach_config SET baseline=true,version=%s,healthy_at=now(),error=NULL", (VERSION,)
            )
        changed = store.apply(db, old, projected, plan.batch, actor)
        store.audit_event(
            db,
            actor,
            plan.target,
            "backfill" if plan.target is None else "repair",
            dict(changed=changed, added=actual.added, lost=actual.lost, digest=plan.token),
            plan.batch,
        )
        if not authorize():
            raise store.Changed("Access changed. Batch canceled.")
    return changed


def status():
    with database.connect() as db:
        return db.execute("""SELECT baseline,version,healthy_at,error,channel,
            (SELECT count(*) FROM ach_jobs), (SELECT count(*) FROM ach_profiles),
            (SELECT count(*) FROM ach_outbox WHERE state='failed' OR (state='claimed' AND attempted < now()-interval '5 minutes')),
            (SELECT count(*) FROM ach_outbox WHERE state='pending') FROM ach_config""").fetchone()


def history(target, page):
    with database.connect() as db:
        return db.execute(
            """SELECT at,action,actor,batch,detail->'added',detail->'lost',version,detail->'removed',detail->>'channel',detail->>'changed'
            FROM ach_events WHERE uid IS NOT DISTINCT FROM %s::bigint
            ORDER BY seq DESC LIMIT 7 OFFSET %s""",
            (target, page * 6),
        ).fetchall()


def configure(actor, channel, authorize):
    with database.connect() as db:
        store.transaction(db)
        db.execute("UPDATE ach_config SET channel=%s", (channel,))
        store.audit_event(db, actor, None, "announcements", {"channel": channel})
        if not authorize():
            raise store.Changed("Access changed. Configuration canceled.")
