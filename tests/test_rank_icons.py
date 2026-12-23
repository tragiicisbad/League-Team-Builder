import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import rank_icons as icons


def role(name):
    return NS(name=name, icon=None, is_assignable=lambda: True, edit=AsyncMock())


class RankIcons(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.green, self.blue, self.other = map(role, ("Emerald", "Platinum", "Diamond"))
        self.guild = NS(features=["ROLE_ICONS"], roles=[self.green, self.blue, self.other],
                        me=NS(guild_permissions=NS(manage_roles=True)))
        self.bot = NS(get_guild=Mock(return_value=self.guild),
                      fetch_application_emojis=AsyncMock(return_value=[]),
                      create_application_emoji=AsyncMock(side_effect=["green", "blue"]))
        self.mapping = {"Diamond": "unchanged", "Emerald": "old", "Platinum": "old"}

    async def test_artwork_and_role_scope(self):
        await icons.sync(self.bot, 42, self.mapping)
        self.bot.get_guild.assert_called_once_with(42)
        self.assertEqual(self.mapping, {"Diamond": "unchanged", "Emerald": "green", "Platinum": "blue"})
        for i, target in enumerate((self.green, self.blue)):
            image = (icons.ASSETS / f"rank_{target.name.lower()}.png").read_bytes()
            self.assertTrue(image.startswith(b"\x89PNG"))
            self.assertLess(len(image), 256 * 1024)
            self.assertEqual(self.bot.create_application_emoji.await_args_list[i].kwargs,
                             {"name": f"pcl_rank_{target.name.lower()}_v1", "image": image})
            target.edit.assert_awaited_once_with(display_icon=image, reason=f"PCL {target.name} rank artwork")
        self.assertNotEqual(self.green.edit.await_args.kwargs["display_icon"],
                            self.blue.edit.await_args.kwargs["display_icon"])
        self.other.edit.assert_not_awaited()

    def test_reencoded_and_different_artwork(self):
        from io import BytesIO
        from PIL import Image

        green = (icons.ASSETS / "rank_emerald.png").read_bytes()
        blue = (icons.ASSETS / "rank_platinum.png").read_bytes()
        self.assertFalse(icons.same_icon(green, blue))
        with Image.open(BytesIO(green)) as image:
            out = BytesIO()
            image.save(out, format="PNG", compress_level=1)
            self.assertTrue(icons.same_icon(green, out.getvalue()))

    async def test_restart_reuses_icons(self):
        existing = []
        for target in (self.green, self.blue):
            name = target.name.lower()
            existing.append(NS(name=f"pcl_rank_{name}_v1"))
            target.icon = NS(read=AsyncMock(return_value=(icons.ASSETS / f"rank_{name}.png").read_bytes()))
        self.bot.fetch_application_emojis.return_value = existing
        await icons.sync(self.bot, 42, self.mapping)
        self.bot.create_application_emoji.assert_not_awaited()
        self.green.edit.assert_not_awaited()
        self.blue.edit.assert_not_awaited()
        self.assertEqual(self.mapping["Emerald"], str(existing[0]))

    async def test_unsupported_role_icons_still_use_emojis(self):
        self.guild.features = []
        await icons.sync(self.bot, 42, self.mapping)
        self.green.edit.assert_not_awaited()
        self.blue.edit.assert_not_awaited()
        self.assertEqual(self.mapping["Platinum"], "blue")

    async def test_duplicate_and_lookup_failure(self):
        self.guild.roles.append(role("Emerald"))
        self.bot.fetch_application_emojis.side_effect = RuntimeError()
        await icons.sync(self.bot, 42, self.mapping)
        self.green.edit.assert_not_awaited()
        self.blue.edit.assert_awaited_once()
        self.bot.create_application_emoji.assert_not_awaited()
        self.assertEqual(self.mapping["Emerald"], "old")

    async def test_permission_failure_isolated(self):
        self.green.edit.side_effect = PermissionError()
        self.bot.create_application_emoji.side_effect = [PermissionError(), "blue"]
        await icons.sync(self.bot, 42, self.mapping)
        self.assertEqual(self.mapping["Emerald"], "old")
        self.assertEqual(self.mapping["Platinum"], "blue")
        self.blue.edit.assert_awaited_once()
