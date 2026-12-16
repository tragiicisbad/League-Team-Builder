"""Persistent Discord season accolade board."""
import asyncio
import pcl_ui
import logging
import discord

from database import connect, membership_guild_id
from seasonal_title_discord import board_embed, boards
import seasonal_title_storage as storage


def build_standings_embed(rows=None, minimum_games=None):
    """Compatibility for the staff panel. Raw counters can't verify results or streaks."""
    with connect() as db:
        live = storage.catalog(db)[-1]
    from seasonal_titles import VERSION
    if not live["awards"] or live.get("version") != VERSION:
        return discord.Embed(title="Seasonal Titles", description="Refresh standings to initialize.")
    return board_embed(live)


def message_id(channel):
    with connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS season_standings_posts (channel_id BIGINT PRIMARY KEY, message_id BIGINT NOT NULL)")
        row = conn.execute("SELECT message_id FROM season_standings_posts WHERE channel_id=%s", (channel,)).fetchone()
        return row[0] if row else None


def remember(channel, message):
    with connect() as conn:
        conn.execute("""INSERT INTO season_standings_posts VALUES (%s,%s)
            ON CONFLICT (channel_id) DO UPDATE SET message_id=EXCLUDED.message_id""", (channel, message))


class SeasonStandings:
    def __init__(self, bot, minimum_games=5):
        self.bot = bot
        self.minimum_games = minimum_games
        self.task = None
        self.lock = asyncio.Lock()

    def start(self):
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self.run())

    async def run(self):
        while not self.bot.is_closed():
            try:
                if self.bot.is_ready():
                    await self.update()
            except Exception as exc:
                logging.warning("Season standings update failed (%s)", type(exc).__name__)
            await asyncio.sleep(60)

    async def update(self):
        async with self.lock:
            guild = self.bot.get_guild(membership_guild_id() or 1515283503657259108)
            if guild is None:
                return
            try:
                embed = board_embed((await boards(guild, refresh=True))[0])
            except storage.Changed:
                logging.warning("Waiting for PCL membership before publishing standings")
                return False
            import interactive_board
            from seasonal_title_discord import members
            try:
                scope = guild.id, guild.id, members(guild)
                rows = await asyncio.to_thread(interactive_board.captain_rows, scope,
                                               interactive_board.Filters(board="Captains", minimum=1))
                if rows:
                    leaders = "\n".join(
                        f"{n}. <@{r.uid}> · **{r.rating:,}** · {r.wins}W {r.losses}L"
                        for n, r in enumerate(rows[:3], 1))
                    embed.add_field(name="Captain MMR · Season leaders", value=leaders, inline=False)
            except storage.Changed:
                logging.warning("Skipping captain leaders until membership is ready")
            except Exception:
                logging.warning("Captain standings unavailable")
            channel = discord.utils.get(guild.text_channels, name='standings')
            if channel is None:
                if not guild.me.guild_permissions.manage_channels:
                    return
                channel = await guild.create_text_channel('standings', reason='PCL season accolades')
            previous = await asyncio.to_thread(message_id, channel.id)
            if previous:
                try:
                    message = await channel.fetch_message(previous)
                    if message.author.id != self.bot.user.id:
                        return False
                    payload = pcl_ui.card(embed, edit=True)
                    if not pcl_ui.current(message, payload["view"]):
                        await message.edit(**payload)
                    return True
                except discord.NotFound as exc:
                    if exc.code != 10008:
                        raise
            message = await channel.send(**pcl_ui.card(embed))
            await asyncio.to_thread(remember, channel.id, message.id)
            return True
