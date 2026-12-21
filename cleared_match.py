"""Temporary website-admin recovery for the one cleared Open match.

Only an authenticated preview and a second, matching POST can score it.
Never restore or mutate the queue, roll back other games or reopen predictions.
"""
from datetime import datetime, timezone
from hashlib import sha256
import json
import logging
import re

from aiohttp import web
import discord
import psycopg

import captain_auction
import community_store
import database
import match_history_ui
import match_posts
import staff_audit
import wrapped_store

# The incident was on the evening of Dec 20, Eastern time. Pin the complete
# ordered rating vector from the reported board without publishing player data.
START = datetime(2026, 12, 21, 0, tzinfo=timezone.utc)
END = datetime(2026, 12, 21, 5, tzinfo=timezone.utc)
EXPIRES = datetime(2026, 12, 24, tzinfo=timezone.utc)
RATINGS = "69cd7d2c61b5fbb3e35c8356bbaaec38e00f767b9892f193ab3fea2be40ca699"
LANES = ("Top", "Jungle", "Mid", "ADC", "Support")
TITLE = "🌐 Open - All Ranks | PCL Match Ready • Game #80"
ROW = re.compile(r"\*\*(Top|Jungle|Mid|ADC|Support)\*\* · <@!?(\d+)> · .*?\*\*([\d,]+)\*\*")
KEY = "recovered-open-game-80-dec20"
LOG = logging.getLogger(__name__)


def available():
    return datetime.now(timezone.utc) < EXPIRES


def require(ok, message):
    if not ok:
        raise web.HTTPConflict(text=message)


def digest(data):
    return sha256(repr(data).encode()).hexdigest()


def read_teams(embed):
    sides = []
    for label in ("🔵 BLUE TEAM", "🔴 RED TEAM"):
        fields = [f for f in embed.fields if f.name.splitlines()[0] == label]
        rows = []
        for field in fields:
            for line in field.value.splitlines():
                m = ROW.search(line)
                require(m and "Emergency Fill" not in line, "Unrecognized Game #80 player row.")
                rows.append((int(m[2]), m[1], int(m[3].replace(",", ""))))
        require(tuple(r[1] for r in rows) == LANES, "Game #80 lane assignments are incomplete.")
        total = sum(r[2] for r in rows)
        require(fields[0].name == f"{label}\n{total:,} Rating", "Team total mismatch.")
        sides.extend(rows)
    require(len({r[0] for r in sides}) == 10 and digest(tuple(r[2] for r in sides)) == RATINGS,
            "The original roster does not match the reported Game #80.")
    return sides


async def original(guild):
    channels = [ch for ch in guild.text_channels if ch.name == "queues"]
    require(len(channels) == 1, "Could not identify #queues.")
    matches = []
    async for msg in channels[0].history(limit=300, after=START, before=END, oldest_first=False):
        if (msg.author.id == guild.me.id and not msg.webhook_id and len(msg.embeds) == 1
                and msg.embeds[0].title == TITLE and START <= discord.utils.snowflake_time(msg.id) < END):
            matches.append(msg)
    require(len(matches) == 1, "Expected one original Game #80 team post in #queues.")
    message = matches[0]
    return message.id, read_teams(message.embeds[0])


def verify_successor(db, post, actor, top):
    # A crash between the #queues send and the first checkpoint means a
    # later clear can only log Queue cleared, without a match ID. Require
    # independent evidence that this exact team post has been superseded.
    require(actor == top, "The reporting Blue top player must confirm this interrupted match.")
    saved = db.execute("SELECT payload FROM bot_queue_state WHERE id=1").fetchone()
    require(saved, "Queue checkpoint unavailable.")
    state = json.loads(saved[0]) if isinstance(saved[0], str) else saved[0]
    slots = (state, state.get("other_game") or {})
    require(not any(slot.get("game_number") == 80 or slot.get("teams_message") == post
                    for slot in slots) and str(post) not in state.get("pending_results", {}),
            "The saved queue still references Game #80.")
    require(any((slot.get("game_number") or 0) > 80 for slot in slots)
            and db.execute("SELECT 1 FROM pcl_game_counter WHERE id=1 AND last_number>80").fetchone(),
            "No later signup could be verified.")


