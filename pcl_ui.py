"""Native PCL layouts. Keep controllers in charge of checks, timers and state."""
import asyncio
import copy
from contextlib import contextmanager
import hashlib
import json
import re

import discord
from discord import ui
from discord.ext import commands

TEAL = 0x27B6A9
BLUE = 0x3976D4
RED = 0xD34D57
GREEN = 0x2BA875
AMBER = 0xE0A23B
NONE = discord.AllowedMentions.none()


def progress(count, total):
    filled = round(10 * count / total) if total else 0
    return "▰" * filled + "▱" * (10 - filled)


def relative(seconds):
    return f"<t:{int(seconds)}:R>"


def identity(marker):
    if not marker:
        return None, None
    digest = hashlib.sha256(marker.encode()).digest()
    return tuple(int.from_bytes(digest[n:n+4], "big") % 2147483646 + 1 for n in (0, 4))


def components(message):
    return [c.to_dict() for c in message.components]


def walk(nodes):
    for node in nodes:
        yield node
        yield from walk(node.get("components", []))
        if node.get("accessory"):
            yield node["accessory"]


def text(message):
    return "\n".join(c["content"] for c in walk(components(message)) if c["type"] == 10)


def marked(message, marker):
    if any(e.footer.text == marker for e in message.embeds):
        return True
    root, header = identity(marker)
    return any(node["type"] == 17 and node.get("id") == root and node.get("components")
               and node["components"][0].get("id") == header for node in components(message))


def fingerprint(nodes):
    data = copy.deepcopy(nodes)
    for c in walk(data):
        c.pop("id", None)
    return json.dumps(data, sort_keys=True)


def current(message, view):
    return fingerprint(components(message)) == fingerprint(view.to_components())


def rows(view):
    groups = {}
    if view:
        for item in view.children:
            groups.setdefault(item._rendered_row or 0, []).append(copy.copy(item))
    return [ui.ActionRow(*items) for _, items in sorted(groups.items())]


class Integrated:
    """Serialize a native layout while discord.py retains the original callback
    objects, select values, interaction_check, timeout task and stop semantics.
    A controller can also be launched from a legacy surface until its first edit.
    """
    _presentation = None

    def has_components_v2(self):
        return self._presentation is not None or super().has_components_v2()

    def to_components(self):
        if self._presentation is None:
            return super().to_components()
        return layout(**self._presentation, controller=self).to_components()


class View(Integrated, ui.View):
    @contextmanager
    def replacing_controls(self):
        """Keep the currently published IDs dispatchable until an edit succeeds.

        clear_items detaches each item's view. discord.py discards gateway clicks
        on those IDs even while the old message is still visible. Temporarily
        bind them to a listener without registering another message or timer.
        """
        previous = self.children
        presentation = self._presentation
        pending = ui.View(timeout=None)
        self.clear_items()
        for item in previous:
            pending.add_item(item)
        try:
            yield
        except BaseException:
            pending.clear_items()
            self.clear_items()
            self._presentation = presentation
            for item in previous:
                self.add_item(item)
            raise
        finally:
            pending.stop()


def layout(embed=None, controller=None, content=None, marker=None, actions=None, split=False, chart=False):
    """Build a render-only tree. Never install a second listener for stable IDs."""
    view = ui.LayoutView(timeout=None)
    root, header = identity(marker)
    color = embed.colour.value if embed and embed.colour else TEAL
    title = embed.title if embed else None
    heading = f"## {title}" if title else ""
    intro = "\n".join(filter(None, (heading, content, embed.description if embed else None)))
    if embed and embed.author.name:
        intro = f"**{embed.author.name}**\n{intro}"
    box = ui.Container(accent_colour=color, id=root)
    first = ui.TextDisplay(intro or "PCL", id=header)
    if embed and embed.thumbnail.url and not marker:
        box.add_item(ui.Section(first, accessory=ui.Thumbnail(embed.thumbnail.url)))
    else:
        box.add_item(first)
    view.add_item(box)
    controls = rows(controller)
    for _ in range(min(len(controls), int(getattr(controller, "primary_row", False)))):
        box.add_item(controls.pop(0))
    if actions:
        controls = []
        for item in controller.children:
            if item.custom_id in actions:
                box.add_item(ui.Section(actions[item.custom_id], accessory=copy.copy(item)))
            else:
                controls.append(ui.ActionRow(copy.copy(item)))
    if embed and embed.fields:
        box.add_item(ui.Separator())
        team_box = False
        for field in embed.fields:
            title = field.name
            if split and title.lower().startswith(("blue", "red", "🔵", "🔴")):
                blue = title.lower().startswith(("blue", "🔵"))
                box = ui.Container(accent_colour=BLUE if blue else RED)
                view.add_item(box)
                team_box = True
            elif team_box and title != "\u200b":
                box = ui.Container(accent_colour=TEAL)
                view.add_item(box)
                team_box = False
            display = ui.TextDisplay(f"**{title}**\n{field.value}" if title != "\u200b" else field.value)
            if chart and title == "Available by role":
                counts, _, notes = field.value.partition("\n")
                box.add_item(ui.TextDisplay(f"**{title}**"))
                box.add_item(ui.MediaGallery().add_item(media="attachment://roles.png", description=counts))
                display = ui.TextDisplay(notes)
            target = getattr(controller, "field_actions", {}).get(title)
            accessory = next(((row, button) for row in controls for button in row.children
                              if target and button.custom_id == target and not button.disabled), None)
            if accessory:
                row, button = accessory
                row.remove_item(button)
                if not row.children:
                    controls.remove(row)
                box.add_item(ui.Section(display, accessory=button))
            else:
                box.add_item(display)
    if embed and embed.footer.text and embed.footer.text != marker:
        box.add_item(ui.TextDisplay("-# " + embed.footer.text))
    if controls:
        if split and len(view.children) > 1 and box.accent_colour in (BLUE, RED):
            box = ui.Container(accent_colour=TEAL)
            view.add_item(box)
        else:
            box.add_item(ui.Separator())
        for row in controls:
            box.add_item(row)
    # Match Ready edits and voice_lobbies.publish append the countdown after layout.
    team_search = "https://op.gg/lol/multisearch/"
    text_budget = 3800 if team_search in intro else 4000
    if view.content_length() > text_budget:
        # Encoded Riot names can produce ten 500-character URLs.
        links = []

        def move_link(match):
            # Keep team searches labelled by side. They can exceed a button's
            # URL limit, so move the individual profile links instead.
            if match.group(2).startswith(team_search):
                return match.group(0)
            links.append(ui.Button(label=f"OP.GG {len(links)+1}", url=match.group(2)))
            return f"{match.group(1)} [#{len(links)}]"

        for item in list(view.walk_children()):
            if isinstance(item, ui.TextDisplay) and view.content_length() > text_budget:
                item.content = re.sub(r"\[([^\]]+)\]\((https://op\.gg/[^)]+)\)", move_link, item.content)
        for start in range(0, len(links), 5):
            box.add_item(ui.ActionRow(*links[start:start+5]))
    view.stop()
    if view.content_length() > 4000:
        raise ValueError("Panel text exceeds the Discord limit. Reduce the page size.")
    return view


