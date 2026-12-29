"""Compare the reprice to running the game's normal writer with the true winner."""
import json
import sqlite3
import unittest

import database
import rating_correction as rc
from pcl_ratings import ROLES


class Cursor(sqlite3.Cursor):
    def execute(self, sql, args=()):
        return super().execute(sql.replace("%s", "?").replace(" FOR UPDATE", ""), args)


class Ledger(sqlite3.Connection):
    autocommit = False

    def cursor(self):
        return super().cursor(factory=Cursor)

    def execute(self, sql, args=()):
        if "discord_id=ANY(" in sql:
            sql = sql.replace("discord_id=ANY(%s::bigint[])", "discord_id IN (" + ",".join("?" * 10) + ")")
            args = args[0]
        if "relationship_ids &&" in sql:
            sql = sql.replace("WHERE relationship_ids && %s::bigint[]", "")
            args = ()
        return self.cursor().execute(sql, args)


def preferences(uid):
    if uid % 5 == 1:
        return ["Fill", "Top", "Jungle"]
    i = (uid - 1) % 5
    return [ROLES[(i + step) % 5] for step in (0, 1, 2)]


def ledger():
    sqlite3.register_converter("PCLJSON", json.loads)
    sqlite3.register_converter("PCLFLAG", lambda raw: bool(int(raw)))
    db = sqlite3.connect(":memory:", factory=Ledger, detect_types=sqlite3.PARSE_DECLTYPES)
    db.create_function("GREATEST", 2, max)
    counters = ["wins", "losses", "streak", "season_best_win_streak", "season_best_loss_streak", "season_rating_change"]
    counters.extend(lane.lower() + "_streak" for lane in ROLES)
    db.execute("CREATE TABLE players(discord_id INTEGER PRIMARY KEY, rating INT, top_rating INT, jungle_rating INT, "
               "mid_rating INT, adc_rating INT, support_rating INT, primary_role TEXT, secondary_role TEXT, "
               "third_role TEXT, " + ",".join(k + " INT DEFAULT 0" for k in counters) + ")")
    db.execute("CREATE TABLE matches(id INTEGER PRIMARY KEY,winner TEXT,relationship_ids PCLJSON, "
               "relationship_roles PCLJSON,match_snapshot PCLJSON,result_message_id INTEGER)")
    db.execute("CREATE TABLE title_seasons(streaks_complete PCLFLAG,finalized INT)")
    db.execute("INSERT INTO title_seasons VALUES (1,NULL)")
    for uid in range(1, 11):
        db.execute("""INSERT INTO players(discord_id,rating,top_rating,jungle_rating,mid_rating,adc_rating,
                    support_rating,primary_role,secondary_role,third_role) VALUES (?,2395,2395,2395,2395,2395,2395,?,?,?)""",
                   (uid, *preferences(uid)))
    return db


IDS = list(range(1, 11))


def game(db, mid, winner, *, rotate=False, tracked=True):
    lanes = (ROLES[1:] + ROLES[:1] if rotate else ROLES) * 2
    before = rc._players(db, IDS, "")
    snapshot = {"roster": [dict(player=uid, preferences=row["prefs"], role_ratings=row["ratings"])
                            for uid, row in before.items()]}
    db.execute("INSERT INTO matches VALUES (?,?,?,?,?,NULL)",
               (mid, winner, json.dumps(IDS), json.dumps(lanes), json.dumps(snapshot) if tracked else None))
    changes = []
    for i, (uid, lane) in enumerate(zip(IDS, lanes)):
        won = (i < 5) == (winner == "blue")
        row = dict(discord_id=uid, assigned_role=lane, wins_delta=-int(won), losses_delta=-int(not won))
        delta, _ = database.update_player_after_match(uid, lane, won=won, transaction=db, previous=row)
        row["role_rating_delta"] = -delta
        scores = before[uid]["ratings"]
        scores[lane] += delta
        db.execute("UPDATE players SET rating=? WHERE discord_id=?", (rc._overall(scores, preferences(uid)), uid))
        changes.append(row)
    return changes


def players(db):
    return db.execute("SELECT * FROM players ORDER BY discord_id").fetchall()


