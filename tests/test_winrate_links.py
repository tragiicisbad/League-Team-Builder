import pcl_ui
import ast
import logging
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock
from urllib.parse import quote

import discord
import psycopg

from opgg_profiles import parse_profile
from pcl_ratings import rank_for_rating


def winrate_namespace(rows, lookup):
    tree = ast.parse(Path("bot.py").read_text(encoding="utf-8"))
    definitions = [node for node in tree.body if getattr(node, "name", "") in {
        "format_winrate_medal", "format_season_rating_change", "add_winrate_rows_to_embed",
        "build_winrate_embed", "update_winrate_channel",
    }]
    namespace = {"pcl_ui":pcl_ui,
        "discord": discord, "psycopg": psycopg, "logging": logging, "re": re,
        "approved_profile_urls": lookup,
        "get_winrate_page": Mock(side_effect=lambda limit, offset: rows[offset:offset + limit]),
        "rank_for_rating": rank_for_rating, "rank_emoji": lambda rank: f"<:{rank.split()[0]}:123456789012345678>",
        "role_emoji": lambda role: f"<:{role}:123456789012345678>", "role_display_name": str,
        "WINRATE_CHANNEL_NAME": "winrates", "WINRATE_AUTOUPDATE_PAGES": 3, "WINRATE_PLAYERS_PER_PAGE": 10,
        "MIN_WINRATE_GAMES": 5, "COLOR_PROFILE": 1, "bot": SimpleNamespace(user=object()),
    }
    exec(compile(ast.Module(body=definitions, type_ignores=[]), "bot.py", "exec"), namespace)
    return namespace


def row(uid, name, rating=2600):
    return name, "Diamond II", rating, "Bot", "Top", 21, 7, 620, uid


class WinrateLinkTests(unittest.IsolatedAsyncioTestCase):
    def test_only_approved_names_link_by_id_and_command_stays_plain(self):
        url = "https://op.gg/lol/summoners/kr/%ED%95%9C%EA%B8%80-KR1"
        name = "한글 [name]*"
        lookup = Mock(return_value={42: url})
        ns = winrate_namespace([row(41, name), row(42, name)], lookup)
        build = ns["build_winrate_embed"]
        board = build(compact_top_10=True)
        lookup.assert_called_once_with([41, 42])
        self.assertIn(r"한글 \[name\]\*", board.fields[0].name)
        self.assertNotIn(url, board.fields[0].value)
        heading, first_stat, second_stat = board.fields[1].value.splitlines()
        self.assertTrue(heading.startswith("🥈 <:Diamond:"))
        self.assertIn(r"**[한글 \[name\]\*](" + url + ")**", heading)
        self.assertIn("`75.0% WR`  •  `21W - 7L`  •  `28 GP`", first_stat)
        self.assertIn("`2600` rating  •  `+620` season", second_stat)
        self.assertEqual("\n".join((first_stat, second_stat)), board.fields[0].value)
        command = build()
        lookup.assert_called_once()
        self.assertTrue(command.fields[1].name.endswith(name))
        self.assertNotIn(url, str(command.to_dict()))

    def test_long_names_and_urls_fit_without_losing_rows_or_stats(self):
        rows = [row(uid, "a" * 160 + "[extra]") for uid in range(10)]
        profiles = {}
        for uid in range(10):
            base = "https://op.gg/lol/summoners/kr/" + quote("漢" * 51) + str(uid)
            url = base + "a" * (500 - len(base) - len("-KR1")) + "-KR1"
            self.assertEqual(parse_profile(url).url, url)
            profiles[uid] = url
        ns = winrate_namespace(rows, Mock(return_value=profiles))
        embed = ns["build_winrate_embed"](compact_top_10=True)
        self.assertLessEqual(len(embed), 6000)
        self.assertEqual(len(embed.fields), 10)
        self.assertIn(profiles[0], embed.fields[0].value)
        self.assertIn("…", embed.fields[0].value)
        for field in embed.fields:
            self.assertLessEqual(len(field.value), 1024)
            self.assertLessEqual(len(field.name), 256)
            self.assertIn("`75.0% WR`", field.value)
            self.assertIn("`+620` season", field.value)
            self.assertNotIn("OP.GG", field.value)

    async def test_refresh_edits_all_pages_and_rechecks_public_associations(self):
        first = "https://op.gg/lol/summoners/na/First-NA1"
        replacement = "https://op.gg/lol/summoners/na/Replacement-NA1"
        approvals = {uid: first for uid in (0, 10, 20)}
        lookup = Mock(side_effect=lambda ids: {uid: approvals[uid] for uid in ids if uid in approvals})
        namespace = winrate_namespace([row(uid, f"Player {uid}") for uid in range(30)], lookup)
        bot = namespace["bot"]
        existing = [SimpleNamespace(id=page, author=bot.user, components=[],
                                    embeds=[discord.Embed(title=f"Top Winrates Page {page}")],
                                    edit=AsyncMock()) for page in (1, 2, 3)]
        other = SimpleNamespace(id=4, author=bot.user, components=[], embeds=[discord.Embed(title="Top Ratings")], edit=AsyncMock())

        async def history(*, limit):
            yield other
            for message in reversed(existing):
                yield message

        channel = SimpleNamespace(name="winrates", history=history, send=AsyncMock())
        update = namespace["update_winrate_channel"]
        guild = SimpleNamespace(text_channels=[channel])
        await update(guild)
        for uid, message in zip((0, 10, 20), existing):
            fields = message.edit.call_args.kwargs["view"].children[0].children[2:]
            self.assertIn(f"**[Player {uid}]({first})**", fields[0].content)
            self.assertEqual(len(fields), 11)
            if uid:
                self.assertTrue(fields[0].content.startswith(f"`#{uid + 1}`"))
        self.assertEqual([call.args[0] for call in lookup.call_args_list],
                         [list(range(start, start + 10)) for start in (0, 10, 20)])
        approvals.pop(0)
        approvals[10] = replacement
        approvals[21] = first
        await update(guild)
        self.assertTrue("Player 0" in existing[0].edit.call_args.kwargs["view"].children[0].children[2].content)
        self.assertIn(replacement, existing[1].edit.call_args.kwargs["view"].children[0].children[2].content)
        self.assertIn(f"**[Player 21]({first})**", existing[2].edit.call_args.kwargs["view"].children[0].children[3].content)
        lookup.side_effect = psycopg.OperationalError("unavailable")
        with self.assertLogs(level="WARNING"):
            await update(guild)
        for message in existing:
            self.assertEqual(message.edit.await_count, 3)
            self.assertNotIn("https://", str(message.edit.call_args.kwargs["view"].to_components()))
        other.edit.assert_not_awaited()
        channel.send.assert_not_awaited()
