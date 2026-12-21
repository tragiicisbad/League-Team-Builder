"""Exercise the registered role editor without a gateway or player database."""

import os
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import discord
from discord.ext import commands

import command_catalog


class AdminRoles(IsolatedAsyncioTestCase):
    def setUp(self):
        with patch.dict(os.environ, PYTHON_DOTENV_DISABLED="1", DISCORD_TOKEN="offline"), patch.object(commands.Bot, "run"):
            import bot

        self.app = bot
        self.cmd = bot.bot.get_command("setroles")
        self.guild = NS(id=42, owner_id=5)
        self.actor = self.member(7, "Admin")
        self.player = self.member(8, "Verified")
        self.guild.fetch_member = AsyncMock(side_effect=lambda uid: {7: self.actor, 8: self.player}[uid])
        self.ctx = NS(guild=self.guild, author=self.member(7, "Admin"), message=NS(id=123), send=AsyncMock())
        saved = dict(discord_id=8, rating=1900, primary_role="ADC", secondary_role="Mid", third_role="Fill")
        self.enterContext(patch.object(bot, "membership_guild_id", return_value=42))
        self.returning = self.enterContext(patch.object(bot, "awaiting_return", return_value=False))
        self.edit = self.enterContext(patch.object(bot, "apply_player_edit", return_value=saved))
        self.rank = self.enterContext(patch.object(bot, "sync_member_rank_role", return_value=True))
        self.primary = self.enterContext(patch.object(bot, "sync_member_primary_queue_role", return_value=True))
        self.refresh = self.enterContext(patch.object(bot, "refresh_player_in_queues"))
        self.queue = self.enterContext(patch.object(bot, "update_queue_message"))

    def member(self, uid, role):
        return NS(id=uid, guild=self.guild, display_name="Player", mention=f"<@{uid}>", bot=False,
                  roles=[NS(id=101, name=role)], guild_permissions=NS(administrator=False))

    async def invoke(self, *roles):
        await self.cmd.callback(self.ctx, self.player, *roles)

    def assert_no_sync(self):
        self.primary.assert_not_awaited()
        self.rank.assert_not_awaited()
        self.refresh.assert_not_called()
        self.queue.assert_not_awaited()

    async def test_alias_directory_and_guild_only(self):
        self.assertIs(self.app.bot.get_command("editroles"), self.cmd)
        self.assertEqual(self.cmd.extras["directory"].access, command_catalog.NAMED_ADMIN)
        dm = NS(guild=None, bot=NS(can_run=AsyncMock(return_value=True)), command=self.cmd)
        with self.assertRaises(commands.NoPrivateMessage):
            await self.cmd.can_run(dm)

    async def test_admin_changes_only_target_in_order_and_syncs(self):
        await self.invoke("bot", "MID", "Fill")
        self.edit.assert_called_once_with(
            self.guild, self.actor, 8, 123, "Role preferences updated",
            self.app.update_player_role_preferences_manual, "ADC", "Mid", "Fill", recalculate=True,
        )
        self.primary.assert_awaited_once_with(self.player, "ADC")
        self.rank.assert_awaited_once_with(self.player, 1900)
        self.refresh.assert_called_once_with(8)
        self.queue.assert_awaited_once()

    async def test_native_administrator_and_owner(self):
        self.actor.roles = []
        self.actor.guild_permissions.administrator = True
        await self.invoke("ADC", "Mid", "Fill")
        self.edit.assert_called_once()
        self.edit.reset_mock()
        self.actor.guild_permissions.administrator = False
        self.guild.owner_id = self.actor.id
        await self.invoke("ADC", "Mid", "Fill")
        self.edit.assert_called_once()

    async def test_live_permissions_override_cached_admin(self):
        for role in ("Moderator", "Verified", "admin", "Customs Admin"):
            with self.subTest(role=role):
                self.actor = self.member(7, role)
                await self.invoke("Top", "Jungle", "Support")
                self.edit.assert_not_called()
        self.assert_no_sync()

    async def test_moderator_cannot_start_command_or_lookup_a_target(self):
        self.ctx.author = self.member(7, "Moderator")
        self.ctx.bot = NS(can_run=AsyncMock(return_value=True))
        self.ctx.command = self.cmd
        self.assertFalse(await self.cmd.can_run(self.ctx))
        self.guild.fetch_member.assert_not_awaited()
        self.edit.assert_not_called()

    async def test_reject_wrong_server_bots_and_pending_returns(self):
        self.guild.id = 77
        await self.invoke("ADC", "Mid", "Fill")
        self.guild.id = 42
        for member in (self.actor, self.player):
            member.bot = True
            await self.invoke("ADC", "Mid", "Fill")
            member.bot = False
        self.returning.return_value = True
        await self.invoke("ADC", "Mid", "Fill")
        self.edit.assert_not_called()
        self.assert_no_sync()

    async def test_require_three_distinct_valid_preferences(self):
        for roles in ((), ("Top", "Mid"), ("Mid", "Top", "Support", "Jungle"),
                      ("Bot", "ADC", "Mid"), ("Top", "Admin", "Mid"), ("Fill", "Top", "fill")):
            with self.subTest(roles=roles):
                await self.invoke(*roles)
                self.edit.assert_not_called()
        self.assert_no_sync()

    async def test_no_saved_update_skips_discord_sync(self):
        self.edit.return_value = None
        await self.invoke("Top", "Support", "Jungle")
        self.edit.assert_called_once()
        self.assert_no_sync()

    async def test_failed_actor_lookup_does_not_fall_back_to_cached_admin(self):
        denied = discord.Forbidden(NS(status=403, reason="Forbidden"), "No access")
        self.guild.fetch_member.side_effect = [self.player, denied]
        await self.invoke("ADC", "Mid", "Fill")
        self.edit.assert_not_called()
        self.assert_no_sync()

    async def test_discord_sync_warning_preserves_edit_and_suppresses_pings(self):
        self.primary.return_value = False
        await self.invoke("ADC", "Mid", "Fill")
        self.edit.assert_called_once()
        self.queue.assert_awaited_once()
        self.assertIn("sync", self.ctx.send.await_args.args[0].lower())
        self.assertEqual(self.ctx.send.await_args.kwargs["allowed_mentions"].to_dict(),
                         discord.AllowedMentions.none().to_dict())
