import ast
from pathlib import Path
import random
import itertools
import unittest
import discord
from types import SimpleNamespace
from unittest.mock import AsyncMock


class CaptainsTests(unittest.IsolatedAsyncioTestCase):
    async def test_test_players_start_draft_instead_of_generating_teams(self):
        tree = ast.parse(Path('bot.py').read_text(encoding='utf-8'))
        function = next(n for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name == 'generate_teams')
        start = AsyncMock()
        namespace = {'queue_locked':False,'active_queue_type':'captains','captain_draft':None,
                     'queue_test_mode':True,'MAX_QUEUE_SIZE':10,'player_queue':dict.fromkeys(range(10)),
                     'start_captain_draft':start}
        exec(compile(ast.Module(body=[function],type_ignores=[]),'bot.py','exec'),namespace)
        channel = object()
        await namespace['generate_teams'](SimpleNamespace(channel=channel))
        start.assert_awaited_once_with(channel)

    async def test_random_captains_and_draft_controls(self):
        tree = ast.parse(Path('bot.py').read_text(encoding='utf-8'))
        cls = next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name == 'CaptainDraftView')
        selector = next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name == 'select_captains')
        option_helper = next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name == 'captain_player_option')
        role_view = next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name == 'CaptainRoleView')
        line_helper = next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name == 'captain_player_line')
        players = {uid:{'name':f'Player {uid}','rating':uid*100} for uid in range(10)}
        namespace = {'discord':discord,'random':random,'itertools':itertools,'asyncio':__import__('asyncio'),
                     'player_queue':players,'ROLES':['Top','Jungle','Mid','ADC','Support'],
                     'role_display_name':lambda role:role, 'role_emoji':lambda role:f'[{role}]',
                     'QUEUE_THEMES':{'captains':('',0xFACC15)}}
        exec(compile(ast.Module(body=[selector,option_helper,line_helper,role_view,cls],type_ignores=[]),'bot.py','exec'),namespace)
        option = namespace['captain_player_option'](1,dict(players[1],primary_role='Mid',secondary_role='Top',avoided_role='Support'))
        self.assertIn('Primary: Mid',option.description)
        self.assertIn('Secondary: Top',option.description)
        self.assertIn('Avoid: Support',option.description)
        view = namespace['CaptainDraftView'](None)
        self.assertEqual(len(set(view.captains)),2)
        self.assertTrue(set(view.captains) <= set(players))
        self.assertLessEqual(players[view.captains[0]]['rating'], players[view.captains[1]]['rating'])
        self.assertLessEqual(abs(players[view.captains[0]]['rating'] - players[view.captains[1]]['rating']),200)
        fallback = {1:{'rating':0},2:{'rating':800},3:{'rating':1200}}
        self.assertEqual(namespace['select_captains'](fallback),[2,3])
        self.assertEqual(view.order.count(0),4)
        self.assertEqual(view.order.count(1),4)
        self.assertEqual(len(view.children),3)
        view.started = True
        view.teams = [list(range(5)),list(range(5,10))]
        view.refresh_controls()
        self.assertEqual(len(view.children),4)
        for side in (0,1):
            private = namespace['CaptainRoleView'](view,side)
            self.assertEqual(len(private.children),5)
            for control in private.children:
                self.assertEqual({int(option.value) for option in control.options},set(view.teams[side]))
            private.stop()
        namespace['captain_draft'] = view
        namespace['queue_locked'] = False
        namespace['queue_test_mode'] = False
        response = SimpleNamespace(send_message=AsyncMock())
        wrong_captain = SimpleNamespace(user=SimpleNamespace(id=view.captains[1]),response=response)
        await view.children[0].callback(wrong_captain)
        response.send_message.assert_awaited_once()
        self.assertTrue(response.send_message.call_args.kwargs['ephemeral'])
        self.assertIn('[Fill] / [Fill]',view.embed().fields[0].value)
        view.assignments = [dict(zip(namespace['ROLES'],view.teams[0])),dict(zip(namespace['ROLES'],view.teams[1]))]
        view.refresh_controls()
        self.assertFalse(view.children[1].disabled)
        captain_response = SimpleNamespace(edit_message=AsyncMock(),send_message=AsyncMock())
        captain_interaction = SimpleNamespace(user=SimpleNamespace(id=view.captains[0]),response=captain_response)
        await view.children[1].callback(captain_interaction)
        self.assertEqual(view.confirmed,[True,False])
        self.assertFalse(view.completed)
        # A changed role assignment invalidates only that captain's confirmation.
        private = namespace['CaptainRoleView'](view,0)
        private.children[0]._values = [str(view.teams[0][0])]
        await private.children[0].callback(captain_interaction)
        self.assertEqual(view.confirmed,[False,False])
        private.stop()
        view.stop()
