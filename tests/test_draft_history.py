"""Private draft-history projection from known assignments. No bot or DB needed."""
from copy import deepcopy
import hashlib
import json
import unittest
from unittest.mock import patch

import captain_standings
import draft_history
import draft_record
import match_snapshot
from test_draft_record import example


def fixture(*changes, replay=False):
    _, (blue, red) = example(84828393101, red_first=True)
    players = blue + red
    if replay:
        for p in players:
            p["series_id"] = "replay"
            p.pop(draft_record.KEY, None)
    match_snapshot.lock(blue, red, "captains", parent=4801 if replay else None)
    for first, second in changes:
        a, b = players[first], players[second]
        match_snapshot.note_swap(players, a["discord_id"], b["discord_id"], False)
        a["assigned_role"], b["assigned_role"] = b["assigned_role"], a["assigned_role"]
        if first//5 != second//5:
            players[first], players[second] = b, a
    return dict(relationship_mode="captains",
                relationship_ids=[p["discord_id"] for p in players],
                relationship_roles=[p["assigned_role"] for p in players],
                captain_ids=[p["discord_id"] for p in players if p["draft_captain"]],
                draft_record=draft_record.for_result(players, 99, 9901),
                match_snapshot=match_snapshot.settle(players, "captains", 99, 8801, 9901, "staff", None))


class DraftHistory(unittest.TestCase):
    def test_original_order_and_privacy_even_for_archive_without_message_id(self):
        game = fixture()
        before = deepcopy(game)
        result = draft_history.project(game)
        self.assertEqual(before, game)
        self.assertEqual(result["status"], "recorded")
        self.assertEqual(result["original_captains"], dict(blue=1,red=6))
        self.assertEqual(result["final_captains"], result["original_captains"])
        self.assertEqual(result["final_source"], "captain_ids")
        self.assertEqual((result["priority"],result["first_pick"],result["first_side"]),(1,6,"red"))
        picks = result["choices"]
        self.assertEqual([p["slot"] for p in picks], [1,4,2,3,5,6,7,8])
        self.assertEqual([p["decision"] for p in picks], [1,1,2,3,4,5,6,6])
        self.assertEqual(picks[0], dict(slot=1, decision=1, automatic=False, player=7, side="red"))
        self.assertEqual(picks[1], dict(slot=4, decision=1, automatic=True, player=8, side="red"))
        self.assertEqual(sum(p["automatic"] for p in picks), 2)
        for marker in ("848283931", "9901", "8801", "rank", "rating", "name", "Private", "Master", "performance"):
            self.assertNotIn(marker, json.dumps(result))

    def test_verified_legacy_pair_never_infers_original_or_picks(self):
        game = dict(fixture(), result_message_id=89001, captain_ids=None,
                    draft_record=None, match_snapshot=None,
                    blue_team=json.dumps([f"Role: B{i}" for i in range(5)]),
                    red_team=json.dumps([f"Role: R{i}" for i in range(5)]))
        self.assertEqual(draft_history.project(game)["status"], "unknown")
        verified = hashlib.sha256(b"89001|B1|R3").hexdigest()
        with patch.object(captain_standings, "CONFIRMED", {verified}):
            result = draft_history.project(game)
            self.assertEqual(result["final_source"], "reviewed")
            self.assertEqual(result["final_captains"], dict(blue=2, red=9))
            self.assertEqual(result["status"], "partial")
            for key in ("original_captains", "priority", "first_pick", "first_side", "choices", "swap_count"):
                self.assertIsNone(result[key])
            game["result_message_id"] = 89002
            self.assertIsNone(draft_history.project(game)["final_captains"])

    def test_missing_context_retains_only_observed_facts(self):
        game = dict(fixture(), match_snapshot=None)
        game["draft_record"].update(picks=None, roster=None, lineup_changed=None)
        out = draft_history.project(game)
        self.assertEqual(out["status"], "partial")
        self.assertIsNone(out["choices"])
        self.assertIsNone(out["lineup_changed"])
        self.assertEqual(out["first_pick"], 6)
        self.assertEqual(out["priority"], 1)
        for raw in (None, {}, {"version":2}, [], {"version":True}):
            out = draft_history.project(dict(game, draft_record=raw))
            self.assertEqual(out["status"], "partial")
            self.assertEqual(out["final_captains"], dict(blue=1, red=6))
            self.assertIsNone(out["first_pick"])
        self.assertEqual(draft_history.project(dict(game, relationship_ids=None))["status"], "unknown")

    def test_staff_changes_keep_both_stages(self):
        cross = draft_history.project(fixture((0,5), (1,6)))
        self.assertEqual(cross["status"], "changed")
        self.assertEqual(cross["original_captains"], dict(blue=6, red=1))
        self.assertEqual(cross["final_captains"], dict(blue=1, red=6))
        self.assertEqual((cross["first_pick"],cross["first_side"]), (1,"red"))
        self.assertEqual(cross["choices"][0]["player"], 2)
        self.assertTrue(cross["lineup_changed"])
        roles = draft_history.project(fixture((0,2)))
        self.assertEqual(roles["status"], "changed")
        self.assertTrue(roles["lineup_changed"])
        self.assertEqual(roles["original_captains"], roles["final_captains"])

    def test_reversed_swap_and_unavailable_log_are_distinct(self):
        moved = draft_history.project(fixture((1,5),(1,5)))
        self.assertFalse(moved["lineup_changed"])
        self.assertEqual(moved["swap_count"], 2)
        self.assertEqual(moved["status"], "changed")
        self.assertEqual(draft_history.project(fixture())["swap_count"], 0)
        self.assertIsNone(draft_history.project(dict(fixture(), match_snapshot=None))["swap_count"])

    def test_rematch_and_non_drafts_cannot_inherit_picks(self):
        replay = draft_history.project(fixture(replay=True))
        self.assertEqual(replay["status"], "rematch")
        self.assertIsNone(replay["first_pick"])
        self.assertIsNone(replay["choices"])
        self.assertEqual(replay["final_captains"], dict(blue=1,red=6))
        for mode in ("open", "emerald", "diamond", "mayram"):
            result = draft_history.project(dict(fixture(), relationship_mode=mode))
            self.assertEqual(result["status"], "not_applicable")
            self.assertIsNone(result["choices"])
            self.assertIsNone(result["final_captains"])

    def test_reject_invalid_pairs_ids_and_actions(self):
        game = fixture()
        ids = game["relationship_ids"]
        for overrides in (dict(relationship_ids=[ids[0]]*10),dict(captain_ids=ids[:2]),
                          dict(captain_ids=[ids[0],ids[6]]),
                          dict(match_snapshot=dict(game["match_snapshot"], swaps=[None])),
                          dict(draft_record=dict(game["draft_record"], first_pick_side="blue")),
                          dict(draft_record=dict(game["draft_record"], lineup_changed=True))):
            result = draft_history.project(dict(game, **overrides))
            self.assertEqual(result["status"], "conflict")
            self.assertIsNone(result["choices"])
        game["draft_record"]["picks"][1]["automatic"] = False
        self.assertEqual(draft_history.project(game)["status"], "conflict")
