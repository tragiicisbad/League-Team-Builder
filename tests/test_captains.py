import ast
from pathlib import Path
import random
import itertools
import unittest
import discord


class CaptainsTests(unittest.IsolatedAsyncioTestCase):
    async def test_random_captains_and_draft_controls(self):
        tree = ast.parse(Path('bot.py').read_text(encoding='utf-8'))
        cls = next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name == 'CaptainDraftView')
        selector = next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name == 'select_captains')
        players = {uid:{'name':f'Player {uid}','rating':uid*100} for uid in range(10)}
        namespace = {'discord':discord,'random':random,'itertools':itertools,'asyncio':__import__('asyncio'),
                     'player_queue':players,'ROLES':['Top','Jungle','Mid','ADC','Support'],
                     'role_display_name':lambda role:role}
        exec(compile(ast.Module(body=[selector,cls],type_ignores=[]),'bot.py','exec'),namespace)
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
        self.assertEqual(len(view.children),5)
        self.assertTrue(all(len(control.options) == 10 for control in view.children))
        view.stop()
