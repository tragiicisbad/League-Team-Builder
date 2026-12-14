import ast
from pathlib import Path
import unittest
from unittest.mock import patch, Mock
import mayram_ratings
import database


class MayramRatingsTests(unittest.TestCase):
    def test_legacy_schema_adds_streak_and_name_default_without_dropping_data(self):
        executor = Mock()
        database.ensure_mayram_schema(executor)
        statements = [call.args[0] for call in executor.execute.call_args_list]
        self.assertIn('ALTER TABLE mayram_players ADD COLUMN IF NOT EXISTS streak INTEGER NOT NULL DEFAULT 0',statements)
        self.assertIn("ALTER TABLE mayram_players ALTER COLUMN name SET DEFAULT 'Player'",statements)
        self.assertFalse(any('DROP ' in sql or 'DELETE ' in sql for sql in statements))

    def test_signup_assigns_default_without_resetting_existing_mayram_rating(self):
        with patch('database.connect') as connect:
            transaction = connect.return_value.__enter__.return_value
            cursor = transaction.cursor.return_value
            cursor.rowcount = 1
            database.save_player(42,'Player','Iron IV',0,'Top','Mid')
            cursor.execute.assert_any_call('INSERT INTO mayram_players (discord_id,name) VALUES (%s,%s) ON CONFLICT (discord_id) DO UPDATE SET name=EXCLUDED.name',(42,'Player'))
            connect.return_value.__exit__.assert_called_once_with(None, None, None)

    def test_starting_rating_reset_runs_only_once(self):
        for marker, expected in [(('starting_rating_1000_v1',),True),(None,False)]:
            with self.subTest(marker=marker), patch('mayram_ratings.connect') as connect:
                conn = connect.return_value.__enter__.return_value
                conn.execute.return_value.fetchone.return_value = marker
                mayram_ratings.setup()
                statements = [call.args[0] for call in conn.execute.call_args_list]
                self.assertEqual('UPDATE mayram_players SET rating=1000' in statements,expected)

    def setUp(self):
        tree = ast.parse(Path('bot.py').read_text(encoding='utf-8'))
        function = next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name == 'calculate_streak_rating_change')
        namespace = {}
        exec(compile(ast.Module(body=[function],type_ignores=[]),'bot.py','exec'),namespace)
        self.change = namespace['calculate_streak_rating_change']

    def test_same_streak_formula_as_normal(self):
        self.assertEqual(mayram_ratings.next_result(1000,0,True,self.change),(1030,1))
        self.assertEqual(mayram_ratings.next_result(1030,1,True,self.change),(1065,2))
        self.assertEqual(mayram_ratings.next_result(1000,-2,False,self.change),(960,-3))
        self.assertEqual(mayram_ratings.next_result(1000,20,True,self.change),(1050,21))
        self.assertEqual(mayram_ratings.next_result(1000,-20,False,self.change),(950,-21))

    def test_streak_reversal_and_floor(self):
        self.assertEqual(mayram_ratings.next_result(1000,4,False,self.change),(970,-1))
        self.assertEqual(mayram_ratings.next_result(1000,-4,True,self.change),(1030,1))
        self.assertEqual(mayram_ratings.next_result(10,-4,False,self.change),(0,-5))

    def test_new_player_defaults_to_1000(self):
        with patch('mayram_ratings.connect') as connect:
            connect.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = None
            self.assertEqual(mayram_ratings.get_rating(42),{'rating':1000,'wins':0,'losses':0,'streak':0})

    def test_duplicate_result_does_not_update_players(self):
        with patch('mayram_ratings.connect') as connect:
            conn = connect.return_value.__enter__.return_value
            conn.execute.return_value.fetchone.side_effect = [None,('blue','[]')]
            self.assertEqual(mayram_ratings.record(123,list(range(5)),list(range(5,10)),'blue',self.change),[])
            self.assertEqual(conn.execute.call_count,2)

    def test_invalid_roster_does_not_touch_database(self):
        with patch('mayram_ratings.connect') as connect:
            with self.assertRaises(ValueError):
                mayram_ratings.record(123,list(range(5)),list(range(5)),'blue',self.change)
            connect.assert_not_called()
