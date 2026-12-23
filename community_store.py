"""Prospective facts only. No access to old matches or name-based identity data."""

import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from threading import Lock

from psycopg.types.json import Jsonb

import database
import voice_time
import travo_store
from community_reports import DEFAULTS, ET
from pcl_ratings import normalized_preference as role

SCHEMA = travo_store.SCHEMA + voice_time.SCHEMA + """
CREATE TABLE IF NOT EXISTS community_config(
 guild bigint PRIMARY KEY, config jsonb NOT NULL, revision int NOT NULL DEFAULT 1,
 active uuid REFERENCES title_seasons, generation bigint NOT NULL DEFAULT 0,
 corrections bigint NOT NULL DEFAULT 0, verified_high int, panel jsonb NOT NULL DEFAULT '{}', snapshot jsonb, refreshed timestamptz,
 problem text, due timestamptz DEFAULT now());
CREATE TABLE IF NOT EXISTS community_cycles(
 guild bigint REFERENCES community_config, season uuid REFERENCES title_seasons,
 started timestamptz NOT NULL, average numeric, sample int, baseline int,
 PRIMARY KEY(guild,season));
CREATE TABLE IF NOT EXISTS community_events(
 guild bigint, season uuid, kind text, ref text, at timestamptz NOT NULL DEFAULT clock_timestamp(),
 seq bigserial, fact jsonb NOT NULL, PRIMARY KEY(guild,kind,ref),
 FOREIGN KEY(guild,season) REFERENCES community_cycles);
CREATE INDEX IF NOT EXISTS community_seq ON community_events(guild,seq);
CREATE INDEX IF NOT EXISTS community_dates ON community_events(guild,season,at);
CREATE TABLE IF NOT EXISTS community_counts(
 guild bigint REFERENCES community_config, scope text, kind text, n int NOT NULL,
 PRIMARY KEY(guild,scope,kind));
CREATE TABLE IF NOT EXISTS community_delivery(
 guild bigint REFERENCES community_config, scope text, kind text, target int, channel bigint,
 created timestamptz DEFAULT clock_timestamp(), message bigint, attempts int DEFAULT 0,
 retry timestamptz DEFAULT now(), error text, PRIMARY KEY(guild,scope,kind,target));
CREATE INDEX IF NOT EXISTS community_pending ON community_delivery(guild,retry) WHERE message IS NULL;
"""


class Invalid(Exception):
    """Safe operator guidance."""


def config(g):
    with database.connect() as db:
        row = db.execute(
            """SELECT config,revision,active,panel,refreshed,problem,due,
          (SELECT min(started) FROM community_cycles WHERE guild=community_config.guild),
          (SELECT count(*) FROM community_delivery WHERE guild=%s AND error IS NOT NULL AND message IS NULL)
          FROM community_config WHERE guild=%s""",
            (g, g),
        ).fetchone()
        if not row:
            return {
                "settings": {
                    "enabled": False,
                    "announce": False,
                    "minimum": 5,
                    "limits": DEFAULTS.copy(),
                },
                "revision": 0,
                "state": "Unconfigured",
                "panel": {},
                "error": None,
                "failures": 0,
                "updated": None,
                "due": True,
            }
        cfg, rev, sid, panel, stamp, error, due, started, bad = row
        state = (
            "Degraded"
            if error or bad
            else "Paused"
            if not cfg["enabled"]
            else "Active"
            if sid
            else "Preseason · Awaiting activation"
        )
        return {
            "settings": cfg,
            "revision": rev,
            "started": started,
            "state": state,
            "panel": panel,
            "error": error,
            "failures": bad,
            "updated": stamp,
            "due": not due or due.timestamp() <= time.time(),
        }


def save(g, rev, cfg):
    with database.connect() as db:
        if rev:
            row = db.execute(
                """UPDATE community_config SET config=%s,revision=revision+1,due=now()
             WHERE guild=%s AND revision=%s RETURNING revision""",
                (Jsonb(cfg), g, rev),
            )
        else:
            row = db.execute(
                """INSERT INTO community_config(guild,config) VALUES (%s,%s)
             ON CONFLICT DO NOTHING RETURNING revision""",
                (g, Jsonb(cfg)),
            )
        if not row.fetchone():
            raise Invalid("Configuration changed. Reopen setup.")


