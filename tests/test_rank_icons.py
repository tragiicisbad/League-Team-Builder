import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import rank_icons as icons


class RankIcons(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.guild = NS()
        self.bot = NS(get_guild=Mock(return_value=self.guild),
                      fetch_application_emojis=AsyncMock(return_value=[]),
                      create_application_emoji=AsyncMock(side_effect=["green", "blue"]))
        self.mapping = {"Diamond": "unchanged", "Emerald": "old", "Platinum": "old"}

    async def test_artwork_and_rank_scope(self):
        await icons.sync(self.bot, 42, self.mapping)
        self.bot.get_guild.assert_called_once_with(42)
        self.assertEqual(self.mapping, {"Diamond": "unchanged", "Emerald": "green", "Platinum": "blue"})
        for i, tier in enumerate(("emerald", "platinum")):
            image = (icons.ASSETS / f"rank_{tier}.png").read_bytes()
            self.assertTrue(image.startswith(b"\x89PNG"))
            self.assertLess(len(image), 256 * 1024)
            self.assertEqual(self.bot.create_application_emoji.await_args_list[i].kwargs,
                             {"name": f"pcl_rank_{tier}_v1", "image": image})
        calls = self.bot.create_application_emoji.await_args_list
        self.assertNotEqual(calls[0].kwargs["image"], calls[1].kwargs["image"])

    async def test_restart_reuses_emojis(self):
        existing = [NS(name=f"pcl_rank_{name}_v1") for name in ("emerald", "platinum")]
        self.bot.fetch_application_emojis.return_value = existing
        await icons.sync(self.bot, 42, self.mapping)
        self.bot.create_application_emoji.assert_not_awaited()
        self.assertEqual(self.mapping["Emerald"], str(existing[0]))
        self.assertEqual(self.mapping["Platinum"], str(existing[1]))

    async def test_lookup_failure_preserves_existing_mapping(self):
        self.bot.fetch_application_emojis.side_effect = RuntimeError()
        await icons.sync(self.bot, 42, self.mapping)
        self.bot.create_application_emoji.assert_not_awaited()
        self.assertEqual(self.mapping["Emerald"], "old")

    async def test_missing_guild_skips_uploads(self):
        self.bot.get_guild.return_value = None
        await icons.sync(self.bot, 42, self.mapping)
        self.bot.fetch_application_emojis.assert_not_awaited()

    async def test_permission_failure_isolated(self):
        self.bot.create_application_emoji.side_effect = [PermissionError(), "blue"]
        await icons.sync(self.bot, 42, self.mapping)
        self.assertEqual(self.mapping["Emerald"], "old")
        self.assertEqual(self.mapping["Platinum"], "blue")
