"""PCL Live. One-use Twitch identity proof and app-only Helix lookups."""

import asyncio
import base64
import hashlib
import re
import time
from contextlib import suppress
from urllib.parse import urlencode


OAUTH = "https://id.twitch.tv/oauth2"
HELIX = "https://api.twitch.tv/helix"


class TwitchError(RuntimeError):
    """Never expose a provider response, request parameters or tokens."""

    def __init__(self, status=None):
        self.status = status
        super().__init__("Twitch request failed")


async def _request(method, url, **kwargs):
    import aiohttp

    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as client:
            async with client.request(method, url, allow_redirects=False, **kwargs) as response:
                if response.status != 200:
                    raise TwitchError(response.status)
                if url == OAUTH + "/revoke":
                    return {}
                payload = await response.json()
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        raise TwitchError() from None
    if not isinstance(payload, dict):
        raise TwitchError()
    return payload


def _token(payload):
    value = payload.get("access_token")
    if not isinstance(value, str) or not value:
        raise TwitchError()
    return value


def _rows(payload):
    rows = payload.get("data")
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise TwitchError()
    return rows


class TwitchClient:
    def __init__(self, client_id, client_secret):
        self.client_id = client_id
        self._secret = client_secret
        self._app_token = None
        self._validate_at = 0
        self._lock = asyncio.Lock()

    def authorize_url(self, redirect_uri, state, verifier):
        challenge = hashlib.sha256(verifier.encode("ascii")).digest()
        return OAUTH + "/authorize?" + urlencode({
            "response_type": "code", "client_id": self.client_id, "redirect_uri": redirect_uri,
            "state": state, "scope": "", "force_verify": "true",
            "code_challenge": base64.urlsafe_b64encode(challenge).rstrip(b"=").decode("ascii"),
            "code_challenge_method": "S256",
        })

    def _headers(self, token):
        return {"Client-Id": self.client_id, "Authorization": "Bearer " + token}

    async def _grant(self, grant_type, **fields):
        return await _request("POST", OAUTH + "/token", data={
            "client_id": self.client_id, "client_secret": self._secret,
            "grant_type": grant_type, **fields,
        })

    async def exchange_code(self, code, redirect_uri, verifier):
        """The authenticated account is taken from /users without caller-supplied IDs."""
        token = _token(await self._grant(
            "authorization_code", code=code, redirect_uri=redirect_uri, code_verifier=verifier,
        ))
        try:
            users = _rows(await _request("GET", HELIX + "/users", headers=self._headers(token)))
            if len(users) != 1:
                raise TwitchError()
            user = users[0]
            keys = ("id", "login", "display_name")
            if any(not isinstance(user.get(key), str) or not user[key] for key in keys):
                raise TwitchError()
            if not re.fullmatch("[0-9]+", user["id"]) or not re.fullmatch("[a-z0-9_]+", user["login"]):
                raise TwitchError()
            return {key: user[key] for key in keys}
        finally:
            # No user token (including refresh tokens) is saved or used for polling.
            with suppress(TwitchError):
                await _request("POST", OAUTH + "/revoke",
                               data={"client_id": self.client_id, "token": token})

    async def _app_headers(self):
        if self._app_token is None:
            self._app_token = _token(await self._grant("client_credentials"))
            self._validate_at = 0
        headers = self._headers(self._app_token)
        if time.monotonic() >= self._validate_at:
            info = await _request("GET", OAUTH + "/validate", headers=headers)
            if info.get("client_id") != self.client_id:
                self._app_token = None
                raise TwitchError()
            self._validate_at = time.monotonic() + 3500
        return headers

    async def _batch(self, ids):
        params = [("first", "100")] + [("user_id", uid) for uid in ids]
        for attempt in range(2):
            try:
                headers = await self._app_headers()
                return _rows(await _request("GET", HELIX + "/streams", headers=headers, params=params))
            except TwitchError as error:
                if error.status != 401:
                    raise
                self._app_token = None
                if attempt:
                    raise

    async def get_streams(self, user_ids):
        """Return all live rows keyed by Twitch ID, or fail the whole poll on errors."""
        ids = list(dict.fromkeys(str(uid) for uid in user_ids))
        if any(not re.fullmatch("[0-9]+", uid) for uid in ids):
            raise TwitchError()
        live = {}
        async with self._lock:
            for start in range(0, len(ids), 100):
                batch = ids[start:start + 100]
                for row in await self._batch(batch):
                    uid = row.get("user_id")
                    if uid not in batch or row.get("type") != "live":
                        raise TwitchError()
                    if not isinstance(row.get("user_login"), str) or not re.fullmatch("[a-z0-9_]+", row["user_login"]):
                        raise TwitchError()
                    # Reject incomplete Helix records before the directory consumes them.
                    if (not all(isinstance(row.get(field), str) for field in
                                ("user_name", "game_name", "title", "thumbnail_url"))
                            or type(row.get("viewer_count")) is not int or row["viewer_count"] < 0):
                        raise TwitchError()
                    live[uid] = row
        return live
