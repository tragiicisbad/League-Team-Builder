"""Application emoji and guild role artwork. Never change membership or ratings."""
import asyncio
import logging
from io import BytesIO
from pathlib import Path

ASSETS = Path(__file__).with_name("assets")
TIERS = ("Emerald", "Platinum")
log = logging.getLogger(__name__)


def same_icon(current, expected):
    if current == expected:
        return True
    # Discord can re-encode or resize a PNG. Ignore color in transparent pixels.
    from PIL import Image, ImageChops, ImageStat

    def sample(data):
        with Image.open(BytesIO(data)) as image:
            icon = image.convert("RGBA").resize((32, 32))
            return Image.alpha_composite(Image.new("RGBA", icon.size, "#303138"), icon).convert("RGB")

    diff = ImageChops.difference(sample(current), sample(expected))
    return max(ImageStat.Stat(diff).mean) < 3


async def sync_role(guild, tier, image):
    if "ROLE_ICONS" not in guild.features:
        return
    matches = [role for role in guild.roles if role.name == tier]
    if len(matches) != 1 or not matches[0].is_assignable() or not guild.me.guild_permissions.manage_roles:
        log.warning("Cannot safely edit %s rank icon", tier)
        return
    role = matches[0]
    if role.icon and same_icon(await role.icon.read(), image):
        return
    await role.edit(display_icon=image, reason=f"PCL {tier} rank artwork")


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
        try:
            await sync_role(guild, tier, image)
        except Exception as exc:
            log.warning("%s role artwork unavailable (%s)", tier, type(exc).__name__)


def start(bot, guild_id, rank_emojis):
    # Called once with persistent views. Keep Discord I/O off the ready path.
    bot.rank_icon_task = asyncio.create_task(sync(bot, guild_id, rank_emojis))
