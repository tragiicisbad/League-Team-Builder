"""Observed Monday positions for the private, current-season Overall board."""
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from database import SEASONAL_PLAYER, connect

ET = ZoneInfo("America/New_York")
WINDOW = timedelta(minutes=5)


@dataclass(frozen=True)
class Movement:
    uid: int
    name: str
    rank: int
    rating: int
    games: int
    prior_rank: int | None = None
    prior_rating: int | None = None

    @property
    def places(self):
        return None if self.prior_rank is None else self.prior_rank - self.rank

    @property
    def points(self):
        return None if self.prior_rating is None else self.rating - self.prior_rating


@dataclass(frozen=True)
class Report:
    as_of: datetime
    captured: datetime | None
    rows: tuple[Movement, ...]


def week_start(now):
    if now.utcoffset() is None:
        raise ValueError("Expected a timezone-aware observation")
    today = now.astimezone(ET).date()
    return datetime.combine(today - timedelta(days=today.weekday()), time.min, ET)


def due(now=None):
    now = now or datetime.now(timezone.utc)
    return now < week_start(now) + WINDOW


def _context(conn):
    # The first query pins both the observation time and season to the same
    # database snapshot as the player rows, including during rollover.
    return conn.execute("""
        SELECT statement_timestamp(), (SELECT id FROM title_seasons WHERE finalized IS NULL),
               to_regclass('pcl_weekly_standings') IS NOT NULL
               AND to_regclass('pcl_weekly_players') IS NOT NULL
    """).fetchone()


def _setup(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS pcl_weekly_standings (
            guild_id bigint NOT NULL, season uuid NOT NULL, week date NOT NULL,
            captured timestamptz NOT NULL, expected integer NOT NULL CHECK (expected >= 0),
            PRIMARY KEY (guild_id, season, week))
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS pcl_weekly_players (
            guild_id bigint NOT NULL, season uuid NOT NULL, week date NOT NULL,
            ordinal integer NOT NULL, discord_id bigint REFERENCES players(discord_id) ON DELETE CASCADE,
            rating integer, games integer,
            PRIMARY KEY (guild_id, season, week, ordinal),
            UNIQUE (discord_id, guild_id, season, week),
            FOREIGN KEY (guild_id, season, week)
                REFERENCES pcl_weekly_standings(guild_id, season, week) ON DELETE CASCADE,
            CHECK ((ordinal=0 AND discord_id IS NULL AND rating IS NULL AND games IS NULL)
                OR (ordinal>0 AND discord_id IS NOT NULL AND rating IS NOT NULL
                    AND games IS NOT NULL AND games>0)))
    """)


def _players(conn, scope, minimum, *, names=False):
    name = ", p.name" if names else ""
    return conn.execute(f"""
        SELECT p.discord_id, p.rating, p.wins + p.losses AS games{name}
        FROM players p WHERE {SEASONAL_PLAYER} AND p.rating IS NOT NULL
          AND p.wins + p.losses >= %s
        ORDER BY p.rating DESC, games DESC, p.discord_id
    """, (*scope, minimum)).fetchall()


def capture_if_due(conn, scope, now=None, *, still_current=None):
    """Use the publisher's locked autocommit connection. Never backfill a missed week."""
    now = now or datetime.now(timezone.utc)
    if not due(now):
        return False
    start = week_start(now)
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        conn.execute("SET LOCAL lock_timeout = '2s'")
        observed, season, exists = _context(conn)
        if season is None or not start <= observed < start + WINDOW:
            return False
        key = (scope[0], season, start.date())
        if not exists:
            _setup(conn)
        elif conn.execute("""SELECT 1 FROM pcl_weekly_standings
                             WHERE guild_id=%s AND season=%s AND week=%s""", key).fetchone():
            return False
        rows = _players(conn, scope, 1)
        inserted = conn.execute("""
            INSERT INTO pcl_weekly_standings (guild_id, season, week, captured, expected)
            VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING 1
        """, (*key, observed, len(rows))).fetchone()
        if not inserted:
            return False
        # An empty board gets a single marker. TRUNCATE players CASCADE also
        # clears that marker, so a reset cannot present everyone as new.
        details = [(*key, rank, *row) for rank, row in enumerate(rows, 1)]
        with conn.cursor() as cursor:
            cursor.executemany("""
                INSERT INTO pcl_weekly_players (guild_id, season, week, ordinal, discord_id, rating, games)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, details or [(*key, 0, None, None, None)])
        conn.execute("DELETE FROM pcl_weekly_standings WHERE guild_id=%s AND week < %s",
                     (scope[0], start.date()))
        if still_current is not None and not still_current():
            raise RuntimeError("Membership changed during weekly capture")
        return True


def _positions(conn, key, start, as_of, minimum):
    header = conn.execute("""
        SELECT captured, expected FROM pcl_weekly_standings
        WHERE guild_id=%s AND season=%s AND week=%s
    """, key).fetchone()
    if not header:
        return None, {}
    captured, expected = header
    if not start <= captured < start + WINDOW or captured > as_of:
        return None, {}
    rows = conn.execute("""
        SELECT ordinal, discord_id, rating, games FROM pcl_weekly_players
        WHERE guild_id=%s AND season=%s AND week=%s ORDER BY ordinal
    """, key).fetchall()
    if expected == 0 and rows == [(0, None, None, None)]:
        return captured, {}
    # Removal from the guild leaves the original ordinal intact. Hard deletion
    # erases the player's row and invalidates the entire comparison.
    if not rows or len(rows) != expected:
        return None, {}
    prior = {}
    for position, (ordinal, uid, rating, games) in enumerate(rows, 1):
        if ordinal != position:
            return None, {}
        if games >= minimum:
            prior[uid] = (len(prior) + 1, rating)
    return captured, prior


def read(scope, minimum):
    """Current members only. Historical positions include everyone eligible at capture."""
    if minimum not in (1, 5, 10, 20, 50):
        raise ValueError("Unsupported game minimum")
    with connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        as_of, season, exists = _context(conn)
        start = week_start(as_of)
        captured, prior = None, {}
        if exists and season is not None:
            key = (scope[0], season, start.date())
            captured, prior = _positions(conn, key, start, as_of, minimum)
        current = _players(conn, scope, minimum, names=True)

    return Report(as_of, captured, tuple(
        Movement(uid, name, rank, rating, games, *prior.get(uid, (None, None)))
        for rank, (uid, rating, games, name) in enumerate(current, 1)
    ))
