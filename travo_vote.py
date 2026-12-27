"""PCL-019. One persistent voting panel per fixed participant."""
import asyncio
import logging
import time
from datetime import UTC, datetime

import discord

from pcl_roles import VERIFIED_ROLE_NAME
import travo_store as store

log = logging.getLogger(__name__)
VOTE, MUTE, PASS_WAIT, FAIL_WAIT = 60, 180, 900, 300
QUORUM = 5


def channel(member):
    return member.voice.channel if member and member.voice else None


def eligible(member, room, target):
    return bool(member and not member.bot and not target(member.id)
                and channel(member) and channel(member).id == room
                and any(r.name == VERIFIED_ROLE_NAME for r in member.roles))


def allowed(guild, member):
    room = channel(member)
    return bool(room and not member.bot and not member.voice.mute
                and guild.me.guild_permissions.view_audit_log
                and room.permissions_for(guild.me).mute_members)


def tally(guild, state):
    votes = [yes for uid, yes in state["votes"].items()
             if eligible(guild.get_member(int(uid)), state["room"], lambda uid: uid == state["target"])]
    return sum(votes), len(votes) - sum(votes)


def reason(state):
    return f"PCL-019 community vote {state['post']}"


async def ownership(guild, state):
    """Return None for missing evidence and False for a later moderator action."""
    since = datetime.fromtimestamp(state["started"] - 5, UTC)
    async for entry in guild.audit_logs(limit=100, action=discord.AuditLogAction.member_update,
                                        after=since, oldest_first=False):
        if getattr(entry.target, "id", None) != state["target"]:
            continue
        if hasattr(entry.after, "mute"):
            actor = getattr(entry, "user_id", None) or getattr(entry.user, "id", None)
            return (entry.after.mute is True and actor == guild.me.id
                    and entry.reason == reason(state))
    return None


class Controls(discord.ui.View):
    def __init__(self, service, voting=True):
        super().__init__(timeout=None)
        for action, label, style in (
            ("yes", "Yes", discord.ButtonStyle.success),
            ("no", "No", discord.ButtonStyle.secondary),
            ("stop", "Stop", discord.ButtonStyle.danger),
        ):
            if not voting and action != "stop":
                continue
            item = discord.ui.Button(label=label, style=style, custom_id=f"pcl:{service.name.lower()}:{action}")

            async def respond(i, choice=action):
                await i.response.defer(ephemeral=True, thinking=True)
                try:
                    reply = await service.act(i.guild, i.user, i.message.id, choice)
                except Exception:
                    log.exception("Voice vote interaction failed")
                    reply = "Could not confirm the change. Check the vote panel."
                await i.followup.send(reply, ephemeral=True)

            item.callback = respond
            self.add_item(item)


