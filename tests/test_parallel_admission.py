"""Exercise real queue admission functions without starting the Discord client."""
import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch

from aiohttp import web

import queue_commands
import queue_recovery
import season_management


def admission_functions():
    names = {
        "admission_status", "in_active_game", "add_to_queue_or_waitlist", "prepare_queue_player", "place_queue_player", "promotion_eligible",
        "refill_active_queue_from_waitlist", "fill_queue_with_test_players", "website_moderate",
        "website_queue_status", "website_join_queue", "removeplayer", "removeplayerid",
    }
    tree = ast.parse(Path("bot.py").read_text(encoding="utf-8"))
    nodes = [node for node in tree.body if getattr(node, "name", None) in names]
    for node in nodes:
        node.decorator_list = []
    return compile(ast.Module(body=nodes, type_ignores=[]), "bot.py", "exec")


BOT = admission_functions()


def player(uid):
    return {"discord_id": uid, "name": f"Test {uid}", "rating": 1000, "primary_role":"Top", "secondary_role":"Mid", "third_role":"Fill"}


class ParallelAdmission(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.member = NS(roles=[NS(id=1515379329566245054)])
        self.guild = NS(fetch_member=AsyncMock(return_value=self.member), get_member=Mock(return_value=self.member))
        self.other = dict(locked=True, queue_type="open", players={"1": player(1)},
                          blue=[player(2)], red=[player(3)], waitlist={"4": player(4)})
        self.ns = dict(
            asyncio=asyncio,
            bot=NS(get_guild=lambda _: self.guild, is_ready=lambda: True),
            other_game=self.other, queue_commands=queue_commands, recovery=queue_recovery,
            penalties=NS(restriction=lambda _: None, private_status=lambda _: "Private status."),
            queue_message_id=100, ready_check=None, queue_expiration_timestamp=lambda: None,
            queue_test_mode=False, queue_locked=False, player_queue={}, waitlist_queue={},
            active_queue_type="open", MAX_QUEUE_SIZE=10, get_player=player,
            awaiting_return=lambda *_: False, queued_return=lambda _: False,
            queue_profile=lambda p: p, ROLES=("Top","Jungle","Mid","ADC","Support"), queue_eligibility=lambda _: None,
            website_mod_lock=asyncio.Lock(), result_lock=asyncio.Lock(),
            team_generation_lock=asyncio.Lock(), queue_creation_lock=asyncio.Lock(),
            clear_5v5_queue_state_unlocked=AsyncMock(), delete_queue_message=AsyncMock(),
            remove_player_from_database=Mock(), require_admin=AsyncMock(return_value=True),
            find_player_for_removal=lambda target: player(int(target)), send_embed=AsyncMock(), COLOR_ERROR=1,
        )
        exec(BOT, self.ns)

    async def test_join_status_and_waitlist_block_all_roster_sources_until_result(self):
        ns = self.ns
        for uid in (1, 2, 3):
            self.assertEqual(ns["admission_status"](uid), queue_commands.ACTIVE_GAME_NOTICE)
            with self.assertRaises(web.HTTPForbidden):
                await ns["website_join_queue"](uid)
            with self.assertRaisesRegex(ValueError, "another match"):
                ns["add_to_queue_or_waitlist"](uid, player(uid))
            self.assertTrue(ns["website_queue_status"](uid)["in_other_game"])
        self.assertFalse(ns["player_queue"] or ns["waitlist_queue"])
        self.assertEqual(ns["add_to_queue_or_waitlist"](4, player(4)), "active")
        ns["queue_locked"] = True
        with self.assertRaisesRegex(ValueError, "another match"):
            ns["add_to_queue_or_waitlist"](1, player(1))
        self.assertEqual(ns["add_to_queue_or_waitlist"](5, player(5)), "waitlist_locked")
        ns["other_game"] = None
        self.assertEqual(ns["add_to_queue_or_waitlist"](1, player(1)), "waitlist_locked")
        self.assertEqual(ns["website_queue_status"](1)["queue_notice"], "Private status.")
        self.assertFalse(ns["website_queue_status"](1)["in_other_game"])

    def test_waitlist_promotion_skips_active_players_and_preserves_order(self):
        ns = self.ns
        ns["waitlist_queue"] = {uid: player(uid) for uid in (1, 6, 2, 4, 3, 5)}
        ns["refill_active_queue_from_waitlist"]()
        self.assertEqual(list(ns["player_queue"]), [6, 4, 5])
        self.assertFalse(ns["waitlist_queue"])

    def test_test_matches_keep_real_players_reserved_and_use_disjoint_fillers(self):
        ns = self.ns
        self.other.update(test_mode=True, red=[dict(player(900001), test_player=True)])
        self.assertEqual(ns["fill_queue_with_test_players"](), 10)
        self.assertNotIn(900001, ns["player_queue"])
        self.assertTrue(all(p["discord_id"] == uid for uid, p in ns["player_queue"].items()))
        self.assertFalse(ns["promotion_eligible"](2, player(2)))

    async def test_staff_deletion_rejects_either_match(self):
        ns = self.ns
        ns.update(queue_locked=True, last_blue_team=[player(7)], last_red_team=[player(8)])
        for uid in (2, 3, 7, 8):
            await ns["removeplayer"](None, target=str(uid))
            await ns["removeplayerid"](None, uid)
            with self.assertRaises(web.HTTPConflict):
                await ns["website_moderate"](100, dict(action="delete_player", player_id=uid, confirm_id=str(uid)))
        ns["remove_player_from_database"].assert_not_called()

    async def test_moderator_clear_racing_new_signup_cannot_remove_it(self):
        def advance_panel(_):
            self.ns["queue_message_id"] += 1
            return self.member

        self.guild.fetch_member.side_effect = advance_panel
        with self.assertRaises(web.HTTPConflict):
            await self.ns["website_moderate"](100, {"action": "cancel", "queue_id": "100"})
        self.ns["clear_5v5_queue_state_unlocked"].assert_not_awaited()
        self.ns["delete_queue_message"].assert_not_awaited()

    async def test_moderator_page_targets_only_the_signup_it_displayed(self):
        ns = self.ns
        self.guild.id = 50
        ns.update(connect=MagicMock(), can_set_roles=Mock(return_value=False), staff_audit=NS(observed=AsyncMock()), ensure_queue_launcher=AsyncMock(),
                  EDIT_RATING_MIN=1, EDIT_RATING_MAX=0, EDIT_RATING_STEP=1)
        with patch("database.get_all_player_ids", return_value=[]):
            data = await ns["website_moderate"](100, None)
            self.assertFalse(data["can_recover80"])
            panel = data["queue"]["queue_id"]
            self.assertEqual(panel, "100")
            for action in ("remove", "cancel"):
                with self.assertRaises(web.HTTPConflict):
                    await ns["website_moderate"](100, dict(action=action, queue_id="99", player_id=4))
            ns["delete_queue_message"].assert_not_awaited()
            await ns["website_moderate"](100, dict(action="cancel", queue_id=panel))
            ns["clear_5v5_queue_state_unlocked"].assert_awaited_once()
            ns["delete_queue_message"].assert_awaited_once()
            ns["ensure_queue_launcher"].assert_awaited_once()

    def test_mayram_does_not_hide_other_competitive_game_from_season_rollover(self):
        foreground = dict(queue_type="mayram", locked=True, other_game=self.other)
        self.assertTrue(season_management.queue_issues(foreground))
        self.other["queue_type"] = "mayram"
        self.assertFalse(season_management.queue_issues(foreground))
        foreground["queue_type"] = "open"
        self.assertTrue(season_management.queue_issues(foreground))
