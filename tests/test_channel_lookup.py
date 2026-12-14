import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord

from signup_sandbox import SignupSandbox
from ticketing import TicketError, TicketService


class ChannelLookupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.guild = Mock(id=42)
        self.guild.fetch_channels = AsyncMock(side_effect=discord.InvalidData("Unknown channel type 20"))
        self.rows = [{"type": 20, "id": "1"}, {"type": 0, "id": "2", "topic": "other"}]
        self.inventory = self.guild._state.http.get_all_guild_channels = AsyncMock(return_value=self.rows)
        self.channel = Mock(spec=discord.TextChannel, topic="test")
        self.guild.fetch_channel = AsyncMock(return_value=self.channel)
        self.session = SimpleNamespace(channel_id=None, marker="test")

    async def test_sandbox_new_then_recovered(self):
        lookup = SignupSandbox.managed_channel
        self.assertIsNone(await lookup(Mock(), self.guild, self.session))
        self.guild.fetch_channel.assert_not_awaited()
        self.rows.append({"type": 0, "id": "3", "topic": "test"})
        self.assertIs(await lookup(Mock(), self.guild, self.session), self.channel)
        self.guild.fetch_channel.assert_awaited_once_with(3)

    async def test_ticket_preserves_token_and_duplicate_checks(self):
        service = Mock()
        service.store.channel_token.return_value = "token"
        marker = self.channel.topic = "test • token"
        self.rows.append({"type": 0, "id": "4", "topic": marker})
        lookup = TicketService.find_managed_channel
        self.assertIs(await lookup(service, self.guild, self.session), self.channel)
        self.rows.append({"type": 0, "id": "5", "topic": marker})
        with self.assertRaises(TicketError):
            await lookup(service, self.guild, self.session)

    async def test_inventory_failure_does_not_authorize_creation(self):
        self.inventory.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            await SignupSandbox.managed_channel(Mock(), self.guild, self.session)
