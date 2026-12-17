import ast
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import match_ready
import queue_ranks as ranks

URL = "https://op.gg/lol/summoners/na/Example-NA1"


async def inline(func, *args):
    return func(*args)


class QueueRanks(IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(ranks, "_cache", {}))
        self.enterContext(patch.object(ranks.asyncio, "to_thread", inline))
        self.fetch = self.enterContext(patch.object(ranks, "draft_snapshot", AsyncMock(return_value={URL: "Gold III"})))

    async def test_cache_rechecks_approval(self):
        lookup = Mock(side_effect=[{1: URL}, {1: URL}, {1: URL}, {}])
        for _ in range(2):
            self.assertEqual(await ranks.labels((1,), lookup), {1: f" — [Gold III]({URL})"})
        self.assertEqual(await ranks.labels((1,), lookup), {})
        self.fetch.assert_awaited_once()

    async def test_revoked_during_fetch(self):
        self.assertEqual(await ranks.labels((1,), Mock(side_effect=[{1: URL}, {}])), {})

    async def test_database_failure(self):
        with self.assertLogs(level="WARNING"):
            self.assertEqual(await ranks.labels((1,), Mock(side_effect=TimeoutError)), {})
        self.fetch.assert_not_awaited()

    async def test_unknown_and_unranked(self):
        other = URL.replace("Example", "Other")
        self.fetch.return_value = {URL: "Unranked"}
        result = await ranks.labels((1, 2, 3), lambda ids: {1: URL, 2: other})
        self.assertEqual(result, {1: f" — [Unranked]({URL})", 2: f" — [N/A]({other})"})

    async def test_large_urls_keep_all_ranks(self):
        profiles = {i: URL + str(i) * 440 for i in range(10)}
        self.fetch.return_value = dict.fromkeys(profiles.values(), "Master 400 LP")
        result = await ranks.labels(tuple(profiles), lambda ids: profiles)
        self.assertLessEqual(sum(map(len, result.values())), 1100)
        for uid, url in profiles.items():
            self.assertIn(result[uid], (" — Master 400 LP", f" — [Master 400 LP]({url})"))

    def test_display_only(self):
        tree = ast.parse(Path("bot.py").read_text(encoding="utf-8"))
        names = {"clean_player_line", "clean_assigned_line"}
        nodes = [n for n in tree.body if getattr(n, "name", None) in names]
        scope = dict(match_ready=match_ready, active_queue_type="open", role_emoji=str, rank_emoji=str,
                     rank_for_rating=lambda rating: "badge", role_rating=lambda p, role: 1935,
                     calculate_overall_from_selected_roles=lambda p: 1705,
                     discord=SimpleNamespace(utils=SimpleNamespace(escape_markdown=str)))
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "bot.py", "exec"), scope)
        player = dict(discord_id=1, name="Example", primary_role="Mid", secondary_role="Bot",
                      third_role="Jungle", avoided_role="Top", assigned_role="Mid", rating=1705)
        before = player.copy()
        suffix = f" — [Gold III]({URL})"
        self.assertIn(f"Mid/Bot/Jungle — **1705**{suffix}", scope["clean_player_line"](player, suffix))
        self.assertNotIn("Avoid", scope["clean_player_line"](player, suffix))
        self.assertIn(f"**1,935** — [Gold III]({URL})", scope["clean_assigned_line"](player, suffix))
        scope["active_queue_type"] = "mayram"
        self.assertNotIn(URL, scope["clean_player_line"](player, suffix))
        self.assertEqual(player, before)
