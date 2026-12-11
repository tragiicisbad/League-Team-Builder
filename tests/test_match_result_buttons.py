import ast
import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

import discord


class ResultButtonTests(unittest.IsolatedAsyncioTestCase):
    def setup_flow(self, queue_type='open'):
        tree = ast.parse(Path('bot.py').read_text(encoding='utf-8'))
        nodes = [node for node in tree.body if isinstance(node,(ast.ClassDef,ast.AsyncFunctionDef)) and node.name in {'confirm_match_result','MatchResultConfirmView','MatchResultView'}]
        self.namespace = {'discord':discord,'SimpleNamespace':SimpleNamespace,'logging':logging,
            'result_lock':asyncio.Lock(),'is_admin_member':lambda member:member.staff,
            'last_teams_message_id':123,'queue_locked':True,'last_blue_team':[1],'last_red_team':[2],
            'active_queue_type':queue_type,'riot':SimpleNamespace(pending_game=Mock(return_value=None)),
            'record_result':AsyncMock(),'record_tournament_result':AsyncMock()}
        exec(compile(ast.Module(body=nodes,type_ignores=[]),'bot.py','exec'),self.namespace)
        response = SimpleNamespace(send_message=AsyncMock(),defer=AsyncMock())
        self.interaction = SimpleNamespace(user=SimpleNamespace(staff=True),message=SimpleNamespace(id=123),
            response=response,followup=SimpleNamespace(send=AsyncMock()),guild=object(),
            channel=SimpleNamespace(send=AsyncMock(),fetch_message=AsyncMock(return_value=SimpleNamespace(edit=AsyncMock()))))

    async def test_all_five_queues_show_winner_confirmation(self):
        for queue_type in ('open','emerald','diamond','mayram','captains'):
            with self.subTest(queue=queue_type):
                self.setup_flow(queue_type)
                view = self.namespace['MatchResultView']()
                self.assertEqual([b.label for b in view.children],['Blue Won','Red Won'])
                await view.choose(self.interaction,'blue')
                sent = self.interaction.response.send_message.call_args.kwargs
                self.assertTrue(sent['ephemeral'])
                self.assertEqual(sent['view'].winner,'blue')
                self.namespace['record_result'].assert_not_awaited()
                sent['view'].stop()
                view.stop()

    async def test_normal_and_mayram_dispatch_record_result(self):
        for queue_type in ('open','emerald','diamond','mayram','captains'):
            self.setup_flow(queue_type)
            await self.namespace['confirm_match_result'](self.interaction,123,'red')
            self.namespace['record_result'].assert_awaited_once()
            self.assertEqual(self.namespace['record_result'].call_args.args[1],'red')
            if queue_type == 'mayram':
                self.namespace['riot'].pending_game.assert_not_called()

    async def test_nonstaff_and_stale_buttons_cannot_record(self):
        self.setup_flow()
        self.interaction.user.staff = False
        await self.namespace['confirm_match_result'](self.interaction,123,'blue')
        self.namespace['record_result'].assert_not_awaited()
        self.interaction.user.staff = True
        await self.namespace['confirm_match_result'](self.interaction,122,'blue')
        self.namespace['record_result'].assert_not_awaited()

    async def test_confirmed_result_disables_old_message(self):
        self.setup_flow('mayram')
        async def finish(*args):
            self.namespace['queue_locked'] = False
            self.namespace['last_teams_message_id'] = None
        self.namespace['record_result'].side_effect = finish
        await self.namespace['confirm_match_result'](self.interaction,123,'blue')
        self.interaction.channel.fetch_message.return_value.edit.assert_awaited_once_with(view=None)
        await self.namespace['confirm_match_result'](self.interaction,123,'blue')
        self.namespace['record_result'].assert_awaited_once()
