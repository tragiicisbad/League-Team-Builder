import sqlite3
import unittest
from datetime import datetime
from pathlib import Path

import dev_hour_store as db
from website_updates import _panel


class DailyNotes(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.row_factory = sqlite3.Row
        self.conn.create_function("split_part", 3, lambda text, sep, n: text.split(sep)[n-1])
        self.conn.create_function("chr", 1, chr)
        self.conn.create_function("now", 0, lambda: 1)
        self.conn.execute("""CREATE TABLE dev_hour_posts (guild, channel, key PRIMARY KEY,
            status, message, body, due DEFAULT 1, credit_body, merge_sources, error, ping,
            attempted DEFAULT 0, shortcuts)""")
        self.gid, channel, _ = db.FIRST_RECAP
        self.s = dict(db.defaults(), channel=channel, active=1, role=888, daily_started=True)
        self.notes = []

    def execute(self, sql, args):
        return self.conn.execute(sql.replace(" FOR UPDATE", "").replace("%s", "?").replace("(guild,key)", "(key)"),
                                 tuple(str(x) if isinstance(x, list) else x for x in args))

    def tick(self, stamp="2026-12-17T18:00:00+00:00"):
        db.daily_release(self, self.gid, self.s, self.notes, datetime.fromisoformat(stamp))

    def rows(self):
        return self.conn.execute("SELECT * FROM dev_hour_posts ORDER BY rowid").fetchall()

    def settle(self):
        self.conn.execute("""UPDATE dev_hour_posts SET message=coalesce(message,rowid+100),
          body=coalesce(credit_body,body),credit_body=NULL,due=NULL,error=NULL""")

    def test_real_split_and_interrupted_send(self):
        self.s.pop("daily_started")
        self.notes = db.parse_notes(Path("team/CHANGELOG.md").read_text(encoding="utf8"))
        self.s["posted_releases"] = [k for k, _ in self.notes]
        changes = [line for k, items in self.notes if k in db.SPLIT_KEYS for line in items]
        body = db.season_heading(2)
        for item in [("Feature", "Earlier update"), *changes, ("Fix", "Earlier fix")]:
            body = db.append_change(body, item)
        db.enqueue(self, self.gid, self.s, "digest-old", body, "automatic")
        self.settle()
        self.tick()
        self.conn.execute("UPDATE dev_hour_posts SET error='timeout' WHERE message IS NULL")
        self.tick()
        old, new = self.rows()
        self.assertIsNone(new["ping"])
        self.assertIsNone(old["credit_body"])
        self.assertEqual(new["body"].count("• "), 4)
        self.settle()
        self.tick()
        self.settle()
        self.tick()
        old, new = self.rows()
        self.assertEqual(old["message"], 101)
        self.assertIn("2026-12-16", old["body"])
        self.assertIn("Earlier fix", old["body"])
        self.assertIn("Earlier update", old["body"])
        self.assertIn("2026-12-17", new["body"])
        for _, line in changes:
            self.assertNotIn(db.clean(line), old["body"])
            self.assertEqual(new["body"].count(db.clean(line)), 1)
        self.notes += (("extra", [("Fix", "Same day")]),)
        self.tick()
        self.assertIn("Same day", self.rows()[1]["credit_body"])

    def test_midnight_retry_and_dst(self):
        for month, hour in (("12", 5), ("07", 4)):
            self.notes.append((month, [("Feature", "A")]))
            self.tick(f"2027-{month}-18T0{hour-1}:59:00+00:00")
            self.notes.append((month+"b", [("Feature", "B")]))
            self.tick(f"2027-{month}-18T0{hour-1}:59:59+00:00")
            self.settle()
            self.notes.append((month+"c", [("Feature", "C")]))
            self.tick(f"2027-{month}-18T0{hour}:00:00+00:00")
            self.settle()
            self.tick(f"2027-{month}-18T0{hour}:00:10+00:00")
            yesterday, today = self.rows()[-2:]
            self.assertIn(month+"-17", yesterday["body"])
            self.assertIn("• B", yesterday["body"])
            self.assertIn(month+"-18", today["body"])
            self.assertEqual(today["body"].count("• "), 1)
            self.assertEqual(today["ping"], 888)
            self.settle()

    def test_long_day_and_website_order(self):
        self.tick()
        self.assertFalse(self.rows())
        self.notes = [(str(i), [("Feature", str(i) + "🙂"*120)]) for i in range(180)]
        self.tick()
        self.settle()
        self.tick()
        rows = self.rows()
        self.assertGreater(len(rows), 10)
        self.assertEqual(sum(r["body"].count("• ") for r in rows), 180)
        self.assertEqual(sum(bool(r["ping"]) for r in rows), 1)
        self.assertTrue(all(len(r["body"].encode("utf-16-le")) <= db.PATCH_BYTES for r in rows))
        keys = [_panel(r["body"])[0] for r in rows]
        self.assertEqual(keys, sorted(keys, reverse=True))
        self.assertGreater(keys[-1], _panel(db.credited_recap())[0])
        self.assertIsNone(_panel(rows[0]["body"].replace("12-17", "02-30")))
