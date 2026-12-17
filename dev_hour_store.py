"""Weekly draft state and durable Discord delivery, scoped to one guild."""
import logging
import os
import re
from functools import lru_cache
from pathlib import Path
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import discord
from psycopg.types.json import Jsonb
from suggestion_store import tx, FINAL
from staff_dashboard_views import Denied

DAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
KINDS = ("Overhaul", "Feature", "Balance", "Fix")
PATCH_BYTES = 4096 * 2  # UTF-16 units in an embed description
PATCH_LABELS = ("🚀 Overhauls", "✨ Features", "⚖️ Balance changes", "🛠️ Fixes")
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
ALTER TABLE dev_hour_posts ADD COLUMN IF NOT EXISTS merge_sources jsonb;
ALTER TABLE dev_hour_posts ADD COLUMN IF NOT EXISTS credit_body text;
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
    if "season_patch" in state:
        sections = [season_heading(state["season_patch"] + 1)]
    for kind, label in zip(KINDS, PATCH_LABELS):
        lines = [f"• {clean(note)}" for k, note, *_ in state["draft"] if k == kind]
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
        if "season_patch" in s:
            s["season_patch"] += 1
        s["version"] = release(s)
        s["draft"] = []
    else:
        raise Denied("Refresh the draft.")
    s.update(revision=s["revision"] + 1, updated_by=actor)


def poll_body(guild, row):
    if row.get("mode") == "panel":
        label = {"PASSED": "Won", "COMMUNITY_REJECTED": "Lost",
                 "INCONCLUSIVE": "Inconclusive"}.get(row["outcome"])
        if label:
            return f"## Community vote \u00b7 PCL-{row['num']:03} \u00b7 {label}\n**{clean(row['title'])}**"
        return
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
            delivery->>'poll_channel' AS channel,delivery->>'mode' AS mode
        FROM suggestions a JOIN suggestion_settings cfg USING(guild)
        LEFT JOIN dev_hour_posts p ON p.guild=a.guild AND p.key='poll-'||a.num::text
        WHERE a.guild=%s AND a.closed IS NOT NULL
          AND (a.closed >= to_timestamp(%s) OR p.message IS NOT NULL)
          AND ((a.delivery->>'mode'='panel' AND p.key IS NULL)
            OR (a.delivery->>'mode' IS DISTINCT FROM 'panel' AND cfg.config->>'enabled'='true'
                AND a.outcome='PASSED' AND a.yes>a.no AND a.status IS DISTINCT FROM p.status))""", (g, s["active"])).fetchall()
    for row in rows:
        body = poll_body(g, row)
        if body:
            enqueue(c, g, s, f"poll-{row['num']}", body, row["status"])



# This file ships with the running bot. No GitHub token, network poll or webhook.
# Never publish commit bodies, test output or private dashboard text.
@lru_cache(maxsize=1)
def deployed_notes():
    if (os.getenv("RAILWAY_SERVICE_ID") != "5efa954f-8741-41f3-8c42-713dd90f8c16"
            or os.getenv("RAILWAY_ENVIRONMENT_ID") != "38e525fd-1664-4fab-9c23-845ce92e9633"
            or os.getenv("RAILWAY_GIT_BRANCH", "main") != "main"):
        return ()
    return parse_notes((Path(__file__).parent / "team" / "CHANGELOG.md").read_text(encoding="utf-8"))


# Only these public display names may leave the changelog's By field.
DISCORD_CREDITS = {
    "cxal-dev": "cxal",
    "tragiicisbad": "tragiic",
    "70xrightt": "70xrightt",
}


def developer_credit(body):
    author = re.search(r"(?im)^- By[ \t]+[—–-][ \t]+@([a-z0-9-]+)(?=\s|$)", body)
    name = DISCORD_CREDITS.get(author[1].lower()) if author else None
    return f" — Developed by {name}" if name else ""


def parse_notes(text):
    """Read newest-first changelog entries above the last pre-rollout release."""
    entries = []
    for block in re.split(r"(?m)^## (?=\d{4}-\d\d-\d\d )", text)[1:]:
        header, _, body = block.partition("\n")
        parts = re.split(r"\s+(?:—|–|-)\s+", header, maxsplit=2)
        if len(parts) != 3:
            continue
        _, key, title = parts
        if key == "70xrightt-masters-role-01":
            return tuple(reversed(entries))
        if not re.fullmatch(r"[a-zA-Z0-9_-]{3,100}", key):
            continue
        title = re.sub(r"\s*\(PCL-[a-zA-Z0-9]+\)", "", title).strip()
        public = re.findall(r"(?im)^- Public\s+[—–-]\s+([^\n]+)", body)
        changed = re.search(r"(?im)^- Changed\s+[—–-]\s+([^\n]+)", body)
        if not public and not changed:
            continue
        if public:
            if any(x.strip().lower() == "skip" for x in public):
                continue
            copy = [x.strip() for x in public]
        else:
            # Only the public heading is safe by default. Never expose engineering prose.
            if re.search(r"(?i)\b(staff|admin|internal|devhub|chore|refactor|diagnostics?|"
                         r"tests?|ci|dependencies|documentation|database|migration|reporting|private)\b", title):
                continue
            if re.search(r"(?i)\b(disabled by default|default off|not enabled|not live|staging only|"
                         r"behind a flag|disabled pending)\b", changed.group(1)):
                continue
            copy = [title]
        if any(not line or len(line) > 180 or re.search(
                r"(?i)https?://|www\.|@|[<>]|\d{15,}|\b(token|password|secret|credential|api.key)\b",
                line) for line in copy):
            continue
        kind = "Fix" if re.search(r"(?i)\b(fix|fixes|repair|restore)\b", title) else "Feature"
        credit = developer_credit(body)
        entries.append((key, tuple((kind, line + credit) for line in copy)))
    # A missing history boundary must never replay the historic changelog.
    raise ValueError("Missing Dev Hour release boundary")


FIRST_RECAP = (1515283503657259108, 1520569577770057869, 1582787329582436597)
SEASON_START = """## PCL Season 2 · Patch Notes v1
December 14–16

