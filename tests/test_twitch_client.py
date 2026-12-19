import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from twitch_client import HELIX, OAUTH, TwitchClient, TwitchError


APP = {"access_token": "app"}
VALID = {"client_id": "client"}
OFFLINE = {"data": []}
USER = {"id": "42", "login": "player", "display_name": "Player"}
CALLBACK = "https://example.org/auth/twitch/callback"
VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"


def live(uid):
    return {"user_id": uid, "type": "live", "user_login": "player_" + uid,
            "user_name": "Player", "title": "Game", "game_name": "League of Legends",
            "thumbnail_url": "", "viewer_count": 0}


class StreamPayloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_bad_card_fields_do_not_reach_the_public_directory(self):
        for key, value in (("title", None), ("game_name", 9), ("viewer_count", True),
                           ("viewer_count", -1), ("user_name", []), ("thumbnail_url", {})):
            client = TwitchClient("fixture", "fixture")
            with self.subTest(key=key, value=value), patch.object(
                client, "_batch", return_value=[live("1") | {key: value}]
            ), self.assertRaises(TwitchError):
                await client.get_streams(["1"])


class TwitchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = TwitchClient("client", "secret")
        request = patch("twitch_client._request")
        self.http = request.start()
        self.addCleanup(request.stop)

    async def test_identity_proof_only_no_returned_credentials(self):
        url = self.client.authorize_url(CALLBACK, "opaque", VERIFIER)
        self.assertTrue(url.startswith(OAUTH + "/authorize?"))
        params = parse_qs(urlsplit(url).query, keep_blank_values=True)
        self.assertEqual(params["scope"], [""])
        self.assertEqual(params["state"], ["opaque"])
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertEqual(params["code_challenge"], ["E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"])
        self.assertNotIn(VERIFIER, url)
        self.assertNotIn("secret", url)
        self.http.side_effect = [
            {"access_token": "temporary", "refresh_token": "unused"},
            {"data": [dict(USER, email="unused")]}, {},
        ]
        self.assertEqual(await self.client.exchange_code("abc", CALLBACK, VERIFIER), USER)
        grant, users, revoke = self.http.await_args_list
        self.assertEqual(grant.kwargs["data"]["code_verifier"], VERIFIER)
        self.assertEqual(grant.kwargs["data"]["redirect_uri"], CALLBACK)
        self.assertEqual(users.args, ("GET", HELIX + "/users"))
        self.assertEqual(users.kwargs["headers"]["Authorization"], "Bearer temporary")
        self.assertNotIn("params", users.kwargs)
        self.assertEqual(revoke.args, ("POST", OAUTH + "/revoke"))
        self.assertEqual(revoke.kwargs["data"]["token"], "temporary")
        self.assertIsNone(self.client._app_token)

    async def test_revoke_on_bad_identity(self):
        self.http.side_effect = [{"access_token": "temporary"}, OFFLINE, {}]
        with self.assertRaises(TwitchError):
            await self.client.exchange_code("abc", CALLBACK, VERIFIER)
        self.assertEqual(self.http.await_args.args, ("POST", OAUTH + "/revoke"))

    async def test_no_unfiltered_requests(self):
        self.assertEqual(await self.client.get_streams([]), {})
        with self.assertRaises(TwitchError):
            await self.client.get_streams([""])
        self.http.assert_not_awaited()

    async def test_batching_dedup_live_to_offline_and_app_token_reuse(self):
        self.http.side_effect = [
            APP, VALID, {"data": [live("1")]}, {"data": [live("101")]}, OFFLINE,
        ]
        ids = list(range(1, 102)) + [1]
        result = await self.client.get_streams(ids)
        self.assertEqual(result, {"1": live("1"), "101": live("101")})
        self.assertEqual(await self.client.get_streams(["1"]), {})
        grant, validate, first, second, _ = self.http.await_args_list
        self.assertEqual(grant.kwargs["data"]["grant_type"], "client_credentials")
        self.assertEqual(validate.args, ("GET", OAUTH + "/validate"))
        self.assertEqual(len(first.kwargs["params"]), 101)
        self.assertEqual(second.kwargs["params"], [("first", "100"), ("user_id", "101")])

    async def test_unauthorized_renews_once(self):
        self.http.side_effect = [
            APP, VALID, TwitchError(401), APP, VALID, TwitchError(401),
        ]
        with self.assertRaises(TwitchError):
            await self.client.get_streams(["1"])
        self.assertIsNone(self.client._app_token)

    async def test_partial_results_do_not_escape(self):
        self.http.side_effect = [APP, VALID, {"data": [live("1")]}, TwitchError(429)]
        with self.assertRaises(TwitchError):
            await self.client.get_streams(range(1, 102))

    async def test_bad_payload_or_unrequested_stream_rejected(self):
        self.http.side_effect = [APP, VALID, {}, {"data": [live("2")]}]
        for _ in range(2):
            with self.assertRaises(TwitchError):
                await self.client.get_streams(["1"])
