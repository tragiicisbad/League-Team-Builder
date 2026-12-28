"""Integrated contract checks. All games in this file are synthetic."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import json
import unittest
from unittest.mock import patch, MagicMock

import draft_record
import draft_analysis_export as export
import match_snapshot as snap
import rating_gap_report as report
import result_votes
from test_draft_record import example
from test_draft_analysis_export import row


def teams():
    _, (blue, red) = example(88888881001, red_first=True)
    blue[0].update(community_wait=0, rating=1450, lane_cap=500)
    blue[0]["role_ratings"].update(Top=1700, Mid=0)
    blue[0][draft_record.KEY].update(captain_form=[dict(games=1, standing=1030), dict(games=2, standing=950)])
    blue[0][draft_record.KEY]["roster"][0]["rating"] = 1450
    return blue, red


def result(mode="captains", *, replay=False, twice=False, source="riot_verified", mutate=None):
    game = row()
    blue, red = teams()
    players = blue + red
    if replay:
        for p in players:
            p["series_id"] = 42
    snap.lock(blue, red, mode, parent=42 if replay else None)
    snap.panel(players, {players[0]["discord_id"]: " — [Gold IV](https://private.test/test)"})
    if twice:
        for _ in range(2):
            snap.note_swap(players, players[1]["discord_id"], players[6]["discord_id"], True)
    raw = dict(
        version=1,
        source="riot_match_v5",
        timeline="observed",
        duration_seconds=900,
        token="secret",
        players=[
            dict(
                player=p["discord_id"],
                side="blue" if i < 5 else "red",
                position=p["assigned_role"],
                kills=0,
                puuid="private-account",
                at_15=dict(timestamp_ms=900500, gold=5100 if i < 5 else 5000, xp=0, cs=100),
                at_10=dict(timestamp_ms=600000, gold=0, xp=2000, cs=0),
            )
            for i, p in enumerate(players)
        ],
    )
    if mutate:
        mutate(raw)
    game.update(
        mode=mode,
        blue_rating=7700,
        red_rating=7500,
        snapshot=snap.settle(players, mode, 21, game["post"], game["post"] + 2, source, raw),
    )
    if mode == "captains":
        game.update(
            pair=[p["discord_id"] for p in players if p["draft_captain"]],
            record=draft_record.for_result(players, 21, game["post"] + 2),
        )
    return game


class Capture(unittest.TestCase):
    def test_four_modes_zero_and_frozen_assignments(self):
        for mode in snap.MODES:
            game = result(mode)
            m, p, picks, c = export.convert([game])
            g = m[0]
            self.assertEqual(g["LockedTeamGap"], g["TeamGapBlueMinusRed"])
            self.assertEqual((g["SwapCount"], g["WaitSeconds"], g["RatingEvidence"]), (0, 0, "locked"))
            self.assertEqual((p[0]["preMMR"], p[0]["MidMMR"], p[0]["LaneMMRDiff"]), (1700, 0, 200))
            self.assertEqual((p[0]["Opponent"], p[5]["LaneMMRDiff"]), (p[5]["player"], -200))
            self.assertEqual(
                (p[0]["Assignment"], p[0]["LaneCap"], p[0]["currentSolo"]), ("Primary", 500, "Gold IV")
            )
            self.assertEqual(c["field_coverage"]["three_preferences"], 10)
            self.assertEqual(c["field_coverage"]["full_role_matrix"], 10)
            self.assertEqual(len(picks), 8 if mode == "captains" else 0)
            self.assertNotIn("Kills", p[0])
            self.assertNotIn("DurationSeconds", g)
            self.assertNotIn("private", json.dumps(game["snapshot"]))
            self.assertNotIn("secret", json.dumps(game["snapshot"]))

    def test_report_separates_game_win_and_lane_gold(self):
        data = export.convert([result()], include_performance=True)
        g, p = data[0][0], data[1]
        self.assertEqual(g["ResultSource"], "riot_verified")
        self.assertEqual((p[0]["FrameMS15"], p[0]["Gold10"], p[0]["Kills"]), (900500, 0, 0))
        self.assertEqual([p[i]["LaneGoldDiff15"] for i in (0, 5)], [100, -100])
        self.assertEqual(p[0]["LaneXPDiff15"], 0)
        self.assertEqual(data[3]["field_coverage"]["paired_gold_15"], 5)
        with TemporaryDirectory() as d:
            src, out = Path(d) / "in", Path(d) / "out"
            export.write(src, data)
            analysis = report.run(src, out)
            self.assertEqual(analysis["coverage"]["manual_actions"], 6)
            self.assertEqual(analysis["coverage"]["automatic_slots"], 2)
            stats = analysis["groups"]["Draft · Unchanged"]
            self.assertEqual(stats["rules"]["Prior captain MMR"]["losses"], 1)
            self.assertEqual(stats["rules"]["Captain overall"]["wins"], 1)
            self.assertEqual(stats["rules"]["First pick"]["wins"], 1)
            self.assertEqual(stats["roles"]["Top"]["Exactly 200"]["losses"], 1)
            self.assertEqual(stats["gold_by_gap"]["Top"]["Exactly 200"]["wins"], 1)
            for f in [*src.iterdir(), *out.iterdir()]:
                text = f.read_text()
                for bad in ("https:", "secret", "private-account", "88888881001", "Private888"):
                    self.assertNotIn(bad, text)

    def test_membership_and_rematches(self):
        for mode in snap.MODES:
            data = export.convert([result(mode, replay=True)])
            self.assertEqual(data[3]["rematch"], 1)
            self.assertEqual(data[:3], ([], [], []))
        blue, red = teams()
        for invalid in (
            dict(test_player=True),
            dict(discord_id=900006),
            dict(discord_id=red[0]["discord_id"]),
            dict(assigned_role="Mid"),
        ):
            bad = [dict(blue[0], **invalid)] + blue[1:]
            snap.lock(bad, red, "open")
            self.assertIsNone(snap.one(bad + red))
        snap.lock(blue, red, "mayram")
        self.assertIsNone(snap.one(blue + red))

    def test_reversed_swap_keeps_actions_but_excludes_first_side(self):
        m, _, picks, c = export.convert([result(twice=True)])
        self.assertEqual((m[0]["SwapCount"], m[0]["BypassCount"], m[0]["LineupChanged"]), (2, 2, False))
        self.assertEqual((len(picks), m[0]["DraftFirstSide"]), (8, "Red"))
        self.assertNotIn("FirstPickSide", m[0])
        self.assertEqual(c["draft_evidence"]["scorable_first_side"], 0)

    def test_role_change_uses_frozen_target_rating(self):
        blue, red = teams()
        players = blue + red
        del blue[1]["role_ratings"]["Support"]
        snap.lock(blue, red, "open")
        snap.note_swap(players, blue[0]["discord_id"], blue[2]["discord_id"], True)
        blue[0]["assigned_role"], blue[2]["assigned_role"] = "Mid", "Top"
        blue[0]["role_ratings"]["Mid"] = 12345
        doc = snap.settle(players, "open", 5, 10, 20, "staff", None)
        self.assertEqual(doc["locked_gaps"]["roles"]["Top"], 200)
        self.assertEqual(doc["final_gaps"]["roles"]["Mid"], -1500)
        self.assertTrue(doc["lineup_changed"])
        self.assertIsNone(doc["roster"][1]["role_ratings"]["Support"])
        self.assertIsNone(snap.settle(players, "diamond", 5, 10, 20, "staff", None))
        snap.one(players)["swaps"].clear()
        self.assertIsNone(snap.settle(players, "open", 5, 10, 20, "staff", None))

    def test_incomplete_lock_never_filled_using_draft_or_residual(self):
        game = result()
        doc = game["snapshot"]
        doc["roster"][0]["role_ratings"]["Top"] = None
        slots = {p["player"]: (p["side"], p["role"]) for p in doc["roster"]}
        doc["final_gaps"] = doc["locked_gaps"] = snap.margins(doc["roster"], slots)
        m, p, _, _ = export.convert([game])
        self.assertEqual(m[0]["RatingEvidence"], "unknown")
        self.assertIsNone(p[0]["preMMR"])
        self.assertEqual(p[0]["OverallMMR"], 1450)
        self.assertNotIn("LaneMMRDiff", p[0])
        self.assertEqual(p[0]["DraftMMR"], 1500)
        game = result()
        game["blue_rating"] += 1
        self.assertEqual(export.convert([game])[0][0]["RatingEvidence"], "conflict")

    def test_mismatched_positions_and_frames_cannot_form_pairs(self):
        for bad in (
            lambda d: d["players"][5].update(position=None),
            lambda d: d["players"][5]["at_15"].update(timestamp_ms=899500),
            lambda d: d["players"][5]["at_15"].update(gold=None),
            lambda d: d["players"][5]["at_15"].update(timestamp_ms=870000),
        ):
            p = export.convert([result(mutate=bad)], include_performance=True)[1]
            self.assertEqual(p[0]["Gold15"], 5100)
            self.assertNotIn("LaneGoldDiff15", p[0])
            self.assertNotIn("LaneGoldDiff15", p[5])
        game = result(mutate=lambda d: d["players"][0].update(side="red"))
        self.assertIsNone(game["snapshot"]["performance"])

    def test_substitution_grant_is_distinct_from_swap_cap_and_actual_margin(self):
        for mode in snap.MODES:
            blue, red = teams()
            snap.lock(blue, red, mode, exception_cap=501)
            doc = snap.one(blue + red)
            self.assertEqual(doc["substitution_cap"], 501 if mode != "captains" else None)
            self.assertEqual(doc["roster"][0]["lane_cap"], 500)
            self.assertEqual(doc["locked_gaps"]["roles"]["Top"], 200)
        self.assertIsNone(result("open")["snapshot"]["substitution_cap"])

    def test_tournament_code_alone_cannot_verify_winner(self):
        ctx = NS(tournament_code="present", author=NS(id=12))
        self.assertEqual(snap.classify(ctx, 5, "red"), "staff")
        self.assertIsNone(snap.classify(NS(), 5, "blue"))
        with patch.object(result_votes, "confirmed", return_value=True):
            self.assertEqual(snap.classify(ctx, 5, "red"), "participant_vote")
        for source in ("staff", "participant_vote", None, "unknown"):
            doc = result(source=source)["snapshot"]
            self.assertIsNone(doc["performance"])
            self.assertEqual(doc["source"], source if source in snap.SOURCES else None)

    def test_bad_lock_and_history_only_anchor(self):
        game = result()
        for t in (None, game["post"] + 1):
            doc = deepcopy(game["snapshot"])
            doc.update(teams_message_id=t)
            no_teams = dict(game, snapshot=doc)
            with self.assertRaises(ValueError):
                export.convert([no_teams], after_post=game["post"])
            self.assertNotIn("ReportIntervalMinutes", export.convert([no_teams])[0][0])
        for bad in ({"locked_at": "bad"}, {"locked_gaps": {}}, {"final_gaps": {}}, {"swaps": [None]}):
            m = export.convert([dict(game, snapshot=dict(game["snapshot"], **bad))])[0][0]
            self.assertEqual(m["RatingEvidence"], "conflict")
            self.assertNotIn("FirstPickSide", m)
        self.assertNotIn("SwapCount", export.convert([row()])[0][0])

    def test_prior_standings_uses_only_credited_results(self):
        connect = MagicMock()
        db = connect.return_value.__enter__.return_value
        db.execute.return_value.fetchall.return_value = [
            ([11, 16], "blue", 123, list(range(11, 21)), None, None),
            (None, "red", 124, list(range(11, 21)), None, None),
        ]
        self.assertEqual(
            draft_record.captain_form(connect, (16, 11)),
            [dict(standing=970, games=1), dict(standing=1030, games=1)],
        )
        self.assertIn("READ ONLY", db.execute.call_args_list[0].args[0])

    def test_independent_signals_need_disagreement_and_complete_profiles(self):
        m, p, choices, _ = export.convert([result()])

        def as_text(items):
            return [{k: "" if v is None else str(v) for k, v in r.items()} for r in items]

        for i, slot in enumerate(p):
            slot.update(
                currentSolo="Master 100 LP" if i == 0 else "Gold I",
                currentPrimary="Jungle" if i == 0 else slot["role"],
            )

        def analyze():
            game = report.parse(as_text(m)[0], as_text(p), as_text(choices))
            return report.summarize([game], 1000)

        summary = analyze()
        rank = summary["conflicts"]["More Diamond+ ranks vs Team total"]
        self.assertEqual((rank["agree"], rank["calls"]), (1, 0))
        self.assertEqual(summary["conflicts"]["More primary roles vs Team total"]["wins"], 1)
        self.assertEqual(summary["balanced"]["Top"]["Exactly 200"]["losses"], 1)
        p[9].update(currentSolo="Unranked", currentPrimary="Fill")
        m[0].update(RedPriorCaptainGames=0)
        summary = analyze()
        for key in ("More Diamond+ ranks", "More primary roles", "Prior captain MMR"):
            self.assertEqual(summary["rules"][key]["unknown"], 1)

    def test_confirmed_switch_records_both_modes_without_picks(self):
        blue, red = teams()
        for p in blue + red:
            p.pop(draft_record.KEY, None)
            p.pop("draft_captain")
            p["queue_opened_as_captains"] = True
        self.assertEqual(snap.tournament_mode("captains", blue + red), "open")
        self.assertEqual(snap.tournament_mode("captains", blue + red[:-1]), "captains")
        snap.lock(blue, red, "open", signup_mode="captains")
        game = row()
        doc = snap.settle(blue + red, "open", 55, game["post"], 5, "staff", None)
        game.update(mode="open", snapshot=doc, blue_rating=7700, red_rating=7500)
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "in"
            data = export.convert([game])
            self.assertEqual(data[0][0]["SignupMode"], "Draft")
            self.assertFalse(data[2])
            export.write(src, data)
            games, _ = report.load(src)
            self.assertEqual((games[0].mode, games[0].cohort), ("Open", "Switched"))
            self.assertFalse(games[0].captain_pair)
