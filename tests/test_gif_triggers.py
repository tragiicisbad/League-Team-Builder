import ast
import logging
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord


BOT_SOURCE = Path(__file__).resolve().parents[1] / "bot.py"
PHRASE = "chatbbc, what is your opinion on this guy"


class GifTriggerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tree = ast.parse(BOT_SOURCE.read_text(encoding="utf-8"))
        gifs = next(node for node in tree.body if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == "TRIGGER_GIFS" for target in node.targets))
        handler = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "on_message")
        handler.decorator_list = []
        self.bot = SimpleNamespace(user=object(), process_commands=AsyncMock())
        self.tickets = SimpleNamespace(submit_message=AsyncMock(), sandbox=None)
        namespace = {"__file__": str(BOT_SOURCE), "Path": Path, "discord": discord, "logging": logging,
                     "bot": self.bot, "native_tickets": self.tickets}
        exec(compile(ast.Module(body=[gifs, handler], type_ignores=[]), str(BOT_SOURCE), "exec"), namespace)
        self.handler = namespace["on_message"]
        self.gifs = namespace["TRIGGER_GIFS"]

    def message(self, text):
        return SimpleNamespace(content=text, author=object(), reply=AsyncMock(),
                               channel=SimpleNamespace(send=AsyncMock()))

    async def test_chatbbc_replies_once_without_ping_or_text(self):
        for text in (PHRASE, PHRASE.upper(), "ChatBBC, what is your opinion on this guy?!",
                     f"<@123> hey, {PHRASE} <@456>. {PHRASE} good bot"):
            with self.subTest(text=text):
                message = self.message(text)
                await self.handler(message)
                message.reply.assert_awaited_once()
                args, kwargs = message.reply.call_args
                self.assertEqual(args, ())
                self.assertEqual(kwargs, {"file": kwargs["file"], "mention_author": False})
                self.assertEqual(kwargs["file"].filename, "chatbbc-opinion.gif")
                message.channel.send.assert_not_awaited()
                self.bot.process_commands.assert_awaited_with(message)
                self.tickets.submit_message.assert_awaited_with(message)

    async def test_legacy_triggers_and_normal_command(self):
        for text in ("good bot", "bot dont lie"):
            message = self.message(text.upper())
            await self.handler(message)
            message.channel.send.assert_awaited_once_with(self.gifs[text])
            message.reply.assert_not_awaited()

        message = self.message("!profile")
        await self.handler(message)
        message.channel.send.assert_not_awaited()
        message.reply.assert_not_awaited()
        self.bot.process_commands.assert_awaited_with(message)
        self.tickets.submit_message.assert_awaited_with(message)

    async def test_ignores_own_messages(self):
        message = self.message(PHRASE)
        message.author = self.bot.user
        await self.handler(message)
        message.reply.assert_not_awaited()
        self.bot.process_commands.assert_not_awaited()
        self.tickets.submit_message.assert_not_awaited()

    async def test_attachment_failures_do_not_interrupt_commands(self):
        message = self.message(PHRASE)
        message.reply.side_effect = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Attach Files")
        with self.assertLogs(level="WARNING"):
            await self.handler(message)
        self.bot.process_commands.assert_awaited_once_with(message)

        with tempfile.TemporaryDirectory() as folder:
            self.gifs[PHRASE] = Path(folder) / "missing.gif"
            message = self.message(PHRASE)
            with self.assertLogs(level="WARNING"):
                await self.handler(message)
        message.reply.assert_not_awaited()
        self.bot.process_commands.assert_awaited_with(message)

    def test_repository_asset_has_gif_header_and_trailer(self):
        data = self.gifs[PHRASE].read_bytes()
        self.assertIn(data[:6], (b"GIF87a", b"GIF89a"))
        self.assertTrue(data.endswith(b";"))
