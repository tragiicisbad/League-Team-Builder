"""Synthetic Discord guild and wire-level component checks."""

import asyncio
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import discord
from discord.ext import commands

import suggestion_delivery as delivery
import suggestion_store as db
import suggestions as ui

CFG = {
    "panel": 10,
    "staff": 11,
    "public": 12,
    "verified": 20,
    "admin": 21,
    "moderator": 22,
    "cooldown": 0,
    "revision": 0,
    "enabled": True,
}
APP = NS(
    membership_guild_id=lambda: 1,
    is_admin_member=lambda m: any(r.id in (21, 22) for r in m.roles),
)


class Channel:
    def __init__(self, guild, cid):
        self.guild = guild
        self.id = cid
        self.name = "proposed-changes"
        self.type = discord.ChannelType.text
        self.messages = {}
        self.overwrites = {}
        self.sent_mentions = []
        self.edited_mentions = []
        self.can_mention = True
        self.lost = False
        self.private = cid == 11
        self.polls = True
        self.counter = 0

    def permissions_for(self, m):
        p = discord.Permissions.all()
        p.mention_everyone = self.can_mention
        p.send_polls = self.polls
        if self.private and m.id not in (21, 22, 99):
            p.view_channel = False
        return p

    async def fetch_message(self, mid):
        if mid not in self.messages:
            raise discord.NotFound(NS(status=404, reason="missing"), {"code": 10008})
        return self.messages[mid]

    async def history(self, **kw):
        for m in self.messages.values():
            yield m

    async def send(self, content="", *, view=None, poll=None, allowed_mentions, **kw):
        assert allowed_mentions.to_dict()["parse"] == []
        self.sent_mentions.append(allowed_mentions.to_dict())
        if not self.private:
            assert allowed_mentions.to_dict() == {"parse": []}
        self.counter += 1
        mid = self.id * 100 + self.counter
        now = discord.utils.utcnow()
        if poll:
            assert [a.text for a in poll.answers] == ["Yes", "No"]
            assert not poll.multiple and poll.duration.total_seconds() == 86400
            poll = NS(expires_at=now + poll.duration, total_votes=2)
        m = NS(
            channel=self,
            id=mid,
            author=self.guild.me,
            created_at=now,
            content=content,
            poll=poll,
            embeds=[],
            components=[],
            attachments=kw.get("files", []),
        )

        async def edit(view, **kw):
            m.attachments = kw.get("attachments", m.attachments)
            if m.components:
                self.edited_mentions.append(kw["allowed_mentions"].to_dict())
                assert self.edited_mentions[-1] == {"parse": []}
            assert view.total_children_count <= 40 and view.content_length() <= 4000
            m.components = [
                discord.components._component_factory(c) for c in view.to_components()
            ]
            return m

        m.edit = edit
        if view:
            await edit(view)
        self.messages[mid] = m
        if self.lost:
            self.lost = False
            raise TimeoutError
        return m


class Guild:
    id = 1
    owner_id = 999
    me = NS(id=99)

    def __init__(self):
        self.roles = [
            NS(
                id=i,
                name=n,
                mentionable=False,
                permissions=discord.Permissions.none(),
                is_bot_managed=lambda: False,
            )
            for i, n in [
                (1, "everyone"),
                (20, "Verified"),
                (21, "Admin"),
                (22, "Moderator"),
            ]
        ]
        self.channels = {c: Channel(self, c) for c in (10, 11, 12)}

    async def fetch_channel(self, cid):
        return self.channels[cid]

    def get_role(self, rid):
        return discord.utils.get(self.roles, id=rid)

    def member(self, rid, native=False):
        return NS(
            id=rid,
            bot=False,
            guild=self,
            roles=[self.get_role(rid)],
            guild_permissions=NS(administrator=native),
        )


def raw(counts, final=True):
    return {
        "poll": {
            "answers": [
                {"answer_id": i, "poll_media": {"text": t}}
                for i, t in enumerate(["Yes", "No"], 1)
            ],
            "results": {
                "is_finalized": final,
                "answer_counts": [
                    {"id": i, "count": c} for i, c in enumerate(counts, 1)
                ],
            },
        }
    }


