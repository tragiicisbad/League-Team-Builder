import asyncio
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from aiohttp import web
import discord

import cleared_match as recovery
import match_ready
from queue_history_fixture import Server


class ClearedMatchTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.guild = Server()
        self.guild.staff.roles = [NS(id=1515379329566245054)]
        self.guild.fetch_member = AsyncMock(return_value=self.guild.staff)
        self.guild.sequence = discord.utils.time_snowflake(recovery.START)
        self.app = NS(can_set_roles=Mock(return_value=True), result_lock=asyncio.Lock(),
                      team_generation_lock=asyncio.Lock(), queue_snapshot_restored=True,
                      last_teams_message_id=999, other_game=None, pending_results={}, bot=NS(is_ready=lambda: True))
        self.card = discord.Embed(title=recovery.TITLE)
        rows = [f"<:role:777> **{lane}** · <@{i+100}> · <:rank:555> **1,000** — Gold IV"
                for i, lane in enumerate(recovery.LANES * 2)]
        match_ready.columns(self.card, [5000, 5000], rows[:5], rows[5:])
        self.post = await self.guild.queues.send(embed=self.card)
        self.post.webhook_id = None
        self.enterContext(patch.object(recovery, "RATINGS", recovery.digest((1000,) * 10)))
        self.enterContext(patch.object(recovery, "available", return_value=True))

    async def call(self):
        return await recovery.handle(self.app, self.guild, self.guild.staff, {"action": "review80"})

    async def test_exact_bot_post_and_roles(self):
        key, roster = await recovery.original(self.guild)
        self.assertEqual(key, self.post.id)
        self.assertEqual(roster, [(100 + i, lane, 1000) for i, lane in enumerate(recovery.LANES * 2)])
        self.post.author = NS(id=44)
        with self.assertRaises(web.HTTPConflict):
            await recovery.original(self.guild)

    async def test_duplicate_or_changed_roster_rejected(self):
        for before, after in (("<@100>", "<@101>"), ("1,000", "1,001"), ("Top", "ADC")):
            bad = self.card.copy()
            field = self.card.fields[0]
            bad.set_field_at(0, name=field.name, value=field.value.replace(before, after))
            with self.assertRaises(web.HTTPConflict):
                recovery.read_teams(bad)

    async def test_admin_rechecked_before_save(self):
        self.app.can_set_roles.side_effect = [True, False]
        with patch.object(recovery, "process") as write, self.assertRaises(web.HTTPForbidden):
            await self.call()
        write.assert_not_called()

    async def test_expired_or_non_admin_denied_before_discovery(self):
        for live, permitted in ((False, True), (True, False)):
            recovery.available.return_value = live
            self.app.can_set_roles.return_value = permitted
            with patch.object(recovery, "original") as lookup, self.assertRaises(web.HTTPForbidden):
                await self.call()
            lookup.assert_not_called()

    async def test_both_active_slots_and_pending_delivery_block_recovery(self):
        for active, other, pending in ((self.post.id, None, {}), (None, {"teams_message": self.post.id}, {}),
                                       (None, None, {str(self.post.id): {}})):
            self.app.last_teams_message_id = active
            self.app.other_game = other
            self.app.pending_results = pending
            with patch.object(recovery, "process") as write, self.assertRaises(web.HTTPConflict):
                await self.call()
            write.assert_not_called()

    def test_existing_result_never_replayed(self):
        with patch.object(recovery.database, "connect") as connect, patch.object(recovery, "score") as write:
            db = connect.return_value.__enter__.return_value
            db.execute.return_value.fetchone.return_value = (42, "red")
            receipt, details = recovery.process(self.app, 1, 2, self.post.id, [], {"action":"recover80"})
            self.assertIn("Red won", receipt["result"])
            self.assertIsNone(details)
            write.assert_not_called()

    def test_interrupted_handoff_needs_reporting_admin_and_newer_checkpoint(self):
        db = Mock()
        with self.assertRaises(web.HTTPConflict):
            recovery.verify_successor(db, 123, 2, 1)
        db.execute.assert_not_called()
        state = {"game_number": 81, "teams_message": 456}
        for invalid in ({"game_number": 80}, dict(state, other_game={"game_number": 80}),
                        dict(state, pending_results={"123": {}}), dict(state, teams_message=123)):
            db.execute.return_value.fetchone.return_value = (invalid,)
            with self.assertRaises(web.HTTPConflict):
                recovery.verify_successor(db, 123, 1, 1)
        db.execute.return_value.fetchone.side_effect = [(state,), None, (state,), (1,)]
        with self.assertRaises(web.HTTPConflict):
            recovery.verify_successor(db, 123, 1, 1)
        recovery.verify_successor(db, 123, 1, 1)