class Service:
    def __init__(self, bot, app, name="Travo"):
        self.name = name
        self.target = {"Travo": store.target, "Nato": store.nato_target}[name]
        self.bot, self.app = bot, app
        self.lock = asyncio.Lock()
        self.wake = asyncio.Event()
        self.task = None

    def start(self):
        if self.task is None or self.task.done():
            self.bot.add_view(Controls(self))
            self.task = asyncio.create_task(self.worker())
        self.wake.set()

    async def save(self, guild, state):
        await asyncio.to_thread(store.save, guild.id, state, self.name)
        self.wake.set()

    async def draw(self, guild, state, text, view=None):
        try:
            ch = self.bot.get_partial_messageable(state["channel"], guild_id=guild.id)
            await ch.get_partial_message(state["post"]).edit(
                content=text, view=view, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as exc:
            log.warning("Could not update voice vote panel (%s)", type(exc).__name__)

    async def close(self, guild, state, text):
        cooldown = state.get("cooldown", time.time() + FAIL_WAIT)
        await self.save(guild, {"cooldown": cooldown})
        await self.draw(guild, state, text)
        return text

    async def begin(self, ctx):
        guild = ctx.guild
        if not guild or guild.id != self.app.match_guild_id():
            return "Use this command in PCL."
        async with self.lock:
            state = await asyncio.to_thread(store.load, guild.id, self.name)
            if state.get("phase"):
                return "A vote or mute is already active."
            if state.get("cooldown", 0) > time.time():
                return f"The next vote is available <t:{int(state['cooldown'])}:R>."
            room = channel(ctx.author)
            if not room or not eligible(ctx.author, room.id, self.target):
                return f"Join {self.name} in voice as a Verified member."
            member = next((m for m in room.members if self.target(m.id)), None)
            if not member or not channel(member) or channel(member).id != room.id:
                return f"You must be in the same voice channel as {self.name}."
            if not allowed(guild, member):
                return f"{self.name} is already muted or the bot lacks Mute Members or View Audit Log."
            state = dict(phase="vote", channel=ctx.channel.id, target=member.id, room=room.id,
                         votes={}, until=time.time() + VOTE)
            msg = await ctx.send(self.question(guild, state), view=Controls(self))
            state["post"] = msg.id
            try:
                await self.save(guild, state)
            except Exception:
                await self.draw(guild, state, "Vote unavailable. No mute applied.")
                raise

    def question(self, guild, state):
        yes, no = tally(guild, state)
        return (f"🔇 **Mute {self.name} in voice for 3 minutes?**\n"
                f"**{yes}/{QUORUM} Yes** · {no} No · Ends <t:{int(state['until'])}:R>\n"
                "Verified members in the same voice channel can vote. Only staff other than the target can stop it.")

    async def act(self, guild, actor, post, choice):
        if not guild or guild.id != self.app.match_guild_id() or actor.bot:
            return "Unavailable here."
        async with self.lock:
            state = await asyncio.to_thread(store.load, guild.id, self.name)
            if not state.get("phase") or (post is not None and state["post"] != post):
                return "This vote has ended."
            if not self.target(state["target"]):
                return "Target mismatch. Contact staff."
            member = guild.get_member(state["target"])
            if choice == "stop":
                if actor.id == state["target"] or not self.app.is_admin_member(actor):
                    return "Only staff other than the target can stop this."
                if state["phase"] == "vote":
                    return await self.close(guild, state, "Vote canceled.")
                state["until"] = 0
                await self.save(guild, state)
                return "Early release requested. Only the bot’s own mute can be removed."
            if state["phase"] != "vote" or time.time() >= state["until"]:
                return "Voting has closed."
            if choice not in ("yes", "no") or not eligible(guild.get_member(actor.id), state["room"], self.target):
                return "Only Verified members in the original voice channel can vote."
            if not allowed(guild, member) or channel(member).id != state["room"]:
                return await self.close(guild, state, "Voting conditions changed. No mute applied.")
            key = str(actor.id)
            if key in state["votes"]:
                return "You already voted."
            state["votes"][key] = choice == "yes"
            if tally(guild, state)[0] >= QUORUM:
                return await self.apply(guild, state, member)
            await self.save(guild, state)
            await self.draw(guild, state, self.question(guild, state), Controls(self))
            return "Vote recorded."

    async def apply(self, guild, state, member):
        season = await asyncio.to_thread(store.current)
        # Save the intent before sending. Recovery never repeats a mute request.
        pending = dict(state, phase="applying", started=time.time(), season=season)
        pending["until"] = pending["started"] + MUTE
        pending.pop("votes")
        await self.save(guild, pending)
        if (time.time() >= state["until"] or not allowed(guild, member)
                or channel(member).id != state["room"] or tally(guild, state)[0] < QUORUM):
            return await self.close(guild, state, "Voting conditions changed. No mute applied.")
        try:
            await member.edit(mute=True, reason=reason(pending))
        except discord.HTTPException as exc:
            if 400 <= exc.status < 500:
                return await self.close(guild, state, "Discord rejected the mute. No mute counted.")
            return "Checking Discord for confirmation."
        return await self.confirm(guild, pending)

    async def confirm(self, guild, state):
        state.update(phase="muted", cooldown=state["started"] + PASS_WAIT)
        await self.save(guild, state)
        text = f"🔇 **5 Yes · {self.name} muted** until <t:{int(state['until'])}:T>. Only staff other than the target can stop it."
        await self.draw(guild, state, text, Controls(self, voting=False))
        return text

    async def tick(self, guild):
        state = await asyncio.to_thread(store.load, guild.id, self.name)
        if not state.get("phase") or not self.target(state["target"]):
            return None
        member = guild.get_member(state["target"])
        left = state["until"] - time.time()
        if state["phase"] == "vote":
            if left <= 0 or not allowed(guild, member) or channel(member).id != state["room"]:
                await self.close(guild, state, "Vote ended without a mute.")
                return None
            return left
        if state["phase"] == "applying":
            owned = await ownership(guild, state)
            if owned:
                await self.confirm(guild, state)
            elif owned is False and time.time() >= state["started"] + 30:
                await self.close(guild, state, "Another moderation action took over. No changes made.")
                return None
            elif time.time() < state["started"] + 30 or (channel(member) and member.voice.mute):
                return 10
            else:
                await self.close(guild, state, "Mute could not be confirmed.")
                return None
        if left > 0:
            return left
        if not channel(member):
            # Discord may retain a server mute while disconnected. Retry on reconnect.
            return 60
        if not member.voice.mute:
            await self.close(guild, state, f"{self.name} is no longer server muted.")
            return None
        owned = await ownership(guild, state)
        if owned is None:
            await self.draw(guild, state, "Mute ownership unconfirmed. Staff should check. Retrying.")
            return 60
        if not owned:
            await self.close(guild, state, "A separate moderation action took over. Mute left unchanged.")
            return None
        if channel(member) and member.voice.mute:
            await member.edit(mute=False, reason="End " + reason(state))
        await self.close(guild, state, f"🔊 {self.name}’s community mute has ended.")
        return None

    async def worker(self):
        while not self.bot.is_closed():
            try:
                await self.bot.wait_until_ready()
                async with self.lock:
                    self.wake.clear()
                    guild = self.bot.get_guild(self.app.match_guild_id())
                    delay = await self.tick(guild) if guild else 30
                await asyncio.wait_for(self.wake.wait(), timeout=delay)
            except TimeoutError:
                continue
            except Exception:
                log.exception("Voice vote recovery will retry")
                await asyncio.sleep(10)


def register(bot, app):
    service = Service(bot, app)
    bot.travo_vote = service

    nato = Service(bot, app, "Nato")

    @bot.listen("on_ready")
    async def start_nato():
        nato.start()

    @bot.listen("on_voice_state_update")
    async def voice_vote_changed(member, before, after):
        if member.guild.id == app.match_guild_id():
            for vote in (service, nato):
                if vote.target(member.id):
                    vote.wake.set()

    async def dispatch(ctx, action, vote):
        if action.strip().lower() == "stop":
            reply = await vote.act(ctx.guild, ctx.author, None, "stop")
        elif action:
            reply = f"Use !mute{vote.name.lower()} with no target."
        else:
            reply = await vote.begin(ctx)
        if reply:
            await ctx.send(reply, delete_after=12)

    @bot.command()
    async def mutetravo(ctx, *, action=""):
        await dispatch(ctx, action, service)

    @bot.command()
    async def mutenato(ctx, *, action=""):
        await dispatch(ctx, action, nato)
