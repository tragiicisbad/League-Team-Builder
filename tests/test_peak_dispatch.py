"""Exercise the actual nested discord.py controls, editing and re-registration."""
import asyncio
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

import discord
from discord.webhook.async_ import async_context

import pcl_ui
from pcl_ratings import ROLES
from ticketing import PeakRatingView


class Preview:
    def __init__(self, service, ticket, context, guild):
        self.guild = guild
        self.state = discord.Client(intents=discord.Intents.none())._connection
        self.view = PeakRatingView(service, ticket, 55, context)
        pcl_ui.card(embed=self.view.embed(), view=self.view)
        self.components = self.view.to_components()
        self.state.store_view(self.view, 88)

    def dispatch(self, label, value=None):
        item = next(c for c in pcl_ui.walk(self.components)
                    if c.get("placeholder" if value else "label") == label)
        data = dict(component_type=item["type"], custom_id=item["custom_id"])
        if value:
            data["values"] = [value]
        click = NS(id=101, user=NS(id=55), guild=self.guild, channel_id=getattr(self.view.ticket, "channel_id", 33), message=NS(id=88),
                   type=discord.InteractionType.component, data=data, _state=self.state,
                   token="fixture", _session=None, edit_original_response=AsyncMock(),
                   followup=NS(send=AsyncMock()))
        click.response = discord.InteractionResponse(click)

        async def respond(*args, params, **kwargs):
            body = params.payload
            if body["type"] == 7:
                self.components = body["data"]["components"]
            return {"interaction": {"id": "101", "response_message_id": "88"}}

        click.http = AsyncMock(side_effect=respond)
        token = async_context.set(NS(create_interaction_response=click.http))
        try:
            self.state._view_store.dispatch_view(item["type"], item["custom_id"], click)
        finally:
            async_context.reset(token)
        return click

    async def select(self):
        for label, value in (("Select tier", "Diamond"), ("Select division", "III")):
            click = self.dispatch(label, value)
            await self.wait()
            assert click.response.is_done()
        assert self.view.ratings == dict.fromkeys(ROLES, 2300) | {"Mid": 2500}

    async def wait(self):
        await asyncio.sleep(0)
        async with asyncio.timeout(5):
            async with self.view.lock:
                pass


class PreviewTests(IsolatedAsyncioTestCase):
    async def preview(self):
        url = "https://op.gg/lol/summoners/na/Fixture-TEST"
        player = dict(primary_role="Mid", secondary_role="Fill", avoided_role="ADC",
                      role_ratings=dict.fromkeys(ROLES, 0), rating=0, staff_profiles=[url])
        context = (player, [(url, "na", "Fixture", "TEST")], (), 1)
        service = NS(peak_context=AsyncMock(return_value=context), apply=AsyncMock(return_value="Saved"),
                     approve_opgg=AsyncMock(), submit_opgg=AsyncMock())
        preview = Preview(service, NS(owner_id=123), context, NS(id=10))
        self.addCleanup(preview.view.stop)
        await preview.select()
        return preview, service

    async def test_apply_buttons(self):
        for label in ("Apply Ratings", "Apply & Verify"):
            preview, service = await self.preview()
            async with preview.view.lock:
                busy = preview.dispatch(label)
                await asyncio.sleep(0)
                self.assertTrue(busy.response.is_done(), "click waited for the preview lock before ACK")
                busy.followup.send.assert_awaited_once()
                service.apply.assert_not_awaited()
            click = preview.dispatch(label)
            await preview.wait()
            click.http.assert_awaited_once()
            service.apply.assert_awaited_once()
            click.edit_original_response.assert_awaited_once()
            self.assertEqual(service.apply.await_args.args[-1], label == "Apply & Verify")

    async def test_receipt_failure_falls_back_to_private_confirmation(self):
        for label in ("Apply Ratings", "Apply & Verify"):
            preview, service = await self.preview()
            click = preview.dispatch(label)
            click.edit_original_response.side_effect = discord.NotFound(NS(status=404, reason="gone"), "gone")
            with self.assertLogs("ticketing", level="WARNING"):
                await preview.wait()
            click.followup.send.assert_awaited_once()
            self.assertEqual(click.followup.send.await_args.args, ("Saved",))
            self.assertTrue(click.followup.send.await_args.kwargs["ephemeral"])
            self.assertTrue(preview.view.is_finished())
            service.apply.assert_awaited_once()

    async def test_ack_failure_aborts_before_save_and_sanitizes_errors(self):
        preview, service = await self.preview()
        click = preview.dispatch("Apply & Verify")
        click.http.side_effect = discord.NotFound(NS(status=404, reason="gone"), "secret")
        with self.assertLogs("ticketing", level="ERROR") as logged:
            await preview.wait()
        service.apply.assert_not_awaited()
        self.assertIn("phase=ack", logged.output[0])
        self.assertNotIn("secret", str(logged.output))
        self.assertTrue(click.followup.send.await_args.kwargs["ephemeral"])

    async def test_unexpected_failure_is_private(self):
        preview, service = await self.preview()
        service.apply.side_effect = RuntimeError("secret")
        with self.assertLogs("ticketing", level="ERROR") as logged:
            click = preview.dispatch("Apply Ratings")
            await preview.wait()
        self.assertNotIn("secret", str(logged.output))
        self.assertNotIn("secret", str(click.followup.send.await_args))
        self.assertTrue(click.followup.send.await_args.kwargs["ephemeral"])
