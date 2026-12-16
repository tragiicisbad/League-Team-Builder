"""One staff result surface per active queue generation."""

import asyncio
import logging

import discord

import match_history_ui
import pcl_ui


def history(guild):
    channels = (
        [c for c in guild.text_channels if c.name == "match-history"] if guild else []
    )
    if len(channels) == 1:
        return channels[0]


def allowed(guild, channel):
    target = history(guild)
    if (
        not target
        or not channel
        or target.id != channel.id
        or channel.guild.id != guild.id
    ):
        return False
    perms = target.permissions_for(guild.me)
    return perms.view_channel and perms.send_messages and perms.read_message_history


def guidance(guild):
    target = history(guild)
    where = target.mention if target else "#match-history"
    return (
        f"Record results only in {where}. If the post is missing, check View Channel, "
        "Read Message History and Send Messages, then use Staff Dashboard → Matches → Repair result post."
    )


async def private(ctx, notice=None):
    notice = notice or guidance(ctx.guild)
    interaction = getattr(ctx, "interaction", None)
    if interaction:
        await interaction.followup.send(notice, ephemeral=True)
    elif getattr(ctx, "author", None):
        try:
            await ctx.author.send(notice, allowed_mentions=pcl_ui.NONE)
        except discord.HTTPException:
            logging.warning("Result guidance DM unavailable")


async def owned(channel, message_id):
    if message_id:
        try:
            message = await channel.fetch_message(message_id)
        except discord.NotFound as exc:
            if exc.code != 10008:
                raise
        else:
            if message.author.id != channel.guild.me.id:
                raise ValueError("Result message ownership changed")
            return message


# A repair and a reconnect can both arrive without the saved history ID.
# Serialize discovery and publication together, not just the final edit.
_publication = asyncio.Lock()


async def render(channel, match, mid, embed, controller=None, *, reopen=False, series=None):
    async with _publication:
        return await _render(channel, match, mid, embed, controller, reopen, series)


async def _render(channel, match, mid, embed, controller, reopen, series):
    """Adopt a lost send by identity, and always finalize the same post in place."""
    marker = f"PCL result {match}"
    message = await owned(channel, mid)
    if message is None:
        async for post in channel.history(
            limit=None, after=discord.utils.snowflake_time(match)
        ):
            if post.author.id == channel.guild.me.id and pcl_ui.marked(post, marker):
                message = post
                break
    if message:
        if not pcl_ui.marked(message, marker):
            raise ValueError("Saved result post belongs to a different match")
        if match_history_ui.completed(message, marker) and not reopen and not series:
            if controller:
                raise ValueError("Result already recorded")
            return message
    payload = match_history_ui.payload(embed, controller, marker=marker, edit=bool(message), series=series)
    if message:
        if series and pcl_ui.current(message,payload["view"]):
            return message
        await message.edit(**payload)
        return message
    return await channel.send(nonce=f'pcl:{match}', **payload)
