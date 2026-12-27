"""A single durable, read-only PCL leaderboard. Never writes to player tables."""
import asyncio
from contextlib import contextmanager
import logging
import time

import discord
from discord import ui

import database
import interactive_board as board
import pcl_ui
import weekly_standings

CHANNEL = "leaderboard"
MARKER = "PCL managed leaderboard v1"
INTERVAL = 60


class ConfigurationError(Exception):
    """Static, safe-to-log setup instructions."""


@contextmanager
def publication(guild_id):
    # Session lock also covers overlapping Railway workers and crash recovery.
    with database.connect() as conn:
        conn.autocommit = True
        locked = conn.execute("SELECT pg_try_advisory_lock(%s)",
                              (guild_id ^ 0x50434C4C4252,)).fetchone()[0]
        if not locked:
            yield None
            return
        conn.execute("""CREATE TABLE IF NOT EXISTS pcl_leaderboard_posts (
            guild_id BIGINT PRIMARY KEY, channel_id BIGINT NOT NULL, message_id BIGINT NOT NULL
        )""")
        yield conn


def previous(conn, guild_id):
    return conn.execute("SELECT channel_id, message_id FROM pcl_leaderboard_posts WHERE guild_id=%s",
                        (guild_id,)).fetchone()


def remember(conn, guild_id, channel_id, message_id):
    conn.execute("""INSERT INTO pcl_leaderboard_posts (guild_id, channel_id, message_id)
        VALUES (%s,%s,%s) ON CONFLICT (guild_id) DO UPDATE SET
        channel_id=EXCLUDED.channel_id, message_id=EXCLUDED.message_id""",
                 (guild_id, channel_id, message_id))


class Panel(ui.LayoutView):
    def __init__(self, service, content="", updated=0):
        super().__init__(timeout=None)
        self.service = service
        browse = ui.Button(label="Browse Leaderboard", style=discord.ButtonStyle.primary,
                           custom_id="pcl:leaderboard:browse:1")
        find = ui.Button(label="Find My Rank", custom_id="pcl:leaderboard:find:1")
        captains = ui.Button(label="Captains", custom_id="pcl:leaderboard:captains:1")
        captains.callback = self.captains
        browse.callback = self.browse
        find.callback = self.find
        root, header = pcl_ui.identity(MARKER)
        self.add_item(ui.Container(
            ui.TextDisplay("## PCL Leaderboard\nCurrent season · Overall · 5+ games", id=header),
            ui.Separator(),
            ui.TextDisplay("**Player · PCL rating · Solo/Duo (OP.GG) · Record · Win rate**\n" + content),
            ui.Separator(), ui.ActionRow(browse, captains, find),
            ui.TextDisplay(f"-# Updates after each rated game · Updated <t:{updated}:R>"),
            id=root, accent_colour=0x19C6B2))

    async def interaction_check(self, interaction):
        if interaction.guild_id == self.service.guild_id:
            return True
        await interaction.response.send_message("Use the PCL server leaderboard.", ephemeral=True)
        return False

    async def captains(self, interaction):
        await self.browse(interaction, board.Filters(board="Captains", minimum=1))

    async def browse(self, interaction, filters=None):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            view = await board.Board(interaction.user.id, self.service.scope, filters or board.Filters(),
                                     private=True).render(interaction)
            view.message = await interaction.followup.send(
                view=view, ephemeral=True, wait=True, allowed_mentions=board.NO_PINGS)
        except board.Changed:
            await interaction.followup.send("Check your Verified membership and reopen Browse Leaderboard.",
                                            ephemeral=True)
        except Exception as exc:
            logging.warning("Private leaderboard unavailable (%s)", type(exc).__name__)
            await interaction.followup.send("Standings unavailable. Try again shortly.", ephemeral=True)

    async def find(self, interaction):
        await board.Board(interaction.user.id, self.service.scope, board.Filters()).find(interaction)


async def destination(guild):
    channels = [ch for ch in guild.text_channels if ch.name == CHANNEL]
    if not channels:
        if not guild.me.guild_permissions.manage_channels:
            raise ConfigurationError("Create #leaderboard or grant Manage Channels")
        # Recheck Discord in case another process created it before our cache caught up.
        channels = [ch for ch in await guild.fetch_channels()
                    if isinstance(ch, discord.TextChannel) and ch.name == CHANNEL]
    if len(channels) > 1:
        raise ConfigurationError("Multiple #leaderboard channels")
    if channels:
        return channels[0]
    verified = [r for r in guild.roles if r.name == "Verified"]
    if len(verified) != 1:
        raise ConfigurationError("Expected one Verified role")
    return await guild.create_text_channel(
        CHANNEL, reason="PCL current-season leaderboard",
        overwrites={
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            verified[0]: discord.PermissionOverwrite(view_channel=True, read_message_history=True,
                                                      send_messages=False),
            guild.me: discord.PermissionOverwrite(view_channel=True, read_message_history=True,
                                                  send_messages=True, embed_links=True),
        })


