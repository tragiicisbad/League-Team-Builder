"""Read-only, Verified-member view of the current Discord leaderboard."""
import asyncio
from datetime import datetime
import logging
import re
import time

from aiohttp import web

import interactive_board as board
import captain_standings
from database import SEASONAL_PLAYER, connect
from draft_ranks import draft_snapshot
from historical_identity_recovery import resolve
from pcl_ratings import ROLES, rank_for_rating
from player_relationships import Record, ranking, summarize, tournament_evidence
from profile_accounts import approved_profile_urls
from seasonal_title_storage import Changed


HEADERS = {"Cache-Control": "private, no-store", "Vary": "Cookie",
           "X-Robots-Tag": "noindex, nofollow"}


def _rows(scope, role):
    # Discord owns eligibility, ordering and identity-verified lane records.
    entries = board.read_rows(scope, board.Filters(board=role, minimum=1))
    ids = [entry.uid for entry in entries]
    changes = {}
    preferences = {}
    if ids:
        with connect() as conn:
            rows = conn.execute("""
                SELECT discord_id, season_rating_change, primary_role, secondary_role
                FROM players WHERE discord_id = ANY(%s)
            """, (ids,)).fetchall()
        for uid, delta, primary, secondary in rows:
            if role == "Overall":
                changes[uid] = delta
            preferences[uid] = [lane for lane in (primary, secondary) if lane in (*ROLES, "Fill")]
    return entries, changes, preferences, approved_profile_urls(ids)


def _player(entry, viewer, role, changes, preferences, profiles, ranks):
    shared = entry.token and re.fullmatch(r"[0-9a-f]{32}", entry.token)
    return {
        "name": entry.name or "Player", "rating": entry.rating,
        "rank": "Captain" if role == "Captains" else rank_for_rating(entry.rating), "role": role,
        "wins": entry.wins, "losses": entry.losses, "games": entry.games,
        "rate": float(entry.rate) * 100, "season_change": changes.get(entry.uid),
        "is_me": entry.uid == viewer,
        "profile_url": f"/players/{entry.token}" if shared else None,
        "opgg_url": profiles.get(entry.uid),
        "solo_rank": ranks.get(profiles.get(entry.uid)),
        "preferred_roles": preferences.get(entry.uid, []),
    }


def _current_games(conn):
    # Use the same live-only evidence and deduplication as Discord's lane boards.
    rows = conn.execute("""
        SELECT m.id, m.date_played, lower(m.winner), 'Current season', '',
               m.relationship_ids, m.relationship_roles, m.relationship_mode,
               m.blue_team, m.red_team, m.id, l.fingerprint, l.identities, l.provenance
        FROM matches m LEFT JOIN history_links l ON m.id = l.live_id
    """).fetchall()
    evidence = (tournament_evidence(conn, None, live_only=True)
                if any(row[5] is None and row[7] is None for row in rows) else {})
    for _, _, game, _, _ in resolve(rows, evidence):
        if game and not any(900001 <= uid <= 900010 for uid in game.ids):
            yield game


def _season(scope, viewer):
    with connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        player = conn.execute(f"""
            SELECT p.rating, p.wins, p.losses, p.season_rating_change, p.streak,
                   p.top_rating, p.jungle_rating, p.mid_rating, p.adc_rating, p.support_rating
            FROM players p WHERE p.discord_id = %s AND {SEASONAL_PLAYER}
        """, (viewer, *scope)).fetchone()
        if not player:
            return None
        captain = captain_standings.current(conn)[viewer].stats()
        sides = {"blue": 0, "red": 0}
        games = []
        for game in _current_games(conn):
            sides[game.winner] += 1
            if viewer in game.ids:
                games.append(game)

        # Legacy public_history flags alone are not explicit profile consent.
        peers = {uid for game in games for uid in game.ids if uid != viewer}
        names = dict(conn.execute(f"""
            SELECT p.discord_id, p.name FROM players p
            WHERE p.discord_id = ANY(%s::bigint[]) AND {SEASONAL_PLAYER}
              AND p.public_history AND p.pcl_profile_key ~ '^[0-9a-f]{{32}}$'
        """, (list(peers), *scope)).fetchall()) if peers else {}

    rating, wins, losses, season_change, streak, *ratings = player
    records = {role: Record() for role in ROLES}
    timeline = []
    for game in games:
        index = game.ids.index(viewer)
        side = "blue" if index < 5 else "red"
        lane, won = game.roles[index], side == game.winner
        if lane in records:
            records[lane].add(won)
        try:
            played = datetime.strptime(game.played, "%Y-%m-%d %H:%M")
        except (TypeError, ValueError):
            # A verified result with an unknown date cannot anchor a chart.
            continue
        timeline.append((played, game.number, {"day": played.date().isoformat(),
                                             "role": lane, "side": side, "won": won}))

    summaries = {role: summarize(games, viewer, role=None if role == "Overall" else role)
                 for role in board.ROLES}
    payload = {
        "stats_hidden": False,
        "captain": captain,
        "overall": {"rating": rating, "wins": wins, "losses": losses, "games": wins + losses,
                    "season_change": season_change, "streak": streak},
        "sides": sides,
        "matches": [row for _, _, row in sorted(timeline)],
        "roles": [{"role": lane, "rating": value, "games": records[lane].games,
                   "wins": records[lane].wins, "losses": records[lane].losses}
                  for lane, value in zip(ROLES, ratings)],
    }
    return payload, names, summaries


