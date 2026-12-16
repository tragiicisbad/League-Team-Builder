"""Persistent Components V2 dispatch and game isolation without a Discord gateway."""

import asyncio
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

import discord
from postgres_relationships_smoke import TEAM
from queue_history_fixture import Server
from test_pcl_ui import click, wire

import match_history_ui
import pcl_ui
import rematch_discord as ui
import rematch_store as store
import voice_lobbies


def fixture():
    return {
        "guild": 42,
        "series": "fixture",
        "token": "a" * 32,
        "state": "offer",
        "deadline": 1999999999,
        "accepted": [],
        "ready": [],
        "games": [84],
        "mode": "open",
        "score": [1, 0],
        "teams": store.roster(TEAM[:5], TEAM[5:], "open"),
    }


class Rematch(unittest.IsolatedAsyncioTestCase):
    def test_modes_and_untrusted_players(self):
        for mode in ("emerald", "diamond", "open", "captains", "mayram"):
            players = [dict(p, draft_captain=i in (0, 5)) for i, p in enumerate(TEAM)]
            self.assertEqual(len(store.roster(players[:5], players[5:], mode)), 10)
            for flag in ("test_player", "test_mode", "simulated", "synthetic", "bot"):
                self.assertIsNone(
                    store.roster(
                        [dict(players[0], **{flag: True})] + players[1:5],
                        players[5:],
                        mode,
                    )
                )
        self.assertIsNone(store.roster(TEAM[:5], TEAM[:5], "open"))
        self.assertIsNone(store.roster(TEAM[:5], TEAM[5:], "captains"))
        self.assertIsNone(store.roster(TEAM[:5], TEAM[5:], "practice"))

    def test_slot_and_cross_queue_conflict(self):
        app = NS(
            bot=NS(is_ready=lambda: True),
            queue_message_id=None,
            player_queue={},
            waitlist_queue={},
            ready_check=None,
            captain_draft=None,
            queue_locked=False,
            other_game=None,
            last_teams_message_id=None,
            queue_snapshot_restored=True,
            in_active_game=lambda _: False,
            riot=NS(enabled=lambda: False, pending_game=lambda: None),
        )
        self.assertEqual(ui.slot(app), "primary")
        app.queue_message_id = 42
        self.assertEqual(ui.slot(app), "other")
        app.other_game = {"locked": True}
        self.assertIsNone(ui.slot(app))
        self.assertFalse(ui.damaged(app, fixture()))
        app.waitlist_queue[TEAM[0]["discord_id"]] = {}
        self.assertTrue(ui.damaged(app, fixture()))
        app.bot.season_transition = True
        self.assertIsNone(ui.slot(app))

    def test_lineup_and_renewed_voice(self):
        d = fixture()
        d["mode"] = "captains"
        for i in (1, 7):
            d["teams"][i][2] = True
        members = {p[0]: NS(bot=False, is_timed_out=lambda: False) for p in d["teams"]}
        app = NS(
            get_player=lambda uid: {"discord_id": uid, "rating": 1234},
            penalties=NS(restriction=lambda _: None),
            queue_eligibility=Mock(return_value=None),
            awaiting_return=lambda *_: False,
            apply_high_rating_fill_rule=lambda p: p,
        )
        blue, red = ui.lineup(app, d, members)
        self.assertEqual(
            store.roster(blue, red, "captains"), d["teams"][5:] + d["teams"][:5]
        )
        caps = NS(captains=[d["teams"][7][0], d["teams"][1][0]], confirmed=[True, True])
        self.assertEqual(
            voice_lobbies.seed(42, 85, "captains", blue, red, False, caps)["id"], 85
        )
        app.queue_eligibility.return_value = "Rank changed"
        with self.assertRaises(ValueError):
            ui.lineup(app, d, members)
        app.queue_eligibility.assert_called_with(
            {"discord_id": blue[0]["discord_id"], "rating": 1234}, "captains"
        )

    def test_endings(self):
        d = dict(fixture(), state="done", reason="Expired")
        self.assertNotIn("Series complete", ui.summary(d))
        d.update(games=[84, 85], score=[1, 1])
        self.assertIn("Tie", ui.summary(d))
        d["score"] = [0, 2]
        self.assertIn("Team B wins", ui.summary(d))
        self.assertIn(str(d["teams"][0][0]), ui.summary(d))
        self.assertNotIn(str(d["teams"][9][0]), ui.summary(d))

    async def test_wire_dispatch_and_retirement(self):
        d = fixture()
        server = Server()
        embed = discord.Embed(title="Blue Victory").set_footer(text="Recorded")

        def render():
            return wire(
                match_history_ui.payload(
                    embed, None, marker="PCL result 84", edit=True, series=d
                )["view"]
            )

        post = render()
        self.assertEqual(len(post.components), 1)
        buttons = [c for c in pcl_ui.walk(pcl_ui.components(post)) if c["type"] == 2]
        self.assertEqual([b["style"] for b in buttons], [3, 4])
        for b in buttons:
            client = discord.Client(intents=discord.Intents.none())
            client.add_dynamic_items(ui.Choice)
            i = click()
            i.client = client
            i.guild = server
            i.message = post
            i.channel = server.history
            done = asyncio.Event()

            async def vote(event, yes, token, b=b, done=done):
                event.response.defer.assert_awaited_once()
                self.assertEqual(yes, b["style"] == 3)
                self.assertEqual(token, d["token"])
                done.set()
                return "Recorded"

            client.rematches = NS(vote=vote)
            client._connection._view_store.dispatch_view(2, b["custom_id"], i)
            await asyncio.wait_for(done.wait(), 1)
            self.assertTrue(i.followup.send.await_args.kwargs["ephemeral"])
        d.update(state="done", reason="Declined")
        self.assertFalse(
            any(c["type"] == 2 for c in pcl_ui.walk(pcl_ui.components(render())))
        )

    async def test_dashboard_admin_boundary(self):
        for admin in (False, True):
            i = click()
            page = ui.Page(NS(app=NS()), Server(), 9, "Queue")
            with (
                patch.object(ui, "authorized", AsyncMock(return_value=admin)),
                patch.object(ui, "db", AsyncMock(side_effect=[(True, 2), [fixture()]])),
            ):
                await ui.manage(page, i)
            post = wire(i.edit_original_response.await_args.kwargs["view"])
            labels = [
                b["label"]
                for b in pcl_ui.walk(pcl_ui.components(post))
                if b["type"] == 2
            ]
            self.assertEqual("Set limit" in labels, admin)
            self.assertIn("Cancel", labels)
            self.assertIn("0/10", pcl_ui.text(post))
