"""Public, read-only projection of delivered Season 2 Dev Hour panels."""
import asyncio
from datetime import date
import re

import psycopg
from aiohttp import web

from database import connect, membership_guild_id
from dev_hour_store import FIRST_RECAP, PATCH_LABELS, SEASON_START


_HEADING = re.compile(r"## (PCL Season 2 · Patch Notes v([1-9][0-9]{0,5}))")
_DAILY = re.compile(r"## (PCL Season 2 · Patch Notes · (\d{4}-\d\d-\d\d)(?: · Part ([1-9]\d{0,4}))?)")
_SECTIONS = {
    f"**{label}**": label.split(" ", 1)[1]
    for label in (*PATCH_LABELS, *re.findall(r"(?m)^\*\*(.+)\*\*$", SEASON_START))
}
_UNSAFE = re.compile(
    r"https?://|www\.|[@＠<>‹›]|\d{15,}|\b(token|password|secret|credential|api.key)\b", re.I
)


def _panel(body):
    heading, _, rest = body.partition("\n")
    match = _HEADING.fullmatch(heading)
    if match:
        order = (0, int(match[2]), 0)
    else:
        match = _DAILY.fullmatch(heading)
        if not match:
            return None
        try:
            order = (1, date.fromisoformat(match[2]).toordinal(), -int(match[3] or 1))
        except ValueError:
            return None
    sections = []
    for block in rest.split("\n\n"):
        label, _, bullets = block.strip().partition("\n")
        if label not in _SECTIONS:
            continue
        items = []
        for line in bullets.splitlines():
            if not line.startswith("• "):
                continue
            note = line[2:].partition(" — Developed by ")[0].strip()
            note = re.sub(r"\\([\\`*_|~])", r"\1", note).replace("**", "")
            if note and not _UNSAFE.search(note):
                items.append(note)
        if items:
            sections.append({"title": _SECTIONS[label], "items": items})
    if sections:
        return order, {"title": match[1], "sections": sections}
    return None


def _published():
    # Pin both IDs to the public Season 2 destination. Staff-configured channels
    # elsewhere, even in the same guild, are not necessarily public.
    guild, channel, _ = FIRST_RECAP
    if membership_guild_id() != guild:
        raise RuntimeError("PCL updates unavailable")
    with connect() as conn:
        rows = conn.execute("""
            SELECT body FROM dev_hour_posts
            WHERE guild=%s AND channel=%s AND key LIKE %s AND status='automatic'
              AND message IS NOT NULL AND due IS NULL AND error IS NULL
              AND credit_body IS NULL AND merge_sources IS NULL
            ORDER BY created DESC LIMIT 20
        """, (guild, channel, "digest-%")).fetchall()
    # v2 can absorb older panels. Only the newest settled copy of a version
    # should appear, even if a version number is reused after consolidation.
    versions = {}
    for (body,) in rows:
        panel = _panel(body)
        if panel:
            versions.setdefault(*panel)
    return [versions[number] for number in sorted(versions, reverse=True)]


async def public_updates(req):
    headers = {"Cache-Control": "no-store"}
    try:
        updates = await asyncio.to_thread(_published)
    except (psycopg.Error, RuntimeError, OSError):
        raise web.HTTPServiceUnavailable(headers=headers) from None
    return web.json_response({"updates": updates}, headers=headers)
