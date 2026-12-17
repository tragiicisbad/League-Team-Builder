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


class Guarantees(unittest.TestCase):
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
        self.assertEqual(len(d.children),6)
        spectator = base.interaction(88)
        await d.children[4].callback(spectator)
        self.assertIn("Sky",spectator.followup.send.await_args.args[0])
        self.assertTrue(spectator.followup.send.await_args.kwargs["ephemeral"])
        await d.children[-1].callback(spectator)
        self.assertNotIn("view",spectator.followup.send.await_args.kwargs)
        for uid in [4,7,2,8,3]:
            actor = d.captains[d.order[d.turn]]
            i = base.interaction(actor)
            await d.children[-1].callback(i)
            picker = i.followup.send.await_args.kwargs["view"]
            i.data = {"values":[str(uid)]}
            await picker.children[0].callback(i)
            confirm = i.edit_original_response.await_args.kwargs["view"]
            self.assertIn(uid,d.remaining_players())
            await confirm.children[0].callback(i)
            self.assertNotIn(uid,d.remaining_players())
            saved = draft_recovery.checkpoint(d,123,False)
            clone = ns["CaptainDraftView"](d.channel)
            self.assertTrue(draft_recovery.restore(clone,saved,123,False,ROLES))
            self.assertEqual(clone.teams,d.teams)
            clone.stop()
            old = d.revision
            await confirm.children[0].callback(i)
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
