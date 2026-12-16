"""Voice routes share dashboard authentication, acknowledgement and Components V2 rendering."""

import discord
from discord import ui

from staff_dashboard_views import Page, Denied, card, handle
from staff_dashboard_layout import note
from voice_access import DEFAULTS, Issue, SIDES, validate
from voice_lobbies import Service, timing, failure
import voice_store as store

MODULE = "Voice Management"
ACTIONS = {
    "move": "Move now",
    "cancel": "Cancel countdown",
    "restart": "Restart countdown",
    "recall": "Recall everyone",
    "repair": "Repair permissions & recreate missing channels",
    "settings": "Apply confirmed destinations to this lobby",
    "reset": "Emergency cleanup",
}


def home(parent, admin=False):
    page = Page(
        parent.service,
        parent.guild,
        parent.actor,
        MODULE,
        setup=parent.setup,
        admin=admin,
        parent=parent.parent,
    )
    page.refresh = lambda j: management(home(page), j)
    return page


def describe(cfg):
    def channel(key):
        return f"<#{cfg[key]}>" if cfg.get(key) else "Choose a channel"

    verified = f"<@&{cfg['verified']}>" if cfg.get("verified") else "Choose a role"
    modes = [label for k, label in (("balanced", "Balanced"), ("captains", "Captains Draft")) if cfg.get(k)]
    return (
        f"General · {channel('general')}\nCategory · {channel('category')}\nVerified · {verified}\n"
        f"Staff log · {channel('log')}\n{' + '.join(modes) or 'No modes'}\n"
        f"Move {cfg['delay']}s · Recall {cfg['recall']}s\n"
        "Spectators · All server members outside the match can talk and watch streams."
    )


def diagnostics(service, g, cfg):
    if not service.ready:
        return "Voice storage unavailable. Check startup and PostgreSQL access."
    try:
        validate(service.bot, g, cfg, service.app.STAFF_ROLE_NAMES)
    except Issue as exc:
        return str(exc)
    audit = (
        "Automatic receipt recovery"
        if g.me.guild_permissions.view_audit_log
        else "Grant View Audit Log for interrupted creation recovery"
    )
    return (
        "Gateway, intents, destinations, staff log, roles and channel permissions checked. "
        "Creation and movement require a live test. " + audit + "."
    )


