"""Directory metadata. Existence, syntax, aliases and enablement belong to discord.py."""
from collections import defaultdict
from dataclasses import dataclass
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
            if name in {"edit", "setrank", "setrating", "setrolerating", "setavoidrole",
                        "setopgg", "removeopgg", "pendingopgg", "bulkopgg", "missingopgg"}:
                description += " Self-management requires Admin or Discord Administrator."
            ref = Reference(category, access, description, tuple(examples), condition, impact)
            cmd.extras["directory"] = ref
            if getattr(cmd, "app_command", None):
                cmd.app_command.extras["directory"] = ref

    group("bot", "Profiles & Statistics", PLAYER, """
profile|View your profile or another player's ratings and statistics.||@player
history|Browse recent games or one player's match history.||@player
myhistory|Page through your matches.|2
playerhistory|View a player's matches by page.|@player 2
""")
    group("relationship_discord", "Synergy & Rivals", PLAYER, """
synergy|Explore best teammates for yourself or a player.||@player
rivals|Explore rivals for yourself or a player.||@player
duo|Mention one teammate or two players to see games together.|@player|@blue @red
versus|Mention one opponent or two players to see opposing games.|@player|@blue @red
""")
    group("bot", "Queue & Games", PLAYER, """
queue|Check the active signup and its roster.
waitlist|See players waiting in order.
""")
    group("queue_commands", "Queue & Games", PLAYER, "cooldown|Check queue eligibility, cooldown and strikes privately.")
    group("bot", "Rankings & Standings", PLAYER, """
leaderboard|Browse rating standings by page.|2
leaderboard2|Open page two of rating standings.
leaderboard3|Open page three of rating standings.
winrate|Browse win rates for eligible players.|2
""")
    group("seasonal_title_discord", "Seasonal Titles", PLAYER, """
titles|View seasonal titles for yourself or another player.||@player
halloffame|Browse past seasonal title holders.
""")
    group("bot", "Account Management", PLAYER, """
signup|Use the slash version to open private registration. The prefix points to it.
changeroles|Update preferred roles after registration.
/linkriot|Link a registered player's NA Riot ID outside tournament games.|riot_id:Example#NA1
/sharehistory|Choose public website visibility after registration.|share:false
""")
    group("opgg_management", "Account Management", PLAYER,
          "opgg|Open an approved public account link.||@player")
    group("bot", "Utilities", PLAYER, "ping|Check bot responsiveness.")
    group("discord.ext.commands.help", "Utilities", PLAYER, "help|Look up command help.|profile")
    group("bot", "Queue & Match Management", STAFF, """
queuepost|Replace the signup post with an optional duration. No staff check.|30m
setqueuetime|Set the active queue duration.|90m
lockqueue|Lock the active queue.
unlockqueue|Unlock the queue.
teams|Start the ready check for a full roster or generate eligible teams. No staff check.
swap|Swap two current players.|@blue @red
result|Report the current winner. Tournament checks still apply.|blue|red
""")
    group("bot", "Player Management", STAFF, """
edit|Open the player editor.|@player
setrank|Apply a rank to a registered player.|@player Gold II
setrating|Set a player's rating.|@player 2100
setrolerating|Set a lane rating.|@player Mid 2100
setavoidrole|Set or clear an avoided role.|@player Top|@player clear
""")
    group("bot", "Roles & Standings", STAFF, """
syncrankroles|Reconcile saved player ranks with Discord roles.
syncqueueroles|Synchronize queue roles for registered players.
standingspost|Publish or update season standings.
""")
    group("bot", "Riot Integration", STAFF, """
riotsetup|Register tournament integration with a configured Riot callback and key.
riotstatus|Inspect tournament configuration and game status.
""")
    group("opgg_management", "OP.GG Management", STAFF, """
missingopgg|Review verified players missing approved accounts.
setopgg|Link a profile or preview a replacement.|@player https://op.gg/lol/summoners/na/Example-NA1
removeopgg|Preview removal of an approved link.|@player
""")
    group("opgg_submissions", "OP.GG Management", STAFF, """
syncopggroles|Reconcile the missing-account role after setup.
pendingopgg|Open pending submissions privately after setup.
""")
    group("opgg_submissions", "OP.GG Management", ADMIN,
          "opggpanel|Manage submissions. Actions include setup, publish, status, diagnose and disable.|setup|status")
    group("bot", "Native Tickets", ADMIN, "ticketpanel|Publish or disable native signup intake.|publish|disable")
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
vcstatus|Check voice configuration and health.
vclobby|Inspect team rooms and timers after setup.
move|Move assigned players from General for the active game.
recall|Return occupants to General without closing rooms.
repairvc|Reconcile managed rooms and access.
""")
    group("voice_controls", "Voice Management", ADMIN, "vcsetup|Configure automatic team voice lobbies.")
    group("staff_dashboard", "Administration", STAFF,
          "staffpanel|Open privately. Administrator Only for setup, publish, status, refresh, diagnose and disable.||status")
    group("command_directory", "Administration", ADMIN, """
