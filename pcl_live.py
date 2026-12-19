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
        self.updated = None
        self.generation = 0
        self.refresh = asyncio.Event()

    def invalidate(self):
        # A preference change must also defeat any earlier in-flight fetch.
        self.generation += 1
        self.visible = {}
        self.refresh.set()

    def current_match(self, uid):
        return match_for(self.snapshot(), uid)

    def public(self):
        if not self.visible or time.monotonic() - self.updated > 125:
            return []
        try:
            verified = set(self.scope()[2])
            snapshot = self.snapshot()
        except Exception:
            return []
        result = []
        for uid, (link, stream) in self.visible.items():
            if uid not in verified:
                continue
            seat = match_for(snapshot, uid) if link.match else None
            if not seat or link.match != seat["id"] or stream.get("game_name") != "League of Legends":
                seat = None
            result.append(dict(login=stream["user_login"], display_name=stream["user_name"],
                               title=stream["title"], game_name=stream["game_name"],
                               viewer_count=stream["viewer_count"], thumbnail_url=stream["thumbnail_url"],
                               match=seat))
        return result

    async def poll(self):
        generation = self.generation
        gid, _, verified = self.scope()
        allowed = set(verified) - self.blocked
        links = [link for link in await asyncio.to_thread(self.links, gid)
                 if link.discord_id in allowed and (link.website or link.discord)]
        streams = await self.client.get_streams([link.twitch_id for link in links]) if links else {}
        if generation != self.generation:
            return
        live = {link.discord_id: (link, streams[link.twitch_id]) for link in links
                if link.twitch_id in streams}
        self.visible = {uid: pair for uid, pair in live.items() if pair[0].website}
        self.updated = time.monotonic()
        await self.discord.sync({uid for uid, (link, _) in live.items() if link.discord})

    async def run(self):
        while True:
            self.refresh.clear()
            try:
                await asyncio.wait_for(self.poll(), 50)
            except Exception as exc:
                log.warning("PCL Live refresh unavailable (%s)", type(exc).__name__)
                if self.updated is None or time.monotonic() - self.updated > 125 or not self.visible:
                    self.visible = {}
                    try:
                        await asyncio.wait_for(self.discord.sync(set()), 20)
                    except Exception:
                        log.warning("PCL Live cleanup pending")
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
