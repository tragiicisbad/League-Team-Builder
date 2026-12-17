import pcl_ui
import ast
import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch
from weakref import WeakValueDictionary

import discord
import psycopg

import database


class SignupInteractionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tree = ast.parse(Path('bot.py').read_text(encoding='utf-8'))
        names = {'SignupView', 'SignupButton', 'open_signup', 'signup', 'save_signup_preferences'}
        nodes = [node for node in tree.body if getattr(node, 'name', None) in names]
        next(node for node in nodes if node.name == 'signup').decorator_list = []
        self.namespace = {"pcl_ui":pcl_ui, "ROLES": ["Top","Jungle","Mid","ADC","Support"],
            'discord': discord, 'asyncio': asyncio, 'psycopg': psycopg,
            'bot': SimpleNamespace(dispatch=Mock()),
            'awaiting_return': lambda uid, member=None: False, 'signup_locks': WeakValueDictionary(), 'RANK_RATINGS': {'Iron IV': 0},
            'COLOR_SUCCESS': discord.Color.green(), 'role_emoji': lambda role: '',
            'role_option': lambda role, description: discord.SelectOption(label=role, description=description),
            'role_display_name': lambda role: 'Bot' if role == 'ADC' else role,
            'avoid_role_display': str, 'rank_emoji': lambda rank: '', 'rank_for_rating': lambda overall: 'Iron IV',
            'QUEUE_ROLE_BY_SELECTION': {'Top': 'Top', 'Mid': 'Mid'},
            'save_player': Mock(return_value=(True, 0)), 'sync_member_rank_role': AsyncMock(),
            'sync_member_primary_queue_role': AsyncMock(return_value=True),
            'refresh_player_in_queues': Mock(), 'update_queue_message': AsyncMock(),
        }
        exec(compile(ast.Module(body=nodes, type_ignores=[]), 'bot.py', 'exec'), self.namespace)

    def interaction(self, uid):
        return SimpleNamespace(user=SimpleNamespace(id=uid, display_name=f'Player {uid}'),
                               response=SimpleNamespace(send_message=AsyncMock(), edit_message=AsyncMock(), defer=AsyncMock()),
                               followup=SimpleNamespace(send=AsyncMock()))

    async def select(self, view, menu_index, value, interaction):
        if await view.interaction_check(interaction):
            control = view.children[menu_index]
            control._values = [value]
            await control.callback(interaction)

    async def test_ticket_verification_while_signup_defers_prevents_write(self):
        current = Mock(side_effect=[True, False])
        view = self.namespace['SignupView'](42, current, initial={'primary_role': 'Top', 'third_role': 'Support'})
        self.addCleanup(view.stop)
        click = self.interaction(42)
        await self.select(view, 1, 'Mid', click)
        await view.save_choices.callback(click)
        self.namespace['save_player'].assert_not_called()
        self.assertIn('no longer active', click.followup.send.await_args.args[0])

    async def test_return_uses_existing_ticket_service_without_preference_write(self):
        self.namespace["awaiting_return"] = lambda uid, member: True
        click = self.interaction(42)
        click.guild_id = 10
        service = SimpleNamespace(config=SimpleNamespace(guild_id=10), create=AsyncMock(), run_action=AsyncMock())
        self.namespace["native_tickets"] = service
        await self.namespace["open_signup"](click, 42)
        await service.run_action.await_args.args[1](click)
        service.create.assert_awaited_once_with(click, returning=True)
        self.assertIsNone(await self.namespace["save_signup_preferences"](click.user, "Mid", "Top", "None"))
        self.namespace["save_player"].assert_not_called()

    async def test_slash_and_button_launch_the_same_private_signup(self):
        slash = self.interaction(42)
        await self.namespace['signup'](SimpleNamespace(interaction=slash))
        button = self.namespace['SignupButton'](42)
        other = self.interaction(43)
        await button.callback(other)
        self.assertNotIn('view', other.response.send_message.call_args.kwargs)

        click = self.interaction(42)
        await button.callback(click)
        slash_message = slash.response.send_message.call_args.kwargs
        button_message = click.response.send_message.call_args.kwargs
        self.assertEqual(slash_message['view']._presentation['embed'].to_dict(), button_message['view']._presentation['embed'].to_dict())
        self.assertTrue(button_message['ephemeral'])
        view = button_message['view']
        self.addCleanup(view.stop)
        self.addCleanup(slash_message['view'].stop)
        self.assertEqual([getattr(item,"placeholder",None) for item in slash_message['view'].children],
                         [getattr(item,"placeholder",None) for item in view.children])

        await self.select(view, 0, 'Top', self.interaction(43))
        self.assertEqual(view.signup_data, {})
        await self.select(view, 0, 'Top', self.interaction(42))
        await self.select(view, 1, 'Mid', self.interaction(42))
        self.namespace['save_player'].assert_not_called()
        await self.select(view, 2, 'Jungle', self.interaction(42))
        owner = self.interaction(42)
        await self.select(view, 1, 'ADC', owner)
        self.namespace['save_player'].assert_not_called()
        await view.save_choices.callback(owner)
        self.namespace['save_player'].assert_called_once_with(42, 'Player 42', 'Iron IV', 0, 'Top', 'ADC', third_role='Jungle')
        self.assertIn('Signup complete', owner.followup.send.call_args.args[0])
        self.namespace['bot'].dispatch.assert_called_once_with('signup_saved', 42)

    async def test_test_launcher_uses_shared_selects_without_player_writes(self):
        click = self.interaction(42)
        save = AsyncMock()
        check = AsyncMock(return_value=True)
        await self.namespace["open_signup"](click, 42, test_save=save, test_check=check)
        view = click.response.send_message.call_args.kwargs["view"]
        self.addCleanup(view.stop)
        self.assertIn("TEST MODE", click.response.send_message.call_args.kwargs["view"]._presentation["embed"].title)
        await self.select(view, 0, "Mid", self.interaction(42))
        await self.select(view, 2, "Jungle", self.interaction(42))
        final = self.interaction(42)
        await self.select(view, 1, "ADC", final)
        save.assert_not_awaited()
        await view.save_choices.callback(final)
        save.assert_awaited_once_with(final, "Mid", "ADC", "Jungle")
        self.namespace["save_player"].assert_not_called()
        self.namespace["sync_member_rank_role"].assert_not_awaited()
        self.namespace["sync_member_primary_queue_role"].assert_not_awaited()
        self.namespace["bot"].dispatch.assert_not_called()
        check.return_value = False
        await self.select(view, 1, "Top", self.interaction(42))
        self.assertEqual(view.signup_data["secondary_role"], "ADC")

    async def test_concurrent_saves_keep_discord_side_effects_in_write_order(self):
        first_sync = asyncio.Event()
        finish_sync = asyncio.Event()

        async def sync_primary(member, primary):
            if primary == 'Top':
                first_sync.set()
                await finish_sync.wait()
            return True

        self.namespace['save_player'].side_effect = [(True, 0), (False, 1700)]
        self.namespace['sync_member_primary_queue_role'].side_effect = sync_primary
        member = self.interaction(42).user
        save = self.namespace['save_signup_preferences']
        first = asyncio.create_task(save(member, 'Top', 'ADC', 'Support'))
        await first_sync.wait()
        second = asyncio.create_task(save(member, 'Mid', 'ADC', 'Support'))
        await asyncio.sleep(0)
        calls_before_release = self.namespace['save_player'].call_count
        finish_sync.set()
        self.assertEqual(await asyncio.gather(first, second), [(True, 0, True), (False, 1700, True)])
        self.assertEqual(calls_before_release, 1)


