"""Private series controls and in-place updates to the existing match posts."""

import asyncio
import logging
import time
from datetime import timedelta
from types import SimpleNamespace

import discord
import psycopg
from discord import ui

import match_posts
import pcl_ui
import rematch_store as store
import voice_lobbies
from history_recovery_discord import authorized
from staff_dashboard_views import Denied, Page, card

log = logging.getLogger(__name__)


def score(d, next_game=False):
    n = len(d["games"]) + int(next_game)
    a, b = d["score"]
    return f"Series game {n} • A **{a}–{b}** B • Blue = Team {'A' if n % 2 else 'B'}"


def summary(d):
    state = d["state"]
    lines = [score(d)]
    if state == "offer":
        blue = sum(p[0] in d["accepted"] for p in d["teams"][:5])
        total = len(d["accepted"])
        lines.extend(
            [
                f"🔵 Blue **{blue}/5**  •  🔴 Red **{total - blue}/5**",
                f"**Rematch • {total}/10**  ·  Expires <t:{int(d['deadline'])}:R>",
            ]
        )
    elif state == "done":
        lines.append("Rematch closed • " + d["reason"])
        if len(d["games"]) > 1:
            a, b = d["score"]
            side = int(b > a)
            start = 5 * (side ^ ((len(d["games"]) - 1) % 2))
            winners = " ".join(f"<@{p[0]}>" for p in d["teams"][start : start + 5])
            lines.append(
                "**Series complete • "
                + ("Tie**" if a == b else f"Team {'AB'[side]} wins**\n{winners}")
            )
            lines.append("Games • " + ", ".join(f"#{g}" for g in d["games"]))
    else:
        lines.append("Rematch accepted • 10/10")
        if state == "ready":
            lines.append(
                f"Ready check • {len(d['ready'])}/10 • <t:{int(d['deadline'])}:R>"
            )
        if state in ("playing", "continued"):
            lines.append(f"Next game • #{d['number']}")
    return "\n".join(lines)


