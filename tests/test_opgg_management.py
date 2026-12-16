import asyncio
from contextlib import contextmanager
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import discord
from discord.ext import commands

import opgg_management as management
import profile_accounts
from opgg_saved import SavedLink
from opgg_submissions import setup_submission_storage
from test_profile_accounts import ProfileAccountsConnection, ProfileAccountsCursor
from ticket_activity import setup_activity


URL = "https://op.gg/lol/summoners/na/Player-NA1"
OTHER = "https://op.gg/lol/summoners/na/Other-NA1"


class ManagementCursor(ProfileAccountsCursor):
    def execute(self, sql, params=()):
        if "to_regclass" in sql:
            return super().execute("SELECT 1, 1")
        if " = ANY(%s)" in sql:
            index = sql.split(" = ANY(%s)", 1)[0].count("%s")
            sql = sql.replace(" = ANY(%s)", " IN (" + ", ".join("%s" for _ in params[index]) + ")")
            params = (*params[:index], *params[index], *params[index + 1:])
        return super().execute(sql, params)


class ManagementConnection(ProfileAccountsConnection):
    def cursor(self):
        return sqlite3.Connection.cursor(self, factory=ManagementCursor)

    @contextmanager
    def transaction(self):
        self.execute("SAVEPOINT import_row")
        try:
            yield
        except Exception:
            self.execute("ROLLBACK TO SAVEPOINT import_row")
            raise
        finally:
            self.execute("RELEASE SAVEPOINT import_row")


class ManagementStorageTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "accounts.sqlite"
        self.connect = lambda: sqlite3.connect(path, factory=ManagementConnection)
        with self.connect() as conn:
            conn.executescript("""CREATE TABLE players (discord_id BIGINT PRIMARY KEY, name TEXT, rating INT,
                season_rating_change INT, wins INT);
                INSERT INTO players VALUES (1, 'First', 2200, 50, 3), (2, 'Second', 1100, 10, 2),
                    (3, 'Third', 0, 0, 0), (4, 'Departed', 1200, 5, 1), (5, 'Unverified', 1200, 5, 1);
                CREATE TABLE riot_accounts (discord_id BIGINT, game_name TEXT, tag_line TEXT);
                CREATE TABLE pcl_membership (guild_id BIGINT, discord_id BIGINT, present BOOLEAN);
                INSERT INTO pcl_membership VALUES (42, 4, FALSE);
                CREATE TABLE native_tickets (id BIGINT, guild_id BIGINT, owner_id BIGINT);
                INSERT INTO native_tickets VALUES (7, 42, 2), (8, 43, 3);
                CREATE TABLE ticket_profiles (ticket_id BIGINT, game_name TEXT, profile_url TEXT);
                INSERT INTO ticket_profiles VALUES (7, 'Private Evidence', 'https://private.example'),
                    (8, 'Another Guild', 'https://private.example');""")
            profile_accounts.setup_approved_profiles(conn)
            setup_activity(conn)
            setup_submission_storage(conn)
        for module in (management, profile_accounts):
            patcher = patch.object(module, "connect", self.connect)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_import_revalidates_scoped_self_permission(self):
        proof = management.self_mgmt.SelfGrant(42, 1)
        rows = management.parse_import(f"1 {URL}")
        self.assertEqual(management.preview_import(rows, 1, {1})[0].status, management.INVALID)
        preview = management.preview_import(rows, 1, {1}, guild_id=42, proof=proof)
        self.assertEqual(preview[0].status, management.READY)
        self.assertEqual(management.apply_import(preview, 1, 42, {1})["Rejected"], 1)
        self.assertEqual(management.apply_import(preview, 1, 42, {1}, proof=proof)["Applied"], 1)

    def test_individual_changes_require_current_expected_association_and_record_audit(self):
        raw = "https://www.op.gg/summoners/KR/%ED%95%9C%EA%B8%80%20Name%23KR1/?x=1"
        prepared = management.prepare_individual(1, 99, raw)
        url = prepared.profile.url
        self.assertEqual(url, "https://op.gg/lol/summoners/kr/%ED%95%9C%EA%B8%80%20Name-KR1")
        self.assertEqual(prepared.status, management.READY)
        self.assertEqual(profile_accounts.change_public_profile(1, 99, None, url, 42), url)
        self.assertEqual(management.prepare_individual(1, 99, raw).status, management.LINKED)
        proposed = management.prepare_individual(1, 99, OTHER)
        self.assertEqual(proposed.status, management.REPLACE)
        self.assertEqual(profile_accounts.approved_profile_url(1), url)
        with self.assertRaisesRegex(profile_accounts.ProfileLinkError, "profile changed"):
            profile_accounts.change_public_profile(1, 99, None, OTHER, 42)
        with self.assertRaisesRegex(profile_accounts.ProfileLinkError, "another player"):
            management.prepare_individual(2, 99, raw)
        with self.assertRaisesRegex(profile_accounts.ProfileLinkError, "Invalid OP.GG"):
            management.prepare_individual(2, 99, "https://op.gg.fake.test/lol/summoners/na/Bad-NA1")
        profile_accounts.change_public_profile(1, 99, proposed.previous, OTHER, 42)
        profile_accounts.change_public_profile(1, 99, OTHER, None, 42)
        self.assertIsNone(profile_accounts.approved_profile_url(1))
        with self.connect() as conn:
            self.assertEqual(conn.execute("SELECT previous_url, profile_url FROM approved_opgg_profile_audit").fetchall(),
                             [(None, url), (url, OTHER), (OTHER, "")])
            self.assertEqual(conn.execute("SELECT rating, season_rating_change, wins FROM players WHERE discord_id=1").fetchone(),
                             (2200, 50, 3))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM ticket_profiles").fetchone(), (2,))

    def test_bulk_rechecks_ownership_and_skips_conflicts_in_one_summary(self):
        rows = management.parse_import(f"<@!1> {URL}\n2 {OTHER}\n3 broken\n<@4> {URL}\n5 {URL.replace('Player', 'Ready')}")
        preview = management.preview_import(rows, 99, {1, 2, 3, 4, 5})
        self.assertEqual([row.status for row in preview],
                         [management.DUPLICATE, management.READY, management.INVALID, management.DUPLICATE, management.READY])
        self.assertEqual(profile_accounts.approved_profile_urls([1, 2, 3, 4, 5]), {})
        profile_accounts.change_public_profile(1, 98, None, OTHER, 42)
        counts = management.apply_import(preview, 99, 42, {1, 2, 3, 4, 5})
        self.assertEqual(counts, {"Applied": 1, "Rejected": 4})
        self.assertIsNone(profile_accounts.approved_profile_url(2))
        self.assertTrue(profile_accounts.approved_profile_url(5).endswith("Ready-NA1"))
        with self.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM ticket_activity WHERE title LIKE 'Bulk%'").fetchone(), (1,))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM approved_opgg_profile_audit").fetchone(), (2,))

    def test_missing_tracker_counts_approved_profiles_and_private_flags_without_urls(self):
        profile_accounts.change_public_profile(1, 99, None, URL, 42)
        self.assertEqual(management.missing_profiles({1, 2, 3, 4}, 42), (3, [(2, True), (3, False)]))
        self.assertIn("Completion: 33%", management.summary_text(3, 2))
        self.assertIn("Completion: N/A", management.summary_text(0, 0))

    def test_csv_preserves_full_snowflakes_and_duplicate_players_are_rejected(self):
        raw = f"\ufeffdiscord_id,opgg_url\r\n123456789012345678,{URL}\r\n123456789012345678,{OTHER}\r\n"
        rows = management.parse_import(raw, csv_file=True)
        self.assertEqual(rows[0].player_id, 123456789012345678)
        preview = management.preview_import(rows, 99, {123456789012345678})
        self.assertTrue(all(row.status == management.DUPLICATE for row in preview))
        with self.assertRaises(profile_accounts.ProfileLinkError):
            management.parse_import("display_name,url\nExample,https://op.gg", csv_file=True)


class ManagementDiscordTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.role = SimpleNamespace(name="Verified")
        self.staff = SimpleNamespace(id=99, roles=[], bot=False, send=AsyncMock())
        self.verified = SimpleNamespace(id=1, roles=[self.role], bot=False, display_name="Verified Player")
        self.unverified = SimpleNamespace(id=2, roles=[], bot=False, display_name="Unverified Player")
        self.guild = SimpleNamespace(id=42, name="PCL", roles=[self.role],
                                    fetch_member=AsyncMock(return_value=self.staff), fetch_members=self.members)
        self.admin_check = lambda member: member.id == 99

    async def members(self, *, limit):
        yield self.verified
        yield self.unverified

    def interaction(self, uid=99):
        return SimpleNamespace(user=SimpleNamespace(id=uid), guild=None, followup=SimpleNamespace(send=AsyncMock()),
                               response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock(), edit_message=AsyncMock()))

    async def test_bulk_confirmation_is_owner_bound_and_one_use(self):
        rows = management.parse_import(f"1 {URL}")
        view = management.BatchReview(self.guild, 99, self.admin_check, rows)
        self.addCleanup(view.stop)
        outsider = self.interaction(3)
        self.assertFalse(await view.interaction_check(outsider))
        outsider.response.send_message.assert_awaited_once()
        first, second = self.interaction(), self.interaction()
        with patch("opgg_management.apply_import", return_value=dict(Applied=1, Skipped=0, Rejected=0)) as apply:
            await asyncio.gather(view.apply.callback(first), view.apply.callback(second))
            apply.assert_called_once()
        expired = self.interaction()
        view.stop()
        self.assertFalse(await view.interaction_check(expired))
        expired.response.send_message.assert_awaited_once()

    async def test_replacement_confirmation_rechecks_staff_and_rejects_repeated_clicks(self):
        view = management.ConfirmProfileChange(self.guild, 99, self.admin_check, 1, URL, OTHER)
        self.addCleanup(view.stop)
        with patch("opgg_management.change_public_profile", return_value=OTHER) as change:
            self.guild.fetch_member.return_value = self.unverified
            await view.confirm.callback(self.interaction())
            change.assert_not_called()
            self.guild.fetch_member.return_value = self.staff
            await asyncio.gather(view.confirm.callback(self.interaction()), view.confirm.callback(self.interaction()))
            change.assert_called_once_with(1, 99, URL, OTHER, 42, proof=None)

    async def test_saved_preview_private_cancel_and_staff_revocation(self):
        tracker = management.MissingTracker(self.guild, 99, self.admin_check, "Verified")
        self.addCleanup(tracker.stop)
        tracker.saved = {1: SavedLink("Ready", URL, 7), 2: SavedLink("No public consent recorded")}
        tracker.load = AsyncMock()
        tracker.render()
        self.assertEqual(tracker.publish.label, "Publish Saved OP.GG Links (1)")
        self.assertEqual(tracker.publish.style, discord.ButtonStyle.success)
        self.assertFalse(tracker.publish.disabled)
        self.assertFalse(await tracker.interaction_check(self.interaction(3)))
        click = self.interaction()
        await tracker.publish.callback(click)
        kwargs = click.followup.send.await_args.kwargs
        self.assertTrue(kwargs["ephemeral"])
        review = kwargs["view"]
        self.assertIn(URL, review.render().description)
        self.assertIn("Skipped: 1", review.render().description)
        with patch("opgg_management.publish_saved") as publish:
            await review.confirm.callback(self.interaction(2))
            self.guild.fetch_member.return_value = self.unverified
            await review.confirm.callback(self.interaction())
            self.guild.fetch_member.return_value = self.staff
            await review.cancel.callback(self.interaction())
            await review.confirm.callback(self.interaction())
            publish.assert_not_called()

    async def test_saved_double_confirm_refreshes_once(self):
        tracker = management.MissingTracker(self.guild, 99, self.admin_check, "Verified")
        self.addCleanup(tracker.stop)
        tracker.refresh_display = AsyncMock()
        tracker.saved = {1: SavedLink("Ready", URL, 7)}
        review = management.SavedReview(tracker)
        self.addCleanup(review.stop)
        clicks = [self.interaction(), self.interaction()]
        for click in clicks:
            click.edit_original_response = AsyncMock()
        with patch("opgg_management.publish_saved", return_value={1: "Published"}) as publish:
            await asyncio.gather(*(review.confirm.callback(click) for click in clicks))
            publish.assert_called_once()
        tracker.refresh_display.assert_awaited_once()
        self.assertIn("Published: 1", review.render().description)

    @patch("opgg_management.preview_saved", return_value={})
    async def test_tracker_filters_unverified_and_paginates_without_links_to_evidence(self, saved):
        tracker = management.MissingTracker(self.guild, 99, self.admin_check, "Verified")
        self.addCleanup(tracker.stop)
        with patch("opgg_management.missing_profiles", return_value=(10, [(1, True)] * 9)) as read:
            await tracker.load()
            self.assertEqual(set(read.call_args.args[0]), {1})
        embed = tracker.render()
        self.assertTrue(tracker.publish.disabled)
        self.assertIn("Private evidence on file", embed.fields[0].value)
        self.assertNotIn("https://", embed.fields[0].value)
        await tracker.next_page.callback(self.interaction())
        self.assertIn("Page 2/2", tracker.render().footer.text)

    async def test_commands_register_and_public_lookup_only_uses_approved_store(self):
        async with commands.Bot(command_prefix="!", intents=discord.Intents.none()) as bot:
            management.register_opgg_commands(bot, self.admin_check, "Verified")
            for name in ("opgg", "setopgg", "removeopgg", "bulkopgg", "missingopgg"):
                self.assertIsNotNone(bot.get_command(name))
            ctx = SimpleNamespace(author=self.staff, guild=self.guild, send=AsyncMock())
            with patch("opgg_management.approved_profile_url", return_value=URL) as read:
                await bot.get_command("opgg").callback(ctx, self.verified)
                read.assert_called_once_with(1)
            self.assertEqual(ctx.send.call_args.kwargs["view"].children[0].children[-1].children[0].url, URL)
