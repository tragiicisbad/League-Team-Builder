"""Exercise the live controls, JSON checkpoints and the settlement boundary offline."""
from copy import deepcopy
import json
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

import database
import draft_record as evidence
import draft_recovery
import draft_roles
from pcl_ratings import ROLES
import test_captains
import test_two_game_lifecycle


def example(start=101, red_first=False):
    """Two decision batches reserve picks out of slot order."""
    members = list(range(start, start + 10))
    roster = {u: dict(discord_id=u, name=f"Private{u}", primary_role="Top",
                      secondary_role="Mid", third_role="Fill", rating=1500,
                      role_ratings=dict.fromkeys(ROLES, 1500))
              for u in members}
    a, b = (1, 0) if red_first else (0, 1)
    caps = [members[0], members[5]]
    d = NS(roster=roster, captains=caps, priority_captain=caps[b], first_pick_captain=caps[a],
           rank_labels={members[0]: "Master 100 LP"}, auction=None, fallback_pair=False,
           pick_history=[], teams=[members[:5], members[5:]])
    d.draft_context = evidence.at_start(d, True)
    seq = [a,b,b,a,a,b,b,a]
    order = [d.teams[t][seq[:i+1].count(t)] for i, t in enumerate(seq)]
    for batch in ((0,3), (1,), (2,), (4,), (5,), (6,7)):
        evidence.note_pick(d, [(n, seq[n], order[n]) for n in batch], "web")
    teams = [[dict(roster[u], assigned_role=r, draft_captain=u in caps)
              for u,r in zip(team, ROLES)] for team in d.teams]
    evidence.attach(d, *teams)
    return d, teams


