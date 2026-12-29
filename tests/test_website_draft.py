import asyncio
import os
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import test_captains
import website_draft as room
import test_website_standings
import website_standings


class WebsiteDraftTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.dict(os.environ, WEBSITE_PUBLIC_URL="https://primcustoms.com"))
        self.h = h = test_captains.CaptainsTests()
        self.ns = ns = h.draft_namespace()
        for uid, p in ns['player_queue'].items():
            p.update(primary_role="Top", secondary_role="Mid", third_role="Fill",
                     role_ratings={r: 1500+uid for r in room.ROLES})
        self.d = d = await h.make_draft(ns, h.draft_channel())
        self.addCleanup(d.stop)
        d.channel.guild.get_member.side_effect = lambda uid: SimpleNamespace(
            name=f"user_{uid}", global_name="Profile display", display_name="Nickname")
        d.channel.permissions_for.return_value.view_channel = True
        ns.update(captain_draft=d, SimpleNamespace=SimpleNamespace, team_generation_lock=asyncio.Lock(),
                  generate_teams=AsyncMock(return_value=None))
        d.started = True
        d.order = [0,1,1,0,0,1,1,0]
        d.draw = (tuple(d.captains), 0)
        d.message.jump_url = "https://discord.com/channels/10/33/44"
        d.refresh_controls()
        self.auth = Mock(configured=True, secret="fixture")
        self.auth.current.side_effect = lambda req: (req.headers["Viewer"],) if "Viewer" in req.headers else None
        self.scope = Mock(return_value=(10,10,list(range(10))))
        self.records = self.enterContext(patch.object(room, 'records', return_value={2: {"Top":[1,2]}}))
        self.enterContext(patch.object(room,'approved_profile_urls',return_value={}))
        app = web.Application()
        room.install(app,self.auth,self.scope,lambda:(ns['captain_draft'],42))
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def test_account_names_match_discord_across_nickname_changes(self):
        d = self.d
        members = {uid: SimpleNamespace(name=f"handle_{uid}", display_name="Same",
                                        global_name="Profile", nick="Same") for uid in d.roster}
        d.channel.guild.get_member.side_effect = members.get
        first = await self.read()
        members[2].display_name = members[2].nick = "Impersonating a captain"
        second = await self.read(1)
        self.assertEqual([p["name"] for p in first["players"]], [f"handle_{i}" for i in range(10)])
        self.assertEqual([p["name"] for p in second["players"]],
                         [d.draft_player_option(i).label for i in range(10)])
        self.assertEqual(first["revision"], second["revision"])
        self.assertNotIn("discord_id", str(second))
        self.assertNotIn("handle_", str(d.roster))
        del members[2]
        self.ns["bot"].get_user = lambda uid: None
        self.assertEqual((await self.read())["players"][2]["name"], "handle_2")
        await self.read(4,403)

    async def test_pair_visibility_rechecked_without_exposing_ids(self):
        self.records.return_value = {
            2: {"_pairs": {3: {"Top": [2, 1]}, 5555555: {"Top": [1, 0]}}},
            3: {"Top": [1, 2]}, 5555555: {},
        }
        first = await self.read()
        self.assertEqual(first["players"][2]["opponents"], {"3": {"Top": [2, 1]}})
        self.assertNotIn("5555555", str(first))
        self.assertNotIn("_pairs", str(first))
        self.scope.return_value = (10, 10, [0, 1, 2])
        second = await self.read()
        self.assertEqual(second["players"][2]["opponents"], {})
        self.assertIsNone(second["players"][3]["opponents"])
        self.records.assert_called_once()

    async def read(self, viewer=0, status=200):
        resp = await self.client.get('/api/draft',headers={'Viewer':str(viewer)})
        self.assertEqual(resp.status,status)
        if status == 200:
            self.assertIn('no-store',resp.headers['Cache-Control'])
            return await resp.json()

    async def post(self, viewer, snap, action='pick', **fields):
        resp = await self.client.post('/api/draft',headers={'Viewer':str(viewer)},
                                      json=dict(room=snap['room'], revision=snap['revision'], action=action, **fields))
        await resp.read()
        return resp.status

    async def test_access_private_projection_and_stale_requests(self):
        self.assertEqual((await self.client.get('/api/draft')).status,401)
        await self.read(5,403)
        s = await self.read()
        self.assertEqual(s['players'][2]['record']['Top'],[1,2])
        self.assertNotIn('discord_id',str(s))
        self.assertTrue(any(getattr(b,'url',None)=='https://primcustoms.com/draft' for b in self.d.children))
        self.assertEqual(await self.post(1,s,player=2),409)
        self.assertEqual(await self.post(1,await self.read(1),player=2),409)
        self.assertEqual(await self.post(0,s,player=2,pins={}),400)
        self.assertEqual(await self.post(0,s,player=True),400)
        self.assertEqual(await self.post(0,s,player=1),409)
        self.auth.check_origin.side_effect = web.HTTPForbidden()
        self.assertEqual(await self.post(0,s,player=2),403)
        self.auth.check_origin.side_effect = None
        self.assertEqual(self.records.call_count,1)
        self.d.channel.permissions_for.return_value.view_channel=False
        await self.read(0,403)
        self.d.channel.permissions_for.return_value.view_channel=True
        self.scope.return_value=(10,10,[1])
        self.assertEqual(await self.post(0,s,player=2),403)
        self.d.interrupted=True
        await self.read(1,404)
        self.assertEqual(self.d.turn,0)

    async def test_duplicate_click_rollback_and_discord_continuation(self):
        d = self.d
        s = await self.read()
        d.message.edit.side_effect = RuntimeError("unavailable")
        self.assertEqual(await self.post(0,s,player=2),503)
        self.assertEqual((d.teams,d.turn,d.revision),([[0],[1]],0,0))
        self.assertEqual(d.pick_history, [])
        d.message.edit.side_effect = None
        results = await asyncio.gather(*(self.post(0,s,player=i) for i in (2,3)))
        self.assertEqual(sorted(results),[200,409])
        self.assertEqual(d.turn,1)
        self.assertEqual(d.saved['teams'],d.teams)
        self.assertNotIn('web_room',d.saved)
        red = await self.read(1)
        self.assertEqual(len(d.pick_history), 1)
        self.assertEqual(d.saved["pick_history"], d.pick_history)
        self.assertNotIn("pick_history", red)
        self.assertNotIn("draft_context", red)
        picker = next(b for b in d.children if b.label=='Draft a player')
        click = self.h.interaction(1)
        await picker.callback(click)
        menu = click.followup.send.await_args.kwargs['view']
        choose = self.h.interaction(1)
        choose.data={'values':['4']}
        await menu.children[0].callback(choose)
        updated=choose.edit_original_response.await_args.kwargs['view']
        await updated.children[1].callback(self.h.interaction(1))
        self.assertEqual(d.teams[1],[1,4])
        self.assertEqual([x["source"] for x in d.pick_history], ["web", "discord"])
        self.assertEqual(await self.post(1,red,player=5),409)
        self.assertEqual((await self.read(1))['turn'],2)

    async def test_full_draft_roles_and_single_match(self):
        d=self.d
        while d.remaining_players():
            t=d.order[d.turn]
            s=await self.read(t)
            uid=min(map(int,s['moves']))
            self.assertEqual(await self.post(t,s,player=uid),200)
        for t in (0,1):
            s=await self.read(t)
            self.assertEqual(await self.post(t,s,'confirm'),409)
            bad=dict(zip(room.ROLES,d.teams[1-t]))
            self.assertEqual(await self.post(t,s,'lineup',lineup=bad),409)
            good=dict(zip(room.ROLES,d.teams[t]))
            self.assertEqual(await self.post(t,s,'lineup',lineup=good),200)
        s=await self.read(0)
        self.assertEqual(await self.post(0,s,'confirm'),200)
        s=await self.read(1)
        self.ns['generate_teams'].side_effect=[False,None]
        self.assertEqual(await self.post(1,s,'confirm'),409)
        self.assertFalse(d.confirmed[1])
        statuses=await asyncio.gather(self.post(1,s,'confirm'),self.post(1,s,'confirm'))
        self.assertEqual(sorted(statuses),[200,404])
        self.assertTrue(d.completed)
        self.assertEqual(sorted(p["slot"] for p in d.pick_history), list(range(1, 9)))
        self.assertEqual(len({p["player"] for p in d.pick_history}), 8)
        self.assertEqual(self.ns['generate_teams'].await_count,2)
        await self.read(0,404)

    async def test_discord_confirm_and_web_pick_compete_for_same_turn(self):
        d = self.d
        s = await self.read()
        picker = next(b for b in d.children if b.label == 'Draft a player')
        click = self.h.interaction(0)
        await picker.callback(click)
        menu = click.followup.send.await_args.kwargs['view']
        choose = self.h.interaction(0)
        choose.data = {'values':['4']}
        await menu.children[0].callback(choose)
        updated = choose.edit_original_response.await_args.kwargs['view']
        entered, release = asyncio.Event(), asyncio.Event()

        async def edit(**kwargs):
            entered.set()
            await release.wait()

        d.message.edit.side_effect = edit
        web_pick = asyncio.create_task(self.post(0,s,player=2))
        await asyncio.wait_for(entered.wait(), 3)
        discord_pick = asyncio.create_task(updated.children[1].callback(self.h.interaction(0)))
        release.set()
        self.assertEqual(await web_pick, 200)
        await discord_pick
        self.assertEqual(d.teams, [[0,2],[1]])
        self.assertEqual(d.revision,1)

    async def test_reserved_automatic_pick_matches_public_commit(self):
        d = self.d
        for i in range(8):
            d.roster[i].update(primary_role="Top",secondary_role="Mid",third_role="ADC")
        # Two junglers and two supports must split across teams.
        for i in (6,7):
            d.roster[i]["third_role"]="Support"
        for i in (8,9):
            d.roster[i]["third_role"]="Jungle"
        # Bind the Discord controls to the same paired-pick roster as the web snapshot.
        d.refresh_controls()
        s=await self.read()
        self.assertIn([1,9],s["moves"]["8"])
        self.assertIn(r"user\_8", room.draft_roles.chart(d))
        picker = next(b for b in d.children if b.label == "Draft a player")
        click = self.h.interaction(0)
        await picker.callback(click)
        menu = click.followup.send.await_args.kwargs["view"]
        self.addCleanup(menu.stop)
        pick = next(o for o in menu.children[0].options if o.value == "8")
        self.assertEqual(pick.label, "user_8")
        self.assertIn("Red gets user_9", pick.description)
        self.assertEqual(await self.post(0,s,player=8),200)
        summary = d.message.edit.await_args.kwargs["view"]._presentation["content"]
        self.assertIn(r"gets user\_8", summary)
        self.assertIn(r"gets user\_9 automatically", summary)
        self.assertIn(9,d.teams[1])
        self.assertEqual([(p["player"], p["decision"], p["automatic"]) for p in d.pick_history],
                         [(8, 1, False), (9, 1, True)])
        self.assertEqual(d.saved["turn"],d.turn)


