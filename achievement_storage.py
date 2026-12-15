"""Cosmetic PostgreSQL projection. Official writes only enqueue inexpensive hints."""

from collections import defaultdict
from datetime import datetime, timezone

from psycopg.types.json import Jsonb

import database
from achievement_catalog import CATALOG, VERSION
from achievement_engine import project
from historical_identity_recovery import resolve
from player_analytics import CURRENT
from player_relationships import Game, SAVED, tournament_evidence

LOCK = 775920455


class Changed(ValueError):
    pass


def setup():
    with database.connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK,))
        db.execute("""
        CREATE TABLE IF NOT EXISTS ach_jobs (
            seq bigserial PRIMARY KEY, live integer, stamp text, created timestamptz DEFAULT now());
        ALTER TABLE ach_jobs ADD COLUMN IF NOT EXISTS stamp text;
        CREATE TABLE IF NOT EXISTS ach_config (
            singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
            channel bigint, baseline boolean DEFAULT false, version integer DEFAULT 0,
            healthy_at timestamptz, error text);
        INSERT INTO ach_config(singleton) VALUES(true) ON CONFLICT DO NOTHING;
        CREATE TABLE IF NOT EXISTS ach_facts (
            season text, archived text, number integer, played text, winner text,
            ids bigint[], roles text[], provenance text[],
            PRIMARY KEY (season, archived, number));
        CREATE INDEX IF NOT EXISTS ach_participants ON ach_facts USING gin(ids);
        CREATE INDEX IF NOT EXISTS ach_dates ON ach_facts(played);
        CREATE INDEX IF NOT EXISTS ach_gaps ON ach_facts(number) WHERE ids IS NULL;
        CREATE TABLE IF NOT EXISTS ach_profiles (
            uid bigint PRIMARY KEY, collection jsonb NOT NULL DEFAULT '{}', equipped text,
            threshold integer NOT NULL DEFAULT 0, announce boolean NOT NULL DEFAULT false);
        CREATE TABLE IF NOT EXISTS ach_events (
            seq bigserial PRIMARY KEY, at timestamptz DEFAULT now(), actor bigint, uid bigint,
            action text NOT NULL, version integer NOT NULL, batch text, detail jsonb NOT NULL);
        CREATE INDEX IF NOT EXISTS ach_log ON ach_events(uid,seq DESC);
        CREATE TABLE IF NOT EXISTS ach_firsts (
            award text PRIMARY KEY, owners bigint[] NOT NULL, batch text, historical boolean NOT NULL);
        CREATE TABLE IF NOT EXISTS ach_outbox (
            seq bigserial PRIMARY KEY, uid bigint, awards text[], channel bigint, batch text,
            state text DEFAULT 'pending', attempted timestamptz);
        CREATE INDEX IF NOT EXISTS ach_pending ON ach_outbox(seq) WHERE state='pending';
        CREATE OR REPLACE FUNCTION enqueue_achievement() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_TABLE_NAME='matches' AND TG_OP='INSERT' THEN
                INSERT INTO ach_jobs(live,stamp) VALUES(NEW.id,md5(jsonb_build_array(
                    NEW.id,NEW.date_played,lower(NEW.winner),NEW.blue_team,NEW.red_team,
                    NEW.relationship_ids,NEW.relationship_roles,NEW.relationship_mode)::text));
            ELSE
                INSERT INTO ach_jobs DEFAULT VALUES;
            END IF;
            RETURN NULL;
        EXCEPTION WHEN OTHERS THEN
            RAISE WARNING 'Achievement event deferred to reconciliation';
            RETURN NULL;
        END $$;
        CREATE OR REPLACE TRIGGER achievement_live AFTER INSERT ON matches
            FOR EACH ROW EXECUTE FUNCTION enqueue_achievement();
        CREATE OR REPLACE TRIGGER achievement_change AFTER UPDATE OR DELETE OR TRUNCATE ON matches
            FOR EACH STATEMENT EXECUTE FUNCTION enqueue_achievement();
        """)
        for table in ("season_match_history", "history_links", "riot_games"):
            if db.execute("SELECT to_regclass(%s)", (table,)).fetchone()[0]:
                if table == "season_match_history":
                    db.execute("""CREATE OR REPLACE TRIGGER achievement_change
                        AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON season_match_history
                        FOR EACH STATEMENT EXECUTE FUNCTION enqueue_achievement()""")
                    continue
                # Staged review decisions and pending tournament games do not alter eligibility.
                column, predicate = (
                    ("identities", "IS NOT NULL") if table == "history_links" else ("status", "= 'completed'")
                )
                for event, refs in (("INSERT", ["NEW"]), ("UPDATE", ["NEW", "OLD"]), ("DELETE", ["OLD"])):
                    test = " OR ".join(f"{ref}.{column} {predicate}" for ref in refs)
                    db.execute(f"""CREATE OR REPLACE TRIGGER achievement_{event.lower()} AFTER {event}
                        ON {table} FOR EACH ROW WHEN ({test}) EXECUTE FUNCTION enqueue_achievement()""")
                db.execute(f"""CREATE OR REPLACE TRIGGER achievement_change AFTER TRUNCATE ON {table}
                               FOR EACH STATEMENT EXECUTE FUNCTION enqueue_achievement()""")


