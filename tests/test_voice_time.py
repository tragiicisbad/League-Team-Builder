"""Fictional guild presence, time boundaries and projection privacy."""

import asyncio
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS

import community_discord
import community_service
import voice_time as voice
import wrapped_story


START = datetime(2026, 1, 5, 4, 59, 30, tzinfo=UTC)
END = START + timedelta(minutes=1)


class ListenerTests(unittest.IsolatedAsyncioTestCase):
    async def test_resume_and_guild_isolation(self):
        channel = NS(id=1, members=[NS(id=20, bot=False)])
        guild = NS(id=42, afk_channel=None, voice_channels=[channel], unavailable=False)
        bot = NS(get_guild=lambda _: guild, is_closed=lambda: False)
        tracker = voice.Tracker(bot, lambda: guild.id)
        await tracker.ready()
        task = tracker.task
        try:
            self.assertEqual(set(tracker.samples[-1][1]), {20})
            await tracker.changed(NS(guild=NS(id=99)), NS(channel=None), NS(channel=channel))
            self.assertEqual(len(tracker.samples), 1)
            guild.afk_channel = channel
            await tracker.changed(NS(guild=guild), NS(channel=None), NS(channel=channel))
            self.assertFalse(tracker.samples[-1][1])
            guild.afk_channel = None
            await tracker.offline()
            await tracker.ready()
            self.assertIs(task, tracker.task)
            self.assertEqual(set(tracker.samples[-1][1]), {20})
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


class VoiceTests(unittest.TestCase):
    def test_solo_deaf_muted_and_streaming_count_but_not_afk_or_bots(self):
        solo = NS(id=1, bot=False, mute=True, deaf=True, self_stream=True)
        afk = NS(id=2, members=[NS(id=3, bot=False)])
        guild = NS(afk_channel=afk, voice_channels=[
            NS(id=1, members=[solo, NS(id=4, bot=True), NS(id=900001, bot=False)]), afk])
        self.assertEqual(voice.occupants(guild), {1})
        guild.afk_channel = None
        self.assertEqual(voice.occupants(guild), {1, 3})

    def test_day_and_season_split_with_continuous_move(self):
        tracker = voice.Tracker(None, None)
        tracker.record(START, {1, 2})
        tracker.record(START + timedelta(seconds=20), {1, 2})
        tracker.record(END, {1})
        seasons = [('a', END - timedelta(seconds=10)), ('b', None)]
        daily, members = voice.totals(list(tracker.samples), START, seasons)
        self.assertEqual(list(daily.values()), [60, 40, 20])
        self.assertEqual([row[1] for row in members.values()], [30, 30, 50, 50, 10, 10])
        self.assertEqual(sum(daily.values()), sum(n for n, _ in members.values()))
        self.assertEqual(voice.totals(list(tracker.samples), END, seasons), ({}, {}))

    def test_afk_restart_and_gap_do_not_bridge_sessions(self):
        tracker = voice.Tracker(None, None)
        for elapsed, active in [(0, True), (10, False), (30, True), (45, False),
                                (600, True), (800, True), (820, False)]:
            tracker.record(START + timedelta(seconds=elapsed), {1} if active else set())
        daily, members = voice.totals(list(tracker.samples), START, [('a', None)])
        self.assertEqual(sum(daily.values()), 45)
        self.assertEqual(max(v[1] for v in members.values()), 20)

    def test_fall_back_and_spring_forward_are_elapsed_seconds(self):
        for start in (datetime(2026, 11, 1, 5, 59, 30, tzinfo=UTC),
                      datetime(2026, 3, 8, 6, 59, 30, tzinfo=UTC)):
            samples = [(start, {1: start}), (start + timedelta(minutes=1), {})]
            daily, _ = voice.totals(samples, start, [('a', None)])
            self.assertEqual(sum(daily.values()), 60)

    def test_public_projection_uses_only_community_values(self):
        data = community_discord.sample()
        data["voice"]["private"] = "private-streak-canary"
        cfg = dict(enabled=True, minimum=5, limits=community_discord.DEFAULTS)
        public = community_service.overview(data, cfg)
        self.assertIn("12,486h 32m", public)
        waiting = community_service.overview({"voice": data["voice"]}, cfg)
        self.assertIn("12,486h 32m", waiting)
        self.assertIn("Awaiting season launch", waiting)
        self.assertNotIn("12,486h", community_service.overview(data, dict(cfg, enabled=False)))
        self.assertNotIn("private-streak-canary", public)
        self.assertNotIn("Longest session", public)
        data["voice"]["connected"] = None
        self.assertIn("Live count unavailable", community_service.overview(data, cfg))

    def test_wrapped_is_optional_and_keeps_seven_pages(self):
        story = wrapped_story.sample()
        pages = wrapped_story.pages(story)
        self.assertEqual(len(pages), 7)
        self.assertIn("86h 12m", str(pages[0]))
        self.assertIn("86h 12m", str(pages[-1]))
        del story["voice"]
        self.assertNotIn("voice", str(wrapped_story.pages(story)))

    def test_formatting(self):
        self.assertEqual(voice.duration(59), "<1m")
        self.assertEqual(voice.duration(3661), "1h 01m")
        self.assertEqual(voice.duration(0), "0h 00m")
