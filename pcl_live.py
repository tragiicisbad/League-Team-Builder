"""One guild-scoped Twitch poller shared by the website and Discord."""
import asyncio
import logging
import os
import time
from contextlib import suppress

from live_matches import match_for

log = logging.getLogger(__name__)


def ids(key):
    return {int(v) for v in os.getenv(key, "").split(",") if v.strip().isdigit()}


class Broadcasts:
    def __init__(self, scope, snapshot, links, client, discord, blocked=()):
        self.scope, self.snapshot = scope, snapshot
        self.links, self.client, self.discord = links, client, discord
        self.blocked = set(blocked)
        self.visible = {}
        self.announced = set()
        self.cleanup_pending = False
        self.updated = None
        self.guild_id = None
        self.generation = 0
        self.refresh = asyncio.Event()

    def invalidate(self, uid=None, *, stop_discord=False):
        # A preference change must also defeat any earlier in-flight fetch.
        self.generation += 1
        if uid is None:
            self.visible.clear()
            self.announced.clear()
            self.cleanup_pending = True
        else:
            self.visible.pop(uid, None)
            if stop_discord:
                self.announced.discard(uid)
                self.cleanup_pending = True
        self.refresh.set()

    def current_match(self, uid):
        return match_for(self.snapshot(), uid)

    def public(self):
        if not self.visible or time.monotonic() - self.updated > 125:
            return []
        try:
            gid, _, members = self.scope()
            if gid != self.guild_id:
                return []
            verified = set(members)
            snapshot = self.snapshot()
        except Exception:
            return []
        result = []
        for uid, (link, stream) in self.visible.items():
            if uid not in verified or not link.website:
                continue
            # Read the roster on every request, even between Twitch polls. Only
            # explicitly confirmed perspectives expose a team or grouping key.
            seat = match_for(snapshot, uid) if stream.get("game_name") == "League of Legends" else None
            pov = seat if seat and link.match == seat["id"] else None
            result.append(dict(login=stream["user_login"], display_name=stream["user_name"],
                               title=stream["title"], game_name=stream["game_name"],
                               viewer_count=stream["viewer_count"], thumbnail_url=stream["thumbnail_url"],
                               match=pov))
            if seat and not pov:
                result[-1]["active_game"] = {"number": seat["number"], "role": seat["role"]}
        return result

    async def poll(self):
        # An unlink must take effect even if the next Twitch request fails.
        if self.cleanup_pending:
            await self.reconcile()
        generation = self.generation
        gid, _, verified = self.scope()
        allowed = set(verified) - self.blocked
        links = [link for link in await asyncio.to_thread(self.links, gid)
                 if link.discord_id in allowed and (link.website or link.discord)]
        if generation != self.generation:
            return
        streams = await self.client.get_streams([link.twitch_id for link in links]) if links else {}
        if generation != self.generation:
            return
        current_gid, _, members = self.scope()
        allowed.intersection_update(members if current_gid == gid else ())
        live = {link.discord_id: (link, streams[link.twitch_id]) for link in links
                if link.discord_id in allowed and link.twitch_id in streams}
        self.visible = {uid: pair for uid, pair in live.items() if pair[0].website}
        self.updated = time.monotonic()
        self.guild_id = gid
        self.announced = {uid for uid, (link, _) in live.items() if link.discord}
        await self.reconcile()

    async def reconcile(self):
        self.cleanup_pending = True
        generation = self.generation
        await self.discord.sync(self.announced.copy())
        if generation == self.generation:
            self.cleanup_pending = False

    async def recover(self):
        # Discord-only streams deserve the same short grace period as website streams.
        if self.updated is None or time.monotonic() - self.updated > 125:
            self.visible.clear()
            self.announced.clear()
            self.cleanup_pending = True
        elif self.announced:
            try:
                gid, _, members = self.scope()
                eligible = set(members) if gid == self.guild_id else set()
            except Exception:
                eligible = set()
            if not self.announced.issubset(eligible):
                self.announced.intersection_update(eligible)
                self.cleanup_pending = True
        if self.cleanup_pending:
            try:
                await asyncio.wait_for(self.reconcile(), 20)
            except Exception:
                log.warning("PCL Live cleanup pending")

    async def run(self):
        while True:
            self.refresh.clear()
            try:
                await asyncio.wait_for(self.poll(), 50)
            except Exception as exc:
                log.warning("PCL Live refresh unavailable (%s)", type(exc).__name__)
                await self.recover()
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self.refresh.wait(), 60)


def install(app, auth, scope, bot, snapshot):
    from aiohttp import web
    client_id = os.getenv("TWITCH_CLIENT_ID", "").strip()
    secret = os.getenv("TWITCH_CLIENT_SECRET", "").strip()
    service = None

    async def directory(request):
        return web.json_response({"enabled": service is not None,
                                  "streams": service.public() if service else []},
                                 headers={"Cache-Control": "no-store"})

    app.router.add_get("/api/live", directory)
    if not (os.getenv("PCL_LIVE_ENABLED") == "1" and auth.configured and
            bot and scope and snapshot and client_id and secret):
        return None
    from twitch_client import TwitchClient
    from pcl_live_discord import LiveDiscord
    import pcl_live_links
    from database import membership_guild_id

    client = TwitchClient(client_id, secret)
    guild_id = membership_guild_id() or 1515283503657259108
    roles = ids("PCL_LIVE_ROLE_ID")
    discord = LiveDiscord(bot, guild_id, next(iter(roles)) if len(roles) == 1 else None,
                          voice_channel_ids=ids("PCL_LIVE_VOICE_CHANNEL_IDS"),
                          voice_notices=os.getenv("PCL_LIVE_VOICE_NOTICES") == "1")
    service = Broadcasts(scope, snapshot, pcl_live_links.list_links, client,
                         discord, ids("PCL_LIVE_BLOCKED_IDS"))
    pcl_live_links.install(app, auth, scope, client, service.invalidate, service.current_match)

    async def lifecycle(application):
        task = asyncio.create_task(service.run(), name="pcl-live")
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            discord.close()

    app.cleanup_ctx.append(lifecycle)
    return auth.origin