def transaction(db):
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
    if not db.execute("SELECT pg_try_advisory_xact_lock(%s)", (LOCK,)).fetchone()[0]:
        raise Changed("Processing is busy. Refresh shortly.")


def audit_event(db, actor, uid, action, detail, batch=None):
    db.execute(
        """INSERT INTO ach_events(actor,uid,action,version,batch,detail)
                  VALUES (%s,%s,%s,%s,%s,%s)""",
        (actor, uid, action, VERSION, batch, Jsonb(detail)),
    )


def ownership(collection):
    return {CATALOG[k].title for k in collection.get("unlocked", {}) if k in CATALOG and CATALOG[k].title}


def eligible(db, guild, members):
    return {
        r[0]
        for r in db.execute(
            f"""SELECT p.discord_id FROM players p
        WHERE p.discord_id=ANY(%s::bigint[]) AND p.discord_id NOT BETWEEN 900001 AND 900010
        AND {database.DISCORD_LEADERBOARD_PLAYER}
        AND NOT EXISTS (SELECT 1 FROM pcl_return_reviews r WHERE r.guild_id=%s
        AND r.discord_id=p.discord_id AND r.current_cycle AND r.status <> 'approved')""",
            (list(members), guild, guild),
        )
    }


def profiles(db, ids=None):
    where = "" if ids is None else "WHERE uid=ANY(%s::bigint[])"
    return {
        uid: (data, title, threshold, announce)
        for uid, data, title, threshold, announce in db.execute(
            f"SELECT uid,collection,equipped,threshold,announce FROM ach_profiles {where}",
            None if ids is None else (list(ids),),
        )
    }


def sources(db, live=None):
    evidence = tournament_evidence(db, None) if live is None else {}
    where = "" if live is None else "WHERE source_key=ANY(%s::int[])"
    rows = db.execute(
        f"""WITH saved AS NOT MATERIALIZED ({SAVED})
        SELECT number,date_played,winner,season,archived,relationship_ids,relationship_roles,
        relationship_mode,blue_team,red_team,source_key,l.fingerprint,l.identities,l.provenance
        FROM saved LEFT JOIN history_links l USING(source_key) {where} ORDER BY source_key""",
        None if live is None else (list(live),),
    )
    return [(r[3:5], r[0], r[1], game) for r, _, game, _, _ in resolve(rows, evidence)]


def facts(db, ids=None):
    where = "" if ids is None else "WHERE ids && %s::bigint[] OR ids IS NULL"
    rows = db.execute(
        f"SELECT season,archived,number,played,winner,ids,roles,provenance FROM ach_facts {where}",
        None if ids is None else (list(ids),),
    )
    return [
        (
            (s, a),
            n,
            date,
            Game((s, a), n, date, w, tuple(players), tuple(roles), tuple(origins)) if players else None,
        )
        for s, a, n, date, w, players, roles, origins in rows
    ]


