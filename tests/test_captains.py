import ast
import asyncio
from pathlib import Path
import random
import itertools
import unittest
import discord
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock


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
        self.assertEqual(view.order, [])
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

    def interaction(self, uid):
        return SimpleNamespace(user=SimpleNamespace(id=uid), response=SimpleNamespace(
            send_message=AsyncMock(), edit_message=AsyncMock()))

    async def test_priority_outcomes_for_either_captain(self):
        namespace = self.draft_namespace()
        namespace['select_captains'] = lambda roster: [1, 3]
        for winner, loser in ((1, 3), (3, 1)):
            for first_pick, side in itertools.product((True, False), (0, 1)):
                with self.subTest(winner=winner, first_pick=first_pick, side=side):
                    draw = Mock(return_value=winner)
                    namespace['random'] = SimpleNamespace(choice=draw)
                    view = namespace['CaptainDraftView'](None)
                    self.addCleanup(view.stop)
                    namespace['captain_draft'] = view
                    start = view.children[-1]
                    await start.callback(self.interaction(loser))
                    draw.assert_called_once_with([1, 3])
                    self.assertEqual(view.priority_captain, winner)
                    self.assertIn(f'Player {winner} must choose', view.embed().description)
                    self.assertEqual([button.label for button in view.children], ['First Pick', 'Blue Side', 'Red Side'])

                    repeated = self.interaction(winner)
                    await start.callback(repeated)
                    repeated.response.send_message.assert_awaited_once()
                    draw.assert_called_once()
                    obsolete = view.children[0]
                    wrong_captain = self.interaction(loser)
                    await obsolete.callback(wrong_captain)
                    wrong_captain.response.send_message.assert_awaited_once()
                    self.assertIsNone(view.first_pick_captain)

                    if first_pick:
                        await obsolete.callback(self.interaction(winner))
                        self.assertFalse(view.started)
                        self.assertIn(f'Player {loser} must choose', view.embed().description)
                        self.assertEqual([button.label for button in view.children], ['Blue Side', 'Red Side'])
                        stale = self.interaction(winner)
                        await obsolete.callback(stale)
                        stale.response.send_message.assert_awaited_once()
                        chooser, opposing = loser, winner
                    else:
                        chooser, opposing = winner, loser

                    button = view.children[side if first_pick else side + 1]
                    wrong_captain = self.interaction(opposing)
                    await button.callback(wrong_captain)
                    wrong_captain.response.send_message.assert_awaited_once()
                    self.assertFalse(view.started)
                    await button.callback(self.interaction(chooser))
                    self.assertTrue(view.started)
                    self.assertEqual(view.captains[side], chooser)
                    self.assertEqual(view.captains[1 - side], opposing)
                    self.assertEqual(view.first_pick_captain, opposing)
                    self.assertEqual(view.order, [1 - side, side] * 4)
                    self.assertIn(('Red, Blue' if side == 0 else 'Blue, Red') + ',', view.embed().description)
                    self.assertIn(f'Player {view.captains[0]}', view.embed().fields[0].name)
                    duplicate = self.interaction(chooser)
                    await button.callback(duplicate)
                    duplicate.response.send_message.assert_awaited_once()
                    self.assertEqual(view.order, [1 - side, side] * 4)

    async def test_replacement_is_used_in_draw_and_locks_after_start(self):
        namespace = self.draft_namespace()
        draw = Mock(return_value=8)
        namespace.update(select_captains=lambda roster: [1, 3], random=SimpleNamespace(choice=draw),
                         is_admin_member=lambda user: user.id == 99)
        view = namespace['CaptainDraftView'](None)
        self.addCleanup(view.stop)
        namespace['captain_draft'] = view
        replacement = view.children[0]
        replacement._values = ['8']
        await replacement.callback(self.interaction(99))
        await view.children[-1].callback(self.interaction(99))
        draw.assert_called_once_with([8, 3])
        replacement._values = ['7']
        stale = self.interaction(99)
        await replacement.callback(stale)
        stale.response.send_message.assert_awaited_once()
        self.assertEqual(view.captains, [8, 3])
        self.assertEqual(view.priority_captain, 8)
        blocked = self.interaction(99)
        await view.children[0].callback(blocked)
        blocked.response.send_message.assert_awaited_once()

    async def test_blue_alternates_through_match_confirmation(self):
        await self.check_draft_through_match_confirmation(first_side=0)

    async def test_red_alternates_with_staff_playing_both_captains(self):
        await self.check_draft_through_match_confirmation(first_side=1, test_mode=True)

    async def test_timeout_cancels_pending_side_decision(self):
        namespace = self.draft_namespace()
        view = namespace['CaptainDraftView'](None)
        self.addCleanup(view.stop)
        winner, other = view.captains
        namespace.update(captain_draft=view, random=SimpleNamespace(choice=Mock(return_value=winner)),
                         clear_5v5_queue_state=AsyncMock(), delete_queue_message=AsyncMock(),
                         update_queue_message=AsyncMock(), ensure_queue_launcher=AsyncMock())
        view.message = SimpleNamespace(edit=AsyncMock())
        await view.children[-1].callback(self.interaction(winner))
        await view.children[0].callback(self.interaction(winner))
        side_button = view.children[0]
        await view.on_timeout()
        self.assertIsNone(namespace['captain_draft'])
        namespace['clear_5v5_queue_state'].assert_awaited_once_with('Captains draft timed out.')
        namespace['ensure_queue_launcher'].assert_awaited_once_with(repost=True)
        view.message.edit.assert_awaited_once_with(content='Draft timed out. Queue canceled.', view=None)
        stale = self.interaction(other)
        await side_button.callback(stale)
        stale.response.send_message.assert_awaited_once()
        self.assertFalse(view.started)

    async def check_draft_through_match_confirmation(self, first_side, test_mode=False):
        namespace = self.draft_namespace()
        channel = SimpleNamespace(send=AsyncMock(), guild=object())
        view = namespace['CaptainDraftView'](channel)
        self.addCleanup(view.stop)
        generate = AsyncMock()
        winner, other = view.captains
        namespace.update(captain_draft=view, generate_teams=generate, queue_test_mode=test_mode,
                         is_admin_member=lambda user: user.id == 99, random=SimpleNamespace(choice=Mock(return_value=winner)),
                         team_generation_lock=asyncio.Lock(), SimpleNamespace=SimpleNamespace)

        def interaction(uid):
            return self.interaction(99 if test_mode else uid)

        captain = interaction(winner)
        begin = view.children[-1]
        await begin.callback(captain)
        await view.children[0].callback(captain)
        side_choice = interaction(other)
        await view.children[1 - first_side].callback(side_choice)
        blue, red = view.captains
        available = sorted(set(view.roster) - {blue, red})
        self.assertIn(f'<@{winner}>,', side_choice.response.edit_message.call_args.kwargs['content'])

        first_menu = view.children[0]
        first_menu._values = [str(available[0])]
        for uid in (other, available[0]):
            rejected = self.interaction(uid)
            await first_menu.callback(rejected)
            rejected.response.send_message.assert_awaited_once_with(
                "It is the other captain's turn.", ephemeral=True)
        self.assertEqual(view.turn, 0)

        for turn, (uid, player) in enumerate(zip([winner, other] * 4, available)):
            menu = view.children[0]
            if turn == 1:
                duplicate = interaction(other)
                self.assertNotIn(str(available[0]), {option.value for option in menu.options})
                menu._values = [str(available[0])]
                await menu.callback(duplicate)
                duplicate.response.send_message.assert_awaited_once_with(
                    'That player has already been picked.', ephemeral=True)
                repeated_start = interaction(winner)
                await begin.callback(repeated_start)
                repeated_start.response.send_message.assert_awaited_once()
                self.assertEqual(view.turn, 1)
                self.assertIn(available[0], view.teams[first_side])
            picker = interaction(uid)
            menu._values = [str(player)]
            await menu.callback(picker)
            self.assertEqual(view.turn, turn + 1)
            self.assertEqual(view.teams[(first_side + turn) % 2][-1], player)
            message = picker.response.edit_message.call_args.kwargs['content']
            if turn < 7:
                self.assertEqual(message, f'<@{red if uid == blue else blue}>, your pick.')
            else:
                self.assertIn('Teams drafted.', message)

        stale = interaction(blue)
        await first_menu.callback(stale)
        stale.response.send_message.assert_awaited_once_with(
            'This pick menu is outdated. Use the current draft menu.', ephemeral=True)
        self.assertEqual(view.teams[first_side], [winner, *available[::2]])
        self.assertEqual(view.teams[1 - first_side], [other, *available[1::2]])
        for side, uid in enumerate((blue, red)):
            role_interaction = interaction(uid)
            await view.children[2 * side].callback(role_interaction)
            role_view = role_interaction.response.send_message.call_args.kwargs['view']
            self.addCleanup(role_view.stop)
            for control, player in zip(role_view.children, view.teams[side]):
                control._values = [str(player)]
                await control.callback(interaction(uid))
        await view.children[1].callback(interaction(blue))
        generate.assert_not_awaited()
        await view.children[3].callback(interaction(red))
        self.assertTrue(view.completed)
        generate.assert_awaited_once_with(
            SimpleNamespace(send=channel.send, channel=channel, guild=channel.guild), drafted=view)
