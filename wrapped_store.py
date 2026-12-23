"""Official season data and forward-only rating observations. No live Discord calls."""
from dataclasses import dataclass
from uuid import uuid5, NAMESPACE_URL

import database
from player_relationships import MODES

MIN_GAMES = 5
SCORES = "ARRAY[rating,top_rating,jungle_rating,mid_rating,adc_rating,support_rating]"


def setup(c):
    c.execute("""
        CREATE TABLE IF NOT EXISTS wrapped_cycles(season uuid PRIMARY KEY REFERENCES title_seasons,
            started timestamptz NOT NULL DEFAULT now());
        CREATE TABLE IF NOT EXISTS wrapped_observations(
            seq bigserial PRIMARY KEY, season uuid NOT NULL REFERENCES wrapped_cycles,
            player bigint NOT NULL, recorded timestamptz NOT NULL DEFAULT clock_timestamp(),
            kind text NOT NULL CHECK(kind IN ('start','adjustment','game')),
            scores int[] NOT NULL, previous int[], match_id int, lane text, won boolean, earned int,
            UNIQUE(season,player,match_id));
        CREATE INDEX IF NOT EXISTS wrapped_timeline ON wrapped_observations(season,player,seq);
        CREATE UNIQUE INDEX IF NOT EXISTS wrapped_start ON wrapped_observations(season,player) WHERE kind='start';
        CREATE TABLE IF NOT EXISTS wrapped_places(
            season uuid REFERENCES title_seasons, player bigint, competitors int, overall int,
            played int, victories int, rate int, PRIMARY KEY(season,player));
        CREATE TABLE IF NOT EXISTS wrapped_destination(guild bigint PRIMARY KEY, channel bigint NOT NULL);
        CREATE TABLE IF NOT EXISTS wrapped_release(
            guild bigint, season uuid, channel bigint NOT NULL, message bigint,
            active boolean NOT NULL DEFAULT false, revision bigint NOT NULL DEFAULT 0,
            actor bigint NOT NULL, updated timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(guild,season), UNIQUE(guild,message));
        CREATE OR REPLACE FUNCTION pcl_wrapped_observe() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE sid uuid; scores_now int[];
        BEGIN
          IF current_setting('pcl.wrapped_result',true)='yes' THEN RETURN NULL; END IF;
          SELECT id INTO sid FROM title_seasons JOIN wrapped_cycles ON id=season WHERE finalized IS NULL;
          IF sid IS NULL THEN RETURN NULL; END IF;
          scores_now := ARRAY[NEW.rating,NEW.top_rating,NEW.jungle_rating,NEW.mid_rating,NEW.adc_rating,NEW.support_rating];
          IF TG_OP='INSERT' THEN
            INSERT INTO wrapped_observations(season,player,kind,scores)
                VALUES(sid,NEW.discord_id,'start',scores_now) ON CONFLICT DO NOTHING;
          ELSIF scores_now IS DISTINCT FROM ARRAY[OLD.rating,OLD.top_rating,OLD.jungle_rating,OLD.mid_rating,OLD.adc_rating,OLD.support_rating] THEN
            -- Registration computes overall from selected lanes after INSERT.
            -- Keep the committed starting value, not an intermediate base value.
            UPDATE wrapped_observations SET scores=scores_now
             WHERE season=sid AND player=NEW.discord_id AND kind='start'
               AND xmin=pg_current_xact_id()::xid;
            IF NOT FOUND THEN
              INSERT INTO wrapped_observations(season,player,kind,scores)
                  VALUES(sid,NEW.discord_id,'adjustment',scores_now);
            END IF;
          END IF;
          RETURN NULL;
        END $$;
        CREATE OR REPLACE TRIGGER wrapped_changes AFTER INSERT OR UPDATE OF
           rating,top_rating,jungle_rating,mid_rating,adc_rating,support_rating ON players
           FOR EACH ROW EXECUTE FUNCTION pcl_wrapped_observe();
    """)


