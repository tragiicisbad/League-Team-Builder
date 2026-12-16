import unittest
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

import discord

import dev_hour as ui
import dev_hour_store as db
from staff_dashboard_views import Page, Denied

NOW = datetime(2026, 3, 1, 23, tzinfo=timezone.utc)


def config():
    state = db.defaults()
    db.change(state, NOW, "configure", (12, "Sunday", "18:00", "America/New_York", None), 1)
    return state


def note(s, kind="Feature", when=NOW):
    db.change(s, when, "add", ("queue", None, kind, "Role records", "Cole"), 1)


class Scheduling(unittest.TestCase):
    def test_default_spring_and_fall(self):
        s = config()
        self.assertEqual(s["due"], (NOW + timedelta(hours=167)).timestamp())
        fall = datetime(2026, 10, 25, 22, tzinfo=timezone.utc)
        self.assertEqual(db.next_slot(fall, "Sunday", "18:00", s["zone"]),
                         (fall + timedelta(hours=169)).timestamp())
        with self.assertRaises(Denied):
            db.next_slot(fall, "Friday", "25:03", "Mars/PCL")

    def test_missed_schedule_hold_edit_approve(self):
        s = config()
        note(s)
        db.advance(s, NOW + timedelta(days=8))
        note(s, "Fix", NOW + timedelta(days=9))
        later = NOW + timedelta(days=24)
        db.advance(s, later)
        self.assertEqual(len(s["queue"]), 1)
        self.assertIn("v0.1.0", db.digest(s))
        db.change(s, later, "edit", ("draft", 0, "Overhaul", "Weekly results", "Team"), 2)
        self.assertIn("v1.0.0", db.digest(s))
        db.change(s, later, "approve", (), 2)
        db.advance(s, later)
        self.assertIn("v1.0.1", db.digest(s))
        db.change(s, later, "remove", ("draft", 0), 2)
        with self.assertRaises(Denied):
            db.change(s, later, "approve", (), 2)

    def test_disabled_and_empty_weeks(self):
        s = config()
        db.advance(s, NOW + timedelta(days=19))
        self.assertFalse(s["draft"])
        db.change(s, NOW, "disable", (), 1)
        with self.assertRaises(Denied):
            note(s)
        self.assertFalse(s["active"])

    def test_buttons_follow_approved_changes(self):
        s = config()
        args = ("queue", None, "Feature", "Try it", "Team")
        with self.assertRaises(Denied):
            db.change(s, NOW, "add", (*args, "https://example.com"), 1)
        db.change(s, NOW, "add", (*args, "profile, Leaderboard, profile"), 1)
        note(s)
        s["queue"][1].pop()  # Legacy entry
        db.advance(s, NOW + timedelta(days=8))
        self.assertIn("✨ Features", db.digest(s))
        self.assertEqual(db.shortcuts(s), ["leaderboard", "profile"])
        db.change(s, NOW + timedelta(days=8), "edit", ("draft", 0, *args[2:], ""), 1)
        self.assertEqual(db.shortcuts(s), [])

    def test_public_projection(self):
        r = dict(num=8, title="@everyone <@123>", yes=6, no=4, channel=22, poll=33,
                 status=db.FINAL, outcome="PASSED", note="private", actor=456)
        body = db.poll_body(1, r)
        for text in ("private", "456", "@", "<"):
            self.assertNotIn(text, body)
        for text in ("Awaiting Admin review", "6", "4", "channels/1/22/33"):
            self.assertIn(text, body)
        for changes in (dict(yes=None), dict(no=None), dict(yes=4), dict(yes=2),
                        dict(status="COMMUNITY_VOTING"), dict(outcome=None), dict(poll=None)):
            self.assertIsNone(db.poll_body(1, dict(r, **changes)))