def _pairs(names, summaries, verified):
    def frequent(records):
        allowed = {uid: record for uid, record in records.items() if uid in verified and names.get(uid)}
        return [{"name": names[uid], "wins": allowed[uid].wins, "games": allowed[uid].games}
                for uid in ranking(allowed, "frequent")[:5]]

    return {role: {"teammates": frequent(summary.teammates),
                   "opponents": frequent(summary.opponents)}
            for role, summary in summaries.items()}


class _SoloRanks:
    """Share only display labels across viewers. Never store player associations."""

    def __init__(self):
        self.cache = {}
        self.lock = asyncio.Lock()

    async def read(self, profiles):
        if not profiles:
            return {}, {}
        async with self.lock:
            now = time.monotonic()
            # Bound the existing three-second Discord lookup to one batch per refresh.
            urls = dict.fromkeys(profiles.values())
            def expiry(url):
                return self.cache.get(url, (None, 0))[1]
            # New profiles come before retries so slow sites cannot starve later rows.
            batch = sorted((url for url in urls if expiry(url) <= now), key=expiry)[:12]
            if batch:
                try:
                    fresh = await draft_snapshot(dict(enumerate(batch)))
                except Exception:
                    logging.warning("Optional standings Solo/Duo lookup unavailable")
                    fresh = {}
                for url in batch:
                    label = fresh.get(url)
                    self.cache.pop(url, None)
                    self.cache[url] = (label, time.monotonic() + (300 if label else 60))
                while len(self.cache) > 512:
                    self.cache.pop(next(iter(self.cache)))
            ranks = {url: self.cache[url][0] for url in urls if expiry(url) > time.monotonic()}
        # The association may have changed while waiting for a batch or a concurrent read.
        approved = await asyncio.to_thread(approved_profile_urls, list(profiles))
        return {uid: url for uid, url in profiles.items() if approved.get(uid) == url}, ranks


def member_standings(auth, profile_scope, *, personal=False):
    # Bound the concurrent season reads without caching private player data.
    capacity = asyncio.Semaphore(3)
    solo = _SoloRanks()

    def hidden(status):
        empty = {"matches": [], "roles": []} if personal else {"leaderboard": []}
        return web.json_response({"stats_hidden": True, **empty}, status=status, headers=HEADERS)

    async def handle(req):
        role = req.query.get("role", "Overall")
        if (personal and req.query) or role not in board.ROLES + ("Captains",):
            return hidden(400)
        if not auth.configured or not profile_scope:
            return hidden(503)
        try:
            async with capacity:
                session = await asyncio.to_thread(auth.current, req)
                if not session:
                    return hidden(401)
                viewer = int(session[0])
                scope = profile_scope()
                if viewer not in scope[2]:
                    return hidden(403)
                if personal:
                    season = await asyncio.to_thread(_season, scope, viewer)
                    if season is None:
                        return hidden(403)
                else:
                    entries, changes, preferences, profiles = await asyncio.to_thread(_rows, scope, role)
                    profiles, ranks = await solo.read(profiles)
            # Discord roles can change while a long lane query is running.
            verified = set(profile_scope()[2])
            if viewer not in verified:
                return hidden(403)
            if personal:
                payload, names, summaries = season
                payload["pairs"] = _pairs(names, summaries, verified)
                return web.json_response(payload, headers=HEADERS)
            players = [_player(entry, viewer, role, changes, preferences, profiles, ranks)
                       for entry in entries if entry.uid in verified]
            return web.json_response({"stats_hidden": False, "role": role,
                                      "leaderboard": players}, headers=HEADERS)
        except Changed:
            return hidden(503)
        except Exception:
            logging.warning("Member standings temporarily unavailable")
            return hidden(503)

    return handle