def places(db, name, stamp, gid, members):
    # Called after title finalization, before any player reset, under the rollover lock.
    db.execute(f"""INSERT INTO wrapped_places
        SELECT t.id,p.discord_id,count(*) OVER(),rank() OVER(ORDER BY rating DESC),
            rank() OVER(ORDER BY wins+losses DESC),rank() OVER(ORDER BY wins DESC),
            rank() OVER(ORDER BY wins::float/(wins+losses) DESC,wins+losses DESC,rating DESC)
        FROM players p CROSS JOIN title_seasons t
        WHERE t.name=%s AND t.archived=%s AND t.finalized IS NOT NULL AND {database.SEASONAL_PLAYER}
          AND wins>=0 AND losses>=0 AND wins+losses>=%s AND rating IS NOT NULL""",
        (name, stamp, gid, gid, list(members), MIN_GAMES))


def begin(db):
    sid = db.execute("""INSERT INTO wrapped_cycles(season)
        SELECT id FROM title_seasons WHERE finalized IS NULL RETURNING season""").fetchone()[0]
    db.execute(f"""INSERT INTO wrapped_observations(season,player,kind,scores)
        SELECT %s,discord_id,'start',{SCORES} FROM players""", (sid,))


def before_result(db, roster):
    sid = db.execute("""SELECT id FROM title_seasons JOIN wrapped_cycles ON season=id
                        WHERE finalized IS NULL""").fetchone()
    if not sid:
        return
    db.execute("SET LOCAL pcl.wrapped_result='yes'")
    rows = db.execute(f"""SELECT discord_id,{SCORES},season_rating_change FROM players
        WHERE discord_id=ANY(%s::bigint[]) ORDER BY discord_id FOR UPDATE""",
        ([p["discord_id"] for p in roster],)).fetchall()
    return sid[0], rows


def after_result(db, capture, match_id):
    if not capture:
        return
    sid, rows = capture
    db.execute("SET LOCAL pcl.wrapped_result='no'")
    winner, ids, lanes, mode = db.execute("""SELECT winner,relationship_ids,relationship_roles,
        relationship_mode FROM matches WHERE id=%s""", (match_id,)).fetchone()
    if mode not in MODES or not ids or len(set(ids)) != 10 or len(rows) != 10 or not lanes or len(lanes) != 10:
        return
    db.cursor().executemany(f"""INSERT INTO wrapped_observations
        (season,player,recorded,kind,scores,previous,match_id,lane,won,earned)
        SELECT %s,discord_id,transaction_timestamp(),'game',{SCORES},%s,%s,%s,%s,season_rating_change-%s
        FROM players WHERE discord_id=%s ON CONFLICT DO NOTHING""",
        [(sid, scores, match_id, lanes[ids.index(uid)], (ids.index(uid)<5) == (winner=="blue"), prior, uid)
         for uid, scores, prior in rows if uid in ids])


def rollback(db, match_id):
    db.execute("SET LOCAL pcl.wrapped_result='yes'")
    db.execute("""DELETE FROM wrapped_observations WHERE match_id=%s
        AND season=(SELECT id FROM title_seasons WHERE finalized IS NULL)""", (match_id,))


@dataclass(frozen=True)
class Season:
    sid: str
    name: str
    stamp: str
    eligible: int
    observed: int
    placed: int
    active: bool
    revision: int
    channel: int | None
    message: int | None
    complete: bool

    @property
    def label(self):
        return f"{self.name[:60]} · {self.stamp[:16]}"


def seasons(db, gid):
    # Older, unambiguous immutable archives may predate the title system.
    rows = db.execute("""WITH archived AS (
        SELECT season_name,archived_at,count(*) FILTER (WHERE wins>=0 AND losses>=0 AND wins+losses>=5
            AND discord_id NOT BETWEEN 900001 AND 900010) AS eligible
        FROM season_player_history GROUP BY season_name,archived_at
        HAVING count(*)=count(DISTINCT discord_id))
        SELECT t.id,a.season_name,a.archived_at,a.eligible,
            (SELECT count(DISTINCT player) FROM wrapped_observations WHERE season=t.id AND kind='game'),
            (SELECT count(*) FROM wrapped_places WHERE season=t.id),t.streaks_complete
        FROM archived a LEFT JOIN title_seasons t ON t.name=a.season_name AND t.archived=a.archived_at
        WHERE a.archived_at<>'' AND (t.id IS NULL OR t.finalized IS NOT NULL)
        ORDER BY a.archived_at DESC,a.season_name""").fetchall()
    releases = {str(s): values for s, *values in db.execute("""SELECT season,active,revision,channel,message
                FROM wrapped_release WHERE guild=%s""", (gid,))}
    result = []
    for sid, name, stamp, count, observed, placed, complete in rows:
        key = str(sid or uuid5(NAMESPACE_URL, f"pcl/archive/{len(name)}/{name}/{stamp}"))
        result.append(Season(key, name, stamp, count, observed, placed,
                             *releases.get(key, (False, 0, None, None)), bool(complete)))
    return result


