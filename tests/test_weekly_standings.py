"""Exercise the weekly storage queries on an isolated, in-memory fixture."""
from contextlib import nullcontext
from datetime import date, datetime, timedelta, timezone
import json
import sqlite3
import unittest
from unittest.mock import Mock, patch

import interactive_board as board
import weekly_standings as weekly

UTC = timezone.utc
MONDAY = datetime(2026, 3, 9, 4, tzinfo=UTC)


class Calendar(unittest.TestCase):
    def test_local_monday_boundaries_include_both_dst_changes(self):
        for monday, hours in ((MONDAY, 167), (datetime(2026, 11, 2, 5, tzinfo=UTC), 169)):
            with self.subTest(monday=monday):
                before = weekly.week_start(monday - timedelta(microseconds=1))
                after = weekly.week_start(monday)
                self.assertEqual(after.tzinfo, weekly.ET)
                self.assertEqual(after, monday)
                self.assertEqual(after.hour, 0)
                self.assertEqual(before.astimezone(UTC), monday - timedelta(hours=hours))
        with self.assertRaises(ValueError):
            weekly.week_start(datetime(2026, 3, 9))

    def test_no_database_work_outside_window(self):
        conn = Mock()
        for offset in (-1, 300, 86_400):
            self.assertFalse(weekly.capture_if_due(conn, (), MONDAY + timedelta(seconds=offset)))
        self.assertEqual(conn.mock_calls, [])


