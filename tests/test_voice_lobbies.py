"""Fictional guild, real discord.py parsing, permission resolution, routing and movement HTTP payloads."""

import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
import json
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import discord
from discord.ext import commands

from test_opgg_setup import Server, forbidden
from test_pcl_ui import wire, games
from test_staff_dashboard_lifecycle import interaction
from staff_dashboard_views import Page
import staff_dashboard
import pcl_ui
import voice_access as access
import voice_lobbies as voice
import voice_controls as controls


class Guild:
    def __init__(self):
        self.bot = commands.Bot(command_prefix="!", intents=discord.Intents.all())
        state = self.bot._connection
        state.user = NS(id=9)
        self.bot.is_ready = lambda: True
        self.http = state.http = Mock()
        self.bot.get_channel = lambda uid: self.guild.get_channel(uid)
        base = discord.Permissions.all()
        base.administrator = base.manage_channels = base.manage_roles = base.manage_guild = (
            base.move_members
        ) = False
        privileged = discord.Permissions.all()
        privileged.administrator = False
        roles = [
            Server.role(42, "@everyone", 0, base.value),
            Server.role(43, "Verified", 2),
            Server.role(44, "Bot", 5, privileged.value),
            Server.role(45, "Moderator", 3),
        ]
        members = [
            Server.member(9, [44], True),
            Server.member(10, []),
            Server.member(11, [43]),
            Server.member(14, []),
            Server.member(12, [43]),
            Server.member(13, [45]),
        ]
        members.extend(Server.member(uid, [43, 45] if uid == 101 else [43]) for uid in range(101, 112))
        data = dict(
            id=42,
            name="Synthetic",
            roles=roles,
            owner_id=10,
            members=members,
            channels=[],
            emojis=[],
            features=[],
        )
        self.guild = g = discord.Guild(data=data, state=state)
        state._guilds[g.id] = g
        self.data = {}
        self.channel(50, 2, name="General")
        self.channel(51, 4, name="Games")
        self.channel(53, 2, name="Other")
        self.channel(
            52,
            0,
            name="Logs",
            permission_overwrites=[
                dict(id=42, type=0, allow=0, deny=1024),
                dict(id=45, type=0, allow=1024, deny=0),
                dict(id=9, type=1, allow=1024, deny=0),
            ],
        )
        self.http.create_channel = AsyncMock(side_effect=self.create)
        self.http.edit_channel = AsyncMock(side_effect=self.edit)
        self.http.get_channel = AsyncMock(side_effect=self.fetch)
        self.http.delete_channel = AsyncMock(side_effect=self.delete)
        self.http.edit_member = AsyncMock(side_effect=self.move)
        self.http.get_voice_state = AsyncMock(
            side_effect=self.voice_state
        )
        self.cfg = dict(access.DEFAULTS, general=50, category=51, log=52, verified=43, enabled=True)
        blue, red = ([dict(discord_id=i) for i in range(start, start + 5)] for start in (101, 106))
        meta = voice.seed(42, 888, "open", blue, red, False, None)
        self.q = dict(
            blue=blue,
            red=red,
            voice=meta,
            teams_channel=52,
            teams_message=888,
            queue_type="open",
            locked=True,
        )
        self.app = NS(
            queue_locked=True,
            last_blue_team=blue,
            last_red_team=red,
            queue_test_mode=False,
            active_queue_type="open",
            voice_game=meta,
            STAFF_ROLE_NAMES=["Moderator"],
            VERIFIED_ROLE_NAME="Verified",
            membership_guild_id=lambda: 42,
            is_admin_member=lambda m: m.guild_permissions.administrator or any(r.id == 45 for r in m.roles),
        )
        self.bot.staff_dashboard = staff_dashboard.Service(self.bot, self.app)
        controls.register(self.bot, self.app)
        self.svc = self.bot.voice_service
        self.game = voice.initial(self.q, self.cfg)
        self.saved = None
        self.db = NS(recorded=AsyncMock(return_value=False), save=AsyncMock(side_effect=self.save))
        self.seq = 60

    def save(self, game):
        game["revision"] += 1
        self.saved = deepcopy(game)

    def channel(self, uid, kind, **options):
        data = dict(id=uid, type=kind, guild_id=42, position=0, user_limit=0, bitrate=64000)
        data.update(options)
        self.data[uid] = data
        cls = {2: discord.VoiceChannel, 0: discord.TextChannel, 4: discord.CategoryChannel}[kind]
        self.guild._channels[uid] = cls(guild=self.guild, state=self.guild._state, data=data)
        return data

    def create(self, gid, kind, **kwargs):
        self.seq += 1
        return self.channel(self.seq, kind, **kwargs)

    def edit(self, uid, **kwargs):
        row = self.data[uid]
        row.update(kwargs)
        self.guild._channels[uid]._update(self.guild, row)
        return row

    def fetch(self, uid):
        if uid not in self.data:
            raise discord.NotFound(NS(status=404, reason=""), {"code": 10003, "message": "missing"})
        return self.data[uid]

    def delete(self, uid, **kw):
        assert uid >= 61
        assert not self.guild.get_channel(uid).voice_states
        del self.data[uid]
        del self.guild._channels[uid]

    def voice_state(self, gid, uid):
        channel = getattr(self.guild._voice_states.get(uid), "channel", None)
        if not channel:
            raise discord.NotFound(NS(status=404, reason=""), {"code": 10065, "message": "missing"})
        return dict(session_id="x", channel_id=channel.id)

    def join(self, uid, cid):
        self.guild._voice_states[uid] = NS(channel=self.guild.get_channel(cid))

    def move(self, gid, uid, channel_id, **kwargs):
        self.join(uid, channel_id)
        return Server.member(uid, [43])

    def lobby(self):
        return voice.Lobby(self.svc, self.db, self.guild, self.game)