def store_games(db, rows, reset):
    if reset:
        db.execute("DELETE FROM ach_facts")
    with db.cursor().copy(
        "COPY ach_facts(season,archived,number,played,winner,ids,roles,provenance) FROM STDIN"
    ) as copy:
        for season, n, date, g in rows:
            copy.write_row(
                (
                    *season,
                    n,
                    date,
                    g.winner if g else None,
                    list(g.ids) if g else None,
                    list(g.roles) if g else None,
                    list(g.provenance) if g else None,
                )
            )


def retained(rows, previous, live):
    """Source corrections may withdraw credit. Only approved backfill adds older evidence."""

    def signature(g):
        return g.number, g.played, g.winner, g.ids, g.roles

    allowed = {(g.season, signature(g)) for _, _, _, g in previous if g}
    result = []
    for season, number, date, game in rows:
        if game and (season, signature(game)) not in allowed:
            moved = season != CURRENT and (CURRENT, signature(game)) in allowed
            if not moved and not ((season, number) in live and game.provenance == ("native",) * 10):
                game = None
        result.append((season, number, date, game))
    return result


def registered(db):
    return {
        r[0]
        for r in db.execute("""SELECT discord_id FROM players
        WHERE discord_id>0 AND discord_id NOT BETWEEN 900001 AND 900010""")
    }


def apply(db, old, projected, batch, actor=None, participants=(), first=False):
    """One transaction replaces the projection, records diffs and queues delivery."""
    now = datetime.now(timezone.utc).isoformat()
    writes, logs, notices = [], [], []
    winners = defaultdict(list)
    for uid in sorted(set(old) | set(projected)):
        live = uid in participants
        before, equipped, threshold, _ = old.get(uid, ({}, None, 0, False))
        data = projected.get(uid, {})
        previous, earned = before.get("unlocked", {}), data.get("unlocked", {})
        if not previous and not earned and not data:
            continue
        new = sorted(set(earned) - set(previous))
        lost = sorted(set(previous) - set(earned))
        data["awarded"] = {key: before.get("awarded", {}).get(key, [now, not live]) for key in earned}
        if equipped not in ownership(data):
            equipped = None
        if data == before:
            continue
        writes.append((uid, Jsonb(data), equipped))
        prior = {tuple(row) for row in before.get("sources", [])}
        current = {tuple(row) for row in data.get("sources", [])}
        diff = dict(
            added=new,
            lost=lost,
            instances={
                k: [previous.get(k), earned.get(k)]
                for k in set(previous) | set(earned)
                if previous.get(k) != earned.get(k)
            },
            sources=sorted(current - prior),
            removed=sorted(prior - current),
        )
        logs.append((actor, uid, "live" if live else "reconcile", VERSION, batch, Jsonb(diff)))
        for key in new:
            winners[key].append(uid)
        for key in lost:
            if key in CATALOG and CATALOG[key].rarity >= 4:
                db.execute(
                    "UPDATE ach_firsts SET historical=true WHERE award=%s AND %s=ANY(owners)", (key, uid)
                )
        renewed = [
            k
            for k in earned.keys() & previous.keys()
            if "current" in earned[k] and "current" not in previous[k]
        ]
        notify = [k for k in new + sorted(renewed) if CATALOG[k].rarity >= threshold]
        if live and notify:
            notices.append((uid, notify, None, batch))
    with db.cursor() as cur:
        cur.executemany(
            """INSERT INTO ach_profiles(uid,collection,equipped) VALUES(%s,%s,%s)
            ON CONFLICT(uid) DO UPDATE SET collection=excluded.collection,equipped=excluded.equipped""",
            writes,
        )
        cur.executemany(
            """INSERT INTO ach_events(actor,uid,action,version,batch,detail)
            VALUES(%s,%s,%s,%s,%s,%s)""",
            logs,
        )
        channel = db.execute("SELECT channel FROM ach_config").fetchone()[0]
        for key, owners in winners.items():
            a = CATALOG[key]
            if a.secret or a.rarity < 4:
                continue
            inserted = db.execute(
                """INSERT INTO ach_firsts VALUES (%s,%s,%s,%s)
                    ON CONFLICT DO NOTHING RETURNING award""",
                (key, owners, batch, not first),
            ).fetchone()
            if inserted and first and channel:
                notices.append((None, [key], channel, batch))
        cur.executemany("INSERT INTO ach_outbox(uid,awards,channel,batch) VALUES (%s,%s,%s,%s)", notices)
    return len(writes)