async def setup(parent, i, cfg=None, stage=0):
    page = home(parent, True)
    await page.guard(i)
    svc = page.service.bot.voice_service
    g = page.guild
    if cfg is None:
        cfg = {**DEFAULTS, **svc.config}
        roles = [r for r in g.roles if r.name == page.app.VERIFIED_ROLE_NAME]
        if not cfg.get("verified") and len(roles) == 1:
            cfg["verified"] = roles[0].id

    async def again(j, **changes):
        await setup(page, j, {**cfg, **changes}, stage)

    def picker(row, key, label, kind):
        if kind:
            control = ui.ChannelSelect(placeholder=label, channel_types=[kind], row=row)
        else:
            control = ui.RoleSelect(placeholder=label, row=row)

        async def choose(j):
            await again(j, **{key: int(j.data["values"][0])})

        control.callback = lambda j: page.run(j, choose)
        page.add_item(control)

    page.embed = card(
        "Voice setup · " + ("Destinations", "Automation", "Confirm settings")[stage], describe(cfg)
    )
    page.embed.add_field(
        name="Staff",
        value=" · ".join(page.app.STAFF_ROLE_NAMES) + " · Discord administrators bypass restrictions.",
    )
    if stage == 0:
        picker(0, "general", "General voice", discord.ChannelType.voice)
        picker(1, "category", "Team category", discord.ChannelType.category)
        picker(2, "verified", "Verified role", None)
        page.button("Continue", lambda j: setup(page, j, cfg, 1), 3)
    elif stage == 1:
        picker(0, "log", "Private staff log", discord.ChannelType.text)

        async def delays(j, move, recall):
            try:
                values = int(move), int(recall)
            except ValueError:
                raise Denied("Use whole seconds.") from None
            if not all(1 <= v <= 3600 for v in values):
                raise Denied("Use 1–3600 seconds.")
            await again(j, delay=values[0], recall=values[1])

        page.form(
            "Timing",
            [("Movement seconds", str(cfg["delay"])), ("Recall seconds", str(cfg["recall"]))],
            delays,
            1,
        )
        for key, label in (("balanced", "Balanced"), ("captains", "Draft")):
            page.button(
                label + (" on" if cfg[key] else " off"), lambda j, k=key: again(j, **{k: not cfg[k]}), 1
            )
        page.button("Destinations", lambda j: setup(page, j, cfg, 0), 2)
        page.button("Preview enabling", lambda j: setup(page, j, dict(cfg, enabled=True), 2), 2)
        page.button("Preview disabling", lambda j: setup(page, j, dict(cfg, enabled=False), 2), 2)
    else:
        page.embed.add_field(
            name="Enable future games" if cfg["enabled"] else "Disable future games",
            value="Existing lobbies keep their configuration through safe cleanup.",
            inline=False,
        )
        if cfg["enabled"]:
            page.embed.add_field(name="Preflight", value=diagnostics(svc, g, cfg))

        async def save(j):
            try:
                async with store.session(g.id) as db:
                    old = await db.config()
                    if old.get("version") != cfg.get("version"):
                        raise Denied("Configuration changed. Reopen setup.")
                    if cfg["enabled"]:
                        if not (cfg["balanced"] or cfg["captains"]):
                            raise Denied("Enable at least one supported mode.")
                        validate(svc.bot, g, cfg, page.app.STAFF_ROLE_NAMES)
                        if any(cfg["general"] in r["rooms"].values() for r in await db.games()):
                            raise Denied("Choose permanent General, not a team channel.")
                    await page.guard(j)
                    await db.reserve(j.id, page.actor, None, "enable" if cfg["enabled"] else "disable")
                    saved = dict(cfg, version=j.id, since=j.id)
                    await db.configure(saved)
                    svc.config = saved
                    svc.request()
            except (Issue, store.Busy) as exc:
                raise Denied(str(exc)) from None
            await j.edit_original_response(
                view=note("Voice automation " + ("enabled." if saved["enabled"] else "disabled."))
            )

        page.button("Confirm enable" if cfg["enabled"] else "Confirm disable", save, 0, danger=True)
        page.button("Edit", lambda j: setup(page, j, cfg, 1), 0)
    await page.show(i)


def people(g, ids):
    names = []
    for uid in sorted(ids):
        m = g.get_member(uid)
        label = (
            discord.utils.escape_mentions(discord.utils.escape_markdown(m.display_name))
            if m
            else "Unavailable"
        )
        names.append(label[:36])
    return ", ".join(names) or "None"


def game_label(game):
    number = game.get("game_number")
    return f"Game {number} · {game['id']}" if number in (1, 2) else f"Game {game['id']}"


def detail(g, game):
    lines = [("Captains Draft" if game["mode"] == "captains" else "Balanced") + " · " + timing(game)]
    if game.get("test_mode"):
        lines.append(f"Test game · {len(game['synthetic'])} simulated slots excluded from movement")
    for side in SIDES:
        ch = g.get_channel(game["rooms"].get(side))
        ids = set(ch.voice_states) if ch else set()
        team = set(game[side])
        spectators = ids - set(game["blue"] + game["red"]) - set(game.get("synthetic", ()))
        lines.append(
            f"**{side.title()}** · "
            + (f"<#{ch.id}>" if ch else "Unavailable")
            + f" · {len(team & ids)}/{len(team)} connected\nRoster · {people(g, team)}\nMissing · {people(g, team - ids)}"
            + f"\n{len(spectators)} spectators · {people(g, spectators)}"
        )
    if game.get("last"):
        lines.append(f"Last checked <t:{game['last']}:R>")
    if game.get("failed"):
        lines.append(f"{game['failed']} moves failed. Check access and retry Move now.")
    for key in ("error", "notice"):
        if game.get(key):
            lines.append(game[key])
    return "\n\n".join(lines)


