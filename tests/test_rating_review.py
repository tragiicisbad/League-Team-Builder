import pcl_ui
import ast
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock

import discord

from pcl_ratings import ROLES, calculate_peak_proposal, rank_for_rating
from discord_rank_roles import sync_member_rank_role
from rating_application import RatingApplication
from rating_review import validate_review
from ticketing import PeakRatingView, TicketError


class RatingReviewTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.player = dict(primary_role="Mid", secondary_role="ADC", avoided_role="Jungle",
                           role_ratings=dict.fromkeys(ROLES, 900), rating=900)
        self.proposal = calculate_peak_proposal(7, self.player, "Platinum", division="I")
        self.ratings = {lane.role: lane.rating for lane in self.proposal.lanes}
        self.profile = ("url", "na", "Fixture", "TEST")

    def test_incomplete_multiple_and_malformed_reviews(self):
        def check(profiles, reasons=(), review=None, ratings=None, target=7):
            return validate_review((self.player, profiles, reasons, 1), target, self.proposal,
                                   self.ratings if ratings is None else ratings, review)

        self.assertEqual(check([]), 1800)
        with self.assertRaises(ValueError):
            check([self.profile], target=8)
        with self.assertRaises(ValueError):
            check([self.profile, self.profile])
        with self.assertRaises(ValueError):
            check([self.profile], ["Conflicting association"])
        self.assertEqual(check([self.profile, self.profile], review="Highest checked"), 1800)
        for bad in ({}, dict(self.ratings, Top=-1), dict(self.ratings, Mid=True), dict(self.ratings, Bot=888)):
            with self.assertRaises(ValueError):
                check([self.profile], ratings=bad)
        with self.assertRaises(ValueError):
            check([self.profile], ["No qualifying history"], "Unranked")

    def test_master_floor_and_secondary_fill_review(self):
        context = (self.player, [self.profile], [], 1)
        proposal = calculate_peak_proposal(7, self.player, "Master", lp=201)
        with self.assertRaises(ValueError):
            validate_review(context, 7, proposal, self.ratings, "Checked")
        self.assertEqual(validate_review(context, 7, proposal, dict.fromkeys(ROLES, 2800), "Checked"), 2800)
        self.player["secondary_role"] = "Fill"
        fill = calculate_peak_proposal(7, self.player, "Gold", division="I")
        self.assertEqual(validate_review(context, 7, fill, self.ratings, None), 1760)
        with self.assertRaises(ValueError):
            validate_review((self.player, [self.profile], ["Conflict"], 1), 7, fill, self.ratings, None)
        master = calculate_peak_proposal(7, self.player, "Master", lp=201)
        self.assertEqual([lane.rating for lane in master.lanes], [2800, 2800, 3000, 2800, 2800])
        with self.assertRaises(ValueError):
            validate_review(context, 7, master, dict.fromkeys(ROLES, 2800), None)

    async def test_master_lp_prefills_before_review_without_applying(self):
        player = dict(self.player, secondary_role="Top", avoided_role="Support")
        context = (player, [self.profile], ["Profile submission message was edited or deleted"], 2)
        service = NS(target=7, peak_context=AsyncMock(return_value=context), apply=AsyncMock())
        view = PeakRatingView(service, None, 99, context)
        self.addCleanup(view.stop)
        click = NS(user=NS(id=99), response=NS(edit_message=AsyncMock(), send_modal=AsyncMock()))

        def button(label):
            return next(b for b in view.children if getattr(b, "label", None) == label)

        tier = view.children[0]
        tier._values = ["Master"]
        await tier.callback(click)
        await view.children[1].callback(click)
        modal = click.response.send_modal.call_args.args[0]
        modal.lp._value = "429"
        await modal.on_submit(click)
        self.assertEqual(view.ratings, dict(Top=3000, Jungle=2800, Mid=3200, ADC=2800, Support=2800))
        self.assertTrue(button("Apply & Verify").disabled)
        self.assertFalse(button("Resolve Review").disabled)
        await button("Adjust Ratings").callback(click)
        adjust = click.response.send_modal.call_args.args[0]
        self.assertEqual([item.default for item in adjust.children], ["3000", "2800", "3200", "2800", "2800"])
        await button("Resolve Review").callback(click)
        review = click.response.send_modal.call_args.args[0]
        review.note._value = "Checked the account and all role ratings"
        await review.on_submit(click)
        self.assertFalse(button("Apply & Verify").disabled)
        self.assertEqual(player["role_ratings"], dict.fromkeys(ROLES, 900))
        service.apply.assert_not_awaited()

    async def test_fill_preview_override_and_change_peak(self):
        self.player["secondary_role"] = "Fill"
        context = (self.player, [self.profile], (), 0)
        service = NS(target=7, peak_context=AsyncMock(return_value=context), apply=AsyncMock())
        view = PeakRatingView(service, None, 99, context)
        self.addCleanup(view.stop)
        click = NS(user=NS(id=99), response=NS(edit_message=AsyncMock(), send_modal=AsyncMock()))

        async def select_peak(tier, division):
            for index, value in enumerate((tier, division)):
                item = view.children[index]
                item._values = [value]
                await item.callback(click)

        def button(label):
            return next(b for b in view.children if getattr(b, "label", None) == label)

        await select_peak("Platinum", "IV")
        preview = str(view.embed().to_dict())
        self.assertIn("Platinum IV (1600)", preview)
        self.assertEqual(preview.count("Gold II (1400)"), 4)
        for label in ("Apply Ratings", "Apply & Verify"):
            self.assertFalse(button(label).disabled)
        await button("Adjust Ratings").callback(click)
        modal = click.response.send_modal.call_args.args[0]
        self.addCleanup(modal.stop)
        self.assertEqual([item.default for item in modal.children], ["1400", "1400", "1600", "1400", "1400"])
        modal.children[1]._value = "1350"
        await modal.on_submit(click)
        self.assertEqual(view.ratings["Jungle"], 1350)
        await button("Change Peak").callback(click)
        await select_peak("Iron", "III")
        self.assertEqual(view.ratings, dict.fromkeys(ROLES, 0) | {"Mid": 100})
        self.assertEqual(self.player["role_ratings"], dict.fromkeys(ROLES, 900))
        service.apply.assert_not_awaited()

    async def test_private_editor_changes_and_expired_view(self):
        self.player["needs_evidence"] = False
        context = (self.player, (), (), 0)
        service = NS(target=7, peak_context=AsyncMock(return_value=context), apply=AsyncMock(),
                     error_message=str)
        view = PeakRatingView(service, None, 99, context)
        self.addCleanup(view.stop)
        click = NS(user=NS(id=99), response=NS(edit_message=AsyncMock(), send_message=AsyncMock()))
        for i, value in enumerate(("Platinum", "I")):
            item = view.children[i]
            item._values = [value]
            await item.callback(click)
        preview = str(view.embed().to_dict())
        self.assertIn("Silver III (900) → Platinum I (1900)", preview)
        self.assertIn("Silver III (900) → Platinum II (1800)", preview)
        self.assertEqual(self.player["role_ratings"]["Mid"], 900)
        button = next(b for b in view.children if b.label == "Apply Ratings")
        self.assertFalse(button.disabled)
        view.stop()
        await button.callback(click)
        service.apply.assert_not_awaited()

    async def test_self_revoked_and_departed(self):
        member = NS(id=7, bot=False)
        staff = NS(id=55)
        guild = NS(id=10, fetch_member=AsyncMock(side_effect=[member, member, member, staff]))
        service = RatingApplication(10, 7, None, lambda actor: False, None, None, None, editor=True)
        with self.assertRaises(TicketError):
            await service.authorize(NS(guild=guild, user=member), None)
        with self.assertRaises(TicketError):
            await service.authorize(NS(guild=guild, user=staff), None)
        guild.fetch_member.side_effect = discord.NotFound(NS(status=404, reason="gone"), "missing")
        with self.assertRaises(discord.NotFound):
            await service.authorize(NS(guild=guild, user=staff), None)

    async def test_real_role_helpers_and_editor_refresh(self):
        names = {"assign_verified", "rating_service"}
        definitions = [node for node in ast.parse(Path("bot.py").read_text(encoding="utf8")).body
                       if getattr(node, "name", None) in names]
        namespace = dict(pcl_ui=pcl_ui, discord=discord, VERIFIED_ROLE_NAME="Verified", sync_member_rank_role=sync_member_rank_role,
                         rank_for_rating=rank_for_rating, TicketError=TicketError, native_tickets=None,
                         os=NS(getenv=lambda *args: "false"), RatingApplication=RatingApplication,
                         is_admin_member=Mock(), refresh_player_in_queues=Mock(), get_player=Mock(),
                         build_edit_ratings_embed=lambda *_: discord.Embed(title="Ratings"), EditRatingsView=lambda *_: pcl_ui.View(), update_queue_message=AsyncMock(),
                         refresh_membership_boards=AsyncMock())
        exec(compile(ast.Module(body=definitions, type_ignores=[]), "bot.py", "exec"), namespace)
        gold, platinum, verified = [NS(name=name) for name in ("Gold", "Platinum", "Verified")]
        member = NS(id=7, guild=NS(roles=[gold, platinum]), roles=[gold], add_roles=AsyncMock(),
                    remove_roles=AsyncMock())
        message = NS(edit=AsyncMock())
        app = namespace["rating_service"](10, 7, editor_message=message)
        self.assertTrue(await app.sync_rank(member, 1800))
        member.remove_roles.assert_awaited_once()
        self.assertEqual(member.add_roles.await_args.args, (platinum,))
        with self.assertRaises(TicketError):
            await app.assign(member, 55)
        member.guild.roles.append(verified)
        self.assertTrue(await app.assign(member, 55))
        member.roles.append(verified)
        self.assertFalse(await app.assign(member, 55))
        self.assertEqual(member.add_roles.await_count, 2)
        await app.refresh(member)
        message.edit.assert_awaited_once()
        namespace["refresh_player_in_queues"].assert_called_once_with(7)
        namespace["refresh_membership_boards"].assert_awaited_once_with(member.guild)
