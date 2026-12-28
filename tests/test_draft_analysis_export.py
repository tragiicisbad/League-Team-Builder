import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import captain_standings
import draft_analysis_export as export
from pcl_ratings import ROLES


def row(index=1):
    return dict(id=index, post=1555555555555555000 + 20 * index, winner="red",
                blue_rating=5000, red_rating=5500, mode="captains",
                ids=list(range(88888881001, 88888881011)), lanes=ROLES * 2,
                pair=None, blue=None, red=None, record=None, series=None,
                facts=None, observations=None)


def tracked():
    game = row()
    ids = game["ids"]
    game["pair"] = [ids[0], ids[5]]
    roster = [dict(player=uid, preferences=[role, "Fill", None],
                   role_ratings={r: 1000 + 100 * (i // 5) for r in ROLES},
                   solo_rank="Diamond IV", side="blue" if i < 5 else "red", role=role)
              for i, (uid, role) in enumerate(zip(ids, game["lanes"]))]
    picks = [dict(slot=i+1, side=roster[j]["side"], player=ids[j],
                  automatic=i == 7, decision=min(i+1, 7))
             for i, j in enumerate((6, 1, 2, 7, 8, 3, 4, 9))]
    game["record"] = dict(version=1, kind="draft", game_number=99, captains=game["pair"],
                          first_pick_side="red", priority_captain=ids[0],
                          first_pick_captain=ids[5], picks=picks, roster=roster,
                          lineup_changed=False)
    return game


class ExportTest(unittest.TestCase):
    def test_read_only_even_on_pre_migration_snapshot(self):
        db = MagicMock()
        cursor = db.cursor.return_value.__enter__.return_value
        cursor.execute.return_value.fetchall.return_value = [row()]
        self.assertEqual(export.fetch(db), [row()])
        sql = [call.args[0] for call in cursor.execute.call_args_list]
        self.assertIn("REPEATABLE READ READ ONLY", sql[0])
        self.assertIn("to_jsonb(m)->'draft_record'", sql[-1])
        self.assertIn("season=t.id", sql[-1])
        cursor.execute.return_value.fetchone.return_value = None
        with self.assertRaises(ValueError):
            export.fetch(db)

    def test_legacy_no_inference_verified_only_with_proof(self):
        game = row()
        game.update(blue=json.dumps([f"{r}: Blue{i}" for i, r in enumerate(ROLES)]),
                    red=json.dumps([f"{r}: Red{i}" for i, r in enumerate(ROLES)]))
        matches, players, picks, _ = export.convert([game])
        self.assertEqual(len(players), 10)
        self.assertFalse(picks)
        self.assertNotIn("CaptainEvidence", matches[0])
        self.assertNotIn("FirstPickSide", matches[0])
        self.assertTrue(all(p["preMMR"] is None and p["currentPrimary"] is None for p in players))
        digest = hashlib.sha256(f"{game['post']}|Blue3|Red2".encode()).hexdigest()
        with patch.object(captain_standings, "CONFIRMED", {digest}):
            matches, players, _, _ = export.convert([game])
            self.assertEqual(matches[0]["CaptainEvidence"], "verified")
            self.assertEqual(matches[0]["RedCaptain"], players[7]["player"])
            self.assertNotIn("FirstPickSide", matches[0])
            game["pair"] = game["ids"][:2]
            self.assertNotIn("CaptainEvidence", export.convert([game])[0][0])

    def test_series_captains_require_the_exact_roles_and_no_conflicting_pair(self):
        game = row()
        teams = [[uid, role, i in (2, 7)] for i, (uid, role) in enumerate(zip(game["ids"], game["lanes"]))]
        game["series"] = [dict(mode="captains", winner="red", teams=teams, games=[44])]
        matches, players, _, _ = export.convert([game])
        self.assertEqual(matches[0]["CaptainSource"], "series")
        self.assertEqual(matches[0]["BlueCaptain"], players[2]["player"])
        self.assertNotIn("FirstPickSide", matches[0])
        game["pair"] = [game["ids"][0], game["ids"][5]]
        self.assertEqual(export.convert([game])[0][0]["CaptainSource"], "conflict")
        game["pair"] = None
        teams[2][1] = "Top"
        self.assertIsNone(export.convert([game])[0][0]["CaptainSource"])

    def test_exact_anchor_and_distinct_rematches(self):
        games = [row(i) for i in range(6)]
        games[0]["post"] = None
        games[1]["series"] = [dict(mid=123, mode="captains", winner="red", games=[43])]
        games[2]["series"] = [dict(mode="captains", winner="red", games=[43, 44], parent=1)]
        games[3]["record"] = dict(version=1, kind="rematch")
        games[4]["mode"] = "open"
        games[5]["mode"] = "unknown"
        matches, players, _, counts = export.convert(games[::-1], after_post=123)
        self.assertEqual(counts["missing_post_unplaced"], 1)
        self.assertEqual(counts["through_anchor"], 1)
        self.assertEqual(counts["rematch"], 2)
        self.assertEqual(counts["unclassified_or_other_mode"], 1)
        self.assertEqual([g["Mode"] for g in matches], ["Open"])
        self.assertEqual(len(players), 10)
        self.assertEqual(export.convert(games, games[1]["post"])[0], matches)
        with self.assertRaises(ValueError):
            export.convert(games, 456)
        with self.assertRaises(ValueError):
            export.convert(games + [games[1]], 123)

    def test_explicit_utc_cutoff_requires_all_original_results_and_reports_exclusions(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "original.csv"
            source.write_text("Mode,Winner,BlueMMR,RedMMR\nDraft,Red,5000,5500\n" +
                              "Draft,Red,5000,5500\nOpen,Red,5000,5500\n")
            games = [row(i) for i in range(5)]
            for i, g in enumerate(games):
                g["post"] += i << 22
            games[2]["mode"] = "open"
            games[4]["mode"] = "emerald"
            cutoff = export.post_time(games[2]["post"]).isoformat().replace("+00:00", "Z")
            matches, _, _, counts = export.convert(games, after_utc=cutoff, original=source)
            self.assertEqual([m["Mode"] for m in matches], ["Draft", "Emerald"])
            self.assertEqual(counts["original_signatures_checked"], 3)
            self.assertEqual(counts["modes"]["Draft"]["through_anchor"], 2)
            self.assertEqual(counts["modes"]["Open"]["through_anchor"], 1)
            self.assertEqual(counts["modes"]["Draft"]["included"], 1)
            self.assertEqual(counts["modes"]["Emerald"]["included"], 1)
            with self.assertRaises(ValueError):
                export.convert(games[1:], after_utc=cutoff, original=source)
            extra = dict(row(), post=games[0]["post"]-1)
            with self.assertRaises(ValueError):
                export.convert([extra]+games, after_utc=cutoff, original=source)
            with self.assertRaises(ValueError):
                export.convert(games, after_utc=cutoff)
            with self.assertRaises(ValueError):
                export.convert(games, after_utc=cutoff[:-1], original=source)

    def test_observations_require_matched_roles_outcome_and_sums(self):
        game = row()
        game["observations"] = {str(uid): [role, i >= 5, [500] + [1000 + 100 * (i//5)] * 5]
                                for i, (uid, role) in enumerate(zip(game["ids"], game["lanes"]))}
        matches, players, _, _ = export.convert([game])
        self.assertEqual(matches[0]["RatingEvidence"], "wrapped")
        self.assertEqual(players[9]["RoleMatrixSource"], "wrapped")
        self.assertEqual(players[9]["TopMMR"], 1100)
        self.assertIsNone(players[9]["currentPrimary"])
        game["red_rating"] -= 1
        matches, players, _, _ = export.convert([game])
        self.assertEqual(matches[0]["RatingEvidence"], "conflict")
        self.assertTrue(all(p["preMMR"] is None for p in players))
        game["observations"][str(game["ids"][0])][1] = True
        self.assertEqual(export.convert([game])[0][0]["RatingEvidence"], "unknown")
        game["lanes"] = ["Mid"] * 10
        self.assertEqual(export.convert([game])[1], [])

    def test_community_assignment_does_not_invent_a_role(self):
        game = row()
        game["facts"] = [dict(ids=game["ids"], mode=game["mode"], winner=game["winner"],
                              blue=5000, red=5500, assignments=["Secondary"]*10,
                              lanes=[[r, 1000+i//5*100] for i, r in enumerate(game["lanes"])])]
        matches, players, _, _ = export.convert([game])
        self.assertEqual(matches[0]["RatingEvidence"], "community")
        self.assertEqual(players[4]["Assignment"], "Secondary")
        self.assertIsNone(players[4]["currentPrimary"])
        game["facts"] *= 2
        self.assertEqual(export.convert([game])[0][0]["RatingEvidence"], "unknown")

    def test_real_order_preserves_automatic_slots_and_side_choice(self):
        game = tracked()
        matches, players, picks, _ = export.convert([game])
        self.assertEqual(matches[0]["FirstPickSide"], "Red")
        self.assertEqual(matches[0]["PriorityCaptain"], players[0]["player"])
        self.assertEqual(matches[0]["FirstPickCaptain"], players[5]["player"])
        self.assertEqual(players[5]["preMMR"], 1100)
        self.assertEqual(players[5]["RoleMatrixSource"], "draft")
        self.assertEqual(players[5]["JungleMMR"], 1100)
        self.assertEqual(players[5]["currentSolo"], "Diamond IV")
        self.assertEqual(len(picks), 8)
        self.assertEqual(picks[-1]["Decision"], 7)
        self.assertTrue(picks[-1]["Automatic"])
        game["record"]["lineup_changed"] = True
        matches, _, picks, _ = export.convert([game])
        self.assertNotIn("FirstPickSide", matches[0])
        self.assertEqual(len(picks), 8)
        game["record"]["picks"] = None
        self.assertFalse(export.convert([game])[2])

    def test_evidence_totals_separate_missing_swapped_and_fresh(self):
        first, swapped, legacy = tracked(), tracked(), row(3)
        swapped.update(id=2, post=first["post"]+1)
        swapped["record"]["lineup_changed"] = True
        counts = export.convert([first, swapped, legacy])[-1]["draft_evidence"]
        self.assertEqual(counts, dict(included=3, recorded_pairs=2, reviewed_pairs=0,
                         unknown_or_conflicting_pairs=1, direct_first_side=2, scorable_first_side=1,
                         complete_orders=2, changed_lineup=1, unknown_series_status=1))

    def test_timing_is_report_only_and_requires_a_trustworthy_pair_of_timestamps(self):
        game = tracked()
        start = export.datetime.fromisoformat(export.convert([game])[0][0]["PostedUTC"])
        from datetime import timedelta
        game["record"]["reported_at"] = (start + timedelta(minutes=31)).isoformat()
        result = export.convert([game])[0][0]
        self.assertEqual(result["ReportIntervalMinutes"], 31)
        self.assertNotIn("CardMinutes", result)
        for stamp in ("bad", (start - timedelta(minutes=1)).isoformat(), "2027-01-01T02:16"):
            game["record"]["reported_at"] = stamp
            self.assertNotIn("ReportIntervalMinutes", export.convert([game])[0][0])

    def test_swapped_captains_keep_original_allocations_but_are_not_scored(self):
        game = tracked()
        game["ids"][0], game["ids"][5] = game["ids"][5], game["ids"][0]
        game["pair"] = game["pair"][::-1]
        matches, players, picks, _ = export.convert([game])
        draft = matches[0]
        self.assertTrue(draft["LineupChanged"])
        self.assertNotIn("FirstPickSide", draft)
        self.assertEqual(draft["FirstPickCaptain"], draft["BlueCaptain"])
        self.assertEqual(draft["OriginalRedCaptain"], draft["BlueCaptain"])
        self.assertEqual(draft["DraftFirstSide"], "Red")
        self.assertEqual(players[0]["DraftSide"], "Red")
        self.assertEqual(len(picks), 8)

    def test_old_checkpoint_retains_direct_choice_without_fabricating_a_lineup(self):
        game = tracked()
        game["record"].update(roster=None, picks=None, lineup_changed=None)
        matches, _, picks, _ = export.convert([game])
        self.assertEqual(matches[0]["DraftFirstSide"], "Red")
        self.assertNotIn("FirstPickEvidence", matches[0])
        self.assertNotIn("LineupChanged", matches[0])
        self.assertFalse(picks)

    def test_output_pseudonyms_and_no_overwrite(self):
        game = tracked()
        game["record"]["roster"][0]["solo_rank"] = "=SUM(A1)"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "private"
            export.write(path, export.convert([game]))
            with self.assertRaises(FileExistsError):
                export.write(path, export.convert([game]))
            all_text = "".join(p.read_text(encoding="utf-8") for p in path.iterdir())
            self.assertNotIn("=SUM", all_text)
            self.assertNotIn(str(game["post"]), all_text)
            for uid in game["ids"]:
                self.assertNotIn(str(uid), all_text)
            players, picks = [list(csv.DictReader((path / f"{name}.csv").read_text().splitlines()))
                              for name in ("players", "picks")]
            self.assertEqual(picks[0]["Player"], players[6]["player"])
