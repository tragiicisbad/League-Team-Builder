import ast
import asyncio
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

    def draft_namespace(self):
        tree = ast.parse(Path('bot.py').read_text(encoding='utf-8'))
        cls = next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name == 'CaptainDraftView')
        selector = next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name == 'select_captains')
        option_helper = next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name == 'captain_player_option')
        role_view = next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name == 'CaptainRoleView')
        line_helper = next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name == 'captain_player_line')
        players = {uid:{'name':f'Player {uid}','rating':uid*100} for uid in range(10)}
        namespace = {'discord':discord,'random':random,'itertools':itertools,'asyncio':asyncio,
                     'player_queue':players,'ROLES':['Top','Jungle','Mid','ADC','Support'],
                     'role_display_name':lambda role:role, 'role_emoji':lambda role:f'[{role}]',
                     'QUEUE_THEMES':{'captains':('',0xFACC15)},
                     'queue_locked':False,'queue_test_mode':False,'is_admin_member':lambda user:False}
        exec(compile(ast.Module(body=[selector,option_helper,line_helper,role_view,cls],type_ignores=[]),'bot.py','exec'),namespace)
        return namespace

    async def test_random_captains_and_draft_controls(self):
        namespace = self.draft_namespace()
        players = namespace['player_queue']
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

    async def test_alternating_picks_through_match_confirmation(self):
        namespace = self.draft_namespace()
        channel = SimpleNamespace(send=AsyncMock(), guild=object())
        view = namespace['CaptainDraftView'](channel)
        self.addCleanup(view.stop)
        generate = AsyncMock()
        namespace.update(captain_draft=view, generate_teams=generate,
                         team_generation_lock=asyncio.Lock(), SimpleNamespace=SimpleNamespace)

        def interaction(uid):
            return SimpleNamespace(user=SimpleNamespace(id=uid), response=SimpleNamespace(
                send_message=AsyncMock(), edit_message=AsyncMock()))

        blue, red = view.captains
        available = sorted(set(view.roster) - {blue, red})
        captain = interaction(blue)
        begin = view.children[-1]
        await begin.callback(captain)
        self.assertIn(f'<@{blue}>,', captain.response.edit_message.call_args.kwargs['content'])
        self.assertIn('Blue, Red, Blue, Red, Blue, Red, Blue, Red', view.embed().description)

        first_menu = view.children[0]
        first_menu._values = [str(available[0])]
        for uid in (red, available[0]):
            rejected = interaction(uid)
            await first_menu.callback(rejected)
            rejected.response.send_message.assert_awaited_once_with(
                "It is the other captain's turn.", ephemeral=True)
        self.assertEqual(view.turn, 0)

        for turn, (uid, player) in enumerate(zip([blue, red] * 4, available)):
            menu = view.children[0]
            if turn == 1:
                duplicate = interaction(red)
                self.assertNotIn(str(available[0]), {option.value for option in menu.options})
                menu._values = [str(available[0])]
                await menu.callback(duplicate)
                duplicate.response.send_message.assert_awaited_once_with(
                    'That player has already been picked.', ephemeral=True)
                repeated_start = interaction(blue)
                await begin.callback(repeated_start)
                repeated_start.response.send_message.assert_awaited_once()
                self.assertEqual(view.turn, 1)
                self.assertIn(available[0], view.teams[0])
            picker = interaction(uid)
            menu._values = [str(player)]
            await menu.callback(picker)
            self.assertEqual(view.turn, turn + 1)
            self.assertEqual(view.teams[turn % 2][-1], player)
            message = picker.response.edit_message.call_args.kwargs['content']
            if turn < 7:
                self.assertEqual(message, f'<@{red if uid == blue else blue}>, your pick.')
            else:
                self.assertIn('Teams drafted.', message)

        stale = interaction(blue)
        await first_menu.callback(stale)
        stale.response.send_message.assert_awaited_once_with(
            'This pick menu is outdated. Use the current draft menu.', ephemeral=True)
        self.assertEqual(view.teams, [[blue, *available[::2]], [red, *available[1::2]]])
        view.assignments = [dict(zip(namespace['ROLES'], team)) for team in view.teams]
        view.refresh_controls()
        await view.children[1].callback(interaction(blue))
        generate.assert_not_awaited()
        await view.children[3].callback(interaction(red))
        self.assertTrue(view.completed)
        generate.assert_awaited_once_with(
            SimpleNamespace(send=channel.send, channel=channel, guild=channel.guild), drafted=view)
