"""Offline wire format checks for the permanent match result post."""
import ast
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock

import discord
from discord.ext import commands
from discord.http import handle_message_parameters

import match_history_ui as ui
import pcl_ui


MATCH = 1522000000000000000
MARKER = f"PCL result {MATCH}"
ROLES = ("Top", "Jungle", "Mid", "ADC", "Support")
MODES = ("Open", "Emerald", "Diamond", "Captains Draft", "Mayrams")


def players(offset=0, mayram=False):
    return [dict(discord_id=n, name=f"Member {n}", rating=1200,
                 assigned_role=None if mayram else role)
            for n, role in enumerate(ROLES, offset)]


def card(mode="Open", **kwargs):
    mayram = mode == "Mayrams"
    return ui.build(MATCH, mode, players(1, mayram), players(6, mayram),
                    lambda r: f"<:{r}:123456789012345678>", str, mayram=mayram, **kwargs)


def controller(**context):
    tree = ast.parse(Path("bot.py").read_text(encoding="utf8"))
    classes = [c for c in tree.body if getattr(c, "name", "") in {"MatchResultView", "MatchResultConfirmView"}]
    scope = dict(discord=discord, pcl_ui=pcl_ui, **context)
    exec(compile(ast.Module(body=classes, type_ignores=[]), "bot.py", "exec"), scope)
    return scope["MatchResultView"]()


def wire(payload):
    with handle_message_parameters(**payload) as params:
        assert params.payload["flags"] & 32768
        assert params.payload["allowed_mentions"]["parse"] == []
        return params.payload["components"]