commandsetup|Preview permissions and publish the command directories.
commandrefresh|Synchronize both command channels now.
commandstatus|Review configuration, permissions and health.
commandrepair|Reconcile managed cards and identify missing channels.
commandpreview|Preview the generated references privately.
""")
    group("bot", "Testing", OMIT, "addtestplayers|Staff test roster filler.")
    group("bot", "Testing", OMIT, "testsignup|Administrator signup sandbox.|help")
    group("bot", "Restricted Administration", PRIVATE, """
resetplayer|Rebuild one registered player's ratings from rank and roles. Reset wins and losses.|@player|Staff · immediate
clearhistory|Clear active match history.|Staff · immediate
resetallratings|Reset ratings, lane ratings and records for all players. Clear the queue.|Staff · immediate
convertratingscale|Convert old 5v5 ratings once and clear the queue.|CONFIRM|Staff · requires CONFIRM
season2ratings|Round lane ratings down, recompute overall, reset records and clear the queue.|Staff · immediate
seasonrollover|Archive the season, reset progression and clear active games.|Season 1|Admin role or Discord Administrator · private confirmation with eligible games
fullseasonreset|Clear matches and queues and reset all player ratings and records.|Staff · immediate
factoryreset|Erase registrations, ratings, matches, season archives and betting data.|CONFIRM|Staff · requires CONFIRM
removeplayer|Delete one saved registration by mention, ID or exact name.|@player|Staff · immediate
removeplayerid|Delete one saved registration by Discord ID.|123456789012345678|Staff · immediate
removeunverifiedsignups|Strip Verified from members without registration.|Staff · immediate
rollback|Reverse the latest result since startup if still current.|Staff · immediate
clearqueue|Remove active and waiting players and the signup post.|Staff · immediate
""")
    group("voice_controls", "Restricted Administration", PRIVATE,
          "resetvc|Emergency cleanup of managed voice rooms.|Administrator · confirmation preview")
    group("opgg_management", "Restricted Administration", PRIVATE,
          "bulkopgg|Import multiple account associations from pasted rows or CSV.|Staff · review and apply preview")
    group("history_recovery_discord", "Restricted Administration", PRIVATE,
          "historyaudit|Audit historical identity mappings. Aliases preview recovery, log or undo.||"
          "Admin role or Discord Administrator · private review and confirmation for writes · guarded batch undo available")


@dataclass
class Inventory:
    entries: dict
    unknown: list
    excluded: dict

    def count(self, audience):
        return sum(map(len, self.entries[audience].values()))

    @property
    def total(self):
        return len(self.unknown) + len(self.excluded) + sum(self.count(a) for a in self.entries)


def discover(bot, *, guild=None, tickets=False, riot=None):
    entries = {k: defaultdict(list) for k in (PLAYER, STAFF, PRIVATE)}
    unknown, excluded = [], {}
    features = {"tickets": tickets, "riot": bool(os.getenv("RIOT_API_KEY")) if riot is None else riot}
    slash = {c.qualified_name: c for c in bot.tree.walk_commands()}
    if guild:
        slash.update({c.qualified_name: c for c in bot.tree.walk_commands(guild=guild)})
    commands = [("!", c) for c in bot.walk_commands()] + [("/", c) for c in slash.values()
                                                            if not isinstance(c, app_commands.Group)]
    for prefix, cmd in sorted(commands, key=lambda pair: pair[1].qualified_name):
        name = prefix + cmd.qualified_name
        doc = cmd.extras.get("directory")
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
            excluded[name] = doc.description
            continue
        if doc.condition and not features[doc.condition]:
            excluded[name] = doc.condition + " unavailable"
            continue
        if prefix == "/":
            signature = " ".join(("<%s>" if p.required else "[%s]") % p.display_name for p in cmd.parameters)
        else:
            signature = cmd.signature
            if (cmd.callback.__module__ == "relationship_discord"
                    and cmd.callback.__name__ in ("duo", "versus") and signature == "[targets...]"):
                signature = "<player> [second_player]"
        if signature and not doc.examples:
            unknown.append(name)
            continue
        invocation = (name + " " + signature).strip()
        label = {ADMIN: " · **Administrator Only**", NAMED_ADMIN: " · **Admin role or Discord Administrator**"}.get(doc.access, "")
        lines = [f"`{invocation}`{label}", doc.description]
        parent = cmd.qualified_name[:-len(cmd.name)]
        aliases = [alias for alias in getattr(cmd, "aliases", ()) if bot.get_command(parent + alias) is cmd]
        if aliases:
            lines.append("Aliases  " + "  ".join(f"`{prefix}{parent}{a}`" for a in aliases))
        if signature and doc.examples:
            lines.append("Examples  " + "  ".join(f"`{(name+' '+args).strip()}`" for args in doc.examples))
        if doc.impact:
            lines.append("-# " + doc.impact + ("" if "undo available" in doc.impact else " · no built-in undo"))
        dest = doc.access if doc.access in (PLAYER, PRIVATE) else STAFF
        entry = "\n".join(lines)
        if len(entry) > 3500 or len(doc.category) > 80:
            unknown.append(name)
            continue
        entries[dest][doc.category].append(entry)
    return Inventory(entries, unknown, excluded)


def cards(inventory, audience):
    """One ordered message per category, splitting before Discord's limits."""
    output = {}
    for category, entries in sorted(inventory.entries[audience].items()):
        pages = [[]]
        for entry in entries:
            if len(entry) > 3500 or len(category) > 80:
                raise ValueError("Invalid directory metadata length")
            if len(pages[-1]) >= 16 or sum(map(len, pages[-1])) + len(entry) > 3600:
                pages.append([])
            pages[-1].append(entry)
        for n, page in enumerate(pages, 1):
            title = {PLAYER: "PLAYER COMMANDS", STAFF: "STAFF COMMANDS", PRIVATE: "RESTRICTED ADMINISTRATION"}[audience]
            suffix = f" • {n}/{len(pages)}" if len(pages) > 1 else ""
            output[f"{category}/{n}"] = [f"## PCL | {title}\n### {category}{suffix}", *page]
    return output


def render(lines, marker="", viewer=None):
    root, header = pcl_ui.identity(marker)
    view = discord.ui.LayoutView(timeout=None)
    box = discord.ui.Container(discord.ui.TextDisplay(lines[0], id=header), id=root, accent_colour=pcl_ui.TEAL)
    for line in lines[1:]:
        box.add_item(discord.ui.Separator(visible=False))
        box.add_item(discord.ui.TextDisplay(line))
    if viewer:
        box.add_item(discord.ui.Separator())
        box.add_item(discord.ui.Section("**Restricted Administration**\nPrivate reference for Discord Administrators.",
                                       accessory=viewer))
    view.add_item(box)
    view.stop()
    return view
