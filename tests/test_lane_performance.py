"""Test optional private measurements with fictional matches and no HTTP traffic."""
from copy import deepcopy
import asyncio
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

import lane_performance as perf
import riot_integration as riot


def fixture():
    ids = list(range(101,111))
    puuids = {str(uid): f"fake-puuid-{uid}" for uid in ids}
    sides = [dict(discord_id=uid, name="Private") for uid in ids]
    snapshot = dict(blue=sides[:5], red=sides[5:], puuids=puuids)
    game = dict(code="NA1-PRIVATE", token="SECRET", status="pending", snapshot=snapshot)
    games = [dict(region="NA1", gameId=123, shortCode=game["code"])]
    participants = [
        dict(participantId=n, puuid=puuids[str(uid)], summonerName="DoNotCopy", teamId=100 if n<=5 else 200,
             teamPosition=list(perf.POSITIONS)[(n-1)%5], championId=31+n, kills=n-1, deaths=2,
             assists=4, goldEarned=13000+n, totalDamageDealtToChampions=17650+n,
             totalMinionsKilled=100, neutralMinionsKilled=n)
        for n,uid in enumerate(ids,1)]
    metadata = dict(participants=list(puuids.values()), matchId="NA1_123")
    match = dict(metadata=metadata, info=dict(
        gameDuration=1825, mapId=11, gameType="CUSTOM_GAME", platformId="NA1", participants=participants,
        teams=[dict(teamId=100,win=False),dict(teamId=200,win=True)]))
    frames = [dict(timestamp=ms, participantFrames={
        str(n): dict(participantId=n, totalGold=base+n, xp=1000, minionsKilled=10,
                     jungleMinionsKilled=n, goldPerSecond=0, position=dict(x=123, y=456))
        for n in range(1,11)}) for ms,base in [(0,500),(600100,3000),(900500,5000)]]
    timeline = dict(metadata=deepcopy(metadata), info=dict(
        participants=[dict(participantId=n, puuid=puuids[str(uid)]) for n,uid in enumerate(ids,1)],
        frames=frames))
    return game, games, match, timeline


