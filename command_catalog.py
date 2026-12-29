"""Directory metadata. Existence, syntax, aliases and enablement belong to discord.py."""
from collections import defaultdict
from dataclasses import dataclass, field
import os

import discord
from discord import app_commands

import pcl_ui

PLAYER, STAFF, ADMIN, NAMED_ADMIN, PRIVATE, OMIT = "player", "staff", "administrator", "named_admin", "restricted", "excluded"


@dataclass(frozen=True)
class Reference:
    category: str
    access: str
    description: str
    examples: tuple = ()
    condition: str = ""
    impact: str = ""


# Bound once to registered objects. A replacement command cannot inherit access by name.
def bind(bot):
    registered = [*bot.walk_commands(), *bot.tree.walk_commands()]

    def group(module, category, access, lines):
        for line in lines.strip().splitlines():
            name, description, *examples = line.strip().split("|")
            modules = {"bot", "__main__"} if module == "bot" else {module}
            candidates = [c for c in registered if not isinstance(c, app_commands.Group)
                          and c.callback.__module__ in modules and c.parent is None
                          and isinstance(c, app_commands.Command) == name.startswith("/")]
            # Retain documentation on a decorator rename with a stable callback.
            cmd = next((c for c in candidates if c.callback.__name__ == name.lstrip("/")), None)
            if cmd is None:
                cmd = next((c for c in candidates if c.name == name.lstrip("/")), None)
            if cmd is None or "directory" in cmd.extras:
                continue
            condition = {"linkriot": "riot", "ticketpanel": "tickets"}.get(name.lstrip("/"), "")
            impact = examples.pop() if access == PRIVATE else ""
            if name in {"edit", "setrank", "setrating", "setrolerating",
                        "setopgg", "removeopgg", "bulkopgg", "missingopgg"}:
                description += " Self-management requires Admin or Discord Administrator."
            ref = Reference(category, access, description, tuple(examples), condition, impact)
            cmd.extras["directory"] = ref
            if getattr(cmd, "app_command", None):
                cmd.app_command.extras["directory"] = ref

    group("bot", "Profiles & Statistics", PLAYER, """
profile|View player statistics.||@player
twitch|Open Twitch settings when PCL Live is enabled.
history|Browse recent or player matches.||@player
matches|Find games by player, season or date.||@player
myhistory|Your match history.|2
playerhistory|A player's match history.|@player 2
""")
    group("relationship_discord", "Synergy & Rivals", PLAYER, """
synergy|Find frequent and winning teammates.||@player
rivals|See head-to-head records.||@player
duo|Games won and lost together.|@player|@blue @red
versus|Results on opposing teams.|@player|@blue @red
""")
    group("bot", "Queue & Games", PLAYER, """
queue|View current signup.
waitlist|View waiting players.
""")
    group("travo_vote", "Queue & Games", PLAYER,
          """mutetravo|Verified in Travo’s VC. 5 Yes in 60s mute him for 3m. Other staff only can stop.||stop
mutenato|Verified in Nato’s VC. 5 Yes in 60s mute him for 3m. Other staff only can stop.||stop""")
    group("queue_commands", "Queue & Games", PLAYER, "cooldown|Check eligibility and strikes privately.")
    group("bot", "Rankings & Standings", PLAYER, """
leaderboard|Filter overall or role ratings and find your rank.|2
winrate|View win-rate standings.|2
""")
    group("seasonal_title_discord", "Seasonal Titles", PLAYER, """
titles|Season leaders or a player's titles.||@player
halloffame|Past title winners.
""")
    group("bot", "Account Management", PLAYER, """
changeroles|Rank three roles. Fill allows all five.
/linkriot|Link your NA account outside tournament games.|Example#NA1 [share history]
/sharehistory|Share or hide your PCL profile and history.|false
""")
    group("opgg_management", "Account Management", PLAYER,
          "opgg|View approved profile links.||@player")
    # Keep shortcuts and ticket entry points registered and classified for audits.
    group("bot", "Directory exclusions", OMIT, """
signup|Registration uses the integrated ticket controls.
ping|Connectivity check omitted from the public reference.
leaderboard2|Covered by the paged leaderboard.
leaderboard3|Covered by the paged leaderboard.
""")
    group("discord.ext.commands.help", "Directory exclusions", OMIT, "help|Separate built-in help system.")
    group("bot", "Queue & Match Management", STAFF, """
queuepost|Open or refresh signup; only a new opening pings its queue role. No staff check.|30m
setqueuetime|Set duration before teams are set.|90m
lockqueue|Lock the active queue.
unlockqueue|Unlock before teams are set.
teams|Ready check or generate teams. No staff check.
swap|Swap outside rematches. Open bypasses role and lane MMR limits. Refund match bets.|@blue @red
result|Reply to the game's #match-history post with the winning side.|blue|red
""")
    group("bot", "Queue & Match Management", NAMED_ADMIN,
          "fixresult|Reply to the latest completed result in #match-history. Replace 42 with the game number "
          "and use blue or red. Both slots must be idle and the rematch closed. Review the bot DM and confirm "
          "within 90 seconds. Updates records, ratings and coins once. Keeps signups.|42 blue|42 red")
    group("bot", "Player Management", STAFF, """
edit|Open the player editor.|@player
setrank|Apply a rank to a registered player.|@player Gold II
setrating|Set overall rating.|@player 2100
setrolerating|Set a lane rating.|@player Mid 2100
""")
    group("bot", "Player Management", NAMED_ADMIN,
          "setroles|Set three queue roles in order and recalculate overall Elo. Lane ratings stay intact.|@player Mid Jungle Top")
    group("bot", "Roles & Standings", STAFF, """
syncrankroles|Reconcile saved player ranks with Discord roles.
syncqueueroles|Synchronize queue roles for registered players.
standingspost|Publish or update season standings.
""")
    group("bot", "Riot Integration", STAFF, """
riotsetup|Register tournament callback with configured key.
riotstatus|Inspect tournament configuration and game status.
""")
    group("opgg_management", "OP.GG Management", STAFF, """
missingopgg|Find missing accounts and confirm public linking of staff-reviewed saved profiles.
setopgg|Link a profile or preview a replacement.|@player <OP.GG link>
removeopgg|Preview removal of an approved link.|@player
""")
    group("bot", "Native Tickets", ADMIN, "ticketpanel|Publish or disable signup intake.|publish|disable")
    group("queue_commands", "Queue Moderation", STAFF, """
queuestatus|Check a player's eligibility privately.|@player
queuepenalties|Review queue penalties and cases privately.
forgive|Preview forgiveness of a strike.|@player
clearcooldown|Clear an automatic cooldown without forgiving strikes.|@player
resolvequeuereview|Review a mandatory queue restriction.|@player
""")
    group("seasonal_title_admin", "Season Administration", NAMED_ADMIN, """
seasonalstatus|Inspect seasonal title status.
seasonalpreview|Preview title holders privately.
seasonalaudit|Audit seasonal titles or a specific player.|@player
seasonalrefresh|Refresh standings and title data.
seasonalannounce|Preview a past award announcement in this channel.
""")
    group("voice_controls", "Voice Management", STAFF, """
vcstatus|Check voice health.
vclobby|Select a game's rooms, timers and controls.
move|Move teams from shared calls. Choose via !vclobby for two games.
recall|Return occupants to General. Choose via !vclobby for two games.
repairvc|Repair rooms and access. Choose via !vclobby for two games.
""")
    group("community_discord", "Administration", STAFF, "communitystatus|Check community tracking and deliveries.")
    group("community_discord", "Administration", NAMED_ADMIN, """
communitysetup|Configure community statistics.
communitypanel|Publish or repair the statistics panel.
communityrefresh|Refresh community statistics.
""")
    group("suggestions", "Administration", STAFF, "suggestionstatus|Check suggestion panels and staff Results.")
    group("suggestions", "Administration", NAMED_ADMIN, """
suggestionsetup|Set up suggestions and #proposed-changes voting.
suggestionpanel|Sync submission and voting panels.
""")
    group("voice_controls", "Voice Management", ADMIN, "vcsetup|Configure voice lobbies.")
    group("staff_dashboard", "Administration", STAFF,
          "staffpanel|Open privately. 🔒 setup, publish, status, refresh, diagnose or disable.|status|refresh")
    group("command_directory", "Administration", ADMIN, """
commandsetup|Review access and publish directories.
commandrefresh|Synchronize both command channels now.
commandstatus|Review configuration, permissions and health.
commandrepair|Reconcile managed cards and identify missing channels.
commandpreview|Preview the generated references privately.
""")
    group("bot", "Testing", OMIT, "addtestplayers|Staff test roster filler.")
    group("bot", "Testing", OMIT, "testsignup|Administrator signup sandbox.|help")
    group("bot", "Restricted Administration", PRIVATE, """
resetplayer|Rebuild one registered player's ratings from rank and roles. Reset wins and losses.|@player|Staff · immediate
clearhistory|Clear active match history.|Staff · immediate · finish parallel games first
resetallratings|Reset all ratings and records. Clear the queue.|Staff · immediate · finish parallel games first
convertratingscale|Convert old 5v5 ratings once and clear the queue.|CONFIRM|Staff · requires CONFIRM · finish parallel games first
factoryreset|Erase registrations, ratings, matches, season archives and betting data.|CONFIRM|Staff · requires CONFIRM · finish parallel games first
removeplayer|Delete one registration by mention, ID or exact name.|@player|Staff · immediate · finish their match first
removeplayerid|Delete one registration by Discord ID.|123456789012345678|Staff · immediate · finish their match first
removeunverifiedsignups|Strip Verified from members without registration.|Staff · immediate
rollback|Reverse the latest result since startup if still current.|Staff · immediate · no other game
clearqueue|Clear the current signup and waitlist. Reply to the other match's history post to cancel it instead.|Staff · immediate
""")
    group("role_sync", "Restricted Administration", PRIVATE,
          "syncroles|Recover Verified or approve a return without a new ticket.|preview|recover|apply recover|@player|apply @player|preview return @player|apply return @player|Administrator · matching preview required. Return approval clears only the review.")
    group("voice_controls", "Restricted Administration", PRIVATE,
          "resetvc|Close one game's rooms. Spectators without General access disconnect.|Administrator · confirmation preview · select via !vclobby for multiple games")
    group("opgg_management", "Restricted Administration", PRIVATE,
          "bulkopgg|Import multiple account associations from pasted rows or CSV.|Staff · review and apply preview")
    group("history_recovery_discord", "Restricted Administration", PRIVATE,
          "historyaudit|Audit mappings. Undo requires a batch ID.||"
          "Admin role or Discord Administrator · private review and confirmation for writes · guarded batch undo available")


