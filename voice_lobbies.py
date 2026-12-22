"""Durable voice reconciliation. Nothing here records or changes a game result."""

import asyncio
import logging
import json
import math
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


def participants(blue, red, testing):
    """Validate all ten slots before projecting the Discord members."""
    players = blue + red
    ids = [p.get("discord_id") for p in players]
    require(
        len(blue) == len(red) == 5
        and all(type(uid) is int and uid > 0 for uid in ids)
        and len(set(ids)) == 10,
        "Invalid roster. Check the active game.",
    )
    synthetic = sorted(p["discord_id"] for p in players if p.get("test_player"))
    require(not synthetic or testing is True, "Test players require a test queue.")
    return synthetic


def seed(gid, message, mode, blue, red, testing, draft):
    if mode not in ("open", "diamond", "emerald", "captains") or not message:
        return None
    try:
        synthetic = participants(blue, red, testing)
    except Issue:
        return None
    caps = []
    if mode == "captains":
        if not draft or len(draft.confirmed) != 2 or not all(draft.confirmed) or len(draft.captains) != 2:
            return None
        for cap, team in zip(draft.captains, (blue, red)):
            if not any(p["discord_id"] == cap for p in team):
                return None
            caps.append(None if cap in synthetic else cap)
    return dict(
        id=message,
        guild=gid,
        mode="captains" if caps else "balanced",
        captains=caps,
        test_mode=testing,
        synthetic=synthetic,
    )


def roster(q):
    meta = q.get("voice") or {}
    testing = q.get("test_mode", False)
    synthetic = participants(q["blue"], q["red"], testing)
    require(
        q["queue_type"] in ("open", "emerald", "diamond", "captains")
        and meta.get("test_mode", False) == testing
        and meta.get("synthetic", []) == synthetic,
        "Voice roster no longer matches the game. Check the test queue.",
    )
    return {side: sorted(p["discord_id"] for p in q[side] if not p.get("test_player")) for side in SIDES}


def initial(q, cfg):
    meta = dict(q["voice"])
    if q.get("game_number"):
        meta.setdefault("game_number", q["game_number"])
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
        label = (
            "Players in General or shared voice channels move automatically" if phase == "pending" else "Voice rooms close and players return to General"
        )
        return f"{label} <t:{game['deadline']}:R>"
    if phase == "active" and "moved_count" in game:
        count = game["moved_count"]
        label = f"Moved {count} to team calls" if count else "No players moved · Join your team call"
        if game.get("failed"):
            label += f" · {game['failed']} failed · Ask staff to retry"
        return label
    return {
        "cancelled": "Manual joining only",
        "creating": "Preparing channels",
        "active": "Team rooms open",
        "moving": "Moving players",
        "cleanup": "Cleanup pending",
        "completed": "Closed",
    }.get(phase, phase)


def announcement(game):
    if game["phase"] in ("completed", "cleanup", "creating"):
        return timing(game)
    return (
        ("Test game · " if game.get("test_mode") else "")
        + timing(game)
        + "\n"
        + " · ".join(f"<#{game['rooms'][s]}>" for s in SIDES if s in game["rooms"])
    )


async def publish(bot, game):
    channel = bot.get_channel(game["channel"])
    require(channel, "Restore the team announcement channel.")
    msg = await channel.fetch_message(game["message"])
    require(msg.author.id == bot.user.id, "Team message owner changed.")
    value = announcement(game)
    if msg.flags.components_v2:
        # Preserve original component IDs and callbacks. Do not register a deserialized view.
        view = discord.ui.LayoutView.from_message(msg)
        box = next(c for c in view.children if isinstance(c, discord.ui.Container))
        heading = "### " + FIELD + "\n"
        for item in list(box.children):
            if isinstance(item, discord.ui.TextDisplay) and item.content.startswith(heading):
                box.remove_item(item)
        box.add_item(discord.ui.TextDisplay(heading + value))
        require(
            view.total_children_count <= 40 and view.content_length() <= 4000,
            "Team message has no room for a countdown.",
        )
        view.stop()
        await msg.edit(view=view, allowed_mentions=discord.AllowedMentions.none())
    else:
        require(msg.embeds, "Restore the game announcement.")
        embed = msg.embeds[0].copy()
        for index, f in enumerate(embed.fields):
            if f.name == FIELD:
                embed.remove_field(index)
                break
        embed.add_field(name=FIELD, value=value, inline=False)
        await msg.edit(embed=embed, allowed_mentions=discord.AllowedMentions.none())


