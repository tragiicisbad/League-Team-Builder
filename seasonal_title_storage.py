"""Season snapshots and corrections. No result, rating or identity writes."""

from collections import defaultdict
from hashlib import sha256
import json
from uuid import uuid4
from psycopg.types.json import Jsonb
import database
from historical_identity_recovery import resolve
from player_relationships import SAVED, tournament_evidence, CURRENT
from seasonal_titles import calculate, VERSION, TITLES


class Changed(ValueError):
    pass


def setup(c):
    c.execute("""
    DO $$ DECLARE item record;
    BEGIN
      FOR item IN SELECT t.tgname, c.relname FROM pg_trigger t
        JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_proc f ON f.oid=t.tgfoid
        WHERE c.relnamespace=current_schema()::regnamespace AND f.pronamespace=c.relnamespace
        AND f.proname='enqueue_achievement' AND NOT t.tgisinternal
        AND c.relname IN ('matches','season_match_history','history_links','riot_games')
        AND t.tgname IN ('achievement_live','achievement_change','achievement_insert','achievement_update','achievement_delete')
      LOOP EXECUTE format('DROP TRIGGER %I ON %I',item.tgname,item.relname); END LOOP;
    END $$;
    CREATE TABLE IF NOT EXISTS title_seasons (
        id uuid PRIMARY KEY, name text NOT NULL, archived text NOT NULL,
        finalized timestamptz, summary jsonb NOT NULL DEFAULT '{}',
        channel bigint, message bigint, UNIQUE(name,archived),
        CHECK ((archived='')=(finalized IS NULL)));
    CREATE UNIQUE INDEX IF NOT EXISTS title_current ON title_seasons ((true)) WHERE finalized IS NULL;
    CREATE TABLE IF NOT EXISTS seasonal_awards (
        season uuid REFERENCES title_seasons, category text, holder bigint,
        evidence jsonb NOT NULL, PRIMARY KEY(season,category));
    CREATE INDEX IF NOT EXISTS title_holder ON seasonal_awards(holder,season);
    CREATE TABLE IF NOT EXISTS title_events (
        seq bigserial PRIMARY KEY, season uuid REFERENCES title_seasons,
        happened timestamptz NOT NULL DEFAULT now(), actor bigint NOT NULL,
        action text NOT NULL, detail jsonb NOT NULL);
    CREATE TABLE IF NOT EXISTS season_standings_posts (channel_id BIGINT PRIMARY KEY, message_id BIGINT NOT NULL);
    """)
    c.execute(
        "INSERT INTO title_seasons(id,name,archived) VALUES (%s,%s,'') ON CONFLICT DO NOTHING",
        (uuid4(), CURRENT[0]),
    )


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def sources(db, live):
    condition = ""
    evidence = tournament_evidence(db, None, live_only=live)
    if live:
        condition = "WHERE archived='' OR number=ANY(%s::integer[])"
    data = defaultdict(list)
    rows = db.execute(
        f"""WITH saved AS NOT MATERIALIZED ({SAVED})
        SELECT number,date_played,winner,season,archived,relationship_ids,relationship_roles,
        relationship_mode,blue_team,red_team,source_key,l.fingerprint,l.identities,l.provenance
        FROM saved LEFT JOIN history_links l USING(source_key) {condition}
        ORDER BY season,archived,number,source_key""",
        (list(evidence),) if live else None,
    )
    for raw, _, game, _, status in resolve(rows, evidence):
        data[raw[3:5]].append((raw, game, status))
    return data


def catalog(db):
    return [
        dict(summary, id=str(sid), name=name, archived=archived, awards=awards or {})
        for sid, name, archived, summary, awards in db.execute("""SELECT id,name,archived,summary,
        (SELECT jsonb_object_agg(category,evidence) FROM seasonal_awards WHERE season=id)
        FROM title_seasons ORDER BY archived DESC,id""")
    ]


def persist(db, board):
    summary = {k: v for k, v in board.items() if k not in ("awards", "id", "name", "archived")}
    db.execute("UPDATE title_seasons SET summary=%s WHERE id=%s", (Jsonb(summary), board["id"]))
    db.cursor().executemany(
        """INSERT INTO seasonal_awards VALUES (%s,%s,%s,%s)
        ON CONFLICT(season,category) DO UPDATE SET holder=excluded.holder,evidence=excluded.evidence""",
        [(board["id"], k, v["uid"], Jsonb(v)) for k, v in board["awards"].items()],
    )