class LocalConnection:
    """Adapt PostgreSQL parameters, clock and transaction setup for SQLite."""
    def __init__(self):
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.now = MONDAY + timedelta(seconds=83)
        self.sql = []
        self.db.create_function("statement_timestamp", 0, lambda: self.now.isoformat())
        self.db.create_function("to_regclass", 1, lambda table: table if self.exists(table) else None)
        self.db.row_factory = self.decode
        self.db.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE title_seasons(id TEXT PRIMARY KEY, finalized TEXT);
            INSERT INTO title_seasons VALUES ('active', NULL);
            CREATE TABLE players(discord_id INTEGER PRIMARY KEY, name TEXT, rating INT, wins INT, losses INT);
            CREATE TABLE pcl_membership(guild_id INT, discord_id INT, present BOOLEAN);
            CREATE TABLE pcl_return_reviews(guild_id INT, discord_id INT, current_cycle BOOLEAN, status TEXT);
        """)

    def exists(self, table):
        return self.db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone()

    @staticmethod
    def decode(cursor, row):
        return tuple(datetime.fromisoformat(v) if col[0] in ("statement_timestamp()", "captured") else v
                     for col, v in zip(cursor.description, row))

    def transaction(self):
        return self

    def __enter__(self):
        self.db.execute("BEGIN")
        return self

    def __exit__(self, *args):
        self.db.__exit__(*args)
        self.db.execute("PRAGMA query_only = OFF")

    def cursor(self):
        return nullcontext(self)

    def executemany(self, sql, rows):
        for row in rows:
            self.execute(sql, row)

    def execute(self, sql, args=()):
        self.sql.append(sql.strip())
        if sql.startswith("SET "):
            if "READ ONLY" in sql:
                self.db.execute("PRAGMA query_only = ON")
            return
        sql = sql.replace("p.discord_id=ANY(%s::bigint[])",
                          "p.discord_id IN (SELECT value FROM json_each(%s))")
        params = tuple(json.dumps(v) if isinstance(v, list)
                       else v.isoformat() if isinstance(v, date) else v for v in args)
        return self.db.execute(sql.replace("%s", "?"), params)


class Storage(unittest.TestCase):
    def setUp(self):
        self.conn = LocalConnection()
        self.db = self.conn.db
        self.addCleanup(self.db.close)
        self.enterContext(patch.object(weekly, "connect", return_value=self.conn))
        self.scope = (1, 1, [1, 2, 3, 4, 5, 6, 7, 8, 900001])
        self.db.executescript("""
            INSERT INTO players VALUES
              (1, 'One', 1500, 7, 3), (2, 'Two', 1500, 9, 1), (3, 'Three', 1500, 2, 18),
              (4, 'Four', 1900, 4, 0), (5, 'Five', 2200, 25, 25), (6, 'Six', 2300, 6, 0),
              (7, 'Seven', 2400, 0, 0), (8, 'Eight', NULL, 7, 3), (9, 'Not verified', 3000, 6, 4),
              (900001, 'Test', 3100, 9, 0);
            INSERT INTO pcl_membership VALUES (1, 6, false);
            INSERT INTO pcl_return_reviews VALUES (1, 5, true, 'pending'), (1, 3, false, 'pending'),
                (1, 2, true, 'approved');
        """)

    def capture(self):
        return weekly.capture_if_due(self.conn, self.scope, self.conn.now)

    def test_weekly_positions_match_existing_overall_query_at_every_minimum(self):
        self.db.execute("ALTER TABLE players ADD COLUMN public_history BOOLEAN DEFAULT false")
        self.db.execute("ALTER TABLE players ADD COLUMN pcl_profile_key TEXT")
        self.assertTrue(self.capture())
        with patch.object(board, "connect", return_value=self.conn):
            for minimum in board.MINIMUMS:
                with self.subTest(minimum=minimum):
                    ordinary = board._read_rows(self.scope, board.Filters(minimum=minimum))
                    report = weekly.read(self.scope, minimum)
                    self.assertEqual([(r.uid, r.rating, r.games, r.rank, r.prior_rank) for r in report.rows],
                                     [(r.uid, r.rating, r.games, i, i) for i, r in enumerate(ordinary, 1)])

    def test_incomplete_order_invalidates_comparison(self):
        self.assertTrue(self.capture())
        self.db.execute("UPDATE pcl_weekly_players SET ordinal=9 WHERE ordinal=2")
        self.assertIsNone(weekly.read(self.scope, 1).captured)

    def test_gaps_publish_no_false_changes_or_writes(self):
        before = self.db.total_changes
        report = weekly.read(self.scope, 5)
        self.assertEqual(self.conn.sql[0], "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        self.assertEqual(report.as_of, self.conn.now)
        self.assertIsNone(report.captured)
        self.assertEqual([r.uid for r in report.rows], [3, 1, 2])
        self.assertTrue(all(r.points is None and r.places is None for r in report.rows))
        self.assertFalse(self.conn.exists("pcl_weekly_standings"))
        self.assertEqual(self.db.total_changes, before)
        with self.assertRaises(ValueError):
            weekly.read(self.scope, 0)

    def test_capture_is_atomic_minimal_and_immutable_on_retry(self):
        self.assertTrue(self.capture())
        self.assertEqual(self.conn.sql[0], "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        captured = self.conn.now
        self.db.execute("UPDATE players SET rating=1700 WHERE discord_id=2")
        self.conn.now = MONDAY + timedelta(seconds=299, microseconds=999999)
        self.assertFalse(self.capture())
        self.assertEqual(sum("FROM players" in sql for sql in self.conn.sql), 1)
        record, = self.db.execute("SELECT * FROM pcl_weekly_standings")
        self.assertEqual(record, (1, "active", "2026-03-09", captured, 4))
        self.assertEqual(self.db.execute(
            "SELECT discord_id, rating, games FROM pcl_weekly_players ORDER BY ordinal").fetchall(),
            [(4, 1900, 4), (3, 1500, 20), (1, 1500, 10), (2, 1500, 10)])
        self.assertFalse(any("p.name" in sql for sql in self.conn.sql))
        self.assertFalse(any("wrapped" in sql.lower() for sql in self.conn.sql))

    def test_ties_minimums_signed_changes_and_missing_prior(self):
        self.capture()
        self.db.executescript("""
            UPDATE players SET rating=1700, name='Renamed' WHERE discord_id=2;
            UPDATE players SET rating=1400 WHERE discord_id=3;
            UPDATE players SET wins=5 WHERE discord_id=4;
            UPDATE pcl_return_reviews SET status='approved' WHERE discord_id=5;
        """)
        before = self.db.total_changes
        as_of = self.conn.now + timedelta(days=3)
        self.conn.now = as_of
        report = weekly.read(self.scope, 5)
        self.assertEqual(report.as_of, as_of)
        self.assertEqual(report.captured, MONDAY + timedelta(seconds=83))
        self.assertEqual([(r.uid, r.rank, r.prior_rank, r.places, r.points) for r in report.rows], [
            (5, 1, None, None, None), (4, 2, None, None, None), (2, 3, 3, 0, 200),
            (1, 4, 2, -2, 0), (3, 5, 1, -4, -100)])
        self.assertEqual(report.rows[2].name, "Renamed")
        for minimum, expected in ((1, [None, 1, 4, 3, 2]), (10, [None, 3, 2, 1]),
                                  (20, [None, 1]), (50, [None])):
            self.assertEqual([r.prior_rank for r in weekly.read(self.scope, minimum).rows], expected)
        self.assertEqual(self.db.total_changes, before)

    def test_departures_reviews_and_unverified_hide_current_rows_but_preserve_prior_ranks(self):
        self.capture()
        self.db.executescript("""
            UPDATE pcl_return_reviews SET status='pending' WHERE discord_id=2;
            INSERT INTO pcl_membership VALUES (1, 3, false);
        """)
        row, = weekly.read((1, 1, [1, 2, 3]), 1).rows
        self.assertEqual((row.uid, row.rank, row.prior_rank, row.places), (1, 1, 3, 2))

    def test_no_season_guild_or_week_fallback_and_bounded_retention(self):
        self.capture()
        other = (2, 2, [1, 2])
        self.assertIsNone(weekly.read(other, 1).captured)
        weekly.capture_if_due(self.conn, other, self.conn.now)
        self.conn.now += timedelta(days=7)
        self.assertIsNone(weekly.read(self.scope, 1).captured)
        self.assertTrue(self.capture())
        self.assertEqual(self.db.execute(
            "SELECT guild_id, week FROM pcl_weekly_standings ORDER BY guild_id").fetchall(),
            [(1, "2026-03-16"), (2, "2026-03-09")])
        self.assertEqual(self.db.execute(
            "SELECT DISTINCT guild_id, week FROM pcl_weekly_players ORDER BY guild_id").fetchall(),
            [(1, "2026-03-16"), (2, "2026-03-09")])
        self.db.execute("UPDATE title_seasons SET finalized='done'")
        self.assertFalse(self.capture())
        self.db.execute("INSERT INTO title_seasons VALUES ('next', NULL)")
        self.assertIsNone(weekly.read(self.scope, 1).captured)
        self.assertTrue(self.capture())

    def test_empty_baseline_is_distinct_from_missing(self):
        self.assertTrue(weekly.capture_if_due(self.conn, (1, 1, []), self.conn.now))
        report = weekly.read(self.scope, 1)
        self.assertEqual(report.captured, self.conn.now)
        self.assertTrue(report.rows)
        self.assertTrue(all(row.prior_rating is None for row in report.rows))

    def test_future_capture_is_unavailable(self):
        self.capture()
        self.conn.now = MONDAY
        self.assertIsNone(weekly.read(self.scope, 5).captured)

    def test_hard_delete_erases_details_across_guilds_without_shifting_ranks(self):
        self.capture()
        weekly.capture_if_due(self.conn, (2, 2, [3]), self.conn.now)
        self.db.execute("DELETE FROM players WHERE discord_id=3")
        self.assertEqual(self.db.execute(
            "SELECT discord_id FROM pcl_weekly_players ORDER BY ordinal").fetchall(), [(4,), (1,), (2,)])
        self.db.execute("INSERT INTO players VALUES (3, 'Replacement', 1000, 5, 0)")
        self.assertFalse(self.capture())
        report = weekly.read(self.scope, 5)
        self.assertIsNone(report.captured)
        self.assertTrue(all(r.points is None and r.places is None for r in report.rows))

    def test_factory_reset_invalidates_even_an_empty_capture(self):
        self.capture()
        weekly.capture_if_due(self.conn, (2, 2, []), self.conn.now)
        # PostgreSQL TRUNCATE CASCADE empties whole referencing tables.
        # SQLite supports the delete cascade only, so model the table truncation.
        foreign = self.db.execute("PRAGMA foreign_key_list(pcl_weekly_players)").fetchall()
        self.assertTrue(any(f[2:5] == ("players", "discord_id", "discord_id") and f[6] == "CASCADE"
                            for f in foreign))
        self.db.execute("DELETE FROM players")
        self.db.execute("DELETE FROM pcl_weekly_players")
        self.db.execute("INSERT INTO players VALUES (1, 'Fresh', 1100, 6, 0)")
        for guild in (1, 2):
            scope = (guild, guild, [1])
            self.assertFalse(weekly.capture_if_due(self.conn, scope, self.conn.now))
            report = weekly.read(scope, 1)
            self.assertIsNone(report.captured)
            self.assertEqual(report.rows, (weekly.Movement(1, "Fresh", 1, 1100, 6),))

    def test_membership_rechecked_before_commit_rolls_back_capture_and_pruning(self):
        self.capture()
        self.conn.now += timedelta(days=7)

        def changed():
            self.assertTrue(self.db.in_transaction)
            self.assertEqual(self.db.execute(
                "SELECT DISTINCT week FROM pcl_weekly_players").fetchall(), [("2026-03-16",)])
            return False

        with self.assertRaisesRegex(RuntimeError, "Membership changed"):
            weekly.capture_if_due(self.conn, self.scope, self.conn.now, still_current=changed)
        self.assertEqual(self.db.execute(
            "SELECT DISTINCT week FROM pcl_weekly_players").fetchall(), [("2026-03-09",)])
        self.assertIsNone(weekly.read(self.scope, 1).captured)
        valid = Mock(return_value=True)
        self.assertTrue(weekly.capture_if_due(self.conn, self.scope, self.conn.now, still_current=valid))
        self.assertFalse(weekly.capture_if_due(self.conn, self.scope, self.conn.now, still_current=valid))
        valid.assert_called_once_with()

    def test_observation_delayed_beyond_deadline_is_never_backfilled(self):
        self.conn.now = MONDAY + timedelta(minutes=5)
        self.assertFalse(weekly.capture_if_due(self.conn, self.scope, MONDAY))
        self.assertFalse(self.conn.exists("pcl_weekly_standings"))

    def test_failed_cleanup_rolls_back_new_snapshot_and_preserves_previous_week(self):
        self.capture()
        self.conn.now += timedelta(days=7)
        self.db.execute("""CREATE TRIGGER fail BEFORE DELETE ON pcl_weekly_standings
                       BEGIN SELECT RAISE(ABORT, 'cleanup failed'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.capture()
        self.assertEqual(self.db.execute("SELECT week FROM pcl_weekly_standings").fetchall(),
                         [("2026-03-09",)])
        self.assertIsNone(weekly.read(self.scope, 1).captured)