class DraftRecords(IsolatedAsyncioTestCase):
    def test_eligible_season_stats_from_one_history_read(self):
        fixture=test_website_standings.MySeasonTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.game(42,"2026-12-01 11:04","blue")
        with patch.object(room,"connect",website_standings.connect):
            result=room.records(fixture.scope.return_value,[11,12,13,14,15])
        self.assertEqual(set(result),{11,12,13})
        self.assertEqual(result[12]["Jungle"],[1,0])
        self.assertEqual(result[12]["Overall"],[4,2])

    def test_direct_lanes_only_and_last_five_chronological(self):
        def game(n, winner, ids, lanes):
            return SimpleNamespace(ids=ids, roles=lanes, winner=winner, number=n, played="2026-12-01 12:00")

        ids = list(range(10))
        lanes = list(room.ROLES) * 2
        shifted = lanes.copy()
        shifted[5], shifted[7] = shifted[7], shifted[5]
        games = [game(i, "red" if i % 2 else "blue", ids, shifted) for i in reversed(range(6))]
        games.append(game(6, "red", ids, lanes))
        games.append(game(7, "blue", ids, lanes[:5] + [None] * 5))
        with patch.object(room, "connect") as database, patch.object(room, "_current_games", return_value=games):
            database.return_value.__enter__.return_value.execute.return_value.fetchall.return_value = [
                (i, 0, 0) for i in ids]
            result = room.records((10, 10, ids), ids)
        lane = lanes[0]
        self.assertEqual(result[0]["_pairs"], {7: {lane: [3, 3]}, 5: {lane: [0, 1]}})
        self.assertEqual(result[5]["_pairs"][0][lane], [1, 0])
        self.assertEqual(result[0]["_form"][lane], list("LWLLW"))
