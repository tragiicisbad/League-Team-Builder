"""Discord effects for a single guild's opted-in, currently live members."""

import asyncio
import logging

from pcl_roles import VERIFIED_ROLE_NAME


LIVE_ROLE = "🔴 LIVE ON TWITCH"
WARNING = (
    "🔴 **PCL Live** • A member here is streaming on Twitch. "
    "Your voice may be broadcast. Please avoid sharing private information."
)
REASON = "PCL Live streaming awareness"
log = logging.getLogger(__name__)


class LiveDiscord:
    """Register once, then sync complete snapshots, including the empty snapshot.

    discord.py exposes voice status writes but no status getter. Only manage
    temporary PCL rooms and additional rooms explicitly reserved for this use.
    """

    def __init__(self, bot, guild_id, role_id=None, *, voice_channel_ids=(), voice_notices=False):
        self.bot = bot
        self.guild_id = int(guild_id)
        self.role_id = int(role_id) if role_id else None
        self.rooms = {int(cid) for cid in voice_channel_ids}
        self.voice_notices = voice_notices
        self.lock = asyncio.Lock()
        self.live = set()
        self.statuses = {}
        self.notices = {}
        bot.add_listener(self._move, "on_voice_state_update")

    def close(self):
        """Detach the listener. Sync an empty snapshot first to disable promotion."""
        self.bot.remove_listener(self._move, "on_voice_state_update")
        self.live.clear()

    async def sync(self, live_member_ids):
        async with self.lock:
            guild = self.bot.get_guild(self.guild_id)
            self.live = {int(uid) for uid in live_member_ids}
            if guild is None or guild.unavailable:
                return
            await self._voice(guild)
            if self.role_id:
                await self._roles(guild)

    def _eligible(self, member):
        return (member is not None and member.id in self.live and not member.bot
                and any(role.name == VERIFIED_ROLE_NAME for role in member.roles))

    async def _roles(self, guild):
        role = guild.get_role(self.role_id)
        # A cosmetic role must never grant access, including via channel overrides.
        if (role is None or role.name != LIVE_ROLE or role.permissions.value
                or not role.is_assignable()
                or any(ch.overwrites_for(role).pair()[0].value for ch in guild.channels)):
            log.warning("PCL Live role unavailable, unassignable or unsafe")
            return
        current = {member.id for member in role.members}
        for uid in current | self.live:
            member = guild.get_member(uid)
            if member is None:
                continue
            wanted = self._eligible(member)
            if wanted == (uid in current):
                continue
            try:
                change = member.add_roles if wanted else member.remove_roles
                await change(role, reason=REASON)
            except Exception as exc:
                log.warning("PCL Live role update failed (%s)", type(exc).__name__)

    async def _move(self, member, before, after):
        if (member.guild.id != self.guild_id or member.id not in self.live
                or before.channel == after.channel):
            return
        async with self.lock:
            await self._voice(member.guild)

    async def _voice(self, guild):
        managed = getattr(getattr(self.bot, "voice_service", None), "managed", set())
        allowed = self.rooms | set(managed)
        channels = {ch.id: ch for ch in guild.voice_channels if ch.id in allowed}
        for cid in (self.statuses.keys() | self.notices.keys()) - channels.keys():
            self.statuses.pop(cid, None)
            self.notices.pop(cid, None)
        for cid, channel in channels.items():
            count = sum(self._eligible(guild.get_member(uid))
                        for uid in self.live.intersection(channel.voice_states))
            status = None
            if count:
                label = "streamer" if count == 1 else "streamers"
                status = f"🔴 LIVE • {count} {label} • Voice may be broadcast"
            # Write once even when empty to clear stale indicators on restart.
            if cid not in self.statuses or self.statuses[cid] != status:
                try:
                    await channel.edit(status=status, reason=REASON)
                    self.statuses[cid] = status
                except Exception as exc:
                    log.warning("PCL Live voice status failed (%s)", type(exc).__name__)
            if self.voice_notices:
                try:
                    await self._notice(channel, bool(count))
                except Exception as exc:
                    log.warning("PCL Live voice notice failed (%s)", type(exc).__name__)

    async def _notice(self, channel, active):
        cid = channel.id
        if cid not in self.notices:
            # Recover only our exact warning after a restart. Never delete user text.
            self.notices[cid] = [m async for m in channel.history(limit=100)
                                 if m.author.id == self.bot.user.id and m.content == WARNING]
        messages = self.notices[cid]
        while len(messages) > int(active):
            try:
                await messages[-1].delete()
            except Exception as exc:
                if getattr(exc, "status", None) != 404:
                    raise
            messages.pop()
        if active and not messages:
            from discord import AllowedMentions

            messages.append(await channel.send(WARNING, allowed_mentions=AllowedMentions.none()))
