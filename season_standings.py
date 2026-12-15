"""Persistent Discord season accolade board."""
import asyncio
from fractions import Fraction

import discord

from database import DISCORD_LEADERBOARD_PLAYER, connect, membership_guild_id


def season_leaders(rows, minimum_games=5):
    players = [dict(id=str(row[0]), rating=row[1] or 0, wins=row[2] or 0,
                    losses=row[3] or 0, gained=row[4] or 0) for row in rows]
    active = [p for p in players if p['wins'] + p['losses'] > 0]
    categories = [
        ('🏆 Highest Win Rate', [p for p in active if p['wins'] + p['losses'] >= minimum_games],
         lambda p: Fraction(p['wins'], p['wins'] + p['losses']),
         lambda p: f"{100 * p['wins'] / (p['wins'] + p['losses']):.1f}% ({p['wins']}W / {p['losses']}L)"),
        ('🎮 Most Games Played', active, lambda p:p['wins'] + p['losses'],
         lambda p:f"{p['wins'] + p['losses']} games"),
        ('🥇 Most Wins', [p for p in active if p['wins'] > 0], lambda p:p['wins'],
         lambda p:f"{p['wins']} wins"),
        ('💎 Highest PCL Rating', active, lambda p:p['rating'], lambda p:f"{p['rating']} MMR"),
        ('📈 Most Rating Gained', [p for p in active if p['gained'] > 0],
         lambda p:p['gained'], lambda p:f"+{p['gained']} MMR this season"),
    ]
    result = []
    for title, eligible, score, display in categories:
        best = max(map(score, eligible)) if eligible else None
        leaders = sorted([p for p in eligible if score(p) == best], key=lambda p:int(p['id']))
        result.append((title, leaders, display(leaders[0]) if leaders else None))
    return result


def build_standings_embed(rows, minimum_games=5):
    embed = discord.Embed(title='🏅 Season Accolades', color=0xFACC15,
                          description=f"Current-season leaders. Win rate requires **{minimum_games} games**. All tied leaders share the accolade.")
    for title, leaders, score in season_leaders(rows, minimum_games):
        if leaders:
            names = ' • '.join(f"<@{p['id']}>" for p in leaders[:12])
            if len(leaders) > 12:
                names += f" • +{len(leaders) - 12} more tied"
            value = f"**{score}**\n{names}"
        else:
            value = 'No eligible players yet.'
        embed.add_field(name=title, value=value, inline=False)
    embed.set_footer(text='Updates every minute • Ranked PCL games only • Season rollover resets records')
    return embed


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
                print(f'Season standings update failed: {exc}')
            await asyncio.sleep(60)

    async def update(self):
        async with self.lock:
            guild = self.bot.get_guild(membership_guild_id() or 1515283503657259108)
            if guild is None:
                return
            channel = discord.utils.get(guild.text_channels, name='standings')
            if channel is None:
                if not guild.me.guild_permissions.manage_channels:
                    return
                channel = await guild.create_text_channel('standings', reason='PCL season accolades')
            with connect() as conn:
                conn.execute('CREATE TABLE IF NOT EXISTS season_standings_posts (channel_id BIGINT PRIMARY KEY, message_id BIGINT NOT NULL)')
                previous = conn.execute('SELECT message_id FROM season_standings_posts WHERE channel_id=%s', (channel.id,)).fetchone()
                rows = conn.execute(f'''SELECT discord_id, rating, wins, losses, season_rating_change
                    FROM players p WHERE {DISCORD_LEADERBOARD_PLAYER}''', (membership_guild_id(),)).fetchall()
            embed = build_standings_embed(rows, self.minimum_games)
            if previous:
                try:
                    message = await channel.fetch_message(previous[0])
                    await message.edit(embed=embed, allowed_mentions=discord.AllowedMentions.none())
                    return
                except discord.NotFound:
                    pass
            message = await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
            with connect() as conn:
                conn.execute('INSERT INTO season_standings_posts VALUES (%s,%s) ON CONFLICT (channel_id) DO UPDATE SET message_id=EXCLUDED.message_id', (channel.id,message.id))
