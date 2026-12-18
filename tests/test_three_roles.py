"""Role guarantees, queue priority and actual Discord draft callbacks."""
import random
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, AsyncMock

import captain_auction
import database
import draft_recovery
import role_prompts
import test_captains
import three_roles as rules
from pcl_ratings import ROLES


ORDER = [0, 1, 1, 0, 0, 1, 1, 0]


def sample(flex=False, rotate=0):
    names = "Ash Vale Reed Nova Kit Sky Jay Echo Finn Rue".split()
    choices = ["013", "301", "103", "310", "304", "014" if flex else "013", "103", "230", "430", "201"]
    return {i: dict(discord_id=i, name=names[i], rating=1800, role_ratings=dict.fromkeys(ROLES, 1800),
                    **dict(zip(rules.KEYS, [ROLES[(int(j)+rotate) % 5] for j in s])))
            for i, s in enumerate(choices)}


class FillPreview(unittest.TestCase):
    def test_each_lane_is_binding_and_paid(self):
        for rotation in range(5):
            players = sample(rotate=rotation)
            players[4]["third_role"] = ROLES[(1 + rotation) % 5]
            lane = ROLES[(4 + rotation) % 5]
            self.assertEqual(rules.fill_offer(players, {}, 4), (lane, True))
            self.assertNotIn("emergency_fill", players[4])
            players[4].update(emergency_fill=True, emergency_role=lane)
            self.assertEqual(rules.allowed(players[4]), (lane,))
            self.assertEqual(rules.fill_offer(players, {}, 4), None)
            plan = rules.balance(list(players.values()))
            filled = next(p for p in plan[0] + plan[1] if p["discord_id"] == 4)
            self.assertEqual(filled["assigned_role"], lane)
            self.assertEqual(rules.bonus(filled), 20)

    def test_two_volunteers(self):
        players = sample()
        players[4]["third_role"] = players[8]["primary_role"] = "Jungle"
        self.assertEqual(rules.fill_offer(players, {}, 4), ("Support", False))
        players[4].update(emergency_fill=True, emergency_role="Support")
        self.assertEqual(rules.fill_offer(players, {}, 8), ("Support", True))

    def test_waitlist_and_rating_limits(self):
        players = sample()
        players[4]["third_role"] = "Jungle"
        players[1]["role_ratings"] = dict.fromkeys(ROLES, 3000)
        self.assertIsNone(rules.fill_offer(players, {}, 4))
        self.assertEqual(rules.fill_offer(players, {10: dict(players[0], discord_id=10)}, 4),
                         ("Support", True))
        self.assertIsNone(rules.fill_offer(sample(), {}, 4))


def adc_replay():
    # Blue's captain can Fill, but only Red's captain and two draftable players list ADC.
    names = "Blue Red TestFill2 TestADC TestMid TestFill1 TestJungle TestTop TestSupport TestFill3".split()
    choices = "025 234 012 340 230 501 140 021 410 240".split()
    roster = sample()
    for uid, roles in enumerate(choices):
        roster[uid].update(zip(rules.KEYS, [(*ROLES, "Fill")[int(c)] for c in roles]))
        roster[uid]["name"] = names[uid]
    return roster


