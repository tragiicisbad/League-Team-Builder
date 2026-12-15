"""Weekly draft state and durable Discord delivery, scoped to one guild."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import discord
from psycopg.types.json import Jsonb
from suggestion_store import tx, FINAL
from staff_dashboard_views import Denied

DAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
KINDS = ("Overhaul", "Feature", "Balance", "Fix")
SHORTCUTS = {"leaderboard": "Open Leaderboard", "profile": "My Profile", "rivals": "My Lane Rivals"}
STATES = {FINAL: "Awaiting Admin review", "APPROVED": "Approved by Admin",
          "DEFERRED": "Deferred by Admin", "REJECTED": "Declined by Admin",
          "IMPLEMENTED": "Marked implemented by Admin"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS dev_hour_settings (
 guild bigint PRIMARY KEY, state jsonb NOT NULL);
CREATE TABLE IF NOT EXISTS dev_hour_posts (
 guild bigint NOT NULL, key text NOT NULL, channel bigint NOT NULL,
 body text NOT NULL, ping bigint, status text NOT NULL, message bigint,
 created timestamptz NOT NULL DEFAULT now(), attempted boolean DEFAULT false,
 due timestamptz DEFAULT now(), error text, attempts int DEFAULT 0,
 PRIMARY KEY (guild,key));
ALTER TABLE dev_hour_posts ADD COLUMN IF NOT EXISTS shortcuts text[] NOT NULL DEFAULT '{}';
"""


def init():
    with tx() as c:
        c.execute(SCHEMA)


def defaults():
    return dict(channel=None, role=None, day="Sunday", clock="18:00", zone="America/New_York",
                active=None, due=None, version=[0, 0, 0], queue=[], draft=[], revision=0)


def next_slot(now, day, clock, zone):
    try:
        tz = ZoneInfo(zone)
        local = now.astimezone(tz)
        target = datetime.strptime(clock, "%H:%M").time()
        date = local.date() + timedelta(days=(DAYS.index(day) - local.weekday()) % 7)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise Denied("Use a full weekday, 24-hour HH:MM and an IANA time zone.") from None
    # Choose the first occurrence at fall-back. Spring gaps roll forward.
    slot = datetime.combine(date, target, tz)
    if slot.timestamp() <= now.timestamp():
        slot += timedelta(days=7)
    return slot.timestamp()


def clean(value):
    value = " ".join(value.split()).replace("@", "＠").replace("<", "‹").replace(">", "›")
    return discord.utils.escape_markdown(value)


def release(state):
    kinds = {item[0] for item in state["draft"]}
    major, minor, patch = state["version"]
    if "Overhaul" in kinds:
        return [major + 1, 0, 0]
    if "Feature" in kinds or "Balance" in kinds:
        return [major, minor + 1, 0]
    return [major, minor, patch + 1]


def shortcuts(state):
    chosen = {key for item in state["draft"] if len(item) > 4 for key in item[4]}
    return [key for key in SHORTCUTS if key in chosen]


def digest(state):
    version = ".".join(map(str, release(state)))
    sections = [f"## PCL patch notes · v{version}"]
    labels = ("🚀 Overhauls", "✨ Features", "⚖️ Balance changes", "🛠️ Fixes")
    for kind, label in zip(KINDS, labels):
        lines = [f"• {clean(note)} — {clean(dev)}" for k, note, dev, *_ in state["draft"] if k == kind]
        if lines:
            sections.append(f"**{label}**\n" + "\n".join(lines))
    return "\n\n".join(sections)


def advance(s, now):
    if not s["active"] or now.timestamp() < s["due"] or s["draft"]:
        return
    # Replay missed windows in order, skipping empty weeks without sending anything.
    while s["due"] <= now.timestamp():
        cutoff = s["due"]
        s["due"] = next_slot(datetime.fromtimestamp(cutoff, timezone.utc), s["day"], s["clock"], s["zone"])
        while s["queue"] and s["queue"][0][3] <= cutoff:
            s["draft"].append(s["queue"].pop(0))
        if s["draft"]:
            break
    s["revision"] += 1


def change(s, now, action, args, actor):
    if action == "configure":
        channel, day, clock, zone, role = args
        due = next_slot(now, day, clock, zone)
        s.update(channel=channel, role=role, day=day, clock=clock, zone=zone,
                 active=s["active"] or now.timestamp(), due=due)
    elif action == "disable":
        s.update(active=None, due=None)
    elif not s["active"]:
        raise Denied("Enable Dev Hour first.")
    elif action in ("add", "edit", "remove"):
        group, index, *fields = args
        if action == "remove":
            s[group].pop(index)
        else:
            kind, note, dev, *extra = fields
            targets = [x.strip().lower() for x in (extra or [""])[0].split(",") if x.strip()]
            if any(key not in SHORTCUTS for key in targets):
                raise Denied("Choose leaderboard, profile or rivals. Separate multiple choices with commas.")
            if kind not in KINDS or not 1 <= len(note) <= 120 or not 1 <= len(dev) <= 40:
                raise Denied("Use Overhaul, Feature, Balance or Fix, a public note and credits up to 40 characters.")
            if action == "add":
                if len(s["queue"]) >= 10:
                    raise Denied("Ten changes queued. Wait for the next draft.")
                s[group].append([kind, note, dev, now.timestamp(), targets])
            else:
                s[group][index] = [kind, note, dev, s[group][index][3], targets]
            if len(digest(dict(s, draft=s[group])).encode("utf-16-le")) > 6400:
                raise Denied("Shorten the player-facing copy to fit Discord.")
    elif action == "approve" and s["draft"]:
        s["version"] = release(s)
        s["draft"] = []
    else:
        raise Denied("Refresh the draft.")
    s.update(revision=s["revision"] + 1, updated_by=actor)


