from contextlib import asynccontextmanager
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import discord
import psycopg

import opgg_submissions as intake
import self_management
from profile_accounts import ProfileLinkError, approve_profile, approved_profile_url, change_public_profile, setup_approved_profiles
from test_opgg_management import ManagementConnection, ManagementCursor
from ticket_activity import setup_activity


URL = "https://op.gg/lol/summoners/na/Player-NA1"
OTHER = "https://op.gg/lol/summoners/kr/%ED%95%9C%EA%B8%80-KR1"


class IntakeCursor(ManagementCursor):
    def execute(self, sql, params=()):
        return super().execute(sql.replace(" FOR UPDATE", ""), params)


class IntakeConnection(ManagementConnection):
    def cursor(self):
        return sqlite3.Connection.cursor(self, factory=IntakeCursor)


class SubmissionStorageTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "intake.sqlite"
        self.connect = lambda: sqlite3.connect(path, factory=IntakeConnection)
        with self.connect() as conn:
            conn.executescript("""CREATE TABLE players (discord_id BIGINT PRIMARY KEY, rating INT, season_rating_change INT);
                 INSERT INTO players VALUES (1, 1500, 20), (2, 2400, -15);
                 CREATE TABLE riot_accounts (discord_id BIGINT, game_name TEXT, tag_line TEXT);
                 CREATE TABLE matches (id int, winner TEXT);
                 INSERT INTO matches VALUES (1, 'Blue');""")
            setup_activity(conn)
            setup_approved_profiles(conn)
            intake.setup_submission_storage(conn)
            intake.setup_submission_storage(conn)
            conn.execute("""INSERT INTO opgg_submission_panels (guild_id, role_id, channel_id, review_id)
                VALUES (42, 100, 101, 102)""")
        for module in ("opgg_submissions", "profile_accounts"):
            patcher = patch(f"{module}.connect", self.connect)
            patcher.start()
            self.addCleanup(patcher.stop)

    def enable(self):
        intake.execute("UPDATE opgg_submission_panels SET enabled = TRUE WHERE guild_id = %s", (42,))

    def test_disabled_validation_consent_pending_duplicates_and_ownership(self):
        with self.assertRaisesRegex(ProfileLinkError, "disabled"):
            intake.submit_account(42, 1, URL, True)
        self.enable()
        with self.assertRaisesRegex(ProfileLinkError, "AGREE"):
            intake.submit_account(42, 1, URL, False)
        with self.assertRaisesRegex(ProfileLinkError, "supported"):
            intake.submit_account(42, 1, "https://op.gg.invalid/lol/summoners/na/Bad-NA1", True)
        with self.assertRaisesRegex(ProfileLinkError, "registration"):
            intake.submit_account(42, 5, URL, True)
        with self.connect() as conn:
            conn.execute("INSERT INTO riot_accounts VALUES (2, 'Player', 'NA1')")
        with self.assertRaisesRegex(ProfileLinkError, "different player"):
            intake.submit_account(42, 1, URL, True)
        intake.submit_account(42, 1, OTHER, True)
        self.assertEqual(intake.get_submission(42, player_id=1).url, OTHER)
        self.assertIsNone(approved_profile_url(1))
        for uid, url in ((1, URL.replace("Player", "Another")), (2, OTHER)):
            with self.assertRaisesRegex(ProfileLinkError, "pending"):
                intake.submit_account(42, uid, url, True)
        self.assertIsNone(intake.get_submission(42, player_id=2))

    def test_admin_self_review_requires_scoped_proof_and_remains_single_use(self):
        self.enable()
        intake.submit_account(42, 1, URL, True)
        pending = intake.get_submission(42, player_id=1)
        for invalid in (None, True, self_management.SelfGrant(41, 1), self_management.SelfGrant(42, 2)):
            with self.assertRaises(ProfileLinkError):
                intake.review_account(pending, 1, approve=True, proof=invalid)
        proof = self_management.grant(SimpleNamespace(id=42, owner_id=1), SimpleNamespace(id=1))
        intake.review_account(pending, 1, approve=True, proof=proof)
        self.assertEqual(approved_profile_url(1), URL)
        with self.assertRaises(ProfileLinkError):
            intake.review_account(pending, 1, approve=True, proof=proof)
        with self.assertRaises(ProfileLinkError):
            change_public_profile(1, 1, URL, OTHER, 42)
        change_public_profile(1, 1, URL, OTHER, 42, proof=proof)
        change_public_profile(1, 1, OTHER, None, 42, proof=proof)
        with self.connect() as db:
            events = db.execute("SELECT details FROM ticket_activity").fetchall()
        self.assertEqual(sum("Administrative self-action" in d for d, in events), 4)

    def test_reject_retry_approve_remove_and_preserve_player_information(self):
        self.enable()
        intake.submit_account(42, 1, URL, True)
        pending = intake.get_submission(42, player_id=1)
        with self.assertRaisesRegex(ProfileLinkError, "Another staff"):
            intake.review_account(pending, 1, approve=True)
        intake.review_account(pending, 99, approve=False, reason="Confirm your main account.")
        rejected = intake.get_submission(42, player_id=1)
        self.assertIn("Confirm your main", intake.status_text(rejected, None))
        self.assertEqual(rejected.reviewer_id, 99)
        intake.submit_account(42, 1, OTHER, True)
        pending = intake.get_submission(42, player_id=1)
        # Existing reviews remain usable after disabling new submissions.
        intake.execute("UPDATE opgg_submission_panels SET enabled = FALSE WHERE guild_id = %s", (42,))
        intake.review_account(pending, 99, approve=True)
        self.assertEqual(approved_profile_url(1), OTHER)
        with self.assertRaisesRegex(ProfileLinkError, "already been resolved"):
            intake.review_account(pending, 98, approve=True)
        self.assertEqual(intake.get_submission(42, player_id=1).status, "approved")
        self.assertEqual(intake.player_state(42, [1, 2, 3]), {1: (True, False), 2: (False, False)})
        change_public_profile(1, 98, OTHER, None, 42)
        self.assertEqual(intake.player_state(42, [1]), {1: (False, False)})
        with self.connect() as conn:
            self.assertEqual(conn.execute("SELECT * FROM players WHERE discord_id=1").fetchone(), (1, 1500, 20))
            self.assertEqual(conn.execute("SELECT * FROM matches").fetchall(), [(1, "Blue")])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM approved_opgg_profile_audit").fetchone(), (2,))

    def test_existing_admin_and_bulk_approvals_invalidate_pending_reviews(self):
        self.enable()
        intake.submit_account(42, 1, URL, True)
        intake.submit_account(42, 2, OTHER, True)
        first = intake.get_submission(42, player_id=1)
        change_public_profile(1, 99, None, OTHER.replace("KR1", "KR2"), 42)
        with self.connect() as conn:
            approve_profile(2, 99, OTHER, None, conn=conn)
        with self.assertRaisesRegex(ProfileLinkError, "already linked"):
            intake.review_account(first, 98, approve=True)
        intake.reconcile_external_approvals(42)
        self.assertEqual([item.status for item in intake.board_work(42)], ["linked", "linked"])
        self.assertEqual(intake.pending_list(42, 0), [])
        self.assertEqual(intake.player_state(42, [1, 2]), {1: (True, False), 2: (True, False)})


class SubmissionDiscordTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        @asynccontextmanager
        async def isolated_lock(*args):
            yield
        lock_patch = patch.object(intake, "discord_operation", isolated_lock)
        lock_patch.start()
        self.addCleanup(lock_patch.stop)
        self.role = object()
        self.verified = object()
        self.panel = intake.Panel(42, True, 100, 101, 102, 200, None, None)
        self.guild = SimpleNamespace(id=42)
        self.service = intake.SubmissionService(SimpleNamespace(), lambda member: False, [], "Verified")
        self.service.config = AsyncMock(return_value=self.panel)

    def member(self, uid, roles, bot=False):
        return SimpleNamespace(id=uid, roles=roles, bot=bot, add_roles=AsyncMock(), remove_roles=AsyncMock())

    async def test_reconciliation_uses_differences_and_preserves_roles_on_failed_lookup(self):
        missing = self.member(1, [self.verified])
        linked = self.member(2, [self.verified, self.role])
        unverified = self.member(3, [self.role])
        unregistered = self.member(4, [self.verified])
        pending = self.member(5, [self.verified, self.role])
        bot = self.member(6, [self.verified], True)
        members = [missing, linked, unverified, unregistered, pending, bot]

        async def fetch_members(*, limit):
            for member in members:
                yield member

        self.guild.fetch_members = fetch_members
        self.service.resources = AsyncMock(return_value=(self.role, self.verified, None, None))
        self.service.publish = AsyncMock()
        with patch.object(intake, "execute"), patch.object(intake, "reconcile_external_approvals"), patch.object(
            intake, "player_state", return_value={1: (False, False), 2: (True, False), 5: (False, True)}
        ) as read:
            self.assertEqual(await self.service.sync(self.guild), (6, 1, 2, 0))
            missing.add_roles.assert_awaited_once()
            linked.remove_roles.assert_awaited_once()
            unverified.remove_roles.assert_awaited_once()
            bot.add_roles.assert_not_awaited()
            unregistered.add_roles.assert_not_awaited()
            pending.remove_roles.assert_not_awaited()
            read.side_effect = psycopg.OperationalError()
            with self.assertRaises(psycopg.Error):
                await self.service.sync(self.guild)
            self.assertEqual(linked.remove_roles.await_count, 1)
            self.assertEqual(missing.add_roles.await_count, 1)
        self.assertTrue(intake.role_decision(self.member(2, [self.verified]), self.verified, self.role,
                                            {2: (False, False)}, enabled=True))
        self.assertIn("Missing Accounts: **1**", intake.progress({1: (True, False), 2: (False, True), 3: (False, False)}))

    async def test_persistent_views_and_unauthorized_or_stale_review(self):
        self.assertTrue(intake.PlayerPanel(self.service).is_persistent())
        self.assertTrue(intake.ReviewPanel(self.service).is_persistent())
        interaction = SimpleNamespace(guild=self.guild, channel_id=102, message=SimpleNamespace(id=400),
                                      user=SimpleNamespace(id=99))
        self.service.check_review_channel = AsyncMock()
        self.service.actor = AsyncMock(side_effect=ProfileLinkError("Permission denied"))
        with patch.object(intake, "get_submission") as get:
            with self.assertRaisesRegex(ProfileLinkError, "Permission"):
                await self.service.review_target(interaction)
            get.assert_not_called()
            self.service.actor.side_effect = None
            get.return_value = None
            with self.assertRaisesRegex(ProfileLinkError, "no longer pending"):
                await self.service.review_target(interaction)

    async def test_repeated_setup_reuses_saved_resources(self):
        self.service.preflight = AsyncMock(return_value=self.panel)
        self.service.inspect_guild = AsyncMock(return_value=(self.role, self.verified, [], {}))
        self.service.provision = AsyncMock(return_value=(SimpleNamespace(id=100), self.verified,
                                                        SimpleNamespace(id=101), SimpleNamespace(id=102)))
        self.service.sync_locked = AsyncMock(return_value=(0, 0, 0, 0))
        with patch.object(intake, "save_panel_resources") as save:
            await self.service.setup(self.guild)
            await self.service.setup(self.guild)
            save.assert_called_with(42, 100, 101, 102, self.panel)
        self.assertEqual(self.service.sync_locked.await_count, 2)

    async def test_departed_player_cannot_be_approved_and_live_approval_removes_only_missing_role(self):
        self.service.check_review_channel = AsyncMock()
        self.service.actor = AsyncMock()
        self.guild.get_role = lambda uid: self.role
        member = self.member(1, [self.verified, self.role])
        self.guild.fetch_member = AsyncMock(return_value=member)
        response = SimpleNamespace(status=404, reason="Not Found")
        self.service.verified_member = AsyncMock(side_effect=discord.NotFound(response, {"code": 10007}))
        submission = SimpleNamespace(id=5, player_id=1, guild_id=42)
        with patch.object(intake, "review_account") as approve:
            with self.assertRaises(discord.NotFound):
                await self.service.resolve(self.guild, submission, 99, approve=True)
            approve.assert_not_called()
            self.service.verified_member.side_effect = None
            await self.service.resolve(self.guild, submission, 99, approve=True)
            approve.assert_called_once_with(submission, 99, approve=True, reason=None, proof=None)
        member.remove_roles.assert_awaited_once_with(self.role, reason="Public OP.GG approved")
        member.add_roles.assert_not_awaited()

    async def test_channel_privacy_rejects_a_view_override_for_unrelated_role(self):
        channel = Mock(spec=discord.TextChannel)
        channel.name = "opgg-review"
        channel.overwrites_for.return_value = discord.PermissionOverwrite(view_channel=False, send_messages=False)
        channel.permissions_for.return_value = discord.Permissions.all()
        unrelated = Mock(spec=discord.Role)
        unrelated.id, unrelated.permissions = 4, discord.Permissions.none()
        unrelated.is_bot_managed.return_value = False
        channel.overwrites = {unrelated: discord.PermissionOverwrite(view_channel=True)}
        guild = SimpleNamespace(default_role=object(), me=SimpleNamespace(id=9))
        with self.assertRaisesRegex(ProfileLinkError, "unrelated role"):
            intake.check_channel(channel, guild, [])
        channel.overwrites = {}
        intake.check_channel(channel, guild, [])
