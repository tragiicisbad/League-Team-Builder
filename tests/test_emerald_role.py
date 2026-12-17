import os
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import discord
import emerald_role as er


class EmeraldRoleTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, RAILWAY_GIT_BRANCH="main",
            RAILWAY_SERVICE_ID="5efa954f-8741-41f3-8c42-713dd90f8c16",
            RAILWAY_ENVIRONMENT_ID="38e525fd-1664-4fab-9c23-845ce92e9633"))
        self.v = NS(name="Verified")
        self.r = NS(name="Chuds", id=5, permissions=discord.Permissions.none(),
                    is_assignable=lambda: True, managed=False)
        self.m = NS(id=1, roles=[self.v], bot=False, add_roles=AsyncMock(), remove_roles=AsyncMock())
        self.g = NS(id=er.GUILD_ID, roles=[self.v,self.r], members=[self.m], channels=[],
                    get_role=lambda _: self.r, fetch_roles=AsyncMock(return_value=[]),
                    create_role=AsyncMock(return_value=self.r),
                    me=NS(guild_permissions=NS(manage_roles=True)))
        self.db = self.enterContext(patch.object(er, "connect")).return_value.__enter__.return_value
        self.db.execute.return_value = [(1,)]

    async def test_create_and_backfill(self):
        self.g.roles.remove(self.r)
        await er.sync(self.g)
        self.g.create_role.assert_awaited_once()
        self.assertEqual(self.g.create_role.await_args.kwargs["permissions"].value, 0)
        self.db.execute.assert_called_once_with("SELECT discord_id FROM players WHERE rating < %s", (2400,))
        self.m.add_roles.assert_awaited_once()

    async def test_promotion_and_idempotence(self):
        self.m.roles.append(self.r)
        await er.sync(self.g)
        self.m.add_roles.assert_not_awaited()
        self.m.remove_roles.assert_not_awaited()
        self.db.execute.return_value = []
        await er.sync(self.g)
        self.m.remove_roles.assert_awaited_once()

    async def test_unverified_and_bot(self):
        self.m.roles = [self.r]
        await er.sync(self.g)
        self.m.remove_roles.assert_awaited_once()
        self.m.roles = [self.v]
        self.m.bot = True
        await er.sync(self.g)
        self.m.add_roles.assert_not_awaited()

    async def test_unsafe_and_duplicate(self):
        self.g.roles.append(self.r)
        await er.sync(self.g)
        self.g.roles.pop()
        self.r.permissions.administrator = True
        await er.sync(self.g)
        self.r.permissions.administrator = False
        self.g.channels = [NS(overwrites_for=lambda _: discord.PermissionOverwrite(view_channel=True))]
        await er.sync(self.g)
        self.m.add_roles.assert_not_awaited()

    async def test_other_guild_and_preview(self):
        self.g.id = 2
        await er.sync(self.g)
        self.g.id = er.GUILD_ID
        os.environ["RAILWAY_GIT_BRANCH"] = "preview"
        await er.sync(self.g)
        self.db.execute.assert_not_called()