class Cards(unittest.IsolatedAsyncioTestCase):
    async def test_all_modes_including_test_queues(self):
        controls = controller()
        self.addCleanup(controls.stop)
        for mode in MODES:
            for testing in (False, True):
                with self.subTest(mode=mode, testing=testing):
                    embed = card(mode, testing=testing)
                    nodes = wire(ui.payload(embed, controls, marker=MARKER, edit=False))
                    self.assertEqual([c["type"] for c in nodes], [17])
                    items = nodes[0]["components"]
                    self.assertEqual([c["type"] for c in items], [10, 14, 10, 14, 10, 14, 1])
                    self.assertEqual([b["label"] for b in items[-1]["components"]],
                                     ["Blue Victory", "Red Victory"])
                    text = items[0]["content"]
                    self.assertIn("🏆 PCL | Match Result", text)
                    self.assertIn(str(MATCH), text)
                    self.assertIn(mode, text)
                    self.assertIn("<t:", text)
                    self.assertEqual("Test" in text, testing)
                    for n, color in ((2, "🔵 Blue Team"), (4, "🔴 Red Team")):
                        section = items[n]["content"]
                        self.assertIn(color, section)
                        self.assertEqual(section.count("Member "), 5)
                        self.assertEqual(section.count("<:"), 0 if mode == "Mayrams" else 5)
                    self.assertTrue(pcl_ui.marked(NS(embeds=[], components=[
                        discord.components._component_factory(nodes[0])]), MARKER))

    async def test_final_snapshot_survives_json_and_clears_buttons(self):
        for mode in MODES:
            for side in ("blue", "red"):
                changes = {1: (None, 15), 6: (None, -18)}
                if mode == "Mayrams":
                    changes = {1: (1215, 15), 6: (1182, -18)}
                embed = card(mode, winner=side, actor=700, changes=changes)
                restored = discord.Embed.from_dict(json.loads(json.dumps(embed.to_dict())))
                payload = ui.payload(restored, None, marker=MARKER, edit=True)
                self.assertIsNone(payload["embed"])
                nodes = wire(payload)
                self.assertEqual(len(nodes), 1)
                self.assertFalse(any(c["type"] in (1, 2) for c in pcl_ui.walk(nodes)))
                text = str(nodes)
                self.assertIn(f"{side.title()} Team · Victory", text)
                self.assertIn("Recorded by <@700>", text)
                self.assertIn("+15", text)
                self.assertIn("-18", text)
                if mode == "Mayrams":
                    self.assertIn("1,215", text)
                    self.assertIn("Mayrams ratings only", text)

    async def test_test_result_and_automated_result(self):
        test = card(testing=True, winner="blue", actor=8, changes={1: (1200, 19)})
        text = str(wire(ui.payload(test, None, marker=MARKER, edit=True)))
        self.assertIn("Blue Team · Victory", text)
        self.assertIn("no ratings changed", text)
        self.assertNotIn("+19", text)
        self.assertIn("Recorded automatically", card(winner="red").footer.text)

    async def test_names_and_large_optional_notes(self):
        team = players(1)
        team[0]["name"] = "@everyone\n**⚔️**" * 100
        result = ui.build(MATCH, "Open", team, players(6), str, str, winner="red", actor=15)
        for i in range(8):
            result.add_field(name=str(i), value="x" * 900)
        payload = ui.payload(result, None, marker=MARKER, edit=True)
        self.assertLessEqual(payload["view"].content_length(), 4000)
        text = str(wire(payload))
        self.assertNotIn("@everyone", text)
        self.assertIn("Recorded by <@15>", text)
        self.assertIn("Member 10", text)

    async def test_concurrent_publish_swap_restart_final_and_next_game(self):
        import match_posts
        from queue_history_fixture import Server

        history = Server().history
        controls = controller()
        self.addCleanup(controls.stop)
        send = history.send

        async def delayed_send(**payload):
            await asyncio.sleep(0)
            return await send(**payload)

        history.send = delayed_send
        initial = card()
        posts = await asyncio.gather(*(match_posts.render(history, MATCH, None, initial, controls)
                                       for _ in range(3)))
        self.assertEqual(len(history.posts), 1)
        first = posts[0]
        self.assertTrue(all(p.id == first.id for p in posts))
        self.assertTrue(pcl_ui.marked(first, MARKER))
        blue, red = players(1), players(6)
        blue[0], red[0] = red[0], blue[0]
        swapped = ui.build(MATCH, "Open", blue, red, str, str)
        edited = await match_posts.render(history, MATCH, first.id, swapped, controls)
        self.assertEqual(edited.id, first.id)
        self.assertIn("Member 6", pcl_ui.text(edited).split("🔴")[0])
        self.assertEqual(len(edited.components), 1)

        # Simulate lost in-memory message identity and repeated delivery after a restart.
        done = ui.build(MATCH, "Open", blue, red, str, str, winner="red", actor=12,
                        changes={1: (None, 15), 6: (None, -15)})
        for mid in (None, first.id):
            final = await match_posts.render(history, MATCH, mid, done)
            self.assertEqual(final.id, first.id)
            self.assertEqual(len(final.components), 1)
            self.assertIn("Recorded by <@12>", pcl_ui.text(final))
            self.assertFalse(any(c["type"] == 2 for c in pcl_ui.walk(pcl_ui.components(final))))
        self.assertTrue(ui.completed(final, MARKER))
        with self.assertRaises(ValueError):
            await match_posts.render(history, MATCH, first.id, initial, controls)
        with self.assertRaises(ValueError):
            await match_posts.render(history, MATCH + 1, first.id, initial, controls)
        saved = pcl_ui.text(final)
        next_card = ui.build(MATCH + 1, "Open", blue, red, str, str)
        another = await match_posts.render(history, MATCH + 1, None, next_card, controls)
        self.assertNotEqual(another.id, first.id)
        self.assertEqual(len(history.posts), 2)
        self.assertEqual(pcl_ui.text(history.posts[first.id]), saved)

        reopened = await match_posts.render(history, MATCH, first.id, swapped, controls, reopen=True)
        self.assertEqual(reopened.id, first.id)
        self.assertFalse(ui.completed(reopened, MARKER))
        self.assertEqual(len(history.posts), 2)

    async def test_restarted_listener_handles_both_nested_buttons_privately(self):
        import match_posts
        from queue_history_fixture import Server

        server = Server()
        post = await match_posts.render(server.history, MATCH, None, card(), controller())
        actions = [c for c in pcl_ui.walk(pcl_ui.components(post)) if c["type"] == 2]
        self.assertEqual(len(actions), 2)
        for _ in range(2):
            client = commands.Bot(command_prefix="!", intents=discord.Intents.none())
            listener = controller(last_match_history_message_id=post.id, queue_locked=True, queue_test_mode=False,
                                  match_revision=7,
                                  last_match_history_channel_id=server.history.id, match_posts=match_posts,
                                  is_admin_member=lambda member: member == server.staff)
            client.add_view(listener)
            for button, side in zip(actions, ("blue", "red")):
                for member in (server.staff, NS(id=32)):
                    respond = AsyncMock()
                    click = NS(message=post, user=member, data=button, guild=server, channel=server.history,
                               response=NS(send_message=respond))
                    client._connection._view_store.dispatch_view(2, button["custom_id"], click)
                    await asyncio.sleep(0)
                    respond.assert_awaited_once()
                    kwargs = respond.await_args.kwargs
                    self.assertTrue(kwargs["ephemeral"])
                    if member == server.staff:
                        self.assertEqual(kwargs["view"].winner, side)
                        kwargs["view"].stop()
                    else:
                        self.assertNotIn("view", kwargs)
            listener.stop()
