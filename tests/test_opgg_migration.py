import sqlite3
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

import opgg_migration as migration


class Connection(sqlite3.Connection):
    def execute(self, sql, params=()):
        values = tuple(v.isoformat() if isinstance(v, datetime) else v for v in params)
        return super().execute(sql.replace("%s", "?").replace(" FOR UPDATE", ""), values)


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", factory=Connection)
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE players(discord_id BIGINT PRIMARY KEY, rating INT, wins INT);
            CREATE TABLE approved_opgg_profiles(discord_id BIGINT PRIMARY KEY);
            CREATE TABLE opgg_player_submissions(id INTEGER PRIMARY KEY, guild_id, player_id, status);
            INSERT INTO players VALUES (7, 1530, 25);
            CREATE TABLE pcl_return_reviews (
                cycle TEXT PRIMARY KEY, guild_id BIGINT, discord_id BIGINT,
                current_cycle BOOLEAN DEFAULT TRUE, joined TIMESTAMPTZ,
                previous_verified BOOLEAN, status TEXT, moderation TEXT,
                reviewed_key TEXT, rank_key TEXT, ticket_id BIGINT,
                version INTEGER DEFAULT 0, updated_at TIMESTAMPTZ);
            CREATE UNIQUE INDEX current_review ON pcl_return_reviews(guild_id,discord_id)
                WHERE current_cycle;
        """)
        migration.setup(self.db)
        migration.setup(self.db)
        self.member = SimpleNamespace(id=7, guild=SimpleNamespace(id=42), bot=False,
                                      joined_at=datetime(2026, 1, 2, tzinfo=timezone.utc))

    def seed(self, status):
        self.db.execute("""INSERT INTO pcl_return_reviews
            (cycle,guild_id,discord_id,status,moderation,reviewed_key,rank_key,ticket_id)
            VALUES ('old',42,7,%s,'restricted','evidence','rating',12)""", (status,))

    def test_pending_resubmission_and_approvals_keep_access(self):
        self.db.execute("INSERT INTO opgg_player_submissions VALUES(1,42,7,'rejected')")
        for index, status in enumerate(("pending","linked","approved"), 2):
            self.db.execute("INSERT INTO opgg_player_submissions VALUES(%s,42,7,%s)", (index,status))
            self.assertFalse(migration.enroll(self.db, self.member, True))
        self.db.execute("INSERT INTO opgg_player_submissions VALUES(5,42,7,'rejected')")
        self.db.execute("INSERT INTO approved_opgg_profiles VALUES(7)")
        self.assertFalse(migration.enroll(self.db, self.member, True))
        self.assertFalse(self.db.execute("SELECT * FROM opgg_retired_members").fetchall())
        self.assertFalse(self.db.execute("SELECT * FROM pcl_return_reviews").fetchall())

    def test_rejected_without_current_link_requires_return(self):
        self.db.execute("INSERT INTO opgg_player_submissions VALUES(1,42,7,'rejected')")
        self.db.execute("INSERT INTO opgg_player_submissions VALUES(2,43,7,'pending')")
        self.assertTrue(migration.enroll(self.db, self.member, True))
        self.assertEqual(self.db.execute("SELECT status FROM pcl_return_reviews").fetchone(), ("pending",))

    def test_retry_does_not_reset_progress_or_revoke_after_reverification(self):
        self.assertTrue(migration.enroll(self.db, self.member, True))
        self.db.execute("UPDATE pcl_return_reviews SET reviewed_key='fresh'")
        self.assertTrue(migration.enroll(self.db, self.member, False))
        self.assertEqual(self.db.execute("""SELECT joined, previous_verified, status, reviewed_key
            FROM pcl_return_reviews""").fetchall(),
                         [(self.member.joined_at.isoformat(), True, "pending", "fresh")])
        self.db.execute("UPDATE pcl_return_reviews SET status='approved'")
        self.db.execute("UPDATE opgg_retired_members SET completed=TRUE")
        self.assertFalse(migration.enroll(self.db, self.member, True))
        self.assertEqual(self.db.execute("SELECT status FROM pcl_return_reviews").fetchall(), [("approved",)])
        self.assertEqual(self.db.execute("SELECT * FROM players").fetchall(), [(7, 1530, 25)])

    def test_previous_approval_retained_as_history_only(self):
        self.seed("approved")
        self.assertTrue(migration.enroll(self.db, self.member, True))
        self.assertEqual(self.db.execute("""SELECT current_cycle, status, moderation, ticket_id
            FROM pcl_return_reviews ORDER BY current_cycle""").fetchall(),
                         [(False, "approved", "restricted", 12), (True, "pending", "restricted", None)])

    def test_inflight_approval_invalidated_without_lifting_restrictions(self):
        for status in ("hold", "declined", "pending", "syncing", "away"):
            with self.subTest(status=status):
                self.seed(status)
                self.assertTrue(migration.enroll(self.db, self.member, True))
                expected = "pending" if status in ("syncing", "away") else status
                self.assertEqual(self.db.execute("""SELECT status, moderation, ticket_id, version,
                    reviewed_key, rank_key FROM pcl_return_reviews""").fetchall(),
                                 [(expected, "restricted", 12, 1, None, None)])
                self.db.rollback()

    def test_unregistered_member_uses_normal_signup_and_bots_are_skipped(self):
        self.member.id = 8
        self.assertTrue(migration.enroll(self.db, self.member, True))
        self.member.id, self.member.bot = 9, True
        self.assertFalse(migration.enroll(self.db, self.member, True))
        self.assertFalse(self.db.execute("SELECT * FROM opgg_retired_members").fetchall())
        self.assertFalse(self.db.execute("SELECT * FROM pcl_return_reviews").fetchall())

    def test_failed_enrollment_rolls_back_checkpoint(self):
        self.member.joined_at = None
        with self.assertRaises(ValueError), self.db:
            migration.enroll(self.db, self.member, True)
        self.assertFalse(self.db.execute("SELECT * FROM opgg_retired_members").fetchall())