async def perform(page, i, game, action):
    svc = page.service.bot.voice_service

    async def auth():
        await page.guard(i)
        await page.service.authorize(page.guild, page.actor, action in ("reset", "settings"))

    try:
        result = await svc.act(page.guild, page.actor, i.id, action, game["id"], game["revision"], auth)
    except (Issue, store.Busy) as exc:
        raise Denied(str(exc)) from None
    await management(home(page), i, target=game["id"], status=result)


async def reset(page, i, game):
    confirm = home(page, True)
    await confirm.guard(i)
    ids = " · ".join(f"<#{v}>" for v in game["rooms"].values())
    confirm.embed = card(
        "Confirm emergency cleanup",
        f"{game_label(game)} · {ids or 'Pending creation'}\n"
        f"Return occupants to <#{game['cfg']['general']}>. Spectators without access will disconnect. "
        "Delete only empty managed channels. "
        "This ends voice management for this game.",
    )
    confirm.button("Confirm cleanup", lambda j: perform(confirm, j, game, "reset"), 0, danger=True)
    confirm.button("Cancel", confirm.refresh, 0)
    await confirm.show(i)


async def management(page, i, target=None, status=None):
    svc = page.service.bot.voice_service
    games = sorted(svc.games.values(), key=lambda r: r["id"], reverse=True)
    cfg = {**DEFAULTS, **svc.config}
    active = "Enabled" if cfg["enabled"] else "Disabled"
    running = svc.task and not svc.task.done()
    page.embed = card(MODULE, f"{active} · {len(games)} open · Worker {'running' if running else 'offline'}")
    if status:
        page.embed.add_field(name="Action", value=status)
    if svc.error:
        page.embed.add_field(name="Worker failure", value=svc.error)

    async def inspect(j):
        child = home(page)
        child.embed = card("Voice diagnostics", describe(cfg) + "\n\n" + diagnostics(svc, page.guild, cfg))
        child.embed.add_field(
            name="Access",
            value=(
                "Any server member outside the match can talk and watch streams in either team room. "
                "Owners and Administrators bypass team restrictions."
            ),
        )
        child.button("Voice management", child.refresh, 0)
        await child.show(j)

    if games:
        game = next((r for r in games if r["id"] == target), None)
        if target is None and not svc.multiple:
            game = games[0]
        if svc.multiple or not game:
            page.select(
                "Open lobby",
                {v["id"]: game_label(v) + " · " + timing(v) for v in games[:25]},
                lambda j, key: management(home(page), j, int(key)),
                0,
            )
        if not game:
            page.embed.add_field(name="Select a game", value="Choose a lobby before using voice controls.")
        else:
            page.refresh = lambda j: management(home(page), j, target=game["id"])
            page.embed.add_field(name=game_label(game), value=detail(page.guild, game))

        async def choose(j, key):
            if key == "reset":
                await reset(page, j, game)
            elif key == "settings":
                confirm = home(page, True)
                await confirm.guard(j)
                cfg = svc.config
                if not cfg.get("enabled"):
                    raise Denied("Confirm valid destinations through setup first.")
                confirm.embed = card(
                    "Confirm voice destinations",
                    f"{game_label(game)} · replace this lobby’s settings with:\n"
                    + describe(cfg)
                    + "\nExisting deadlines are unchanged.",
                )

                async def update(k):
                    if cfg != svc.config:
                        raise Denied("Configuration changed. Refresh.")
                    await perform(confirm, k, game, "settings")

                confirm.button("Apply settings", update, 0, danger=True)
                confirm.button("Cancel", confirm.refresh, 0)
                await confirm.show(j)
            elif key in ACTIONS:
                await perform(page, j, game, key)

        if game:
            page.select("Voice controls", ACTIONS, choose, 1)
    else:
        page.embed.add_field(name="Configuration", value=describe(cfg))
    page.button("Configuration", lambda j: setup(page, j), 2)
    page.button("Diagnostics", inspect, 2)
    if page.setup:
        page.button("Refresh", page.refresh, 2)
    await page.show(i)


