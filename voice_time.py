"""Observed human voice presence. No channel IDs, audio, or pair histories are persisted."""

import asyncio
import logging
from collections import defaultdict, deque
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import database

ET = ZoneInfo("America/New_York")
MAX_GAP = timedelta(seconds=90)
log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS voice_clock(
 guild bigint PRIMARY KEY, started timestamptz NOT NULL, through_at timestamptz NOT NULL,
 connected integer NOT NULL DEFAULT 0, peak integer NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS voice_days(
 guild bigint NOT NULL, season uuid REFERENCES title_seasons, day date NOT NULL,
 seconds bigint NOT NULL, PRIMARY KEY(guild,season,day));
CREATE TABLE IF NOT EXISTS wrapped_voice(
 guild bigint NOT NULL, season uuid REFERENCES title_seasons, member_id bigint NOT NULL,
 seconds bigint NOT NULL, longest bigint NOT NULL, days integer NOT NULL,
 last_day date NOT NULL, streak integer NOT NULL, best integer NOT NULL,
 PRIMARY KEY(guild,season,member_id));
"""


def duration(seconds):
    hours, minutes = divmod(int(seconds) // 60, 60)
    return f"{hours:,}h {minutes:02d}m" if seconds >= 60 or not seconds else "<1m"


def occupants(guild):
    afk = getattr(guild.afk_channel, "id", None)
    return {m.id for channel in guild.voice_channels if channel.id != afk
            for m in channel.members if not m.bot and not 900001 <= m.id <= 900010}


def split(start, end, seasons):
    """Use UTC elapsed seconds even when the Eastern day is 23 or 25 hours."""
    for sid, boundary in seasons:
        stop = min(end, boundary) if boundary else end
        while start < stop:
            day = start.astimezone(ET).date()
            midnight = datetime.combine(day + timedelta(days=1), time.min, ET).astimezone(UTC)
            until = min(midnight, stop)
            yield sid, day, start, until
            start = until
        if start == end:
            break


def totals(samples, cursor, seasons):
    daily = defaultdict(int)
    people = defaultdict(lambda: [0, 0])
    starts = {sid: boundary for (prev, boundary), (sid, _) in zip(seasons, seasons[1:])}
    for (at, active), (end, _) in zip(samples, samples[1:]):
        if not active or end <= cursor or end - at > MAX_GAP:
            continue
        for sid, day, left, right in split(max(at, cursor), end, seasons):
            seconds = int((right - left).total_seconds())
            daily[sid, day] += seconds * len(active)
            for uid, joined in active.items():
                row = people[sid, day, uid]
                row[0] += seconds
                origin = max(joined, starts.get(sid, joined))
                row[1] = max(row[1], int((right - origin).total_seconds()))
    return daily, people


def persist(guild, samples):
    first, last = samples[0][0], samples[-1][0]
    with database.connect() as db:
        db.execute("""INSERT INTO voice_clock(guild,started,through_at) VALUES (%s,%s,%s)
                      ON CONFLICT DO NOTHING""", (guild, first, first))
        cursor = db.execute("SELECT through_at FROM voice_clock WHERE guild=%s FOR UPDATE",
                            (guild,)).fetchone()[0]
        if cursor >= last:
            return
        # Include the most recent prior finalization to cap sessions crossing a rollover.
        seasons = db.execute("""SELECT id,date_trunc('second',finalized) FROM title_seasons
            WHERE finalized IS NULL OR finalized >= COALESCE(
                (SELECT max(finalized) FROM title_seasons WHERE finalized<=%s), %s)
            ORDER BY finalized NULLS LAST""", (first, first)).fetchall()
        if not seasons or seasons[-1][1] is not None:
            raise RuntimeError("No active voice season")
        daily, people = totals(samples, cursor, seasons)
        with db.cursor() as c:
            if daily:
                c.executemany("""INSERT INTO voice_days VALUES (%s,%s,%s,%s)
                    ON CONFLICT(guild,season,day) DO UPDATE
                    SET seconds=voice_days.seconds+excluded.seconds""",
                    [(guild, sid, day, n) for (sid, day), n in daily.items()])
            if people:
                c.executemany("""INSERT INTO wrapped_voice AS v
                    VALUES (%s,%s,%s,%s,%s,1,%s,1,1)
                    ON CONFLICT(guild,season,member_id) DO UPDATE SET
                    seconds=v.seconds+excluded.seconds, longest=greatest(v.longest,excluded.longest),
                    days=v.days+(excluded.last_day>v.last_day)::integer,
                    last_day=excluded.last_day,
                    streak=CASE excluded.last_day-v.last_day WHEN 0 THEN v.streak
                        WHEN 1 THEN v.streak+1 ELSE 1 END,
                    best=greatest(v.best,CASE WHEN excluded.last_day=v.last_day+1
                        THEN v.streak+1 ELSE 1 END)""",
                    [(guild, sid, uid, n, longest, day)
                     for (sid, day, uid), (n, longest) in people.items()])
        peak = max(len(active) for at, active in samples if at >= cursor)
        db.execute("""UPDATE voice_clock SET through_at=%s,connected=%s,peak=greatest(peak,%s)
                      WHERE guild=%s""", (last, len(samples[-1][1]), peak, guild))


def community(db, guild, season, now):
    today = now.astimezone(ET).date()
    row = db.execute("""SELECT started,through_at,connected,peak FROM voice_clock
                        WHERE guild=%s""", (guild,)).fetchone()
    if not row:
        return None
    started, through, connected, peak = row
    counts = db.execute("""SELECT sum(seconds) FILTER (WHERE day=%s),
        sum(seconds) FILTER (WHERE day>=%s), sum(seconds) FILTER (WHERE day>=%s),
        sum(seconds) FILTER (WHERE season=%s), sum(seconds)
        FROM voice_days WHERE guild=%s""",
        (today, today - timedelta(days=today.weekday()), today.replace(day=1), season, guild)).fetchone()
    return dict(today=duration(counts[0] or 0), week=duration(counts[1] or 0),
                month=duration(counts[2] or 0), season=duration(counts[3] or 0),
                lifetime=duration(counts[4] or 0), since=started.astimezone(ET).date().isoformat(),
                connected=connected if now - through <= MAX_GAP else None, peak=peak)


def personal(db, guild, season, uid):
    row = db.execute("""SELECT seconds,longest,days,best FROM wrapped_voice
        WHERE guild=%s AND season=%s AND member_id=%s""", (guild, season, uid)).fetchone()
    if row:
        seconds, longest, days, streak = row
        return dict(total=duration(seconds), longest=duration(longest), days=days, streak=streak)


class Tracker:
    """Keep a bounded retry buffer. Only credit intervals actually observed online."""

    def __init__(self, bot, guild_id):
        self.bot = bot
        self.guild_id = guild_id
        self.samples = deque(maxlen=2048)
        self.task = None
        self.online = False
        self.guild = None

    def record(self, at, members):
        if self.samples:
            previous, active = self.samples[-1]
            if at < previous:
                return
            if at - previous > MAX_GAP:
                active = {}
        else:
            active = {}
        self.samples.append((at, {uid: active.get(uid, at) for uid in members}))

    def observe(self):
        guild = self.bot.get_guild(self.guild) if self.online else None
        self.record(datetime.now(UTC).replace(microsecond=0),
                    occupants(guild) if guild and not guild.unavailable else set())

    async def ready(self):
        gid = self.guild_id()
        if not gid:
            return
        if gid != self.guild:
            self.samples.clear()
            self.guild = gid
        self.online = True
        self.observe()
        if not self.task or self.task.done():
            self.task = asyncio.create_task(self.worker(), name="PCL voice presence")

    async def offline(self):
        if self.online:
            self.online = False
            self.observe()

    async def changed(self, member, before, after):
        if self.online and member.guild.id == self.guild and before.channel != after.channel:
            self.observe()

    async def availability(self, guild):
        if self.online and guild.id == self.guild:
            self.observe()

    async def guild_changed(self, before, after):
        if before.afk_channel != after.afk_channel:
            await self.availability(after)

    async def channel_deleted(self, channel):
        await self.availability(channel.guild)

    async def worker(self):
        while not self.bot.is_closed():
            await asyncio.sleep(30)
            try:
                if self.online:
                    self.observe()
                if len(self.samples) < 2:
                    continue
                batch = list(self.samples)
                await asyncio.to_thread(persist, self.guild, batch)
                while len(self.samples) > 1 and self.samples[0] is not batch[-1]:
                    if self.samples[0][0] > batch[-1][0]:
                        break
                    self.samples.popleft()
            except Exception as exc:
                log.warning("Voice time checkpoint deferred (%s)", type(exc).__name__)


def install(bot, guild_id):
    tracker = Tracker(bot, guild_id)
    for event in ("on_ready", "on_resumed"):
        bot.add_listener(tracker.ready, event)
    bot.add_listener(tracker.offline, "on_disconnect")
    bot.add_listener(tracker.guild_changed, "on_guild_update")
    bot.add_listener(tracker.channel_deleted, "on_guild_channel_delete")
    bot.add_listener(tracker.changed, "on_voice_state_update")
    for event in ("on_guild_available", "on_guild_unavailable"):
        bot.add_listener(tracker.availability, event)