class ResultRecord(unittest.TestCase):
    def test_first_pick_can_be_red_and_reservations_are_not_clicks(self):
        for red in (False, True):
            d, (blue, other) = example(red_first=red)
            players = json.loads(json.dumps(blue+other))
            doc = evidence.for_result(players, 72, 777)
            self.assertTrue(evidence.valid_picks(doc))
            self.assertEqual(doc["priority_captain"], d.priority_captain)
            self.assertEqual(doc["first_pick_side"], "red" if red else "blue")
            self.assertEqual([x["slot"] for x in doc["picks"]], [1,4,2,3,5,6,7,8])
            self.assertEqual([x["decision"] for x in doc["picks"]], [1,1,2,3,4,5,6,6])
            self.assertEqual([x["slot"] for x in doc["picks"] if x["automatic"]], [4,8])
            self.assertNotIn("Private", json.dumps(doc))
            self.assertEqual(doc["roster"][0]["solo_rank"], "Master 100 LP")
            self.assertIsNone(doc["roster"][1]["solo_rank"])
            self.assertEqual(doc["roster"][1]["eligible"], ROLES)
            self.assertFalse(doc["lineup_changed"])
            self.assertNotIn(evidence.KEY, d.roster[d.captains[0]])
            self.assertNotIn("lineup_changed", players[0][evidence.KEY])

    def test_eligibility_bid_and_manual_actor_are_immutable(self):
        d, _ = example()
        d.auction = {"bids": [(106, 30)]}
        d.eligibility_order = list(d.roster)
        d.participation = [[101, 106], [101, 106]]
        d.excused = {108}
        record = evidence.at_start(d, True)
        d.eligibility_order.reverse()
        d.participation[0].clear()
        self.assertEqual(record["winning_bidder"], 106)
        self.assertEqual(record["excused"], [108])
        self.assertEqual(record["eligibility_order"][0], 101)
        self.assertEqual(record["participation"][0], [101, 106])
        self.assertEqual(d.pick_history[0]["picked_by"], 101)
        self.assertIsNone(d.pick_history[1]["picked_by"])

    def test_invalid_checkpoint_metadata_cannot_replace_live_choices(self):
        d, (blue, red) = example()
        d.started, d.order = True, [0, 1, 1, 0, 0, 1, 1, 0]
        data = dict(pick_history=deepcopy(d.pick_history), draft_context=deepcopy(d.draft_context))
        data["pick_history"][0].pop("automatic")
        evidence.resume(d, data)
        self.assertIsNone(d.pick_history)
        self.assertIsNotNone(d.draft_context)
        data["draft_context"]["first_pick_captain"] = d.captains[1]
        evidence.resume(d, data)
        self.assertIsNone(d.draft_context)
        evidence.attach(d, blue, red)
        record = evidence.for_result(blue + red, 22, 91)
        self.assertEqual(record["first_pick_captain"], d.captains[0])
        self.assertIsNone(record["picks"])
        self.assertIsNone(record["roster"])

    def test_swaps_preserve_the_confirmed_assignments(self):
        d, (blue, red) = example()
        blue[0], red[0] = red[0], blue[0]
        blue[0]["role_ratings"]["Top"] = 42
        doc = evidence.for_result(blue + red, 70, 90)
        self.assertTrue(doc["lineup_changed"])
        self.assertEqual(doc["roster"][0]["side"], "blue")
        self.assertEqual(doc["roster"][5]["role_ratings"]["Top"], 1500)
        self.assertEqual(doc["captains"], [101, 106])
        self.assertTrue(evidence.valid_picks(doc))
        blue[0], red[0] = red[0], blue[0]
        blue[1]["assigned_role"], blue[2]["assigned_role"] = "Mid", "Jungle"
        self.assertTrue(evidence.for_result(blue + red, 70, 90)["lineup_changed"])

    def test_open_old_test_and_rematch_do_not_create_a_pick_order(self):
        d, (blue, red) = example()
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = (5,)
        database.save_match("blue", [""]*5, [""]*5, 50, 50, 30, assignments=blue+red,
                            transaction=conn, mode="open")
        self.assertIsNone(conn.execute.call_args.args[1][-3])
        players = blue + red
        self.assertIsNone(evidence.for_result([dict(p, test_player=True) for p in players], 1, None))
        newer = evidence.for_result([dict(p, series_id="again") for p in players], 72, 777)
        self.assertEqual(newer["kind"], "rematch")
        self.assertNotIn("picks", newer)
        del blue[0][evidence.KEY]
        self.assertIsNone(evidence.for_result(players, 1, None))

    def test_inconsistent_assignments_never_count_as_observed_choices(self):
        d, (blue, red) = example()
        for key, value in (("player", 101), ("automatic", True), ("slot", 2),
                           ("decision", 3), ("side", "red"), ("picked_by", 106)):
            players = deepcopy(blue+red)
            players[0][evidence.KEY]["picks"][0][key] = value
            self.assertIsNone(evidence.for_result(players, 1, 77)["picks"])
        blue[1]["discord_id"] = 9999
        self.assertIsNone(evidence.for_result(blue+red, 1, 88))