class Choice(
    ui.DynamicItem[ui.Button],
    template=r"pcl:series:(?P<token>[a-f0-9]{32}):(?P<vote>[yn])",
):
    def __init__(self, token, yes):
        self.token, self.yes = token, yes
        super().__init__(
            ui.Button(
                label="Rematch" if yes else "Decline",
                style=discord.ButtonStyle.success
                if yes
                else discord.ButtonStyle.danger,
                custom_id=f"pcl:series:{token}:{'y' if yes else 'n'}",
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["token"], match["vote"] == "y")

    async def callback(self, i):
        await i.response.defer(ephemeral=True, thinking=True)
        text = "Use the current match-history result."
        if i.guild and match_posts.allowed(i.guild, i.channel):
            text = await i.client.rematches.vote(i, self.yes, self.token)
        await i.followup.send(text, ephemeral=True, allowed_mentions=pcl_ui.NONE)


def options(app, ctx, other, match, mode, blue, red, winner):
    game = other or {}
    return {
        "g": ctx.guild.id,
        "match": match,
        "number": game.get("game_number", app.game_number),
        "mode": mode,
        "blue": blue,
        "red": red,
        "winner": winner,
        "channel": game.get("teams_channel", app.last_teams_channel_id),
        "history": game.get("history_channel", app.last_match_history_channel_id),
        "mid": game.get("history_message", app.last_match_history_message_id),
    }


def current(c, d):
    row = store.get(c, d["guild"], d["match"], True)
    return (
        row
        if row and row["token"] == d["token"] and row["version"] == d["version"]
        else None
    )


def bind(c, d, mid, cid, embed):
    row = store.get(c, d["guild"], d["match"], True)
    if row and row["token"] == d["token"]:
        row.update(mid=mid, channel=cid, embed=embed)
        store.save(c, row, row["version"] != d["version"])


def change(c, d, **updates):
    row = current(c, d)
    if row and not store.expired(c, row):
        row.update(updates)
        store.save(c, row)
        return True
    return False


def damaged(app, d):
    joins = getattr(getattr(app, "rematch_service", None), "joins", {})
    return store.overlaps(d, joins) or any(
        p[0] in app.player_queue
        or p[0] in app.waitlist_queue
        or app.in_active_game(p[0])
        for p in d["teams"]
    )


def slot(app):
    if getattr(app.bot, "season_transition", False):
        return None
    if (
        not app.queue_snapshot_restored
        or not app.bot.is_ready()
        or app.riot.pending_game()
    ):
        return None
    if not (
        app.queue_message_id
        or app.player_queue
        or app.waitlist_queue
        or app.queue_locked
        or app.ready_check
        or app.captain_draft
        or app.last_teams_message_id
    ):
        return "primary"
    if not app.other_game and not app.riot.enabled():
        return "other"


def lineup(app, d, members):
    result = []
    for uid, role, cap in d["teams"][5:] + d["teams"][:5]:
        member = members[uid]
        player = app.get_player(uid)
        if (
            not player
            or member.bot
            or member.is_timed_out()
            or app.awaiting_return(uid, member)
            or app.penalties.restriction(uid)
            or app.queue_eligibility(player, d["mode"])
        ):
            raise ValueError("Eligibility changed")
        player = dict(
            app.queue_profile(player),
            series_id=d["series"],
            series_label=score(d, True),
        )
        if d["mode"] == "mayram":
            player.update(app.mayram_ratings.get_rating(uid))
        else:
            from three_roles import allowed
            if role not in allowed(player, False):
                raise ValueError("This rematch would require a new role selection.")
            player["assigned_role"] = role
        if d["mode"] == "captains":
            player["draft_captain"] = cap
        result.append(player)
    return result[:5], result[5:]


def ready_card(app, d):
    closed = d["state"] != "ready"
    check = {
        "roster": [p[0] for p in d["teams"]],
        "confirmed": set(d["ready"]),
        "rematch": True,
        "deadline": d["deadline"],
        "game_number": d["number"],
        "mode": d["mode"],
    }
    embed = app.ready_check_embed(
        check, "Rematch cancelled" if closed else "Ready Check"
    )
    return pcl_ui.card(
        embed, app.ReadyControls(closed=closed), marker="pcl:rematch:" + d["token"]
    )


def active(app, mid):
    return mid in (
        app.last_teams_message_id,
        (app.other_game or {}).get("teams_message"),
    )


def install_game(app, d, game, where):
    """No awaits between the final slot check, queue checkpoint and live handoff."""
    if slot(app) != where or damaged(app, d):
        return False
    state = app.queue_snapshot()
    if where == "other":
        state["other_game"] = game
    else:
        state.update(game)
    with app.connect() as c:
        c.execute("SELECT pg_advisory_xact_lock(737015204303)")
        checkpoint = c.execute(
            "SELECT payload FROM bot_queue_state WHERE id=1 FOR UPDATE"
        ).fetchone()
        if not checkpoint or checkpoint[0] != app.last_queue_snapshot:
            return False
        row = current(c, d)
        if not row or store.expired(c, row):
            return False
        row.update(state="playing", published=False, teams_finalized=time.time())
        store.save(c, row)
        payload = app.recovery.save(c, state)
    if where == "other":
        app.other_game = game
    else:
        app.game_number = game["game_number"]
        app.active_queue_type = game["queue_type"]
        app.queue_channel_id = app.last_teams_channel_id = game["teams_channel"]
        app.last_teams_message_id = game["teams_message"]
        app.last_blue_team, app.last_red_team = game["blue"], game["red"]
        app.player_queue.update(game["players"])
        app.last_teams_embed_title = "PCL Match Ready"
        app.last_teams_embed_description = None
        app.last_match_history_message_id = app.last_match_history_channel_id = None
        app.voice_game = game["voice"]
        app.queue_locked = True
        app.queue_test_mode = False
        app.match_revision = game["revision"]
    app.last_queue_snapshot = payload
    if voice := getattr(app.bot, "voice_service", None):
        voice.checkpoint(app.voice_game, app.queue_locked, app.last_teams_message_id)
    app.bot.staff_dashboard.wake.set()
    return True


async def db(fn, *args, **kwargs):
    return await asyncio.to_thread(store.transaction, lambda c: fn(c, *args, **kwargs))


class Service:
    def __init__(self, app):
        self.app = app
        self.wake = asyncio.Event()
        self.task = None
        self.next_probe = {}
        self.joins = {}

    def joined(self, uid):
        # Only the event loop changes this map. Never block signup on series I/O.
        self.joins[uid] = time.time()
        self.wake.set()

    async def invalidate_joins(self, g):
        if self.joins:
            batch = self.joins.copy()
            await db(store.conflict, g, batch)
            for uid, stamp in batch.items():
                if self.joins.get(uid) == stamp:
                    del self.joins[uid]

    def start(self):
        if not self.task or self.task.done():
            self.task = asyncio.create_task(self.run())
        self.wake.set()

    async def vote(self, i, yes, token=None):
        if i.guild_id != self.app.match_guild_id() or i.user.bot:
            return "Invalid server or member."
        try:
            answer = await db(
                store.click, i.guild_id, i.message.id, i.user.id, yes, token
            )
            self.wake.set()
            return answer
        except psycopg.Error:
            return "Storage unavailable. Please retry."

    async def deliver(self, channel, match, mid, embed):
        d = await db(store.get, channel.guild.id, match)
        post = await match_posts.render(channel, match, mid, embed, series=d)
        if d:
            await db(bind, d, post.id, channel.id, embed.to_dict())
        return post

    async def launch(self, guild, channel, d):
        app = self.app
        async with (
            app.team_generation_lock,
            app.queue_start_lock,
            app.queue_creation_lock,
        ):
            where = slot(app)
            if not where or damaged(app, d):
                raise ValueError("Queue or game slot changed")
            members = {}
            for uid, _, _ in d["teams"]:
                m = guild.get_member(uid) or await guild.fetch_member(uid)
                members[uid] = m
            blue, red = await asyncio.to_thread(lineup, app, d, members)
            if d["mode"] == "captains":
                caps = [
                    next(p["discord_id"] for p in team if p["draft_captain"])
                    for team in (blue, red)
                ]
                draft = SimpleNamespace(captains=caps, confirmed=(True, True))
            else:
                draft = None
            mid = d["ready_id"]
            post = await match_posts.owned(channel, mid)
            if not post or not pcl_ui.marked(post, "pcl:rematch:" + d["token"]):
                raise ValueError("Ready post unavailable")
            voice = voice_lobbies.seed(
                guild.id, mid, d["mode"], blue, red, False, draft
            )
            if voice:
                voice["game_number"] = d["number"]
            import match_snapshot
            signups = {p["discord_id"]: dict(p) for p in blue + red}
            match_snapshot.lock(blue, red, d["mode"], parent=d["match"])
            game = {
                "game_number": d["number"],
                "queue_type": d["mode"],
                "locked": True,
                "test_mode": False,
                "players": signups,
                "waitlist": {},
                "message_id": None,
                "channel_id": channel.id,
                "blue": blue,
                "red": red,
                "teams_channel": channel.id,
                "teams_message": mid,
                "history_message": None,
                "history_channel": None,
                "revision": app.match_revision + 1,
                "voice": voice,
                "started": None,
                "activity": None,
                "expires": None,
                "active_betting_id": None,
                "embed_description": None,
                "committed_result": None,
                "draft": None,
                "ready": None,
            }
            # Serialize with the queue recovery worker's optimistic checkpoint.
            if not hasattr(app.bot, "queue_write_lock"):
                app.bot.queue_write_lock = asyncio.Lock()
            async with app.bot.queue_write_lock:
                if not install_game(app, d, game, where):
                    raise ValueError("Signup changed")
            self.wake.set()

    async def publish_game(self, guild, channel, d):
        app = self.app
        mid = d["ready_id"]
        if not active(app, mid):
            return await db(change, d, state="done", reason="Game cancelled")
        if d.get("published"):
            return
        other = None if mid == app.last_teams_message_id else app.other_game
        if app.riot.enabled() and d["mode"] != "mayram" and not other:
            if not channel:
                return
            pending = app.riot.pending_game()
            if pending and pending["snapshot"].get("teams_message_id") != mid:
                return
            if not pending:
                if d.get("retry_after", 0) > time.time():
                    return
                try:
                    import match_snapshot
                    code = await app.riot.create_game(
                        {
                            "blue": match_snapshot.for_tournament(app.last_blue_team),
                            "red": match_snapshot.for_tournament(app.last_red_team),
                            "queue_type": d["mode"],
                            "game_number": d["number"],
                            "channel_id": channel.id,
                            "guild_id": guild.id,
                            "teams_message_id": mid,
                        }
                    )
                except app.riot.RiotError:
                    # Never downgrade a tournament to a manual match on setup failure.
                    await db(change, d, retry_after=time.time() + 60)
                    post = await match_posts.owned(channel, mid)
                    if post and pcl_ui.marked(post, "pcl:rematch:" + d["token"]):
                        embed = discord.Embed(
                            title=f"Game #{d['number']} • Tournament setup delayed",
                            description="Staff should check Riot setup and linked accounts. Retrying in one minute.",
                        )
                        await post.edit(
                            **pcl_ui.card(
                                embed, marker="pcl:rematch:" + d["token"], edit=True
                            )
                        )
                    log.warning(
                        "Rematch tournament setup deferred for game %s", d["number"]
                    )
                    return
            else:
                code = pending["code"]
            app.last_teams_embed_description = f"Tournament lobby code: `{code}`"
        if (
            channel
            and await match_posts.owned(channel, mid)
            and not await app.update_teams_message(other=other)
        ):
            return
        if await app.sync_history(guild, other=other):
            await db(change, d, published=True)
            service = getattr(app, "prediction_service", None)
            if service and channel and d["mode"] != "mayram" and d.get("teams_finalized"):
                await service.open(guild, channel.get_partial_message(mid), d["number"],
                                   finalized=d["teams_finalized"])
            if not app.other_game:
                await app.ensure_queue_launcher(repost=True)

    async def reconcile(self, guild, d, dirty=True):
        app = self.app
        ch = guild.get_channel(d["queue"])
        if d["state"] in store.PENDING:
            if await db(store.expired, d):
                self.wake.set()
                return
            if not ch or damaged(app, d):
                return await db(change, d, state="done", reason="Queue changed")
        if d["state"] == "accepted":
            if not slot(app):
                return await db(
                    change, d, state="done", reason="No game slot available"
                )
            marker = "pcl:rematch:" + d["token"]
            if not d.get("number"):
                await db(
                    change,
                    d,
                    number=await asyncio.to_thread(app.reserve_game_number),
                    ready_deadline=time.time() + app.READY_CHECK_SECONDS,
                )
                self.wake.set()
                return
            post = None
            async for candidate in ch.history(
                limit=None,
                after=discord.Object(
                    id=discord.utils.time_snowflake(
                        discord.utils.utcnow() - timedelta(minutes=3)
                    )
                ),
            ):
                if candidate.author.id == guild.me.id and pcl_ui.marked(
                    candidate, marker
                ):
                    post = candidate
                    break
            deadline = d["ready_deadline"]
            if not post:
                post = await ch.send(
                    **ready_card(app, dict(d, state="ready", deadline=deadline)),
                    nonce=d["token"][:24],
                )
            if not await db(
                change, d, state="ready", ready_id=post.id, deadline=deadline
            ):
                fresh = await db(store.get, d["guild"], d["match"])
                if not fresh or fresh.get("ready_id") != post.id:
                    await post.edit(**ready_card(app, dict(d, state="done")))
            self.wake.set()
            return
        if d["state"] == "launch":
            try:
                await self.launch(guild, ch, d)
            except (ValueError, discord.NotFound) as exc:
                await db(
                    change, d, state="done", reason="Eligibility, queue or post changed"
                )
                log.info("Rematch cancelled: %s", type(exc).__name__)
            return
        if d["state"] == "playing" and not d.get("published"):
            await self.publish_game(guild, ch, d)
            return
        if d["state"] == "playing" and not active(app, d["ready_id"]):
            return await db(change, d, state="done", reason="Game cancelled")
        if d["state"] in ("offer", "ready"):
            if time.monotonic() >= self.next_probe.get(d["match"], 0):
                dirty = True
                self.next_probe[d["match"]] = time.monotonic() + 15
        else:
            self.next_probe.pop(d["match"], None)
        if not dirty:
            return
        if ch and d.get("ready_id") and d["state"] in ("ready", "done"):
            post = await match_posts.owned(ch, d["ready_id"])
            if post and pcl_ui.marked(post, "pcl:rematch:" + d["token"]):
                payload = ready_card(app, d)
                if not pcl_ui.current(post, payload["view"]):
                    await post.edit(**payload)
            elif d["state"] == "ready":
                return await db(change, d, state="done", reason="Ready post missing")
        history = match_posts.history(guild)
        if d.get("embed") and match_posts.allowed(guild, history):
            await self.deliver(
                history,
                d["match"],
                d["mid"] if d["channel"] == history.id else None,
                discord.Embed.from_dict(d["embed"]),
            )

    async def run(self):
        app = self.app
        while not app.bot.is_closed():
            self.wake.clear()
            try:
                g = app.match_guild_id()
                guild = app.bot.get_guild(g) if g else None
                if guild and app.queue_snapshot_restored and app.bot.is_ready():
                    await self.invalidate_joins(g)
                    for stale in await db(store.retired, g):
                        try:
                            channel = guild.get_channel(stale["queue"])
                            if not channel:
                                continue
                            post = await match_posts.owned(channel, stale["ready_id"])
                            if post and pcl_ui.marked(
                                post, "pcl:rematch:" + stale["token"]
                            ):
                                await post.edit(**ready_card(app, stale))
                            await db(store.cleaned, g, stale["ready_id"])
                        except (discord.HTTPException, ValueError):
                            log.warning("Retired ready card inaccessible")
                    for d, dirty in await db(store.due, g):
                        async with app.result_lock:
                            fresh = await db(store.get, g, d["match"])
                            if fresh and fresh["token"] == d["token"]:
                                try:
                                    await self.reconcile(
                                        guild,
                                        fresh,
                                        dirty or fresh["version"] != d["version"],
                                    )
                                except Exception:
                                    log.exception(
                                        "Series update deferred for game %s",
                                        d["games"][-1],
                                    )
            except Exception:
                log.exception("Series reconciliation deferred")
            try:
                await asyncio.wait_for(self.wake.wait(), 3)
            except TimeoutError:
                pass


async def manage(root, i):
    g = root.guild.id
    page = Page(root.service, root.guild, root.actor, "Queue", parent=root.refresh)
    page.refresh = lambda j: manage(root, j)
    expected = enabled, maximum = await db(store.settings, g)
    offers = await db(store.pending, g)
    page.embed = card(
        "PCL · Rematches",
        f"**{'Enabled' if enabled else 'Disabled'}** • Limit {maximum} per series\n"
        f"{len(offers)} pending • 60 seconds • All ten players required",
    )

    async def apply(j, value=None):
        if not await authorized(root.guild, root.actor):
            raise Denied("Administrator access required.")
        if value is not None and not value.isdecimal():
            raise Denied("Enter a whole number from 1 to 99.")
        try:
            await db(
                store.configure,
                g,
                root.actor,
                j.id,
                not enabled if value is None else enabled,
                maximum if value is None else int(value),
                expected,
            )
        except ValueError as exc:
            raise Denied(str(exc)) from exc
        page.app.rematch_service.wake.set()
        await page.refresh(j)

    if await authorized(root.guild, root.actor):
        page.button("Disable" if enabled else "Enable", apply, 0)
        page.form(
            "Set limit", [("Maximum consecutive rematches", str(maximum))], apply, 0
        )

    for d in offers:

        async def cancel(j, d=d):
            try:
                await db(store.cancel, g, root.actor, j.id, d["match"], d["token"])
            except ValueError as exc:
                raise Denied(str(exc)) from exc
            page.app.rematch_service.wake.set()
            await page.refresh(j)

        page.section(f"**#{d['games'][-1]}** • {summary(d)}", "Cancel", cancel)
    await page.show(i)