class Tests(unittest.IsolatedAsyncioTestCase):
    def test_access(self):
        guild = Guild()
        for role, action in [
            (20, "submit"),
            (22, "deny"),
            (22, "results"),
            (21, "results"),
            (21, "approve"),
            (21, "veto"),
            (21, "accept"),
        ]:
            ui.allow(APP, guild.member(role), CFG, action)
        ui.allow(APP, guild.member(1, True), CFG, "setup")
        for role, action in [
            (1, "submit"),
            (20, "approve"),
            (20, "results"),
            (22, "veto"),
            (22, "setup"),
            (22, "accept"),
            (22, "implement"),
        ]:
            with self.assertRaises(db.Invalid):
                ui.allow(APP, guild.member(role), CFG, action)
        with self.assertRaises(db.Invalid):
            ui.allow(APP, guild.member(20), dict(CFG, enabled=False), "submit")

    def test_tally(self):
        for counts, status in [
            ([10, 9], db.FINAL),
            ([2, 3], "COMMUNITY_REJECTED"),
            ([1, 1], "INCONCLUSIVE"),
            ([], "INCONCLUSIVE"),
            ([1], db.FINAL),
        ]:
            self.assertEqual(db.result(*delivery.tally(raw(counts))), status)
        for data in (
            {},
            raw([], False),
            raw([-1]),
            {"poll": {"results": {"is_finalized": True}}},
        ):
            with self.assertRaises(db.Invalid):
                delivery.tally(data)

    async def test_channels(self):
        guild = Guild()
        self.assertIn("Shared", await delivery.diagnose(guild, CFG))
        guild.channels[12].name = "announcements"
        with self.assertRaises(db.Invalid):
            await delivery.diagnose(guild, CFG)
        guild.channels[12].name = "proposed-changes"
        guild.channels[12].type = discord.ChannelType.news
        self.assertIn("Shared", await delivery.diagnose(guild, CFG))
        guild.channels[11].private = False
        with self.assertRaises(db.Invalid):
            await delivery.diagnose(guild, CFG)

    async def test_initial_review_only(self):
        guild = Guild()
        ch = guild.channels[11]
        attack = (
            "<@&21> <@&22> <@&123456789123456789> <@123456789123456789> @everyone @here"
        )
        row = {
            "num": 1,
            "title": attack,
            "display": attack,
            "details": attack,
            "delivery": {"notify": ["test", 1]},
            "approvals": [],
            "denials": 0,
            "status": db.PENDING,
            "deadline": None,
            "closed": None,
        }
        with (
            patch.object(db, "checkpoint"),
            patch.object(db, "take_notification", return_value=True) as take,
        ):
            await delivery.reconcile(guild, CFG, row)
            self.assertEqual(ch.sent_mentions, [{"parse": [], "roles": [21, 22]}])
            message = next(iter(ch.messages.values()))
            text = message.components[0].children[0].content
            self.assertTrue(text.startswith("<@&21> <@&22>\n\n## "))
            for token in ("<@", "@everyone", "@here"):
                self.assertNotIn(token, text.split("\n", 1)[1])
            row["approvals"] = [42]
            await delivery.reconcile(guild, CFG, row)
            row.update(approvals=[], denials=1)
            await delivery.reconcile(guild, CFG, row)
            row.update(status="STAFF_REJECTED")
            await delivery.reconcile(guild, CFG, row)
            self.assertEqual(ch.edited_mentions, [{"parse": []}] * 3)
            ch.messages.clear()
            await delivery.reconcile(guild, CFG, row)
            self.assertEqual(ch.sent_mentions[-1], {"parse": []})
            new_log = guild.channels[13] = Channel(guild, 13)
            new_log.private = True
            ch.messages.clear()
            await delivery.reconcile(guild, dict(CFG, staff=13), row)
            self.assertEqual(new_log.sent_mentions, [{"parse": []}])
            take.assert_called_once()

    async def test_legacy_retry_and_permission_warning(self):
        guild = Guild()
        ch = guild.channels[11]
        ch.can_mention = False
        guild.get_role(21).mentionable = True
        self.assertIn("cannot notify Moderator", await delivery.diagnose(guild, CFG))
        row = {
            "num": 2,
            "title": "New",
            "display": "Player",
            "details": "Idea",
            "delivery": {},
            "approvals": [],
            "denials": 0,
            "status": db.PENDING,
            "deadline": None,
            "closed": None,
        }
        with (
            patch.object(db, "checkpoint"),
            patch.object(db, "take_notification", return_value=True) as take,
        ):
            await delivery.reconcile(guild, CFG, row)
            take.assert_not_called()
            row.update(num=3, delivery={"notify": ["test", 1]})
            ch.lost = True
            with self.assertRaises(TimeoutError):
                await delivery.reconcile(guild, CFG, row)
            await delivery.reconcile(guild, CFG, row)
            self.assertEqual(len(ch.messages), 2)
            self.assertEqual(
                ch.sent_mentions, [{"parse": []}, {"parse": [], "roles": [21, 22]}]
            )
            ch.messages.clear()
            row["delivery"].pop("review")
            row["delivery"]["review_intent"] = discord.utils.utcnow().timestamp()
            await delivery.reconcile(guild, CFG, row)
            self.assertEqual(ch.sent_mentions[-1], {"parse": []})
            take.assert_called_once()
        guild.get_role(22).mentionable = True
        self.assertNotIn("cannot notify", await delivery.diagnose(guild, CFG))

    async def test_components_and_registry(self):
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        dash = NS(app=APP, bot=bot, routes={})
        ui.install(dash)
        svc = bot.suggestions
        svc.worker = AsyncMock(side_effect=asyncio.Event().wait)
        await svc.ready()
        await svc.ready()
        self.assertEqual(len(bot.persistent_views), 1)
        self.assertIn("Suggestions", dash.routes)
        view = delivery.card("demo", "private", ["approve", "veto"])
        (root,) = view.to_components()
        self.assertEqual(root["type"], 17)
        self.assertTrue(view.is_persistent())
        guild = Guild()
        svc.cache[1] = CFG
        response = NS(send_modal=AsyncMock(), defer=AsyncMock(), is_done=lambda: False)
        i = NS(
            data={},
            message=NS(id=10),
            id=3,
            user=guild.member(21),
            guild_id=1,
            response=response,
        )
        cid = root["components"][1]["components"][1]["custom_id"]
        bot._connection._view_store.dispatch_view(2, cid, i)
        await asyncio.sleep(0.02)
        response.send_modal.assert_awaited_once()
        response.defer.assert_not_called()
        svc.task.cancel()
        await bot.close()

    async def test_private_ballot(self):
        from datetime import timedelta

        guild = Guild()
        member = guild.member(20)
        svc = ui.Suggestions(NS(app=APP, bot=NS()))
        svc.guard = AsyncMock(return_value=(dict(CFG, revision=1), member))
        i = NS(
            id=44,
            guild_id=1,
            channel_id=12,
            channel=guild.channels[12],
            message=NS(id=888),
            user=member,
            response=NS(defer=AsyncMock()),
            edit_original_response=AsyncMock(),
            data={},
        )
        row = {
            "num": 1,
            "status": db.ACTIVE,
            "delivery": {"mode": "panel"},
            "title": "New idea",
            "display": "Member",
            "details": "Details",
            "deadline": discord.utils.utcnow() + timedelta(hours=1),
        }
        rows = [dict(row, num=n, title="*" * 80) for n in range(1, 16)]
        panel = delivery.board_view(1, rows)
        self.assertLessEqual(panel.content_length(), 4000)
        self.assertNotIn("Details", str(panel.to_components()))
        board = {"delivery": {"board": 888, "board_channel": 12}}
        with (
            patch.object(db, "read", side_effect=lambda g, n: row if n else board),
            patch.object(db, "proposals", return_value=rows),
            patch.object(db, "act") as act,
        ):
            await svc.public("browse", i)
            i.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)

            def controls():
                return [
                    c
                    for c in i.edit_original_response.await_args.kwargs[
                        "view"
                    ].walk_children()
                    if isinstance(c, (discord.ui.Button, discord.ui.Select))
                ]

            menu, forward = controls()
            self.assertEqual(len(menu.options), 12)
            await forward.callback(i)
            self.assertEqual(len(controls()[0].options), 3)
            i.data = {"values": ["1"]}
            i.app_permissions = discord.Permissions.all()
            await menu.callback(i)
            self.assertEqual(len(i.edit_original_response.await_args.kwargs["attachments"]), 1)
            yes, no, _back = controls()
            await yes.callback(i)
            act.assert_called_once_with(1, 1, 20, "yes", 1, 44, mid=888)
            await no.callback(i)
            self.assertEqual(act.call_args.args[3], "no")
            await controls()[-1].callback(i)
            self.assertEqual(i.edit_original_response.await_args.kwargs["attachments"], [])

    async def test_private_pages(self):
        s = ui.Session(NS(), 1, True)
        s.draft = CFG.copy()
        view = await s.setup(NS(guild=Guild()), "roles", "")
        self.assertEqual(
            sum(isinstance(c, discord.ui.RoleSelect) for c in view.walk_children()), 3
        )
        with (
            patch.object(db, "summary", return_value={}),
            patch.object(db, "browse", return_value=[]),
        ):
            s.service = NS(summary=AsyncMock(return_value={}))
            view = await s.listing(1)
            self.assertLessEqual(view.total_children_count, 40)
            self.assertEqual(len(view.to_components()), 1)

    async def test_ack_before_member_or_storage(self):
        response = NS(defer=AsyncMock(), is_done=lambda: True)
        i = NS(response=response, id=4, user=NS(id=1), followup=NS(send=AsyncMock()))
        svc = ui.Suggestions(NS(app=APP, bot=None))

        async def check(*a):
            response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
            raise db.Invalid("Denied")

        svc.guard = check
        await svc.commit("approve", 10, 1, i)
        i.followup.send.assert_awaited_once()

    async def test_revocation_between_modal_and_commit(self):
        guild = Guild()
        svc = ui.Suggestions(NS(app=APP, bot=None))
        svc.cache[1] = CFG
        response = NS(defer=AsyncMock(), send_modal=AsyncMock(), is_done=lambda: True)
        i = NS(
            message=NS(id=12),
            id=5,
            user=guild.member(21),
            guild=guild,
            guild_id=1,
            response=response,
            followup=NS(send=AsyncMock()),
        )
        guild.fetch_member = AsyncMock(return_value=guild.member(20))
        with (
            patch.object(db, "settings", return_value=CFG),
            patch.object(db, "act") as act,
        ):
            await svc.public("veto", i)
            modal = response.send_modal.await_args.args[0]
            await modal.on_submit(i)
            act.assert_not_called()
            i.followup.send.assert_awaited_once()
            self.assertTrue(i.followup.send.await_args.kwargs["ephemeral"])

    async def test_member_attribution_and_receipt(self):
        guild = Guild()
        svc = ui.Suggestions(NS(app=APP, bot=None))
        member = guild.member(20)
        member.display_name = "User @here"
        guild.fetch_member = AsyncMock(return_value=member)
        response = NS(defer=AsyncMock(), is_done=lambda: True)
        i = NS(
            id=5,
            user=member,
            guild=guild,
            guild_id=1,
            response=response,
            edit_original_response=AsyncMock(),
        )
        with (
            patch.object(db, "settings", return_value=CFG),
            patch.object(db, "submit", return_value=12) as submit,
        ):
            await svc.commit("submit", 100, 20, i, "Idea", "Details")
            submit.assert_called_once_with(
                1, 20, "User @here", "Idea", "Details", 0, 100, 5
            )
            self.assertIn(
                "PCL-012", i.edit_original_response.await_args.kwargs["content"]
            )
            self.assertEqual(
                i.edit_original_response.await_args.kwargs[
                    "allowed_mentions"
                ].to_dict(),
                {"parse": []},
            )
            self.assertTrue(svc.wake.is_set())

    async def test_backlog_filter_and_history(self):
        svc = NS(summary=AsyncMock(return_value={"APPROVED": 8}))
        session = ui.Session(svc, 21)
        session.filter = "APPROVED"
        rows = [
            {"num": n, "title": "a" * 80, "status": "APPROVED"} for n in range(1, 8)
        ]
        with patch.object(db, "browse", return_value=rows) as query:
            view = await session.listing(1)
            query.assert_called_once_with(1, "APPROVED", "", 0)
            self.assertIn(
                "Next",
                [
                    c.label
                    for c in view.walk_children()
                    if isinstance(c, discord.ui.Button)
                ],
            )
        row = dict(
            rows[0],
            delivery={},
            guild=1,
            display="Fictional",
            details="*" * 700,
            approvals=[1, 2, 3],
            denials=2,
            deadline=None,
            error=None,
        )
        event = {
            "actor": 1,
            "at": discord.utils.utcnow(),
            "action": "note",
            "note": "*" * 400,
        }
        session.num = 1
        with (
            patch.object(db, "read", return_value=row),
            patch.object(db, "browse", return_value=[event] * 7),
        ):
            view = await session.detail(1)
            self.assertLessEqual(view.content_length(), 4000)
            self.assertLessEqual(view.total_children_count, 40)
            self.assertIn(
                "Confirm implemented",
                [
                    c.label
                    for c in view.walk_children()
                    if isinstance(c, discord.ui.Button)
                ],
            )

    async def test_no_public_staff_data_or_mentions(self):
        r = {
            "title": "*" * 80,
            "display": "@everyone",
            "details": "@" * 700,
            "approvals": [123],
            "denials": 2,
            "delivery": {},
            "num": 9,
            "status": db.PENDING,
            "deadline": None,
        }
        text = delivery.submission(r)
        self.assertNotIn("@everyone", text)
        self.assertNotIn("123", text)
        self.assertLess(len(text + delivery.heading(r)), 2000)
        self.assertIn("<@123>", delivery.review(r))


