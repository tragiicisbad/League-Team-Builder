import json
import sqlite3
import unittest
from unittest.mock import patch

import psycopg
from aiohttp import web

import dev_hour_store as dev
import website_updates as updates


def panel(version, text):
    return dev.digest({"version": [0, 0, 0], "season_patch": version - 1,
                       "draft": [("Feature", text)]})


class WebsiteUpdates(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        db = sqlite3.connect(":memory:", check_same_thread=False)
        self.addCleanup(db.close)
        db.execute("""CREATE TABLE dev_hour_posts (
            guild INTEGER, channel INTEGER, key TEXT, body TEXT, message INTEGER, status TEXT,
            due TEXT, error TEXT, credit_body TEXT, merge_sources TEXT, created INTEGER)""")
        self.db = db

        class Adapter:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return db.__exit__(*args)

            def execute(self, sql, args):
                return db.execute(sql.replace("%s", "?"), args)

        self.enterContext(patch.object(updates, "connect", Adapter))
        self.enterContext(patch.object(updates, "membership_guild_id", return_value=dev.FIRST_RECAP[0]))

    def insert(self, body, **overrides):
        row = dict(guild=dev.FIRST_RECAP[0], channel=dev.FIRST_RECAP[1], key="digest-1",
                   body=body, message=123, status="automatic", due=None, error=None,
                   credit_body=None, merge_sources=None, created=1)
        row.update(overrides)
        self.db.execute("INSERT INTO dev_hour_posts VALUES (?,?,?,?,?,?,?,?,?,?,?)", tuple(row.values()))

    async def feed(self):
        self.db.execute("PRAGMA query_only=ON")
        response = await updates.public_updates(None)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        return json.loads(response.text)["updates"]

    async def test_delivered_only_in_public_destination(self):
        self.insert(panel(2, "Open the leaderboard."))
        for n, change in enumerate([
                {"guild": 99}, {"channel": 98}, {"message": None}, {"status": "approved"},
                {"key": "poll-1"}, {"status": "retired"}, {"due": "pending"},
                {"error": "failure"}, {"credit_body": "pending edit"}, {"merge_sources": "[]"}], 3):
            self.insert(panel(n, "Unpublished content"), **change)
        self.assertEqual(await self.feed(), [{
            "title": "PCL Season 2 · Patch Notes v2",
            "sections": [{"title": "Features", "items": ["Open the leaderboard."]}],
        }])

    async def test_rolling_update_and_numeric_order(self):
        self.insert(dev.credited_recap())
        self.insert(panel(2, "Draft roles — Developed by cxal"))
        self.insert(panel(10, "Older"), created=2)
        body = dev.append_change(panel(10, "Role **filters**"), ("Fix", "Better & faster."))
        self.insert(body, created=3)
        rows = await self.feed()
        self.assertEqual([row["title"] for row in rows],
                         [dev.season_heading(n)[3:] for n in (10, 2, 1)])
        self.assertEqual(rows[0]["sections"], [{"title": "Features", "items": ["Role filters"]},
                                               {"title": "Fixes", "items": ["Better & faster."]}])
        self.assertEqual(rows[1]["sections"][0]["items"], ["Draft roles"])
        self.assertEqual(rows[-1]["sections"][0]["title"], "Queue & match day")
        self.assertNotIn("Developed by", str(rows))
        self.assertNotIn("**", str(rows))

    async def test_unknown_formats_and_unsafe_text_stay_hidden(self):
        self.insert(dev.season_heading(2) + "\n\n**Private**\n• Ignore")
        self.insert(panel(3, "Ignore").replace("Season 2", "Season 1"))
        self.insert(panel(4, "Ping <@123>"))
        self.insert(panel(5, "See https://example.org/"))
        self.insert(panel(6, "Account 123456789012345678"))
        self.assertEqual(await self.feed(), [])

    async def test_other_or_unconfigured_guild_never_reads(self):
        for guild in (None, 999):
            with patch.object(updates, "membership_guild_id", return_value=guild), \
                    patch.object(updates, "connect") as connect:
                with self.assertRaises(web.HTTPServiceUnavailable):
                    await updates.public_updates(None)
                connect.assert_not_called()

    async def test_db_unavailable_is_not_an_empty_feed(self):
        with patch.object(updates, "connect", side_effect=psycopg.OperationalError("private detail")):
            with self.assertRaises(web.HTTPServiceUnavailable) as caught:
                await updates.public_updates(None)
        self.assertNotIn("private detail", caught.exception.text)
        self.assertEqual(caught.exception.headers["Cache-Control"], "no-store")
