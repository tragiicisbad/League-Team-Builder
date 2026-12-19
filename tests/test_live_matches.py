import ast
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import unittest

from live_matches import match_for


def game(start=1, **changes):
    players = [
        dict(discord_id=start + i, assigned_role=role, name="private", rating=800)
        for i, role in enumerate(("Top", "Jungle", "Mid", "ADC", "Support") * 2)
    ]
    return dict(
        locked=True, test_mode=False, queue_type="captains", teams_message=10000 + start,
        game_number=5, revision=7, blue=players[:5], red=players[5:], embed_description="private",
    ) | changes


class LiveMatches(unittest.TestCase):
    def test_real_snapshot_contract(self):
        # Exercise the actual serializer without importing bot.py (starts Discord).
        path = Path(__file__).resolve().parents[1] / "bot.py"
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        tree.body = [node for node in tree.body
                     if isinstance(node, ast.FunctionDef) and node.name == "queue_snapshot"]
        roster = game()
        scope = dict(
            bot=SimpleNamespace(), recovery=SimpleNamespace(checkpoint=lambda check: None),
            captain_draft=None, ready_check=None, queue_locked=True, queue_test_mode=False,
            queue_message_id=200, queue_channel_id=201, active_queue_type="captains",
            player_queue={}, waitlist_queue={}, game_number=12, match_revision=3,
            last_blue_team=roster["blue"], last_red_team=roster["red"],
            last_teams_message_id=301, last_teams_channel_id=302,
            last_match_history_message_id=401, last_match_history_channel_id=402,
            pending_results={}, test_voice_recalls={}, queue_started_at=None,
            queue_last_activity_at=None, queue_expire_at=None,
        )
        exec(compile(tree, str(path), "exec"), scope)
        snapshot = scope["queue_snapshot"]
        original = match_for(snapshot(), 1)
        self.assertEqual(original["number"], 12)
        scope["committed_match"] = (301, {"winner": "blue"})
        self.assertIsNone(match_for(snapshot(), 1))
        scope.update(committed_match=None, match_revision=4)
        self.assertNotEqual(match_for(snapshot(), 1)["id"], original["id"])
        previous = snapshot()
        for key in ("pending_results", "test_voice_recalls", "other_game"):
            previous.pop(key)
        scope.update(other_game=previous, queue_locked=False, last_teams_message_id=None,
                     last_blue_team=[], last_red_team=[], game_number=13, match_revision=5)
        self.assertEqual(match_for(snapshot(), 1)["number"], 12)
        scope["pending_results"]["301"] = {"message": 401}
        self.assertIsNone(match_for(snapshot(), 1))

    def test_public_fields_and_shared_id(self):
        state = game()
        before = deepcopy(state)
        first = match_for(state, "2")
        self.assertRegex(first["id"], r"^[a-f0-9]{20}$")
        self.assertEqual(first, dict(id=first["id"], number=5, mode="captains",
                                     side="blue", role="Jungle"))
        self.assertEqual(match_for(state, 10), dict(first, side="red", role="Support"))
        self.assertIsNone(match_for(state, 11))
        self.assertEqual(state, before)

    def test_handoff_then_swap(self):
        original = game()
        seat = match_for(original, 1)
        current = game(11, other_game=original)
        self.assertEqual(match_for(current, 1), seat)
        self.assertNotEqual(match_for(current, 11)["id"], seat["id"])
        original["revision"] += 1
        self.assertNotEqual(match_for(current, 1)["id"], seat["id"])
        original["committed_result"] = {}
        self.assertIsNone(match_for(current, 1))
        self.assertIsNotNone(match_for(current, 11))

    def test_suppress_unavailable_or_ambiguous_seats(self):
        for state in (None, {}, game(test_mode=True), game(locked=False),
                      game(teams_message=None), game(committed_result={"winner": "red"}),
                      game(red=[]), game(other_game=game(teams_message=42))):
            self.assertIsNone(match_for(state, 1))
        state = game()
        state["red"][0]["test_player"] = True
        self.assertIsNone(match_for(state, 1))
        state["red"][0] = state["blue"][0]
        self.assertIsNone(match_for(state, 1))

    def test_no_stale_or_untrusted_lane(self):
        self.assertIsNone(match_for(game(queue_type="mayram"), 1)["role"])
        state = game(queue_type="open")
        state["blue"][0]["assigned_role"] = "private"
        self.assertIsNone(match_for(state, 1)["role"])