def owned(message, bot_id):
    return message.author.id == bot_id and pcl_ui.marked(message, MARKER)


async def recover(channel, saved, bot_id):
    if saved and saved[0] == channel.id:
        try:
            message = await channel.fetch_message(saved[1])
            if owned(message, bot_id):
                return message
        except discord.NotFound as exc:
            if exc.code != 10008:
                raise
    # A send may have succeeded just before a crash or lost database acknowledgement.
    async for message in channel.history(limit=100):
        if owned(message, bot_id):
            return message
    return None


class Publisher:
    def __init__(self, bot, scope):
        self.bot = bot
        self.scope = scope
        self.guild_id = database.membership_guild_id() or 1515283503657259108
        self.task = None
        self.wake = asyncio.Event()
        self.result = False
        self.lock = asyncio.Lock()

    def start(self):
        if self.task is None:
            self.bot.add_view(Panel(self))
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self.run())
        self.request()

    def request(self, *, result=False):
        self.result |= result
        self.wake.set()

    async def run(self):
        while not self.bot.is_closed():
            try:
                await asyncio.wait_for(self.wake.wait(), INTERVAL)
            except asyncio.TimeoutError:
                pass
            self.wake.clear()
            force, self.result = self.result, False
            try:
                if self.bot.is_ready():
                    await self.update(force)
                else:
                    self.result |= force
            except ConfigurationError as exc:
                self.result |= force
                logging.warning("PCL #leaderboard setup required: %s", exc)
            except Exception as exc:
                self.result |= force
                # Avoid exposing player data or failed Discord payloads in logs.
                logging.warning("PCL #leaderboard refresh deferred (%s)", type(exc).__name__)

    async def capture_week(self, conn, scope):
        # Only the event loop reads Discord. The database worker rechecks
        # the roster immediately before committing this week's snapshot.
        loop = asyncio.get_running_loop()

        async def check_members():
            return self.scope() == scope

        def still_current():
            return asyncio.run_coroutine_threadsafe(check_members(), loop).result(timeout=3)

        try:
            await asyncio.to_thread(weekly_standings.capture_if_due, conn, scope,
                                    still_current=still_current)
        except Exception as exc:
            logging.warning("Weekly standings capture unavailable (%s)", type(exc).__name__)

    async def update(self, force=False):
        async with self.lock:
            guild = self.bot.get_guild(self.guild_id)
            if guild is None:
                self.result |= force
                return
            self.scope()  # Fail closed before trying to publish.
            guard = publication(guild.id)
            conn = await asyncio.to_thread(guard.__enter__)
            try:
                if conn is None:
                    self.result |= force
                    return
                if weekly_standings.due():
                    await self.capture_week(conn, self.scope())
                scope = self.scope()
                rows = await asyncio.to_thread(board.read_rows, scope, board.Filters())
                content = (await board.page_content(rows[:board.PAGE]) if rows else
                           "No eligible players yet. Play five rated games to qualify.")
                channel = await destination(guild)
                perms = channel.permissions_for(guild.me)
                if not (perms.view_channel and perms.read_message_history and perms.send_messages):
                    raise ConfigurationError("Check #leaderboard permissions")
                saved = await asyncio.to_thread(previous, conn, guild.id)
                post = await recover(channel, saved, self.bot.user.id)
                if scope != self.scope():
                    self.result |= force
                    return
                view = Panel(self, content, int(time.time()))
                if post is None:
                    post = await channel.send(view=view, allowed_mentions=board.NO_PINGS)
                else:
                    # Compare content without the relative timestamp, which would cause idle edits.
                    existing = pcl_ui.text(post).rsplit("\n", 1)[0]
                    desired = "\n".join(c["content"] for c in pcl_ui.walk(view.to_components())
                                        if c["type"] == 10).rsplit("\n", 1)[0]
                    if force or existing != desired:
                        await post.edit(view=view, allowed_mentions=board.NO_PINGS)
                if saved != (channel.id, post.id):
                    await asyncio.to_thread(remember, conn, guild.id, channel.id, post.id)
            finally:
                await asyncio.to_thread(guard.__exit__, None, None, None)
