"""Read-only, Verified-member view of current and archived PCL standings."""
import asyncio
from datetime import datetime
import hmac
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
                SELECT discord_id, season_rating_change, primary_role, secondary_role, third_role
                FROM players WHERE discord_id = ANY(%s)
            """, (ids,)).fetchall()
        for uid, delta, primary, secondary, third in rows:
            if role == "Overall":
                changes[uid] = delta
            preferences[uid] = list(dict.fromkeys(
                lane for lane in (primary, secondary, third) if lane in (*ROLES, "Fill")))
    return entries, changes, preferences, approved_profile_urls(ids)


def _archive(conn, scope):
    # A rollover receipt survives custom season names. Legacy archives may
    # lack a receipt, so accept only an unambiguous Season 1 label there.
    archives = conn.execute("""
        SELECT h.season_name, h.archived_at, r.detail, r.guild,
               count(*), count(DISTINCT h.discord_id)
        FROM season_player_history h
        LEFT JOIN title_seasons t ON t.name=h.season_name AND t.archived=h.archived_at
        LEFT JOIN season_receipts r ON r.season=t.id
        WHERE h.archived_at<>'' AND (t.id IS NULL OR t.finalized IS NOT NULL)
        GROUP BY h.season_name, h.archived_at, r.detail, r.guild
    """).fetchall()
    candidates = []
    for name, stamp, detail, guild, total, unique in archives:
        if guild is not None and guild != scope[0]:
            continue
        number = (detail or {}).get("ending", {}).get("number")
        if number == 1 or (number is None and re.fullmatch(
                r"(?:pcl[ -]+)?s(?:eason)? *0?1", name.strip(), re.I)):
            candidates.append((name, stamp, total == unique))
    if len(candidates) != 1 or not candidates[0][2]:
        return None
    name, stamp, _ = candidates[0]
    return name, stamp


def _archived_games(conn, archive):
    name, stamp = archive
    matches = conn.execute("""
        SELECT m.original_match_id, m.date_played, lower(m.winner), m.season_name,
               m.archived_at, m.relationship_ids, m.relationship_roles, m.relationship_mode,
               m.blue_team, m.red_team, -m.id, l.fingerprint, l.identities, l.provenance
        FROM season_match_history m LEFT JOIN history_links l ON l.archive_id=m.id
        WHERE m.season_name=%s AND m.archived_at=%s
    """, (name, stamp)).fetchall()
    evidence = (tournament_evidence(conn, None)
                if any(m[5] is None and m[7] is None for m in matches) else {})
    for _, _, game, _, _ in resolve(matches, evidence):
        if game and not any(900001 <= uid <= 900010 for uid in game.ids):
            yield game


def _archived_rows(scope, role):
    """Read one completed archive. Never substitute live ratings or combine resets."""
    column = ("rating", "top_rating", "jungle_rating", "mid_rating",
              "adc_rating", "support_rating")[board.ROLES.index(role)]
    with connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        archive = _archive(conn, scope)
        if archive is None:
            return None
        name, stamp = archive
        players = conn.execute(f"""
            SELECT p.discord_id, p.name, h.{column}, h.wins, h.losses,
                   CASE WHEN p.public_history THEN p.pcl_profile_key END,
                   h.season_rating_change, h.primary_role, h.secondary_role
            FROM season_player_history h JOIN players p ON p.discord_id=h.discord_id
            WHERE h.season_name=%s AND h.archived_at=%s AND {SEASONAL_PLAYER}
              AND h.{column} IS NOT NULL AND h.wins>=0 AND h.losses>=0
        """, (name, stamp, *scope)).fetchall()
        records = {}
        if role != "Overall":
            for game in _archived_games(conn, archive):
                for index, (uid, lane) in enumerate(zip(game.ids, game.roles)):
                    if lane == role:
                        records.setdefault(uid, Record()).add((index < 5) == (game.winner == "blue"))
    entries, changes, preferences = [], {}, {}
    for uid, player, rating, wins, losses, token, delta, primary, secondary in players:
        if role == "Overall":
            changes[uid] = delta
        elif uid in records:
            wins, losses = records[uid].wins, records[uid].losses
        else:
            continue
        preferences[uid] = [lane for lane in (primary, secondary) if lane in (*ROLES, "Fill")]
        entries.append(board.Entry(uid, player, rating, wins, losses, token, role))
    entries = board.ranked(entries, board.Filters(board=role, minimum=1))
    return entries, changes, preferences, approved_profile_urls([e.uid for e in entries])


def _player(entry, viewer, role, changes, preferences, profiles, ranks):
    shared = entry.token and re.fullmatch(r"[0-9a-f]{32}", entry.token)
    return {
        "name": entry.name or "Player", "rating": entry.rating,
        "rank": "Captain" if role == "Captains" else rank_for_rating(entry.rating), "role": role,
        "wins": entry.wins, "losses": entry.losses, "games": entry.games,
        "rate": float(entry.rate) * 100, "season_change": changes.get(entry.uid),
        **({"coins": entry.coins} if getattr(entry, "coins", None) is not None else {}),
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


def _season(scope, viewer, period="current"):
    with connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        if period == "1":
            archive = _archive(conn, scope)
            if archive is None:
                return None
            player = conn.execute(f"""
                SELECT h.rating, h.wins, h.losses, h.season_rating_change, h.streak,
                       h.top_rating, h.jungle_rating, h.mid_rating, h.adc_rating, h.support_rating
                FROM season_player_history h JOIN players p ON p.discord_id=h.discord_id
                WHERE h.season_name=%s AND h.archived_at=%s AND p.discord_id=%s AND {SEASONAL_PLAYER}
                  AND h.wins>=0 AND h.losses>=0
            """, (*archive, viewer, *scope)).fetchone()
            history = _archived_games(conn, archive)
        else:
            player = conn.execute(f"""
                SELECT p.rating, p.wins, p.losses, p.season_rating_change, p.streak,
                       p.top_rating, p.jungle_rating, p.mid_rating, p.adc_rating, p.support_rating
                FROM players p WHERE p.discord_id = %s AND {SEASONAL_PLAYER}
            """, (viewer, *scope)).fetchone()
            history = _current_games(conn)
        if not player:
            return None
        captain = captain_standings.current(conn)[viewer].stats() if period == "current" else None
        sides = {"blue": 0, "red": 0}
        games = []
        for game in history:
            sides[game.winner] += 1
            if viewer in game.ids:
                games.append(game)

        # Legacy public_history flags alone are not explicit profile consent.
        profiles = conn.execute(f"""
            SELECT p.discord_id, p.name, CASE WHEN p.public_history THEN p.pcl_profile_key END
            FROM players p WHERE {SEASONAL_PLAYER}
            ORDER BY lower(p.name), p.discord_id
        """, scope).fetchall()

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
    return payload, profiles, summaries


def _connections(profiles, summaries, verified, viewer):
    """Show the viewer's verified peers and optionally link public profiles."""
    overall = summaries["Overall"]
    encountered = overall.teammates.keys() | overall.opponents.keys()
    directory = []
    indexes = {}
    for uid, name, key in profiles:
        if uid == viewer or uid not in verified or not name:
            continue
        url = f"/players/{key}" if re.fullmatch(r"[0-9a-f]{32}", key or "") else None
        if uid in encountered or url:
            indexes[uid] = len(directory)
            directory.append({"name": name, "url": url})

    def records(rows):
        return [{"name": directory[indexes[uid]]["name"], "profile": indexes[uid],
                 "wins": rows[uid].wins, "games": rows[uid].games}
                for uid in ranking(rows, "frequent") if uid in indexes]

    pairs = {}
    for role, summary in summaries.items():
        pairs[role] = {"teammates": records(summary.teammates),
                       "opponents": records(summary.opponents),
                       "games": summary.games,
                       # Every confirmed team contains exactly four teammates.
                       "wins": sum(row.wins for row in summary.teammates.values()) // 4,
                       "lane_games": sum(row.games for row in summary.opponents.values())
                       if role != "Overall" else None}
    return {"profiles": directory, "pairs": pairs}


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


