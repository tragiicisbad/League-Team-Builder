import json
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import captain_eligibility as rules


class Participation(unittest.TestCase):
    def test_window_boundary_and_distinct_seasons(self):
        now = datetime(2026, 12, 18, 11, 30, 59)

        def game(number, minutes=0, season="Current", ids=(1, 2, 3)):
            return SimpleNamespace(number=number, season=(season, ""),
                                   played=(now - timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M"),
                                   ids=ids)

        games = [game(i) for i in range(4)] + [
            game(0), game(4, 43201), game(5, -1), None,
            game(0, 43200, "Season 1", (1, 2)), game(6, ids=(4, 4))]
        self.assertEqual(rules.classify({1: 14, 2: 15, 3: 16, 4: 18}, games, now),
                         [[2, 3, 4], [2]])

    def test_all_active_statuses_and_exclusions(self):
        from itertools import product
        for states in product(range(3), repeat=6):
            groups = [[i for i, state in enumerate(states) if state >= threshold] for threshold in (1, 2)]
            for excluded in (set(), {0, 1}, {2, 3, 4, 5}):
                expected = {i for i, state in enumerate(states) if state == 2 and i not in excluded}
                waived = len(expected) < 2
                if waived:
                    expected = set(groups[0]) - excluded
                self.assertEqual(rules.pool(groups, excluded), (expected, waived))

    def test_live_and_archived_counters_read_together(self):
        conn = MagicMock()
        conn.execute.return_value.fetchall.side_effect = [[(1, 15), (2, 14)], []]
        with patch("database.connect") as db:
            db.return_value.__enter__.return_value = conn
            self.assertEqual(rules.load([1, 2]), [[1], []])
        totals, games = conn.execute.call_args_list[1:]
        self.assertIn("season_player_history", totals.args[0])
        self.assertIn("FROM players", totals.args[0])
        self.assertEqual(totals.args[1], ([1, 2], [1, 2]))
        self.assertIn("season_match_history", games.args[0])

    def test_resolve_archived_and_live_games_with_reused_match_ids(self):
        ids = list(range(101, 111))
        side = lambda team: json.dumps([{"name": f"Player {uid}", "discord_id": uid} for uid in team])
        stamp = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d %H:%M")

        def row(number, archived, winner="blue"):
            return (number, stamp, winner, "S1" if archived else "Current season",
                    "past" if archived else "", ids, None, "open", side(ids[:5]), side(ids[5:]),
                    -number if archived else number, None, None, None)

        rows = [row(1, True), row(2, True), row(1, False), row(2, False),
                row(3, False, "pending"), row(4, False), row(4, False, "red")]
        conn = MagicMock()
        conn.execute.return_value.fetchall.side_effect = [
            [(101, 15)], rows, [(101, 15)], rows + [row(3, True)]]
        with patch("database.connect") as db:
            db.return_value.__enter__.return_value = conn
            self.assertEqual(rules.load(ids), [[101], []])
            self.assertEqual(rules.load(ids), [[101], [101]])

    def test_invalid_snapshots(self):
        for value in (None, [[0], [1]], [[1, 1], []], [[True], []], [[10], []], [[], [], []]):
            self.assertFalse(rules.valid(value, range(10)))
