"""Transactional evidence for prospective PCL actions. No Discord or season ownership."""

import asyncio
import hashlib
import logging
import re
from contextvars import ContextVar
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb

import database
import self_management

LOG = logging.getLogger(__name__)
CUTOFF = "((now() AT TIME ZONE 'UTC' - interval '2 months') AT TIME ZONE 'UTC')"
REQUEST = ContextVar("dashboard_request", default=None)
EDITS = {
    "Rating updated": ("rating",),
    "Rank updated": ("rank", "rating"),
    "Role rating updated": ("role_ratings", "rating"),
    "Role preferences updated": (
        "primary_role",
        "secondary_role",
        "third_role",
        "avoided_role",
        "rating",
    ),
    "Avoided role updated": ("avoided_role",),
}


def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS pcl_audit_events(
        guild bigint NOT NULL, ref text NOT NULL, created timestamptz NOT NULL DEFAULT now(),
        actor bigint, target bigint, category text NOT NULL, action text NOT NULL,
        outcome text NOT NULL, source text NOT NULL, self_action boolean NOT NULL,
        ticket bigint, game bigint, reason text, prior jsonb, resulting jsonb,
        version text, season uuid, original text, reversed_by text, request bigint,
        sync_pending boolean NOT NULL DEFAULT false, PRIMARY KEY(guild,ref));
        CREATE TABLE IF NOT EXISTS pcl_audit_retention(
        id boolean PRIMARY KEY DEFAULT true, cleaned timestamptz, removed bigint DEFAULT 0, failure timestamptz);
        CREATE UNIQUE INDEX IF NOT EXISTS pcl_audit_undo ON pcl_audit_events(guild,original)
            WHERE original IS NOT NULL AND outcome='success'""")
    for col in (
        "created",
        "actor",
        "target",
        "category",
        "action",
        "outcome",
        "self_action",
        "ticket",
        "game",
        "request",
    ):
        db.execute(
            f"CREATE INDEX IF NOT EXISTS pcl_audit_{col}_idx ON pcl_audit_events(guild,{col},ref)"
        )


def cleanup():
    """Single scheduled batch across workers. Operational ledgers are read-only here."""
    try:
        with database.connect() as db:
            if not db.execute("SELECT pg_try_advisory_xact_lock(775499)").fetchone()[0]:
                return
            if db.execute("""SELECT 1 FROM pcl_audit_retention
                    WHERE cleaned>now()-interval '1 hour' AND failure IS NULL""").fetchone():
                return
            # An expired original remains until its linked reversal has also aged out.
            count = db.execute(f"""DELETE FROM pcl_audit_events WHERE (guild,ref) IN (
                SELECT e.guild,e.ref FROM pcl_audit_events e WHERE created < {CUTOFF}
                AND outcome NOT IN ('pending','unconfirmed') AND NOT sync_pending
                AND NOT EXISTS (SELECT FROM pcl_audit_events r WHERE r.guild=e.guild AND r.original=e.ref)
                ORDER BY created LIMIT 2000 FOR UPDATE SKIP LOCKED)""").rowcount
            db.execute(
                """INSERT INTO pcl_audit_retention(id,cleaned,removed) VALUES(true,now(),%s)
                ON CONFLICT(id) DO UPDATE SET cleaned=now(),removed=excluded.removed,failure=NULL""",
                (count,),
            )
    except (psycopg.Error, RuntimeError, OSError, ValueError) as exc:
        LOG.warning("Audit retention unavailable (%s)", type(exc).__name__)
        try:
            with database.connect() as db:
                db.execute("""INSERT INTO pcl_audit_retention(id,failure) VALUES(true,now())
                    ON CONFLICT(id) DO UPDATE SET failure=now()""")
        except (psycopg.Error, RuntimeError, OSError):
            LOG.warning("Audit retention checkpoint unavailable")


def reference(guild, key):
    return hashlib.sha256(f"{guild}:{key}".encode()).hexdigest()[:20]


def reason_text(value):
    text = " ".join((value or "").split())[:120]
    if re.search(
        r"(?i)https?[:/]|token|passw|secret|credential|api.?key|postgres|[a-z0-9_-]{24,}|[=@<>\\]",
        text,
    ):
        return "Redacted"
    return re.sub(r"[^\w ,.'()/-]", "", text) or None


def record(
    db,
    guild,
    actor,
    category,
    action,
    *,
    key=None,
    target=None,
    game=None,
    ticket=None,
    outcome="success",
    source="PCL",
    prior=None,
    resulting=None,
    reason=None,
    version=None,
    season=None,
    original=None,
    request=None,
    sync=False,
):
    if not guild:
        return
    ref = reference(guild, key or uuid4().hex)
    db.execute(
        """INSERT INTO pcl_audit_events
        (guild,ref,actor,target,category,action,outcome,source,self_action,game,ticket,reason,
         prior,resulting,version,season,original,request,sync_pending)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT(guild,ref) DO NOTHING""",
        (
            guild,
            ref,
            actor,
            target,
            category,
            action,
            outcome,
            source,
            bool(actor and actor == target),
            game,
            ticket,
            reason_text(reason),
            Jsonb(prior) if prior else None,
            Jsonb(resulting) if resulting else None,
            version,
            season,
            original,
            request or REQUEST.get(),
            sync,
        ),
    )
    return ref


def season_event(db, guild, actor, reference, action, outcome):
    """Season Management supplies a stable receipt and a public action label only."""
    return record(
        db,
        guild,
        actor,
        "Season",
        action,
        key=f"season:{reference}:{action}",
        outcome="success" if outcome == "completed" else outcome,
        source="Season Management",
        season=reference,
    )


async def observed(guild, actor, category, action, **kwargs):
    """Best-effort observation after an external resource has already changed."""

    def save():
        with database.connect() as db:
            record(db, guild, actor, category, action, **kwargs)

    try:
        await asyncio.to_thread(save)
    except (psycopg.Error, RuntimeError, OSError, ValueError) as exc:
        LOG.warning("Operational audit unavailable (%s)", type(exc).__name__)


def snapshot(player, action):
    return {k: player[k] for k in EDITS[action]}


def stamp(db, uid):
    return db.execute(
        """SELECT xmin::text,(SELECT id FROM title_seasons WHERE finalized IS NULL)
        FROM players WHERE discord_id=%s""",
        (uid,),
    ).fetchone()


def edited(db, guild, actor, uid, request, action, before, after, reason):
    version, season = stamp(db, uid)
    record(
        db,
        guild,
        actor,
        "Players",
        action,
        key=f"edit:{request}",
        target=uid,
        request=request,
        prior=snapshot(before, action),
        resulting=snapshot(after, action),
        version=version,
        season=season,
        reason=reason,
        source="Player editor",
    )


class Conflict(ValueError):
    pass


def checked(db, guild, ref, uid):
    import return_state

    row = db.execute(
        f"""SELECT action,prior,resulting,version,season,outcome,reversed_by,actor
        FROM pcl_audit_events WHERE guild=%s AND ref=%s AND target=%s AND created >= {CUTOFF}
        AND version IS NOT NULL AND source='Player editor' AND original IS NULL
        FOR UPDATE""",
        (guild, ref, uid),
    ).fetchone()
    if not row or row[0] not in EDITS or row[5] != "success" or row[6]:
        raise Conflict("Unavailable, expired or already reversed.")
    action, before, after, version, season = row[:5]
    if (
        not season
        or before == after
        or not db.execute(
            "SELECT 1 FROM players WHERE discord_id=%s FOR UPDATE", (uid,)
        ).fetchone()
    ):
        raise Conflict("Missing season, player or changed values.")
    player = database.get_player(uid, transaction=db)
    if stamp(db, uid) != (version, season) or snapshot(player, action) != after:
        raise Conflict("Player or season changed since this adjustment.")
    if (
        return_state.blocked(db, guild, uid)
        or db.execute(
            "SELECT 1 FROM pending_rating_sync WHERE discord_id=%s", (uid,)
        ).fetchone()
    ):
        raise Conflict("Resolve the return review or pending rating sync first.")
    return action, before, after, row[7]


def preview(guild, ref, uid):
    with database.connect() as db:
        return checked(db, guild, ref, uid)


def restore(app, db, uid, action, before, after):
    if action == "Rank updated":
        app.update_player_rank_manual(
            uid, before["rank"], before["rating"], transaction=db
        )
    elif action == "Rating updated":
        app.update_player_rating_manual(uid, before["rating"], transaction=db)
    elif action == "Avoided role updated":
        app.update_player_avoided_role_manual(
            uid, before["avoided_role"], transaction=db
        )
    elif action == "Role rating updated":
        lanes = [
            r
            for r, v in before["role_ratings"].items()
            if after["role_ratings"][r] != v
        ]
        if len(lanes) != 1:
            raise Conflict("No single lane adjustment can be verified.")
        role = lanes[0]
        app.update_player_role_rating_manual(
            uid, role, before["role_ratings"][role], transaction=db
        )
        app.update_overall_rating_from_selected_roles(uid, transaction=db)
    elif action == "Role preferences updated":
        app.update_player_role_preferences_manual(
            uid,
            before["primary_role"],
            before["secondary_role"],
            before.get("third_role"),
            transaction=db,
        )
        # Preference changes clear legacy avoid settings. Restore the original
        # value in this same transaction before verifying the full snapshot.
        app.update_player_avoided_role_manual(uid, before["avoided_role"], transaction=db)
        app.update_overall_rating_from_selected_roles(uid, transaction=db)
    else:
        raise Conflict("Use the dedicated recovery workflow.")
    if snapshot(database.get_player(uid, transaction=db), action) != before:
        raise Conflict(
            "The current rating rules cannot safely reproduce the previous values."
        )


def busy(app):
    return (
        any(
            getattr(app, name, None)
            for name in (
                "ready_check",
                "captain_draft",
                "last_blue_team",
                "last_red_team",
                "other_game",
            )
        )
        or getattr(app, "queue_snapshot_restored", True) is False
    )


def reverse(app, guild, actor, uid, ref, request, reason, denied=None):
    """Caller holds result_lock and reauthorizes. A savepoint keeps rejected attempts."""
    with database.connect() as db:
        db.execute("SET LOCAL lock_timeout='2s'")
        # Serialize a replay of the very same Discord request before deciding
        # whether another operation owns the season lock.
        db.execute("SELECT pg_advisory_xact_lock(%s)", (-request,))
        held = db.execute("SELECT pg_try_advisory_xact_lock(737015204303)").fetchone()[
            0
        ]
        key = f"undo:{request}"
        if db.execute(
            "SELECT 1 FROM pcl_audit_events WHERE guild=%s AND ref=%s",
            (guild.id, reference(guild.id, key)),
        ).fetchone():
            raise Conflict("This confirmation was already processed.")
        error = None
        before = after = None
        try:
            with db.transaction():
                if not held:
                    raise Conflict(
                        "Season or match operation in progress. Refresh before retrying."
                    )
                if denied or not self_management.allowed(
                    guild, actor, uid, app.is_admin_member
                ):
                    raise Conflict(
                        denied or "Current permissions do not allow this reversal."
                    )
                action, before, after, _ = checked(db, guild.id, ref, uid)
                if busy(app):
                    raise Conflict(
                        "Wait until the active game or ready check has ended."
                    )
                restore(app, db, uid, action, before, after)
        except Conflict as exc:
            error = str(exc)
        except Exception:  # noqa: BLE001 - roll back the savepoint and retain the failed request
            error = "The edit could not be safely reversed."
        link = record(
            db,
            guild.id,
            actor.id,
            "Players",
            "Undo adjustment",
            target=uid,
            outcome="failed" if error else "success",
            source="Audit Center",
            key=key,
            original=ref,
            prior=after,
            resulting=None if error else before,
            reason=reason,
            sync=not error,
        )
        if not error:
            db.execute(
                "UPDATE pcl_audit_events SET reversed_by=%s WHERE guild=%s AND ref=%s",
                (link, guild.id, ref),
            )
    if error:
        raise Conflict(error)
    return link


async def sync(app, guild, uid, link):
    """Retry only Discord reconciliation, always from the current registration."""

    def available():
        import return_state

        with database.connect() as db:
            if not db.execute(
                """SELECT 1 FROM pcl_audit_events WHERE guild=%s AND ref=%s
                    AND target=%s AND sync_pending AND original IS NOT NULL""",
                (guild.id, link, uid),
            ).fetchone():
                raise Conflict("No pending sync.")
            if return_state.blocked(db, guild.id, uid):
                raise Conflict("Return review pending.")
            return database.get_player(uid, transaction=db)

    if busy(app):
        raise Conflict("Wait for queue recovery or game completion.")
    player = await asyncio.to_thread(available)
    if not player:
        raise Conflict("Registration missing.")
    member = await guild.fetch_member(uid)
    if member.id != uid or member.bot:
        raise Conflict("Target identity changed.")
    app.refresh_player_in_queues(uid)
    await app.update_queue_message()
    if not await app.sync_member_rank_role(member, player["rating"]):
        raise Conflict("Check rank role permissions.")
    if not await app.sync_member_primary_queue_role(member, player["primary_role"]):
        raise Conflict("Check queue role permissions.")

    def done():
        with database.connect() as db:
            db.execute(
                "UPDATE pcl_audit_events SET sync_pending=false WHERE guild=%s AND ref=%s AND target=%s",
                (guild.id, link, uid),
            )

    await asyncio.to_thread(done)
