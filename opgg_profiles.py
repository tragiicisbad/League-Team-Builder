"""Local parsing only. A submitted profile is evidence of a URL, not ownership."""

from dataclasses import dataclass
import re
import unicodedata
from urllib.parse import quote, unquote, urlsplit


REGIONS = frozenset("na euw eune kr br jp lan las oce tr ru me ph sg th tw vn".split())
HOSTS = {"op.gg", "www.op.gg", *(f"{region}.op.gg" for region in REGIONS)}
LINKS = re.compile(r"(?:https?://)?(?:(?:[a-z0-9-]+\.)?op\.gg)/[^\s<>\[\]()]+", re.IGNORECASE)

# League of Graphs publishes these routes on its region rankings. Riot merged
# the legacy Philippines and Thailand shards into SEA, which LoG serves at sg.
LEAGUE_OF_GRAPHS_REGIONS = {
    **{region: region for region in "na euw eune kr br jp lan las oce tr ru me sg tw vn".split()},
    "ph": "sg",
    "th": "sg",
}


@dataclass(frozen=True)
class Profile:
    original: str
    url: str
    region: str
    name: str | None
    tag: str | None
    identity: str


def league_of_graphs_url(opgg_url):
    profile = parse_profile(opgg_url)
    if not profile or not profile.name:
        return None
    region = LEAGUE_OF_GRAPHS_REGIONS.get(profile.region)
    # A literal plus cannot be distinguished from LoG's space separator.
    if not region or "+" in profile.name:
        return None
    slug = quote(f"{profile.name.replace(' ', '+')}-{profile.tag}", safe="")
    return f"https://www.leagueofgraphs.com/summoner/{region}/{slug}"


def parse_profile(url):
    if len(url) > 500 or any(character.isspace() for character in url):
        return None
    try:
        parsed = urlsplit(url if "://" in url else f"https://{url}")
        host = parsed.hostname
        if parsed.scheme not in {"http", "https"} or host not in HOSTS or parsed.netloc.lower() != host:
            return None
        segments = parsed.path.strip("/").split("/")
        if segments[0] == "lol":
            segments.pop(0)
        if len(segments) == 3 and segments[0] == "summoners":
            _, region, slug = segments
        else:
            return None
        region = region.lower()
        if region not in REGIONS or host not in {"op.gg", "www.op.gg", f"{region}.op.gg"}:
            return None
        if re.search(r"%(?![0-9a-fA-F]{2})", slug):
            return None
        slug = unicodedata.normalize("NFC", unquote(slug, errors="strict"))
        if not slug or len(slug) > 80 or any(c in "/\\?%" or unicodedata.category(c).startswith("C") for c in slug):
            return None
        separator = "#" if "#" in slug else "-"
        name, _, tag = slug.rpartition(separator)
        if not (name.strip() and tag.isalnum() and 3 <= len(tag) <= 5 and "#" not in name):
            name = tag = None
        if name:
            name = name.strip()
            canonical_slug = f"{name}-{tag}"
            identity = f"{region}:{name.lower()}#{tag.lower()}"
        else:
            canonical_slug = slug
            identity = f"{region}:unresolved:{slug.lower()}"
        canonical = f"https://op.gg/lol/summoners/{region}/{quote(canonical_slug, safe='')}"
        if len(canonical) > 500:
            return None
        return Profile(url, canonical, region, name, tag, identity)
    except (ValueError, UnicodeError):
        return None


def profiles_from_message(content):
    # Keep the scheme and authority intact, so lookalike URLs cannot be parsed as bare OP.GG links.
    candidates = re.finditer(r"(?<![\w./:@-])(?:https?://[^\s<>\[\]()]+|" + LINKS.pattern + ")",
                             content, re.IGNORECASE)
    profiles = {}
    invalid = []
    for match in candidates:
        url = match.group().rstrip(".,!?;:")
        profile = parse_profile(url)
        if profile:
            profiles.setdefault(profile.identity, profile)
        else:
            try:
                host = urlsplit(url if "://" in url else f"https://{url}").hostname
            except ValueError:
                host = None
            if host in HOSTS:
                invalid.append(url[:500])
    return tuple(profiles.values()), tuple(invalid)
