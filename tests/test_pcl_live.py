import unittest
from unittest.mock import AsyncMock, Mock, patch

from pcl_live import Broadcasts
from pcl_live_links import Link


class BroadcastTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.members = [1, 2, 3, 4, 5]
        self.links = [
            Link(1, "11", "a", True, False, "confirmed"),
            Link(2, "12", "b", False, True, None),
            Link(3, "13", "c", True, True, "stale"),
            Link(4, "14", "d", True, True, None),
            Link(5, "15", "e", False, False, None),
            Link(6, "16", "f", True, True, None),
        ]
        self.rows = {l.twitch_id: dict(user_login=l.login, user_name=l.login.upper(),
                                      game_name="League of Legends", title="hello",
                                      viewer_count=20, thumbnail_url="", user_id=l.twitch_id)
                     for l in self.links}
        self.client, self.discord = AsyncMock(), AsyncMock()
        self.client.get_streams.return_value = self.rows
        self.live = Broadcasts(lambda: (42, 42, self.members), lambda: {},
                               Mock(return_value=self.links), self.client, self.discord, {4})

    async def test_consent_surfaces_and_revoked_member(self):
        await self.live.poll()
        self.client.get_streams.assert_awaited_once_with(["11", "12", "13"])
        self.discord.sync.assert_awaited_once_with({2, 3})
        self.assertEqual([s["login"] for s in self.live.public()], ["a", "c"])
        self.members.remove(1)
        self.assertEqual([s["login"] for s in self.live.public()], ["c"])
        self.assertEqual(set(self.live.public()[0]), {"login", "display_name", "game_name",
                             "title", "viewer_count", "thumbnail_url", "match"})

    async def test_match_requires_current_confirmation_and_league(self):
        await self.live.poll()
        seat = {"id": "confirmed", "number": 42, "role": "Mid"}
        with patch("pcl_live.match_for", return_value=seat):
            self.assertEqual([s["match"] for s in self.live.public()], [seat, None])
            self.rows["11"]["game_name"] = "Other"
            self.assertIsNone(self.live.public()[0]["match"])
        self.assertIsNone(self.live.public()[0]["match"])

    async def test_website_opt_in_tracks_live_roster_without_confirming_pov(self):
        players = [dict(discord_id=i, assigned_role="Mid") for i in range(1, 11)]
        game = dict(locked=True, test_mode=False, queue_type="open", game_number=42,
                    teams_message=101, revision=0, blue=players[:5], red=players[5:])
        snapshot = {"other_game": game}
        self.live.snapshot = lambda: snapshot
        self.links[0] = self.links[0]._replace(match=None)
        await self.live.poll()
        cards = self.live.public()
        self.assertEqual([c["login"] for c in cards], ["a", "c"])
        for card in cards:  # No confirmation and stale confirmation both get labels only.
            self.assertIsNone(card["match"])
            self.assertEqual(card["active_game"], {"number": 42, "role": "Mid"})
        players[0]["assigned_role"] = "Support"
        game["revision"] += 1
        self.assertEqual(self.live.public()[0]["active_game"]["role"], "Support")
        self.rows["11"]["game_name"] = "Chess"
        self.assertNotIn("active_game", self.live.public()[0])
        self.rows["11"]["game_name"] = "League of Legends"
        snapshot["pending_results"] = {"101": {}}
        self.assertTrue(all("active_game" not in c for c in self.live.public()))
        self.client.get_streams.assert_awaited_once()

    async def test_unlink_during_network_request(self):
        async def racing(ids):
            self.live.invalidate()
            return self.rows
        self.client.get_streams.side_effect = racing
        await self.live.poll()
        self.assertFalse(self.live.public())
        self.assertTrue(self.live.refresh.is_set())
        self.discord.sync.assert_not_awaited()

    async def test_offline_and_outage_expiry(self):
        await self.live.poll()
        self.live.updated -= 130
        self.assertFalse(self.live.public())
        self.rows.clear()
        await self.live.poll()
        self.discord.sync.assert_awaited_with(set())
        self.assertFalse(self.live.public())

    async def test_no_opt_ins_no_twitch_call(self):
        self.members.clear()
        await self.live.poll()
        self.client.get_streams.assert_not_awaited()
        self.discord.sync.assert_awaited_with(set())