**🎮 Queue & match day**
• Two games can run at once. After Match Ready, open a second queue with its own voice rooms and result card. Waiting players keep priority.
• Use the queue buttons to join, ready up and draft. Match Ready shows both teams side by side with ratings and linked Solo/Duo ranks.
• Spectators can talk and watch streams in either team room. Players stay on their own side.
• Check #match-history for lineups, the winner and rating changes on one card.

**🪙 Captains Draft**
• Bidding starts at 20 coins. Raise by 2 or more in even steps. Only the winner pays and the closest eligible PCL rating becomes the other captain.
• Earn 5 coins per completed rated game and 3 extra for a win. Tap **My coins** during bidding to check your balance.
• Draft cards link Solo/Duo ranks and show role preferences and assigned lanes. After a restart, the bot can resume picks on the same message.

**🏆 Standings & profiles**
• Browse the live top ten or find your rank privately. Role boards count only games played in that role.
• Open **My Profile** for recent form, season records and approved account links. Choose a role under **Synergy & Rivals** to see who you actually faced in lane.
• Seasonal titles and the Hall of Fame recognize standout players. Community stats and private PCL Wrapped recaps use new season tracking once enabled.

**✅ Registration & ranks**
• Signup tickets guide you through remaining steps, accept OP.GG links privately and remind you about unfinished steps. Verified players can submit account links too.
• Master+ verified peak LP can prefill all five role ratings for staff review. Secondary Fill suggestions keep your primary at peak and place other roles two divisions lower.
• Everyone above Diamond shares the Masters+ Discord role. This does not change your PCL rating.
• Fixed ticket channel detection and improved recovery when rank sync or verification is interrupted.