class Controls(unittest.IsolatedAsyncioTestCase):
    async def start(self, take_first=True, *, fallback=False):
        h = test_captains.CaptainsTests()
        ns = h.draft_namespace()
        ns["player_queue"] = {u: dict(name=f"p{u}", discord_id=u, rating=u,
                                      primary_role="Top", secondary_role="Mid", third_role="Fill",
                                      role_ratings=dict.fromkeys(ROLES, 1500)) for u in range(11,21)}
        ns["captain_ratings"] = lambda roster: {uid: 1000+uid for uid in roster}
        if fallback:
            ns["captain_participation"] = lambda ids: [[], []]
        d = await h.make_draft(ns, h.draft_channel())
        self.addCleanup(d.stop)
        winner, other = d.captains
        d.rank_labels = {winner: "Diamond IV"}
        d.solo_ranks = {"revoked": "Diamond IV", "approved": "Gold II"}
        ns["approved_profile_urls"].return_value = {other: "approved"}
        ns.update(captain_draft=d, random=NS(choice=lambda v: winner))
        await d.children[-1].callback(h.interaction(winner))
        if take_first:
            await d.children[0].callback(h.interaction(winner))
            await d.children[0].callback(h.interaction(other))
        else:
            await d.children[1].callback(h.interaction(winner))
        self.assertEqual(d.first_pick_captain, d.captains[1])
        self.assertEqual(d.draft_context["priority_choice"], "first_pick" if take_first else "blue")
        self.assertEqual(d.draft_context["side_chooser"], d.captains[0])
        frozen = {p["player"]: p["solo_rank"] for p in d.draft_context["roster"]}
        self.assertIsNone(frozen[winner])
        self.assertEqual(frozen[other], "Gold II")
        return ns, h, d

    async def test_fallback_restarts_after_side_choice_only_for_original_pair(self):
        ns, h, d = await self.start(fallback=True)
        self.assertTrue(d.fallback_pair)
        self.assertEqual(d.captains, d.eligibility_order[:2][::-1])
        before_pick = json.loads(json.dumps(d.saved))
        clone = ns["CaptainDraftView"](d.channel)
        self.addCleanup(clone.stop)
        self.assertTrue(draft_recovery.restore(clone, before_pick, 123, False, ROLES))
        self.assertEqual(clone.draft_context["first_pick_side"], "red")
        premature = dict(before_pick, started=False, first_pick_captain=None, order=[])
        self.assertFalse(draft_recovery.restore(clone, premature, 123, False, ROLES))
        wrong = dict(before_pick, captains=[13,11], teams=[[13],[11]])
        self.assertFalse(draft_recovery.restore(clone, wrong, 123, False, ROLES))

    async def test_pick_rollback_resume_and_legacy_checkpoint(self):
        ns, h, d = await self.start()
        async def pick(event):
            move = next(iter(draft_roles.info(d)[1].values()))
            await draft_roles.commit_pick(d, event, move, ["Confirmed"])
        d.message.edit.side_effect = RuntimeError("offline")
        await d.run_action(pick, h.interaction(d.captains[1]))
        self.assertEqual(d.pick_history, [])
        self.assertEqual(d.turn, 0)
        d.message.edit.side_effect = None
        await d.run_action(pick, None)
        self.assertEqual(d.pick_history[0]["source"], "web")
        saved = json.loads(json.dumps(d.saved))
        for legacy in (False, True):
            clone = ns["CaptainDraftView"](d.channel)
            self.addCleanup(clone.stop)
            if legacy:
                saved.pop("pick_history")
                saved.pop("draft_context")
            self.assertTrue(draft_recovery.restore(clone, saved, 123, False, ROLES))
            self.assertEqual(clone.pick_history, None if legacy else d.pick_history)
            self.assertEqual(clone.first_pick_captain, d.captains[1])
            self.assertEqual(clone.draft_context, None if legacy else d.draft_context)
            if legacy:
                evidence.note_pick(clone, [(1, 0, 19)], "discord")
                self.assertIsNone(clone.pick_history)

    async def test_priority_takes_side_and_yields_first_pick(self):
        ns, h, d = await self.start(False)
        self.assertNotEqual(d.priority_captain, d.first_pick_captain)
        self.assertEqual(d.draft_context["first_pick_side"], "red")
        self.assertNotIn("Private", json.dumps(d.saved["draft_context"]))

    async def test_real_team_generation_parallel_queue_and_restart(self):
        sim = test_two_game_lifecycle.TwoGameLifecycle()
        sim.addCleanup = self.addCleanup
        await sim.asyncSetUp()
        app = sim.app
        app.active_queue_type = "captains"
        app.player_queue.update(sim.roster(range(101,111)))
        d = app.CaptainDraftView(sim.channel)
        self.addCleanup(d.stop)
        app.captain_draft = d
        src, teams = example()
        for field in ("teams", "captains", "priority_captain", "first_pick_captain",
                      "draft_context", "pick_history"):
            setattr(d, field, getattr(src, field))
        d.assignments = [dict(zip(ROLES, team)) for team in d.teams]
        d.confirmed = [True, True]
        await app.generate_teams(sim.guild.context(sim.channel), drafted=d)
        d.completed = True
        d.stop()
        app.save_queue_snapshot()
        self.assertTrue(app.queue_locked)
        await sim.launch("open")
        await sim.play(501)
        await sim.restart()
        state = sim.app.queue_snapshot()
        self.assertNotIn(evidence.KEY, json.dumps(state["blue"]+state["red"]))
        game = state["other_game"]
        data = evidence.for_result(game["blue"] + game["red"], game["game_number"], game["history_message"])
        self.assertTrue(evidence.valid_picks(data))
        self.assertEqual(data["captains"], [101, 106])