class ProposalAlerts(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.me = NS(id=3, guild_permissions=NS(manage_roles=True))
        self.member = NS(bot=False, add_roles=AsyncMock(), remove_roles=AsyncMock())
        self.role = NS(id=123, name=delivery.ALERT_NAME, permissions=discord.Permissions.none(),
                       is_assignable=lambda: True, managed=False, mention="<@&123>",
                       mentionable=False, is_default=lambda: False)
        self.verified = NS(id=20, name="Verified", mention="<@&20>", mentionable=False,
                           is_default=lambda: False)
        self.ch = NS(name="proposed-changes", id=12, send=AsyncMock(),
                     permissions_for=lambda _: discord.Permissions.all())
        self.post = NS(id=55, author=self.me, channel=self.ch, jump_url="https://discord.com/channels/1/12/55",
                       reactions=[], add_reaction=AsyncMock(), pin=AsyncMock(), pinned=False)
        self.guild = NS(id=1, me=self.me, channels=[], get_channel=lambda _: self.ch,
                        get_role={20:self.verified,123:self.role}.get, fetch_roles=AsyncMock(return_value=[]),
                        create_role=AsyncMock(return_value=self.role), fetch_member=AsyncMock(return_value=self.member))
        self.service = NS(bot=NS(get_guild=lambda _:self.guild), alert_lock=asyncio.Lock())
        self.state = dict(role_id=123, channel_id=12, post_id=55, launched=True)
        self.enterContext(patch.object(db, "settings", return_value=CFG))
        self.saved = self.enterContext(patch.object(db, "subscription", return_value=self.state))
        self.bind = self.enterContext(patch.object(db, "bind_alerts"))
        self.claim = self.enterContext(patch.object(db, "claim_alert", return_value=[]))

    async def test_chart_hides_identities_and_handles_edges(self):
        for yes, no, label in [(0,0,"No votes yet"), (1,1,"Tied"), (2,1,"Yes 67%"),
                               (0,4,"No 100%"), (100,101,"No leads")]:
            row = dict(num=9,title="Idea",deadline=discord.utils.utcnow(),yes=yes,no=no,
                       approvals=[99999],display="Hidden",actors=["Private"])
            card = delivery.board_view(1,[row],True)
            content = str(card.to_components())
            self.assertIn(label,content)
            for secret in ("99999","Hidden","Private"):
                self.assertNotIn(secret,content)
        row["title"]="*"*80
        self.assertLessEqual(delivery.board_view(1,[row]*15,True).content_length(),4000)

    async def test_initial_ping_then_restart_and_new_ballot(self):
        self.saved.side_effect = [None,self.state,self.state]
        self.claim.side_effect = [True,[],[13]]
        await delivery.sync_alerts(self.guild,CFG,self.post)
        self.guild.create_role.assert_awaited_once()
        self.assertFalse(self.guild.create_role.await_args.kwargs["permissions"].value)
        self.post.add_reaction.assert_awaited_once_with("🔔")
        self.post.pin.assert_awaited_once()
        self.post.pinned=True
        self.post.reactions=[NS(emoji="🔔",me=True)]
        for _ in range(2):
            await delivery.sync_alerts(self.guild,CFG,self.post)
        self.assertEqual(self.ch.send.await_count,2)
        for call, role in zip(self.ch.send.await_args_list,[20,123]):
            self.assertEqual(call.kwargs["allowed_mentions"].to_dict(), {"roles":[role],"parse":[]})
        self.assertIn("PCL-013",self.ch.send.await_args.args[0])

    async def test_reaction_scope_and_no_privileged_roles(self):
        event = NS(guild_id=1,user_id=8,message_id=56,channel_id=12,emoji="🔔")
        with patch.object(delivery,"production",return_value=True):
            await delivery.reaction(self.service,event,True)
            self.member.add_roles.assert_not_awaited()
            event.message_id=55
            await delivery.reaction(self.service,event,True)
            await delivery.reaction(self.service,event,False)
            self.role.permissions.administrator=True
            await delivery.reaction(self.service,event,True)
            self.member.add_roles.assert_awaited_once()
            self.member.remove_roles.assert_awaited_once()

    async def test_no_ping_if_pin_fails_or_wrong_permissions(self):
        self.post.pin.side_effect=TimeoutError()
        with self.assertRaises(TimeoutError):
            await delivery.sync_alerts(self.guild,CFG,self.post)
        self.claim.assert_not_called()
        self.ch.send.assert_not_awaited()

    async def test_chart_refresh_and_cleanup(self):
        guild = Guild()
        ch = guild.channels[12]
        r = dict(num=0, delivery={})
        rows = [dict(num=9, title="Proposal", deadline=discord.utils.utcnow()+delivery.timedelta(hours=2),
                     yes=3, no=1, actors=["private-user"])]
        async def sync():
            return await delivery.sync_message(guild, CFG, r, "board",
                delivery.board_view(1, rows), board_rows=rows)
        with patch.object(db, "checkpoint"):
            msg = await sync()
            first = msg.attachments[0]
            self.assertTrue(first.fp.read().startswith(bytes.fromhex("89504e47")))
            self.assertNotIn("private-user", str(msg.components))
            await sync()
            self.assertEqual(ch.edited_mentions, [])
            rows[0].update(yes=2, no=2)
            self.assertIs(await sync(), msg)
            self.assertNotEqual(first.filename, msg.attachments[0].filename)
            self.assertEqual(len(msg.attachments), 1)
            rows.clear()
            await sync()
            self.assertEqual(msg.attachments, [])
            self.assertEqual(ch.counter, 1)

    async def test_chart_fallback(self):
        guild = Guild()
        rows = [dict(num=2, title="Proposal", deadline=discord.utils.utcnow(), yes=1, no=4)]
        with patch.object(db, "checkpoint"), patch.object(delivery.suggestion_chart, "render",
                side_effect=OSError()), self.assertLogs(level="ERROR"):
            msg = await delivery.sync_message(guild, CFG, dict(num=0, delivery={}), "board",
                delivery.board_view(1, rows), board_rows=rows)
        self.assertIn("No 80%", delivery.pcl_ui.text(msg))
        self.assertFalse(msg.attachments)
