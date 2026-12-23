"""Voluntary hosting, keyed by the original teams message across card refreshes."""
import asyncio
import logging
import re

import result_votes
from opgg_profiles import parse_profile


def riot_id(uid):
    from profile_accounts import approved_profile_url
    import riot_integration

    url = approved_profile_url(uid)
    profile = parse_profile(url) if url else None
    if profile and profile.region == "na" and profile.name:
        name, tag = profile.name, profile.tag
    else:
        account = riot_integration.account(uid) or {}
        name, tag = account.get("game_name"), account.get("tag_line")
    if (name and tag and re.fullmatch(r"[\w -]{1,32}", name)
            and name.strip() and tag.isalnum() and 3 <= len(tag) <= 5):
        return f"{name}#{tag}"


def snapshot(ns):
    active = {}
    for game, _ in result_votes.slots(ns):
        key = str(game.get("teams_message"))
        host = ns.get("lobby_hosts", {}).get(key)
        if host and host["uid"] in result_votes.roster(game):
            active[key] = host
    return active


def summary(ns, other):
    game = other if other is not None else result_votes.slots(ns)[0][0]
    if not result_votes.roster(game):
        return ""
    host = snapshot(ns).get(str(game["teams_message"]))
    if host:
        return f"**Lobby host** <@{host['uid']}> • Add `{host['riot']}` for an invite."
    return "Select **Host Lobby** to create the lobby yourself and share your Riot ID here."


async def claim(ns, interaction):
    uid = interaction.user.id
    guild, channel = interaction.guild, interaction.channel
    mid = interaction.message.id

    def current():
        if not result_votes.guild_allowed(ns, guild, channel) or interaction.user.bot:
            return None
        pair = result_votes.selected(ns, mid, channel.id)
        if pair and uid in result_votes.roster(pair[0]):
            return pair

    await interaction.response.defer(ephemeral=True, thinking=True)
    reply = interaction.followup.send
    try:
        async with ns["result_lock"]:
            pair = current()
            if not pair:
                return await reply("Only players in this active match can host.", ephemeral=True)
            game, other = pair
            key = str(game["teams_message"])
            host = snapshot(ns).get(key)
            if host and host["uid"] != uid:
                return await reply("This match already has a lobby host.", ephemeral=True)
            if not host:
                identity = await asyncio.to_thread(riot_id, uid)
                if not identity:
                    return await reply("You need an approved NA OP.GG or linked Riot ID to host.", ephemeral=True)
                pair = current()
                if not pair or str(pair[0]["teams_message"]) != key or ns["team_generation_lock"].locked():
                    return await reply("The match changed. Check the current card.", ephemeral=True)
                other = pair[1]
                old = ns.get("lobby_hosts", {})
                ns["lobby_hosts"] = {**snapshot(ns), key: {"uid": uid, "riot": identity}}
                try:
                    ns["save_queue_snapshot"]()
                except Exception:
                    ns["lobby_hosts"] = old
                    raise
            published = await ns["sync_history"](guild, other=other)
            message = ("You're hosting! Create the custom lobby and invite the players."
                       if published else "Host saved. The match card is waiting to refresh.")
    except Exception:
        logging.exception("Could not finish lobby host request for card %s", mid)
        message = "Couldn't finish the request. Check the match card and try again."
    await reply(message, ephemeral=True)