class Reprice(unittest.TestCase):
    def setUp(self):
        self.db, self.truth = ledger(), ledger()
        self.addCleanup(self.db.close)
        self.addCleanup(self.truth.close)

    def test_receipt_is_equivalent_to_correct_scoring(self):
        for db in (self.db, self.truth):
            for i in range(1, 8):
                game(db, i, "blue", rotate=i == 6)
        changes = game(self.db, 8, "red")
        game(self.truth, 8, "blue")
        rc.capture(self.db, changes)
        saved = json.loads(json.dumps(changes))
        original = players(self.db)
        preview = rc.plan(self.db, 8, "blue", saved)
        self.assertEqual(original, players(self.db))
        self.assertEqual(preview[0]["old_delta"], -30)
        self.assertEqual(preview[0]["delta"], 50)
        self.assertEqual(preview[-1]["delta"], -50)
        self.assertEqual(preview, rc.apply(self.db, 8, "blue", saved))
        self.assertEqual(players(self.db), players(self.truth))
        with self.assertRaises(ValueError):
            rc.apply(self.db, 8, "blue", saved)

    def test_full_history_matches_writer_and_reverses_promotion(self):
        game(self.db, 1, "red")
        game(self.truth, 1, "blue")
        results = rc.apply(self.db, 1, "blue")
        self.assertEqual(players(self.db), players(self.truth))
        self.assertEqual(results[0]["previous_rank"], "Emerald I")
        self.assertEqual(results[0]["rank"], "Diamond IV")
        self.assertEqual(results[-1]["rank"], "Emerald I")
        self.assertEqual(results[-1]["evidence"], "reconciled_history")

    def test_full_history_after_streak_reversal(self):
        for db in (self.db, self.truth):
            game(db, 1, "red")
            game(db, 2, "red")
            game(db, 3, "blue", rotate=True)
        game(self.db, 4, "blue")
        game(self.truth, 4, "red")
        self.assertEqual(rc.apply(self.db, 4, "red")[0]["delta"], -40)
        self.assertEqual(players(self.db), players(self.truth))

    def test_ambiguous_start_of_role_bonuses_requires_receipt(self):
        game(self.db, 1, "blue", tracked=False)
        receipt = game(self.db, 2, "red")
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            rc.plan(self.db, 2, "blue")
        self.assertEqual(rc.plan(self.db, 2, "blue", receipt)[0]["delta"], 35)

    def test_matching_lane_window_corroborates_pre_snapshot_game(self):
        from unittest.mock import patch
        game(self.db, 1, "blue", tracked=False)
        game(self.db, 2, "red")
        with patch.object(rc, "_coverage", return_value=({1}, {1})) as coverage:
            self.assertEqual(rc.plan(self.db, 2, "blue", guild=42)[0]["delta"], 35)
            coverage.assert_called_once_with(self.db, 42)

    def test_partial_peak_coverage(self):
        game(self.db, 1, "red")
        game(self.db, 2, "red")
        self.db.execute("UPDATE title_seasons SET streaks_complete=0")
        with self.assertRaisesRegex(ValueError, "peak"):
            rc.plan(self.db, 2, "blue")

    def test_unambiguous_suffix_with_partial_early_native_coverage(self):
        for db in (self.db, self.truth):
            for mid, won in enumerate(("red", "blue", "blue", "red", "red"), 1):
                game(db, mid, won)
            db.execute("UPDATE matches SET relationship_ids=NULL WHERE id=1")
            db.execute("UPDATE title_seasons SET streaks_complete=0")
        game(self.db, 6, "blue")
        game(self.truth, 6, "red")
        self.assertEqual(rc.apply(self.db, 6, "red")[0]["delta"], -40)
        self.assertEqual(players(self.db), players(self.truth))

    def test_early_native_gap_cannot_be_guessed_as_first_game(self):
        game(self.db, 1, "red")
        self.db.execute("UPDATE matches SET relationship_ids=NULL WHERE id=1")
        game(self.db, 2, "blue")
        with self.assertRaisesRegex(ValueError, "overall streak"):
            rc.plan(self.db, 2, "red")

    def test_stale_snapshots_and_receipts_abort_before_first_player_update(self):
        changes = rc.capture(self.db, game(self.db, 1, "red"))
        self.db.execute("UPDATE players SET support_rating=2401 WHERE discord_id=10")
        before = players(self.db)
        for receipt in (None, changes, [], changes[:-1]):
            with self.assertRaises(ValueError):
                rc.apply(self.db, 1, "blue", receipt)
            self.assertEqual(players(self.db), before)

    def test_contradictory_global_streak_does_not_override_lane_evidence(self):
        game(self.db, 1, "blue")
        game(self.db, 2, "red")
        self.db.execute("UPDATE players SET streak=-2,season_best_loss_streak=2 WHERE discord_id=1")
        with self.assertRaisesRegex(ValueError, "overall streak"):
            rc.plan(self.db, 2, "blue")

    def test_partial_or_inconsistent_history_is_refused(self):
        game(self.db, 1, "red")
        self.db.execute("UPDATE players SET losses=losses+1 WHERE discord_id=7")
        with self.assertRaisesRegex(ValueError, "wins and losses"):
            rc.plan(self.db, 1, "blue")

    def test_newer_game_same_winner_or_autocommit_rejected(self):
        game(self.db, 1, "red")
        game(self.db, 2, "blue")
        with self.assertRaises(ValueError):
            rc.apply(self.db, 1, "blue")
        with self.assertRaises(ValueError):
            rc.apply(self.db, 2, "blue")
        self.db.autocommit = True
        with self.assertRaisesRegex(ValueError, "transaction"):
            rc.apply(self.db, 2, "red")

    def test_caller_can_rollback_all_updates(self):
        game(self.db, 1, "red")
        self.db.commit()
        original = players(self.db)
        rc.apply(self.db, 1, "blue")
        self.db.rollback()
        self.assertEqual(players(self.db), original)
