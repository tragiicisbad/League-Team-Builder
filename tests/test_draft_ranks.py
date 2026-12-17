import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from draft_ranks import _read, draft_snapshot, solo_label


URL = "https://op.gg/lol/summoners/na/Example-NA1"


class DraftRanks(IsolatedAsyncioTestCase):
    def test_current_not_peak(self):
        page = "<b>Ranked Solo/Duo</b><div>emerald 4</div>39 LP diamond 1 55 LP Top Tier"
        self.assertEqual(solo_label(page), "Emerald IV")

    def test_apex(self):
        self.assertEqual(solo_label("Ranked Solo/Duo grandmaster 1,302 LP"), "Grandmaster 1,302 LP")

    def test_unranked(self):
        self.assertEqual(solo_label("Ranked Solo/Duo Unranked Ranked Flex Gold 3 80 LP"), "Unranked")

    def test_no_history_or_flex(self):
        for page in ("Ranked Solo/Duo Season Tier LP S2025 Gold 3 80 LP",
                     "Ranked Solo/Duo Ranked Flex Gold 3 80 LP", "Unavailable",
                     "<script>Ranked Solo/Duo Master 900 LP</script>"):
            self.assertIsNone(solo_label(page))

    async def test_no_profiles(self):
        self.assertEqual(await draft_snapshot({}), {})

    async def test_invalid_destination(self):
        for url in ("https://invalid.example/", URL + "?other"):
            self.assertIsNone(await _read(None, url))

    async def test_partial_outage_and_deduplication(self):
        async def fetch(session, url):
            if url != URL:
                raise TimeoutError
            return "Gold III"

        client = SimpleNamespace(ClientSession=lambda **kw: AsyncMock(), TCPConnector=dict,
                                 DummyCookieJar=dict, ClientTimeout=dict, ClientError=OSError)
        with patch.dict("sys.modules", aiohttp=client), patch("draft_ranks._read", side_effect=fetch) as read:
            ranks = await draft_snapshot({1: URL, 2: URL, 3: URL.replace("Example", "Other")})
            self.assertEqual(ranks, {URL: "Gold III"})
            self.assertEqual(read.await_count, 2)

    def test_captain_row_and_revocation(self):
        # Exercise the production formatter without a Discord connection.
        tree = ast.parse(Path("bot.py").read_text(encoding="utf-8"))
        view = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "CaptainDraftView")
        row = next(n for n in view.body if getattr(n, "name", "") == "draft_player_line")
        scope = dict(role_emoji=str, role_display_name=str)
        exec(compile(ast.Module(body=[row], type_ignores=[]), "bot.py", "exec"), scope)
        draft = SimpleNamespace(available_player_display=lambda uid: ("Example", "Gold III", "badge"),
                                draft_embed_name=lambda name, limit: name[:limit],
                                captains=[1], fixed_roles=lambda side: {}, solo_ranks={URL: "Platinum IV"},
                                roster={1: dict(primary_role="Bot", secondary_role="Mid"),
                                        2: dict(primary_role="Mid", secondary_role="ADC"),
                                        3: {}},
                                assignments=[{"Support": 1}])
        line = scope["draft_player_line"]
        self.assertEqual(line(draft, 1, {1: URL}, side=0),
                         f"**Example** — Gold III - [Platinum IV]({URL}) (Bot / Mid) - Support")
        self.assertEqual(line(draft, 2, {2: URL}),
                         f"Example — Gold III - [Platinum IV]({URL}) (Mid / ADC)")
        self.assertEqual(line(draft, 2, {}), "Example — Gold III - N/A (Mid / ADC)")
        self.assertEqual(line(draft, 3, {}), "Example — Gold III - N/A (Fill / Fill)")
        scope["role_emoji"] = lambda role: f"<{role}>"
        self.assertTrue(line(draft, 2, {}).endswith("N/A (<Mid> / <ADC>)"))
        self.assertTrue(line(draft, 2, {2: URL}, compact=True).endswith(" (Mid / ADC)"))
        self.assertNotIn("Platinum IV", line(draft, 1, {1: URL.replace("Example", "Other")}))
        self.assertNotIn(URL, line(draft, 1, {}))
