"""Native PCL layouts. Keep controllers in charge of checks, timers and state."""
import copy
import hashlib
import json
import re

import discord
from discord import ui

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
    pass


def layout(embed=None, controller=None, content=None, marker=None, actions=None, split=False):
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
            box.add_item(ui.TextDisplay(f"**{title}**\n{field.value}" if title != "\u200b" else field.value))
    if embed and embed.footer.text and embed.footer.text != marker:
        box.add_item(ui.TextDisplay("-# " + embed.footer.text))
    if controls:
        box.add_item(ui.Separator())
        for row in controls:
            box.add_item(row)
    if view.content_length() > 4000:
        # Encoded Riot names can produce ten 500-character URLs.
        links = []

        def move_link(match):
            links.append(ui.Button(label=f"OP.GG {len(links)+1}", url=match.group(2)))
            return f"{match.group(1)} [#{len(links)}]"

        for item in list(view.walk_children()):
            if isinstance(item, ui.TextDisplay) and view.content_length() > 4000:
                item.content = re.sub(r"\[([^\]]+)\]\((https://op\.gg/[^)]+)\)", move_link, item.content)
        for start in range(0, len(links), 5):
            box.add_item(ui.ActionRow(*links[start:start+5]))
    view.stop()
    if view.content_length() > 4000:
        raise ValueError("Panel text exceeds the Discord limit. Reduce the page size.")
    return view


def card(embed=None, view=None, content=None, *, marker=None, actions=None, split=False,
         edit=False, allowed_mentions=NONE):
    spec = dict(embed=embed, content=content, marker=marker, actions=actions, split=split)
    if isinstance(view, Integrated) and not view.is_persistent():
        view._presentation = spec
        rendered = view
    else:
        rendered = layout(**spec, controller=view)
    payload = dict(view=rendered, allowed_mentions=allowed_mentions)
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
            if isinstance(item, ui.ActionRow):
                box.remove_item(item)
    for row in rows(controller):
        restored.children[-1].add_item(row)
    restored.stop()
    return restored



class Rankings(View):
    """Private control ownership on a public, read-only standings message."""
    def __init__(self, owner, page, build):
        super().__init__(timeout=300)
        self.owner, self.page, self.build = owner, page, build
        self.previous.disabled = page == 1
        self.message = None

    async def change(self, interaction, direction):
        if interaction.user.id != self.owner or self.is_finished():
            return await interaction.response.send_message("Open your own standings to navigate.", ephemeral=True)
        await interaction.response.defer()
        target = max(1, self.page + direction)
        try:
            embed = await self.build(target)
        except Exception:
            return await interaction.followup.send("Standings unavailable. Try again shortly.", ephemeral=True)
        if not embed or not embed.fields or embed.fields[0].name == "No eligible players yet":
            return await interaction.followup.send("No more eligible players.", ephemeral=True)
        self.page = target
        self.previous.disabled = target == 1
        embed.remove_footer()
        await interaction.edit_original_response(**card(embed, self, edit=True))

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