class Guarantees(unittest.TestCase):
    def test_fill_counts_once_in_all_positions(self):
        from itertools import permutations
        roster = adc_replay()
        for choices in permutations((*ROLES, "Fill"), 3):
            roster[5].update(zip(rules.KEYS, choices))
            for emergency in (False, True):
                roster[5]["emergency_fill"] = emergency
                before, moves = rules.draft_options(roster, [[0,2],[1]], ORDER)
                self.assertEqual(moves[5], [(1,1,5)])
                after, _ = rules.draft_options(roster, [[0,2],[1,5]], ORDER)
                for lane in ROLES:
                    self.assertEqual(before[lane].count(5), int(emergency or "Fill" in choices or lane in choices))
                    self.assertEqual([u for u in before[lane] if u != 5], after[lane])

    def test_fill_can_cover_one_gap_but_not_two(self):
        for rotation in range(5):
            for flip in (0, 1):
                for volunteer in (False, True):
                    roster = adc_replay()
                    if volunteer:
                        roster[0].update(third_role="Support", emergency_fill=True)
                    for player in roster.values():
                        for key in rules.KEYS:
                            if player[key] in ROLES:
                                player[key] = ROLES[(ROLES.index(player[key]) + rotation) % 5]
                    order = [x ^ flip for x in ORDER]
                    teams = [[0,2],[1,5]][::(-1 if flip else 1)]
                    lanes, moves = rules.draft_options(roster, teams, order)
                    self.assertEqual(lanes[ROLES[(3+rotation)%5]], [3,4])
                    self.assertEqual(moves[3], [(2, 1-flip, 3)])
                    self.assertEqual(moves[4], [(2, 1-flip, 4)])
        roster = adc_replay()
        for uid in (2,6,7,9):
            roster[uid].update(primary_role="Top", secondary_role="Jungle", third_role="Mid")
        # Only the captain can cover Support for Blue. Red cannot also take the last ADC.
        roster[3]["secondary_role"] = "Jungle"
        teams = [[0,2,6,7],[1,5,8]]
        lanes, moves = rules.draft_options(roster, teams, ORDER)
        self.assertEqual(lanes["ADC"], [3,4])
        self.assertIn((7,0,4), moves[3])
        self.assertIn((7,0,3), moves[4])
        import draft_roles
        chart = draft_roles.rows(NS(teams=teams, order=ORDER, roster=roster))
        self.assertIn(("ADC", [3,4], True), list(chart))

    def test_mmr_and_explicit_fill(self):
        p = sample()[0]
        p["role_ratings"].update(Top=3200, Jungle=3000, ADC=50)
        self.assertEqual(database.calculate_overall_from_selected_roles(p), 2805)
        self.assertNotIn("Mid", rules.allowed(p))
        p.update(third_role="Fill", avoided_role="Mid")
        self.assertEqual(set(rules.allowed(p)), set(ROLES))
        self.assertEqual(database.calculate_overall_from_selected_roles(p), 2997)
        p.update(third_role="Top")
        self.assertFalse(rules.registered(p))

    def test_elo_registration_and_review(self):
        import rating_review
        import season_management
        p = sample()[0]
        p["role_ratings"].update(Top=2600, Jungle=2000, ADC=1500)
        self.assertEqual(database.calculate_overall_from_selected_roles(p), 2250)
        self.assertEqual(rating_review.overall(p, p["role_ratings"]), 2250)
        scores = [0] + [p["role_ratings"][k] for k in ROLES]
        self.assertEqual(season_management.project(scores, "Top", "Jungle", "standard", None, "ADC")[0], 2250)
        p.update(primary_role="Jungle", secondary_role="Top")
        self.assertEqual(database.calculate_overall_from_selected_roles(p), 2190)
        p.update(third_role=None)
        self.assertEqual(database.calculate_overall_from_selected_roles(p), 2300)

    def test_cap_and_fallback(self):
        players = list(sample().values())
        for gap in [400, 401, 500, 501, 2400]:
            players[4]["role_ratings"]["Support"] = 1800 + gap
            plan = rules.balance(players)
            self.assertEqual(bool(plan), gap <= 500)
            if plan:
                self.assertEqual(plan[0][0]["lane_cap"], 400 if gap <= 400 else 500)
            self.assertEqual(bool(rules.earliest(dict(enumerate(players)))), gap <= 500)

    def test_earliest_and_skipped_priority(self):
        p = sample()
        p[4]["role_ratings"] = dict.fromkeys(ROLES, 3000)
        self.assertFalse(rules.earliest(p))
        p[10] = dict(p[8], discord_id=10)
        p[11] = dict(p[8], discord_id=11)
        self.assertEqual(rules.earliest(p), (0,1,2,3,5,6,7,8,9,10))
        self.assertEqual([u for u in p if u not in rules.earliest(p)], [4,11])
        self.assertEqual(rules.earliest(p, True), tuple(range(10)))

    def test_volunteer_only_when_used(self):
        p = sample()
        p[4].update(third_role="Jungle")
        self.assertFalse(rules.earliest(p))
        p[4]["emergency_fill"] = True
        self.assertTrue(rules.earliest(p))
        db = Mock()
        for role, series, expected in [("Support",False,28), ("ADC",False,8), ("Support",True,4)]:
            captain_auction.settle(db, 1, 2, [dict(p[4], assigned_role=role, series_id=series)], {4})
            self.assertEqual(db.execute.call_args.args[1][3], expected)
            self.assertIn("ON CONFLICT DO NOTHING", db.execute.call_args.args[0])

    def test_three_then_two_all_five_roles(self):
        for r in range(5):
            p = sample(True, r)
            teams = [[0], [1]]
            for uid in (4, 7, 2, 8):
                lanes, moves = rules.draft_options(p, teams, ORDER)
                if uid == 4:
                    self.assertEqual(len(lanes[ROLES[(4+r)%5]]), 3)
                    self.assertEqual(len(moves[4]), 1)
                if uid == 7:
                    self.assertEqual(len(moves[8]), 1)
                    self.assertEqual(moves[7][1], (3, 0, 9))
                if uid == 8:
                    self.assertEqual(moves[8], [(4,0,8),(5,1,5)])
                for _, t, u in moves[uid]:
                    teams[t].append(u)
                self.assertTrue(rules.possible(p,teams))

    def test_randomized_eligibility_and_lanes(self):
        rng = random.Random(100)
        for n in range(150):
            p = sample()
            for player in p.values():
                player.update(zip(rules.KEYS, rng.sample(ROLES,3)))
                player["role_ratings"] = {r:rng.randrange(1200,2200) for r in ROLES}
            outcome = rules.balance(list(p.values()))
            self.assertEqual(bool(outcome), bool(rules.earliest(p)))
            self.assertEqual(bool(rules.earliest(p,True)), rules.possible(p))
            if not outcome:
                continue
            self.assertEqual(len({x["discord_id"] for x in outcome[0]+outcome[1]}), 10)
            for r, a, b in zip(ROLES, *outcome[:2]):
                for player in (a,b):
                    self.assertIn(r, rules.preferences(player))
                    self.assertEqual(player["assigned_role"], r)
                self.assertLessEqual(abs(a["role_ratings"][r]-b["role_ratings"][r]),a["lane_cap"])


