"""Durable voice reconciliation. Nothing here records or changes a game result."""

import asyncio
import logging
import time
import uuid

import discord

import voice_store as store
from voice_access import (
    SIDES,
    Issue,
    check,
    closed,
    fetch,
    general,
    log_channel,
    name,
    policy,
    require,
    require_perms,
    signature,
    validate,
)

END = ("recall", "cleanup", "completed")
FIELD = "🔊 Voice lobbies"
log = logging.getLogger(__name__)


def seed(gid, message, mode, blue, red, testing, draft):
    if testing or mode not in ("open", "diamond", "emerald", "captains") or not message:
        return None
    if len(blue) != 5 or len(red) != 5 or any(p.get("test_player") for p in blue + red):
        return None
    ids = [p.get("discord_id") for p in blue + red]
    if len(set(ids)) != 10 or any(not isinstance(i, int) or i <= 0 for i in ids):
        return None
    caps = []
    if mode == "captains":
        if not draft or not all(draft.confirmed) or len(draft.captains) != 2:
            return None
        caps = list(draft.captains)
        if any(cap not in ids[i * 5 : i * 5 + 5] for i, cap in enumerate(caps)):
            return None
    return dict(id=message, guild=gid, mode="captains" if caps else "balanced", captains=caps)


def roster(q):
    teams = {side: sorted(p["discord_id"] for p in q[side]) for side in SIDES}
    require(
        not q.get("test_mode")
        and q["queue_type"] in ("open", "emerald", "diamond", "captains")
        and all(len(ids) == 5 for ids in teams.values())
        and len(set(teams["blue"] + teams["red"])) == 10
        and not any(p.get("test_player") for side in SIDES for p in q[side]),
        "Invalid roster. Check the active game.",
    )
    return teams


def initial(q, cfg):
    meta = q["voice"]
    return dict(
        **meta,
        **roster(q),
        cfg=cfg,
        phase="creating",
        revision=0,
        rooms={},
        intent={},
        names={},
        channel=q["teams_channel"],
        message=q["teams_message"],
        deadline=None,
        attempts=0,
    )


def timing(game):
    phase = game["phase"]
    if phase in ("pending", "recall"):
        label = "From General" if phase == "pending" else "Returning everyone to General"
        return f"{label} <t:{game['deadline']}:R>"
    return {
        "cancelled": "Manual joining only",
        "creating": "Preparing channels",
        "active": "Movement finished",
        "moving": "Moving players",
        "cleanup": "Cleanup pending",
        "completed": "Closed",
    }.get(phase, phase)


def announcement(game):
    if game["phase"] in ("completed", "cleanup", "creating"):
        return timing(game)
    return timing(game) + "\n" + " · ".join(f"<#{game['rooms'][s]}>" for s in SIDES if s in game["rooms"])


async def publish(bot, game):
    channel = bot.get_channel(game["channel"])
    require(channel, "Restore the team announcement channel.")
    msg = await channel.fetch_message(game["message"])
    require(msg.author.id == bot.user.id, "Team message owner changed.")
    value = announcement(game)
    if msg.flags.components_v2:
        # Preserve original component IDs and callbacks. Do not register a deserialized view.
        from discord.http import handle_message_parameters

        view = discord.ui.LayoutView.from_message(msg)
        box = next(c for c in view.children if isinstance(c, discord.ui.Container))
        heading = "### " + FIELD + "\n"
        for item in list(box.children):
            if isinstance(item, discord.ui.TextDisplay) and item.content.startswith(heading):
                box.remove_item(item)
        box.add_item(discord.ui.TextDisplay(heading + value))
        with handle_message_parameters(view=view, allowed_mentions=discord.AllowedMentions.none()) as params:
            await bot.http.edit_message(channel.id, msg.id, params=params)
    else:
        require(msg.embeds, "Restore the game announcement.")
        embed = msg.embeds[0].copy()
        for index, f in enumerate(embed.fields):
            if f.name == FIELD:
                embed.remove_field(index)
                break
        embed.add_field(name=FIELD, value=value, inline=False)
        await msg.edit(embed=embed, allowed_mentions=discord.AllowedMentions.none())