class Measurements(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, PCL_RIOT_PERFORMANCE="true", PCL_RIOT_TIMELINE="true"))
        self.game, self.games, self.match, self.timeline = fixture()
        self.request = self.enterContext(patch.object(riot, "request", new_callable=AsyncMock))
        self.enterContext(patch.object(riot, "pending_game", return_value=self.game))
        self.resolve = AsyncMock()
        self.service = riot.TournamentService(self.resolve)

    async def run_service(self, third=None):
        self.request.reset_mock()
        self.resolve.reset_mock()
        self.request.side_effect = [self.games, self.match, third if third is not None else self.timeline]
        await self.service.check()
        self.resolve.assert_awaited_once()
        game, winner, mid = self.resolve.await_args.args
        self.assertEqual((winner,mid), ("red","NA1_123"))
        self.assertNotIn("_lane_performance", self.game)
        return game.get("_lane_performance")

    async def test_default_off_and_independent_gates(self):
        os.environ.pop("PCL_RIOT_PERFORMANCE")
        self.assertIsNone(await self.run_service())
        self.assertEqual(self.request.await_count,2)
        os.environ.pop("PCL_RIOT_TIMELINE")
        os.environ["PCL_RIOT_PERFORMANCE"] = "TRUE"
        data = await self.run_service()
        self.assertEqual(data["timeline"], "disabled")
        self.assertEqual(self.request.await_count,2)
        self.assertIsNone(data["players"][0]["at_15"])
        self.assertEqual(data["players"][0]["champion_id"],32)

    async def test_linked_not_array_order_and_no_raw_identifiers(self):
        self.match["info"]["participants"].reverse()
        self.timeline["info"]["participants"].reverse()
        data = await self.run_service()
        self.request.assert_awaited_with("GET","/lol/match/v5/matches/NA1_123/timeline")
        self.assertEqual((data["timeline"],data["duration_seconds"]),("observed",1825))
        self.assertEqual(len(data["players"]),10)
        first = data["players"][0]
        self.assertEqual((first["player"],first["side"],first["position"],first["cs"]),(101,"blue","Top",101))
        self.assertEqual(first["at_10"],dict(timestamp_ms=600100,gold=3001,xp=1000,cs=11))
        self.assertEqual(first["at_15"]["gold"],5001)
        self.assertEqual(first["kills"],0)
        for value in ("SECRET","Private","DoNotCopy","puuid","goldPerSecond","NA1_123","NA1-PRIVATE"):
            self.assertNotIn(value,json.dumps(data))

    async def test_null_missing_or_nonnumeric_never_zero(self):
        self.match["info"]["participants"][0].update(neutralMinionsKilled=None, deaths=True, assists="2")
        frame = self.timeline["info"]["frames"][2]["participantFrames"]["1"]
        frame.update(totalGold=0, minionsKilled=-10, xp=False)
        data = await self.run_service()
        self.assertEqual(data["timeline"],"partial")
        p = data["players"][0]
        self.assertEqual(p["at_15"]["gold"],0)
        for item in [p["cs"],p["deaths"],p["assists"],p["at_15"]["xp"],p["at_15"]["cs"]]:
            self.assertIsNone(item)

    async def test_position_requires_five_unambiguous_positions_per_side(self):
        self.match["info"]["participants"][0]["teamPosition"] = "BOTTOM"
        people = (await self.run_service())["players"]
        self.assertTrue(all(not p["position"] for p in people[:5]))
        self.assertEqual([p["position"] for p in people[5:]],list(perf.POSITIONS.values()))

    async def test_short_game_never_uses_a_terminal_frame(self):
        self.match["info"]["gameDuration"] = 599
        self.assertEqual((await self.run_service())["timeline"],"too_short")
        self.assertEqual(self.request.await_count,2)
        self.match["info"]["gameDuration"] = 899
        self.timeline["info"]["frames"][2]["timestamp"] = 899000
        data = await self.run_service()
        self.assertEqual(data["timeline"],"partial")
        self.assertIsNone(data["players"][0]["at_15"])

    async def test_missing_duration_and_old_duration_are_unknown(self):
        for seconds in (None, 1800000, False, 0):
            self.match["info"]["gameDuration"] = seconds
            self.assertIsNone((await self.run_service())["duration_seconds"])

    async def test_ties_and_distant_frames_are_not_samples(self):
        frames = self.timeline["info"]["frames"]
        frames.append(dict(frames[1],timestamp=599900))
        frames[2]["timestamp"] = 920000
        data = await self.run_service()
        self.assertEqual(data["timeline"],"unavailable")
        self.assertIsNone(data["players"][0]["at_10"])
        self.assertIsNone(data["players"][0]["at_15"])

    async def test_no_unverified_timeline_bindings(self):
        for mutate in (lambda t:t["metadata"].update(matchId="WRONG"),
                       lambda t:t["metadata"]["participants"].pop(),
                       lambda t:t["info"]["participants"][1].update(puuid="different"),
                       lambda t:t["info"]["participants"][0].update(participantId=2),
                       lambda t:t["info"]["frames"][2]["participantFrames"].pop("6"),
                       lambda t:t["info"]["frames"][2]["participantFrames"]["1"].update(participantId=6)):
            t = deepcopy(self.timeline)
            mutate(t)
            data = await self.run_service(t)
            self.assertEqual(data["timeline"],"invalid")
            self.assertIsNone(data["players"][0]["at_10"])
            self.assertEqual(data["players"][0]["gold"],13001)

    async def test_missing_participant_ids_never_uses_roster_index(self):
        self.match["info"]["participants"][2].pop("participantId")
        data = await self.run_service()
        self.assertEqual(data["timeline"],"invalid")
        self.assertEqual(self.request.await_count,2)
        self.assertEqual(data["players"][2]["position"],"Mid")

    async def test_optional_fetch_failures_preserve_observed_summary(self):
        for error in (TimeoutError(), riot.RiotError("Denied"), ConnectionError()):
            data = await self.run_service(error)
            self.assertEqual(data["timeline"],"unavailable")
            self.assertEqual(data["duration_seconds"],1825)

    async def test_timeline_request_is_bounded_and_cancelled(self):
        cancelled = asyncio.Event()
        async def wait(*args):
            try:
                await asyncio.sleep(20)
            finally:
                cancelled.set()
        with patch.object(perf,"TIMEOUT_SECONDS",0.02):
            data = await asyncio.wait_for(perf.collect(self.match,self.game["snapshot"],"NA1_123",wait), 1)
        self.assertEqual(data["timeline"],"unavailable")
        self.assertTrue(cancelled.is_set())

    async def test_invalid_roster_or_untrusted_match_never_reaches_analytics(self):
        self.match["info"]["participants"][0]["teamId"] = 200
        with patch.object(perf,"collect", new_callable=AsyncMock) as capture:
            with self.assertRaises(riot.RiotError):
                await self.run_service()
            capture.assert_not_awaited()
            self.resolve.assert_not_awaited()

    async def test_any_reducer_error_preserves_authoritative_result(self):
        with patch.object(perf,"collect", side_effect=ValueError("optional")):
            self.assertIsNone(await self.run_service())
