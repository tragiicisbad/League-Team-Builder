"""Private, read-only Discord controls for the weekly Overall comparison."""
from dataclasses import dataclass
from datetime import timedelta
import re

import discord
from discord import ui

import rank_icons
from weekly_standings import ET, WINDOW, week_start

PAGE_SIZE = 5
TEAL = 0x19C6B2
BLUE = 0x649CFF
GOLD = 0xF6BE54


@dataclass(frozen=True)
class Page:
    tab: str = "All"
    number: int = 1


def link(label, navigate, target, **kwargs):
    button = ui.Button(label=label, **kwargs)

    async def click(interaction):
        await navigate(interaction, target)

    button.callback = click
    return button


def _stamp(instant):
    local = instant.astimezone(ET)
    return f"{local:%b} {local.day}, {local.strftime('%I:%M %p').lstrip('0')}"


def _movement(row):
    if row.places is None:
        return "New to board"
    if row.places == 0:
        return "🔵 Held rank"
    direction = "up" if row.places > 0 else "down"
    icon = rank_icons.WEEKLY.get(direction) or ("🟢 ↑" if row.places > 0 else "🔴 ↓")
    count = abs(row.places)
    return f"{icon} {direction.title()} {count} {'place' if count == 1 else 'places'}"


def _personal(row, rows, minimum):
    if row is None:
        return f"**You’re unranked here**\n-# This board requires Verified membership and {minimum}+ games this season."
    if row.places is None:
        return (f"**You’re new to this board · #{row.rank}**\n"
                f"-# {row.rating:,} rating · No Monday rank at this minimum.")
    line = f"### Your week   ·   #{row.prior_rank} → #{row.rank}"
    change = f"{row.points:+,} rating" if row.points else "No rating change"
    line += f"\n**{_movement(row)}**   ·   {row.rating:,}   `{change}`"
    if row.rank == 1:
        return line + "\n-# You lead the board."
    above = rows[row.rank - 2]
    gap = above.rating - row.rating
    if gap == 0:
        return line + f"\n-# Tied with #{above.rank} on rating. Games, then player ID, break ties."
    return line + f"\n-# {gap:,} rating {'point' if gap == 1 else 'points'} behind #{above.rank}."


def _line(row, owner):
    name = re.sub(r"[\[\]<>@\\\r\n]", " ", row.name or "").strip()[:32] or "Player"
    name = discord.utils.escape_markdown(name)
    marker = "  ·  **You**" if row.uid == owner else ""
    # Discord displays custom emoji literally inside an inline code span.
    label = f"**#{row.rank}  {name}**{marker}   ·   {_movement(row)}"
    if row.places is None:
        detail = f"{row.rating:,} rating   ·   No Monday rank"
    else:
        points = f"{row.points:+,}" if row.points else "unchanged"
        detail = f"From #{row.prior_rank}   ·   {row.rating:,} rating ({points})"
    return f"{label}\n-# {detail}"


def cards(report, owner, minimum, page, navigate):
    """Build from the fresh report. Buttons retain destinations, never player records."""
    lead = f"## Weekly movement\nOverall rating  ·  Current season  ·  {minimum}+ games"
    back = link("Back to standings", navigate, None)
    refresh = link("Refresh", navigate, page)
    if report.captured is None:
        start = week_start(report.as_of)
        pending = report.as_of < start + WINDOW
        status = ("**Collecting Monday’s standings**\nRefresh in a few minutes." if pending else
                  f"**No Monday standings for this week**\nThe next comparison starts {_stamp(start + timedelta(days=7))} ET.")
        return (ui.Container(ui.TextDisplay(lead), ui.Separator(), ui.TextDisplay(status),
                             ui.ActionRow(back, refresh), accent_colour=GOLD),)

    rows = report.rows
    me = next((r for r in rows if r.uid == owner), None)
    period = f"{_stamp(report.captured)} → {_stamp(report.as_of)} ET"
    header = ui.Container(ui.TextDisplay(f"{lead}\n-# {period}"), ui.Separator(),
                          ui.TextDisplay(_personal(me, rows, minimum)), accent_colour=TEAL)
    groups = {
        "All": rows,
        "Up": sorted((r for r in rows if (r.places or 0) > 0), key=lambda r: (-r.places, r.rank)),
        "Down": sorted((r for r in rows if (r.places or 0) < 0), key=lambda r: (r.places, r.rank)),
        "New": [r for r in rows if r.places is None],
    }
    tab, number = page.tab, page.number
    if tab == "Me":
        tab, number = "All", (me.rank - 1) // PAGE_SIZE + 1 if me else 1
    selected = groups[tab]
    pages = max(1, (len(selected) + PAGE_SIZE - 1) // PAGE_SIZE)
    number = max(1, min(number, pages))
    start = (number - 1) * PAGE_SIZE
    entries = selected[start:start + PAGE_SIZE]
    tabs = ui.ActionRow(*(link(f"{key} {len(group)}", navigate, Page(key),
                               style=discord.ButtonStyle.primary if key == tab else discord.ButtonStyle.secondary,
                               disabled=key == tab) for key, group in groups.items()))
    held = sum(r.places == 0 for r in rows)
    hints = {"All": "All players", "Up": "Most places gained first",
             "Down": "Most places lost first", "New": "No Monday rank at this minimum"}
    summary = f"   ·   {held} held rank" if tab == "All" and held else ""
    heading = f"**{hints[tab]}**{summary}   ·   Page {number} of {pages}"
    empty = {"All": "No eligible players at this minimum.", "Up": "Nobody has moved up yet.",
             "Down": "Nobody has moved down yet.", "New": "Everyone here had a Monday rank."}
    body = "\n\n".join(_line(r, owner) for r in entries) or empty[tab if rows else "All"]
    nav = ui.ActionRow(link("Previous", navigate, Page(tab, number - 1), disabled=number == 1),
                       link("Next", navigate, Page(tab, number + 1), disabled=number == pages),
                       link("My spot", navigate, Page("Me"), disabled=me is None))
    listing = ui.Container(tabs, ui.TextDisplay(heading), ui.TextDisplay(body), nav,
                           ui.Separator(), ui.ActionRow(back, refresh), accent_colour=BLUE)
    return header, listing
