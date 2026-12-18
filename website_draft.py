"""Authenticated adapter for the active Discord draft. Private plans never enter this API."""
import asyncio
import logging
import secrets
import time
from pathlib import Path

from aiohttp import web

import draft_roles
import three_roles
from database import connect, SEASONAL_PLAYER
from pcl_ratings import ROLES, rank_for_rating
from profile_accounts import approved_profile_urls
from website_standings import HEADERS, _current_games, _season_key


def records(scope, ids):
    """One pass per draft, outside the Discord event loop and mutation lock."""
    with connect() as conn:
        rows = conn.execute(f"""
            SELECT p.discord_id, p.wins, p.losses FROM players p
            WHERE p.discord_id = ANY(%s::bigint[]) AND {SEASONAL_PLAYER}
        """, (list(ids), *scope)).fetchall()
        stats = {uid: {"Overall": [w, l], **{r: [0, 0] for r in ROLES}} for uid, w, l in rows}
        recent = {uid: {} for uid in stats}
        for game in _current_games(conn):
            if game.winner not in ("blue", "red"):
                continue
            for i, (uid, lane) in enumerate(zip(game.ids, game.roles)):
                if uid in stats and lane in ROLES:
                    won = (i < 5) == (game.winner == "blue")
                    stats[uid][lane][0 if won else 1] += 1
                    history = recent[uid].setdefault(lane, [])
                    history.append((game.played, game.number, "W" if won else "L"))
                    history.sort()
                    del history[:-5]

                    # Match actual opposing roles, independent of roster order.
                    if game.roles[:5].count(lane) != 1 or game.roles[5:].count(lane) != 1:
                        continue
                    start = 5 if i < 5 else 0
                    other = game.ids[game.roles.index(lane, start, start + 5)]
                    if other in stats and other != uid:
                        pairs = stats[uid].setdefault("_pairs", {}).setdefault(other, {})
                        pairs.setdefault(lane, [0, 0])[0 if won else 1] += 1
        for uid, lanes in recent.items():
            stats[uid]["_form"] = {r: [item[2] for item in history] for r, history in lanes.items()}
        return stats


def active(d):
    return (d and d.started and d.message and d.guaranteed() and d.auction_current()
            and not d.completed and not d.interrupted and not d.is_finished()
            and (not d.saved or d.saved["expires"] > time.time()))


def authorize(d, actor, scope):
    if not active(d):
        raise web.HTTPNotFound()
    if actor not in d.captains or scope[0] != d.channel.guild.id or actor not in scope[2]:
        raise web.HTTPForbidden()
    member = d.channel.guild.get_member(actor)
    if not member or not d.channel.permissions_for(member).view_channel:
        raise web.HTTPForbidden()
    return d.captains.index(actor)


def snapshot(d, actor, scope, number, secret, stats, urls):
    side = authorize(d, actor, scope)
    index = {uid: i for i, uid in enumerate(sorted(d.roster))}
    players = []
    for uid in index:
        p = d.roster[uid]
        url = urls.get(uid) if uid in scope[2] else None
        visible = uid in stats and uid in scope[2]
        record = stats[uid] if visible else {}
        # Only room-local indices may cross the wire. Recheck both players on each poll.
        opponents = {index[other]: lanes for other, lanes in record.get("_pairs", {}).items()
                     if other in index and other in scope[2] and other in stats}
        players.append(dict(
            name=d.available_player_display(uid)[0], rating=p["rating"],
            rank=rank_for_rating(p["rating"]).split()[0].lower(),
            prefs=list(three_roles.preferences(p)), allowed=list(three_roles.allowed(p)),
            ratings={r: p.get("role_ratings", {}).get(r) for r in ROLES},
            record={r: record[r] for r in (*ROLES, "Overall") if r in record},
            recent=record.get("_form", {}), opponents=opponents if visible else None,
            season=_season_key(secret, scope[0], actor, "current", uid) if visible else None,
            opgg=url, solo=d.solo_ranks.get(url) if url else None))
    names = [player["name"] for player in players]
    for i, player in enumerate(players):
        if names.count(player["name"]) > 1:
            player["name"] += f" · {i+1}"
    moves = {}
    if d.turn < len(d.order) and d.order[d.turn] == side:
        moves = {index[uid]: [[t, index[u]] for _, t, u in picks]
                 for uid, picks in draft_roles.info(d)[1].items()}
    return dict(room=d.web_room[side], revision=d.revision, game=number, side=side,
                discord=d.message.jump_url, players=players, order=d.order, turn=d.turn,
                remaining=[index[u] for u in d.remaining_players()], moves=moves,
                teams=[[index[u] for u in team] for team in d.teams],
                assignments=[{r: index[u] for r, u in a.items()} for a in d.assignments],
                confirmed=d.confirmed, fixed=list(d.fixed_roles(side)) if not d.remaining_players() else [])


