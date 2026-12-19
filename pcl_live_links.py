"""Private PCL Live controls. Only Twitch account identifiers are retained."""
import asyncio
import hashlib
import re
import secrets
import threading
import time
from functools import lru_cache
from typing import NamedTuple


class Link(NamedTuple):
    discord_id: int
    twitch_id: str
    login: str
    website: bool
    discord: bool
    match: str | None


_FIELDS = "discord_id, twitch_id, login, website, discord, match_id"
_COOKIE = "__Host-pcl-twitch"
_CALLBACK = "/auth/twitch/callback"
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
_SETUP_LOCK = threading.Lock()


def _connect():
    from database import connect
    return connect()


def setup():
    # First poll or signed-in request; failures retry without blocking bot startup.
    with _SETUP_LOCK:
        _ensure_tables()


@lru_cache(maxsize=1)
def _ensure_tables():
    with _connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS pcl_live_links (
            guild_id BIGINT NOT NULL, discord_id BIGINT NOT NULL,
            twitch_id TEXT NOT NULL, login TEXT NOT NULL,
            website BOOLEAN NOT NULL DEFAULT FALSE, discord BOOLEAN NOT NULL DEFAULT FALSE,
            match_id TEXT, PRIMARY KEY (guild_id, discord_id), UNIQUE (guild_id, twitch_id),
            CHECK (website OR match_id IS NULL))""")
        db.execute("""CREATE TABLE IF NOT EXISTS pcl_live_states (
            guild_id BIGINT NOT NULL, discord_id BIGINT NOT NULL,
            proof TEXT NOT NULL, expires BIGINT NOT NULL,
            PRIMARY KEY (guild_id, discord_id))""")


def list_links(guild_id):
    setup()
    with _connect() as db:
        rows = db.execute(f"SELECT {_FIELDS} FROM pcl_live_links "
                          "WHERE guild_id=%s AND (website OR discord)", (guild_id,)).fetchall()
    return [Link(*row) for row in rows]


def _get(owner):
    with _connect() as db:
        row = db.execute(f"SELECT {_FIELDS} FROM pcl_live_links "
                         "WHERE guild_id=%s AND discord_id=%s", owner).fetchone()
    return Link(*row) if row else None


def _proof(session, state, verifier):
    return hashlib.sha256(f"{session}:{state}:{verifier}".encode()).hexdigest()


def _begin(owner, proof):
    now = int(time.time())
    with _connect() as db:
        db.execute("DELETE FROM pcl_live_states WHERE expires<=%s", (now,))
        db.execute("""INSERT INTO pcl_live_states (guild_id,discord_id,proof,expires)
            VALUES (%s,%s,%s,%s) ON CONFLICT (guild_id,discord_id)
            DO UPDATE SET proof=excluded.proof, expires=excluded.expires""",
                   (*owner, proof, now + 600))


def _state(db, owner, proof, consume=False):
    action = "DELETE" if consume else "SELECT 1"
    result = db.execute(f"{action} FROM pcl_live_states WHERE guild_id=%s AND discord_id=%s "
                        "AND proof=%s AND expires>%s", (*owner, proof, int(time.time())))
    return result.rowcount == 1 if consume else bool(result.fetchone())


def _pending(owner, proof):
    with _connect() as db:
        return _state(db, owner, proof)


def _finish(owner, proof, identity):
    # Consume atomically with insertion. A concurrent unlink or restart invalidates this flow.
    with _connect() as db:
        if not _state(db, owner, proof, consume=True):
            return "expired"
        if not identity:
            return "cancelled"
        result = db.execute("""INSERT INTO pcl_live_links (guild_id,discord_id,twitch_id,login)
            VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                            (*owner, identity["id"], identity["login"]))
        return "linked" if result.rowcount else "conflict"


def _unlink(owner):
    with _connect() as db:
        for table in ("pcl_live_states", "pcl_live_links"):
            db.execute(f"DELETE FROM {table} WHERE guild_id=%s AND discord_id=%s", owner)


def _preferences(owner, website, discord):
    with _connect() as db:
        return db.execute("""UPDATE pcl_live_links SET website=%s, discord=%s,
            match_id=CASE WHEN %s THEN match_id ELSE NULL END
            WHERE guild_id=%s AND discord_id=%s""", (website, discord, website, *owner)).rowcount


def _confirm(owner, match_id):
    with _connect() as db:
        return db.execute("""UPDATE pcl_live_links SET match_id=%s
            WHERE guild_id=%s AND discord_id=%s AND website""", (match_id, *owner)).rowcount


