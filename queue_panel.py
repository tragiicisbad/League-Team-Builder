"""Serialized, verified delivery of the single editable signup."""
import asyncio
import json
import logging
import time

import discord
import pcl_ui


def contents(nodes):
    # Ignore Discord-assigned numeric IDs and normalized optional defaults.
    return [(c.get("content"), c.get("custom_id"), bool(c.get("disabled")))
            for c in pcl_ui.walk(nodes) if c.get("type") in (2, 10)]


class SignupSync:
    def __init__(self, app):
        self.app = app
        self.lock = asyncio.Lock()
        self.starting = False
        self.verified = None
        self.revision = 0
        self.failures = 0
        self.due = 0

    def version(self):
        a = self.app
        # Preserve insertion order and display values. Never log the snapshot.
        return (a.queue_channel_id, a.queue_message_id, a.game_number, a.active_queue_type,
                a.queue_locked, a.queue_test_mode, a.queue_expiration_text(),
                json.dumps((a.player_queue, a.waitlist_queue)))

    async def sync(self):
        a = self.app
        seen = self.revision
        async with self.lock:
            # A concurrent delivery verified *this* exact roster while we
            # waited. A new JOIN after that delivery always checks Discord.
            if seen != self.revision and self.verified == self.version():
                return True
            for _ in range(3):
                panel = a.queue_message_id
                phase = "checkpoint"
                try:
                    state = self.version()
                    await a.flush_queue_snapshot()
                    if not panel or not a.queue_channel_id or not a.queue_snapshot_restored:
                        return False
                    if state != self.version():
                        continue
                    phase = "fetch"
                    channel = a.bot.get_channel(a.queue_channel_id)
                    if not channel:
                        raise LookupError("Signup channel unavailable")
                    message = await channel.fetch_message(panel)
                    if message.id != panel or message.author.id != a.bot.user.id:
                        raise ValueError("Unexpected signup owner")
                    phase = "render"
                    ranks = await a.panel_ranks(tuple(a.player_queue.values()))
                    if state != self.version():
                        continue
                    payload = pcl_ui.card(embed=a.build_queue_embed(ranks), view=a.QueueTeamsView(volunteer=a.coverage_blocked()), edit=True)
                    expected = contents(payload["view"].to_components())
                    if contents(pcl_ui.components(message)) != expected:
                        phase = "edit"
                        message = await message.edit(**payload)
                    if state != self.version():
                        continue
                    phase = "verify"
                    if (not message or message.id != panel or message.author.id != a.bot.user.id
                            or contents(pcl_ui.components(message)) != expected):
                        raise ValueError("Discord roster differs from signup")
                    self.verified = state
                    self.revision += 1
                    self.failures = 0
                    self.due = time.monotonic() + 60
                    return True
                except Exception as exc:
                    if panel != a.queue_message_id:
                        continue
                    if a.ready_check:
                        a.ready_check["uncertain"] = True
                    if (phase in ("fetch", "edit") and isinstance(exc, discord.NotFound)
                            and exc.code == 10008 and not a.queue_creation_lock.locked()):
                        try:
                            if await a.replace_missing_panel(channel, panel):
                                continue
                        except Exception as replacement:
                            phase, exc = "replace", replacement
                    logging.warning("Signup sync failed game=%s phase=%s error=%s http=%s code=%s",
                                    a.game_number, phase, type(exc).__name__,
                                    getattr(exc, "status", None), getattr(exc, "code", None))
                    break

            self.verified = None
            self.failures += 1
            self.due = time.monotonic() + min(60, 2 ** min(self.failures, 6))
            return False

    def full(self):
        a = self.app
        return (not a.ready_check and not a.queue_locked and not a.queue_test_mode
                and not a.captain_draft and len(a.player_queue) == a.MAX_QUEUE_SIZE
                and time.time() >= a.ready_retry)

    async def ensure_ready(self):
        # start_ready_check may re-render after filtering eligibility. Avoid
        # lock recursion and concurrent starts while that lookup is running.
        if self.starting or not self.full():
            return
        a = self.app
        self.starting = True
        try:
            await a.start_ready_check(a.bot.get_channel(a.queue_channel_id))
        finally:
            self.starting = False

    async def tick(self):
        a = self.app
        if not a.queue_message_id or not a.bot.is_ready() or self.lock.locked():
            return
        due = time.monotonic() >= self.due
        if self.failures and not due:
            return
        if due or self.verified != self.version():
            await a.update_queue_message()
        else:
            await self.ensure_ready()
