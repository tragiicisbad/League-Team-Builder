"""Exercise the real rating and undo SQL with an isolated in-memory ledger."""
import ast
from pathlib import Path
import sqlite3
import unittest

import database


class Ledger(sqlite3.Connection):
    def cursor(self):
        return super().cursor(factory=Cursor)

    def execute(self, sql, args=()):
        return self.cursor().execute(sql, args)


class Cursor(sqlite3.Cursor):
    def execute(self, sql, args=()):
        return super().execute(sql.replace("%s", "?").replace(" FOR UPDATE", ""), args)


class LaneStreaks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Import only these two functions, without starting a Discord client.
        tree = ast.parse(Path(database.__file__).with_name("bot.py").read_text(encoding="utf-8"))
        tree.body = [f for f in tree.body if isinstance(f, ast.FunctionDef)
                     and f.name in {"role_column", "rollback_player_match_update"}]
        scope = {}
        exec(compile(tree, "bot.py", "exec"), scope)
        cls.undo = staticmethod(scope["rollback_player_match_update"])

    def setUp(self):
        self.db = sqlite3.connect(":memory:", factory=Ledger)
        self.addCleanup(self.db.close)
        self.db.create_function("GREATEST", 2, max)
        columns = ["rating", "wins", "losses", "streak", "season_best_win_streak",
                   "season_best_loss_streak", "season_rating_change"]
        columns.extend(f"{role}_{suffix}" for role in ("top", "jungle", "mid", "adc", "support")
                       for suffix in ("rating", "streak"))
        self.db.execute("CREATE TABLE players (discord_id INTEGER PRIMARY KEY, " +
                        ", ".join(f"{name} INTEGER DEFAULT 0" for name in columns) + ")")
        self.db.execute("INSERT INTO players (discord_id) VALUES (1), (2)")

    def play(self, role, win=True, uid=1):
        self.change = dict(discord_id=uid, assigned_role=role, wins_delta=-int(win),
                           losses_delta=-int(not win))
        delta, _ = database.update_player_after_match(uid, role, won=win, transaction=self.db,
                                                     previous=self.change)
        self.change["role_rating_delta"] = -delta
        return delta

    def test_interleaved_results(self):
        games = [("Mid", True), ("Top", True), ("Support", True), ("Mid", True),
                 ("Top", False), ("Mid", True)]
        self.assertEqual([self.play(*g) for g in games], [30, 30, 30, 35, -30, 40])
        self.assertEqual(self.db.execute("""SELECT mid_rating,top_rating,support_rating,
            mid_streak,top_streak,support_streak,streak,season_best_win_streak,
            season_best_loss_streak,season_rating_change FROM players WHERE discord_id=1""").fetchone(),
            (105, 0, 30, 3, -1, 1, 1, 4, 1, 135))

    def test_caps_reversals_and_player_isolation(self):
        for won, sign in ((True, 1), (False, -1)):
            for n in (30, 35, 40, 45, 50, 50):
                self.assertEqual(self.play("ADC", won), sign * n)
                self.assertEqual(self.play("Jungle", not won), -sign * n)
            self.assertEqual(self.play("ADC", won, uid=2), sign * 30)

    def test_undo_restores_both_streaks(self):
        self.play("Mid")
        self.play("Support", False)
        def state():
            # The caller recomputes overall rating from preferences after rollback.
            return self.db.execute("""SELECT mid_rating, support_rating, wins, losses,
                streak, mid_streak, support_streak, season_rating_change,
                season_best_win_streak, season_best_loss_streak FROM players WHERE discord_id=1""").fetchone()
        before = state()
        self.assertEqual(self.play("Mid", False), -30)
        self.undo(self.db, **self.change)
        self.assertEqual(state(), before)
        self.assertEqual(self.play("Mid"), 35)

    def test_existing_global_record_is_not_inherited(self):
        self.db.execute("UPDATE players SET streak=8, season_best_win_streak=8")
        self.assertEqual(self.play("Top"), 30)
        self.assertEqual(self.db.execute("SELECT streak FROM players WHERE discord_id=1").fetchone(), (9,))

    def test_rollover_clears_every_lane(self):
        from unittest.mock import Mock
        for role in ("Top", "Jungle", "Mid", "ADC", "Support"):
            self.play(role)
        conn = Mock()
        cursor = conn.cursor.return_value
        cursor.rowcount = 1
        database._archive_season(conn, "Example", None, [{"uid": 1, "after": [1000] * 6}])
        sql, values = cursor.executemany.call_args.args
        self.db.execute(sql, values[0])
        self.assertEqual(self.db.execute("""SELECT top_streak,jungle_streak,mid_streak,
            adc_streak,support_streak,streak,season_rating_change FROM players WHERE discord_id=1"""
        ).fetchone(), (0,) * 7)
