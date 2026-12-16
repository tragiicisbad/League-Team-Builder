import hashlib
import unittest
from unittest.mock import Mock, patch

import captain_standings as cs
import database
import public_player


class CaptainStats(unittest.TestCase):
    def test_equal_start_reversal_and_rollback(self):
        results = [([1, 6], "blue"), ([1, 6], "red")]
        one = cs.replay(results[:1])
        self.assertEqual((one[1].rating, one[6].rating), (1030, 970))
        both = cs.replay(results)
        self.assertEqual((both[1].rating, both[6].rating), (1000, 1000))
        self.assertEqual(both[6].stats()["rate"], 50)
        self.assertEqual(cs.replay(results[:1]), one)
        self.assertEqual(cs.replay([])[1].stats(), dict(rating=1000, streak=0, wins=0, losses=0, games=0, rate=None))

    def test_captain_streaks_match_lane_deltas_and_reset_independently(self):
        games = []
        expected = 1000
        for index, delta in enumerate((30, 35, 40, 45, 50, 50), 1):
            games.append(([1, 2], "blue"))
            expected += delta
            rows = cs.replay(games)
            self.assertEqual((rows[1].rating, rows[2].rating), (expected, 2000 - expected))
            self.assertEqual((rows[1].streak, rows[2].streak), (index, -index))
        results = cs.replay(games + [([3, 4], "blue"), ([1, 5], "red")])
        self.assertEqual((results[1].rating, results[1].streak), (expected - 30, -1))
        self.assertEqual((results[5].rating, results[5].streak), (1030, 1))
        self.assertEqual(results[2].streak, -6)
        self.assertEqual(cs.replay(games)[1].streak, 6)
        self.assertEqual(cs.replay([])[1].streak, 0)

    def test_save_captains_only_when_confirmed_on_distinct_sides(self):
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = (42,)
        team = [dict(discord_id=i, draft_captain=i in (4, 7)) for i in range(1, 11)]

        def saved(mode):
            database.save_match("blue", ["a"] * 5, ["b"] * 5, 8000, 9000, 30,
                                assignments=team, mode=mode, transaction=conn, result_message_id=44)
            return conn.execute.call_args.args[1][-2]

        self.assertEqual(saved("captains"), [4, 7])
        self.assertIsNone(saved("open"))
        team[3], team[8] = team[8], team[3]
        self.assertIsNone(saved("captains"))
        team[6]["draft_captain"] = False
        self.assertIsNone(saved("captains"))

    def test_confirmed_evidence_only_and_no_duplicates(self):
        ids = list(range(1, 11))
        blue = ["Top: Uno", "Mid: Two", "Bot: Three", "Jungle: Four", "Support: Five"]
        red = ["Top: Six", "Mid: Seven", "Bot: Eight", "Jungle: Nine", "Support: Ten"]
        proof = hashlib.sha256(b"45|Five|Eight").hexdigest()
        row = (None, "red", 45, ids, blue, red)
        db = Mock()
        db.execute.return_value.fetchall.return_value = [
            row, row, (None, "red", 46, ids, blue, red),
            ([5, 8], "void", 47, ids, None, None),
            ([1, 2], "red", 48, ids, None, None),
            ([5, 8], "blue", 49, [900001] + ids[1:], None, None),
            ([5, 8], "blue", 50, ids, None, None)]
        with patch.object(cs, "CONFIRMED", {proof}):
            self.assertIsNone(cs.historical_pair(45, ids, ["Top: Five"] + blue[1:], red))
            self.assertIsNone(cs.historical_pair(45, ids, "not json", red))
            stats = cs.current(db)
        self.assertEqual(set(stats), {5, 8})
        self.assertEqual((stats[5].wins, stats[5].losses, stats[5].rating), (1, 1, 1000))
        self.assertIn("relationship_mode = 'captains'", db.execute.call_args.args[0])

    def test_shared_card_renders_record_without_changing_lane_rating(self):
        row = ("Test", 2000, 5, 3, 111, 222, 333, 444, 555, cs.Captain(1030, 1, 0).stats())
        html = public_player.render(row)
        for part in ("Captain MMR", "1,030", "1W", "100% WR", "555", "2000"):
            self.assertIn(part, html)
