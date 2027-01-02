"""Display-only Solo/Duo labels for signup, Match Ready and leaderboard panels."""
import asyncio
import logging
import time

from draft_ranks import draft_snapshot


# Cache ranks by canonical URL only. Never cache approval decisions or player IDs.
_cache = {}


class PanelLabels(dict):
    """Keep the final approval snapshot separate from the link budget for rank text."""

    def __init__(self, labels, profiles):
        super().__init__(labels)
        self.profiles = profiles


async def labels(ids, approved, *, budget=1100):
    if not ids:
        return {}
    try:
        profiles = await asyncio.wait_for(asyncio.to_thread(approved, ids), 2)
        now = time.monotonic()
        for url, (_, expiry) in list(_cache.items()):
            if expiry <= now:
                del _cache[url]
        missing = {uid: url for uid, url in profiles.items() if url not in _cache}
        if missing:
            fresh = await draft_snapshot(missing)
            # Discard revoked or replaced associations during a network fetch.
            profiles = await asyncio.wait_for(asyncio.to_thread(approved, ids), 2)
            for url in set(missing.values()):
                rank = fresh.get(url)
                _cache[url] = (rank or "N/A", time.monotonic() + (300 if rank else 20))
            while len(_cache) > 512:
                _cache.pop(next(iter(_cache)))
        return PanelLabels(format_labels(ids, profiles, budget=budget), profiles)
    except Exception:
        logging.warning("Optional queue Solo/Duo lookup unavailable")
        return {}


def format_labels(ids, profiles, *, budget=1100):
    # Keep space for the roster, controls, waitlist summary and balance stats
    # within Discord's 4000-character Components V2 limit. Never clip a URL.
    result = {}
    remaining = budget
    for uid in ids:
        url = profiles.get(uid)
        if not url:
            continue
        rank = _cache.get(url, ("N/A", 0))[0]
        result[uid] = f" — {rank}"
        remaining -= len(result[uid])
    for uid in sorted(result, key=lambda key: len(profiles[key])):
        url = profiles[uid]
        if len(url) + 4 <= remaining:
            result[uid] = f" — [{result[uid][3:]}]({url})"
            remaining -= len(url) + 4
    return result