def poll_body(guild, row):
    status = STATES.get(row["status"])
    yes, no = row["yes"], row["no"]
    channel, message = row["channel"], row["poll"]
    if (not status or row["outcome"] != "PASSED" or yes is None or no is None or not yes > no >= 0
            or not all(str(x).isascii() and str(x).isdecimal() and int(x) > 0 for x in (channel, message))):
        return
    return (f"## Community vote passed · PCL-{row['num']:03}\n**{clean(row['title'])}**\n"
            f"Yes **{yes}** · No **{no}** · {yes + no} votes\n"
            f"[View poll](https://discord.com/channels/{guild}/{channel}/{message})\n\n**{status}**")


def enqueue(c, g, s, key, body, status, actions=()):
    c.execute("""INSERT INTO dev_hour_posts (guild,key,channel,body,ping,status,shortcuts)
        VALUES (%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (guild,key) DO UPDATE SET status=excluded.status,body=excluded.body,
            due=CASE WHEN dev_hour_posts.attempted AND dev_hour_posts.error IS NULL
                     AND dev_hour_posts.due>now() THEN dev_hour_posts.due ELSE now() END
        WHERE dev_hour_posts.status <> excluded.status""", (g, key, s["channel"], body, s["role"], status, list(actions)))


def poll_updates(c, g, s):
    rows = c.execute("""SELECT a.num,a.title,a.yes,a.no,a.outcome,a.status,delivery->>'poll' AS poll,
            delivery->>'poll_channel' AS channel
        FROM suggestions a JOIN suggestion_settings cfg USING(guild)
        LEFT JOIN dev_hour_posts p ON p.guild=a.guild AND p.key='poll-'||a.num::text
        WHERE a.guild=%s AND cfg.config->>'enabled'='true' AND a.outcome='PASSED'
          AND a.closed IS NOT NULL AND a.yes>a.no
          AND (a.closed >= to_timestamp(%s) OR p.message IS NOT NULL)
          AND a.status IS DISTINCT FROM p.status""", (g, s["active"])).fetchall()
    for row in rows:
        body = poll_body(g, row)
        if body:
            enqueue(c, g, s, f"poll-{row['num']}", body, row["status"])


def state(g, action="read", revision=None, actor=None, args=()):
    with tx() as c:
        if action != "tick":
            c.execute("INSERT INTO dev_hour_settings VALUES (%s,%s) ON CONFLICT DO NOTHING", (g, Jsonb(defaults())))
        current = c.execute("SELECT state FROM dev_hour_settings WHERE guild=%s FOR UPDATE", (g,)).fetchone()
        if not current:
            return defaults(), None
        s = current["state"]
        old = s["revision"]
        now = datetime.now(timezone.utc)
        advance(s, now)
        if action not in ("read", "tick"):
            if revision != s["revision"]:
                raise Denied("This preview changed. Refresh before continuing.")
            if action == "approve" and s["draft"]:
                version = ".".join(map(str, release(s)))
                enqueue(c, g, s, "digest-" + version, digest(s), "approved", shortcuts(s))
            change(s, now, action, args, actor)
        if s["revision"] != old:
            c.execute("UPDATE dev_hour_settings SET state=%s WHERE guild=%s", (Jsonb(s), g))
        if action == "configure":
            # Only unsent notifications may change target. Never redirect an ambiguous send.
            c.execute("""UPDATE dev_hour_posts SET ping=NULL WHERE guild=%s AND message IS NULL AND ping IS DISTINCT FROM %s""",
                      (g, s["role"]))
            c.execute("""UPDATE dev_hour_posts SET channel=%s WHERE guild=%s AND NOT attempted""",
                      (s["channel"], g))
        if action == "tick" and s["active"]:
            poll_updates(c, g, s)
        if action == "tick":
            return s, None
        problem = c.execute("""SELECT key,error FROM dev_hour_posts WHERE guild=%s AND error IS NOT NULL
                                ORDER BY due LIMIT 1""", (g,)).fetchone()
        return s, problem


def claim(g):
    # A committed intent precedes every network call. A restart reclaims expired leases.
    with tx() as c:
        row = c.execute("""SELECT p.* FROM dev_hour_posts p
            JOIN dev_hour_settings s USING(guild)
            LEFT JOIN suggestion_settings cfg USING(guild)
            WHERE p.guild=%s AND p.due<=now() AND s.state->>'active' IS NOT NULL
              AND (p.key LIKE 'digest-%%' OR cfg.config->>'enabled'='true')
            ORDER BY due FOR UPDATE OF p SKIP LOCKED LIMIT 1""", (g,)).fetchone()
        if row:
            c.execute("""UPDATE dev_hour_posts SET attempted=true,attempts=attempts+1,
                       due=now()+interval '3 minutes' WHERE guild=%s AND key=%s""", (g, row["key"]))
        return row


def finish(row, message=None, error=None):
    with tx() as c:
        # If a decision changed during the send, keep the ID and queue the newer edit.
        c.execute("""UPDATE dev_hour_posts SET message=coalesce(%s,message),error=%s,
            due=CASE WHEN status<>%s THEN now() WHEN %s::boolean
                THEN now()+make_interval(secs=>least(600,15*attempts)) ELSE NULL END
            WHERE guild=%s AND key=%s AND attempts=%s""",
                  (message, error, row["status"], bool(error), row["guild"], row["key"], row["attempts"] + 1))