async def relocate(g, uid, source, dest, reason, guard=None):
    if uid not in source.voice_states:
        return False
    try:
        member = g.get_member(uid) or await g.fetch_member(uid)
        state = await member.fetch_voice()
    except discord.NotFound:
        return False
    if getattr(state.channel, "id", None) != source.id:
        return False
    if guard and not guard():
        return False
    if dest:
        p = dest.permissions_for(member)
        require(
            p.view_channel and p.connect, "A destination is inaccessible to a member. Check Connect and View."
        )
        require(
            not dest.user_limit or len(dest.voice_states) < dest.user_limit,
            "Destination full. Free capacity.",
        )
    await member.move_to(dest, reason=reason)
    return True


class Lobby:
    """One serialized operation. game is a fresh JSON snapshot acquired under the session lock."""

    def __init__(self, service, db, g, game):
        self.service, self.db, self.g, self.game = service, db, g, game
        self.cfg = game["cfg"]
        self.names = service.app.STAFF_ROLE_NAMES
        self.rooms = {}

    async def save(self, **updates):
        self.game.update(updates)
        await self.db.save(self.game)
        self.service.changed(self.game)

    async def notify(self, text):
        try:
            dest = log_channel(self.g, self.cfg, self.names)
            await dest.send(
                f"Voice · game {self.game['id']} · {text}", allowed_mentions=discord.AllowedMentions.none()
            )
        except Exception as exc:
            log.warning("voice log unavailable type=%s", type(exc).__name__)

    async def recover_receipts(self):
        game = self.game
        for side, reason in list(game["intent"].items()):
            require(
                self.g.me.guild_permissions.view_audit_log,
                "Uncertain creation. Grant View Audit Log for recovery, then repair.",
            )
            found = [
                entry.target.id
                async for entry in self.g.audit_logs(
                    action=discord.AuditLogAction.channel_create, user=self.g.me, limit=200
                )
                if entry.reason == reason and entry.target and entry.user_id == self.g.me.id
            ]
            require(
                len(found) == 1,
                "Creation receipt uncertain. Inspect the channel creation audit and retry repair.",
            )
            game["rooms"][side] = found[0]
            del game["intent"][side]
            await self.save()

    async def load(self):
        await self.recover_receipts()
        game = self.game
        ids = list(game["rooms"].values())
        require(
            len(ids) == len(set(ids)) and self.cfg["general"] not in ids,
            "Conflicting channel IDs. Stop and inspect.",
        )
        for side, uid in list(game["rooms"].items()):
            ch = await fetch(self.g, uid, discord.VoiceChannel)
            if ch:
                self.rooms[side] = ch
            else:
                del game["rooms"][side]
                await self.save()

    async def create(self, side, category, rules):
        game = self.game
        reason = "PCL voice " + uuid.uuid4().hex
        game["intent"][side] = reason
        await self.save()
        try:
            ch = await self.g.create_voice_channel(
                name(self.g, game, side), category=category, overwrites=rules, reason=reason
            )
        except discord.HTTPException as exc:
            if exc.status in (400, 401, 403, 404, 429):
                del game["intent"][side]
                await self.save()
            raise
        self.rooms[side] = ch
        game["rooms"][side] = ch.id
        del game["intent"][side]
        await self.save()

    async def sync(self, teams):
        g, game = self.g, self.game
        changed = any(teams[s] != game[s] for s in SIDES)
        if changed:
            game["previous"] = {s: game[s] for s in SIDES}
            await self.save(**teams)
        for i, cap in enumerate(game["captains"]):
            m = g.get_member(cap)
            if m:
                game["names"][SIDES[i]] = m.display_name
        category = validate(self.service.bot, g, self.cfg, self.names, 2 - len(self.rooms))
        if not self.rooms and game["phase"] == "creating":
            for uid in teams["blue"] + teams["red"]:
                member = g.get_member(uid) or await g.fetch_member(uid)
                require(not member.bot, "Bot accounts cannot be participants.")
        for side in SIDES:
            rules = policy(g, game, side, self.names)
            if side not in self.rooms:
                await self.create(side, category, rules)
            ch = self.rooms[side]
            updates = {}
            if signature(ch.overwrites) != signature(rules):
                updates["overwrites"] = rules
            if ch.category_id != category.id:
                updates["category"] = category
            if game["mode"] == "captains" and ch.name != name(g, game, side):
                updates["name"] = name(g, game, side)
            if updates:
                ch = self.rooms[side] = await ch.edit(reason="PCL roster permissions", **updates)
            check(g, ch, game, side, rules)
        # Channel overwrite changes alone do not evict already connected users.
        for side, other in (("blue", "red"), ("red", "blue")):
            source = self.rooms[side]
            for uid in list(source.voice_states):
                if uid in teams[other]:
                    await relocate(g, uid, source, self.rooms[other], "PCL team swap", self.current)
                elif uid not in teams[side]:
                    m = g.get_member(uid) or await g.fetch_member(uid)
                    if not source.permissions_for(m).connect:
                        await relocate(g, uid, source, None, "PCL access removed", self.current)
        game.pop("previous", None)
        if game["phase"] == "creating":
            await self.save(phase="pending", deadline=int(time.time()) + self.cfg["delay"])

    def current(self):
        return self.service.current(self.game)

    async def move(self):
        game = self.game
        source = general(self.g, self.cfg)
        # Freeze this one event. Consume each attempt before the network call.
        if game["phase"] != "moving":
            ids = [uid for s in SIDES for uid in game[s] if uid in source.voice_states]
            await self.save(phase="moving", remaining=ids, deadline=None, failed=0)
        while game["remaining"]:
            if not self.current() or await self.db.recorded(game["message"]):
                return
            uid = game["remaining"].pop(0)
            await self.save()
            dest = next((self.rooms[s] for s in SIDES if uid in game[s]), None)
            if dest:
                try:
                    await relocate(self.g, uid, source, dest, "PCL team movement", self.current)
                except (discord.HTTPException, Issue, OSError) as exc:
                    game["failed"] += 1
                    log.warning("voice movement skipped type=%s", type(exc).__name__)
        await self.save(phase="active", moved=int(time.time()))
        if game["failed"]:
            await self.notify(
                f"{game['failed']} moves failed. Check permissions and use !move for remaining players."
            )

    async def recall(self, cleanup):
        g, game = self.g, self.game
        require(self.service.bot.is_ready() and not g.unavailable, "Waiting for voice state synchronization.")
        if cleanup:
            for side, ch in list(self.rooms.items()):
                rules = closed(g)
                if signature(ch.overwrites) != signature(rules):
                    self.rooms[side] = await ch.edit(overwrites=rules, reason="PCL closing voice lobby")
        if any(ch.voice_states for ch in self.rooms.values()):
            dest = await fetch(g, self.cfg["general"], discord.VoiceChannel)
            require(dest, "General is missing. Restore the destination before retrying.")
            require_perms(dest.permissions_for(g.me), ("view_channel", "connect", "move_members"), "General")
            failures = 0
            for ch in self.rooms.values():
                for uid in list(ch.voice_states):
                    try:
                        await relocate(g, uid, ch, dest, "PCL recall")
                    except (discord.HTTPException, Issue, OSError):
                        failures += 1
            require(
                not failures, "Recall incomplete. Check General capacity, member access and Move Members."
            )
            await asyncio.sleep(1)
        require(
            not any(ch.voice_states for ch in self.rooms.values()),
            "Waiting for empty channels. Check General access.",
        )
        if cleanup:
            for side, ch in self.rooms.items():
                require(
                    self.service.bot.is_ready()
                    and not g.unavailable
                    and g.get_channel(ch.id)
                    and not ch.voice_states,
                    "Waiting for reliable empty channel state.",
                )
                await ch.delete(reason="PCL empty game lobby")
                del game["rooms"][side]
                await self.save()
            await self.save(phase="completed", deadline=None, failed=0)
            await self.notify("Cleanup complete.")

    async def step(self, q, action=None):
        game = self.game
        now = int(time.time())
        ending = game["phase"] in END
        if action == "reset":
            await self.save(phase="cleanup", deadline=None)
        elif not ending:
            marker = self.service.finished.get(game["id"])
            if marker or await self.db.recorded(game["message"]):
                await self.save(phase="recall", deadline=marker or now + self.cfg["recall"])
            elif (q.get("voice") or {}).get("id") != game["id"]:
                await self.save(phase="cleanup", deadline=None)
            else:
                if not self.service.same_game(game):
                    return
                teams = roster(q)
                if not self.service.matches(teams):
                    return
                game.update(message=q["teams_message"], channel=q["teams_channel"])
                if action == "cancel":
                    await self.save(phase="cancelled", deadline=None)
                if action == "restart":
                    await self.save(phase="pending", deadline=now + self.cfg["delay"], failed=0)
                if not q["locked"] and action != "recall":
                    return
                await self.load()
                if action == "recall":
                    await self.save(phase="cancelled", deadline=None)
                    await self.recall(False)
                else:
                    await self.sync(teams)
                    if (
                        action == "move"
                        or game["phase"] == "moving"
                        or (game["phase"] == "pending" and time.time() >= game["deadline"])
                    ):
                        await self.move()
        if game["phase"] == "recall" and now >= game["deadline"]:
            await self.save(phase="cleanup", deadline=None)
        if game["phase"] == "cleanup":
            await self.load()
            await self.recall(True)
        await self.save(last=now, attempts=0, retry=0, error=None)
        await self.announce()

    async def announce(self):
        game = self.game
        key = [game["message"], announcement(game)]
        if game.get("posted") == key:
            return
        try:
            await publish(self.service.bot, game)
            await self.save(posted=key, notice=None)
        except Exception as exc:
            ref = failure("announcement", exc)
            await self.save(notice=f"Check team message and permissions · {ref}")

    async def run(self, q, action=None):
        try:
            await self.step(q, action)
        except Exception as exc:
            ref = failure("reconcile", exc)
            count = self.game["attempts"] + 1
            text = (
                str(exc) if isinstance(exc, Issue) else "Check channels, member access and bot permissions."
            )
            error = f"{text} · {type(exc).__name__} {getattr(exc, 'code', '')} · {ref}"
            await self.save(
                attempts=count, retry=int(time.time()) + min(300, 5 * 2 ** min(count - 1, 6)), error=error
            )
            if count in (1, 4, 8):
                await self.notify(error)
            return error