def install(app, auth, profile_scope, client, on_change, current_match):
    from aiohttp import web
    from website_auth import COOKIE
    from twitch_client import TwitchError

    async def identify(req):
        if req.method == "POST":
            auth.check_origin(req)
        user = await asyncio.to_thread(auth.current, req)
        if not user:
            raise web.HTTPUnauthorized(headers=_HEADERS)
        uid = int(user[0])
        try:
            await asyncio.to_thread(setup)
            gid, _, members = profile_scope()
        except Exception:
            raise web.HTTPServiceUnavailable(headers=_HEADERS) from None
        return (gid, uid), uid in members

    def snapshot(uid):
        match = current_match(uid)
        if not match or not match.get("id"):
            return None
        return {"id": str(match["id"]), "number": match.get("number"), "mode": match.get("mode")}

    async def respond(owner, verified):
        link = await asyncio.to_thread(_get, owner)
        match = snapshot(owner[1]) if verified and link and link.website else None
        return web.json_response({
            "linked": bool(link), "verified": verified, "login": link.login if link else None,
            "website": bool(link and link.website), "discord": bool(link and link.discord),
            "match": match, "confirmed": bool(match and link.match == match["id"]),
        }, headers=_HEADERS)

    async def me(req):
        return await respond(*await identify(req))

    async def begin(req):
        owner, verified = await identify(req)
        if not verified:
            raise web.HTTPForbidden(headers=_HEADERS)
        if await asyncio.to_thread(_get, owner):
            raise web.HTTPConflict(headers=_HEADERS)
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        proof = _proof(req.cookies[COOKIE], state, verifier)
        await asyncio.to_thread(_begin, owner, proof)
        url = client.authorize_url(auth.origin + _CALLBACK, state, verifier)
        response = web.json_response({"url": url}, headers=_HEADERS)
        response.set_cookie(_COOKIE, verifier, secure=True, httponly=True, samesite="Lax",
                            path="/", max_age=600)
        return response

    async def callback(req):
        owner, verified = await identify(req)
        state, verifier = req.query.get("state", ""), req.cookies.get(_COOKIE, "")
        proof = _proof(req.cookies[COOKIE], state, verifier)
        if not verified or not re.fullmatch(r"[A-Za-z0-9_-]{43}", state) or not verifier or not (
                await asyncio.to_thread(_pending, owner, proof)):
            raise web.HTTPForbidden(text="Link expired. Open My profile and try again.", headers=_HEADERS)
        identity, failed = None, False
        if req.query.get("code") and "error" not in req.query:
            try:
                identity = await client.exchange_code(req.query["code"], auth.origin + _CALLBACK, verifier)
            except TwitchError:
                failed = True
        # Recheck the session and Verified role after waiting for Twitch.
        if (await identify(req)) != (owner, True):
            raise web.HTTPForbidden(headers=_HEADERS)
        result = await asyncio.to_thread(_finish, owner, proof, identity)
        if result == "linked":
            on_change(owner[1])
        response = web.HTTPFound(auth.origin + "/?twitch=" + ("failed" if failed else result)
                                 + "#profile", headers=_HEADERS)
        response.set_cookie(_COOKIE, "", secure=True, httponly=True, samesite="Lax",
                            path="/", max_age=0)
        return response

    async def update(req):
        owner, verified = await identify(req)
        stop_discord = False
        if req.path == "/api/live/unlink":
            await asyncio.to_thread(_unlink, owner)
            stop_discord = True
        else:
            try:
                body = await req.json()
            except (ValueError, TypeError):
                raise web.HTTPBadRequest(headers=_HEADERS) from None
            if not isinstance(body, dict):
                raise web.HTTPBadRequest(headers=_HEADERS)
            if req.path == "/api/live/preferences":
                flags = (body.get("website"), body.get("discord"))
                if not all(type(x) is bool for x in flags):
                    raise web.HTTPBadRequest(headers=_HEADERS)
                if not verified and any(flags):
                    raise web.HTTPForbidden(headers=_HEADERS)
                saved = await asyncio.to_thread(_preferences, owner, *flags)
                stop_discord = not flags[1]
            else:
                requested = body.get("match_id", False)
                if requested is not None:
                    match = snapshot(owner[1]) if verified else None
                    if not match or requested != match["id"]:
                        raise web.HTTPConflict(headers=_HEADERS)
                saved = await asyncio.to_thread(_confirm, owner, requested)
            if not saved:
                raise web.HTTPConflict(headers=_HEADERS)
        on_change(owner[1], stop_discord=stop_discord)
        return await respond(owner, verified)

    app.router.add_get("/api/live/me", me)
    app.router.add_post("/api/live/link", begin)
    app.router.add_get(_CALLBACK, callback)
    for path in ("preferences", "match", "unlink"):
        app.router.add_post("/api/live/" + path, update)
