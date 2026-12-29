"""Exercise the real private dashboard callbacks without Discord, PostgreSQL or queue writes."""
import asyncio
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import discord

import draft_departure_ui as ui
import staff_dashboard_queue as games
import test_staff_dashboard_lifecycle as lifecycle
from staff_dashboard_views import Denied, Page


def button(view, label):
    return next(item for item in view.walk_children() if getattr(item, "label", None) == label)


class DepartureControls(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await lifecycle.GameActions.asyncSetUp(self)
        self.s.open = AsyncMock()
        a = self.a
        a.game_number = 37
        a.QUEUE_TYPES["captains"] = "Captains Draft"
        a.active_queue_type = "captains"
        a.queue_locked = False
        a.last_teams_message_id = None
        a.last_blue_team, a.last_red_team = [], []
        self.route = "Queue"
        a.bot = self.s.bot
        a.bot.is_ready = lambda: True
        a.queue_snapshot_restored = True
        a.queue_expiration_timestamp = lambda: None
        a.player_queue = {uid: dict(name=f"Player {uid}", discord_id=uid, primary_role="Top",
                                    secondary_role="Mid", third_role="Fill") for uid in range(1, 11)}
        a.waitlist_queue = {11: dict(a.player_queue[1], discord_id=11, name="Player 11")}
        a.captain_draft = NS(auction=None, captains=[1, 2], started=True, teams=[[1, 3], [2, 4, 5]],
                             draft_name=lambda uid: f"handle{uid}", draft_label=lambda uid: f"handle{uid}",
                             completed=False, is_finished=lambda: False, roster=dict(a.player_queue),
                             saved=dict(panel=22, expires=time.time() + 900, message=923), confirmed=[False, False],
                             order=[0, 1, 1, 0, 0, 1, 1, 0], turn=3, priority_captain=1, revision=12)
        self.execute = ui.draft_departure.mark
        self.mark = self.enterContext(patch.object(ui.draft_departure, "mark", return_value="Ready check reset."))

    def wire(self, i):
        payload = i.edit_original_response.await_args.kwargs
        self.assertEqual(payload["allowed_mentions"].to_dict(), discord.AllowedMentions.none().to_dict())
        view = payload["view"]
        self.assertIsInstance(view, discord.ui.LayoutView)
        self.assertLessEqual(view.total_children_count, 40)
        self.assertLessEqual(view.content_length(), 4000)
        self.addCleanup(view.stop)
        return view

    async def queue(self):
        i = lifecycle.interaction()
        await games.queue(Page(self.s, self.g, 6, self.route), i)
        return self.wire(i)

    async def select(self):
        i = lifecycle.interaction()
        await button(await self.queue(), "Mark departure").callback(i)
        i.response.defer.assert_awaited_once_with(ephemeral=True, thinking=False)
        return next(item for item in self.wire(i).walk_children() if isinstance(item, discord.ui.Select))

    async def confirmation(self, uid):
        i = lifecycle.interaction()
        i.data = {"values": [str(uid)]}
        select = await self.select()
        await select.callback(i)
        self.mark.assert_not_awaited()
        return self.wire(i)

    async def test_confirm_captain_once_with_current_target_and_audit(self):
        view = await self.confirmation(1)
        text = str(view.to_components())
        for label in ("Game #37", "Pick 4 of 8", "Blue captain", "handle1", "No bid is charged",
                      "waitlisted", "All 10 must ready up again", "cannot be undone"):
            self.assertIn(label, text)
        confirm = button(view, "Confirm departure")
        self.assertEqual(confirm.style, discord.ButtonStyle.danger)
        games.store.reserve.assert_not_called()
        i = lifecycle.interaction()
        await confirm.callback(i)
        self.mark.assert_awaited_once()
        self.assertEqual(self.mark.await_args.args[1:], (i, ui.draft_departure.token(self.a), 1))
        self.assertEqual(games.store.reserve.call_args.args, (
            i.id, 1, 6, "Queue", "departure", 1, "Game #37 · Pick 4 of 8 · Blue captain", None))
        games.store.finish.assert_called_once_with(i.id, "success", "Ready check reset.")
        replay = lifecycle.interaction()
        await confirm.callback(replay)
        self.assertIn("already used", replay.followup.send.await_args.args[0])
        self.mark.assert_awaited_once()

    async def test_alias_reaches_real_transition_with_canonical_audit_module(self):
        self.route = "Open queue"
        a, d = self.a, self.a.captain_draft
        self.mark.side_effect = self.execute
        d.stop, d.mutex, d.auction_task, d.editors = Mock(), asyncio.Lock(), None, {}
        d.message = NS(edit=AsyncMock())
        a.bot.queue_write_lock = asyncio.Lock()
        a.connect = MagicMock()
        db = a.connect.return_value.__enter__.return_value
        db.execute.return_value.rowcount = 1
        a.riot.enabled = lambda: False
        a.queue_snapshot = lambda: {}
        a.last_queue_snapshot = "{}"
        a.promotion_eligible = lambda uid, p: True
        a.restart_queue_expire_task = Mock()
        view = await self.confirmation(4)
        i = lifecycle.interaction()
        await button(view, "Confirm departure").callback(i)
        self.assertEqual(games.store.reserve.call_args.args[3:6], ("Queue", "departure", 4))
        self.assertEqual(games.store.finish.call_args.args[1], "success")
        self.assertIsNone(a.captain_draft)
        self.assertEqual(list(a.player_queue), [1, 2, 3, 5, 6, 7, 8, 9, 10, 11])
        d.stop.assert_called_once()
        a.update_queue_message.assert_awaited_once()

    async def test_active_options_only_and_cancel_does_nothing(self):
        self.a.captain_draft.draft_name = lambda uid: "X" * 200 if uid in (4, 5) else f"handle{uid}"
        select = await self.select()
        self.assertEqual(select.options[0].label, "01 · handle1")
        self.assertEqual([x.value for x in select.options], list(map(str, range(1, 11))))
        self.assertEqual(len({x.label for x in select.options}), 10)
        self.assertTrue(all(len(x.label) <= 100 for x in select.options))
        for uid, role in ((4, "Red team"), (9, "Undrafted")):
            view = await self.confirmation(uid)
            self.assertIn(role, str(view.to_components()))
            await button(view, "Cancel").callback(lifecycle.interaction())
        self.mark.assert_not_awaited()
        games.store.reserve.assert_not_called()

    async def test_pre_draft_and_lineup_labels(self):
        d = self.a.captain_draft
        d.turn = 8
        self.assertEqual(ui.phase(self.a), "Lineup confirmation")
        d.started = False
        self.assertEqual(ui.phase(self.a), "First pick or side")
        self.assertEqual(ui.position(self.a, 1), "Captain")
        d.priority_captain = None
        self.assertEqual(ui.phase(self.a), "Captain selection")
        d.auction = {"closed": False}
        self.assertEqual(ui.phase(self.a), "Captain bidding")
        self.assertEqual(ui.position(self.a, 1), "In lobby")
        self.a.captain_draft = None
        self.a.ready_check = dict(id="check", confirmed={3}, players=set(self.a.player_queue),
                                  panel=22, deadline=time.time() + 60, roster=tuple(self.a.player_queue))
        view = await self.confirmation(3)
        text = str(view.to_components())
        self.assertIn("The current ready check ends", text)
        self.assertNotIn("bid", text)
        self.assertNotIn("captain selection", text.lower())

    async def test_stale_or_invalid_selection_and_expired_access(self):
        select = await self.select()
        for values in (["11"], [], ["1", "2"]):
            i = lifecycle.interaction()
            i.data = {"values": values}
            await select.callback(i)
            i.edit_original_response.assert_not_awaited()
            self.assertIn("one active player", i.followup.send.await_args.args[0])
        self.a.captain_draft.revision += 1
        i = lifecycle.interaction()
        i.data = {"values": ["1"]}
        await select.callback(i)
        self.assertIn("lobby changed", i.followup.send.await_args.args[0])
        view = await self.confirmation(2)
        self.s.authorize.side_effect = Denied("Access revoked")
        for actor in (7, 6):
            i = lifecycle.interaction(actor)
            await button(view, "Confirm departure").callback(i)
            i.edit_original_response.assert_not_awaited()
        self.mark.assert_not_awaited()
        games.store.reserve.assert_not_called()

    async def test_new_bid_after_preview_rejects_confirmation(self):
        self.mark.side_effect = self.execute
        draft = self.a.captain_draft
        draft.auction = dict(closed=False, bids=[[1, 30]])
        view = await self.confirmation(2)
        draft.auction["bids"].append([3, 35])
        i = lifecycle.interaction()
        await button(view, "Confirm departure").callback(i)
        self.assertIn("lobby changed", i.followup.send.await_args.args[0])
        self.assertEqual(games.store.finish.call_args.args[1], "failed")
        self.assertIs(self.a.captain_draft, draft)
        self.a.update_queue_message.assert_not_awaited()

    async def test_other_modes_and_locked_matches_have_no_action(self):
        self.a.active_queue_type = "open"
        self.assertNotIn("Mark departure", str((await self.queue()).to_components()))
        self.a.active_queue_type = "captains"
        self.a.captain_draft = None
        self.a.queue_locked = True
        self.a.last_teams_message_id = 445
        view = await self.queue()
        self.assertIn("Mark departure is unavailable", str(view.to_components()))
        self.assertFalse(any(getattr(c, "label", None) == "Mark departure" for c in view.walk_children()))