async def relocate(g, uid, source, dest, reason, guard=None, *, closing_spectator=False, live_source=False):
    if not live_source and uid not in source.voice_states:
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
        if not (p.view_channel and p.connect):
            if not closing_spectator:
                raise Issue("A destination is inaccessible to a member. Check Connect and View.")
            # Spectators may lack access to General. Never grant access or strand a closing room.
            await member.move_to(None, reason="PCL spectator cleanup outside General")
            return True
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
            failure("staff_log", exc)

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
        other_rooms = {
            uid
            for key, lobby in self.service.games.items()
            if key != game["id"]
            for uid in lobby["rooms"].values()
        }
        require(
            len(ids) == len(set(ids))
            and self.cfg["general"] not in ids
            and not other_rooms.intersection(ids)
            and self.cfg["general"] not in other_rooms,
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
        require(self.current(), "Game changed during creation. Waiting for reconciliation.")
        label = name(self.g, game, side)
        reason = "PCL voice " + uuid.uuid4().hex
        game["intent"][side] = reason
        await self.save()
        try:
            ch = await self.g.create_voice_channel(label, category=category, overwrites=rules, reason=reason)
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
            if cap is None:
                continue
            m = g.get_member(cap)
            if m:
                game["names"][SIDES[i]] = m.display_name
        # Withdraw old grants on both sides before granting the new side, even on retry.
        if game.get("previous"):
            for side, ch in list(self.rooms.items()):
                rules = ch.overwrites
                for uid in set(game["previous"][side]) - set(teams[side]):
                    member = g.get_member(uid) or discord.Object(uid)
                    rules[member] = discord.PermissionOverwrite(
                        view_channel=False, connect=False, speak=False, stream=False
                    )
                if signature(ch.overwrites) != signature(rules):
                    self.rooms[side] = await ch.edit(overwrites=rules, reason="PCL revoke former assignments")
        category = validate(self.service.bot, g, self.cfg, self.names, 2 - len(self.rooms), setup=False)
        if not self.rooms and game["phase"] == "creating":
            for uid in teams["blue"] + teams["red"]:
                member = g.get_member(uid) or await g.fetch_member(uid)
                require(not member.bot, "Bot accounts cannot be participants.")
        for side in SIDES:
            require(self.current(), "Roster changed. Waiting for reconciliation.")
            rules = policy(g, game, side, self.names)
            if side not in self.rooms:
                await self.create(side, category, rules)
            ch = self.rooms[side]
            updates = {}
            if signature(ch.overwrites) != signature(rules):
                updates["overwrites"] = rules
            if ch.category_id != category.id:
                updates["category"] = category
            if game["mode"] == "captains" or game.get("game_number"):
                label = name(g, game, side)
                if ch.name != label:
                    updates["name"] = label
            if updates:
                ch = self.rooms[side] = await ch.edit(reason="PCL roster permissions", **updates)
            check(g, ch, game, side, rules)
        # Channel overwrite changes alone do not evict already connected users.
        for side, other in (("blue", "red"), ("red", "blue")):
            source = self.rooms[side]
            for uid in list(source.voice_states):
                if uid in game.get("synthetic", ()):
                    continue
                m = g.get_member(uid) or await g.fetch_member(uid)
                if (m != g.me and not m.guild_permissions.administrator
                        and g.get_role(self.cfg["verified"]) not in m.roles):
                    await relocate(g, uid, source, None, "PCL verification required", self.current)
                elif uid in teams[other]:
                    if m.guild_permissions.administrator and not game.get("previous"):
                        continue
                    await relocate(g, uid, source, self.rooms[other], "PCL team swap", self.current)
                elif uid not in teams[side] and not source.permissions_for(m).connect:
                    await relocate(g, uid, source, None, "PCL access removed", self.current)
        game.pop("previous", None)
        if game["phase"] == "creating":
            await self.save(phase="pending", deadline=math.ceil(time.time()) + self.cfg["delay"])

    def current(self):
        return self.service.current(self.game)

    def eligible_source(self, ch):
        if (not isinstance(ch, discord.VoiceChannel) or ch == self.g.afk_channel
                or ch.id in self.service.managed or ch.id in self.game["rooms"].values()):
            return False
        if ch.id == self.cfg["general"]:
            return True
        verified = self.g.get_role(self.cfg["verified"])
        if not verified or self.game.get("test_mode"):
            return False
        access = ch.permissions_for(verified)
        return access.view_channel and access.connect

    async def move(self):
        game = self.game
        default = general(self.g, self.cfg)
        # Freeze each player's source for this event. JSON keys survive a worker restart.
        if game["phase"] != "moving":
            sources, failed = {}, 0
            for uid in game["blue"] + game["red"]:
                if not self.current():
                    return
                try:
                    member = self.g.get_member(uid) or await self.g.fetch_member(uid)
                    state = member.voice or await member.fetch_voice()
                    if self.eligible_source(state.channel):
                        sources[str(uid)] = state.channel.id
                except discord.NotFound:
                    continue
                except (discord.HTTPException, OSError) as exc:
                    failed += 1
                    log.warning("voice lookup failed type=%s", type(exc).__name__)
            await self.save(phase="moving", remaining=list(map(int, sources)), move_sources=sources,
                            deadline=None, failed=failed, moved_count=0)
        while game["remaining"]:
            if not self.current() or await self.db.recorded(game["message"]):
                return
            uid = game["remaining"].pop(0)
            await self.save()
            dest = next((self.rooms[s] for s in SIDES if uid in game[s]), None)
            # Older interrupted batches were General-only.
            source = self.g.get_channel(game.get("move_sources", {}).get(str(uid), default.id))
            if dest and self.eligible_source(source):
                try:
                    require_perms(source.permissions_for(self.g.me), ("view_channel", "move_members"), "Voice source")
                    if await relocate(self.g, uid, source, dest, "PCL team movement",
                                      self.current, live_source=True):
                        game["moved_count"] = game.get("moved_count", 0) + 1
                except (discord.HTTPException, Issue, OSError) as exc:
                    game["failed"] += 1
                    log.warning("voice movement skipped type=%s", type(exc).__name__)
        game.pop("move_sources", None)
        await self.save(phase="active", moved=int(time.time()))
        if game["failed"]:
            await self.notify(
                f"{game['failed']} voice checks or moves failed. Check permissions and use Move now in !vclobby."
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
                    if uid in game.get("synthetic", ()):
                        continue
                    try:
                        await relocate(
                            g, uid, ch, dest, "PCL recall",
                            closing_spectator=cleanup and uid not in game["blue"] and uid not in game["red"],
                        )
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
        if not ending and not q and action != "reset" and not await self.db.recorded(game["message"]):
            raise Issue("No authoritative queue snapshot. Verify the game before emergency cleanup.")
        if action == "reset":
            await self.save(phase="cleanup", deadline=None)
        elif not ending:
            if (q.get("voice") or {}).get("id") == game["id"] and q.get("teams_message"):
                game.update(message=q["teams_message"], channel=q["teams_channel"])
            marker = self.service.finished.get(game["id"])
            if game.get("test_mode") and not marker:
                marker = q.get("test_voice_recalls", {}).get(str(game["id"]))
            if marker or await self.db.recorded(game["message"]):
                await self.save(phase="recall", deadline=marker or now + self.cfg["recall"])
            elif (q.get("voice") or {}).get("id") != game["id"]:
                # A queue transition may have raced the asynchronous snapshot read.
                # A still-live match must never be torn down by a different signup.
                if self.service.live(game["id"]):
                    return
                await self.save(phase="cleanup", deadline=None)
            else:
                if not self.service.same_game(game):
                    return
                teams = roster(q)
                if not self.service.matches(game["id"], teams):
                    return
                if game["id"] in self.service.reposts:
                    game.pop("posted", None)
                    self.service.reposts.discard(game["id"])
                if action in ("cancel", "restart"):
                    require(game["phase"] != "creating", "Wait for both rooms or run repair first.")
                if action == "cancel":
                    await self.save(phase="cancelled", deadline=None)
                if action == "restart":
                    await self.save(
                        phase="pending", deadline=math.ceil(time.time()) + self.cfg["delay"], failed=0
                    )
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
        json.dumps(
            dict(
                operation="voice." + operation,
                time=int(time.time()),
                ref=ref,
                error=type(exc).__name__,
                code=getattr(exc, "code", None) or getattr(exc, "sqlstate", None),
            )
        )
    )
    return ref


class Service:
    def __init__(self, bot, app):
        self.bot, self.app = bot, app
        self.wake = asyncio.Event()
        self.task = None
        self.games = {}
        self.finished = {}
        self.sources = {}
        self.reposts = set()
        self.config = {}
        self.error = None
        self.ready = False
        self.loaded = False
        self.dirty = True

    @property
    def managed(self):
        return {uid for game in self.games.values() for uid in game["rooms"].values()}

    @property
    def multiple(self):
        # Include games still waiting for the worker to publish their first rooms.
        other = getattr(self.app, "other_game", None) or {}
        keys = set(self.games) | set(self.sources)
        for meta in (getattr(self.app, "voice_game", None), other.get("voice")):
            if meta and meta.get("id"):
                keys.add(meta["id"])
        return len(keys) > 1

    def changed(self, game):
        previous = self.games.get(game["id"], {})
        if game["phase"] == "completed":
            self.games.pop(game["id"], None)
            self.finished.pop(game["id"], None)
            self.reposts.discard(game["id"])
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

    def checkpoint(self, meta, locked, message):
        # Waitlist, ready check and unrelated queue writes do not refresh rooms.
        def key(voice, active, post, blue, red):
            if voice and post:
                return (
                    voice.get("id"), active, post,
                    frozenset(p.get("discord_id") for p in blue or ()),
                    frozenset(p.get("discord_id") for p in red or ()),
                )

        other = getattr(self.app, "other_game", None) or {}
        state = (
            key(meta, locked, message, self.app.last_blue_team, self.app.last_red_team),
            key(
                other.get("voice"), other.get("locked"), other.get("teams_message"),
                other.get("blue"), other.get("red"),
            ),
        )
        if state != getattr(self, "checkpoint_key", None):
            self.checkpoint_key = state
            if self.games or (self.config.get("enabled") and any(state)):
                self.request()

    def result(self, meta):
        game = self.games.get(meta["id"]) if meta else None
        self.request()
        if game and game["phase"] not in END:
            deadline = math.ceil(time.time()) + game["cfg"]["recall"]
            self.finished[meta["id"]] = deadline
            return deadline

    def swapped(self, meta):
        if not self.loaded or meta["id"] in self.games:
            self.reposts.add(meta["id"])
        self.request()

    def live(self, key):
        # The original announcement ID stays stable as the signup slot is reused.
        if key in self.sources:
            return self.sources[key]()
        a = self.app
        other = getattr(a, "other_game", None) or {}
        if (other.get("voice") or {}).get("id") == key:
            return other
        if (a.voice_game or {}).get("id") != key:
            return None
        return dict(
            voice=a.voice_game,
            teams_message=getattr(a, "last_teams_message_id", key),
            locked=a.queue_locked,
            test_mode=a.queue_test_mode,
            queue_type=a.active_queue_type,
            blue=a.last_blue_team,
            red=a.last_red_team,
        )

    def matches(self, key, teams):
        current = self.live(key)
        return bool(current and roster(current) == {side: teams[side] for side in SIDES})

    def current(self, game):
        return self.same_game(game) and self.matches(game["id"], game)

    def same_game(self, game):
        current = self.live(game["id"])
        return bool(
            current
            and self.bot.is_ready()
            and current["locked"]
            and current.get("teams_message") == game["message"]
            and current.get("test_mode", False) == game.get("test_mode", False)
            and (current.get("voice") or {}).get("synthetic", []) == game.get("synthetic", [])
            and current["queue_type"] != "mayram"
            and game["id"] not in self.finished
            and (current.get("voice") or {}).get("id") == game["id"]
        )

    def snapshots(self, primary):
        snapshots = {key: source() for key, source in self.sources.items()}
        for q in (primary.get("other_game"), primary):
            if q and (q.get("voice") or {}).get("id"):
                snapshots[q["voice"]["id"]] = q
        return snapshots

    async def tick(self, g, force=False):
        async with store.session(g.id) as db:
            cfg = self.config = await db.config()
            games = await db.games()
            primary = await db.queue() if cfg.get("enabled") or games else {}
            snapshots = self.snapshots(primary)
            self.games = {v["id"]: dict(v) for v in games}
            self.loaded = True
            self.error = None
            for key, q in snapshots.items():
                meta = q.get("voice") if q else None
                if (
                    meta
                    and meta["id"] == key
                    and meta.get("guild") == g.id
                    and cfg.get("enabled")
                    and cfg.get(meta.get("mode"))
                    and q.get("locked")
                    and q.get("teams_message")
                    and key > cfg.get("since", 0)
                    and key not in self.games
                    and not await db.recorded(q["teams_message"])
                ):
                    # A malformed signup must not stall movement or cleanup of another game.
                    try:
                        new = initial(q, cfg)
                        active = self.current(new)
                    except (Issue, KeyError, ValueError, TypeError):
                        self.error = f"Check the voice roster for game {key}."
                        continue
                    if active and await db.insert(new):
                        games.append(new)
                        self.changed(new)
            for game in games:
                q = snapshots.get(game["id"], primary) or {}
                now = time.time()
                due = game.get("deadline") and now >= game["deadline"]
                end = game["phase"] not in END and (
                    game["id"] in self.finished or (q.get("voice") or {}).get("id") != game["id"]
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
                await Lobby(self, db, g, game).run(q)

    async def worker(self):
        failures = 0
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
                    failures = 0
            except store.Busy:
                self.dirty = True
            except Exception as exc:
                self.error = failure("worker", exc)
                failures = min(6, failures + 1)
                self.dirty = True
            delay = 2**failures if failures else (2 if self.dirty else 30)
            if not failures:
                for game in self.games.values():
                    due = game.get("retry") or game.get("deadline") or (game.get("last", 0) + 60)
                    delay = min(delay, max(1, due - time.time()))
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=delay)
            except TimeoutError:
                pass

    async def act(self, g, uid, interaction, action, target, revision, authorize):
        async with store.session(g.id) as db:
            games = await db.games()
            self.games = {r["id"]: dict(r) for r in games}
            game = next((r for r in games if r["id"] == target), None)
            require(game and game["revision"] == revision, "Lobby changed. Refresh before acting.")
            require(
                action in ("reset", "repair", "settings") or game["phase"] not in END, "Game already ended."
            )
            primary = await db.queue()
            q = self.snapshots(primary).get(target, primary) or {}
            if action not in ("reset", "repair", "settings"):
                require(
                    self.current(game)
                    and (q.get("voice") or {}).get("id") == target
                    and not await db.recorded(game["message"]),
                    "Match no longer active.",
                )
            if action == "settings":
                cfg = await db.config()
                require(
                    cfg == self.config and cfg.get("enabled"), "Configuration changed. Reopen management."
                )
                validate(self.bot, g, cfg, self.app.STAFF_ROLE_NAMES, needed=0)
                require(cfg["general"] not in self.managed, "Choose permanent General.")
            await authorize()
            await db.reserve(interaction, uid, target, action)
            if action == "settings":
                game["cfg"] = cfg
                await db.save(game)
            lobby = Lobby(self, db, g, game)
            error = await lobby.run(q, action)
            await lobby.notify(f"Staff {uid} · {action} · {error or timing(game)}")
            return error or timing(game)

    def summary(self):
        games = list(self.games.values())
        failures = sum(bool(r.get("error") or r.get("failed") or r.get("notice")) for r in games)
        return (
            f"🔊 {len(games)} {'lobby' if len(games) == 1 else 'lobbies'} · {timing(games[0])}"
            if games
            else "",
            failures + int(bool(self.error)),
        )
