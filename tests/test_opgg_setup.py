"""Discord transport is simulated. Exercise discord.py's actual role and overwrite handling."""

from contextlib import asynccontextmanager
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

import discord
from discord.ext import commands
import psycopg

import opgg_submissions as panel
from opgg_diagnostics import Blocked, Trace


def forbidden():
    return discord.Forbidden(NS(status=403, reason="private"), {"code": 50013, "message": "SECRET"})


class Server:
    def __init__(self):
        self.bot = commands.Bot(command_prefix="!", intents=discord.Intents.all())
        state = self.bot._connection
        state.user = NS(id=9)
        self.bot.is_ready = lambda: True
        self.http = state.http = Mock()
        self.roles = [self.role(42, "@everyone", 0), self.role(43, "Verified", 2),
                      self.role(44, "Bot", 5, 8), self.role(45, "Moderator", 3)]
        data = dict(id=42, name="Test", roles=self.roles, owner_id=10,
                    members=[self.member(9, [44], True)], channels=[], emojis=[], features=[])
        self.guild = discord.Guild(data=data, state=state)
        self.channels = []
        self.messages = []
        self.http.get_roles = AsyncMock(return_value=self.roles)
        self.http.get_all_guild_channels = AsyncMock(return_value=self.channels)
        self.http.get_member = AsyncMock(return_value=self.member(10, [44]))
        self.http.get_members = AsyncMock(return_value=[self.member(9, [44], True)])
        self.http.create_role = AsyncMock(side_effect=self.create_role)
        self.http.create_channel = AsyncMock(side_effect=self.create_channel)
        self.http.add_role = AsyncMock()
        self.service = panel.register_submission_commands(self.bot, lambda m: False, ["Moderator"], "Verified")
        self.service.task = NS(done=lambda: False)

    @staticmethod
    def member(uid, roles, bot=False):
        return dict(user=dict(id=uid, username="Fixture", discriminator="0", avatar=None, bot=bot),
                    roles=roles, flags=0, joined_at=None)

    @staticmethod
    def role(uid, name, position, permissions=0):
        return dict(id=uid, name=name, position=position, permissions=str(permissions), color=0,
                    hoist=False, managed=False, mentionable=False)

    def create_role(self, guild, **fields):
        role = self.role(50, fields["name"], 1, int(fields["permissions"]))
        self.roles.append(role)  # Intentionally no gateway cache update.
        return role

    def create_channel(self, guild, kind, **fields):
        channel = dict(fields, id=60 + len(self.channels), type=kind, position=0)
        self.channels.append(channel)
        return channel

    async def history(self, **kwargs):
        for message in self.messages:
            yield message

    async def send(self, **kwargs):
        msg = NS(id=77, author=self.bot.user, embeds=[kwargs["embed"]], components=[1], edit=AsyncMock())
        self.messages.append(msg)
        return msg

    async def fetch(self, uid):
        return next(m for m in self.messages if m.id == uid)

    def transport(self):
        return patch.multiple(discord.TextChannel, history=self.history, send=self.send, fetch_message=self.fetch)


@asynccontextmanager
async def no_database(*args):
    yield


class PanelSetupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.server = server = Server()
        self.guild, self.service = server.guild, server.service
        self.rows = []

        def db(guild, trace, checks, *args):
            trace.present["Panel configuration"] = bool(self.rows)
            checks.append("✅ Connected")
            return self.rows[0] if self.rows else None

        def save(guild, role, channel, review, previous):
            self.rows[:] = [(guild, False, role, channel, review, None, None, None)]

        self.enterContext(server.transport())
        self.enterContext(patch.object(panel, "discord_operation", no_database))
        self.db = self.enterContext(patch.object(panel, "database_checks", side_effect=db))
        self.save = self.enterContext(patch.object(panel, "save_panel_resources", side_effect=save))
        self.enterContext(patch.object(panel, "panels", side_effect=lambda uid: [panel.Panel(*r) for r in self.rows]))
        for name in ("execute", "reconcile_external_approvals", "player_state", "save_attempt", "read_attempt"):
            self.enterContext(patch.object(panel, name, return_value=None if name != "player_state" else {}))

    async def test_admin_setup_restart_repeat_without_cached_role(self):
        await self.service.setup(self.guild)
        restarted = panel.SubmissionService(self.server.bot, Mock(), ["Moderator"], "Verified")
        restarted.task = self.service.task
        await restarted.setup(self.guild)
        self.server.http.create_role.assert_awaited_once()
        self.assertEqual(len(self.server.channels), 2)
        self.assertEqual(len(self.server.messages), 1)
        self.assertIsNone(self.guild.get_role(50))
        report = await restarted.report(self.guild, "status")
        self.assertIn("Channel and role checks passed", report.description)

    async def test_unconfigured_reports_are_read_only(self):
        for action in ("diagnose", "status"):
            report = await self.service.report(self.guild, action)
            self.assertIn("Not configured", str(report.to_dict()))
            self.assertIn("preflight passed", str(report.to_dict()))
        self.server.http.create_role.assert_not_called()
        self.server.http.create_channel.assert_not_called()
        self.save.assert_not_called()
        panel.execute.assert_not_called()

    async def test_discovery_failures_precede_creation(self):
        for role in (self.server.role(51, "Missing OP.GG", 6), self.server.role(52, "Missing OP.GG", 1, 8),
                     self.server.role(53, "Verified", 1)):
            self.server.roles.append(role)
            with self.assertRaises(Blocked):
                await self.service.setup(self.guild)
            self.server.roles.pop()
        self.server.roles.pop(1)
        with self.assertRaisesRegex(Blocked, "Verified"):
            await self.service.setup(self.guild)
        self.guild.get_role(44)._permissions = 0
        with self.assertRaisesRegex(Blocked, "Manage Roles"):
            await self.service.setup(self.guild)
        self.server.http.create_role.assert_not_called()

    async def test_duplicates_and_incompatible_overwrites(self):
        await self.service.setup(self.guild)
        self.server.roles.append(self.server.role(51, "Missing OP.GG", 1))
        with self.assertRaisesRegex(Blocked, "duplicate"):
            await self.service.setup(self.guild)
        self.server.roles.pop()
        self.server.channels.append(dict(self.server.channels[0], id=99))
        with self.assertRaisesRegex(Blocked, "duplicate"):
            await self.service.setup(self.guild)
        self.server.channels.pop()
        self.server.channels[1]["permission_overwrites"] = []
        with self.assertRaises(panel.ProfileLinkError):
            await self.service.setup(self.guild)
        self.save.assert_called_once()

    async def test_partial_creation_and_persistence_recovery(self):
        http = self.server.http
        trace = Trace()
        http.create_role.side_effect = forbidden()
        with self.assertRaises(discord.Forbidden):
            await self.service.setup(self.guild, trace)
        self.assertEqual(trace.stage, "Missing OP.GG role creation")
        http.create_role.side_effect = self.server.create_role
        http.create_channel.side_effect = forbidden()
        with self.assertRaises(discord.Forbidden):
            await self.service.setup(self.guild, trace)
        self.assertEqual(trace.stage, "Submission channel creation")

        def first_only(*args, **kwargs):
            if self.server.channels:
                raise forbidden()
            return self.server.create_channel(*args, **kwargs)

        http.create_channel.side_effect = first_only
        with self.assertRaises(discord.Forbidden):
            await self.service.setup(self.guild, trace)
        self.assertEqual(trace.stage, "Review channel creation")
        http.create_channel.side_effect = self.server.create_channel
        save = self.save.side_effect
        self.save.side_effect = psycopg.OperationalError("SECRET")
        with self.assertRaises(psycopg.Error):
            await self.service.setup(self.guild, trace)
        self.assertEqual(trace.stage, "Configuration persistence")
        self.save.side_effect = save
        await self.service.setup(self.guild)
        self.assertEqual((len(self.server.roles), len(self.server.channels)), (5, 2))

    async def test_failed_sync_and_publication_do_not_activate(self):
        trace = Trace()
        self.server.http.get_members.side_effect = forbidden()
        with self.assertRaises(discord.Forbidden):
            await self.service.setup(self.guild, trace)
        self.assertEqual(trace.stage, "Member list access")
        self.server.http.create_role.assert_not_called()
        self.server.http.get_members.side_effect = [[self.server.member(9, [44], True)], forbidden()]
        with self.assertRaises(discord.Forbidden):
            await self.service.setup(self.guild, trace)
        self.assertEqual(trace.stage, "Member reconciliation")
        self.server.http.get_members.side_effect = None
        self.server.http.get_members.return_value = [self.server.member(11, [43])]
        panel.player_state.return_value = {11: (False, True)}
        self.server.http.add_role.side_effect = forbidden()
        with self.assertRaises(discord.Forbidden):
            await self.service.setup(self.guild, trace)
        self.assertEqual(trace.stage, "Role synchronization")
        self.server.http.add_role.side_effect = None
        with patch.object(discord.TextChannel, "send", AsyncMock(side_effect=forbidden())):
            with self.assertRaises(discord.Forbidden):
                await self.service.setup(self.guild, trace)
        self.assertEqual(trace.stage, "Panel publication")
        panel.execute.assert_not_called()

    async def test_connection_and_schema_failures_preserve_discord_results(self):
        for failure in (psycopg.OperationalError, psycopg.errors.UndefinedTable, psycopg.errors.InsufficientPrivilege):
            self.db.side_effect = failure("SECRET")
            report = str((await self.service.report(self.guild, "diagnose")).to_dict())
            self.assertIn("Setup blocked", report)
            self.assertIn("Not configured", report)
            self.assertNotIn("SECRET", report)
            self.assertIn(failure.__name__, report)

    async def test_confirm_private_redaction_and_matching_log(self):
        interaction = NS(response=AsyncMock(), followup=AsyncMock(), user=NS(id=10), guild=self.guild)
        view = panel.ConfirmSetup(self.service, self.guild, 10)
        self.server.http.create_role.side_effect = forbidden()
        with self.assertLogs() as logs:
            await view.confirm.callback(interaction)
        interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        kwargs = interaction.followup.send.await_args.kwargs
        self.assertTrue(kwargs["ephemeral"])
        embed = kwargs["embed"]
        self.assertIn(embed.fields[-1].value, str(logs.output))
        self.assertNotIn("SECRET", str(embed.to_dict()) + str(logs.output))
        self.assertIn("50013", str(embed.to_dict()))
        self.assertIn("Missing OP.GG role creation", str(embed.to_dict()))

    async def test_admin_only_and_private_delivery_failure(self):
        command = self.server.bot.get_command("opggpanel")
        ctx = NS(guild=self.guild, author=NS(id=11, guild_permissions=discord.Permissions.none()), send=AsyncMock())
        with self.assertRaises(commands.MissingPermissions):
            for check in command.checks:
                await discord.utils.maybe_coroutine(check, ctx)
        self.service.actor = AsyncMock(return_value=NS(send=AsyncMock(side_effect=forbidden())))
        with patch.object(panel, "membership_guild_id", return_value=None):
            await command.callback(ctx, "diagnose")
        ctx.send.assert_awaited_once_with("Private delivery unavailable. Enable bot DMs and retry.")


    async def test_successful_confirm_and_authority_recheck(self):
        interaction = NS(response=AsyncMock(), followup=AsyncMock(), user=NS(id=10), guild=self.guild,
                         permissions=discord.Permissions.none())
        self.server.http.get_member.return_value = self.server.member(11, [])
        view = panel.ConfirmSetup(self.service, self.guild, 10)
        await view.confirm.callback(interaction)
        self.assertIsNone(interaction.followup.send.await_args.kwargs["embed"])
        self.server.http.create_role.assert_not_called()
        self.server.http.get_member.return_value = self.server.member(10, [44])
        view = panel.ConfirmSetup(self.service, self.guild, 10)
        await view.confirm.callback(interaction)
        self.assertIn("enabled in <#60>", interaction.followup.send.await_args.args[0])
        self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])
        self.assertFalse(self.server.messages[0].edit.await_args.kwargs["view"].submit.disabled)

    async def test_intent_missing_cache_and_capacity_block_mutations(self):
        self.server.bot._connection._intents.members = False
        with self.assertRaisesRegex(Blocked, "intent"):
            await self.service.setup(self.guild)
        self.server.bot._connection._intents.members = True
        self.server.channels.extend(dict(id=i, position=i, name="other", type=0) for i in range(499))
        with self.assertRaisesRegex(Blocked, "channel capacity"):
            await self.service.setup(self.guild)
        self.server.channels.clear()
        self.guild._members.clear()
        with self.assertRaisesRegex(Blocked, "membership"):
            await self.service.setup(self.guild)
        self.server.http.create_role.assert_not_called()

    async def test_failure_during_activation_restores_paused_display(self):
        panel.execute.side_effect = [None, psycopg.errors.InsufficientPrivilege("SECRET")]
        trace = Trace()
        with self.assertRaises(psycopg.Error):
            await self.service.setup(self.guild, trace)
        self.assertEqual(trace.stage, "Panel activation")
        self.assertTrue(self.server.messages[0].edit.await_args.kwargs["view"].submit.disabled)

    async def test_connection_outage_in_confirm_and_status(self):
        self.db.side_effect = psycopg.OperationalError("SECRET")
        view = panel.ConfirmSetup(self.service, self.guild, 10)
        interaction = NS(response=AsyncMock(), followup=AsyncMock())
        await view.confirm.callback(interaction)
        ref = interaction.followup.send.await_args.kwargs["embed"].fields[-1].value
        self.db.side_effect = psycopg.OperationalError("SECRET")
        report = str((await self.service.report(self.guild, "status")).to_dict())
        self.assertIn(ref, report)
        self.assertIn("configuration unavailable", report)
        self.assertNotIn("SECRET", report)


class LockTests(unittest.IsolatedAsyncioTestCase):
    async def test_failed_connection_and_lock_sqlstate(self):
        trace = Trace()
        with patch.object(panel, "connect", side_effect=RuntimeError("DATABASE_URL=SECRET")):
            with self.assertRaises(RuntimeError) as failure:
                async with panel.discord_operation(42, "setup", trace):
                    self.fail()
            self.assertEqual(trace.stage, "Database connection")
            self.assertNotIn("SECRET", str(trace.failure(failure.exception).embed().to_dict()))
        conn = Mock()
        conn.execute.side_effect = psycopg.errors.UndefinedFunction("SECRET")
        with patch.object(panel, "connect", return_value=conn), self.assertLogs() as logs:
            with self.assertRaises(psycopg.Error) as failure:
                async with panel.discord_operation(42, "setup", trace):
                    self.fail()
            embed = trace.failure(failure.exception).embed()
        self.assertEqual(trace.stage, "Database lock acquisition")
        self.assertIn("42883", str(embed.to_dict()))
        self.assertNotIn("SECRET", str(logs.output) + str(embed.to_dict()))
        conn.close.assert_called_once()
