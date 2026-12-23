"""Bot-owned rank emojis for PCL rating displays."""
import asyncio
import logging
from pathlib import Path

ASSETS = Path(__file__).with_name("assets")
TIERS = ("Emerald", "Platinum")
log = logging.getLogger(__name__)


async def sync(bot, guild_id, rank_emojis):
    guild = bot.get_guild(guild_id)
    if guild is None:
        return
    try:
        existing = {e.name: e for e in await bot.fetch_application_emojis()}
    except Exception as exc:
        # A failed lookup must never trigger duplicate uploads.
        log.warning("Rank emoji lookup failed (%s)", type(exc).__name__)
        existing = None

    for tier in TIERS:
        try:
            image = (ASSETS / f"rank_{tier.lower()}.png").read_bytes()
        except OSError:
            log.warning("Missing %s rank artwork", tier)
            continue
        if existing is not None:
            name = f"pcl_rank_{tier.lower()}_v1"
            try:
                emoji = existing.get(name) or await bot.create_application_emoji(name=name, image=image)
                rank_emojis[tier] = str(emoji)
            except Exception as exc:
                log.warning("%s emoji unavailable (%s)", tier, type(exc).__name__)


def start(bot, guild_id, rank_emojis):
    # Called once with persistent views. Keep Discord I/O off the ready path.
    bot.rank_icon_task = asyncio.create_task(sync(bot, guild_id, rank_emojis))
