import ast
import asyncio
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import discord
import psycopg

import profile_accounts
import self_management
from player_analytics import display, recent_form, win_rate
from relationship_discord import PlayerView
from opgg_profiles import league_of_graphs_url
import riot_integration
from test_ticketing import SQLiteConnection, SQLiteCursor


class ProfileAccountsCursor(SQLiteCursor):
    def execute(self, sql, params=()):
        if sql.startswith('SELECT pg_advisory_xact_lock'):
            return super().execute('SELECT 1')
        if "discord_id = ANY(%s)" in sql:
            (player_ids,) = params
            placeholders = ", ".join("%s" for _ in player_ids)
            return super().execute(sql.replace("= ANY(%s)", f"IN ({placeholders})"), player_ids)
        return super().execute(sql.replace(' FOR KEY SHARE', ''), params)


class ProfileAccountsConnection(SQLiteConnection):
    def cursor(self):
        return super(SQLiteConnection, self).cursor(factory=ProfileAccountsCursor)


class ProfileStorageTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / 'profile.db'
        self.connect = lambda: sqlite3.connect(path, factory=ProfileAccountsConnection)
        with self.connect() as conn:
            conn.executescript('''CREATE TABLE players (discord_id BIGINT PRIMARY KEY, rating INT, season_rating_change INT);
                INSERT INTO players VALUES (1, 1900, 50), (2, 1200, -20);
                CREATE TABLE riot_accounts (discord_id BIGINT PRIMARY KEY, game_name TEXT, tag_line TEXT,
                    puuid TEXT UNIQUE, public_history BOOLEAN);
                CREATE TABLE ticket_profiles (ticket_id BIGINT, owner_id BIGINT, profile_url TEXT);
                INSERT INTO ticket_profiles VALUES (5, 1, 'https://op.gg/lol/summoners/na/Private-NA1'),
                    (5, 1, 'https://op.gg/lol/summoners/na/Approved-NA1');''')
            profile_accounts.setup_approved_profiles(conn)
            profile_accounts.setup_approved_profiles(conn)
        for module in ('profile_accounts', 'riot_integration'):
            patcher = patch(f'{module}.connect', self.connect)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_only_staff_approved_record_is_displayed_and_survives_ticket_removal(self):
        self.assertIsNone(profile_accounts.approved_profile_url(1))
        url = profile_accounts.approve_profile(1, 99, 'https://www.op.gg/summoners/NA/Approved%23NA1/?x=1', None)
        self.assertEqual(url, 'https://op.gg/lol/summoners/na/Approved-NA1')
        with self.connect() as conn:
            conn.execute('DELETE FROM ticket_profiles WHERE ticket_id=5')
        self.assertEqual(profile_accounts.approved_profile_url(1), url)
        self.assertEqual(profile_accounts.approve_profile(1, 99, 'https://op.gg/lol/summoners/na/approved-na1', url), url)
        replacement = profile_accounts.approve_profile(1, 98, 'https://op.gg/lol/summoners/euw/New-EUW', url)
        self.assertEqual(profile_accounts.approved_profile_url(1), replacement)
        with self.assertRaisesRegex(profile_accounts.ProfileLinkError, 'changed'):
            profile_accounts.approve_profile(1, 99, url, url)
        with self.connect() as conn:
            self.assertEqual(conn.execute('SELECT discord_id, approved_by, previous_url, profile_url FROM approved_opgg_profile_audit').fetchall(),
                             [(1, 99, None, url), (1, 98, url, replacement)])
            self.assertEqual(conn.execute('SELECT rating, season_rating_change FROM players WHERE discord_id = 1').fetchone(), (1900, 50))

    def test_invalid_links_and_conflicts_with_both_account_sources(self):
        for url in ('https://op.gg.evil.test/lol/summoners/na/Player-NA1', 'https://op.gg/lol/summoners/na/NoTag'):
            with self.assertRaises(profile_accounts.ProfileLinkError):
                profile_accounts.approve_profile(1, 99, url, None)
        url = 'https://op.gg/lol/summoners/na/Player-NA1'
        with self.assertRaises(profile_accounts.ProfileLinkError):
            profile_accounts.approve_profile(1, 1, url, None)
        riot_integration.save_account(2, {'puuid': 'p2', 'gameName': 'Player', 'tagLine': 'NA1'}, False)
        with self.assertRaisesRegex(profile_accounts.ProfileLinkError, 'another player'):
            profile_accounts.approve_profile(1, 99, url, None)
        self.assertEqual(profile_accounts.approve_profile(2, 99, url, None), url)
        with self.assertRaises(profile_accounts.ProfileLinkError):
            profile_accounts.approve_profile(1, 99, 'https://op.gg/lol/summoners/euw/Player-NA1', None)
        with self.assertRaises(riot_integration.RiotError):
            riot_integration.save_account(1, {'puuid': 'p1', 'gameName': 'Player', 'tagLine': 'NA1'}, False)
        with self.connect() as conn:
            conn.execute('UPDATE approved_opgg_profiles SET profile_url = ? WHERE discord_id = 2', ('https://example.com',))
        self.assertIsNone(profile_accounts.approved_profile_url(2))

    def test_bulk_lookup_exposes_only_current_public_approvals(self):
        raw = "https://www.op.gg/summoners/KR/%ED%95%9C%EA%B8%80%20Name%23KR1/?x=1"
        approved = profile_accounts.approve_profile(1, 99, raw, None)
        other = profile_accounts.approve_profile(2, 99, "https://op.gg/summoners/na/Safe-NA1", None)
        self.assertEqual(approved, "https://op.gg/lol/summoners/kr/%ED%95%9C%EA%B8%80%20Name-KR1")
        self.assertEqual(profile_accounts.approved_profile_urls([1, 2, 3]), {1: approved, 2: other})
        self.assertEqual(profile_accounts.approved_profile_urls([2, 3]), {2: other})
        with self.connect() as conn:
            conn.execute("DELETE FROM approved_opgg_profiles WHERE discord_id = 1")
            conn.execute("UPDATE approved_opgg_profiles SET profile_url = ? WHERE discord_id = 2",
                         ("https://op.gg.evil.test/lol/summoners/na/Fake-NA1",))
        self.assertEqual(profile_accounts.approved_profile_urls([1, 2, 3]), {})
        self.assertEqual(profile_accounts.approved_profile_urls([]), {})


class ProfileInteractionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tree = ast.parse(Path('bot.py').read_text(encoding='utf-8'))
        definitions = [node for node in tree.body if getattr(node, 'name', '') in
                       ('profile', 'build_player_analytics', 'send_analytics', 'ManageOPGGModal', 'EditRatingsView')]
        next(node for node in definitions if node.name == 'profile').decorator_list = []
        self.guild = SimpleNamespace(id=100, fetch_member=AsyncMock(return_value=SimpleNamespace(id=99)))
        self.author = SimpleNamespace(id=1, display_name='Author', guild=self.guild)
        self.target = SimpleNamespace(id=2, display_name='Target', guild=self.guild)
        roles = ('Top', 'Jungle', 'Mid', 'ADC', 'Support')
        import pcl_ui
        self.namespace = {"self_mgmt": self_management, "pcl_ui": pcl_ui, 'discord': discord, 'psycopg': psycopg, 'ProfileLinkError': profile_accounts.ProfileLinkError,
                          'get_player': Mock(return_value={'name': 'Player','rating':800, 'role_ratings': dict.fromkeys(roles, 800),
                              'wins': 3, 'losses': 2, 'primary_role': 'Top', 'secondary_role': 'ADC'}),
                          'approved_profile_url': Mock(return_value=None), 'approve_profile': Mock(),
                          'league_of_graphs_url': league_of_graphs_url,
                          'asyncio': asyncio, 'PlayerView': PlayerView, 'load_player_matches': Mock(return_value=[]),
                          'display': display, 'recent_form': recent_form, 'win_rate': win_rate,
                          'COLOR_PROFILE': 1, 'ROLES': roles, 'role_emoji': str, 'role_display_name': str,
                          'calculate_overall_from_selected_roles': lambda player: 800, 'rank_for_rating': lambda rating: 'Silver IV',
                          'rank_emoji': str, 'streak_display': str, 'avoid_role_display': str,
                          'mayram_ratings': SimpleNamespace(get_rating=lambda uid: {'rating': 800, 'wins': 0, 'losses': 0, 'streak': 0}),
                          'is_admin_member': lambda member: member.id == 99,
                          'role_option': lambda role: discord.SelectOption(label=role),
                          'rating_select_options': lambda: [discord.SelectOption(label='Iron IV')]}
        exec(compile(ast.Module(body=definitions, type_ignores=[]), 'bot.py', 'exec'), self.namespace)

    async def test_captain_stats_survive_mayrams_failure(self):
        from captain_standings import Captain
        self.namespace['mayram_ratings'].get_rating = Mock(side_effect=RuntimeError())
        ctx = SimpleNamespace(author=self.author, send=AsyncMock())
        for member, stats, expected in (
            (self.author, Captain(), ("1,000", "No drafts yet")),
            (self.target, Captain(1065, 2, 0, 2), ("1,065", "+65", "2W / 0L", "100% WR")),
        ):
            with patch("captain_standings.profile", return_value=stats.stats()) as lookup:
                await self.namespace['profile'](ctx, member)
                lookup.assert_called_once_with(member.id)
            wire = str(ctx.send.call_args.kwargs["view"].to_components())
            for part in ("### Captain Stats", "Mayrams temporarily unavailable", *expected):
                self.assertIn(part, wire)

    async def test_captain_failure_preserves_mayrams(self):
        ctx = SimpleNamespace(author=self.author, send=AsyncMock())
        with patch("captain_standings.profile", side_effect=RuntimeError()):
            await self.namespace['profile'](ctx)
        wire = str(ctx.send.call_args.kwargs["view"].to_components())
        self.assertIn("Captain stats temporarily unavailable", wire)
        self.assertIn("800 MMR", wire)

    async def test_own_and_other_profiles_preserve_fields_and_link_destination(self):
        ctx = SimpleNamespace(author=self.author, send=AsyncMock())
        await self.namespace['profile'](ctx)
        self.namespace['approved_profile_url'].assert_called_once_with(1)
        legacy = ctx.send.call_args.kwargs
        self.assertNotIn("embed", legacy)
        self.assertIsInstance(legacy["view"], discord.ui.LayoutView)
        menu = next(c for c in legacy["view"].walk_children() if isinstance(c,discord.ui.Select))
        self.assertEqual([o.label for o in menu.options], ["Overview","Role Statistics","Match History","Synergy & Rivals","Seasonal Titles"])
        self.assertNotIn("OP.GG", str(legacy["view"].to_components()))
        url = 'https://op.gg/lol/summoners/euw/Target-EUW'
        self.namespace['approved_profile_url'].return_value = url
        await self.namespace['profile'](ctx, self.target)
        self.namespace['approved_profile_url'].assert_called_with(2)
        linked = ctx.send.call_args.kwargs
        wire = str(linked["view"].to_components())
        self.assertIn("Target",wire)
        self.assertIn(f"[OP.GG]({url})",wire)
        self.assertIn("[League of Graphs](https://www.leagueofgraphs.com/summoner/euw/Target-EUW)",wire)
        self.assertFalse(any(isinstance(c,discord.ui.Button) for c in linked["view"].walk_children()))

    async def test_only_opgg_when_graphs_cannot_represent_the_approved_name(self):
        url = 'https://op.gg/lol/summoners/na/Example%2BName-NA1'
        self.namespace['approved_profile_url'].return_value = url
        ctx = SimpleNamespace(author=self.author, send=AsyncMock())
        await self.namespace['profile'](ctx, self.target)
        wire=str(ctx.send.call_args.kwargs["view"].to_components())
        self.assertIn(f"[OP.GG]({url})",wire)
        self.assertNotIn("League of Graphs",wire)

    async def test_unapproved_account_data_never_appears_on_profile(self):
        private = 'https://op.gg/lol/summoners/na/Private-NA1'
        self.namespace['get_player'].return_value.update(
            pending_profile=private, rejected_profile=private, ticket_profiles=[private])
        ctx = SimpleNamespace(author=self.author, send=AsyncMock())
        await self.namespace['profile'](ctx, self.target)
        self.namespace['approved_profile_url'].assert_called_once_with(self.target.id)
        wire=str(ctx.send.call_args.kwargs["view"].to_components())
        self.assertNotIn(private,wire)
        self.assertNotIn("OP.GG",wire)

    async def test_private_peak_without_profile_or_ticket(self):
        view = self.namespace["EditRatingsView"](self.target)
        self.addCleanup(view.stop)
        service = SimpleNamespace(active=lambda: None, peak_context=AsyncMock(return_value=({}, (), (), 1)))
        launcher = AsyncMock()
        self.namespace.update(rating_service=Mock(return_value=service), open_peak_rating=launcher)
        click = SimpleNamespace(message=Mock(), response=SimpleNamespace(defer=AsyncMock()))
        await view.peak_button.callback(click)
        click.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        launcher.assert_awaited_once_with(click, service, None, ({}, (), (), 1))
        self.assertTrue({"Apply Rating", "Assign Verified", "Manage OP.GG"}.issubset(
            {getattr(i, "label", "") for i in view.children}))

    async def test_edit_selections_are_per_actor_and_revocation_blocks_apply(self):
        view = self.namespace["EditRatingsView"](self.target)
        self.addCleanup(view.stop)
        self.target.roles = [SimpleNamespace(name="Admin", id=11)]
        other = SimpleNamespace(id=99)
        response = SimpleNamespace(send_message=AsyncMock())
        click = SimpleNamespace(guild=self.guild, user=self.target, response=response)
        for actor, role, value in [(self.target, "Mid", "1700"), (other, "Top", "1800")]:
            click.user = actor
            view.role_select._values = [role]
            view.rating_select._values = [value]
            await view.role_select.callback(click)
            await view.rating_select.callback(click)
        click.user = self.target
        with patch.object(view, "set_role_rating", new=AsyncMock()) as apply:
            await view.apply_rating_button.callback(click)
            apply.assert_awaited_once_with(click, "Mid", 1700)
        self.target.roles = [SimpleNamespace(name="Moderator", id=12)]
        self.guild.fetch_member.return_value = self.target
        await view.apply_rating_button.callback(click)
        self.assertIn("administrator", response.send_message.await_args.args[0])

    async def test_manage_modal_is_staff_and_guild_bound_and_rechecks_permission(self):
        view = self.namespace['EditRatingsView'](self.target)
        self.addCleanup(view.stop)
        button = next(item for item in view.children if getattr(item, 'label', '') == 'Manage OP.GG')
        response = SimpleNamespace(send_message=AsyncMock(), send_modal=AsyncMock(), defer=AsyncMock())
        interaction = SimpleNamespace(guild=self.guild, user=self.author, response=response,
                                      followup=SimpleNamespace(send=AsyncMock()))
        await button.callback(interaction)
        response.send_modal.assert_not_awaited()
        interaction.user = SimpleNamespace(id=99)
        await button.callback(interaction)
        modal = response.send_modal.call_args.args[0]
        url = 'https://op.gg/lol/summoners/euw/Target-EUW'
        modal.url._value = url
        self.namespace['approve_profile'].return_value = url
        self.guild.fetch_member.return_value = SimpleNamespace(id=1)
        await modal.on_submit(interaction)
        self.namespace['approve_profile'].assert_not_called()
        self.guild.fetch_member.return_value = SimpleNamespace(id=99)
        await modal.on_submit(interaction)
        self.namespace['approve_profile'].assert_called_once_with(2, 99, url, None, guild_id=self.guild.id, proof=None)
        self.assertIn('Approved public OP.GG profile', interaction.followup.send.call_args.args[0])