class Delivery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.perms = NS(view_channel=True, send_messages=True, embed_links=True,
                        read_message_history=True, mention_everyone=True)
        self.role = NS(id=9, mention="<@&9>", managed=False, is_default=lambda: False,
                       permissions=discord.Permissions.none(), mentionable=False)
        self.guild = NS(id=1, me=NS(id=42), get_role=lambda _: self.role)
        self.channel = NS(id=12, name="dev-hour", guild=self.guild, type=discord.ChannelType.text,
                          permissions_for=lambda _: self.perms, send=AsyncMock(return_value=NS(id=55)))
        self.guild.fetch_channel = AsyncMock(return_value=self.channel)
        self.row = dict(guild=1, key="poll-7", message=None, channel=12, body="## Community vote passed · PCL-007\nAwaiting Admin review",
                        ping=9, created=NOW, attempted=False)

    async def test_mention_and_recovery_then_edit(self):
        row = self.row
        self.assertEqual(await ui.deliver(self.guild, row), 55)
        sent = self.channel.send.call_args.kwargs
        self.assertEqual(sent["allowed_mentions"].to_dict()["roles"], [9])
        self.assertEqual(sent["allowed_mentions"].to_dict()["parse"], [])
        self.assertIsNone(sent["embed"].footer.text)
        self.assertIsNone(sent["view"])
        msg = NS(id=55, author=self.guild.me, embeds=[sent["embed"]], edit=AsyncMock())

        async def history(**kwargs):
            yield msg

        self.channel.history = history
        row["attempted"] = True
        self.assertEqual(await ui.deliver(self.guild, row), 55)
        self.channel.send.assert_awaited_once()
        msg.edit.assert_not_called()
        self.channel.fetch_message = AsyncMock(return_value=msg)
        row.update(message=55, body=row["body"].replace("Awaiting Admin review", "Approved by Admin"))
        self.assertEqual(await ui.deliver(self.guild, row), 55)
        self.assertEqual(msg.edit.call_args.kwargs["allowed_mentions"].to_dict()["parse"], [])
        self.assertIsNone(msg.edit.call_args.kwargs["embed"].footer.text)
        with self.assertRaises(Denied):
            await ui.deliver(self.guild, dict(row, body="## Another result"))
        msg.author = NS(id=99)
        with self.assertRaises(Denied):
            await ui.deliver(self.guild, row)

    async def test_verified_consolidation_and_interrupted_cleanup(self):
        notes = dict(db.parse_notes(db.Path(db.__file__).with_name("team").joinpath("CHANGELOG.md").read_text(encoding="utf-8")))
        changes = [notes[key][0] for key in db.ORIGINAL_PANELS]
        messages = {}
        rows = []
        for i, item in enumerate(changes, 2):
            original = db.digest(dict(config(), season_patch=i-1, draft=[item]))
            messages[i] = NS(id=i, author=self.guild.me, components=[], attachments=[], content="",
                             embeds=[discord.Embed(description=original)], edit=AsyncMock(), delete=AsyncMock())
            rows.append(dict(message=i, body=original))
        combined = db.digest(dict(config(), season_patch=1, draft=changes))
        row = dict(self.row | rows[0], status="automatic", key="digest-0.2.0",
                   credit_body=combined, merge_sources=rows[1:])
        self.channel.fetch_message = AsyncMock(side_effect=messages.__getitem__)
        target = messages[2]
        with patch.object(db, "FIRST_RECAP", (1, 12, 99)):
            messages[4].author = NS(id=100)
            with self.assertRaises(Denied):
                await ui.deliver(self.guild, row)
            target.edit.assert_not_called()
            messages[4].author = self.guild.me
            # Simulate a successful edit response but a failed read-back.
            with self.assertRaises(Denied):
                await ui.deliver(self.guild, row)
            messages[3].delete.assert_not_called()
            messages[4].delete.assert_not_called()
            target.edit.assert_awaited_once()
            self.assertEqual(target.edit.await_args.kwargs["allowed_mentions"].to_dict()["parse"], [])
            target.embeds = [target.edit.await_args.kwargs["embed"]]
            self.assertEqual(target.embeds[0].description, combined)
            messages[4].delete.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                await ui.deliver(self.guild, row)
            messages[3].delete.assert_awaited_once()
            def fetch(mid):
                if mid == 3:
                    raise discord.NotFound(NS(status=404, reason="missing"), {"code": 10008})
                return messages[mid]
            messages[4].delete.side_effect = None
            self.channel.fetch_message.side_effect = fetch
            self.assertEqual(await ui.deliver(self.guild, row), 2)
            target.edit.assert_awaited_once()
            self.assertEqual(messages[4].delete.await_count, 2)
            self.channel.send.assert_not_awaited()

    async def test_credit_edit_preserves_message_and_recovers(self):
        original = discord.Embed(description=db.SEASON_START).set_footer(text="Original")
        msg = NS(id=55, author=self.guild.me, embeds=[original], edit=AsyncMock())
        self.channel.fetch_message = AsyncMock(return_value=msg)
        row = dict(self.row, key="digest-s2-1", status="automatic", message=55,
                   body=db.SEASON_START, credit_body=db.credited_recap())
        self.assertEqual(await ui.deliver(self.guild, row), 55)
        args = msg.edit.await_args.kwargs
        self.assertEqual(set(args), {"embed", "allowed_mentions"})
        self.assertEqual(args["allowed_mentions"].to_dict()["parse"], [])
        self.assertEqual(args["embed"].footer.text, "Original")
        self.assertEqual(args["embed"].description, db.credited_recap())
        msg.embeds = [args["embed"]]
        self.assertEqual(await ui.deliver(self.guild, row), 55)
        msg.edit.assert_awaited_once()
        msg.embeds = [discord.Embed(description=db.SEASON_START + " changed")]
        with self.assertRaises(Denied):
            await ui.deliver(self.guild, row)
        msg.embeds = [original]
        msg.author = NS(id=123)
        with self.assertRaises(Denied):
            await ui.deliver(self.guild, row)
        for invalid in (dict(row, message=None), dict(row, status="approved"), dict(row, key="poll-1")):
            with self.assertRaises(Denied):
                await ui.deliver(self.guild, invalid)
        msg.edit.assert_awaited_once()
        self.channel.send.assert_not_awaited()

    async def test_only_retire_original_after_verified_repost(self):
        old = NS(author=self.guild.me, embeds=[discord.Embed(description="## PCL patch notes · v0.1.0")],
                 delete=AsyncMock())
        new = NS(author=self.guild.me, embeds=[discord.Embed(description=db.SEASON_START)])
        self.channel.fetch_message = AsyncMock(side_effect={55: old, 56: new}.__getitem__)
        with patch.object(db, "FIRST_RECAP", (1, 12, 55)):
            await ui.retire_original(self.guild, self.row, 56)
            self.channel.fetch_message.assert_not_called()
            row = dict(self.row, key="digest-s2-1")
            await ui.retire_original(self.guild, row, 55)
            old.delete.assert_not_awaited()
            old.author = NS(id=7)
            with self.assertRaises(ui.Denied):
                await ui.retire_original(self.guild, row, 56)
            old.delete.assert_not_awaited()
            old.author = self.guild.me
            await ui.retire_original(self.guild, row, 56)
            old.delete.assert_awaited_once()

    def shortcut(self):
        i = NS(guild=self.guild, guild_id=1, response=AsyncMock(), followup=AsyncMock(),
               user=NS(id=77, bot=False, roles=[NS(name="Verified")]))
        view = NS(render=Mock(), switch=Mock(), relationships=AsyncMock())
        app = NS(membership_guild_id=lambda: 1, seasonal_scope=Mock(), get_player=Mock(return_value={"id": 77}),
                 build_player_analytics=AsyncMock(return_value=view))
        return i, app, view, ui.TryFeatures(db.SHORTCUTS, NS(app=app))

    async def test_personal_shortcuts(self):
        for key in ("profile", "rivals"):
            i, app, view, registry = self.shortcut()
            await ui.deliver(self.guild, dict(self.row, shortcuts=[key]))
            button = self.channel.send.call_args.kwargs["view"].children[0]
            self.assertTrue(registry.is_persistent())
            await next(b for b in registry.children if b.custom_id == button.custom_id).callback(i)
            app.get_player.assert_called_once_with(77)
            self.assertEqual(app.build_player_analytics.call_args.args, (i.user, {"id": 77}, 77))
            if key == "rivals":
                view.switch.assert_called_once_with("Synergy & Rivals")
                view.relationships.assert_awaited_once()
            else:
                view.render.assert_called_once()
            self.assertTrue(i.followup.send.call_args.kwargs["ephemeral"])
            self.assertIs(view.message, i.followup.send.return_value)

    async def test_private_board_and_permissions(self):
        i, app, view, registry = self.shortcut()
        self.guild.text_channels = [NS(name="leaderboard", permissions_for=lambda member: self.perms)]
        with patch("interactive_board.Board") as board:
            board.return_value.render = AsyncMock(return_value=view)
            self.perms.read_message_history = False
            await registry.open("leaderboard", i)
            board.assert_not_called()
            self.perms.read_message_history = True
            await registry.open("leaderboard", i)
            self.assertEqual(board.call_args.args[0], 77)
            self.assertIs(i.followup.send.call_args.kwargs["view"], view)
            self.assertTrue(i.followup.send.call_args.kwargs["ephemeral"])

    async def test_private_denial(self):
        i, app, _, registry = self.shortcut()
        i.guild_id = 2
        await registry.open("profile", i)
        i.guild_id = 1
        i.user.roles = []
        await registry.open("profile", i)
        app.get_player.assert_not_called()
        self.assertEqual(i.followup.send.await_count, 2)
        for call in i.followup.send.await_args_list:
            self.assertTrue(call.kwargs["ephemeral"])
            self.assertNotIn("view", call.kwargs)

    async def test_permissions_and_guild(self):
        self.perms.send_messages = False
        with self.assertRaises(Denied):
            await ui.deliver(self.guild, self.row)
        self.perms.send_messages = True
        self.role.managed = True
        with self.assertRaises(Denied):
            await ui.deliver(self.guild, self.row)
        with self.assertRaises(Denied):
            await ui.deliver(self.guild, dict(self.row, guild=2))
        self.channel.send.assert_not_called()

    async def test_dashboard_private_preview(self):
        s = config()
        note(s)
        db.advance(s, NOW + timedelta(days=8))
        s["draft"][0][4] = ["profile"]
        member = NS(guild_permissions=NS(administrator=True))
        service = NS(app=None, authorize=AsyncMock(return_value=member))
        page = Page(service, self.guild, 1, "Dev Hour")
        i = NS(user=NS(id=1), is_expired=lambda: False, edit_original_response=AsyncMock())
        with patch.object(db, "state", return_value=(s, None)):
            await ui.dashboard(page, i)
        rendered = str(i.edit_original_response.call_args.kwargs["view"].to_components())
        for text in ("Approve and publish", "Configure and enable", "Role records", "Cole", "My Profile"):
            self.assertIn(text, rendered)
        self.channel.send.assert_not_called()
        page.stop()

    async def test_disabled_no_delivery(self):
        with patch.object(db, "state", return_value=(db.defaults(), None)), patch.object(db, "claim") as claim:
            await ui.process(self.guild)
        claim.assert_not_called()