def _season_key(secret, guild, viewer, period, uid):
    # A board link identifies a row only for this viewer, guild and season.
    message = f"pcl-player-season-v1:{guild}:{viewer}:{period}:{uid}"
    return hmac.digest(secret.encode(), message.encode(), "sha256")[:16].hex()


def member_standings(auth, profile_scope, *, personal=False, player=False):
    # Bound the concurrent season reads without caching private player data.
    capacity = asyncio.Semaphore(3)
    solo = _SoloRanks()

    def hidden(status):
        empty = {"matches": [], "roles": []} if personal or player else {"leaderboard": []}
        return web.json_response({"stats_hidden": True, **empty}, status=status, headers=HEADERS)

    async def handle(req):
        role = req.query.get("role", "Overall")
        period = req.query.get("season", "current")
        if period not in ("current", "1") or (period == "1" and role == "Captains"):
            return hidden(400)
        if (personal and req.query) or role not in board.ROLES + ("Captains",):
            return hidden(400)
        member = req.query.get("member", "")
        if player and (len(req.query) != 2 or set(req.query) != {"member", "season"}
                       or not re.fullmatch(r"[0-9a-f]{32}", member)):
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
                def key(uid):
                    return _season_key(auth.secret, scope[0], viewer, period, uid)

                subject = viewer
                if player:
                    subject = next((uid for uid in scope[2] if hmac.compare_digest(key(uid), member)), None)
                    if subject is None:
                        return hidden(404)
                if personal or player:
                    season = await asyncio.to_thread(_season, scope, subject, period)
                    if season is None:
                        return hidden(404 if player else 403)
                else:
                    result = await asyncio.to_thread(_archived_rows if period == "1" else _rows, scope, role)
                    if result is None:
                        return hidden(404)
                    entries, changes, preferences, profiles = result
                    profiles, ranks = await solo.read(profiles)
            # Discord roles can change while a long lane query is running.
            fresh = profile_scope()
            verified = set(fresh[2])
            if fresh[0] != scope[0] or viewer not in verified:
                return hidden(403)
            if personal or player:
                payload, profiles, summaries = season
                if player:
                    if subject not in verified:
                        return hidden(404)
                    name, token = next(((n, t) for uid, n, t in profiles if uid == subject), (None, None))
                    url = f"/players/{token}" if re.fullmatch(r"[0-9a-f]{32}", token or "") else None
                    payload.update(player_name=name or "Player", season=period, profile_url=url)
                payload.update(_connections(profiles, summaries, verified, subject))
                return web.json_response(payload, headers=HEADERS)
            players = [dict(_player(entry, viewer, role, changes, preferences, profiles, ranks),
                            season_key=key(entry.uid))
                       for entry in entries if entry.uid in verified]
            return web.json_response({"stats_hidden": False, "role": role, "season": period,
                                      "leaderboard": players}, headers=HEADERS)
        except Changed:
            return hidden(503)
        except Exception:
            logging.warning("Member standings temporarily unavailable")
            return hidden(503)

    return handle