@dataclass
class Inventory:
    entries: dict
    unknown: list
    excluded: dict
    guides: dict = field(default_factory=dict)
    presentation_only: set = field(default_factory=set)
    paths: set = field(default_factory=set)

    def count(self, audience):
        return sum(map(len, self.entries[audience].values()))

    @property
    def total(self):
        return len(self.unknown) + len(self.excluded) + sum(self.count(a) for a in self.entries)


def usage(cmd, doc, prefix):
    """Prefer reviewed arguments. Keep variable mentions and optional pages legible."""
    example = next((arg for arg in doc.examples if arg), "")
    if prefix == "/":
        return example
    # Defaults let the handler explain missing arguments. Both are required to correct a result.
    if cmd.callback.__module__ in ("bot", "__main__") and cmd.callback.__name__ == "fixresult":
        return example
    signature = cmd.signature
    if cmd.callback.__module__ == "relationship_discord" and signature == "[targets...]":
        return "@player [@player]" if doc.examples[0] else "[@player]"
    if signature.endswith("[page=1]"):
        leading = signature.removesuffix("[page=1]").strip()
        if leading in ("", "<member>", "<player>"):
            return ("@player " if leading else "") + "[page]"
    if signature.startswith("[action"):
        return "[action]"
    if signature.startswith("[") and example and example != "CONFIRM":
        return f"[{example}]"
    return example