async def apply(d, side, body):
    """Caller holds the same mutex as Discord. Only committed actions are accepted."""
    if not isinstance(body, dict) or not hasattr(d, "web_room") or body.get("room") != d.web_room[side]:
        raise web.HTTPConflict()
    if type(body.get("revision")) is not int or body["revision"] != d.revision:
        raise web.HTTPConflict()
    action = body.get("action")
    keys = {"room", "revision", "action"}
    ids = sorted(d.roster)
    if action == "pick":
        i = body.get("player")
        if set(body) != keys | {"player"} or type(i) is not int or not 0 <= i < len(ids):
            raise web.HTTPBadRequest()
        if d.turn >= len(d.order) or d.order[d.turn] != side:
            raise web.HTTPConflict()
        uid = ids[i]
        picks = draft_roles.info(d)[1].get(uid)
        if not picks:
            raise web.HTTPConflict()
        summary = [f"**{draft_roles.TEAMS[t]}** gets {draft_roles.label(d, u)}"
                   + (" automatically" if u != uid else "") for _, t, u in picks]

        async def pick(event):
            await draft_roles.commit_pick(d, event, picks, summary)
        await d.run_action(pick, None)
        return

    if d.turn != len(d.order) or d.remaining_players() or d.confirmed[side]:
        raise web.HTTPConflict()
    if action == "lineup":
        lineup = body.get("lineup")
        if (set(body) != keys | {"lineup"} or not isinstance(lineup, dict) or set(lineup) != set(ROLES)
                or any(type(i) is not int or not 0 <= i < len(ids) for i in lineup.values())):
            raise web.HTTPBadRequest()
        chosen = {r: ids[i] for r, i in lineup.items()}
        locked = list(d.assignments)
        locked[side] = chosen
        if set(chosen.values()) != set(d.teams[side]) or not three_roles.possible(d.roster, d.teams, locked):
            raise web.HTTPConflict()

        async def assign(event):
            d.assignments[side] = chosen
            await d.publish(event, "Roles saved. Review the lineup and confirm your team.")
        await d.run_action(assign, None)
        editor = d.editors.pop(side, None)
        if editor:
            editor.stop()
    elif action == "confirm" and set(body) == keys:
        if set(d.assignments[side]) != set(ROLES) or set(d.assignments[side].values()) != set(d.teams[side]):
            raise web.HTTPConflict()

        async def confirm(event):
            return await d.confirm_lineup(side, event)
        if not await d.run_action(confirm, None):
            raise web.HTTPConflict()
    else:
        raise web.HTTPBadRequest()


def install(app, auth, profile_scope, source):
    capacity = asyncio.Semaphore(6)

    async def page(req):
        return web.FileResponse(Path(__file__).with_name("website") / "draft.html",
                                headers={**HEADERS, "Content-Security-Policy": "frame-ancestors 'none'"})

    async def handle(req):
        write = req.method == "POST"
        if write:
            auth.check_origin(req)
            if req.content_type != "application/json":
                raise web.HTTPBadRequest()
        if not auth.configured or not profile_scope:
            raise web.HTTPServiceUnavailable()
        if capacity.locked():
            raise web.HTTPTooManyRequests()
        async with capacity:
            session = await asyncio.to_thread(auth.current, req)
            if not session:
                raise web.HTTPUnauthorized()
            actor = int(session[0])
            d, number = source()
            if not active(d):
                raise web.HTTPNotFound()
            scope = profile_scope()
            authorize(d, actor, scope)
            if write:
                try:
                    body = await req.json()
                except ValueError:
                    raise web.HTTPBadRequest()
                async with d.mutex:
                    side = authorize(d, actor, profile_scope())
                    try:
                        await apply(d, side, body)
                    except web.HTTPException:
                        raise
                    except Exception:
                        logging.warning("Draft action interrupted. Refresh the current panel.")
                        raise web.HTTPServiceUnavailable() from None
                    return web.json_response({"done": d.completed}, headers=HEADERS)

            if not hasattr(d, "web_room"):
                d.web_room = [secrets.token_hex(16) for _ in d.captains]
                d.web_lookup = asyncio.Lock()
                d.web_stats = None
                d.web_urls = {}
                d.web_checked = -1
                d.web_until = 0
            async with d.web_lookup:
                ids = tuple(uid for uid, p in d.roster.items() if not p.get("test_player"))
                if d.web_stats is None:
                    try:
                        d.web_stats = await asyncio.to_thread(records, scope, ids)
                    except Exception:
                        logging.warning("Draft season records unavailable")
                        d.web_stats = {}
                if d.web_checked != d.revision or time.monotonic() >= d.web_until:
                    version = d.revision
                    try:
                        d.web_urls = await asyncio.to_thread(approved_profile_urls, ids)
                    except Exception:
                        d.web_urls = {}
                    d.web_checked = version
                    d.web_until = time.monotonic() + 20
            async with d.mutex:
                data = snapshot(d, actor, profile_scope(), number, auth.secret, d.web_stats,
                                d.web_urls if d.web_checked == d.revision else {})
                return web.json_response(data, headers=HEADERS)

    app.router.add_get("/draft", page)
    app.router.add_get("/api/draft", handle)
    app.router.add_post("/api/draft", handle)