def activate(db, g, ending, members, name, stamp):
    """Only called inside the authorized rollover, after the transition receipt."""
    row = db.execute(
        """SELECT successor,completed FROM season_receipts
        WHERE guild=%s AND season=%s""",
        (g, ending),
    ).fetchone()
    if not row:
        raise Invalid("Season transition receipt unavailable.")
    sid, at = row
    current = db.execute(
        "SELECT active FROM community_config WHERE guild=%s FOR UPDATE", (g,)
    ).fetchone()
    if not current or current[0] == sid:
        return
    if current[0] and str(current[0]) != str(ending):
        raise Invalid("Unexpected community season.")
    if current[0]:
        db.execute(
            f"""UPDATE community_cycles SET (average,sample)=(
          SELECT avg(p.rating),count(*) FROM season_player_history p WHERE season_name=%s AND archived_at=%s
          AND rating>0 AND {database.SEASONAL_PLAYER}) WHERE guild=%s AND season=%s""",
            (name, stamp, g, g, list(members), g, ending),
        )
    baseline = len(set(members))
    db.execute(
        "INSERT INTO community_cycles(guild,season,started,baseline) VALUES (%s,%s,%s,%s)",
        (g, sid, at, baseline),
    )
    db.execute(
        """UPDATE community_config SET active=%s,verified_high=coalesce(verified_high,%s),
        generation=generation+1,due=now() WHERE guild=%s""",
        (sid, baseline, g),
    )