def fingerprint(rows, records):
    # Live IDs change sign and archive keys change at rollover.
    return digest(
        [rows, [(r[:3], r[5:10], r[11:], g.ids if g else None, status) for r, g, status in records]]
    )


def current(db, gid, members, *, save=False):
    if save:
        db.execute("SELECT id FROM title_seasons WHERE finalized IS NULL FOR UPDATE")
    boards = catalog(db)
    old = boards.pop()
    rows = db.execute(
        f"""SELECT discord_id,rating,wins,losses,season_rating_change FROM players p
        WHERE discord_id=ANY(%s::bigint[]) AND discord_id NOT BETWEEN 900001 AND 900010
        AND {database.DISCORD_LEADERBOARD_PLAYER}
        AND NOT EXISTS (SELECT 1 FROM pcl_return_reviews r WHERE r.guild_id=%s
        AND r.discord_id=p.discord_id AND r.current_cycle AND r.status<>'approved') ORDER BY discord_id""",
        (list(members), gid, gid),
    ).fetchall()
    # PostgreSQL MVCC versions cover updates, rollback/deletion and approved identity changes.
    # Only inspect archived numbers that could compete for a live tournament snapshot.
    versions = db.execute("""SELECT m.id,m.xmin::text,l.xmin::text FROM matches m
        LEFT JOIN history_links l ON l.live_id=m.id ORDER BY m.id""").fetchall()
    snapshots = []
    if db.execute("SELECT to_regclass('riot_games')").fetchone()[0]:
        snapshots = db.execute("""SELECT r.local_match_id,r.xmin::text,h.id,h.xmin::text
            FROM riot_games r JOIN matches m ON m.id=r.local_match_id
            LEFT JOIN season_match_history h ON h.original_match_id=m.id
            WHERE r.status='completed' ORDER BY 1,2,3""").fetchall()
    revision = digest([rows, versions, snapshots])
    if save and old.get("revision") == revision and old.get("version") == VERSION:
        old.pop("revision")
        return [old, *boards]
    records = sources(db, True)[CURRENT]
    board = dict(
        id=old["id"],
        name=CURRENT[0],
        archived="",
        source=fingerprint(rows, records),
        **calculate(rows, records, old["awards"]),
    )
    if save:
        persist(db, dict(board, revision=revision))
    return [board, *boards]


def read(gid, members, save=True):
    from psycopg.errors import SerializationFailure

    for attempt in range(3):
        try:
            with database.connect() as db:
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ" + ("" if save else " READ ONLY"))
                return current(db, gid, members, save=save)
        except SerializationFailure:
            if attempt == 2:
                raise


def exclusive(db):
    db.execute("SELECT pg_advisory_xact_lock(737015204303)")
    db.execute("""LOCK TABLE title_seasons,players,matches,season_player_history,season_match_history,
        history_links,pcl_membership,pcl_return_reviews IN SHARE ROW EXCLUSIVE MODE""")
    if db.execute("SELECT to_regclass('riot_games')").fetchone()[0]:
        db.execute("LOCK TABLE riot_games IN SHARE MODE")


def archive(db, board, actor, action, old=None):
    sid = board["id"]
    if action == "backfill":
        db.execute(
            "INSERT INTO title_seasons(id,name,archived,finalized) VALUES (%s,%s,%s,now())",
            (sid, board["name"], board["archived"]),
        )
    elif action == "finalize":
        updated = db.execute(
            "UPDATE title_seasons SET name=%s,archived=%s,finalized=now() WHERE id=%s AND finalized IS NULL RETURNING id",
            (board["name"], board["archived"], sid),
        )
        if not updated.fetchone():
            raise Changed()
        db.execute("INSERT INTO title_seasons(id,name,archived) VALUES (%s,%s,'')", (uuid4(), CURRENT[0]))
    persist(db, board)
    db.execute(
        "INSERT INTO title_events(season,actor,action,detail) VALUES (%s,%s,%s,%s)",
        (sid, actor, action, Jsonb(dict(before=old, after=board))),
    )


