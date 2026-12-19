"""PCL Live acceptance using local PostgreSQL and HTTP, with no external accounts."""
import asyncio
import os
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import psycopg
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import database
import pcl_live
import pcl_live_links as links
from twitch_client import TwitchClient
from website_auth import COOKIE, WebsiteAuth, digest

LOCAL = "host=127.0.0.1 port=55479 dbname=postgres user=opgg"
ORIGIN = "https://example.test"


async def exercise():
    auth = WebsiteAuth()
    auth.setup()
    sid = uuid4().hex
    with database.connect() as db:
        db.execute("INSERT INTO website_profiles(discord_id,identity) VALUES ('42','{}')")
        db.execute("INSERT INTO website_sessions VALUES (%s,'42',now()+interval '10 minutes')",
                   (digest(sid),))
    app = web.Application()
    bot = Mock()
    bot.get_guild.return_value = None
    members = [42]
    scope = lambda: (1, 1, members)
    snapshot = dict(locked=True, test_mode=False, teams_message=101, game_number=3,
                    revision=1, queue_type="open",
                    blue=[dict(discord_id=i) for i in range(42, 47)],
                    red=[dict(discord_id=i) for i in range(47, 52)])
    identity = dict(id="55", login="fixture", display_name="Fixture")
    stream = dict(user_login="fixture", user_name="Fixture", title="Test",
                  game_name="League of Legends", viewer_count=2, thumbnail_url="")
    proof = AsyncMock(return_value=identity)
    status = AsyncMock(return_value={"55": stream})
    with (patch.object(TwitchClient, "exchange_code", proof),
          patch.object(TwitchClient, "get_streams", status)):
        assert pcl_live.install(app, auth, scope, bot, lambda: snapshot) == ORIGIN
        async with TestClient(TestServer(app)) as http:
            headers = {"Cookie": f"{COOKIE}={sid}", "Origin": ORIGIN}

            async def post(action, **body):
                response = await http.post("/api/live/" + action, headers=headers, json=body)
                assert response.status == 200, (action, response.status)
                return await response.json()

            async def directory():
                response = await http.get("/api/live")
                assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
                return (await response.json())["streams"]

            assert (await http.get("/api/live/me")).status == 401
            assert (await http.post("/api/live/link", headers={"Cookie": headers["Cookie"]})).status == 403
            start = await http.post("/api/live/link", headers=headers)
            query = parse_qs(urlsplit((await start.json())["url"]).query)
            assert query["redirect_uri"] == [ORIGIN + links._CALLBACK]
            verifier = start.cookies[links._COOKIE].value
            callback = dict(headers={"Cookie": headers["Cookie"] + f"; {links._COOKIE}={verifier}"},
                            params={"code": "fixture", "state": query["state"][0]},
                            allow_redirects=False)
            response = await http.get(links._CALLBACK, **callback)
            assert response.status == 302 and "twitch=linked" in response.headers["Location"]
            assert (await http.get(links._CALLBACK, **callback)).status == 403
            assert not links.list_links(1) and not await directory()
            saved = await post("preferences", website=True, discord=False)
            await post("match", match_id=saved["match"]["id"])
            async with asyncio.timeout(10):
                while not (rows := await directory()) or not rows[0]["match"]:
                    await asyncio.sleep(0.05)
            assert rows[0]["match"]["side"] == "blue" and "discord_id" not in rows[0]
            snapshot["revision"] += 1
            assert (await directory())[0]["match"] is None
            members.clear()
            assert not await directory()
            assert not (await post("unlink"))["linked"]
            assert links._get((1, 42)) is None and not await directory()
        bot.remove_listener.assert_called_once()
    print("PCL Live HTTP and PostgreSQL checks passed")


if __name__ == "__main__":
    schema = "live_" + uuid4().hex
    with psycopg.connect(LOCAL, autocommit=True) as control:
        control.execute(f"CREATE SCHEMA {schema}")
        try:
            database.DATABASE_URL = LOCAL + f" options=-csearch_path={schema}"
            with patch.dict(os.environ, dict(WEBSITE_PUBLIC_URL=ORIGIN, PCL_LIVE_ENABLED="1",
                                             DISCORD_CLIENT_ID="fixture", DISCORD_CLIENT_SECRET="fixture",
                                             TWITCH_CLIENT_ID="fixture", TWITCH_CLIENT_SECRET="fixture",
                                             PCL_MEMBERSHIP_GUILD_ID="1"), clear=True):
                asyncio.run(exercise())
        finally:
            control.execute(f"DROP SCHEMA {schema} CASCADE")