class Voice(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.f = f = Guild()
        self.g, self.game = f.guild, f.game
        self.pub = self.enterContext(patch("voice_lobbies.publish", new_callable=AsyncMock))
        self.logs = self.enterContext(patch.object(discord.TextChannel, "send", new_callable=AsyncMock))

    async def step(self, action=None):
        await self.f.lobby().step(self.f.q, action)

    def test_setup_permissions_and_destinations(self):
        f = self.f

        def check(**changes):
            access.validate(f.bot, self.g, dict(f.cfg, **changes), f.app.STAFF_ROLE_NAMES)

        check()
        self.assertFalse(self.g.me.guild_permissions.administrator)
        for key in ("general", "category", "log", "verified"):
            with self.assertRaises(access.Issue):
                check(**{key: 999})
        for key in ("delay", "recall"):
            with self.assertRaises(access.Issue):
                check(**{key: 0})
        role = self.g.get_role(44)
        role._permissions &= ~discord.Permissions(move_members=True).value
        with self.assertRaisesRegex(access.Issue, "move members"):
            check()
        self.assertFalse(access.DEFAULTS["enabled"])

    def test_modes_and_captains(self):
        f = self.f
        draft = NS(confirmed=[True, True], captains=[101, 106])

        def seed(mode="open", test=False):
            return voice.seed(42, 888, mode, f.q["blue"], f.q["red"], test, draft)

        for mode in ("open", "diamond", "emerald"):
            self.assertEqual(seed(mode)["mode"], "balanced")
        self.assertIsNone(seed("mayram"))
        self.assertTrue(seed(test=True)["test_mode"])
        self.assertIsNone(seed("mayram", test=True))
        self.game.update(seed("captains"))
        self.g.get_member(101).nick = "星" * 130
        self.assertLessEqual(len(access.name(self.g, self.game, "blue")), 100)
        self.assertIn("🔴 Red Team • Fixture", access.name(self.g, self.game, "red"))
        draft.confirmed[0] = False
        self.assertIsNone(seed("captains"))
        f.q["blue"][0]["test_player"] = True
        self.assertIsNone(seed())
        f.q["blue"].pop()
        self.assertIsNone(seed())

    async def test_test_fill_projects_only_members_and_preserves_draft(self):
        f = self.f
        for p in f.q["blue"] + f.q["red"]:
            p["test_player"] = p["discord_id"] != 101
        draft = NS(confirmed=[True, True], captains=[101, 106])
        f.q.update(queue_type="captains", test_mode=True)
        f.app.active_queue_type = "captains"
        f.app.queue_test_mode = True
        f.q["voice"] = f.app.voice_game = voice.seed(
            42, 888, "captains", f.q["blue"], f.q["red"], True, draft
        )
        f.game = self.game = voice.initial(f.q, f.cfg)
        self.assertEqual(voice.roster(f.q), {"blue": [101], "red": []})
        await self.step()
        self.assertIn("Test Captain", self.g.get_channel(62).name)
        self.assertIn("9 simulated", controls.detail(self.g, self.game))
        self.assertFalse(self.g.get_channel(62).permissions_for(self.g.get_member(101)).connect)
        f.q["blue"][0], f.q["red"][0] = f.q["red"][0], f.q["blue"][0]
        await self.step()
        self.assertEqual(self.game["red"], [101])
        self.assertTrue(self.g.get_channel(62).permissions_for(self.g.get_member(101)).speak)
        f.app.queue_test_mode = False
        self.assertFalse(f.svc.same_game(self.game))
        f.q["blue"][0].pop("test_player")
        with self.assertRaises(access.Issue):
            voice.roster(f.q)

    async def test_all_synthetic_rooms_and_recall(self):
        f = self.f
        for p in f.q["blue"] + f.q["red"]:
            p["test_player"] = True
        f.q["test_mode"] = f.app.queue_test_mode = True
        f.q["voice"] = f.app.voice_game = voice.seed(42, 888, "open", f.q["blue"], f.q["red"], True, None)
        f.game = self.game = voice.initial(f.q, f.cfg)
        with patch("voice_lobbies.time.time", return_value=1000) as clock:
            await self.step()
            self.assertEqual(self.game["deadline"], 1060)
            self.assertEqual(len(self.game["rooms"]), 2)
            clock.return_value = 1060
            await self.step()
            self.assertEqual(self.game["phase"], "active")
            self.assertEqual(f.svc.result(f.q["voice"]), 1075)
            await self.step()
            self.assertEqual(self.game["phase"], "recall")
            clock.return_value = 1075
            await self.step()
            self.assertEqual(self.game["phase"], "completed")
            f.http.edit_member.assert_not_called()
            f.http.get_voice_state.assert_not_called()
            self.assertEqual(f.http.delete_channel.await_count, 2)

    async def test_permissions_real_channels_no_roles(self):
        await self.step()
        self.assertEqual(self.game["phase"], "pending")
        for cid, own, other in ((61, 101, 106), (62, 106, 101)):
            ch = self.g.get_channel(cid)
            self.assertEqual(ch.name, "🔵 Blue Team" if cid == 61 else "🔴 Red Team")

            def perms(uid):
                return ch.permissions_for(self.g.get_member(uid))

            self.assertTrue(perms(own).speak and perms(own).stream and perms(own).connect)
            self.assertFalse(perms(other).view_channel or perms(other).connect or perms(other).send_messages)
            self.assertFalse(perms(other).speak or perms(other).use_voice_activation)
            self.assertTrue(perms(own).read_message_history and perms(own).send_messages)
            for uid in (11, 12):
                viewer = perms(uid)
                self.assertTrue(viewer.connect and viewer.view_channel)
                self.assertFalse(viewer.read_message_history)
                self.assertTrue(viewer.speak and viewer.use_voice_activation)
                for flag in access.SPECTATOR_DENIES:
                    self.assertFalse(getattr(viewer, flag), flag)
            for uid in (13, 14):  # Moderator without Verified and ordinary unverified member
                self.assertFalse(perms(uid).view_channel or perms(uid).connect)
            self.assertFalse(perms(13).stream or perms(13).use_soundboard)
            self.assertTrue(perms(10).stream)
            self.assertTrue(access.private_voice(ch, set()))
        self.assertFalse(access.private_voice(self.g.get_channel(50), set()))
        self.assertEqual(len(self.g.roles), 4)
        await self.step()
        self.assertEqual(self.f.http.create_channel.await_count, 2)
        self.f.http.edit_channel.assert_not_called()

    async def test_verification_loss_hides_rooms_and_disconnects_occupants(self):
        await self.step()
        self.f.join(101, 61)
        self.f.join(12, 62)
        for uid in (101, 12):
            member = self.g.get_member(uid)
            member._roles.remove(self.f.cfg["verified"])
            for cid in (61, 62):
                perms = self.g.get_channel(cid).permissions_for(member)
                self.assertFalse(perms.view_channel or perms.connect)
        await self.step("repair")
        for uid in (101, 12):
            self.assertIsNone(self.g._voice_states[uid].channel)

    async def test_existing_rooms_enable_speech_without_server_voice_grants(self):
        speech = discord.Permissions(speak=True, use_voice_activation=True).value
        self.g.default_role._permissions &= ~speech
        await self.step()
        for cid in (61, 62):
            # Simulate an active room created with the previous listen-only policy.
            rules = deepcopy(self.f.data[cid]["permission_overwrites"])
            default = next(row for row in rules if int(row["id"]) == self.f.cfg["verified"])
            default["allow"] = int(default["allow"]) & ~speech
            default["deny"] = int(default["deny"]) | speech
            self.f.edit(cid, permission_overwrites=rules)
            self.assertFalse(self.g.get_channel(cid).permissions_for(self.g.get_member(11)).speak)
        await self.step()
        for cid in (61, 62):
            room = self.g.get_channel(cid)
            for uid in (11, 12):
                viewer = room.permissions_for(self.g.get_member(uid))
                self.assertTrue(viewer.speak and viewer.use_voice_activation)
                self.assertFalse(viewer.stream or viewer.send_messages or viewer.use_soundboard)
        self.assertEqual(self.f.http.create_channel.await_count, 2)
        self.assertEqual(self.f.http.edit_channel.await_count, 2)
        self.f.http.edit_member.assert_not_called()

    async def test_draft_spectators_can_watch_both_rooms_after_repair_in_hidden_category(self):
        f = self.f
        visibility = discord.Permissions(view_channel=True, connect=True).value
        hidden = [dict(id=42, type=0, allow=0, deny=visibility),
                  dict(id=9, type=1, allow=visibility, deny=0)]
        f.edit(51, permission_overwrites=hidden)
        draft = NS(confirmed=[True, True], captains=[101, 106])
        f.q["queue_type"] = f.app.active_queue_type = "captains"
        f.q["voice"] = f.app.voice_game = voice.seed(
            42, 888, "captains", f.q["blue"], f.q["red"], False, draft
        )
        f.game = self.game = voice.initial(f.q, f.cfg)
        await self.step()
        viewer = self.g.get_member(11)
        self.assertFalse(self.g.get_channel(51).permissions_for(viewer).view_channel)
        for cid in (61, 62):
            self.assertTrue(self.g.get_channel(cid).permissions_for(viewer).connect)
            f.edit(cid, permission_overwrites=hidden)
        await self.step("repair")
        for cid, opponent in ((61, 106), (62, 101)):
            ch = self.g.get_channel(cid)
            denied = ch.permissions_for(self.g.get_member(14))
            self.assertFalse(denied.view_channel or denied.connect)
            perms = ch.permissions_for(viewer)
            self.assertTrue(perms.view_channel and perms.connect)
            self.assertTrue(perms.speak and perms.use_voice_activation)
            self.assertFalse(perms.stream or perms.send_messages or perms.use_soundboard)
            self.assertFalse(ch.permissions_for(self.g.get_member(opponent)).view_channel)
        self.assertFalse(self.g.get_channel(52).permissions_for(viewer).view_channel)
        self.assertEqual(f.http.create_channel.await_count, 2)

    async def test_cleanup_disconnects_only_spectators_who_cannot_enter_general(self):
        f = self.f
        denied = discord.Permissions(connect=True).value
        f.edit(50, permission_overwrites=[dict(id=11, type=1, allow=0, deny=denied)])
        await self.step()
        f.join(11, 61)
        with self.assertRaisesRegex(access.Issue, "Recall incomplete"):
            await self.step("recall")
        f.http.edit_member.assert_not_called()
        f.join(12, 62)
        f.join(101, 61)
        await self.step("reset")
        self.assertIsNone(self.g._voice_states[11].channel)
        for uid in (12, 101):
            self.assertEqual(self.g._voice_states[uid].channel.id, 50)
        self.assertEqual(self.game["phase"], "completed")
        self.assertEqual(f.http.delete_channel.await_count, 2)

    async def test_closed_rooms_stay_locked_and_player_recall_retries(self):
        f = self.f
        await self.step()
        f.join(101, 61)
        f.edit(50, permission_overwrites=[dict(id=101, type=1, allow=0, deny=1024)])
        with self.assertRaisesRegex(access.Issue, "Recall incomplete"):
            await self.step("reset")
        f.http.edit_member.assert_not_called()
        f.http.delete_channel.assert_not_called()
        for cid in (61, 62):
            for uid in (11, 12, 13, 101):
                p = self.g.get_channel(cid).permissions_for(self.g.get_member(uid))
                self.assertFalse(p.view_channel or p.connect)
        f.edit(50, permission_overwrites=[])
        await self.step()
        self.assertEqual(self.g._voice_states[101].channel.id, 50)
        self.assertEqual(self.game["phase"], "completed")

    async def test_game_two_captains_other_call(self):
        f = self.f
        f.q.update(queue_type="captains", game_number=2)
        f.app.active_queue_type = "captains"
        draft = NS(confirmed=[True, True], captains=[101, 106])
        f.q["voice"] = f.app.voice_game = voice.seed(
            42, 888, "captains", f.q["blue"], f.q["red"], False, draft
        )
        f.game = self.game = voice.initial(f.q, f.cfg)
        await self.step()
        for uid in range(101, 112):
            f.join(uid, 53)
        self.game["deadline"] = 1
        await self.step()
        await self.step()
        self.assertEqual(f.http.edit_member.await_count, 10)
        self.assertEqual(self.game["moved_count"], 10)
        for uid in range(101, 111):
            self.assertEqual(self.g._voice_states[uid].channel.id, 61 if uid < 106 else 62)
        self.assertEqual(self.g._voice_states[111].channel.id, 53)

    async def test_skip_private_afk_and_other_game(self):
        f = self.f
        await self.step()
        f.channel(54, 2, name="Private", permission_overwrites=[
            dict(id=42, type=0, allow=0, deny=1024)])
        f.channel(55, 2, name="AFK")
        self.g._afk_channel_id = 55
        f.svc.games[999] = dict(rooms={"blue": 53})
        for uid, cid in ((101, 53), (102, 54), (103, 55)):
            f.join(uid, cid)
        await self.step("move")
        f.http.edit_member.assert_not_called()

    async def test_game_two_captains_stale_gateway(self):
        f = self.f
        f.q.update(queue_type="captains", game_number=2)
        f.app.active_queue_type = "captains"
        draft = NS(confirmed=[True, True], captains=[101, 106])
        f.q["voice"] = f.app.voice_game = voice.seed(
            42, 888, "captains", f.q["blue"], f.q["red"], False, draft
        )
        f.game = self.game = voice.initial(f.q, f.cfg)
        await self.step()
        # Gateway missed the General joins, but Discord reports the live channel.
        f.http.get_voice_state.side_effect = lambda gid, uid: dict(session_id="x", channel_id="50")
        self.game["deadline"] = 1
        await self.step()
        await self.step()
        self.assertEqual(f.http.edit_member.await_count, 10)
        for uid in range(101, 111):
            self.assertEqual(self.g._voice_states[uid].channel.id, 61 if uid < 106 else 62)

    async def test_empty_general_is_not_reported_as_success(self):
        await self.step()
        await self.step("move")
        self.f.http.edit_member.assert_not_called()
        self.assertIn("No players moved", voice.timing(self.game))

    async def test_live_voice_rechecked_after_cache_miss(self):
        await self.step()
        reads = iter([50, 53])
        def live(gid, uid):
            if uid == 101:
                return dict(session_id="x", channel_id=next(reads))
            return self.f.voice_state(gid, uid)
        self.f.http.get_voice_state.side_effect = live
        await self.step("move")
        self.f.http.edit_member.assert_not_called()
        self.assertEqual(self.game["failed"], 0)

    async def test_movement_one_shot_deadlines_and_early_join(self):
        f = self.f
        with patch("voice_lobbies.time.time", return_value=1000):
            await self.step()
            self.assertEqual(self.game["deadline"], 1060)
            await self.step("cancel")
            self.assertIsNone(self.game["deadline"])
            await self.step("restart")
            self.assertEqual(self.game["deadline"], 1060)
        for uid, cid in ((101, 50), (102, 61), (103, 53), (106, 50), (12, 50)):
            f.join(uid, cid)
        self.f.game = self.game = deepcopy(f.saved)
        await self.step()
        self.assertEqual(
            [self.g._voice_states[k].channel.id for k in (101, 102, 103, 106, 12)], [61, 61, 61, 62, 50]
        )
        f.join(101, 50)
        f.join(108, 50)
        await self.step()
        self.assertEqual(f.http.edit_member.await_count, 3)
        await self.step("move")
        self.assertEqual(f.http.edit_member.await_count, 5)

    async def test_cross_team_and_same_side_changes(self):
        f = self.f
        await self.step()
        deadline = self.game["deadline"]
        f.join(101, 61)
        f.join(106, 62)
        f.q["red"].reverse()
        await self.step()
        f.http.edit_channel.assert_not_called()
        f.q["blue"][0], f.q["red"][-1] = f.q["red"][-1], f.q["blue"][0]
        await self.step()
        self.assertEqual(self.g._voice_states[101].channel.id, 62)
        self.assertFalse(self.g.get_channel(61).permissions_for(self.g.get_member(101)).connect)
        self.assertEqual(self.game["deadline"], deadline)

    async def test_result_spectator_recall_and_retry(self):
        f = self.f
        await self.step()
        f.join(101, 61)
        f.join(12, 62)
        f.join(13, 62)
        f.join(111, 53)
        f.db.recorded.return_value = True
        with patch("voice_lobbies.time.time", return_value=1000):
            await self.step()
            self.assertEqual(self.game["deadline"], 1015)
        f.http.edit_member.side_effect = forbidden()
        error = await f.lobby().run(f.q)
        self.assertIn("VC-", error)
        self.assertNotIn("SECRET", error)
        f.http.delete_channel.assert_not_called()
        f.http.edit_member.side_effect = f.move
        self.f.game = self.game = deepcopy(f.saved)
        await self.step()
        self.assertEqual(self.game["phase"], "completed")
        for uid in (101, 12, 13):
            self.assertEqual(self.g._voice_states[uid].channel.id, 50)
        self.assertEqual(self.g._voice_states[111].channel.id, 53)

    async def test_native_announcement_does_not_add_result_buttons(self):
        f = self.f
        msg = wire(pcl_ui.layout(discord.Embed(title="Teams")))
        msg.author = f.bot.user
        msg.edit = AsyncMock()
        with patch.object(discord.TextChannel, "fetch_message", AsyncMock(return_value=msg)):
            await real_publish(f.bot, self.game)
        result = msg.edit.await_args.kwargs["view"]
        wire(result)
        self.assertIn(voice.FIELD, str(result.to_components()))
        self.assertTrue(result.is_finished())
        self.assertEqual(
            set(),
            {b.custom_id for b in result.walk_children() if isinstance(b, discord.ui.Button)},
        )

    async def test_setup_and_voice_launcher_through_discord_registry(self):
        f = self.f
        self.assertTrue(set(controls.COMMANDS) <= set(f.bot.all_commands))
        f.http.get_member = AsyncMock(
            side_effect=lambda gid, uid: Server.member(uid, [45] if uid == 13 else [])
        )
        for who in (11, 13):
            ctx = NS(author=self.g.get_member(who), guild=self.g, send=AsyncMock())
            await f.bot.get_command("vcsetup").callback(ctx)
            self.assertNotIn("view", ctx.send.await_args.kwargs)
        ctx = NS(author=self.g.get_member(10), guild=self.g, send=AsyncMock())
        await f.bot.get_command("vcsetup").callback(ctx)
        view = ctx.send.await_args.kwargs["view"]

        async def dispatch(v, label, user=10):
            i = interaction(user)
            i.guild = self.g
            i.guild_id = self.g.id
            i.extras = {}
            i.message.id = 46
            f.bot._connection.store_view(v, 46)
            self.addCleanup(v.stop)
            item = next(b for b in v.walk_children() if getattr(b, "label", None) == label)
            i.data = {"custom_id": item.custom_id}
            f.bot._connection._view_store.dispatch_view(item.type.value, item.custom_id, i)
            for _ in range(100):
                if i.edit_original_response.await_count or i.followup.send.await_count:
                    break
                await asyncio.sleep(0.005)
            i.response.defer.assert_awaited_once()
            return i

        unauthorized = await dispatch(view, "Open privately", 11)
        unauthorized.edit_original_response.assert_not_called()
        unauthorized.followup.send.assert_awaited_once()
        i = await dispatch(view, "Open privately")
        i.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        page = i.edit_original_response.await_args.kwargs["view"]
        wire(page)
        self.assertEqual(sum(isinstance(x, discord.ui.ChannelSelect) for x in page.walk_children()), 2)
        self.assertTrue(any(isinstance(x, discord.ui.RoleSelect) for x in page.walk_children()))
        i = await dispatch(page, "Continue")
        page = i.edit_original_response.await_args.kwargs["view"]
        wire(page)
        i = await dispatch(page, "Preview enabling")
        confirm = i.edit_original_response.await_args.kwargs["view"]
        wire(confirm)
        self.g.owner_id = 999
        denied = await dispatch(confirm, "Confirm enable")
        denied.edit_original_response.assert_not_called()
        self.assertFalse(f.svc.config)

    async def test_control_page_and_alerts(self):
        await self.step()
        f = self.f
        page = Page(f.bot.staff_dashboard, self.g, 13, controls.MODULE, setup=True)
        i = interaction(13)
        await controls.management(page, i)
        wire(page.layout)
        self.assertIn("Voice controls", str(page.layout.to_components()))
        self.assertIn(":R>", str(page.layout.to_components()))
        self.assertEqual(f.svc.summary()[1], 0)
        f.svc.games[888]["error"] = "VC-test"
        self.assertEqual(f.svc.summary()[1], 1)
        self.assertIn(controls.MODULE, f.bot.staff_dashboard.routes)
        self.assertIn(("Voice", "failures", "Voice lobbies", controls.MODULE), staff_dashboard.ui.CATEGORIES)

    async def test_interrupted_creation_recovers_only_matching_receipt(self):
        f = self.f

        def interrupted(gid, kind, **kwargs):
            row = f.create(gid, kind, **kwargs)
            if f.seq == 62:
                raise OSError("no receipt")
            return row

        f.http.create_channel.side_effect = interrupted
        await f.lobby().run(f.q)
        self.assertEqual(f.saved["rooms"], {"blue": 61})
        f.game = self.game = deepcopy(f.saved)

        async def receipts(*args, **kwargs):
            yield NS(target=NS(id=53), reason="another channel", user_id=9)
            yield NS(target=NS(id=62), reason=f.data[62]["reason"], user_id=9)

        with patch.object(discord.Guild, "audit_logs", receipts):
            await self.step()
        self.assertEqual(self.game["rooms"], {"blue": 61, "red": 62})
        self.assertEqual(f.http.create_channel.await_count, 2)
        f.edit(61, name="Renamed")
        f.delete(62)
        await self.step("repair")
        self.assertEqual(self.game["rooms"], {"blue": 61, "red": 63})

    async def test_missing_general_and_partial_deletion(self):
        f = self.f
        await self.step()
        f.join(101, 61)
        general = f.data.pop(50)
        self.assertIn("General", await f.lobby().run(f.q, "reset"))
        f.http.delete_channel.assert_not_called()
        f.data[50] = general

        def fail_after_one(uid, **kwargs):
            if uid == 62:
                raise forbidden()
            f.delete(uid)

        f.http.delete_channel.side_effect = fail_after_one
        await f.lobby().run(f.q)
        self.assertEqual(f.saved["rooms"], {"red": 62})
        f.http.delete_channel.side_effect = f.delete
        f.game = self.game = deepcopy(f.saved)
        await self.step()
        self.assertEqual(self.game["phase"], "completed")
        self.assertIn(53, f.data)

    async def test_stale_game_and_cancelled_queue(self):
        f = self.f
        await self.step()
        f.join(101, 50)
        f.app.voice_game = dict(id=889)
        self.game["deadline"] = 1
        await self.step()
        f.http.edit_member.assert_not_called()
        f.q["voice"] = f.app.voice_game
        await self.step()
        self.assertEqual(self.game["phase"], "completed")
        f.http.edit_member.assert_not_called()

    async def test_failure_isolated_and_staff_recall_keeps_rooms(self):
        f = self.f
        await self.step()

        def partial(gid, uid, **kw):
            if uid == 101:
                raise forbidden()
            return f.move(gid, uid, **kw)

        f.join(101, 50)
        f.join(102, 50)
        f.http.edit_member.side_effect = partial
        await self.step("move")
        self.assertEqual(self.game["failed"], 1)
        self.assertEqual(self.g._voice_states[102].channel.id, 61)
        f.join(12, 62)
        await self.step("recall")
        self.assertEqual(self.g._voice_states[12].channel.id, 50)
        self.assertEqual(self.game["phase"], "cancelled")
        f.http.delete_channel.assert_not_called()

    async def test_replacement_and_interrupted_movement(self):
        f = self.f
        await self.step()
        f.q["blue"][1] = dict(discord_id=111)
        await self.step()
        for cid in (61, 62):
            former = self.g.get_channel(cid).permissions_for(self.g.get_member(102))
            self.assertTrue(former.speak and former.use_voice_activation)
            self.assertFalse(former.stream or former.send_messages)
        replacement = self.g.get_member(111)
        self.assertTrue(self.g.get_channel(61).permissions_for(replacement).stream)
        self.assertFalse(self.g.get_channel(62).permissions_for(replacement).connect)
        self.game.update(phase="moving", remaining=[106], failed=0)
        f.join(101, 50)
        f.join(106, 50)
        await self.step()
        self.assertEqual(self.g._voice_states[101].channel.id, 50)
        self.assertEqual(self.g._voice_states[106].channel.id, 62)

    async def test_public_endpoint_omits_managed_and_uncommitted_channels(self):
        f, pair = self.f, self.concurrent()
        pair.activate(pair.second, pair.first)
        await f.svc.tick(self.g, True)
        self.assertEqual(len(f.svc.managed), 4)
        f.join(12, pair.records[888]["rooms"]["blue"])
        f.join(11, pair.records[889]["rooms"]["red"])
        f.bot.get_guild = lambda gid: self.g
        ns = dict(
            discord=discord,
            bot=f.bot,
            voice_access=access,
            player_queue={},
            waitlist_queue={},
            MAX_QUEUE_SIZE=10,
            QUEUE_TYPES={"open": "Open"},
            active_queue_type="open",
            queue_locked=True,
        )
        ns["membership_guild_id"] = lambda: 42
        load_bot(ns, "website_voice_channels")
        f.svc.loaded = False
        self.assertIsNone(ns["website_voice_channels"]())
        f.svc.loaded = True
        for managed in (True, False):
            if not managed:
                f.svc.games.clear()
            response = ns["website_voice_channels"]()
            self.assertEqual({v["id"] for v in response["channels"]}, {"50", "53"})
            self.assertNotIn("Fixture", str(response))

    async def test_generation_snapshot_and_tournament_dispatch(self):
        f = self.f
        ctx = NS(guild=self.g, channel=NS(id=52, send=AsyncMock(return_value=NS(id=888))))
        players = {p["discord_id"]: p for p in f.q["blue"] + f.q["red"]}
        ns = dict(
            queue_locked=False,
            active_queue_type="open",
            asyncio=asyncio, player_queue=players,
            MAX_QUEUE_SIZE=10,
            queue_test_mode=False,
            queue_message_id=777, ready_check={"passed": True},
            check_current=lambda rc: True,
            riot=NS(enabled=lambda: False),
            pcl_ui=pcl_ui,
            stop_queue_expire_task=Mock(),
            update_queue_message=AsyncMock(),
            panel_ranks=AsyncMock(return_value={}),
            discord=discord,
            build_teams_embed=lambda **kw: discord.Embed(title="Teams"),
            MatchResultView=games()["MatchResultView"],
            post_generated_teams_to_match_history=AsyncMock(),
            find_balanced_teams=lambda p: (p[:5], p[5:], 0, 0, 0),
            open_betting_for_current_match=AsyncMock(),
            save_queue_snapshot=Mock(),
            voice_lobbies=voice,
            ROLES=["Top", "Jungle", "Mid", "ADC", "Support"],
        )
        load_bot(ns, "checkpoint_team_post", "generate_teams", "record_tournament_result", "resolve_tournament_result")
        await ns["generate_teams"](ctx)
        self.assertEqual(ns["voice_game"], dict(f.q["voice"], game_number=1))
        for p in players.values():
            p.update(primary_role="Mid", secondary_role="Top", third_role="Fill")
        caps = NS(
            teams=[list(range(101, 106)), list(range(106, 111))],
            captains=[101, 106],
            confirmed=[True, True],
            roster=players,
            assignments=[dict(zip(ns["ROLES"], ids)) for ids in (range(101, 106), range(106, 111))],
        )
        ns.update(active_queue_type="captains", captain_draft=caps, queue_locked=False, game_number=2)
        await ns["generate_teams"](ctx, caps)
        self.assertEqual(ns["voice_game"]["captains"], [101, 106])
        self.assertEqual(ns["voice_game"]["game_number"], 2)
        game = dict(
            code="fiction",
            status="pending",
            snapshot=dict(
                channel_id=52,
                guild_id=self.g.id,
                teams_message_id=888,
                blue=ns["last_blue_team"],
                red=ns["last_red_team"],
            ),
        )
        ns.update(
            riot=NS(pending_game=lambda: game),
            apply_result=AsyncMock(return_value=True),
            check_result_channel=AsyncMock(return_value=True),
            match_posts=NS(history=lambda guild: ctx.channel),
            result_lock=asyncio.Lock(),
            SimpleNamespace=NS,
            connect=MagicMock(),
            last_result_rollback={},
            bot=NS(get_guild=lambda _: self.g),
        )
        await ns["resolve_tournament_result"](game, "blue", "fictional")
        ns["apply_result"].assert_awaited_once()
        game["status"] = "completed"
        await ns["resolve_tournament_result"](game, "blue", "fictional")
        ns["apply_result"].assert_awaited_once()

    def concurrent(self):
        """Persist the signup and both voice records across fresh worker instances."""
        f = self.f
        first = f.q
        first["game_number"] = 1
        second = deepcopy(f.q)
        second.update(game_number=2, teams_message=889, queue_type="captains")
        second["voice"].update(id=889, mode="captains", captains=[201, 206], game_number=2)
        for side in access.SIDES:
            for p in second[side]:
                uid = p["discord_id"] + 100
                p["discord_id"] = uid
                self.g._add_member(
                    discord.Member(data=Server.member(uid, [43]), state=self.g._state, guild=self.g)
                )
        blank = dict(voice=None, locked=False, teams_message=None, queue_type="open", blue=[], red=[])

        def activate(primary, other=None):
            f.q = primary
            f.app.voice_game = primary["voice"]
            f.app.queue_locked = primary["locked"]
            f.app.last_teams_message_id = primary["teams_message"]
            f.app.active_queue_type = primary["queue_type"]
            f.app.last_blue_team, f.app.last_red_team = primary["blue"], primary["red"]
            f.app.other_game = other
            f.svc.checkpoint(primary["voice"], primary["locked"], primary["teams_message"])

        records = {}

        def save(game):
            f.save(game)
            records[game["id"]] = deepcopy(game)

        def insert(game):
            self.assertNotIn(game["id"], records)
            records[game["id"]] = deepcopy(game)
            return True

        def queue():
            return json.loads(json.dumps(dict(f.q, other_game=f.app.other_game)))

        f.db.config = AsyncMock(return_value=f.cfg)
        f.db.games = AsyncMock(
            side_effect=lambda: [deepcopy(r) for r in records.values() if r["phase"] != "completed"]
        )
        f.db.queue = AsyncMock(side_effect=queue)
        f.db.insert = AsyncMock(side_effect=insert)
        f.db.reserve = AsyncMock()
        f.db.save.side_effect = save

        @asynccontextmanager
        async def session(_):
            yield f.db

        clock = Mock(return_value=1000)
        self.enterContext(patch("voice_store.session", session))
        self.enterContext(patch("voice_lobbies.time", NS(time=clock)))
        activate(first)
        return NS(first=first, second=second, blank=blank, activate=activate, records=records, clock=clock)

    async def test_two_active_games_do_not_share_rooms_or_timers(self):
        f, pair = self.f, self.concurrent()
        await f.svc.tick(self.g, True)
        rooms = deepcopy(pair.records[888]["rooms"])
        self.assertEqual(self.g.get_channel(rooms["blue"]).name, "🔵 Blue Team • Game #1")
        pair.activate(pair.blank, pair.first)
        await f.svc.tick(self.g, True)
        self.assertEqual(f.svc.managed, set(rooms.values()))
        pair.clock.return_value = 1010
        pair.activate(pair.second, pair.first)
        await f.svc.tick(self.g, True)
        self.assertEqual(len(f.svc.managed), 4)
        self.assertEqual(pair.records[888]["rooms"], rooms)
        self.assertEqual(pair.records[888]["deadline"], 1060)
        self.assertEqual(pair.records[889]["deadline"], 1070)
        blue = self.g.get_channel(pair.records[889]["rooms"]["blue"])
        self.assertEqual(blue.name, "🔵 Blue Team • Game #2 • " + self.g.get_member(201).display_name)
        self.assertTrue(blue.permissions_for(self.g.get_member(101)).speak)
        self.assertFalse(blue.permissions_for(self.g.get_member(101)).stream)
        f.join(101, 50)
        f.join(201, 50)
        f.svc = f.bot.voice_service = voice.Service(f.bot, f.app)
        pair.clock.return_value = 1060
        await f.svc.tick(self.g)
        self.assertEqual(self.g._voice_states[101].channel.id, rooms["blue"])
        self.assertEqual(self.g._voice_states[201].channel.id, 50)
        pair.clock.return_value = 1070
        await f.svc.tick(self.g)
        self.assertEqual(self.g._voice_states[201].channel.id, blue.id)
        self.assertEqual(f.http.create_channel.await_count, 4)
        f.http.delete_channel.assert_not_awaited()

    async def test_both_swaps_publish_and_only_affected_players_cross_rooms(self):
        f, pair = self.f, self.concurrent()
        pair.activate(pair.second, pair.first)
        await f.svc.tick(self.g, True)
        first, second = pair.records[888]["rooms"], pair.records[889]["rooms"]
        f.join(101, first["blue"])
        f.join(202, second["blue"])
        f.join(203, second["blue"])
        self.pub.reset_mock()
        for game, position in ((pair.first, 0), (pair.second, 1)):
            blue, red = game["blue"], game["red"]
            blue[position], red[position] = red[position], blue[position]
            f.svc.swapped(game["voice"])
        await f.svc.tick(self.g, True)
        self.assertEqual(self.g._voice_states[101].channel.id, first["red"])
        self.assertEqual(self.g._voice_states[202].channel.id, second["red"])
        self.assertEqual(self.g._voice_states[203].channel.id, second["blue"])
        self.assertEqual({call.args[1]["id"] for call in self.pub.await_args_list}, {888, 889})
        self.assertEqual(f.http.create_channel.await_count, 4)
        f.http.delete_channel.assert_not_awaited()

    async def test_stale_signup_read_cannot_remove_existing_legacy_rooms(self):
        f, pair = self.f, self.concurrent()
        pair.first.pop("game_number")
        await f.svc.tick(self.g, True)
        original = deepcopy(pair.records[888]["rooms"])
        pair.activate(pair.blank, pair.first)
        queue = f.db.queue.side_effect
        f.db.queue.side_effect = lambda: pair.blank
        await f.svc.tick(self.g, True)
        self.assertEqual(pair.records[888]["phase"], "pending")
        f.db.queue.side_effect = queue
        pair.activate(pair.second, pair.first)
        await f.svc.tick(self.g, True)
        self.assertEqual(pair.records[888]["rooms"], original)
        self.assertEqual(self.g.get_channel(original["blue"]).name, "🔵 Blue Team")
        self.assertEqual(len(f.svc.managed), 4)
        f.http.delete_channel.assert_not_awaited()

    async def finish_one(self, ended):
        f, pair = self.f, self.concurrent()
        pair.activate(pair.second, pair.first)
        await f.svc.tick(self.g, True)
        active = 889 if ended == 888 else 888
        survivor = deepcopy(pair.records[active])
        f.join(101, pair.records[888]["rooms"]["blue"])
        f.join(201, pair.records[889]["rooms"]["blue"])
        if ended == 888:
            self.assertEqual(f.svc.result(pair.first["voice"]), 1015)
            pair.activate(pair.second)
        else:
            # The process stopped after the result committed, before result() was called.
            f.db.recorded.side_effect = lambda key: key == ended
            pair.activate(pair.blank, pair.first)
            f.svc = f.bot.voice_service = voice.Service(f.bot, f.app)
        await f.svc.tick(self.g, True)
        self.assertEqual(pair.records[ended]["deadline"], 1015)
        self.assertEqual(pair.records[ended]["phase"], "recall")
        pair.clock.return_value = 1015
        await f.svc.tick(self.g)
        self.assertEqual(pair.records[ended]["phase"], "completed")
        self.assertEqual(f.svc.managed, set(survivor["rooms"].values()))
        self.assertEqual(pair.records[active]["deadline"], survivor["deadline"])
        self.assertEqual(pair.records[active]["phase"], "pending")
        self.assertEqual(self.g._voice_states[101 if ended == 888 else 201].channel.id, 50)
        self.assertEqual(
            self.g._voice_states[201 if ended == 888 else 101].channel.id, survivor["rooms"]["blue"]
        )

    async def test_first_game_ending_leaves_second_voice_intact(self):
        await self.finish_one(888)

    async def test_second_game_ending_leaves_first_voice_intact_after_restart(self):
        await self.finish_one(889)

    async def test_second_game_failure_and_selected_repair_leave_first_intact(self):
        f, pair = self.f, self.concurrent()
        await f.svc.tick(self.g, True)
        rooms = deepcopy(pair.records[888]["rooms"])
        pair.activate(pair.second, pair.first)
        f.join(101, 50)
        pair.clock.return_value = 1060
        pair.second["red"].pop()
        await f.svc.tick(self.g, True)
        self.assertIn("889", f.svc.error)
        self.assertEqual(self.g._voice_states[101].channel.id, rooms["blue"])
        pair.second["red"].append(dict(discord_id=210))
        f.http.create_channel.side_effect = forbidden()
        await f.svc.tick(self.g, True)
        self.assertIn("VC-", pair.records[889]["error"])
        f.http.create_channel.side_effect = f.create
        await f.svc.act(self.g, 13, 2, "repair", 889, pair.records[889]["revision"], AsyncMock())
        self.assertEqual(len(f.svc.managed), 4)
        self.assertEqual(pair.records[888]["rooms"], rooms)
        self.assertEqual(pair.records[888]["phase"], "active")
        # A corrupt receipt on second must not let a reset touch a room owned by first.
        pair.records[889]["rooms"]["blue"] = rooms["blue"]
        error = await f.svc.act(self.g, 10, 3, "reset", 889, pair.records[889]["revision"], AsyncMock())
        self.assertIn("Conflicting channel IDs", error)
        f.http.delete_channel.assert_not_awaited()

    async def test_multiple_lobbies_require_explicit_target_even_with_stale_selection(self):
        f, pair = self.f, self.concurrent()
        pair.activate(pair.second, pair.first)
        await f.svc.tick(self.g, True)
        f.bot.staff_dashboard.authorize = AsyncMock()
        ctx = NS(author=self.g.get_member(10), guild=self.g, send=AsyncMock(), message=NS(id=42))
        for command in ("move", "recall", "repairvc"):
            await f.bot.get_command(command).callback(ctx)
            ctx.send.assert_awaited_with("Select an open game through !vclobby.")
        f.db.reserve.assert_not_awaited()

        async def panel(target=None):
            page = Page(f.bot.staff_dashboard, self.g, 13, controls.MODULE, setup=True)
            await controls.management(page, interaction(13), target)
            wire(page.layout)
            return str(page.layout.to_components())

        chooser = await panel()
        self.assertIn("Open lobby", chooser)
        self.assertIn("Game #1 · 888", chooser)
        self.assertIn("Game #2 · 889", chooser)
        self.assertNotIn("Voice controls", chooser)
        self.assertIn("Voice controls", await panel(888))
        revision = pair.records[888]["revision"]
        await f.svc.act(self.g, 10, 3, "reset", 888, revision, AsyncMock())
        pair.activate(pair.second)
        self.assertNotIn("Voice controls", await panel(888))
        with self.assertRaisesRegex(access.Issue, "Lobby changed"):
            await f.svc.act(self.g, 10, 4, "recall", 888, revision, AsyncMock())
        self.assertEqual(f.svc.managed, set(pair.records[889]["rooms"].values()))

    async def test_no_deletion_from_uncertain_creation_or_missing_queue(self):
        f = self.f
        self.game["intent"]["blue"] = "missing"

        async def empty(*args, **kwargs):
            if False:
                yield

        with patch.object(discord.Guild, "audit_logs", empty):
            await f.lobby().run(f.q)
            f.http.create_channel.assert_not_called()
        self.game["intent"].clear()
        await self.step()
        self.assertIn("queue snapshot", await f.lobby().run({}))
        f.http.delete_channel.assert_not_called()

    async def test_room_capacity_full_general_and_bypass(self):
        f = self.f
        for uid in range(200, 249):
            f.channel(uid, 2, name="Other", parent_id=51)
        with self.assertRaisesRegex(access.Issue, "capacity"):
            access.validate(f.bot, self.g, f.cfg, f.app.STAFF_ROLE_NAMES)
        f.delete(248)
        await self.step()
        f.edit(50, user_limit=1)
        f.join(12, 50)
        f.join(101, 61)
        await f.lobby().run(f.q, "reset")
        f.http.delete_channel.assert_not_called()
        f.http.edit_member.assert_not_called()


def load_bot(ns, *names):
    import ast
    from pathlib import Path

    tree = ast.parse(Path("bot.py").read_text(encoding="utf8"))
    nodes = [n for n in tree.body if getattr(n, "name", None) in names]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "bot.py", "exec"), ns)


real_publish = voice.publish