def discover(bot, *, guild=None, tickets=False, riot=None):
    entries = {k: defaultdict(list) for k in (PLAYER, STAFF, PRIVATE)}
    unknown, excluded = [], {}
    features = {"tickets": tickets, "riot": bool(os.getenv("RIOT_API_KEY")) if riot is None else riot}
    slash = {c.qualified_name: c for c in bot.tree.walk_commands()}
    if guild:
        slash.update({c.qualified_name: c for c in bot.tree.walk_commands(guild=guild)})
    commands = [("!", c) for c in bot.walk_commands()] + [("/", c) for c in slash.values()
                                                            if not isinstance(c, app_commands.Group)]
    published_hybrids = {}
    guides, presentation_only, paths = {}, set(), set()
    for prefix, cmd in sorted(commands, key=lambda pair: (pair[1].qualified_name, pair[0])):
        name = prefix + cmd.qualified_name
        paths.add(name)
        doc = cmd.extras.get("directory")
        # Match the actual registered hybrid object, never an unrelated slash
        # command with the same spelling. Different metadata stays independent.
        paired = published_hybrids.get(cmd) if prefix == "/" else None
        if paired and (doc is None or doc == paired):
            presentation_only.add(name)
            excluded[name] = "Represented by the equivalent prefix command"
            continue
        chain = [cmd, *getattr(cmd, "parents", [])]
        if not (isinstance(doc, Reference) and doc.access in (PLAYER, STAFF, ADMIN, NAMED_ADMIN, PRIVATE, OMIT)
                and isinstance(doc.category, str) and doc.category.strip()
                and isinstance(doc.description, str) and doc.description.strip()
                and isinstance(doc.examples, tuple) and all(isinstance(e, str) for e in doc.examples)
                and isinstance(doc.condition, str) and (not doc.condition or doc.condition in features)
                and isinstance(doc.impact, str)
                and bool(doc.impact) == (doc.access == PRIVATE)):
            unknown.append(name)
            continue
        if doc.access in (PLAYER, STAFF) and any(
                getattr(c, "default_permissions", None) is not None or
                any(not getattr(check, "__qualname__", "").startswith("guild_only.")
                    for check in getattr(c, "checks", ())) or
                (c is not cmd and getattr(c.extras.get("directory"), "access", None) not in (PLAYER, doc.access))
                for c in chain):
            unknown.append(name)
            continue
        if doc.access == OMIT or any(getattr(c, "hidden", False) or not getattr(c, "enabled", True) for c in chain):
            if doc.category == "Directory exclusions" and doc.access == OMIT:
                presentation_only.add(name)
            excluded[name] = doc.description
            continue
        if doc.condition and not features[doc.condition]:
            excluded[name] = doc.condition + " unavailable"
            continue
        signature = cmd.parameters if prefix == "/" else cmd.signature
        if signature and not doc.examples:
            unknown.append(name)
            continue
        args = usage(cmd, doc, prefix) if signature else ""
        invocation = (name + " " + args).strip()
        parent = cmd.qualified_name[:-len(cmd.name)]
        aliases = [f"{prefix}{parent}{alias}" for alias in getattr(cmd, "aliases", ())
                   if bot.get_command(parent + alias) is cmd]
        calls = " · ".join(f"`{call}`" for call in [invocation, *aliases])
        flag = {ADMIN: "🔒 ", NAMED_ADMIN: "◆ "}.get(doc.access, "")
        entry = f"{flag}{calls} — {doc.description.rstrip('.')}"
        if doc.impact:
            entry += " · " + doc.impact
        dest = doc.access if doc.access in (PLAYER, PRIVATE) else STAFF
        if len(entry) > 3500 or len(doc.category) > 80:
            unknown.append(name)
            continue
        paths.update(aliases)
        entries[dest][doc.category].append(entry)
        examples = [f"`{name} {arg}`" for arg in doc.examples if arg]
        if dest != PRIVATE and len(examples) > 1:
            guides.setdefault(dest, []).append(f"{flag}{' · '.join(examples)} — {doc.description}")
        if prefix == "!" and getattr(cmd, "app_command", None) is not None:
            published_hybrids[cmd.app_command] = doc
    return Inventory(entries, unknown, excluded, guides, presentation_only, paths)