class SignupSQLCursor(sqlite3.Cursor):
    def execute(self, sql, parameters=()):
        return super().execute(sql.replace('%s', '?'), parameters)


class SignupSQLConnection(sqlite3.Connection):
    def cursor(self):
        return super().cursor(factory=SignupSQLCursor)

    def __exit__(self, *args):
        try:
            return super().__exit__(*args)
        finally:
            self.close()


class SignupStorageTests(unittest.TestCase):
    def test_concurrent_registration_and_existing_player_data(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'signup.db'

            def connect():
                return sqlite3.connect(path, factory=SignupSQLConnection)

            with connect() as conn:
                conn.executescript('''
                    CREATE TABLE players (
                        discord_id INTEGER PRIMARY KEY, name TEXT, rank TEXT, rating INTEGER,
                        top_rating INTEGER, jungle_rating INTEGER, mid_rating INTEGER,
                        adc_rating INTEGER, support_rating INTEGER, primary_role TEXT,
                        secondary_role TEXT, avoided_role TEXT, streak INTEGER,
                        wins INTEGER DEFAULT 0, losses INTEGER DEFAULT 0,
                        season_rating_change INTEGER DEFAULT 0, coins INTEGER DEFAULT 0
                    );
                    CREATE TABLE mayram_players (discord_id INTEGER PRIMARY KEY, name TEXT, rating INTEGER DEFAULT 1000);
                ''')

            barrier = Barrier(2, timeout=5)

            def signup(primary):
                barrier.wait()
                return database.save_player(42, 'Player', 'Iron IV', 0, primary, 'ADC')

            with patch('database.connect', connect), ThreadPoolExecutor(max_workers=2) as pool:
                self.assertCountEqual(pool.map(signup, ('Top', 'Mid')), [(True, 0), (False, 0)])

            with connect() as conn:
                self.assertEqual(conn.execute('SELECT count(*) FROM players').fetchone(), (1,))
                conn.execute('''UPDATE players SET rank = 'Gold II', top_rating = 1800, jungle_rating = 1600,
                             mid_rating = 1750, adc_rating = 1400, support_rating = 1200,
                             season_rating_change = 200, wins = 8, losses = 3, streak = 2, coins = 75''')
                conn.execute('UPDATE mayram_players SET rating = 1350')

            with patch('database.connect', connect):
                self.assertEqual(database.save_player(42, 'Other', 'Iron IV', 0, 'Fill', 'Mid', 'Jungle'), (False, 1650))

            with connect() as conn:
                self.assertEqual(conn.execute('SELECT * FROM players').fetchone(),
                                 (42, 'Player', 'Gold II', 1650, 1800, 1600, 1750, 1400, 1200,
                                  'Fill', 'Mid', 'Jungle', 2, 8, 3, 200, 75))
                self.assertEqual(conn.execute('SELECT * FROM mayram_players').fetchall(), [(42, 'Player', 1350)])
                conn.execute("ALTER TABLE players ADD COLUMN third_role TEXT")
            with patch("database.connect", connect):
                self.assertIsNone(database.get_player(42)["third_role"])
                self.assertEqual(database.save_player(42, "Other", "Iron IV", 0, "Mid", "ADC",
                                                      third_role="Jungle"), (False, 1595))
                player = database.get_player(42)
                self.assertEqual(player["avoided_role"], "None")
                self.assertEqual(player["third_role"], "Jungle")
                self.assertEqual(player["role_ratings"]["Jungle"], 1600)
                self.assertEqual((player["wins"], player["losses"], player["coins"]), (8,3,75))
