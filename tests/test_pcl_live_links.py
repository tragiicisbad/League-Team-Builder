"""Run without Discord, PostgreSQL, credentials or a network connection."""
import sqlite3
import sys
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

import pcl_live_links as links


class LocalDB(sqlite3.Connection):
    def execute(self, sql, params=()):
        return super().execute(sql.replace("%s", "?"), params)


class Denied(Exception):
    def __init__(self, **kwargs):
        super().__init__()


class Response:
    def __init__(self, data, headers):
        self.data, self.headers, self.cookies = data, headers, {}

    def set_cookie(self, name, value, **options):
        self.cookies[name] = (value, options)


class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        db = sqlite3.connect(":memory:", factory=LocalDB, check_same_thread=False)
        self.addCleanup(db.close)
        self.enterContextCompat(patch.object(links, "_connect", return_value=db))
        links._ensure_tables.cache_clear()
        self.addCleanup(links._ensure_tables.cache_clear)
        links.setup()
        self.owner = (1, 2)
        self.user = {"id": "123", "login": "player"}

    def enterContextCompat(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_proof_expiry_replay_scoping_and_unlink(self):
        start = links._proof("browser", "state", "verifier")
        links._begin(self.owner, start)
        self.assertFalse(links._pending((1, 9), start))
        self.assertFalse(links._pending(self.owner, links._proof("other", "state", "verifier")))
        with patch.object(links.time, "time", return_value=10**11):
            self.assertFalse(links._pending(self.owner, start))
        links._begin(self.owner, "replacement")
        self.assertEqual(links._finish(self.owner, start, self.user), "expired")
        self.assertEqual(links._finish(self.owner, "replacement", self.user), "linked")
        self.assertEqual(links._finish(self.owner, "replacement", self.user), "expired")
        links._begin((1, 3), "duplicate")
        self.assertEqual(links._finish((1, 3), "duplicate", self.user), "conflict")
        links._begin(self.owner, "inflight")
        links._unlink(self.owner)
        self.assertEqual(links._finish(self.owner, "inflight", self.user), "expired")
        self.assertIsNone(links._get(self.owner))

    def test_consent_and_match(self):
        links._begin(self.owner, "proof")
        links._finish(self.owner, "proof", self.user)
        self.assertEqual(links.list_links(1), [])
        self.assertFalse(links._confirm(self.owner, "game"))
        links._preferences(self.owner, True, False)
        self.assertTrue(links._confirm(self.owner, "game"))
        self.assertEqual(links.list_links(1)[0].match, "game")
        self.assertEqual(links.list_links(2), [])
        links._preferences(self.owner, False, True)
        self.assertIsNone(links.list_links(1)[0].match)
        links._preferences(self.owner, True, True)
        self.assertIsNone(links.list_links(1)[0].match)
        links._unlink(self.owner)
        self.assertEqual(links.list_links(1), [])

    async def test_routes(self):
        routes = {}
        add = routes.__setitem__
        app = NS(router=NS(add_get=add, add_post=add))
        web = NS(HTTPForbidden=Denied, HTTPConflict=Denied, HTTPUnauthorized=Denied,
                 HTTPBadRequest=Denied, json_response=Response, HTTPFound=Response)
        auth = NS(origin="https://example.test", current=Mock(return_value=("2",)),
                  check_origin=Mock())
        client = NS(authorize_url=Mock(return_value="url"), exchange_code=AsyncMock(return_value=self.user))
        change = Mock()
        members = [2]
        with patch.dict(sys.modules, {"aiohttp": NS(web=web), "website_auth": NS(COOKIE="session"),
                                      "twitch_client": NS(TwitchError=RuntimeError)}):
            links.install(app, auth, lambda: (1, 1, members), client, change,
                          lambda uid: {"id": "game", "number": 7})
        req = NS(method="POST", cookies={"session": "abc"}, query={}, json=AsyncMock())

        async def post(name, **body):
            req.method, req.path = "POST", "/api/live/" + name
            req.json.return_value = body
            return (await routes[req.path](req)).data

        auth.check_origin.side_effect = Denied()
        with self.assertRaises(Denied):
            await post("link")
        auth.check_origin.side_effect = None
        req.path = "/api/live/link"
        initial = await routes[req.path](req)
        verifier, options = initial.cookies[links._COOKIE]
        self.assertTrue(options["secure"] and options["httponly"])
        req.cookies[links._COOKIE] = verifier
        req.method = "GET"
        req.query = {"state": "bad", "code": "code"}
        callback = routes[links._CALLBACK]
        with self.assertRaises(Denied):
            await callback(req)
        client.exchange_code.assert_not_called()
        req.query["state"] = client.authorize_url.call_args.args[1]
        self.assertIn("twitch=linked#profile", (await callback(req)).data)
        with self.assertRaises(Denied):
            await callback(req)
        client.exchange_code.assert_awaited_once_with("code", auth.origin + links._CALLBACK, verifier)
        with self.assertRaises(Denied):
            await post("preferences", website="false", discord=False)
        self.assertFalse((await post("preferences", website=True, discord=False))["confirmed"])
        with self.assertRaises(Denied):
            await post("match", match_id="another")
        self.assertTrue((await post("match", match_id="game"))["confirmed"])
        self.assertFalse((await post("match", match_id=None))["confirmed"])
        members.clear()
        with self.assertRaises(Denied):
            await post("preferences", website=True, discord=True)
        self.assertFalse((await post("preferences", website=False, discord=False))["website"])
        self.assertFalse((await post("unlink"))["linked"])
        self.assertEqual(change.call_count, 6)
        change.assert_called_with(2, stop_discord=True)
        self.assertEqual(change.call_args_list[0].args, (2,))
        self.assertFalse(change.call_args_list[2].kwargs["stop_discord"])