def inspect_game(db, guild, post, ids, actor):
    require(not db.execute("SELECT 1 FROM title_seasons WHERE finalized >= %s",
                           (discord.utils.snowflake_time(post),)).fetchone(),
            "The season has changed. Game #80 needs review.")
    require(not db.execute("""SELECT 1 FROM matches WHERE result_message_id > %s
                            AND relationship_ids && %s::bigint[]""", (post, ids)).fetchone(),
            "A later result involves one of these players. Review streaks before scoring.")
    voice = db.execute("SELECT data FROM voice_games WHERE guild_id=%s AND game_id=%s",
                       (guild, post)).fetchone()
    if voice:
        v = voice[0]
        require(not v.get("test_mode") and not v.get("synthetic") and v.get("mode") == "balanced"
                and v.get("game_number") == 80 and sorted(v["blue"]) == sorted(ids[:5])
                and sorted(v["red"]) == sorted(ids[5:]), "The saved teams disagree with the original post.")
    pool = db.execute("SELECT number,state FROM pcl_pools WHERE guild=%s AND post=%s FOR UPDATE",
                      (guild, post)).fetchone()
    require(pool is None or pool == (80, "void"), "Prediction status needs review.")
    cancelled = db.execute("""SELECT 1 FROM pcl_audit_events WHERE guild=%s AND game=%s
        AND action='Match cancelled' AND outcome='success'""", (guild, post)).fetchone()
    if not cancelled and not pool:
        verify_successor(db, post, actor, ids[0])


def score(db, app, guild, actor, post, players):
    ids = [p["discord_id"] for p in players]
    labels = [f"{app.role_emoji(r)} {app.role_display_name(r)}: {p['name']}"
              for r, p in zip(LANES * 2, players)]
    blue, red = app.calculate_current_team_totals(players[:5], players[5:])
    match = database.save_match("blue", labels[:5], labels[5:], blue, red, app.BASE_RATING_CHANGE,
                                assignments=players, mode="open", transaction=db, result_message_id=post)
    require(match is not None, "A result already exists for Game #80.")
    if captain_auction.enabled():
        captain_auction.settle(db, guild, match, players, set(ids[:5]))
    community_store.game(db, guild, match, "open", "blue", players, blue, red, 400)
    observations = wrapped_store.before_result(db, players)
    changes, overall = {}, {}
    for i, (uid, lane) in enumerate(zip(ids, LANES * 2)):
        delta, _ = database.update_player_after_match(uid, lane, won=i < 5, transaction=db)
        changes[uid] = (None, delta)
        overall[uid] = app.update_overall_rating_from_selected_roles(uid, transaction=db)
    wrapped_store.after_result(db, observations, match)
    staff_audit.record(db, guild, actor, "Matches", "Match result", source="Website",
                       game=match, key=KEY, reason="Cleared Open match recovery",
                       resulting={"winner": "blue", "post": post, "number": 80, "changes": changes})
    return match, changes, overall