def failure(operation, exc):
    ref = "VC-" + uuid.uuid4().hex[:8].upper()
    log.warning(
        "voice operation=%s ref=%s type=%s code=%s",
        operation,
        ref,
        type(exc).__name__,
        getattr(exc, "code", None) or getattr(exc, "sqlstate", None),
    )
    return ref


class Service:
    def __init__(self, bot, app):
        self.bot, self.app = bot, app
        self.wake = asyncio.Event()
        self.task = None
        self.games = {}
        self.finished = {}
        self.config = {}
        self.error = None
        self.ready = False
        self.dirty = True

    @property
    def managed(self):
        return {uid for game in self.games.values() for uid in game["rooms"].values()}

    def changed(self, game):
        previous = self.games.get(game["id"], {})
        if game["phase"] == "completed":
            self.games.pop(game["id"], None)
            self.finished.pop(game["id"], None)
        else:
            self.games[game["id"]] = dict(game)
        if any(previous.get(k) != game.get(k) for k in ("phase", "deadline", "error", "failed", "notice")):
            self.bot.staff_dashboard.wake.set()

    def start(self):
        self.request()
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self.worker(), name="pcl-voice")

    def request(self):
        self.dirty = True
        self.wake.set()

    def result(self, meta):
        game = self.games.get(meta["id"]) if meta else None
        self.request()
        if game and game["phase"] not in END:
            deadline = int(time.time()) + game["cfg"]["recall"]
            self.finished[meta["id"]] = deadline
            return deadline

    def matches(self, teams):
        return all(
            sorted(p["discord_id"] for p in getattr(self.app, "last_" + s + "_team")) == teams[s]
            for s in SIDES
        )

    def swapped(self, meta):
        self.repost = meta["id"]
        self.request()

    def current(self, game):
        return self.same_game(game) and self.matches(game)

    def same_game(self, game):
        return (
            self.bot.is_ready()
            and self.app.queue_locked
            and not self.app.queue_test_mode
            and self.app.active_queue_type != "mayram"
            and game["id"] not in self.finished
            and (self.app.voice_game or {}).get("id") == game["id"]
        )

    async def tick(self, g, force=False):
        async with store.session(g.id) as db:
            cfg = self.config = await db.config()
            games = await db.games()
            q = await db.queue() if cfg.get("enabled") or games else {}
            meta = q.get("voice")
            self.games = {v["id"]: dict(v) for v in games}
            if (
                meta
                and meta["guild"] == g.id
                and cfg.get("enabled")
                and cfg.get(meta["mode"])
                and q.get("locked")
                and meta["id"] > cfg.get("since", 0)
                and meta["id"] not in self.games
                and not await db.recorded(q["teams_message"])
            ):
                new = initial(q, cfg)
                if self.current(new) and await db.insert(new):
                    games.append(new)
                    self.changed(new)
            for game in games:
                now = time.time()
                due = game.get("deadline") and now >= game["deadline"]
                end = game["phase"] not in END and (
                    game["id"] in self.finished or not meta or meta["id"] != game["id"]
                )
                if not end and not force:
                    if game.get("retry", 0) > now:
                        continue
                    if (
                        not due
                        and game["phase"] not in ("creating", "moving", "cleanup")
                        and now - game.get("last", 0) < 60
                    ):
                        continue
                if getattr(self, "repost", None) == game["id"]:
                    game.pop("posted", None)
                    self.repost = None
                await Lobby(self, db, g, game).run(q)

    async def worker(self):
        while not self.bot.is_closed():
            self.wake.clear()
            force, self.dirty = self.dirty, False
            try:
                if not self.ready:
                    await asyncio.to_thread(store.setup)
                    self.ready = True
                g = self.bot.get_guild(self.app.membership_guild_id())
                if g and self.bot.is_ready() and not g.unavailable and self.app.queue_snapshot_restored:
                    await self.tick(g, force)
                    self.error = None
            except store.Busy:
                self.dirty = True
            except Exception as exc:
                self.error = failure("worker", exc)
                self.dirty = True
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=2 if self.games or self.dirty else 30)
            except TimeoutError:
                pass

    async def act(self, g, uid, interaction, action, target, revision, authorize):
        async with store.session(g.id) as db:
            game = next((r for r in await db.games() if r["id"] == target), None)
            require(game and game["revision"] == revision, "Lobby changed. Refresh before acting.")
            require(action in ("reset", "repair") or game["phase"] not in END, "Game already ended.")
            q = await db.queue()
            if action not in ("reset", "repair"):
                require(
                    self.current(game)
                    and (q.get("voice") or {}).get("id") == target
                    and not await db.recorded(game["message"]),
                    "Match no longer active.",
                )
            await authorize()
            await db.reserve(interaction, uid, target, action)
            lobby = Lobby(self, db, g, game)
            error = await lobby.run(q, action)
            await lobby.notify(f"Staff {uid} · {action} · {error or timing(game)}")
            return error or timing(game)

    def summary(self):
        games = list(self.games.values())
        failures = sum(bool(r.get("error") or r.get("failed") or r.get("notice")) for r in games)
        return (
            f"🔊 {len(games)} lobby · {timing(games[0])}" if games else "",
            failures + int(bool(self.error)),
        )