COMMANDS = {
    "vcsetup": "Configure automated game voice lobbies (Administrator).",
    "vclobby": "Inspect players, spectators, timers and voice controls.",
    "vcstatus": "Inspect voice health and configuration.",
    "move": "Move players from General or shared voice channels now.",
    "recall": "Return current occupants to General and keep the rooms.",
    "repairvc": "Reconcile permissions and missing team channels.",
    "resetvc": "Preview emergency voice cleanup (Administrator).",
}


def register(bot, app):
    dashboard = bot.staff_dashboard
    svc = bot.voice_service = Service(bot, app)
    dashboard.routes[MODULE] = management

    async def deleted(channel):
        if channel.id in svc.managed or channel.id in [
            svc.config.get(k) for k in ("general", "category", "log")
        ]:
            svc.request()

    async def changed_role(*roles):
        if svc.games and any(
            r.name in app.STAFF_ROLE_NAMES or r.id == svc.config.get("verified") for r in roles
        ):
            svc.request()

    bot.add_listener(deleted, "on_guild_channel_delete")
    for event in ("on_guild_role_update", "on_guild_role_delete", "on_guild_role_create"):
        bot.add_listener(changed_role, event)

    def command(name):
        @bot.command(name=name, help=COMMANDS[name])
        async def launch(ctx):
            admin = name in ("vcsetup", "resetvc")

            async def auth():
                member = await dashboard.authorize(ctx.guild, ctx.author.id, admin)
                if name in ("move", "recall", "repairvc") and svc.multiple:
                    raise Denied("Select an open game through !vclobby.")
                return member

            try:
                await auth()
                if name in ("move", "recall", "repairvc"):
                    if len(svc.games) != 1:
                        raise Denied("Select an open game through !vclobby.")
                    game = next(iter(svc.games.values()))
                    key = {"repairvc": "repair"}.get(name, name)
                    result = await svc.act(
                        ctx.guild, ctx.author.id, ctx.message.id, key, game["id"], game["revision"], auth
                    )
                    if "VC-" in result:
                        raise Denied("Voice action incomplete. Open !vclobby for recovery details.")
                    await ctx.send("Voice request processed. Check !vclobby for private details.")
                    return
            except (Denied, Issue, store.Busy) as exc:
                await ctx.send(str(exc))
                return
            except Exception as exc:
                await ctx.send("Voice operation unavailable · " + failure("command", exc))
                return
            # Native channel/role selectors require guild context. Only this launcher is public.
            view = ui.LayoutView(timeout=120)
            button = ui.Button(label="Open privately")
            view.add_item(
                ui.Container(
                    ui.Section("**PCL · Voice management**", accessory=button), accent_colour=0x27B6A9
                )
            )

            async def click(i):
                page = Page(dashboard, ctx.guild, ctx.author.id, MODULE, setup=True, admin=admin)

                async def open_page():
                    if name == "vcsetup":
                        await setup(page, i)
                    elif name == "resetvc" and len(svc.games) == 1 and not svc.multiple:
                        await reset(page, i, next(iter(svc.games.values())))
                    else:
                        await management(page, i)

                await handle(dashboard, i, "shared", lambda: page.guard(i), open_page)

            button.callback = click
            await ctx.send(view=view, allowed_mentions=discord.AllowedMentions.none())

    for name in COMMANDS:
        command(name)