def process(app, guild, actor, post, rows, body):
    ids = [r[0] for r in rows]
    with database.connect() as db:
        db.execute("SET LOCAL lock_timeout='4s'")
        db.execute("SELECT pg_advisory_xact_lock(737015204303)")
        saved = db.execute("SELECT id,winner FROM matches WHERE result_message_id=%s", (post,)).fetchone()
        if saved:
            return dict(status="recorded", result=f"Game #80 already recorded. {saved[1].title()} won. "
                        f"Match ID {saved[0]}. No changes made."), None
        require(not db.execute("SELECT 1 FROM pcl_audit_events WHERE guild=%s AND ref=%s",
                               (guild, staff_audit.reference(guild, KEY))).fetchone(),
                "Game #80 already has a recovery receipt. Review the audit log.")
        inspect_game(db, guild, post, ids, actor)
        versions = db.execute("""SELECT discord_id,xmin::text FROM players WHERE discord_id=ANY(%s::bigint[])
                               ORDER BY discord_id FOR UPDATE""", (ids,)).fetchall()
        require(len(versions) == 10, "One or more players are no longer registered.")
        players, lines = [], []
        for uid, lane, rating in rows:
            p = database.get_player(uid, transaction=db)
            require(p["role_ratings"][lane] == rating, "A lane rating has changed since Game #80.")
            players.append(dict(p, assigned_role=lane))
            lines.append(f"{lane} · {p['name']} · {rating:,}")
        snapshot = digest((guild, actor, post, rows, versions))
        if body["action"] == "review80":
            return dict(status="pending", blue=lines[:5], red=lines[5:], snapshot=snapshot,
                        result="Check both teams. Recording Blue updates all ten records, ratings and match "
                               "rewards. Refunded predictions stay void."), None
        require(body["action"] == "recover80" and body.get("snapshot") == snapshot,
                "Review Game #80 again before recording the result.")
        match, changes, overall = score(db, app, guild, actor, post, players)
        receipt = dict(status="recorded", result=f"Game #80 recorded. Blue won. Match ID {match}.")
        return receipt, (players, changes, overall)


async def publish(app, guild, actor, post, details, receipt):
    players, changes, overall = details
    try:
        app.bot.leaderboard_post.request(result=True)
        channel = match_posts.history(guild)
        if not match_posts.allowed(guild, channel):
            raise ValueError("No history access")
        card = match_history_ui.build(post, "Game #80 • Open - All Ranks", players[:5], players[5:],
                                      app.role_emoji, app.role_display_name,
                                      winner="blue", actor=actor, changes=changes)
        await match_posts.render(channel, post, None, card, reopen=True)
        receipt["result"] += " Posted in #match-history."
    except Exception as exc:
        LOG.warning("Recovery history delivery failed (%s)", type(exc).__name__)
        receipt["result"] += " Discord history delivery failed. Do not rescore."
    try:
        unsynced = 0
        for uid, rating in overall.items():
            if not await app.sync_member_rank_role(guild.get_member(uid), rating):
                unsynced += 1
        await app.update_winrate_channel(guild)
        if unsynced:
            receipt["result"] += f" Check {unsynced} Discord rank syncs."
    except Exception as exc:
        LOG.warning("Recovery rank sync failed (%s)", type(exc).__name__)
        receipt["result"] += " Check Discord rank sync."


async def handle(app, guild, member, body):
    if not available() or not app.can_set_roles(guild, member):
        raise web.HTTPForbidden(text="This recovery requires a PCL administrator.")
    try:
        post, rows = await original(guild)
        async with app.result_lock, app.team_generation_lock:
            current = await guild.fetch_member(member.id)
            if not app.can_set_roles(guild, current) or not any(r.id == 1515379329566245054 for r in current.roles):
                raise web.HTTPForbidden(text="Administrator access changed.")
            require(app.queue_snapshot_restored and app.bot.is_ready(), "Queue recovery is still running.")
            require(post not in (app.last_teams_message_id, (app.other_game or {}).get("teams_message"))
                    and str(post) not in app.pending_results, "Game #80 is still active or pending delivery.")
            receipt, details = process(app, guild.id, member.id, post, rows, body)
    except discord.HTTPException as exc:
        raise web.HTTPConflict(text="Could not verify the original #queues post and admin access.") from exc
    except psycopg.Error as exc:
        LOG.warning("Game recovery database check failed (%s, %s)", type(exc).__name__, exc.sqlstate)
        raise web.HTTPConflict(text="Database check failed. Review Game #80 again to check its status.") from exc
    if details:
        await publish(app, guild, member.id, post, details, receipt)
    return receipt