def advance(db, g, cfg, scope, kind, delta):
    if not delta:
        return
    value = db.execute(
        """INSERT INTO community_counts VALUES (%s,%s,%s,%s)
        ON CONFLICT(guild,scope,kind) DO UPDATE SET n=community_counts.n+excluded.n RETURNING n""",
        (g, scope, kind, delta),
    ).fetchone()[0]
    if delta < 0:
        db.execute(
            """DELETE FROM community_delivery WHERE guild=%s AND scope=%s AND kind=%s
            AND target>%s AND message IS NULL AND attempts=0""",
            (g, scope, kind, value),
        )
    elif cfg["announce"]:
        for threshold in cfg["limits"].get(kind, []):
            if value - delta < threshold <= value:
                db.execute(
                    """INSERT INTO community_delivery(guild,scope,kind,target,channel)
                  VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                    (g, scope, kind, threshold, cfg["news"]),
                )


def verified(g, total):
    with database.connect() as db:
        row = db.execute(
            "SELECT config,verified_high FROM community_config WHERE guild=%s AND active IS NOT NULL FOR UPDATE",
            (g,),
        ).fetchone()
        if row and total > row[1]:
            cfg, previous = row
            db.execute(
                "UPDATE community_config SET verified_high=%s WHERE guild=%s",
                (total, g),
            )
            db.execute(
                "INSERT INTO community_counts VALUES (%s,'lifetime','Verified',%s) ON CONFLICT DO NOTHING",
                (g, previous),
            )
            advance(db, g, cfg, "lifetime", "Verified", total - previous)


def eligible(uid):
    return type(uid) is int and uid > 0 and not 900001 <= uid <= 900010


def record(db, g, kind, ref, fact):
    if not g or not ref:
        return
    row = db.execute(
        """SELECT active,config FROM community_config WHERE guild=%s AND active IS NOT NULL FOR UPDATE""",
        (g,),
    ).fetchone()
    if not row:
        return
    sid, cfg = row
    event = db.execute(
        """INSERT INTO community_events(guild,season,kind,ref,fact) VALUES (%s,%s,%s,%s,%s)
         ON CONFLICT DO NOTHING RETURNING at""",
        (g, sid, kind, str(ref), Jsonb(fact)),
    ).fetchone()
    if not event:
        return
    db.execute(
        "UPDATE community_config SET generation=generation+1 WHERE guild=%s", (g,)
    )
    if kind in ("game", "mayram"):
        count_game(db, g, cfg, sid, kind, event[0], fact, 1)


def count_game(db, g, cfg, sid, kind, at, fact, sign):
    if kind == "mayram":
        advance(db, g, cfg, "lifetime", "Mayrams", sign)
        return
    advance(db, g, cfg, "lifetime", "Games", sign)
    advance(db, g, cfg, "lifetime", "Appearances", 10 * sign)
    advance(db, g, cfg, at.astimezone(ET).date().isoformat(), "Daily", sign)
    counts = db.execute(
        """INSERT INTO community_counts SELECT %s,%s,'uid:'||u,%s
        FROM unnest(%s::bigint[]) u ON CONFLICT(guild,scope,kind)
        DO UPDATE SET n=community_counts.n+excluded.n RETURNING n""",
        (g, str(sid), sign, fact["ids"]),
    ).fetchall()
    advance(
        db,
        g,
        cfg,
        str(sid),
        "Participants",
        sign * sum(v == (1 if sign > 0 else 0) for (v,) in counts),
    )


def rollback(db, g, match):
    row = db.execute(
        "SELECT active,config FROM community_config WHERE guild=%s FOR UPDATE", (g,)
    ).fetchone()
    if row and row[0]:
        deleted = db.execute(
            """DELETE FROM community_events WHERE guild=%s AND season=%s AND kind='game'
                AND ref=%s RETURNING at,fact""",
            (g, row[0], str(match)),
        ).fetchone()
        if deleted:
            count_game(db, g, row[1], row[0], "game", *deleted, -1)
            db.execute(
                "UPDATE community_config SET generation=generation+1,corrections=corrections+1,due=now() WHERE guild=%s",
                (g,),
            )


def game(db, g, match, mode, winner, roster, blue, red, limit):
    ids = [p["discord_id"] for p in roster]
    if (
        mode not in ("open", "emerald", "diamond", "captains", "mayram")
        or winner not in ("blue", "red")
        or len(ids) != 10
        or len(set(ids)) != 10
        or not all(map(eligible, ids))
        or any(p.get("test_player") for p in roster)
    ):
        return
    fact = {
        "ids": ids,
        "mode": mode,
        "winner": winner,
        "seconds": roster[0].get("community_wait"),
    }
    if mode == "mayram":
        return record(db, g, "mayram", match, fact)
    lanes = []
    outcomes = []
    for p in roster:
        lane = role(p.get("assigned_role"))
        rating = p.get("role_ratings", {}).get(p.get("assigned_role"))
        lanes.append((lane, rating))
        a, b = role(p.get("primary_role")), role(p.get("secondary_role"))
        if p.get("forced_fill_secondary"):
            b = role(p.get("community_secondary"))
        outcomes.append(
            None
            if not lane or not a
            else "Fill"
            if a == "Fill"
            else "Primary"
            if a == lane
            else "Secondary"
            if b == lane
            else "Fill"
            if b == "Fill" or p.get("third_role") == "Fill" or p.get("emergency_fill") and lane != role(p.get("third_role"))
            else "Third"
            if lane == role(p.get("third_role"))
            else "Off-role"
            if b
            else None
        )
    fact.update(blue=blue, red=red, lanes=lanes, limit=limit, assignments=outcomes)
    record(db, g, "game", match, fact)


def readiness(check, passed):
    if all(map(eligible, check["players"])):
        with database.connect() as db:
            record(
                db,
                check["guild"],
                "ready",
                check["id"],
                {"mode": check["mode"], "passed": passed},
            )


# Writers serialize by guild before inserting. New results append to a cached
# sequence, while rollback invalidates the entire affected snapshot.
_cache = {}
_cache_lock = Lock()


def facts(db, g, version, corrections):
    with _cache_lock:
        prev, epoch, seq, events = _cache.get(g, (-1, -1, 0, ()))
        if version == prev and epoch == corrections:
            return events
        if epoch != corrections or prev > version:
            seq, events = 0, ()
        extra = []
        since = seq
        for seq, k, r, s, at, x in db.execute(
            "SELECT seq,kind,ref,season,at,fact FROM community_events WHERE guild=%s AND seq>%s ORDER BY seq",
            (g, since),
        ):
            extra.append(dict(x, kind=k, ref=r, sid=str(s), at=at.astimezone(ET)))
        events += tuple(extra)
        if len(_cache) >= 2 and g not in _cache:
            _cache.pop(next(iter(_cache)))
        _cache[g] = (version, corrections, seq, events)
        return events


def load(g, members):
    with database.connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        row = db.execute(
            "SELECT active,generation,corrections FROM community_config WHERE guild=%s",
            (g,),
        ).fetchone()
        if not row:
            return None
        if not row[0]:
            sid = db.execute("SELECT id FROM title_seasons WHERE finalized IS NULL").fetchone()
            voice = voice_time.community(db, g, sid[0], datetime.now(UTC)) if sid else None
            return {"voice": voice} if voice else None
        events = facts(db, g, row[1], row[2])
        cycles = [
            {
                "sid": str(s),
                "name": name,
                "start": start.astimezone(ET),
                "average": float(avg) if avg else None,
                "sample": n,
            }
            for s, name, start, avg, n in db.execute(
                """SELECT season,name,started,average,sample FROM community_cycles
                JOIN title_seasons ON season=id WHERE guild=%s ORDER BY started DESC""",
                (g,),
            )
        ]
        players = db.execute(
            f"""SELECT p.discord_id,p.rating,p.season_rating_change,p.primary_role,p.secondary_role,
             p.third_role,m.rating, coalesce((to_jsonb(p)->>'public_history')::boolean,false)
             AND to_jsonb(p)->>'pcl_profile_key' IS NOT NULL
             FROM players p LEFT JOIN mayram_players m USING(discord_id)
             WHERE {database.SEASONAL_PLAYER}""",
            (g, g, list(members)),
        ).fetchall()
        registered = db.execute(
            "SELECT count(*) FROM players WHERE discord_id NOT BETWEEN 900001 AND 900010"
        ).fetchone()[0]
        voice = voice_time.community(db, g, row[0], datetime.now(UTC))
        reached = db.execute(
            "SELECT scope,kind,target FROM community_delivery WHERE guild=%s AND message IS NOT NULL ORDER BY created DESC",
            (g,),
        ).fetchall()
    return {
        "events": events,
        "cycles": cycles,
        "registered": registered,
        "players": players,
        "verified": len(members),
        "voice": voice,
        "reached": reached,
    }


@contextmanager
def exclusive(g):
    with database.connect() as db:
        db.autocommit = True
        if not db.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s,0))", (f"community:{g}",)
        ).fetchone()[0]:
            raise Invalid("A refresh is already running.")
        yield


def remember(g, panel):
    with database.connect() as db:
        db.execute(
            "UPDATE community_config SET panel=%s WHERE guild=%s", (Jsonb(panel), g)
        )


def finish(g, rev, text, error=None):
    with database.connect() as db:
        db.execute(
            """UPDATE community_config SET problem=%s,due=now()+%s,
            refreshed=CASE WHEN %s THEN refreshed ELSE now() END,snapshot=coalesce(%s,snapshot)
            WHERE guild=%s AND revision=%s""",
            (
                error,
                timedelta(minutes=2 if error else 25),
                bool(error),
                Jsonb(text) if text else None,
                g,
                rev,
            ),
        )


def deliveries(g, history=False, page=0):
    with database.connect() as db:
        return db.execute(
            """SELECT scope,kind,target,channel,created,message,attempts,error FROM community_delivery
            WHERE guild=%s AND (%s OR (message IS NULL AND retry<=now() AND
            EXISTS(SELECT FROM community_counts c WHERE
            (c.guild,c.scope,c.kind)=(community_delivery.guild,community_delivery.scope,community_delivery.kind) AND c.n>=community_delivery.target)
            AND EXISTS(SELECT FROM community_config f WHERE f.guild=community_delivery.guild
              AND (f.config->'limits'->community_delivery.kind) @> to_jsonb(community_delivery.target))))
            ORDER BY CASE WHEN %s THEN created END DESC,created LIMIT 8 OFFSET %s""",
            (g, history, history, page * 8),
        ).fetchall()


def attempt(g, key, message=None, error=None, channel=None):
    with database.connect() as db:
        return db.execute(
            """UPDATE community_delivery SET message=%s,error=%s,channel=coalesce(%s,channel),
          attempts=attempts+CASE WHEN %s THEN 1 ELSE 0 END,
          retry=now()+least(60,2^least(6,attempts))*interval '1 minute'
          WHERE guild=%s AND scope=%s AND kind=%s AND target=%s AND message IS NULL
          AND (%s OR EXISTS(SELECT FROM community_counts c WHERE
          (c.guild,c.scope,c.kind)=(community_delivery.guild,community_delivery.scope,community_delivery.kind)
          AND c.n>=community_delivery.target)) RETURNING attempts""",
            (message, error, channel, not (message or error), g, *key, channel is None),
        ).fetchone()


def retry(g):
    with database.connect() as db:
        db.execute(
            "UPDATE community_delivery SET retry=now() WHERE guild=%s AND message IS NULL",
            (g,),
        )