class LiveReleaseTests(unittest.TestCase):
    boundary = "## 2026-12-16 — 70xrightt-masters-role-01 — Prior release\n"

    def notes(self, block):
        return db.parse_notes("## 2026-12-17 — new-feature-01 — Team stats (PCL-1234)\n"
                              "- By — @cxal-dev\n- Changed — Internal engineering details\n"
                              + block + "\n" + self.boundary)

    def test_real_catchup_once(self):
        s = config()
        notes = db.parse_notes(db.Path(db.__file__).with_name("team").joinpath("CHANGELOG.md").read_text(encoding="utf-8"))
        notes = [entry for entry in notes if entry[0] == "cxal-auto-releases-01"]
        c = Mock()
        db.auto_release(c, 12, s, notes)
        db.auto_release(c, 12, s, notes)
        c.execute.assert_called_once()
        args = c.execute.call_args.args[1]
        self.assertEqual(args[1], "digest-0.1.0")
        self.assertIn("20-coin", args[3])
        self.assertIn("Two games", args[3])
        self.assertNotIn("Internal", args[3])

    def test_manual_draft_preserved_and_next_release(self):
        s = config()
        note(s)
        db.advance(s, NOW + timedelta(days=8))
        before = list(s["draft"])
        c = Mock()
        notes = self.notes("- Public — Choose a lane to see your stats.")
        db.auto_release(c, 1, s, notes)
        self.assertEqual(before, s["draft"])
        self.assertIn("Choose a lane", c.execute.call_args.args[1][3])
        self.assertNotIn("Role records", c.execute.call_args.args[1][3])
        db.auto_release(c, 1, s, notes + (("another-01", (("Fix", "Fix queue", "PCL"),)),))
        self.assertEqual(c.execute.call_args.args[1][1], "digest-0.1.1")
        self.assertNotIn("Choose a lane", c.execute.call_args.args[1][3])

    def test_title_fallback_and_no_leaks(self):
        self.assertEqual(self.notes("")[0][1][0], ("Feature", "Team stats — Developed by cxal"))
        for text in ["skip", "send @everyone", "<@123>", "https://example.org", "x"*181]:
            self.assertFalse(self.notes("- Public — " + text))
        with self.assertRaises(ValueError):
            db.parse_notes("No rollout boundary")

    def test_no_delivery_while_disabled(self):
        c = Mock()
        db.auto_release(c, 1, db.defaults(), self.notes(""))
        c.execute.assert_not_called()

    def test_split_missed_releases(self):
        c, s = Mock(), config()
        notes = [(str(i), (("Feature", "x"*180, "PCL"),)) for i in range(40)]
        db.auto_release(c, 1, s, notes)
        self.assertGreater(c.execute.call_count, 1)
        self.assertEqual(len(s["posted_releases"]), 40)
        for call in c.execute.call_args_list:
            self.assertLessEqual(len(call.args[1][3].encode("utf-16-le")), 8192)

    def test_only_production_main(self):
        self.addCleanup(db.deployed_notes.cache_clear)
        with patch.dict(db.os.environ, {}, clear=True) as env:
            db.deployed_notes.cache_clear()
            self.assertFalse(db.deployed_notes())
            env.update(RAILWAY_SERVICE_ID="5efa954f-8741-41f3-8c42-713dd90f8c16",
                       RAILWAY_ENVIRONMENT_ID="38e525fd-1664-4fab-9c23-845ce92e9633",
                       RAILWAY_GIT_BRANCH="preview")
            db.deployed_notes.cache_clear()
            self.assertFalse(db.deployed_notes())
            env["RAILWAY_GIT_BRANCH"] = "main"
            db.deployed_notes.cache_clear()
            self.assertTrue(db.deployed_notes())

    def test_automatic_changes_credit_discord_names(self):
        blocks = []
        for task, user, note in [("cxal-feature", "cxal-dev", "Captain bidding"),
                                 ("john-tickets", "tragiicisbad", "Signup tickets"),
                                 ("70xrightt-role", "70xrightt", "Shared rank role")]:
            blocks.append(f"## 2026-12-17 — {task} — Update\n- By — @{user}\n- Public — {note}\n")
        c, state = Mock(), config()
        db.auto_release(c, 123, state, db.parse_notes("".join(blocks) + self.boundary))
        c.execute.assert_called_once()
        body = c.execute.call_args.args[1][3]
        for note, name in [("Captain bidding", "cxal"), ("Signup tickets", "tragiic"),
                           ("Shared rank role", "70xrightt")]:
            self.assertEqual(body.count(f"{note} — Developed by {name}"), 1)
        for text in ("cxal-dev", "tragiicisbad", "@"):
            self.assertNotIn(text, body)

    def test_only_recognized_author_gets_credit(self):
        header = "## 2026-12-17 — cxal-new-01 — Update\n"
        lines = "- Public - First\n- Public - Second\n"
        for by in ("", "- By - @unknown", "- By - @cxal-dev-extra",
                   "- By - @unknown / @cxal-dev", "- By - @everyone"):
            notes = db.parse_notes(header + by + "\n" + lines + self.boundary)
            self.assertEqual(notes[0][1], (("Feature", "First"), ("Feature", "Second")))
        by = "- By - @TRAGIICISBAD • private metadata @everyone\n"
        notes = db.parse_notes(header + by + lines + self.boundary)
        self.assertEqual(notes[0][1], tuple(
            ("Feature", f"{line} — Developed by tragiic") for line in ("First", "Second")
        ))

    def test_history_matching_and_ambiguous_lines(self):
        notes = self.notes("- Public - First\n- Public - Shared")
        other = self.notes("- Public - Shared")[0][1][0][1].replace("cxal", "tragiic")
        credits = db.historical_credits(notes + (("other", (("Feature", other),)),))
        self.assertEqual(credits, {"• First": "• First — Developed by cxal"})
        recap = db.credited_recap()
        self.assertEqual(recap.count("Developed by"), db.SEASON_START.count("• "))
        self.assertIn("tragiic & 70xrightt", recap)
        self.assertLessEqual(len(recap.encode("utf-16-le")), 8192)

    def test_manual_credits_stay_private(self):
        s = config()
        note(s)
        db.advance(s, NOW + timedelta(days=8))
        self.assertEqual(s["draft"][0][2], "Cole")
        self.assertIn("Role records", db.digest(s))
        self.assertNotIn("Cole", db.digest(s))

    def test_season_history(self):
        c, s = Mock(), config()
        gid, s["channel"], _ = db.FIRST_RECAP
        notes = (("cxal-auto-releases-01", []),)
        for _ in range(2):
            db.start_season(c, gid, s, notes)
            db.auto_release(c, gid, s, notes)
        c.execute.assert_called_once()
        self.assertEqual(c.execute.call_args.args[1][1], "digest-s2-1")
        self.assertLess(len(db.SEASON_START.encode("utf-16-le")), 8192)
        for i in (2, 3):
            db.auto_release(c, gid, s, [(str(i), [["Feature", "New feature"]])])
            self.assertTrue(c.execute.call_args.args[1][3].startswith(f"## PCL Season 2 · Patch Notes v{i}"))
        self.assertEqual(c.execute.call_count, 3)
