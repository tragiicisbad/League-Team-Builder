import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch
import discord
import staff_dashboard as sd
from staff_dashboard_views import Denied


def fixture():
    role = Mock(spec=discord.Role, id=10)
    role.name = "Moderator"
    role.permissions.administrator = False
    everyone = Mock(spec=discord.Role, id=1)
    everyone.name = "@everyone"
    everyone.permissions.administrator = False
    member = NS(id=6, guild_permissions=NS(administrator=False))
    guild = NS(id=1, me=NS(id=2), roles=[everyone, role], default_role=everyone,
               fetch_member=AsyncMock(return_value=member), chunked=False)
    channel = Mock(spec=discord.TextChannel, guild=guild, id=8, overwrites={})
    channel.permissions_for.side_effect = lambda x: discord.Permissions.all() if x != everyone else discord.Permissions.none()
    guild.fetch_channel = AsyncMock(return_value=channel)
    app = NS(STAFF_ROLE_NAMES=["Moderator"], is_admin_member=Mock(return_value=True),
             membership_guild_id=lambda: 1, VERIFIED_ROLE_NAME="Verified")
    return sd.Service(NS(user=guild.me), app), guild, channel


class Foundation(unittest.IsolatedAsyncioTestCase):
    async def test_private_and_public(self):
        s, g, ch = fixture()
        self.assertIs(sd.validate(s.app, g, ch), ch)
        ch.permissions_for.side_effect = lambda _: discord.Permissions.all()
        with self.assertRaises(Denied):
            sd.validate(s.app, g, ch)

    async def test_member_override(self):
        s, g, ch = fixture()
        ch.overwrites = {Mock(id=7): discord.PermissionOverwrite(view_channel=True)}
        with self.assertRaises(Denied):
            sd.validate(s.app, g, ch)

    async def test_roles_and_server(self):
        s, g, ch = fixture()
        await s.authorize(g, 6)
        with self.assertRaises(Denied):
            await s.authorize(g, 6, True)
        s.app.is_admin_member.return_value = False
        with self.assertRaises(Denied):
            await s.authorize(g, 6)
        with self.assertRaises(Denied):
            await s.authorize(NS(id=3), 6)

    async def test_view_limits(self):
        s, g, ch = fixture()
        self.assertTrue(s.view.is_persistent())
        self.assertEqual(len(set(x.custom_id for x in s.view.children)), 13)
        self.assertLessEqual(len(s.view.to_components()), 5)

    async def test_unrelated_message(self):
        s, g, ch = fixture()
        ch.fetch_message.return_value = NS(author=g.me, content="other")
        with self.assertRaises(Denied):
            await s.owned(ch, 99)
