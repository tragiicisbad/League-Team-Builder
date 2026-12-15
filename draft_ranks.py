"""Display-only OP.GG Solo/Duo snapshots for a single Captains Draft."""
import asyncio
from html.parser import HTMLParser
import re

from opgg_profiles import parse_profile


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "template"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "template"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


# Only the value immediately after the English queue heading qualifies.
# Never search ahead into Top Tier, previous seasons or Ranked Flex.
_SOLO = re.compile(
    r"\bRanked Solo\s*/\s*Duo\s+(?:"
    r"(Unranked)\b|"
    r"(Iron|Bronze|Silver|Gold|Platinum|Emerald|Diamond)\s*([1-4]|IV|III|II|I)\s*\d[\d,]*\s*LP\b|"
    r"(Grandmaster|Challenger|Master)\s+(\d[\d,]*)\s*LP\b)", re.I)


def solo_label(html):
    parser = _Text()
    parser.feed(html)
    parser.close()
    result = _SOLO.search(" ".join(" ".join(parser.parts).split()))
    if not result:
        return None
    unranked, tier, division, apex, lp = result.groups()
    if unranked:
        return "Unranked"
    if apex:
        return f"{apex.title()} {lp} LP" if len(lp) <= 6 else None
    roman = ("I", "II", "III", "IV")[int(division)-1] if division.isdigit() else division.upper()
    return f"{tier.title()} {roman}"


async def _read(session, url):
    # Public canonical profiles only. Do not forward cookies or follow redirects.
    profile = parse_profile(url)
    if not profile or not profile.name or profile.url != url:
        return None
    async with session.get(url, allow_redirects=False) as response:
        if response.status != 200 or response.content_type != "text/html":
            return None
        data = bytearray()
        async for chunk in response.content.iter_chunked(65536):
            data.extend(chunk)
            if len(data) > 2_000_000:
                return None
    return await asyncio.to_thread(solo_label, data.decode("utf-8", "replace"))


async def draft_snapshot(profiles):
    if not profiles:
        return {}
    import aiohttp

    ranks = {}
    async with aiohttp.ClientSession(
        headers={"Accept-Language": "en-US,en;q=0.9"},
        connector=aiohttp.TCPConnector(limit=4),
        cookie_jar=aiohttp.DummyCookieJar(),
        timeout=aiohttp.ClientTimeout(total=3),
    ) as session:
        async def fetch(url):
            try:
                label = await _read(session, url)
            except (aiohttp.ClientError, TimeoutError, ValueError, OSError):
                return
            if label:
                ranks[url] = label

        # A slow profile must not discard completed results for other players.
        try:
            await asyncio.wait_for(asyncio.gather(*(fetch(u) for u in set(profiles.values()))), 3)
        except TimeoutError:
            pass
    return ranks