**💬 Community**
• Browse the command directory for examples. Verified players can submit suggestions where enabled. Passed votes appear here with staff decisions.
• Future patches get their own posts so you can scroll back through the season."""


# The first recap combined multiple tasks under one editor. Match its frozen
# text only. In particular john-tickets-20 and rating-sync share one bullet.
RECAP_AUTHORS = {
    "Two games": "cxal",
    "Use the queue": "70xrightt & cxal",
    "Spectators": "cxal",
    "Check #match-history": "70xrightt",
    "Bidding starts": "cxal",
    "Earn 5 coins": "cxal",
    "Draft cards": "cxal",
    "Browse the live": "cxal",
    "Open **My Profile**": "70xrightt & cxal",
    "Seasonal titles": "70xrightt",
    "Signup tickets": "70xrightt",
    "Master+ verified": "cxal & 70xrightt",
    "Everyone above": "70xrightt",
    "Fixed ticket channel": "tragiic & 70xrightt",
    "Browse the command": "70xrightt & cxal",
    "Future patches": "cxal",
}


def credited_recap():
    lines = []
    for line in SEASON_START.splitlines():
        for prefix, names in RECAP_AUTHORS.items():
            if line.startswith("• " + prefix):
                line += " — Developed by " + names
                break
        lines.append(line)
    return "\n".join(lines)


def historical_credits(notes):
    # Only use unambiguous, exact rendered lines from automatic releases.
    candidates = {}
    for key, changes in notes:
        if key == "cxal-auto-releases-01":
            continue  # The launch roundup was compiled by a single editor.
        for _, text in changes:
            original, _, name = text.rpartition(" — Developed by ")
            known = name in DISCORD_CREDITS.values()
            line = "• " + clean(original if known else text)
            candidates.setdefault(line, set()).add("• " + clean(text))
    return {line: next(iter(options)) for line, options in candidates.items() if len(options) == 1}


def queue_credits(c, guild, s, notes):
    if not notes or s.get("credits_backfilled"):
        return
    credits = historical_credits(notes)
    posts = c.execute("""SELECT key,body FROM dev_hour_posts
        WHERE guild=%s AND status='automatic' AND key LIKE 'digest-%%'
          AND message IS NOT NULL AND message<>%s AND due IS NULL AND error IS NULL
        FOR UPDATE""", (guild, FIRST_RECAP[2])).fetchall()
    for post in posts:
        old = post["body"]
        if post["key"] == "digest-s2-1" and old == SEASON_START:
            updated = credited_recap()
        else:
            updated = "\n".join(credits.get(line, line) for line in old.split("\n"))
        if updated != old and len(updated.encode("utf-16-le")) <= PATCH_BYTES:
            c.execute("""UPDATE dev_hour_posts SET credit_body=%s,due=now()
                         WHERE guild=%s AND key=%s""", (updated, guild, post["key"]))
    s["credits_backfilled"] = True
    s["revision"] += 1


def start_season(c, guild, s, notes):
    gid, channel, _ = FIRST_RECAP
    if (guild != gid or s.get("channel") != channel or "season_patch" in s
            or "cxal-auto-releases-01" not in dict(notes)):
        return
    enqueue(c, guild, dict(s, role=None), "digest-s2-1", credited_recap(), "automatic", SHORTCUTS)
    s["season_patch"] = 1
    s["posted_releases"] = sorted(set(s.get("posted_releases", ())) | {"cxal-auto-releases-01"})
    s["revision"] += 1


# Only these three original single-change panels are approved for consolidation.
ORIGINAL_PANELS = ("cxal-draft-roles-01", "70xrightt-proposed-changes-01",
                   "70xrightt-dev-hour-credits-01")


def season_heading(number):
    return f"## PCL Season 2 · Patch Notes v{number}"


def append_change(body, change_line):
    """Keep each category together, counting the final escaped Discord text."""
    kind, text = change_line
    label = f"**{PATCH_LABELS[KINDS.index(kind)]}**"
    bullet = f"• {clean(text)}"
    sections = body.split("\n\n")
    for index, current in enumerate(sections):
        if current.startswith(label + "\n"):
            sections[index] += "\n" + bullet
            break
    else:
        sections.append(label + "\n" + bullet)
    return "\n\n".join(sections)


def consolidate(c, guild, s, notes):
    if (s.get("combined_v2") or s.get("season_patch", 0) < 4
            or (guild, s["channel"]) != FIRST_RECAP[:2]):
        return False
    changes = dict(notes)
    originals = [changes.get(key) for key in ORIGINAL_PANELS]
    if not all(items and len(items) == 1 for items in originals):
        return False
    bodies = [digest(dict(s, season_patch=i, draft=items)) for i, items in enumerate(originals, 1)]
    rows = c.execute("""SELECT key,message,body,ping,due FROM dev_hour_posts
        WHERE guild=%s AND channel=%s AND status='automatic' AND body=ANY(%s)
          AND cardinality(shortcuts)=0 ORDER BY body FOR UPDATE""",
                     (guild, s["channel"], bodies)).fetchall()
    if [r["body"] for r in rows] != bodies:
        return False
    if any(r["due"] or not r["message"] for r in rows):
        return True
    if len({r["message"] for r in rows}) != 3:
        return False
    combined = digest(dict(s, season_patch=1, draft=[items[0] for items in originals]))
    if len(combined.encode("utf-16-le")) > PATCH_BYTES:
        return False
    c.execute("""UPDATE dev_hour_posts SET credit_body=%s,merge_sources=%s,due=now()
                 WHERE guild=%s AND key=%s""", (combined, Jsonb(rows[1:]), guild, rows[0]["key"]))
    if s["season_patch"] == 4:
        s["season_patch"] = 2
    s["combined_v2"] = True
    s["revision"] += 1
    return True


# Public Season 2 posts use the Eastern calendar, independent of staff draft scheduling.
SPLIT_KEYS = ("cxal-chuds-01", "cxal-three-roles-01")


def daily_heading(day, part=1):
    suffix = f" · Part {part}" if part > 1 else ""
    return f"## PCL Season 2 · Patch Notes · {day}{suffix}"


def dated_pages(day, changes, part=1, body=None):
    body = body or daily_heading(day, part)
    for change_line in changes:
        candidate = append_change(body, change_line)
        if len(candidate.encode("utf-16-le")) > PATCH_BYTES:
            yield part, body
            part += 1
            candidate = append_change(daily_heading(day, part), change_line)
        body = candidate
    yield part, body


def settled(row):
    return row["message"] and not any(row[k] for k in ("due", "error", "credit_body", "merge_sources"))


def queue_edit(c, guild, key, body):
    c.execute("""UPDATE dev_hour_posts SET credit_body=%s,due=now()
                 WHERE guild=%s AND key=%s""", (body, guild, key))


def split_december(c, guild, s, notes):
    """Publish the four confirmed Dec 17 bullets before trimming the original message."""
    old = c.execute("""SELECT * FROM dev_hour_posts WHERE guild=%s AND channel=%s
        AND status='automatic' AND split_part(body,chr(10),1)=%s FOR UPDATE""",
        (guild, s["channel"], season_heading(2))).fetchone()
    if not old:
        s["daily_started"] = True
        s["revision"] += 1
        return
    if not settled(old):
        return
    changes = [item for key in SPLIT_KEYS for item in notes[key]]
    bullets = {"• " + clean(text) for _, text in changes}
    lines = old["body"].splitlines()
    if len(bullets) != 4 or any(lines.count(b) != 1 for b in bullets):
        logging.warning("Dev Hour split held: unexpected December notes")
        return
    key = "digest-day-2026-12-17-1"
    replacement = next(dated_pages("2026-12-17", changes))[1]
    target = c.execute("SELECT * FROM dev_hour_posts WHERE guild=%s AND key=%s FOR UPDATE",
                       (guild, key)).fetchone()
    if not target:
        enqueue(c, guild, dict(s, role=None), key, replacement, "automatic")
        return
    if not (settled(target) and target["channel"] == s["channel"] and target["status"] == "automatic"
            and target["body"] == replacement and target["message"] != old["message"]):
        return
    trimmed = "\n".join([daily_heading("2026-12-16")] + [line for line in lines[1:] if line not in bullets])
    queue_edit(c, guild, old["key"], trimmed)
    s["posted_releases"] = sorted(set(s.get("posted_releases", ())).union(SPLIT_KEYS))
    s["daily_started"] = True
    s["revision"] += 1


def daily_release(c, guild, s, notes, now):
    if not s.get("daily_started"):
        split_december(c, guild, s, dict(notes))
        if not s.get("daily_started"):
            return
    seen = set(s.get("posted_releases", ()))
    unseen = [(key, lines) for key, lines in notes if key not in seen]
    if not unseen:
        return
    pending = s.setdefault("pending_days", {})
    today = now.astimezone(ZoneInfo("America/New_York")).date().isoformat()
    for key, _ in unseen:
        if key not in pending:
            pending[key] = today
            s["revision"] += 1
    day = min(pending[key] for key, _ in unseen)
    batch = [(key, items) for key, items in unseen if pending[key] == day]
    prefix = f"digest-day-{day}-"
    rows = c.execute("""SELECT * FROM dev_hour_posts WHERE guild=%s AND channel=%s
        AND status='automatic' AND key LIKE %s FOR UPDATE""", (guild, s["channel"], prefix + "%")).fetchall()
    if any(not settled(row) for row in rows):
        return
    last = max(rows, key=lambda row: int(row["key"].removeprefix(prefix)), default=None)
    number = int(last["key"].removeprefix(prefix)) if last else 1
    changes = (item for _, items in batch for item in items)
    for part, body in dated_pages(day, changes, number, last["body"] if last else None):
        if last and part == number:
            if body != last["body"]:
                queue_edit(c, guild, last["key"], body)
        else:
            enqueue(c, guild, s if part == 1 else dict(s, role=None), prefix + str(part), body, "automatic")
    for key, _ in batch:
        seen.add(key)
        pending.pop(key)
    s["posted_releases"] = sorted(seen)
    s["revision"] += 1


def rolling_release(c, guild, s, notes):
    if not notes or not s["active"]:
        return
    if consolidate(c, guild, s, notes):
        return
    seen = set(s.get("posted_releases", ()))
    unseen = [(key, lines) for key, lines in notes if key not in seen]
    if not unseen:
        return
    number = s.get("season_patch", 0)
    if number < 2:
        return auto_release(c, guild, s, unseen)
    panel = c.execute("""SELECT key,body,message,due FROM dev_hour_posts
        WHERE guild=%s AND channel=%s AND status='automatic'
          AND split_part(body,chr(10),1)=%s FOR UPDATE""",
                      (guild, s["channel"], season_heading(number))).fetchone()
    if not panel:
        return auto_release(c, guild, s, unseen)
    if panel["due"] or not panel["message"]:
        return  # Wait for the durable edit or send to settle before extending it.
    body = panel["body"]
    overflow = []
    for key, lines in unseen:
        for line in lines:
            if overflow:
                overflow.append(line)
                continue
            candidate = append_change(body, line)
            if len(candidate.encode("utf-16-le")) > PATCH_BYTES:
                overflow.append(line)
            else:
                body = candidate
    if body != panel["body"]:
        c.execute("""UPDATE dev_hour_posts SET credit_body=%s,due=now()
                     WHERE guild=%s AND key=%s""", (body, guild, panel["key"]))
    if overflow:
        auto_release(c, guild, s, [(unseen[-1][0], overflow)])
    s["posted_releases"] = sorted(seen.union(key for key, _ in unseen))
    s["revision"] += 1


def auto_release(c, guild, s, notes):
    """Under the settings row lock, commit seen IDs, version and outbox together."""
    if not s["active"] or not notes:
        return
    seen = set(s.get("posted_releases", []))
    pending = []

    def flush():
        if pending:
            preview = dict(s, draft=pending)
            s["version"] = release(preview)
            version = ".".join(map(str, s["version"]))
            enqueue(c, guild, s, "digest-" + version, digest(preview), "automatic")
            if "season_patch" in s:
                s["season_patch"] += 1
            pending.clear()

    for key, changes in notes:
        if key in seen:
            continue
        for change_line in changes:
            if len(digest(dict(s, draft=pending+[change_line])).encode("utf-16-le")) > PATCH_BYTES:
                flush()
            pending.append(change_line)
        seen.add(key)
    if pending:
        flush()
        s["posted_releases"] = sorted(seen)
        s["revision"] += 1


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
        if action == "tick" and s["active"]:
            try:
                notes = deployed_notes()
            except (OSError, ValueError) as exc:
                logging.warning("Dev Hour release file unavailable (%s)", type(exc).__name__)
            else:
                queue_credits(c, g, s, notes)
                start_season(c, g, s, notes)
                if ((g, s["channel"]) == FIRST_RECAP[:2] and notes
                        and (s.get("daily_started") or set(SPLIT_KEYS).issubset(dict(notes)))):
                    daily_release(c, g, s, notes, now)
                else:
                    rolling_release(c, g, s, notes)
        if action not in ("read", "tick"):
            if revision != s["revision"]:
                raise Denied("This preview changed. Refresh before continuing.")
            if action == "approve" and s["draft"]:
                if c.execute("""SELECT 1 FROM dev_hour_posts
                                WHERE guild=%s AND merge_sources IS NOT NULL""", (g,)).fetchone():
                    raise Denied("Patch history is being combined. Check delivery status before publishing.")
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
              AND (p.key LIKE 'digest-%%' OR cfg.config->>'enabled'='true'
                   OR EXISTS (SELECT 1 FROM suggestions a WHERE a.guild=p.guild
                              AND p.key='poll-'||a.num::text AND a.delivery->>'mode'='panel'))
            ORDER BY due, (p.key='digest-s2-1') DESC, p.key FOR UPDATE OF p SKIP LOCKED LIMIT 1""", (g,)).fetchone()
        if row:
            c.execute("""UPDATE dev_hour_posts SET attempted=true,attempts=attempts+1,
                       due=now()+interval '3 minutes' WHERE guild=%s AND key=%s""", (g, row["key"]))
        return row


def finish(row, message=None, error=None):
    with tx() as c:
        if row.get("credit_body") and not error:
            saved = c.execute("""UPDATE dev_hour_posts SET body=credit_body,credit_body=NULL,
                         merge_sources=NULL,due=NULL,error=NULL
                         WHERE guild=%s AND key=%s AND attempts=%s AND message=%s AND credit_body IS NOT NULL""",
                      (row["guild"], row["key"], row["attempts"] + 1, message))
            if saved.rowcount and row.get("merge_sources"):
                for source in row["merge_sources"]:
                    c.execute("""UPDATE dev_hour_posts SET status='retired'
                                 WHERE guild=%s AND key=%s AND message=%s""",
                              (row["guild"], source["key"], source["message"]))
            return
        # If a decision changed during the send, keep the ID and queue the newer edit.
        c.execute("""UPDATE dev_hour_posts SET message=coalesce(%s,message),error=%s,
            due=CASE WHEN status<>%s THEN now() WHEN %s::boolean
                THEN now()+make_interval(secs=>least(600,15*attempts)) ELSE NULL END
            WHERE guild=%s AND key=%s AND attempts=%s""",
                  (message, error, row["status"], bool(error), row["guild"], row["key"], row["attempts"] + 1))