def process(actor=None, authorize=None):
    """Consume committed jobs only. Ordinary matches replay only the affected players."""
    with database.connect() as db:
        transaction(db)
        jobs = db.execute("SELECT seq,live,stamp FROM ach_jobs ORDER BY seq").fetchall()
        if not jobs:
            if actor is not None:
                raise Changed("No queued changes remain.")
            return 0
        numbers = {n for _, n, _ in jobs if n}
        baseline, version = db.execute("SELECT baseline,version FROM ach_config").fetchone()
        if version not in (0, VERSION):
            raise Changed("Catalog changed. Preview an administrator backfill.")
        live = len(numbers) == len(jobs)
        first_candidate = False
        if live:
            rows = sources(db, numbers)
            live = len(rows) == len(numbers) and all(g and g.provenance == ("native",) * 10 for *_, g in rows)
        if live:
            if baseline and len(rows) == 1:
                date = rows[0][2]
                try:
                    datetime.strptime(date, "%Y-%m-%d %H:%M")
                except (TypeError, ValueError):
                    pass
                else:
                    first_candidate = not db.execute(
                        """SELECT EXISTS(SELECT 1 FROM ach_facts
                        WHERE ids IS NULL OR played IS NULL OR played>%s OR (played=%s AND archived<>''))""",
                        (date, date),
                    ).fetchone()[0]
            players = {p for *_, game in rows for p in game.ids}
            store_games(db, rows, False)
            rows = facts(db, players)
            participants = players
            users = registered(db) & players
            old = profiles(db, users)
        else:
            # A result can roll into an archive before the next worker tick.
            # Never bind a reused local number without an exact source match.
            pending = {stamp for _, _, stamp in jobs if stamp}
            candidates = defaultdict(list)
            if pending:
                for season, archive, n, stamp in db.execute(
                    f"""WITH saved AS ({SAVED})
                        SELECT season,archived,number,md5(jsonb_build_array(number,date_played,winner,
                            blue_team,red_team,relationship_ids,relationship_roles,relationship_mode)::text)
                        FROM saved WHERE number=ANY(%s::int[])""",
                    (list(numbers),),
                ):
                    if stamp in pending:
                        candidates[stamp].append(((season, archive), n))
            captured = {matches[0] for matches in candidates.values() if len(matches) == 1}
            rows = retained(sources(db), facts(db), captured)
            participants = {uid for season, n, _, g in rows if g and (season, n) in captured for uid in g.ids}
            store_games(db, rows, True)
            users = registered(db)
            old = profiles(db, users)
        projected = project(rows, users, baseline)
        batch = f"event-{jobs[-1][0]}"
        count = apply(db, old, projected, batch, participants=participants, first=first_candidate)
        db.execute("DELETE FROM ach_jobs WHERE seq=ANY(%s)", ([j[0] for j in jobs],))
        db.execute("UPDATE ach_config SET healthy_at=now(),error=NULL,version=%s", (VERSION,))
        if actor is not None:
            audit_event(db, actor, None, "retry", {"jobs": len(jobs), "profiles": count}, batch)
            if not authorize():
                raise Changed("Access changed. Retry canceled.")
        return count