# Only category placement is curated. Entries always come from the live inventory.
PLAYER_ORDER = ("Profiles & Statistics", "Queue & Games", "Rankings & Standings",
                "Synergy & Rivals", "Account Management", "Seasonal Titles", "Utilities")
STAFF_ORDER = {
    "Game Operations": ("Queue & Match Management", "Captains Draft", "Voice Management",
                        "Queue Moderation", "Games"),
    "Player Management": ("Player Management", "Rating Management", "Verification", "Native Tickets",
                          "OP.GG Management", "Player Moderation", "Historical Recovery"),
    "Administration": ("Roles & Standings", "Season Administration", "Season Management",
                       "Riot Integration", "Administration"),
}
HEADINGS = {"Profiles & Statistics": "👤 Profiles & Statistics", "Queue & Games": "🎮 Queue & Games",
            "Rankings & Standings": "📊 Rankings & Standings", "Synergy & Rivals": "⚔️ Synergy & Rivals",
            "Account Management": "🔗 Account Management", "Seasonal Titles": "🏆 Seasonal Features",
            "Utilities": "⚙️ Utilities", "Player Management": "Player Editing & Ratings",
            "Administration": "Dashboard & Directories", "Season Management": "Season Management & Wrapped"}


def units(text):
    return len(text.encode("utf-16-le")) // 2


