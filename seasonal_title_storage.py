"""Official seasonal snapshots. No result, rating or identity writes."""

from datetime import datetime, timezone
from hashlib import sha256
import json
from uuid import uuid4
from psycopg.types.json import Jsonb
import database
from seasonal_titles import calculate, VERSION, Standing

CURRENT = ("Current season", "")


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
    ALTER TABLE title_seasons ADD COLUMN IF NOT EXISTS streaks_complete boolean NOT NULL DEFAULT false;
    ALTER TABLE players ADD COLUMN IF NOT EXISTS season_best_win_streak integer NOT NULL DEFAULT 0,
        ADD COLUMN IF NOT EXISTS season_best_loss_streak integer NOT NULL DEFAULT 0;
    ALTER TABLE season_player_history ADD COLUMN IF NOT EXISTS season_best_win_streak integer,
        ADD COLUMN IF NOT EXISTS season_best_loss_streak integer;
    ALTER TABLE matches ADD COLUMN IF NOT EXISTS result_message_id bigint;
    CREATE UNIQUE INDEX IF NOT EXISTS official_result_once ON matches(result_message_id) WHERE result_message_id IS NOT NULL;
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
        "INSERT INTO title_seasons(id,name,archived,streaks_complete) VALUES (%s,%s,'',NOT EXISTS(SELECT 1 FROM players WHERE wins+losses>0)) ON CONFLICT DO NOTHING",
        (uuid4(), CURRENT[0]),
    )


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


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


def current(db, gid, members, *, save=False, target=None, refresh=False):
    complete, settings = db.execute(
        "SELECT streaks_complete,settings FROM title_seasons WHERE finalized IS NULL" + (" FOR UPDATE" if save else "")
    ).fetchone()
    boards = catalog(db)
    old = boards.pop()
    rows = db.execute(
        f"""SELECT p.discord_id,rating,wins,losses,season_rating_change,
        season_best_win_streak,season_best_loss_streak,streak,
        ({database.SEASONAL_PLAYER}) AS allowed,
        NOT EXISTS(SELECT 1 FROM pcl_membership m WHERE m.guild_id=%s AND m.discord_id=p.discord_id AND NOT m.present),
        EXISTS(SELECT 1 FROM pcl_return_reviews r WHERE r.guild_id=%s AND r.discord_id=p.discord_id AND r.current_cycle AND r.status<>'approved')
        FROM players p ORDER BY discord_id""",
        (gid, gid, list(members), gid, gid),
    ).fetchall()
    players = [Standing(*r[:8]) for r in rows if r[8] and None not in r[1:4] and min(r[2:4]) >= 0]
    incumbents = old["awards"] if old.get("version") == VERSION else {}
    board = dict(
        id=old["id"],
        name=old["name"],
        archived="",
        source=digest([rows, complete]),
        schedule={k: settings[k] for k in ("start","end") if k in settings},
        **calculate(players, incumbents, complete=complete),
    )
    invalid = sum(r[8] for r in rows) - len(players)
    if invalid:
        board["issues"]["invalid counters"] = invalid
    board["registered"] = len(rows)
    board["refreshed"] = old.get("refreshed") if old.get("version") == VERSION else None
    if save:
        if (not refresh and old.get("version") == VERSION and old.get("source") == board["source"]
                and old.get("schedule") == board["schedule"]):
            return [old, *boards]
        board["refreshed"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        persist(db, board)
    if target is not None:
        board["audit"] = (next((r for r in rows if r[0] == target), None), players)
    return [board, *boards]


def read(gid, members, save=True, target=None, *, refresh=False):
    from psycopg.errors import SerializationFailure

    for attempt in range(3):
        try:
            with database.connect() as db:
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ" + ("" if save else " READ ONLY"))
                return current(db, gid, members, save=save, target=target, refresh=refresh)
        except SerializationFailure:
            if attempt == 2:
                raise


def exclusive(db):
    db.execute("SELECT pg_advisory_xact_lock(737015204303)")
    db.execute("""LOCK TABLE title_seasons,players,matches,season_player_history,season_match_history,
        history_links,pcl_membership,pcl_return_reviews IN SHARE ROW EXCLUSIVE MODE""")


def archive(db, board, actor):
    sid = board["id"]
    updated = db.execute(
        "UPDATE title_seasons SET name=%s,archived=%s,finalized=now() WHERE id=%s AND finalized IS NULL RETURNING id",
        (board["name"], board["archived"], sid),
    )
    if not updated.fetchone():
        raise Changed()
    db.execute(
        "INSERT INTO title_seasons(id,name,archived,streaks_complete) VALUES (%s,%s,'',true)",
        (uuid4(), CURRENT[0]),
    )
    persist(db, board)
    db.execute(
        "INSERT INTO title_events(season,actor,action,detail) VALUES (%s,%s,%s,%s)",
        (sid, actor, "finalize", Jsonb(dict(after=board))),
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
    archive(db, dict(board, name=name, archived=stamp), actor)


def reserve(board, channel, actor, *, retry=False):
    with database.connect() as db:
        sid = board["id"]
        dest, message, settings = db.execute(
            "SELECT channel,message,settings FROM title_seasons WHERE id=%s AND finalized IS NOT NULL FOR UPDATE",
            (sid,),
        ).fetchone()
        if settings.get("ceremony") == "auto" and channel != settings["channel"]:
            raise Changed("Use the approved ceremony channel")
        if settings.get("ceremony") == "off":
            raise Changed("Ceremony disabled for this season")
        saved = next(b for b in catalog(db) if b["id"] == sid)
        if digest(board) != digest(saved) or (dest and (dest != channel or (not message and not retry))):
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
