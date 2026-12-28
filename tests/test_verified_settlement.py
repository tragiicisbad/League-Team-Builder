"""Exercise Riot verification through bot settlement to the real save_match query.

Synthetic rosters only. Discord delivery, transport, SQL and rating side effects
are isolated. No test performs a live API or database request.
"""
from copy import deepcopy
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import lane_performance
import match_snapshot
import riot_integration as riot
from queue_history_fixture import Server
from test_draft_record import example
from test_lane_performance import fixture
from test_two_game_lifecycle import offline_bot


class VerifiedSettlement(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.dict(os.environ, PCL_RIOT_PERFORMANCE="true",
                                     PCL_RIOT_TIMELINE="true"))
        self.enterContext(patch("psycopg.connect", side_effect=AssertionError("No live DB")))
        self.enterContext(patch("aiohttp.ClientSession", side_effect=AssertionError("No live HTTP")))
        self.enterContext(patch("captain_auction.enabled", return_value=False))
        self.enterContext(patch("community_store.game"))
        self.enterContext(patch("staff_audit.record"))
        self.status = self.enterContext(patch.object(riot, "set_status"))
        self.guild = Server()
        app = self.app = offline_bot()
        app.bot = SimpleNamespace(get_guild=lambda _: self.guild, leaderboard_post=Mock())
        app.connect = MagicMock()
        self.conn = app.connect.return_value.__enter__.return_value
        self.conn.execute.return_value.rowcount = 1
        self.conn.execute.return_value.fetchone.return_value = (9,)
        app.check_result_channel = AsyncMock(return_value=True)
        app.wrapped_store = Mock()
        app.update_player_after_match = Mock(return_value=(30, None))
        app.update_overall_rating_from_selected_roles = Mock(return_value=1500)
        app.check_role_promotion = Mock(return_value=None)
        app.update_winrate_channel = AsyncMock()
        app.sync_member_rank_role = AsyncMock()
        app.settle_active_betting = AsyncMock(return_value=None)
        app.finish_match = AsyncMock()
        app.queue_snapshot_restored = app.queue_test_mode = False
        app.queue_locked = True
        app.voice_game = app.rematch_service = app.prediction_service = app.active_betting_id = None
        app.game_number = 51
        app.queue_channel_id = app.last_teams_channel_id = self.guild.queues.id
        app.last_match_history_channel_id = self.guild.history.id
        app.queue_message_id = self.guild.sequence + 1
        app.last_teams_message_id = self.guild.sequence + 2
        app.last_match_history_message_id = self.guild.sequence + 3
        app.active_queue_type = "captains"
        self.game, self.games, self.match, self.timeline = fixture()
        snapshot = self.game["snapshot"]
        _, (blue, red) = example(start=snapshot["blue"][0]["discord_id"], red_first=True)
        match_snapshot.lock(blue, red, app.active_queue_type)
        app.last_blue_team, app.last_red_team = blue, red
        snapshot.update(guild_id=self.guild.id, channel_id=app.last_teams_channel_id,
                        teams_message_id=app.last_teams_message_id,
                        blue=match_snapshot.for_tournament(blue), red=match_snapshot.for_tournament(red))
        self.pending = self.enterContext(patch.object(riot, "pending_game",
                                                     side_effect=lambda: deepcopy(self.game)))
        self.request = self.enterContext(patch.object(riot, "request", new_callable=AsyncMock))
        self.request.side_effect = [self.games, self.match, self.timeline]
        self.service = riot.TournamentService(app.resolve_tournament_result)

    def saved(self, winner="red"):
        writes = [c.args[1] for c in self.conn.execute.call_args_list if "INSERT INTO matches" in c.args[0]]
        self.assertEqual(len(writes), 1)
        params = writes[0]
        self.assertEqual(params[1], winner)
        self.assertEqual(params[-1], self.app.last_teams_message_id)
        snapshot = params[-4].obj
        self.assertEqual(snapshot["teams_message_id"], self.app.last_teams_message_id)
        self.assertEqual(snapshot["game_number"], 51)
        self.assertEqual(params[-3].obj["first_pick_side"], "red")
        self.assertEqual(len(params[-3].obj["picks"]), 8)
        return snapshot

    async def restart_service(self):
        app = self.app
        app.tournament_service = None
        app.membership_guild_id = lambda: self.guild.id
        # Exercise the queue checkpoint after a JSON round trip, just before
        # the pending tournament is recovered. The HTTP listener stays offline.
        app.last_blue_team, app.last_red_team = json.loads(json.dumps(
            [app.last_blue_team, app.last_red_team]))
        with patch.object(riot.TournamentService, "start", new_callable=AsyncMock):
            await app.start_tournament_service()
        for marker in (match_snapshot.KEY, match_snapshot.DRAFT):
            self.assertNotIn(marker, json.dumps(app.player_queue))
            self.assertNotIn(marker, json.dumps(self.game))
        return app.tournament_service

    async def test_tournament_mode_survives_absent_queue_checkpoint_without_guessing_picks(self):
        app = self.app
        app.active_queue_type = "open"
        app.last_blue_team = app.last_red_team = []
        self.game["snapshot"].update(queue_type="captains", game_number=87)
        await self.restart_service()
        self.assertEqual((app.active_queue_type, app.game_number), ("captains", 87))
        self.assertIsNone(match_snapshot.one(app.last_blue_team + app.last_red_team))
        self.assertFalse(any(match_snapshot.DRAFT in p for p in app.last_blue_team + app.last_red_team))

    async def test_pending_restart_preserves_matching_draft_through_settlement(self):
        app = self.app
        app.queue_snapshot_restored = True
        # Wait time is added after code creation, so the two copies can differ.
        app.last_blue_team[0]["community_wait"] = 85
        original = deepcopy(app.last_blue_team)
        service = await self.restart_service()
        self.assertEqual(app.last_blue_team, original)
        await service.check()
        snapshot = self.saved()
        self.assertEqual(snapshot["source"], "riot_verified")
        self.assertEqual(snapshot["performance"]["timeline"], "observed")
        self.assertEqual(snapshot["roster"], original[0][match_snapshot.KEY]["roster"])

    async def test_mismatched_or_untrusted_checkpoints_do_not_transfer(self):
        app = self.app
        original = deepcopy((app.last_blue_team,app.last_red_team))
        snapshot = self.game["snapshot"]
        for field, value in (("teams_message_id",999), ("guild_id",999), ("channel_id",999),
                             ("queue_type","open"), ("assigned_role","Mid"), ("discord_id",900002),
                             ("rating",999), ("draft_captain",False), ("queue_snapshot_restored",False),
                             ("queue_locked",False), ("queue_test_mode",True), ("swap",True)):
            with self.subTest(field=field):
                app.last_blue_team,app.last_red_team = deepcopy(original)
                app.queue_snapshot_restored = app.queue_locked = True
                app.queue_test_mode = False
                app.last_teams_message_id = self.guild.sequence + 2
                app.last_teams_channel_id = self.guild.queues.id
                app.active_queue_type = "captains"
                with patch.dict(snapshot):
                    if field in ("queue_locked","queue_snapshot_restored","queue_test_mode"):
                        setattr(app,field,value)
                    elif field in ("teams_message_id","guild_id","channel_id","queue_type"):
                        snapshot[field] = value
                    elif field == "swap":
                        app.last_blue_team,app.last_red_team = app.last_red_team,app.last_blue_team
                    else:
                        app.last_blue_team[0][field] = value
                    await self.restart_service()
                    self.assertIsNone(match_snapshot.one(app.last_blue_team+app.last_red_team))

    async def test_game_reaches_private_sql_only(self):
        await self.service.check()
        snapshot = self.saved()
        self.assertEqual(snapshot["source"], "riot_verified")
        stats = snapshot["performance"]
        self.assertEqual(stats["timeline"], "observed")
        self.assertEqual(stats["players"][0]["at_15"]["gold"], 5001)
        self.assertEqual(stats["duration_seconds"], 1825)
        self.app.finish_match.assert_awaited_once()
        card = json.dumps(self.app.finish_match.await_args.args[1].to_dict())
        for token in ("_match_snapshot","_draft_record","_lane_performance","at_15","champion_id",
                      "fake-puuid","SECRET","NA1-PRIVATE","timeline","riot_match_v5"):
            self.assertNotIn(token,card)
        for token in ("fake-puuid","SECRET","NA1-PRIVATE","DoNotCopy","Private"):
            self.assertNotIn(token,json.dumps(snapshot))

    async def test_staff_override_does_not_acquire_measurements(self):
        ctx = self.guild.context(self.guild.history)
        ctx._lane_performance = await lane_performance.collect(
            self.match, self.game["snapshot"], "NA1_123", AsyncMock(return_value=self.timeline))
        self.assertEqual(ctx._lane_performance["timeline"], "observed")
        self.game["_lane_performance"] = ctx._lane_performance
        self.assertTrue(await self.app.record_tournament_result(ctx, "blue", self.game))
        snapshot = self.saved("blue")
        self.assertEqual(snapshot["source"], "staff")
        self.assertIsNone(snapshot["performance"])
        self.request.assert_not_awaited()

    async def test_disabled_collection_keeps_verified_source(self):
        os.environ.pop("PCL_RIOT_PERFORMANCE")
        await self.service.check()
        snapshot = self.saved()
        self.assertEqual(snapshot["source"], "riot_verified")
        self.assertEqual(self.request.await_count, 2)
        self.assertIsNone(snapshot["performance"])

    async def test_missing_gold_is_unknown_while_other_stats_survive(self):
        del self.timeline["info"]["frames"][2]["participantFrames"]["1"]["totalGold"]
        await self.service.check()
        stats = self.saved()["performance"]
        self.assertEqual(stats["timeline"], "partial")
        self.assertIsNone(stats["players"][0]["at_15"]["gold"])
        self.assertEqual(stats["players"][0]["at_15"]["xp"], 1000)
        self.assertEqual(stats["players"][0]["kills"], 0)

    async def test_mismatched_account_or_side_cannot_settle(self):
        for field, value in (("teamId",200), ("puuid","bad-puuid")):
            with patch.dict(self.match["info"]["participants"][0], {field:value}):
                self.request.side_effect = [self.games, self.match]
                with self.assertRaises(riot.RiotError):
                    await self.service.check()
        self.app.connect.assert_not_called()
        self.app.finish_match.assert_not_awaited()

    async def test_stale_pending_record_does_not_receive_result(self):
        self.pending.side_effect = [self.game, dict(self.game, code="NEW")]
        await self.service.check()
        self.app.connect.assert_not_called()
        self.app.finish_match.assert_not_awaited()

    async def test_same_code_wrong_post_fails_closed(self):
        changed = deepcopy(self.game)
        changed["snapshot"]["teams_message_id"] += 1
        self.pending.side_effect = [self.game, changed]
        with self.assertRaises(riot.RiotError):
            await self.service.check()
        self.app.connect.assert_not_called()

    async def test_malformed_private_observation_does_not_overrule_winner(self):
        stats = await lane_performance.collect(self.match, self.game["snapshot"], "NA1_123",
                                                AsyncMock(return_value=self.timeline))
        stats["players"][0]["side"] = "red"
        with patch.object(lane_performance,"collect",return_value=stats):
            await self.service.check()
        snapshot = self.saved()
        self.assertEqual(snapshot["source"], "riot_verified")
        self.assertIsNone(snapshot["performance"])