def card(embed=None, view=None, content=None, *, marker=None, actions=None, split=False,
         edit=False, allowed_mentions=NONE):
    chart = getattr(view, "chart_attachment", None)
    file = chart() if callable(chart) and embed and any(f.name == "Available by role" for f in embed.fields) else None
    spec = dict(embed=embed, content=content, marker=marker, actions=actions, split=split, chart=bool(file))
    if isinstance(view, Integrated) and not view.is_persistent():
        view._presentation = spec
        rendered = view
    else:
        rendered = layout(**spec, controller=view)
    payload = dict(view=rendered, allowed_mentions=allowed_mentions)
    if file:
        payload["attachments" if edit else "files"] = [file]
    elif edit and callable(chart):
        payload["attachments"] = []
    if edit:
        payload.update(content=None, embed=None)
    return payload


def result_controls(message, controller=None):
    """Change only the result row, keeping the exact original teams/lobby code."""
    if not getattr(getattr(message, "flags", None), "components_v2", False):
        return controller
    restored = ui.LayoutView.from_message(message)
    for box in restored.children:
        for item in box.children:
            if isinstance(item, ui.ActionRow) and any(b.is_dispatchable() for b in item.children):
                box.remove_item(item)
    if not restored.children[-1].children and not controller:
        restored.remove_item(restored.children[-1])
    for row in rows(controller):
        restored.children[-1].add_item(row)
    restored.stop()
    return restored



class Pager(View):
    """Only the requester may navigate a read-only message."""
    def __init__(self, owner, page, build):
        super().__init__(timeout=300)
        self.owner, self.page, self.build = owner, page, build
        self.lock = asyncio.Lock()
        self.previous.disabled = page == 1
        self.message = None

    async def change(self, interaction, direction):
        if interaction.user.id != self.owner or self.is_finished():
            return await interaction.response.send_message("Open your own copy to navigate.", ephemeral=True)
        await interaction.response.defer()
        async with self.lock:
            if not self.is_finished():
                await self.navigate(interaction, direction)

    async def navigate(self, interaction, direction):
        target = max(1, self.page + direction)
        try:
            embed = await self.build(target)
        except Exception:
            return await interaction.followup.send("This page is unavailable. Try again shortly.", ephemeral=True)
        if not embed or (embed.fields and embed.fields[0].name == "No eligible players yet"):
            return await interaction.followup.send("You’re on the last page.", ephemeral=True)
        embed.remove_footer()
        previous = self.previous.disabled
        self.previous.disabled = target == 1
        try:
            await interaction.edit_original_response(**card(embed, self, edit=True))
        except discord.HTTPException:
            self.previous.disabled = previous
            await interaction.followup.send("Couldn’t update this page. Please retry.", ephemeral=True)
            return
        self.page = target

    @ui.button(label="Previous")
    async def previous(self, interaction, button):
        await self.change(interaction, -1)

    @ui.button(label="Next")
    async def following(self, interaction, button):
        await self.change(interaction, 1)

    async def on_timeout(self):
        if self.message:
            for item in self.children:
                item.disabled = True
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


class Help(commands.DefaultHelpCommand):
    """Keep discord.py's command discovery, checks, aliases and signatures."""
    async def send_pages(self):
        pages = self.paginator.pages

        async def build(page):
            if 1 <= page <= len(pages):
                return discord.Embed(title=f"PCL | Commands • {page}/{len(pages)}",
                                     description=pages[page-1], colour=TEAL)

        first = await build(1)
        if not first:
            return
        destination = self.get_destination()
        if len(pages) == 1:
            await destination.send(**card(first))
        else:
            view = Pager(self.context.author.id, 1, build)
            view.message = await destination.send(**card(first, view))
