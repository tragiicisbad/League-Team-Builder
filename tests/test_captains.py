import pcl_ui
import ast
import asyncio
import copy
from pathlib import Path
import random
import threading
from discord.ext import commands
import itertools
import unittest
from urllib.parse import quote
import discord
import psycopg
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from pcl_ratings import RANK_RATINGS, rank_for_rating
from opgg_profiles import parse_profile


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
        start.assert_awaited_once_with(channel, confirmed_ids=None)

    def draft_namespace(self, *, fixed_pair=True):
        tree = ast.parse(Path('bot.py').read_text(encoding='utf-8'))
        cls = next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name == 'CaptainDraftView')
        selector = next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name == 'captain_eligibility_order')
        ratings = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'captain_ratings')
        start = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'start_captain_draft')
        clear = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'clear_5v5_queue_state_unlocked')
        role_view = next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name == 'CaptainRoleView')
        line_helper = next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name == 'captain_player_line')
        display_helpers = [node for node in tree.body if getattr(node, "name", "") in
                           {"rating_select_rank_label", "rank_emoji", "rank_role_name", "option_emoji"}]
        emoji_mapping = next(node for node in tree.body if isinstance(node, ast.Assign)
                             and any(isinstance(target, ast.Name) and target.id == "RANK_EMOJIS"
                                     for target in node.targets))
        players = {uid:{'name':f'Player {uid}','rating':uid*100} for uid in range(10)}
        namespace = {'copy':copy,'pcl_ui':pcl_ui,'discord':discord,'random':random,'itertools':itertools,'asyncio':asyncio,'psycopg':psycopg,
                     'player_queue':players,'ROLES':['Top','Jungle','Mid','ADC','Support'],
                     'role_display_name':lambda role:role, 'role_emoji':lambda role:f'[{role}]',
                     'QUEUE_THEMES':{'captains':('',0xFACC15)}, 'COLOR_WARNING':0xFACC15,
                     'queue_locked':False,'queue_test_mode':False,'is_admin_member':lambda user:False,
                     'captain_draft':None,'active_queue_type':'captains','MAX_QUEUE_SIZE':10,
                     'stop_queue_expire_task':Mock(), 'logging':Mock(), 'queue_message_id':123,
                     'save_queue_snapshot': Mock(), 'flush_queue_snapshot': AsyncMock(),
                     'bot':SimpleNamespace(_connection=Mock(), get_emoji=Mock(return_value=None),
                                           get_user=lambda uid: SimpleNamespace(name=f"Player {uid}")),
                     'approved_profile_urls':Mock(return_value={}),
                     'RANK_RATINGS':RANK_RATINGS, 'rank_for_rating':rank_for_rating}
        exec(compile(ast.Module(body=[emoji_mapping, *display_helpers, selector, ratings, start, clear,
                                      line_helper, role_view, cls], type_ignores=[]), 'bot.py', 'exec'), namespace)
        if fixed_pair:
            # Pin only the pair draw in tests that depend on specific player IDs.
            namespace['CaptainDraftView'].choose_pair = staticmethod(lambda pairs: pairs[0])
        namespace['captain_participation'] = lambda ids: [list(ids), list(ids)]
        namespace['stored_captain_ratings'] = namespace['captain_ratings']
        namespace['captain_ratings'] = lambda roster: {uid: players[uid].get('rating') for uid in roster}
        return namespace

    def draft_channel(self):
        return SimpleNamespace(id=33, send=AsyncMock(),
                               guild=SimpleNamespace(id=10, me=object(), get_member=Mock(return_value=None)),
                               permissions_for=Mock(return_value=SimpleNamespace(external_emojis=True)))

    async def test_account_names_begin_at_snake_draft_and_keep_real_pings(self):
        import draft_recovery
        ns, channel = self.draft_namespace(), self.draft_channel()
        members = {uid: SimpleNamespace(id=uid, name=f"handle_{uid}", nick="Alias",
                                        display_name="Alias", global_name="Profile") for uid in range(10)}
        channel.guild.get_member.side_effect = members.get
        channel.guild.fetch_member = AsyncMock()
        before = copy.deepcopy(ns["player_queue"])
        d = await self.make_draft(ns, channel)
        self.addCleanup(d.stop)
        self.assertEqual(d.setup_content(), "<@0> <@1>")
        self.assertEqual(d.available_player_display(2)[0], "Alias")
        self.assertNotIn("handle", str((await d.embed()).to_dict()))
        d.priority_captain, d.first_pick_captain = 0, 0
        d.started, d.order = True, [0,1,1,0,0,1,1,0]
        await d.resolve_missing_names()
        channel.guild.fetch_member.assert_not_awaited()
        d.refresh_controls()
        self.assertEqual(d.children[0].options[0].label, "handle_2")
        self.assertIn("<@0>", d.pick_prompt())
        draw = await d.embed()
        self.assertIn(r"Draw winner: handle\_0", draw.description)
        self.assertNotIn("<@", str(draw.to_dict()))
        d.teams[0].append(2)
        d.assignments[0]["Top"] = 2
        roles = ns["CaptainRoleView"](d, 0)
        self.addCleanup(roles.stop)
        self.assertIn(r"handle\_2", roles.embed().description)
        self.assertEqual([o.label for o in roles.children[0].options], ["handle_0", "handle_2"])
        for value in ("Profile", "Alias", "Player 2"):
            self.assertNotIn(value, str((await d.embed()).to_dict()))
        self.assertEqual(ns["player_queue"], before)
        self.assertNotIn("handle", str(draft_recovery.checkpoint(d, 123, False)))

    async def test_discord_cache_misses_never_reuse_nicknames_or_expose_raw_ids(self):
        ns, channel = self.draft_namespace(), self.draft_channel()
        ns["player_queue"][7].update(test_player=True, name="Test seven")
        channel.guild.get_member.side_effect = lambda uid: None if uid in (1, 2, 3, 4, 5, 7) else SimpleNamespace(name="cached")
        ns["bot"].get_user = Mock(side_effect=lambda uid: SimpleNamespace(name="account") if uid == 1 else None)
        async def fetch(uid):
            if uid == 3:
                raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "no access")
            if uid == 4:
                raise OSError("offline")
            return SimpleNamespace(id=uid if uid == 2 else 99, name="fetched", display_name="Alias")
        channel.guild.fetch_member = AsyncMock(side_effect=fetch)
        d = await self.make_draft(ns, channel)
        self.addCleanup(d.stop)
        d.started = True
        await d.resolve_missing_names()
        self.assertCountEqual([c.args[0] for c in channel.guild.fetch_member.await_args_list], [2, 3, 4, 5])
        self.assertEqual([d.draft_name(i) for i in (1,2,3,4,5,7)],
                         ["account", "fetched", "Player 04", "Player 05", "Player 06", "Test seven"])
        channel.guild.get_member.side_effect = lambda uid: SimpleNamespace(name="recovered") if uid == 3 else None
        self.assertEqual(d.draft_player_option(3).label, "recovered")
        self.assertEqual(d.draft_label(7), "Test seven")
        self.assertEqual(channel.guild.fetch_member.await_count, 4)

    async def test_available_player_rating_display_uses_draft_snapshot_and_discord_limits(self):
        class DraftEmoji(discord.PartialEmoji):
            guild_id = 20

            def is_usable(self):
                return self.name != "iron"

        namespace = self.draft_namespace()
        channel = self.draft_channel()
        players = namespace["player_queue"]
        snapshot = [3001, 2600, 2800, 3000, 0, 0, 2600, 0, 2000, 1900]
        for uid, rating in enumerate(snapshot):
            players[uid].update(rating=rating, role_ratings={"Top": 9000}, season_rating_change=1000)
        names = {0: "X" * 180, 1: "Same Name", 6: "Same Name"}
        channel.guild.get_member.side_effect = lambda uid: SimpleNamespace(
            name=names.get(uid, f"Player {uid}"), display_name="Server nickname")
        emojis = {}
        for value in namespace["RANK_EMOJIS"].values():
            emoji = DraftEmoji.from_str(value)
            emojis[emoji.id] = emoji
        namespace["bot"].get_emoji.side_effect = emojis.get
        namespace["random"] = SimpleNamespace(shuffle=lambda group: None)
        lookup = Mock(side_effect=namespace["captain_ratings"])
        namespace["captain_ratings"] = lookup
        view = await self.make_draft(namespace, channel)
        self.addCleanup(view.stop)
        self.assertEqual(view.captains, [4, 5])
        view.started, view.order = True, [0, 1, 1, 0, 0, 1, 1, 0]
        view.priority_captain = view.captains[0]
        players[1]["rating"] = 700
        view.refresh_controls()
        field = (await view.embed()).fields[-1]
        self.assertEqual(field.name, "Available Players (8 Remaining)")
        lines = field.value.splitlines()
        options = view.children[0].options
        self.assertEqual([option.value for option in options], ["0", "1", "2", "3", "6", "7", "8", "9"])
        self.assertEqual([option.label for option in options if option.value in ("1", "6")], ["Same Name"] * 2)
        self.assertEqual(options[1].description, "Diamond II • ID 1")
        self.assertEqual(options[4].description, "Diamond II • ID 6")
        self.assertEqual(options[1].emoji.name, "diamond")
        self.assertTrue(lines[1].startswith("Same Name — Diamond II"))
        self.assertEqual(options[5].description, "Iron IV")
        self.assertIsNone(options[5].emoji)
        self.assertTrue(lines[0].endswith("— Master +201 - N/A ([Fill] / [Fill])"))
        self.assertEqual(options[2].description, "Master")
        self.assertEqual(options[3].description, "Master +200")
        self.assertEqual(len(options[0].label), 100)
        self.assertTrue(all(len(option.description) <= 100 for option in options))
        self.assertLessEqual(len(field.value), 1024)
        for line, option in zip(lines, options):
            rank = option.description.split(" • ")[0]
            self.assertTrue(line.endswith(f"— {rank} - N/A ([Fill] / [Fill])"))
        channel.permissions_for.return_value.external_emojis = False
        view.refresh_controls()
        self.assertIsNone(view.children[0].options[1].emoji)
        self.assertIn("Same Name — Diamond II", (await view.embed()).fields[-1].value)
        self.assertEqual(view.roster[1]["rating"], 2600)
        lookup.assert_called_once()
        later_draft = await self.make_draft(namespace, channel)
        self.addCleanup(later_draft.stop)
        self.assertEqual(later_draft.roster[1]["rating"], 700)
        self.assertEqual(later_draft.available_player_display(1)[1], "Bronze I")

    async def test_approved_links_follow_picks_and_refresh_after_revocation_or_failure(self):
        namespace = self.draft_namespace()
        channel = self.draft_channel()
        channel.guild.get_member.return_value = SimpleNamespace(name="Same *Name*", display_name="Same *Name*")
        profiles = {uid: f"https://op.gg/lol/summoners/na/Draft{uid}-NA1" for uid in (0, 1, 2, 3)}
        lookup = namespace["approved_profile_urls"]
        lookup.side_effect = lambda roster: dict(profiles)
        view = await self.make_draft(namespace, channel)
        self.addCleanup(view.stop)
        namespace["captain_draft"] = view
        view.solo_ranks = {url: "Gold III" for url in profiles.values()}
        setup = (await view.embed())
        self.assertTrue(setup.fields[0].value.startswith("**Same \\*Name\\*** — "))
        self.assertNotIn("👑", setup.title)
        self.assertIn(f"Iron IV - [Gold III]({profiles[0]})", setup.fields[0].value)
        self.assertIn(f"Iron III - [Gold III]({profiles[1]})", setup.fields[1].value)
        self.assertIn("Lobby ranks #9 and #10", setup.fields[2].name)
        view.started, view.priority_captain, view.order = True, 0, [0, 1, 1, 0, 0, 1, 1, 0]
        view.refresh_controls()
        before = (await view.embed())
        self.assertIn(f"Iron II - [Gold III]({profiles[2]})", before.fields[-1].value)
        self.assertIn(f"Iron I - [Gold III]({profiles[3]})", before.fields[-1].value)
        self.assertIn("Same \\*Name\\*", before.fields[-1].value)
        self.assertIn("Bronze IV - N/A ([Fill] / [Fill])\n", before.fields[-1].value)
        namespace["player_queue"][2]["rating"] = 2600
        pick = self.interaction(0)
        pick.data["values"] = ["2"]
        await view.children[0].callback(pick)
        after = pick.edit_original_response.call_args.kwargs["view"]._presentation["embed"]
        self.assertIn(f"Iron II - [Gold III]({profiles[2]})", after.fields[0].value)
        self.assertIn(f"Iron III - [Gold III]({profiles[1]})", after.fields[1].value)
        for embed in (setup, before, after):
            for field in embed.fields:
                self.assertNotRegex(field.value, r"\(\d+\)")
        self.assertNotIn(profiles[2], after.fields[-1].value)
        self.assertEqual(lookup.call_count, 3)
        lookup.assert_called_with(tuple(view.roster))
        removed = profiles.pop(2)
        revoked = (await view.embed()).fields[0].value
        self.assertNotIn(removed, revoked)
        self.assertIn("— Iron II", revoked)
        lookup.side_effect = psycopg.OperationalError("unavailable")
        next_pick = self.interaction(1)
        next_pick.data["values"] = ["3"]
        await view.children[0].callback(next_pick)
        self.assertEqual(view.turn, 2)
        failed_render = str(next_pick.edit_original_response.call_args.kwargs["view"]._presentation["embed"].to_dict())
        self.assertIn("Iron I", failed_render)
        self.assertNotIn("https://op.gg", failed_render)

    async def test_long_approved_links_fit_discord_when_roster_is_full(self):
        namespace = self.draft_namespace()
        channel = self.draft_channel()
        channel.guild.get_member.return_value = SimpleNamespace(name="*" * 200, display_name="Nickname")
        profiles = {}
        for uid, player in namespace["player_queue"].items():
            player.update(name="A" * 200, rating=2**31 - 10 + uid, primary_role="Support", secondary_role="Jungle")
            base = "https://op.gg/lol/summoners/kr/" + quote("漢" * 51) + str(uid)
            url = base + "a" * (500 - len(base) - len("-KR1")) + "-KR1"
            self.assertEqual(parse_profile(url).url, url)
            profiles[uid] = url
        namespace["approved_profile_urls"].return_value = profiles
        view = await self.make_draft(namespace, channel)
        self.addCleanup(view.stop)
        view.started, view.priority_captain, view.order = True, view.captains[0], [0, 1, 1, 0, 0, 1, 1, 0]
        for complete in (False, True):
            if complete:
                view.teams = [[0, 2, 4, 6, 8], [1, 3, 5, 7, 9]]
                view.assignments = [dict(zip(namespace["ROLES"], team)) for team in view.teams]
                view.turn = 8
            embed = (await view.embed())
            self.assertLessEqual(len(embed), 6000)
            layout = pcl_ui.layout(embed=embed, controller=view, split=True)
            self.assertLessEqual(layout.content_length(), 4000)
            self.assertLessEqual(layout.total_children_count, 40)
            for url in profiles.values():
                self.assertIn(url, str(layout.to_components()))
            self.assertLessEqual(len(embed.fields), 25)
            self.assertTrue(all(len(field.value) <= 1024 and len(field.name) <= 256 for field in embed.fields))
            displayed = "\n".join(field.value for field in embed.fields)
            self.assertNotIn("[OP.GG]", displayed)
            for uid, url in profiles.items():
                self.assertEqual(displayed.count(f"Master +{view.roster[uid]['rating'] - 2800} - [N/A]({url})"), 1)
            if complete:
                self.assertIn(" - Support", displayed)

    async def test_compact_snake_board_keeps_distinguishing_last_character_and_links(self):
        ns, channel = self.draft_namespace(), self.draft_channel()
        handles = {uid: "a" * 30 + "_" + str(uid) for uid in range(10)}
        channel.guild.get_member.side_effect = lambda uid: SimpleNamespace(
            name=handles[uid], display_name="Shared nickname")
        profiles = {uid: f"https://op.gg/lol/summoners/kr/{quote('漢' * 51)}{uid}-KR1"
                    for uid in range(10)}
        ns["approved_profile_urls"].return_value = profiles
        d = await self.make_draft(ns, channel)
        self.addCleanup(d.stop)
        d.started, d.priority_captain, d.order = True, 0, [0, 1, 1, 0, 0, 1, 1, 0]
        d.solo_ranks = {url: "Grandmaster 856 LP" for url in profiles.values()}
        d.refresh_controls()
        layout = pcl_ui.layout(embed=await d.embed(), content=d.pick_prompt(), controller=d, split=True)
        self.assertLessEqual(layout.content_length(), 4000)
        self.assertLessEqual(layout.total_children_count, 40)
        text = "\n".join(c.content for c in layout.walk_children() if isinstance(c, discord.ui.TextDisplay))
        self.assertNotIn("Shared nickname", text)
        for uid, handle in handles.items():
            self.assertIn(discord.utils.escape_markdown(handle), text)
            self.assertIn(profiles[uid], str(layout.to_components()))

    async def test_every_combination_of_pair_gaps(self):
        import captain_auction
        for mask in range(32):
            ratings = []
            expected = []
            for i in range(5):
                valid = mask & (1 << i)
                ratings.extend((500*i, 500*i + (400 if valid else 401)))
                if valid:
                    expected.append((2*i, 2*i+1))
            roster = {uid: {"rating": rating} for uid, rating in enumerate(ratings)}
            self.assertEqual(captain_auction.eligible_pairs(roster, list(roster)), expected)
            self.assertEqual(captain_auction.eligible_pairs(roster, list(roster), {1, 4}),
                             [pair for pair in expected if not {1, 4}.intersection(pair)])

    async def test_random_pair_draw_and_role_eligibility(self):
        import captain_auction
        ns = self.draft_namespace(fixed_pair=False)
        for player in ns['player_queue'].values():
            player.update(primary_role="Top", secondary_role="Mid", third_role="Fill")
        expected = [(i, i+1) for i in range(0, 10, 2)]
        for selected in expected:
            view = ns['CaptainDraftView'](self.draft_channel())
            self.addCleanup(view.stop)
            view.choose_pair = Mock(return_value=selected)
            await view.load_ratings()
            view.choose_pair.assert_called_once_with(expected)
            self.assertEqual(view.captains, list(selected))
            self.assertEqual(view.teams, [[selected[0]], [selected[1]]])
            view.refresh_controls()
            await view.embed()
            self.assertEqual(view.choose_pair.call_count, 1)
        for player in view.roster.values():
            player["third_role"] = "ADC"
        self.assertEqual(captain_auction.eligible_pairs(view.roster, view.eligibility_order), [])

    async def test_participation_keeps_slots_and_survives_restart_and_redraw(self):
        import draft_recovery
        ns = self.draft_namespace()
        ns["captain_participation"] = lambda ids: [[0, 2, 3, 6, 7], [0, 2, 3]]
        ns["is_admin_member"] = lambda user: user.id == 99
        view = await self.make_draft(ns, self.draft_channel())
        self.addCleanup(view.stop)
        self.assertEqual(view.captains, [2, 3])
        self.assertIn(1, view.remaining_players())
        self.assertEqual(view.available_pairs(), [(6, 7)])
        saved = draft_recovery.checkpoint(view, 123, False)
        self.assertFalse(draft_recovery.restore(view, dict(saved, participation=[[0], []]), 123, False, ns["ROLES"]))
        view.participation = None
        self.assertTrue(draft_recovery.restore(view, saved, 123, False, ns["ROLES"]))
        ns["captain_draft"] = view
        await view.children[0].callback(self.interaction(99))
        self.assertEqual(view.captains, [6, 7])
        self.assertIn("waived", (await view.embed()).description)
        self.assertEqual(view.available_pairs(), [(0, 1)])
        await view.children[0].callback(self.interaction(99))
        self.assertEqual(view.captains, [0, 1])
        self.assertTrue(view.fallback_pair)
        self.assertFalse(view.available_pairs())

    async def test_fallback_for_newcomers_and_split_veterans_survives_restart(self):
        import draft_recovery
        for groups in ([[0], []], [[0, 1, 2, 3], [0, 2]], [[], []]):
            ns = self.draft_namespace()
            ns["captain_participation"] = Mock(return_value=groups)
            view = await self.make_draft(ns, self.draft_channel())
            self.addCleanup(view.stop)
            self.assertEqual(view.captains, [0, 1])
            self.assertIn("Fallback draw", (await view.embed()).description)
            # Excusing both can leave one active veteran and trigger the existing activity waiver.
            self.assertEqual(view.available_pairs(), [(2, 3)] if groups[1] else [])
            saved = draft_recovery.checkpoint(view, 123, False)
            recovered = ns["CaptainDraftView"](self.draft_channel())
            self.addCleanup(recovered.stop)
            self.assertTrue(draft_recovery.restore(recovered, saved, 123, False, ns["ROLES"]))
            self.assertTrue(recovered.fallback_pair)
            for changes in (dict(participation=[[2, 3], [2, 3]]), dict(excused=[0]),
                            dict(captains=[2, 3], teams=[[2], [3]]), dict(eligibility_order=list(reversed(range(10))))):
                self.assertFalse(draft_recovery.restore(recovered, dict(saved, **changes), 123, False, ns["ROLES"]))

    async def test_staff_redraw_uses_original_bottom_pair_only_after_last_normal_pair(self):
        ns = self.draft_namespace()
        ns.update(captain_participation=lambda ids: [[4, 5], [4, 5]], is_admin_member=lambda user: True)
        view = await self.make_draft(ns, self.draft_channel())
        self.addCleanup(view.stop)
        ns["captain_draft"] = view
        self.assertEqual(view.captains, [4, 5])
        self.assertFalse(view.fallback_pair)
        self.assertIn("fallback captains", (await view.embed()).fields[-1].value)
        await view.children[0].callback(self.interaction(99))
        self.assertEqual(view.excused, {4, 5})
        self.assertTrue(view.fallback_pair)
        self.assertEqual(view.captains, [0, 1])
        self.assertFalse(view.available_pairs())

    async def test_fallback_cannot_bypass_role_coverage(self):
        import captain_auction
        ns = self.draft_namespace()
        for player in ns["player_queue"].values():
            player.update(primary_role="Top", secondary_role="Jungle", third_role="Mid")
        self.assertEqual(captain_auction.draw_options(ns["player_queue"], list(range(10)), [[], []], set()),
                         ([], False))

    async def test_history_unavailable_never_draws_and_test_queue_bypasses(self):
        ns = self.draft_namespace()
        ns["captain_participation"] = Mock(side_effect=psycopg.OperationalError())
        view = await self.make_draft(ns, self.draft_channel())
        self.addCleanup(view.stop)
        self.assertTrue(view.rating_lookup_failed)
        self.assertFalse(view.captains)
        ns["queue_test_mode"] = True
        await view.load_ratings()
        self.assertEqual(view.captains, [0, 1])
        ns["captain_participation"].assert_called_once()

    async def test_fallback_respects_shuffled_ties_and_staff_exclusions(self):
        import draft_recovery
        import captain_auction
        ns = self.draft_namespace()
        ns.update(captain_participation=lambda ids: [[], []],
                  random=SimpleNamespace(shuffle=lambda group: group.reverse()))
        for player in ns["player_queue"].values():
            player.update(rating=1500, primary_role="Fill", secondary_role="Mid", third_role="Top")
        view = await self.make_draft(ns, self.draft_channel())
        self.addCleanup(view.stop)
        self.assertEqual(view.captains, [9, 8])
        saved = draft_recovery.checkpoint(view, 123, False)
        self.assertTrue(draft_recovery.restore(view, saved, 123, False, ns["ROLES"]))
        self.assertEqual(view.captains, [9, 8])
        for uid in (8, 9):
            self.assertEqual(captain_auction.draw_options(view.roster, view.eligibility_order,
                                                         view.participation, {uid}), ([], False))

    async def test_gap_exception_only_when_no_other_pair_qualifies(self):
        import draft_recovery
        ns = self.draft_namespace()
        for uid, player in ns["player_queue"].items():
            player["rating"] = uid*401
        view = await self.make_draft(ns, self.draft_channel())
        self.addCleanup(view.stop)
        self.assertEqual(view.captains, [0, 1])
        self.assertTrue(view.fallback_pair)
        self.assertNotIn("within 400", (await view.embed()).description)
        self.assertTrue(view.children[0].disabled)
        saved = draft_recovery.checkpoint(view, 123, False)
        self.assertTrue(draft_recovery.restore(view, saved, 123, False, ns["ROLES"]))
        ns["player_queue"][5]["rating"] -= 1
        normal = await self.make_draft(ns, self.draft_channel())
        self.addCleanup(normal.stop)
        self.assertEqual(normal.captains, [4, 5])
        self.assertFalse(normal.fallback_pair)
        self.assertIsNone(normal.auction)

    async def test_selected_captains_and_draft_controls(self):
        namespace = self.draft_namespace()
        players = namespace['player_queue']
        players[1].update(primary_role='Mid', secondary_role='Top', avoided_role='Support')
        view = await self.make_draft(namespace, self.draft_channel())
        option = view.draft_player_option(1, show_preferences=True)
        self.assertEqual(option.label, "Player 1")
        self.assertTrue(option.description.startswith("Iron III • "))
        self.assertNotIn("100", option.description)
        self.assertIn('Primary: Mid',option.description)
        self.assertIn('Secondary: Top',option.description)
        self.assertIn('Avoid: Support',option.description)
        self.assertEqual(len(set(view.captains)),2)
        self.assertTrue(set(view.captains) <= set(players))
        self.assertLessEqual(players[view.captains[0]]['rating'], players[view.captains[1]]['rating'])
        self.assertEqual(view.captains, [0, 1])
        self.assertEqual(view.order, [])
        self.assertEqual(len(view.children),2)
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
        wrong_captain = self.interaction(view.captains[1])
        await view.children[0].callback(wrong_captain)
        wrong_captain.followup.send.assert_awaited_once()
        self.assertTrue(wrong_captain.followup.send.call_args.kwargs['ephemeral'])
        self.assertIn('[Fill] / [Fill]',(await view.embed()).fields[0].value)
        view.assignments = [dict(zip(namespace['ROLES'],view.teams[0])),dict(zip(namespace['ROLES'],view.teams[1]))]
        view.refresh_controls()
        self.assertFalse(view.children[1].disabled)
        captain_interaction = self.interaction(view.captains[0])
        await view.children[1].callback(captain_interaction)
        self.assertEqual(view.confirmed,[True,False])
        self.assertFalse(view.completed)
        # A changed role assignment invalidates only that captain's confirmation.
        private = namespace['CaptainRoleView'](view,0)
        captain_interaction.data["values"] = [str(view.teams[0][1])]
        await private.children[0].callback(captain_interaction)
        self.assertEqual(view.confirmed,[False,False])
        private.stop()
        view.stop()

    async def make_draft(self, namespace, channel):
        draft = namespace["CaptainDraftView"](channel)
        await draft.load_ratings()
        draft.refresh_controls()
        draft.message = SimpleNamespace(id=44, edit=AsyncMock())
        return draft

    def interaction(self, uid):
        return SimpleNamespace(user=SimpleNamespace(id=uid), data={}, message=SimpleNamespace(id=44),
                               response=SimpleNamespace(defer=AsyncMock()),
                               followup=SimpleNamespace(send=AsyncMock()), edit_original_response=AsyncMock())

    async def test_nested_dispatch_during_slow_lookup_edit_and_repeat(self):
        ns = self.draft_namespace()
        client = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        view = await self.make_draft(ns, self.draft_channel())
        self.addCleanup(view.stop)
        ns["captain_draft"] = view
        state = client._connection
        pcl_ui.card(await view.embed(), view, split=True)
        state.store_view(view, 44)
        loop = asyncio.get_running_loop()
        lookup, editing, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        worker = threading.Event()
        self.addCleanup(worker.set)
        threads = []

        def profiles(_):
            threads.append(threading.get_ident())
            loop.call_soon_threadsafe(lookup.set)
            worker.wait(3)
            return {}

        ns["approved_profile_urls"] = profiles
        ns["random"] = SimpleNamespace(choice=Mock(return_value=0))

        def dispatch(label, uid, edit=None):
            button = next(c for c in pcl_ui.walk(view.to_components()) if c.get("label") == label)
            return click(button, uid, edit)

        def click(button, uid, edit=None):
            i = self.interaction(uid)
            i.data = button
            i.edit_original_response.side_effect = edit
            state._view_store.dispatch_view(button["type"], button["custom_id"], i)
            return i

        async def edit(**payload):
            editing.set()
            await release.wait()
            state.store_view(payload["view"], 44)

        old = next(c for c in pcl_ui.walk(view.to_components()) if c.get("label") == "Start Draft")
        async with view.mutex:
            first = click(old, 0, edit)
            await asyncio.sleep(0)
            first.response.defer.assert_awaited_once()
            self.assertFalse(threads)
        await asyncio.wait_for(lookup.wait(), 1)
        self.assertNotEqual(threads[0], threading.get_ident())
        worker.set()
        await asyncio.wait_for(editing.wait(), 1)
        repeat = click(old, 0)
        await asyncio.sleep(0)
        repeat.response.defer.assert_awaited_once()
        release.set()
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        repeat.followup.send.assert_awaited_once()
        ns["random"].choice.assert_called_once()
        self.assertEqual(view.priority_captain, 0)
        changed = asyncio.Event()

        async def remember(**payload):
            state.store_view(payload["view"], 44)
            changed.set()

        priority = dispatch("First Pick", 0, remember)
        await asyncio.wait_for(changed.wait(), 1)
        priority.response.defer.assert_awaited_once()
        self.assertEqual(view.first_pick_captain, 0)

    async def test_failed_edit_restores_previous_controls_and_draft_state(self):
        ns = self.draft_namespace()
        view = await self.make_draft(ns, self.draft_channel())
        self.addCleanup(view.stop)
        ns.update(captain_draft=view, is_admin_member=lambda _: True)
        old = view.children
        failed = self.interaction(99)
        failed.edit_original_response.side_effect = OSError("offline")
        await old[0].callback(failed)
        self.assertEqual(view.children, old)
        self.assertTrue(all(c.view is view for c in old))
        self.assertEqual(view.captains, [0, 1])
        self.assertFalse(view.excused)
        self.assertTrue(failed.followup.send.await_args.kwargs["ephemeral"])
        await old[0].callback(self.interaction(99))
        self.assertEqual(view.captains, [2, 3])

    async def test_retry_after_failed_draw_does_not_reroll(self):
        ns = self.draft_namespace()
        view = await self.make_draft(ns, self.draft_channel())
        self.addCleanup(view.stop)
        ns.update(captain_draft=view, random=SimpleNamespace(choice=Mock(side_effect=[0, 1])))
        start = view.children[-1]
        first = self.interaction(0)
        first.edit_original_response.side_effect = OSError("offline")
        await start.callback(first)
        self.assertIsNone(view.priority_captain)
        await start.callback(self.interaction(1))
        self.assertEqual(view.priority_captain, 0)
        ns["random"].choice.assert_called_once()

    async def test_rapid_role_edits_do_not_confirm_a_changed_lineup(self):
        ns = self.draft_namespace()
        view = await self.make_draft(ns, self.draft_channel())
        self.addCleanup(view.stop)
        ns["captain_draft"] = view
        view.teams = [[0, 2, 3, 4, 5], [1, 6, 7, 8, 9]]
        view.started = True
        view.assignments = [dict(zip(ns["ROLES"], team)) for team in view.teams]
        view.refresh_controls()
        editor = ns["CaptainRoleView"](view, 0)
        self.addCleanup(editor.stop)
        first, second, confirm = [self.interaction(0) for _ in range(3)]
        first.data["values"] = ["2"]
        second.data["values"] = ["0"]
        async with view.mutex:
            tasks = [asyncio.create_task(control.callback(click)) for control, click in zip(
                [*editor.children[:2], view.children[1]], [first, second, confirm])]
            await asyncio.sleep(0)
            for click in (first, second, confirm):
                click.response.defer.assert_awaited_once()
        await asyncio.gather(*tasks)
        self.assertFalse(view.confirmed[0])
        self.assertEqual(view.assignments[0]["Top"], 2)
        self.assertEqual(view.assignments[0][ns["ROLES"][1]], 0)
        self.assertIn("Roles changed", confirm.followup.send.await_args.args[0])
        await view.children[1].callback(self.interaction(0))
        self.assertTrue(view.confirmed[0])

    async def test_both_captains_dispatch_from_same_panel_after_role_edit(self):
        ns = self.draft_namespace()
        view = await self.make_draft(ns, self.draft_channel())
        self.addCleanup(view.stop)
        ns.update(captain_draft=view, SimpleNamespace=SimpleNamespace, team_generation_lock=asyncio.Lock(),
                  generate_teams=AsyncMock())
        view.teams = [[0, 2, 3, 4, 5], [1, 6, 7, 8, 9]]
        view.started = True
        view.assignments = [dict(zip(ns["ROLES"], team)) for team in view.teams]
        view.refresh_controls()
        state = commands.Bot(command_prefix="!", intents=discord.Intents.none())._connection
        state.store_view(view, 44)
        original = [item.custom_id for item in view.children]
        editor = ns["CaptainRoleView"](view, 0)
        self.addCleanup(editor.stop)
        selects = [item.custom_id for item in editor.children]
        click = self.interaction(0)
        click.data["values"] = ["2"]
        await editor.children[0].callback(click)
        self.assertIn("Missing", (await view.embed()).fields[0].name)
        click.data["values"] = ["0"]
        await editor.children[1].callback(click)
        state.store_view(view, 44)
        clicks = [self.interaction(side) for side in range(2)]
        for index, i in zip((1, 3), clicks):
            state._view_store.dispatch_view(2, original[index], i)
        for _ in range(100):
            if view.completed:
                break
            await asyncio.sleep(.002)
        for i in clicks:
            i.response.defer.assert_awaited_once()
        ns["generate_teams"].assert_awaited_once()
        self.assertEqual(selects, [item.custom_id for item in editor.children])

    async def test_private_edit_failure_keeps_public_assignment_and_invalidates_menu(self):
        ns = self.draft_namespace()
        view = await self.make_draft(ns, self.draft_channel())
        self.addCleanup(view.stop)
        ns["captain_draft"] = view
        view.teams = [[0, 2, 3, 4, 5], [1, 6, 7, 8, 9]]
        view.started = True
        view.refresh_controls()
        private = ns["CaptainRoleView"](view, 0)
        click = self.interaction(0)
        click.data["values"] = ["2"]
        click.edit_original_response.side_effect = OSError("offline")
        await private.children[0].callback(click)
        self.assertTrue(private.is_finished())
        self.assertEqual(view.assignments[0], {"Top": 2})
        view.message.edit.assert_awaited_once()
        self.assertIn("Reopen", click.followup.send.await_args.args[0])

    async def test_final_confirmation_retry_after_match_setup_failure(self):
        ns = self.draft_namespace()
        view = await self.make_draft(ns, self.draft_channel())
        self.addCleanup(view.stop)
        ns.update(captain_draft=view, SimpleNamespace=SimpleNamespace, team_generation_lock=asyncio.Lock(),
                  generate_teams=AsyncMock(side_effect=[False, None]))
        view.teams = [[0, 2, 3, 4, 5], [1, 6, 7, 8, 9]]
        view.assignments = [dict(zip(ns["ROLES"], team)) for team in view.teams]
        view.started = True
        view.confirmed[0] = True
        view.refresh_controls()
        confirm = view.children[3]
        first = self.interaction(1)
        await confirm.callback(first)
        first.followup.send.assert_awaited_once()
        self.assertEqual(view.confirmed, [True, False])
        self.assertFalse(view.completed)
        await asyncio.gather(confirm.callback(self.interaction(1)), confirm.callback(self.interaction(1)))
        self.assertTrue(view.completed)
        self.assertEqual(ns["generate_teams"].await_count, 2)

    async def test_priority_outcomes_for_either_captain(self):
        namespace = self.draft_namespace()
        for winner, loser in ((0, 1), (1, 0)):
            for first_pick, side in itertools.product((True, False), (0, 1)):
                with self.subTest(winner=winner, first_pick=first_pick, side=side):
                    draw = Mock(return_value=winner)
                    namespace['random'] = SimpleNamespace(choice=draw)
                    view = await self.make_draft(namespace, self.draft_channel())
                    self.addCleanup(view.stop)
                    namespace['captain_draft'] = view
                    start = view.children[-1]
                    await start.callback(self.interaction(loser))
                    draw.assert_called_once_with([0, 1])
                    self.assertEqual(view.priority_captain, winner)
                    self.assertIn(f'Player {winner} must choose', (await view.embed()).description)
                    self.assertEqual([button.label for button in view.children], ['First Pick', 'Blue Side', 'Red Side'])

                    repeated = self.interaction(winner)
                    await start.callback(repeated)
                    repeated.followup.send.assert_awaited_once()
                    draw.assert_called_once()
                    obsolete = view.children[0]
                    wrong_captain = self.interaction(loser)
                    await obsolete.callback(wrong_captain)
                    wrong_captain.followup.send.assert_awaited_once()
                    self.assertIsNone(view.first_pick_captain)

                    if first_pick:
                        await obsolete.callback(self.interaction(winner))
                        self.assertFalse(view.started)
                        self.assertIn(f'Player {loser} must choose', (await view.embed()).description)
                        self.assertEqual([button.label for button in view.children], ['Blue Side', 'Red Side'])
                        stale = self.interaction(winner)
                        await obsolete.callback(stale)
                        stale.followup.send.assert_awaited_once()
                        chooser, opposing = loser, winner
                    else:
                        chooser, opposing = winner, loser

                    button = view.children[side if first_pick else side + 1]
                    wrong_captain = self.interaction(opposing)
                    await button.callback(wrong_captain)
                    wrong_captain.followup.send.assert_awaited_once()
                    self.assertFalse(view.started)
                    await button.callback(self.interaction(chooser))
                    self.assertTrue(view.started)
                    self.assertEqual(view.captains[side], chooser)
                    self.assertEqual(view.captains[1 - side], opposing)
                    self.assertEqual(view.first_pick_captain, opposing)
                    self.assertEqual(view.order, [1 - side, side, side, 1 - side, 1 - side, side, side, 1 - side])
                    labels = ["Blue", "Red"]
                    brief = " → ".join(labels[index] for index in view.order)
                    self.assertIn(f"**Pick order:** {brief}", (await view.embed()).description)
                    self.assertIn(f'Player {view.captains[0]}', (await view.embed()).fields[0].name)
                    duplicate = self.interaction(chooser)
                    await button.callback(duplicate)
                    duplicate.followup.send.assert_awaited_once()
                    self.assertEqual(view.order, [1 - side, side, side, 1 - side, 1 - side, side, side, 1 - side])

    async def test_replacement_is_used_in_draw_and_locks_after_start(self):
        namespace = self.draft_namespace()
        draw = Mock(return_value=2)
        namespace.update(random=SimpleNamespace(choice=draw),
                         is_admin_member=lambda user: user.id == 99)
        view = await self.make_draft(namespace, self.draft_channel())
        self.addCleanup(view.stop)
        namespace['captain_draft'] = view
        replacement = view.children[0]
        await replacement.callback(self.interaction(99))
        current_replacement = view.children[0]
        await view.children[-1].callback(self.interaction(99))
        draw.assert_called_once_with([2, 3])
        stale = self.interaction(99)
        await current_replacement.callback(stale)
        stale.followup.send.assert_awaited_once()
        self.assertEqual(view.captains, [2, 3])
        self.assertEqual(view.priority_captain, 2)
        blocked = self.interaction(99)
        await view.children[0].callback(blocked)
        blocked.followup.send.assert_awaited_once()

    async def test_ordering_respects_large_gaps_zero_and_tied_rating_groups(self):
        namespace = self.draft_namespace()
        shuffle = Mock(side_effect=lambda group: group.reverse())
        namespace['random'] = SimpleNamespace(shuffle=shuffle)
        order = namespace['captain_eligibility_order']
        examples = [
            ({4: 1500, 3: 1500, 2: 850, 1: 0}, [1, 2, 3, 4]),
            ({3: 1200, 1: 1000, 2: 1000}, [2, 1, 3]),
            ({4: 1200, 1: 1000, 2: 1000, 3: 1000}, [3, 2, 1, 4]),
            ({4: 1200, 2: 1000, 1: 900, 3: 1000}, [1, 3, 2, 4]),
            (dict.fromkeys(range(10), 1000), list(reversed(range(10)))),
        ]
        for ratings, expected in examples:
            with self.subTest(ratings=ratings):
                self.assertEqual(order(ratings), expected)
        self.assertEqual(shuffle.call_count, 5)

    async def test_rating_lookup_uses_stored_overall_and_only_synthetic_test_fixtures(self):
        namespace = self.draft_namespace()
        conn = Mock()
        conn.execute.return_value.fetchall.return_value = [(23, 0)]
        context = Mock()
        context.__enter__ = Mock(return_value=conn)
        context.__exit__ = Mock(return_value=False)
        namespace.update(connect=Mock(return_value=context), queue_test_mode=True)
        roster = {23: {'rating': 950, 'role_ratings': {'Top': 2000}},
                  900001: {'rating': 1200, 'test_player': True}, 24: {'rating': 1800}}
        self.assertEqual(namespace['stored_captain_ratings'](roster), {23: 0, 900001: 1200})
        conn.execute.assert_called_once_with('SELECT discord_id, rating FROM players WHERE discord_id = ANY(%s)',
                                             ([23, 24],))

    async def test_rating_pause_staff_retry_and_stale_controls(self):
        namespace = self.draft_namespace()
        stored = {uid: uid * 100 for uid in range(10)}
        del stored[1]
        stored.update({2: None, 3: -1, 4: False, 5: '500', 6: float('nan'), 7: 700.5, 8: 2**31})
        load = Mock(side_effect=lambda roster: dict(stored))
        namespace.update(captain_ratings=load, is_admin_member=lambda user: user.id == 99)
        view = await self.make_draft(namespace, self.draft_channel())
        self.addCleanup(view.stop)
        namespace['captain_draft'] = view
        self.assertEqual(view.captains, [])
        self.assertEqual(view.invalid_ratings, list(range(1, 9)))
        self.assertEqual([item.label for item in view.children], ['Recheck eligibility'])
        self.assertIn('<@8>', (await view.embed()).fields[0].value)
        retry = view.children[0]
        outsider = self.interaction(0)
        await retry.callback(outsider)
        outsider.followup.send.assert_awaited_once()
        load.assert_called_once()

        stored.update({uid: uid * 100 for uid in range(1, 8)})
        await retry.callback(self.interaction(99))
        self.assertEqual(view.invalid_ratings, [8])
        self.assertEqual(view.captains, [])
        duplicate = self.interaction(99)
        await retry.callback(duplicate)
        duplicate.followup.send.assert_awaited_once()
        self.assertEqual(load.call_count, 2)

        stored[8] = 25
        retry = view.children[0]
        first, second = self.interaction(99), self.interaction(99)
        await asyncio.gather(retry.callback(first), retry.callback(second))
        first.edit_original_response.assert_awaited_once()
        second.followup.send.assert_awaited_once()
        self.assertEqual(view.captains, [0, 8])
        self.assertEqual(view.teams, [[0], [8]])
        self.assertEqual(load.call_count, 3)
        self.assertEqual(namespace['player_queue'][8]['rating'], 25)

    async def test_draft_order_remains_fixed_through_excuses_and_rating_edits(self):
        namespace = self.draft_namespace()
        players = namespace['player_queue']
        for player in players.values():
            player['rating'] = 1000
        shuffle = Mock()

        def reverse_second_draft(group):
            if shuffle.call_count == 2:
                group.reverse()

        shuffle.side_effect = reverse_second_draft
        namespace.update(random=SimpleNamespace(shuffle=shuffle), is_admin_member=lambda user: user.id == 99)
        view = await self.make_draft(namespace, self.draft_channel())
        self.addCleanup(view.stop)
        namespace['captain_draft'] = view
        self.assertEqual(view.eligibility_order, list(range(10)))
        players[8]['rating'] = 1
        (await view.embed())
        view.refresh_controls()
        unauthorized = self.interaction(0)
        await view.children[0].callback(unauthorized)
        unauthorized.followup.send.assert_awaited_once()
        self.assertEqual(view.captains, [0, 1])

        excuse_first, start = view.children
        excuse_second = excuse_first
        first, second = self.interaction(99), self.interaction(99)
        await asyncio.gather(excuse_first.callback(first), excuse_second.callback(second))
        self.assertEqual(view.captains, [2, 3])
        self.assertEqual(first.edit_original_response.call_args.kwargs['view']._presentation['content'], '<@2> <@3>')
        second.followup.send.assert_awaited_once()
        stale_start = self.interaction(99)
        await start.callback(stale_start)
        stale_start.followup.send.assert_awaited_once()
        await view.children[0].callback(self.interaction(99))
        self.assertEqual(view.captains, [4, 5])
        self.assertEqual(view.excused, {0, 1, 2, 3})
        self.assertEqual(view.available_pairs()[0], (6, 7))
        self.assertEqual(view.roster[8]['rating'], 1000)
        self.assertEqual(view.eligibility_order, list(range(10)))
        shuffle.assert_called_once()

        second_view = await self.make_draft(namespace, self.draft_channel())
        self.addCleanup(second_view.stop)
        # The original bottom pair is 999 points apart after the edit.
        self.assertEqual(second_view.eligibility_order[:4], [8, 9, 7, 6])
        self.assertEqual(second_view.captains, [7, 6])
        self.assertEqual(shuffle.call_count, 2)

    async def test_start_requires_confirmed_roster_and_posts_only_one_paused_draft(self):
        namespace = self.draft_namespace()
        namespace['player_queue'][6]['rating'] = None
        channel = self.draft_channel()
        start = namespace['start_captain_draft']
        await start(channel, confirmed_ids=set(range(1, 11)))
        channel.send.assert_not_awaited()
        await asyncio.gather(*(start(channel, confirmed_ids=set(range(10))) for _ in range(2)))
        channel.send.assert_awaited_once()
        view = namespace['captain_draft']
        self.addCleanup(view.stop)
        self.assertEqual(view.captains, [])
        self.assertIn('Paused', channel.send.call_args.kwargs['view']._presentation['embed'].title)
        namespace['stop_queue_expire_task'].assert_called_once()

    async def test_transient_rating_lookup_failure_has_a_staff_recovery_path(self):
        namespace = self.draft_namespace()
        stored = namespace['captain_ratings'](namespace['player_queue'])
        namespace.update(captain_ratings=Mock(side_effect=[psycopg.OperationalError(), stored]),
                         is_admin_member=lambda user: user.id == 99)
        view = await self.make_draft(namespace, self.draft_channel())
        self.addCleanup(view.stop)
        namespace['captain_draft'] = view
        self.assertIn('lookup failed', (await view.embed()).description)
        await view.children[0].callback(self.interaction(99))
        self.assertEqual(view.captains, [0, 1])
        self.assertFalse(view.rating_lookup_failed)

    async def test_exhausted_replacements_leave_excused_players_draftable(self):
        namespace = self.draft_namespace()
        draw = Mock(return_value=8)
        namespace.update(random=SimpleNamespace(choice=draw), is_admin_member=lambda user: user.id == 99)
        view = await self.make_draft(namespace, self.draft_channel())
        self.addCleanup(view.stop)
        namespace['captain_draft'] = view
        for turn in range(4):
            await view.children[0].callback(self.interaction(99))
        self.assertEqual(view.captains, [8, 9])
        self.assertEqual(view.excused, set(range(8)))
        self.assertTrue(view.children[0].disabled)
        await view.children[-1].callback(self.interaction(99))
        draw.assert_called_once_with([8, 9])
        await view.children[1].callback(self.interaction(8))
        self.assertEqual({int(option.value) for option in view.children[0].options}, set(range(8)))

    async def test_paused_draft_cancels_on_timeout_and_rejects_changed_roster(self):
        namespace = self.draft_namespace()
        namespace['player_queue'][6]['rating'] = None
        namespace.update(is_admin_member=lambda user: user.id == 99,
                         clear_5v5_queue_state=AsyncMock(), delete_queue_message=AsyncMock(),
                         update_queue_message=AsyncMock(), ensure_queue_launcher=AsyncMock())
        view = await self.make_draft(namespace, self.draft_channel())
        self.addCleanup(view.stop)
        namespace['captain_draft'] = view
        retry = view.children[0]
        other = namespace['player_queue'].pop(0)
        changed = self.interaction(99)
        await retry.callback(changed)
        changed.followup.send.assert_awaited_once()
        namespace['player_queue'][0] = other
        view.message = SimpleNamespace(id=44, edit=AsyncMock())
        await view.on_timeout()
        self.assertIsNone(namespace['captain_draft'])
        namespace['clear_5v5_queue_state'].assert_awaited_once_with('Captains draft timed out.')
        self.assertIn('Draft timed out. Queue canceled.', str(view.message.edit.await_args.kwargs['view'].to_components()))
        expired = self.interaction(99)
        await retry.callback(expired)
        expired.followup.send.assert_awaited_once()

    async def test_staff_queue_clear_invalidates_paused_draft(self):
        namespace = self.draft_namespace()
        namespace['player_queue'][6]['rating'] = None
        namespace.update(is_admin_member=lambda user: user.id == 99, waitlist_queue={},
                         last_match_history_message_id=None, match_revision=0,
                         cancel_ready_check=Mock(), save_queue_snapshot=Mock(), riot=SimpleNamespace(enabled=lambda: False),
                         refund_active_betting=AsyncMock(return_value=0))
        view = await self.make_draft(namespace, self.draft_channel())
        self.addCleanup(view.stop)
        namespace['captain_draft'] = view
        retry = view.children[0]
        await namespace['clear_5v5_queue_state_unlocked']()
        self.assertEqual(namespace['player_queue'], {})
        self.assertIsNone(namespace['captain_draft'])
        self.assertTrue(view.is_finished())
        stale = self.interaction(99)
        await retry.callback(stale)
        stale.followup.send.assert_awaited_once()

    async def test_recover_published_draft_controls_and_confirm_once(self):
        import json
        import time
        from draft_recovery import restore

        ns = self.draft_namespace()
        tree = ast.parse(Path("bot.py").read_text(encoding="utf8"))
        funcs = [n for n in tree.body if getattr(n, "name", "") == "resume_captain_draft"]
        exec(compile(ast.Module(body=funcs, type_ignores=[]), "bot.py", "exec"), ns)
        channel = self.draft_channel()
        view = await self.make_draft(ns, channel)
        ns.update(captain_draft=view, queue_channel_id=channel.id, time=time,
                  generate_teams=AsyncMock(), team_generation_lock=asyncio.Lock(), SimpleNamespace=SimpleNamespace)
        ns["bot"].get_channel = lambda _: channel
        ns["bot"].user = SimpleNamespace(id=77)
        view.message.author = ns["bot"].user
        channel.fetch_message = AsyncMock(return_value=view.message)
        await view.checkpoint()

        async def restart(previous):
            saved = json.loads(json.dumps(previous.saved))
            previous.stop()
            ns["captain_draft"] = None
            self.assertTrue(await ns["resume_captain_draft"](saved))
            current = ns["captain_draft"]
            self.addCleanup(current.stop)
            self.assertEqual(current.saved, saved)
            self.assertEqual(current.teams, previous.teams)
            self.assertEqual(current.assignments, previous.assignments)
            self.assertEqual(current.confirmed, previous.confirmed)
            self.assertEqual(current.order, previous.order)
            self.assertEqual(current.turn, previous.turn)
            channel.fetch_message.assert_awaited_with(44)
            self.assertIs(current.message.edit.await_args.kwargs["view"], current)
            channel.send.assert_not_awaited()
            return current

        view = await restart(view)
        await view.children[-1].callback(self.interaction(view.captains[0]))
        winner = view.priority_captain
        view = await restart(view)
        self.assertEqual(view.priority_captain, winner)
        await view.children[0].callback(self.interaction(winner))
        other = next(uid for uid in view.captains if uid != winner)
        await view.children[0].callback(self.interaction(other))
        for turn in range(8):
            click = self.interaction(view.captains[view.order[turn]])
            click.data["values"] = [str(view.remaining_players()[0])]
            await view.children[0].callback(click)
            if turn == 3:
                # Old saved signup names are nicknames. Keep a successful lookup if another times out.
                async def cold_cache(uid):
                    if uid == 1:
                        await asyncio.Event().wait()
                    return SimpleNamespace(id=uid, name=f"account_{uid}", display_name="Server alias")

                ns["bot"].get_user = lambda uid: None
                channel.guild.fetch_member = AsyncMock(side_effect=cold_cache)
                view = await asyncio.wait_for(restart(view), timeout=5)
                self.assertEqual(view.draft_name(0), "account_0")
                self.assertEqual(view.draft_name(1), "Player 02")
                self.assertIn(r"account\_0", "\n".join(f.value for f in (await view.embed()).fields))
                self.assertEqual(channel.guild.fetch_member.await_count, 10)
                channel.guild.get_member.side_effect = lambda uid: SimpleNamespace(name=f"account_{uid}")
                self.assertEqual(view.draft_name(1), "account_1")
        for side in (0, 1):
            for index in range(5):
                private = ns["CaptainRoleView"](view, side)
                self.addCleanup(private.stop)
                click = self.interaction(view.captains[side])
                click.data["values"] = [str(view.teams[side][index])]
                await private.children[index].callback(click)
                if index == 2:
                    view = await restart(view)
        await view.children[1].callback(self.interaction(view.captains[0]))
        view = await restart(view)
        self.assertEqual(view.confirmed, [True, False])
        self.assertTrue(view.children[1].disabled)
        ns["generate_teams"].assert_not_awaited()
        for changes in (dict(panel=999), dict(roster=list(range(1, 11))), dict(expires=0),
                        dict(confirmed=[True, True]), dict(turn=7), dict(test=True),
                        dict(assignments=[view.assignments[1], view.assignments[0]])):
            self.assertFalse(restore(view, dict(view.saved, **changes), 123, False, ns["ROLES"]))
        # A missing post must leave the validated checkpoint attached and
        # block a new ready check until staff explicitly resume it.
        saved = json.loads(json.dumps(view.saved))
        view.stop()
        ns["captain_draft"] = None
        channel.fetch_message.side_effect = discord.NotFound(
            SimpleNamespace(status=404, reason="missing"), {"code": 10008, "message": "missing"})
        self.assertTrue(await ns["resume_captain_draft"](saved))
        view = ns["captain_draft"]
        self.addCleanup(view.stop)
        self.assertTrue(view.interrupted)
        self.assertFalse(await view.repair(False))
        channel.send.assert_not_awaited()
        channel.send.return_value = SimpleNamespace(id=45, author=ns["bot"].user, edit=AsyncMock())
        self.assertTrue(await view.repair(True))
        self.assertEqual(view.saved["message"], 45)
        self.assertEqual(view.confirmed, [True, False])
        self.assertEqual(sum(map(len, view.assignments)), 10)
        click = self.interaction(view.captains[1])
        click.message.id = 45
        await view.children[3].callback(click)
        ns["generate_teams"].assert_awaited_once()

    async def test_blue_snake_through_match_confirmation(self):
        await self.check_draft_through_match_confirmation(first_side=0)

    async def test_red_snake_with_staff_playing_both_captains(self):
        await self.check_draft_through_match_confirmation(first_side=1, test_mode=True, choose_first_pick=False)

    async def test_existing_draft_keeps_its_established_order(self):
        namespace = self.draft_namespace()
        view = await self.make_draft(namespace, self.draft_channel())
        self.addCleanup(view.stop)
        namespace['captain_draft'] = view
        blue, red = view.captains
        view.priority_captain = view.first_pick_captain = blue
        view.started = True
        established_order = [0, 1] * 4
        view.order = established_order
        view.teams[0].append(2)
        view.turn = 1
        view.refresh_controls()
        menu = view.children[0]
        pick = self.interaction(red)
        pick.data["values"] = ["3"]
        await menu.callback(pick)
        self.assertIs(view.order, established_order)
        self.assertEqual(view.order, [0, 1] * 4)
        self.assertEqual(view.teams[1], [red, 3])
        self.assertIn(f'<@{blue}>, your pick.', view.pick_prompt())

    async def test_timeout_cancels_pending_side_decision(self):
        namespace = self.draft_namespace()
        view = await self.make_draft(namespace, self.draft_channel())
        self.addCleanup(view.stop)
        winner, other = view.captains
        namespace.update(captain_draft=view, random=SimpleNamespace(choice=Mock(return_value=winner)),
                         clear_5v5_queue_state=AsyncMock(), delete_queue_message=AsyncMock(),
                         update_queue_message=AsyncMock(), ensure_queue_launcher=AsyncMock())
        view.message = SimpleNamespace(id=44, edit=AsyncMock())
        await view.children[-1].callback(self.interaction(winner))
        await view.children[0].callback(self.interaction(winner))
        side_button = view.children[0]
        await view.on_timeout()
        self.assertIsNone(namespace['captain_draft'])
        namespace['clear_5v5_queue_state'].assert_awaited_once_with('Captains draft timed out.')
        namespace['ensure_queue_launcher'].assert_awaited_once_with(repost=True)
        self.assertIn('Draft timed out. Queue canceled.', str(view.message.edit.await_args.kwargs['view'].to_components()))
        stale = self.interaction(other)
        await side_button.callback(stale)
        stale.followup.send.assert_awaited_once()
        self.assertFalse(view.started)

    async def check_draft_through_match_confirmation(self, first_side, test_mode=False, choose_first_pick=True):
        namespace = self.draft_namespace()
        channel = self.draft_channel()
        view = await self.make_draft(namespace, channel)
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
        if choose_first_pick:
            await view.children[0].callback(captain)
            side_choice = interaction(other)
            await view.children[1 - first_side].callback(side_choice)
            first_captain, second_captain = winner, other
        else:
            side_choice = captain
            await view.children[2 - first_side].callback(side_choice)
            first_captain, second_captain = other, winner
        blue, red = view.captains
        available = sorted(set(view.roster) - {blue, red})
        expected_sides = [first_side, 1 - first_side, 1 - first_side, first_side,
                          first_side, 1 - first_side, 1 - first_side, first_side]
        self.assertEqual(view.order, expected_sides)
        self.assertIn(f'<@{first_captain}>,', side_choice.edit_original_response.call_args.kwargs['view']._presentation['content'])
        self.assertIn('Pick 1/8', (await view.embed()).description)
        self.assertEqual((await view.embed()).fields[-1].name, 'Available Players (8 Remaining)')

        first_menu = view.children[0]
        for uid in (second_captain, available[0]):
            rejected = self.interaction(uid)
            await first_menu.callback(rejected)
            rejected.followup.send.assert_awaited_once_with(
                "It is the other captain's turn.", ephemeral=True)
        self.assertEqual(view.turn, 0)

        for turn, (side, player) in enumerate(zip(expected_sides, available)):
            uid = view.captains[side]
            menu = view.children[0]
            if turn == 1:
                duplicate = interaction(uid)
                self.assertNotIn(str(available[0]), {option.value for option in menu.options})
                field = (await view.embed()).fields[-1]
                self.assertEqual(field.name, 'Available Players (7 Remaining)')
                self.assertNotIn(f'Player {available[0]} —', field.value)
                duplicate.data["values"] = [str(available[0])]
                await menu.callback(duplicate)
                duplicate.followup.send.assert_awaited_once_with(
                    'That player has already been picked.', ephemeral=True)
                repeated_start = interaction(winner)
                await begin.callback(repeated_start)
                repeated_start.followup.send.assert_awaited_once()
                self.assertEqual(view.turn, 1)
                self.assertIn(available[0], view.teams[first_side])
            picker = interaction(uid)
            picker.data["values"] = [str(player)]
            if turn == 1:
                replay = interaction(uid)
                await asyncio.gather(menu.callback(picker), menu.callback(replay))
                replay.followup.send.assert_awaited_once_with(
                    'This pick menu is outdated. Use the current draft menu.', ephemeral=True)
                self.assertIsNot(view.children[0], menu)
            else:
                await menu.callback(picker)
            self.assertEqual(view.turn, turn + 1)
            self.assertEqual(view.teams[side][-1], player)
            self.assertTrue(all(len(team) <= 5 for team in view.teams))
            message = picker.edit_original_response.call_args.kwargs['view']._presentation['content']
            if turn < 7:
                next_side = expected_sides[turn + 1]
                self.assertIn(f'<@{view.captains[next_side]}>,', message)
                self.assertIn('you pick again' if next_side == side else 'your pick', message)
                self.assertIn(f'{("Blue", "Red")[next_side]} Team | Pick {turn + 2}/8.', message)
                self.assertIsInstance(view.children[0], discord.ui.Select)
            else:
                self.assertIn('Teams drafted.', message)

        stale = interaction(blue)
        await first_menu.callback(stale)
        stale.followup.send.assert_awaited_once_with(
            'This pick menu is outdated. Use the current draft menu.', ephemeral=True)
        self.assertEqual(view.teams[first_side], [first_captain, *(available[i] for i in (0, 3, 4, 7))])
        self.assertEqual(view.teams[1 - first_side], [second_captain, *(available[i] for i in (1, 2, 5, 6))])
        for side, uid in enumerate((blue, red)):
            role_interaction = interaction(uid)
            await view.children[2 * side].callback(role_interaction)
            role_view = role_interaction.followup.send.call_args.kwargs['view']
            self.addCleanup(role_view.stop)
            for index, player in enumerate(view.teams[side]):
                control = role_view.children[index]
                selection = interaction(uid)
                selection.data["values"] = [str(player)]
                await control.callback(selection)
        await view.children[1].callback(interaction(blue))
        generate.assert_not_awaited()
        await view.children[3].callback(interaction(red))
        self.assertTrue(view.completed)
        generate.assert_awaited_once_with(
            SimpleNamespace(send=channel.send, channel=channel, guild=channel.guild), drafted=view)