def readiness():
    with database.connect() as db:
        row = db.execute("""SELECT c.season IS NOT NULL,
            (SELECT count(*) FROM wrapped_observations o WHERE o.season=t.id AND kind='start')
            FROM title_seasons t LEFT JOIN wrapped_cycles c ON c.season=t.id WHERE t.finalized IS NULL""").fetchone()
        if not row:
            raise Unavailable()
        return (f"Current season tracking active · {row[1]} starting records" if row[0]
                else "Rating observations begin at the next rollover.")


def list_seasons(gid, public=True):
    with database.connect() as db:
        return [s for s in seasons(db, gid) if s.active or not public]


class Unavailable(Exception):
    pass


def check(db, gid, season):
    if not db.execute("""SELECT 1 FROM wrapped_release WHERE guild=%s AND season=%s
            AND active AND revision=%s""", (gid, season.sid, season.revision)).fetchone():
        raise Unavailable()


def live(gid, season):
    with database.connect() as db:
        check(db, gid, season)


def load(gid, season, uid):
    from wrapped_story import recap
    from historical_identity_recovery import resolve
    from seasonal_titles import TITLES
    with database.connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        check(db, gid, season)
        key = (season.name, season.stamp)
        rows = db.execute(f"""SELECT wins,losses,{SCORES},season_rating_change,primary_role,secondary_role,
            avoided_role,season_best_win_streak,season_best_loss_streak FROM season_player_history
            WHERE season_name=%s AND archived_at=%s AND discord_id=%s""", (*key, uid)).fetchall()
        if not rows:
            return 0
        if len(rows) != 1 or any(v is None or v < 0 for v in rows[0][:2]):
            raise Unavailable()
        count = sum(rows[0][:2])
        if count < MIN_GAMES:
            return count
        places_row = db.execute("""SELECT competitors,overall,played,victories,rate FROM wrapped_places
            WHERE season=%s AND player=%s""", (season.sid, uid)).fetchone()
        awards = [TITLES[k][0] for k, in db.execute("""SELECT category FROM seasonal_awards
            WHERE season=%s AND holder=%s ORDER BY category""", (season.sid, uid)) if k in TITLES]
        timeline = db.execute("""SELECT kind,scores,previous,earned,recorded,won,lane FROM wrapped_observations
            WHERE season=%s AND player=%s ORDER BY seq""", (season.sid, uid)).fetchall()
        # Reuse validated native identities and already approved, fingerprinted
        # mappings. No candidate inference, tournament matching or recovery writes.
        rows_saved = db.execute("""SELECT original_match_id,date_played,lower(winner),
            season_name,archived_at,relationship_ids,relationship_roles,relationship_mode,
            blue_team,red_team,-h.id,l.fingerprint,l.identities,l.provenance
            FROM season_match_history h LEFT JOIN history_links l ON h.id=l.archive_id
            WHERE season_name=%s AND archived_at=%s""", key)
        games = [g for _, _, g, _, _ in resolve(rows_saved, {}) if g and uid in g.ids]
        names = dict(db.execute(f"""SELECT h.discord_id,h.name FROM season_player_history h
             JOIN players p ON p.discord_id=h.discord_id WHERE season_name=%s AND archived_at=%s
             AND {database.DISCORD_LEADERBOARD_PLAYER}""", (*key, gid)))
        import voice_time
        story = recap(uid, season, rows[0], places_row, awards, timeline, games, names)
        if voice := voice_time.personal(db, gid, season.sid, uid):
            story["voice"] = voice
        import travo_store
        count = travo_store.personal(db, gid, season.sid, uid)
        if count is not None:
            story["vote_mutes"] = count
        return story
