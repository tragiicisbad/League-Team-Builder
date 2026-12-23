import asyncio
import unittest
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, Mock, patch

import lobby_host


class LobbyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        players = [dict(discord_id=i) for i in range(1, 11)]
        self.ns = dict(last_blue_team=players[:5], last_red_team=players[5:], queue_locked=True,
                       last_teams_message_id=42, last_match_history_message_id=43,
                       last_match_history_channel_id=44, queue_snapshot_restored=True,
                       match_guild_id=lambda: 1, result_lock=asyncio.Lock(),
                       team_generation_lock=asyncio.Lock(), save_queue_snapshot=Mock(),
                       sync_history=AsyncMock(return_value=True))
        allow = patch.object(lobby_host.result_votes.match_posts, "allowed", return_value=True)
        allow.start()
        self.addCleanup(allow.stop)

    async def press(self, uid, mid=43):
        it = Obj(guild=Obj(id=1), channel=Obj(id=44), user=Obj(id=uid, bot=False),
                 message=Obj(id=mid), response=AsyncMock(), followup=AsyncMock())
        await lobby_host.claim(self.ns, it)
        self.assertTrue(it.followup.send.call_args.kwargs["ephemeral"])

    @patch("lobby_host.riot_id", return_value="Example#NA1")
    async def test_first_wins_and_survives_swap(self, lookup):
        await asyncio.gather(self.press(1), self.press(2))
        lookup.assert_called_once_with(1)
        self.ns["save_queue_snapshot"].assert_called_once()
        self.ns["last_blue_team"], self.ns["last_red_team"] = self.ns["last_red_team"], self.ns["last_blue_team"]
        self.ns["match_revision"] = 2
        restored = dict(self.ns, lobby_hosts=lobby_host.snapshot(self.ns))
        self.assertIn("<@1> • Add `Example#NA1`", lobby_host.summary(restored, None))
        restored["last_teams_message_id"] = 50
        self.assertFalse(lobby_host.snapshot(restored))

    @patch("lobby_host.riot_id", return_value=None)
    async def test_guard(self, lookup):
        await self.press(11)
        await self.press(1, 99)
        self.ns["queue_test_mode"] = True
        await self.press(1)
        self.ns["queue_test_mode"] = False
        await self.press(1)
        lookup.assert_called_once_with(1)
        self.ns["save_queue_snapshot"].assert_not_called()

    @patch("lobby_host.riot_id", return_value="Example#NA1")
    async def test_parallel(self, lookup):
        other = dict(lobby_host.result_votes.slots(self.ns)[0][0], teams_message=60, history_message=61)
        self.ns["other_game"] = other
        await self.press(1)
        await self.press(2, 61)
        self.assertIn("<@2>", lobby_host.summary(self.ns, other))
        self.assertIn("<@1>", lobby_host.summary(self.ns, None))

    @patch("lobby_host.riot_id", return_value="Example#NA1")
    async def test_failed_save(self, lookup):
        self.ns["save_queue_snapshot"].side_effect = OSError()
        with self.assertLogs(level="ERROR"):
            await self.press(1)
        self.assertFalse(lobby_host.snapshot(self.ns))
        self.ns["sync_history"].assert_not_called()

    def test_identity(self):
        approved = Mock(return_value="https://op.gg/lol/summoners/na/Test%20Name-NA1")
        linked = Mock(return_value=dict(game_name="Other", tag_line="123"))
        with patch.dict("sys.modules", profile_accounts=Obj(approved_profile_url=approved),
                        riot_integration=Obj(account=linked)):
            self.assertEqual(lobby_host.riot_id(5), "Test Name#NA1")
            approved.return_value = None
            self.assertEqual(lobby_host.riot_id(5), "Other#123")
            linked.return_value = dict(game_name="`<@123>", tag_line="123")
            self.assertIsNone(lobby_host.riot_id(5))