def rollover_token(name, board):
    # Persisting the same winner during the preview can change only its tie explanation.
    return digest(
        [
            name,
            board["id"],
            board["source"],
            board["version"],
            {k: a["uid"] for k, a in board["awards"].items()},
        ]
    )


def finalize(db, name, stamp, gid, members, token, actor):
    exclusive(db)
    board = current(db, gid, members)[0]
    if not name.strip() or not board["games"] or rollover_token(name, board) != token:
        raise Changed("Empty season or stale preview")
    if db.execute(
        """SELECT 1 FROM season_player_history WHERE season_name=%s AND archived_at=%s
        UNION ALL SELECT 1 FROM season_match_history WHERE season_name=%s AND archived_at=%s""",
        (name, stamp, name, stamp),
    ).fetchone():
        raise Changed("Archive collision")
    archive(db, dict(board, name=name, archived=stamp), actor, "finalize")


def proposals(db, audit=False):
    records = sources(db, False)
    rows = defaultdict(list)
    for name, stamp, *r in db.execute("""SELECT season_name,archived_at,discord_id,rating,wins,losses,
        season_rating_change FROM season_player_history WHERE discord_id NOT BETWEEN 900001 AND 900010
        ORDER BY season_name,archived_at,discord_id"""):
        rows[name, stamp].append(r)
    existing = {(b["name"], b["archived"]): b for b in catalog(db) if b["archived"]}
    result = []
    for key in sorted(set(rows) | set(records) | set(existing), key=lambda k: (k[1], k[0]), reverse=True):
        name, stamp = key
        if not stamp:
            continue
        prior = existing.get(key)
        subset = rows[key]
        if prior:
            scope = set(prior["eligible"])
            subset = [r for r in subset if r[0] in scope]
        data = calculate(subset, records[key], prior and prior["awards"], historical=True)
        if prior and set(data["eligible"]) != scope:
            data["issues"]["missing registration snapshot"] = 1
            data["unavailable"] = sorted(TITLES)
            data["awards"] = {k: {"uid": None, "text": "Historical data unavailable"} for k in TITLES}
        proposal = dict(data, name=name, archived=stamp, source=fingerprint(subset, records[key]))
        if prior and (prior["source"] == proposal["source"] or (data["unavailable"] and not audit)):
            continue
        result.append((proposal, prior))
    return result


def preview(audit=False):
    with database.connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        return proposals(db, audit)


def apply(token, actor, key):
    with database.connect() as db:
        exclusive(db)
        plan = [pair for pair in proposals(db) if (pair[0]["name"], pair[0]["archived"]) == key]
        if not plan or digest(plan) != token:
            raise Changed("Refresh preview")
        for board, prior in plan:
            board["id"] = prior["id"] if prior else str(uuid4())
            archive(db, board, actor, "correction" if prior else "backfill", prior)
        return len(plan)


def reserve(board, channel, actor):
    with database.connect() as db:
        sid = board["id"]
        dest, message = db.execute(
            "SELECT channel,message FROM title_seasons WHERE id=%s AND finalized IS NOT NULL FOR UPDATE",
            (sid,),
        ).fetchone()
        saved = next(b for b in catalog(db) if b["id"] == sid)
        if digest(board) != digest(saved) or (dest and (dest != channel or not message)):
            raise Changed("Stale or reserved ceremony")
        db.execute("UPDATE title_seasons SET channel=%s WHERE id=%s", (channel, sid))
        db.execute(
            "INSERT INTO title_events(season,actor,action,detail) VALUES (%s,%s,'publish',%s)",
            (sid, actor, Jsonb(dict(channel=channel, previous=message, version=digest(board)))),
        )
        return message


def delivered(sid, message):
    with database.connect() as db:
        db.execute(
            "UPDATE title_seasons SET message=%s WHERE id=%s AND channel IS NOT NULL AND message IS NULL",
            (message, sid),
        )


def health():
    with database.connect() as db:
        return db.execute("""SELECT count(*),count(*) FILTER(WHERE channel IS NOT NULL AND message IS NULL),
            (SELECT count(*) FROM title_events) FROM title_seasons WHERE finalized IS NOT NULL""").fetchone()