class Controls(unittest.IsolatedAsyncioTestCase):
    async def test_fill_countdown_and_adc_replay(self):
        import draft_roles
        base = test_captains.CaptainsTests()
        ns = base.draft_namespace()
        ns["player_queue"].update(adc_replay())
        d = ns["CaptainDraftView"](base.draft_channel())
        self.addCleanup(d.stop)
        ns["captain_draft"] = d
        d.message = NS(id=44, edit=AsyncMock())
        d.eligibility_order = list(d.roster)
        d.captains, d.teams = [0,1], [[0,2],[1]]
        d.started, d.order, d.turn, d.priority_captain, d.first_pick_captain = True, ORDER, 1, 0, 0
        d.refresh_controls()
        before = {r: len(ids) for r,ids,_ in draft_roles.rows(d)}
        self.assertEqual(before["ADC"], 3)
        for uid in [5,3]:
            click = base.interaction(1)
            await d.children[-1].callback(click)
            picker = click.followup.send.await_args.kwargs["view"]
            click.data = {"values":[str(uid)]}
            await picker.children[0].callback(click)
            confirm = click.edit_original_response.await_args.kwargs["view"]
            self.assertEqual(confirm.children[1].label, "Confirm")
            await confirm.children[1].callback(click)
            if uid == 5:
                after = {r: len(ids) for r,ids,_ in draft_roles.rows(d)}
                self.assertEqual(after, {r:n-1 for r,n in before.items()})
                self.assertNotIn("**ADC**", draft_roles.chart(d))
        self.assertEqual(d.teams, [[0,2],[1,5,3]])
        self.assertEqual(d.turn, 3)
        self.assertEqual(draft_roles.info(d)[0]["ADC"], [4])
        self.assertTrue(rules.possible(d.roster, [[0,2,6,7,8],[1,5,3,4,9]]))
        saved = draft_recovery.checkpoint(d,123,False)
        clone = ns["CaptainDraftView"](d.channel)
        self.addCleanup(clone.stop)
        self.assertTrue(draft_recovery.restore(clone,saved,123,False,ROLES))
        self.assertEqual(clone.teams, d.teams)
        self.assertEqual(clone.turn, d.turn)

    async def test_live_lock_only_when_every_completion_agrees(self):
        import draft_roles
        base = test_captains.CaptainsTests()
        ns = base.draft_namespace()
        ns["player_queue"].update(adc_replay())
        d = ns["CaptainDraftView"](base.draft_channel())
        self.addCleanup(d.stop)
        d.captains, d.teams = [0,1], [[0,2,6,7],[1,5,3]]
        d.started, d.order, d.turn, d.priority_captain, d.first_pick_captain = True, ORDER, 5, 0, 0
        d.eligibility_order = list(d.roster)
        d.message = NS(id=44, edit=AsyncMock())
        self.assertIsNone(draft_roles.locked_lane(d,0,0))
        self.assertNotIn("Locked", d.draft_player_line(0,{},side=0))
        d.teams[1].append(4)
        d.turn = 6
        self.assertEqual(draft_roles.locked_lane(d,0,0), "ADC")
        self.assertNotIn("**Top**", draft_roles.chart(d))
        for compact in (True,False):
            row = d.draft_player_line(0,{},side=0,compact=compact)
            self.assertIn("Locked " + ns["role_display_name"]("ADC"), row)
        self.assertEqual(d.assignments, [{},{}])
        saved = draft_recovery.checkpoint(d,123,False)
        clone = ns["CaptainDraftView"](d.channel)
        self.addCleanup(clone.stop)
        self.assertTrue(draft_recovery.restore(clone,saved,123,False,ROLES))
        self.assertEqual(draft_roles.locked_lane(clone,0,0), "ADC")
        d.teams[1].pop()
        d.turn = 5
        self.assertNotIn("Locked", d.draft_player_line(0,{},side=0))

    def test_next_team_depends_on_automatic_picks(self):
        import draft_roles
        d = NS(order=ORDER, teams=[[0], [1]])
        moves = {2: [(0,0,2)], 3: [(0,0,3),(1,1,4),(2,1,5)]}
        with unittest.mock.patch.object(draft_roles, "info", return_value=(None, moves)):
            self.assertIsNone(draft_roles.next_team(d))
            del moves[2]
            self.assertEqual(draft_roles.next_team(d), "Blue")

    async def test_real_picker_confirmation_recovery_and_double_click(self):
        base = test_captains.CaptainsTests()
        ns = base.draft_namespace()
        ns["player_queue"].update(sample(True))
        ns["captain_ratings"] = lambda roster: {u: 1800+u for u in roster}
        d = await base.make_draft(ns,base.draft_channel())
        self.addCleanup(d.stop)
        ns["captain_draft"] = d
        d.started, d.order, d.priority_captain, d.first_pick_captain = True, ORDER, 0, 0
        d.refresh_controls()
        self.assertEqual([c.label for c in d.children], ["Draft a player"])
        panel = await d.embed()
        self.assertNotIn("Tap a role", str(panel.to_dict()))
        self.assertIn("picks for Blue", panel.description)
        self.assertIn("Red next", panel.description)
        spectator = base.interaction(88)
        await d.children[0].callback(spectator)
        self.assertTrue(spectator.followup.send.await_args.kwargs["ephemeral"])
        self.assertNotIn("view",spectator.followup.send.await_args.kwargs)
        for uid in [4,7,2,8,3]:
            actor = d.captains[d.order[d.turn]]
            i = base.interaction(actor)
            await d.children[-1].callback(i)
            picker = i.followup.send.await_args.kwargs["view"]
            self.assertTrue(picker.children[1].disabled)
            self.assertEqual(picker.children[1].label, "Confirm")
            if uid == 4:
                before = (d.turn, d.revision, [team[:] for team in d.teams])
                await picker.children[1].callback(i)
                i.data = {"values":["2"]}
                await picker.children[0].callback(i)
                picker = i.edit_original_response.await_args.kwargs["view"]
                self.assertFalse(picker.children[1].disabled)
            i.data = {"values":[str(uid)]}
            await picker.children[0].callback(i)
            confirm = i.edit_original_response.await_args.kwargs["view"]
            self.assertFalse(confirm.children[1].disabled)
            self.assertEqual([o.value for o in confirm.children[0].options if o.default], [str(uid)])
            if uid == 4:
                await picker.children[1].callback(i)
                self.assertEqual((d.turn, d.revision, d.teams), before)
            self.assertIn(uid,d.remaining_players())
            await confirm.children[1].callback(i)
            self.assertNotIn(uid,d.remaining_players())
            saved = draft_recovery.checkpoint(d,123,False)
            clone = ns["CaptainDraftView"](d.channel)
            self.assertTrue(draft_recovery.restore(clone,saved,123,False,ROLES))
            self.assertEqual(clone.teams,d.teams)
            clone.stop()
            old = d.revision
            await confirm.children[1].callback(i)
            self.assertEqual(d.revision,old)
            self.assertLessEqual(len(await d.embed()),6000)
        self.assertEqual(d.turn,8)
        self.assertFalse(d.can_assign(0,"Mid",4))
        self.assertTrue(d.can_assign(0,"Mid",9))

        self.assertEqual(d.assignments[0]["Mid"],9)
        self.assertEqual(d.assignments[1]["Mid"],7)
        view = ns["CaptainRoleView"](d,0)
        self.addCleanup(view.stop)
        self.assertNotIn("Mid",[menu.lane for menu in view.children])
        self.assertIn("Locked", view.embed().description)

    async def test_paired_support_is_automatically_locked(self):
        base = test_captains.CaptainsTests()
        ns = base.draft_namespace()
        ns["player_queue"].update(sample())
        d = ns["CaptainDraftView"](base.draft_channel())
        self.addCleanup(d.stop)
        d.captains = [0,1]
        d.teams = [[0,4,9,2,3],[1,8,7,5,6]]
        d.started, d.order, d.turn = True, ORDER, 8
        d.refresh_controls()
        for side, support in enumerate((4,8)):
            self.assertEqual(d.assignments[side]["Support"], support)
            self.assertFalse(d.confirmed[side])
            v = ns["CaptainRoleView"](d,side)
            self.addCleanup(v.stop)
            self.assertNotIn("Support", [c.lane for c in v.children])
            self.assertTrue(all(str(support) not in {o.value for o in c.options} for c in v.children))

    async def test_chart_attachment_and_fallback(self):
        import pcl_ui
        base = test_captains.CaptainsTests()
        ns = base.draft_namespace()
        ns["player_queue"].update(sample())
        d = ns["CaptainDraftView"](base.draft_channel())
        self.addCleanup(d.stop)
        d.captains = [0,1]
        d.teams = [[0],[1]]
        d.started, d.order, d.priority_captain = True, ORDER, 0
        d.refresh_controls()
        for enabled in [True,False]:
            d.channel.permissions_for.return_value.attach_files = enabled
            payload = pcl_ui.card(await d.embed(), d, split=True, edit=True)
            wire = str(payload["view"].to_components())
            self.assertEqual("attachment://roles.png" in wire, enabled)
            self.assertEqual(bool(payload["attachments"]), enabled)
            self.assertIn("Support 2", wire)
            if enabled:
                self.assertTrue(payload["attachments"][0].fp.read().startswith(b"\x89PNG"))

    async def test_private_join_choice(self):
        a = NS(queue_message_id=2, active_queue_type="open",queue_channel_id=5,
               bot=NS(is_ready=lambda:True),queue_snapshot_restored=True,
               role_option=lambda r:role_prompts.discord.SelectOption(label=r),
               save_signup_preferences=AsyncMock(return_value=(False,1800,True)),
               player_queue={},waitlist_queue={},get_player=Mock(return_value=sample()[0]),
               prepare_queue_player=Mock(return_value=sample()[0]),place_queue_player=Mock(),
               touch_queue_activity=Mock(),update_queue_message=AsyncMock(return_value=True))
        v = role_prompts.ThirdRole(a,0,dict(sample()[0],third_role=None))
        self.addCleanup(v.stop)
        self.assertEqual(len(v.menus),3)
        self.assertTrue(v.save.disabled)
        i = NS(channel_id=5,user=NS(id=0),data={"values":["Jungle"]},
               response=NS(defer=AsyncMock(),edit_message=AsyncMock(),send_message=AsyncMock()),
               edit_original_response=AsyncMock(),followup=NS(send=AsyncMock()))
        await v.menus[0].callback(i)
        self.assertEqual(v.values,["Jungle","Top",None])
        i.data["values"]=["Fill"]
        await v.menus[2].callback(i)
        a.save_signup_preferences.assert_not_awaited()
        self.assertFalse(v.save.disabled)
        a.queue_message_id = 3
        await v.save.callback(i)
        a.save_signup_preferences.assert_not_awaited()
        a.queue_message_id = 2
        await v.save.callback(i)
        await v.save.callback(i)
        a.save_signup_preferences.assert_awaited_once()
        self.assertEqual(a.save_signup_preferences.await_args.args[1:], ("Jungle","Top","Fill"))
        a.place_queue_player.assert_called_once()