def sections(categories):
    """Minimize message count, then category splits, then uneven page lengths."""
    entries = [(title, entry) for title, group in categories for entry in group]
    size = len(entries)
    # Reserve space for the branded header, access key, viewer and private preview controls.
    limit = 3760
    costs = [(0, 0, 0)] * (size + 1)
    stops = [size] * size
    lengths = [units(entry) + 1 for _, entry in entries]
    headings = {key: f"**{HEADINGS.get(key, key)}**" for key, _ in categories}
    costs_per_heading = {key: units(heading) + 1 for key, heading in headings.items()}
    for start in reversed(range(size)):
        best, length = None, 0
        for end in range(start, size):
            key = entries[end][0]
            if end == start or key != entries[end - 1][0]:
                length += costs_per_heading[key]
            length += lengths[end]
            if length > limit:
                break
            pages, splits, slack = costs[end + 1]
            split = end + 1 < size and key == entries[end + 1][0]
            score = pages + 1, splits + int(split), slack + (limit - length) ** 2
            if best is None or score < best:
                best, stops[start] = score, end + 1
        if best is None:
            raise ValueError("A directory entry exceeds the Discord message budget")
        costs[start] = best

    start = 0
    while start < size:
        page, previous = [], None
        for key, entry in entries[start:stops[start]]:
            if previous != key:
                page.append(headings[key])
                previous = key
            page.append(entry)
        yield page
        start = stops[start]


def cards(inventory, audience):
    groups = inventory.entries[audience]
    layout = {PLAYER: {"Player Commands": PLAYER_ORDER}, STAFF: STAFF_ORDER,
              PRIVATE: {"Restricted Commands": ("Restricted Administration",)}}[audience]
    extra = sorted(set(groups).difference(*layout.values()))
    output = {}
    for title, keys in layout.items():
        if title == next(reversed(layout)):
            keys = (*keys, *extra)
        pages = list(sections([(key, groups[key]) for key in keys if groups.get(key)]))
        for n, page in enumerate(pages, 1):
            suffix = f" • {n}/{len(pages)}" if len(pages) > 1 else ""
            header = f"## PCL | {title}{suffix}"
            legend = []
            if audience == STAFF and any("🔒" in line for line in page):
                legend.append("🔒 = Administrator only")
            if any(line.startswith("◆ ") for line in page):
                legend.append("◆ = Admin role or Administrator")
            if audience == PRIVATE:
                legend.append("Private reference · Check impact first. No built-in undo unless noted.")
            if legend:
                header += "\n-# " + " · ".join(legend)
            output[f"{title}/{n}"] = [header, "\n".join(page)]
    return output


def render(lines, marker="", viewer=None, examples=None):
    root, header = pcl_ui.identity(marker)
    view = discord.ui.LayoutView(timeout=None)
    text = "\n".join(lines)
    box = discord.ui.Container(discord.ui.TextDisplay(text, id=header), id=root, accent_colour=pcl_ui.TEAL)
    if examples or viewer:
        box.add_item(discord.ui.Separator())
        box.add_item(discord.ui.ActionRow(*(button for button in (examples, viewer) if button)))
    view.add_item(box)
    if units(text) > 4000 or view.total_children_count > 40:
        raise ValueError("Directory exceeds Discord layout limits")
    view.stop()
    return view
