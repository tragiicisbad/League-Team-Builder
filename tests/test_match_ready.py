"""Discord payload and edit coverage for the queue-side matchup only."""
import ast
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase

import discord
from discord.http import handle_message_parameters

import match_ready
import pcl_ui
import voice_lobbies
from pcl_ratings import ROLES, rank_for_rating
from queue_history_fixture import Server


class MatchReadyTests(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        names = {"clean_assigned_line", "build_teams_embed", "role_rating", "lane_balance_stats",
                 "calculate_current_team_totals", "history_footer", "update_teams_message"}
        tree = ast.parse(Path("bot.py").read_text(encoding="utf8"))
        cls.code = compile(ast.Module(body=[n for n in tree.body if getattr(n, "name", None) in names],
                                      type_ignores=[]), "bot.py", "exec")

    def setUp(self):
        self.server = Server()
        self.bot = NS(get_guild=lambda _: self.server, get_channel=self.server.get_channel, user=self.server.me)
        self.teams = [[dict(name="Fixture", discord_id=base + i, rating=900, assigned_role=role,
                            role_ratings={role: 1200 + i * 100})
                       for i, role in reversed(list(enumerate(ROLES)))] for base in (10, 20)]
        self.ns = dict(ROLES=ROLES, last_blue_team=self.teams[0], last_red_team=self.teams[1],
                       active_queue_type="open", discord=discord, match_ready=match_ready, bot=self.bot,
                       rank_for_rating=rank_for_rating, membership_guild_id=lambda: 42,
                       match_posts=NS(history=lambda g: g.history), COINS_ENABLED=False,
                       queue_heading=lambda: self.ns["active_queue_type"], queue_color=lambda: 123,
                       MAX_LANE_RATING_DIFF=400, role_emoji=lambda r: f"<:{r}:111111111111111111>",
                       rank_emoji=lambda r: "<:rank:222222222222222222>")
        exec(self.code, self.ns)
        self.build = self.ns["build_teams_embed"]

    async def test_captains_rank_art_uses_position_rating_not_external_rank(self):
        from unittest.mock import AsyncMock
        import rank_icons

        tree = ast.parse(Path("bot.py").read_text(encoding="utf8"))
        helper = next(n for n in tree.body if getattr(n, "name", "") == "rank_emoji")
        exec(compile(ast.Module(body=[helper], type_ignores=[]), "bot.py", "exec"), self.ns)
        self.ns["RANK_EMOJIS"] = {}
        self.ns["active_queue_type"] = "captains"
        green = "<:pcl_rank_emerald_v1:111111111111111111>"
        blue = "<:pcl_rank_platinum_v1:222222222222222222>"
        self.bot.fetch_application_emojis = AsyncMock(return_value=[])
        self.bot.create_application_emoji = AsyncMock(side_effect=[green, blue])
        await rank_icons.sync(self.bot, 42, self.ns["RANK_EMOJIS"])
        for team, rating in zip(self.teams, (2385, 1670)):
            player = next(p for p in team if p["assigned_role"] == "Jungle")
            player["role_ratings"]["Jungle"] = rating
        card = self.build(ranks={11: " — Emerald III", 21: " — Diamond IV"})
        with handle_message_parameters(embed=card) as params:
            fields = params.payload["embeds"][0]["fields"]
            self.assertIn(f"{green} **2,385** — Emerald III", fields[0]["value"])
            self.assertIn(f"{blue} **1,670** — Diamond IV", fields[1]["value"])

    def test_paired_fields_and_rank_links(self):
        suffix = " — [Gold III](https://op.gg/lol/summoners/na/Example-NA1)"
        for mode in ("open", "diamond", "emerald", "captains"):
            self.ns["active_queue_type"] = mode
            card = self.build(ranks={10: suffix})
            with handle_message_parameters(embed=card) as params:
                self.assertEqual(len(params.payload["embeds"]), 1)
                self.assertNotIn("components", params.payload)
            self.assertEqual([f.inline for f in card.fields], [True, True, False])
            for i, side in enumerate(("BLUE", "RED")):
                field = card.fields[i]
                self.assertIn(side, field.name)
                self.assertIn("7,000", field.name)
                self.assertEqual(len(field.value.splitlines()), 5)
                for j, row in enumerate(field.value.splitlines()):
                    self.assertIn(f"**{ROLES[j]}**", row)
                    self.assertIn(f"<@{10 + 10*i + j}>", row)
                    self.assertIn("<:rank:", row)
                    self.assertIn(f"**{1200 + j*100:,}**", row)
            self.assertIn(suffix[3:], card.fields[0].value)
            self.assertNotIn("N/A", card.fields[1].value)
            self.assertNotIn("role rating", str(card.to_dict()))
            self.assertEqual(self.teams[0][0]["assigned_role"], "Support")

    def test_long_links_and_test_names(self):
        self.teams[1][0].update(test_player=True, name="🦊星" * 200)
        url = "https://op.gg/lol/summoners/na/" + "a" * 420
        card = self.build(ranks={i: f" — [Master]({url})" for i in (10, 11)})
        self.assertLessEqual(len(card), 6000)
        self.assertLessEqual(len(card.fields), 25)
        self.assertTrue(all(len(f.value.encode("utf-16-le")) <= 2048 for f in card.fields))
        fields = [f for f in card.fields if f.inline]
        self.assertGreater(len(fields), 2)
        for left, right in zip(fields[::2], fields[1::2]):
            self.assertEqual(left.value.count("\n"), right.value.count("\n"))
        self.assertEqual(str(card.to_dict()).count(url), 2)
        self.assertIn("🦊", str(card.to_dict()))
        self.assertNotIn("<@24>", str(card.to_dict()))

    async def test_mayram_voice_and_swap_refresh(self):
        self.ns["active_queue_type"] = "mayram"
        for team in self.teams:
            for player in team:
                del player["assigned_role"]
        card = self.build()
        self.assertEqual(len(card.fields), 2)
        self.assertIn("4,500", card.fields[0].name)
        self.assertNotIn("Top", card.fields[0].value)
        post = await self.server.queues.send(embed=card)
        game = dict(channel=10, message=post.id, phase="active", rooms={})
        await voice_lobbies.publish(self.bot, game)
        self.ns.update(last_teams_channel_id=10, last_teams_message_id=post.id)
        self.teams[0][0], self.teams[1][0] = self.teams[1][0], self.teams[0][0]
        self.assertTrue(await self.ns["update_teams_message"](self.build()))
        await match_ready.restore(post)
        await voice_lobbies.publish(self.bot, game)
        self.assertEqual(len(self.server.queues.posts), 1)
        self.assertEqual(len(post.embeds), 1)
        blue, red, voice = post.embeds[0].fields
        self.assertTrue(blue.inline and red.inline)
        self.assertIn("<@24>", blue.value)
        self.assertEqual(voice.name, voice_lobbies.FIELD)
        self.assertFalse(post.components)

    async def test_restart_consolidates_legacy_v2_without_reposting(self):
        legacy = discord.Embed(title="Match Ready", description="Lobby code: fixture")
        for side in ("Blue Team", "Red Team", "Balance Stats"):
            legacy.add_field(name=side, value="Team")
        post = await self.server.queues.send(**pcl_ui.card(embed=legacy, split=True))
        self.assertEqual(len(post.components), 4)
        await match_ready.restore(post)
        self.assertEqual(len(post.components), 1)
        self.assertIn("Lobby code: fixture", pcl_ui.text(post))
        await voice_lobbies.publish(self.bot, dict(channel=10, message=post.id, phase="active", rooms={}))
        await match_ready.edit(post, self.build())
        self.assertEqual(len(post.components), 1)
        self.assertIn(voice_lobbies.FIELD, pcl_ui.text(post))
        self.assertFalse(post.embeds)
