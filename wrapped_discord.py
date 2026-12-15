"""Private Wrapped stories and administrator-only manual releases."""
import asyncio
from io import BytesIO
import logging

import discord
from discord import ui
from discord.ext import commands

import command_catalog as catalog
import database
import pcl_ui
import wrapped_release as release
import wrapped_store as store
from wrapped_story import clean, pages, sample

ACCENTS = (pcl_ui.TEAL, 0x88B5FF, 0xC8AEFF, 0xFFBE67, 0x64E2DB, 0xFFDA80, pcl_ui.TEAL)


async def deny(i):
    try:
        message = "This session or season is unavailable. Check your access and open Wrapped again."
        send = i.followup.send if i.response.is_done() else i.response.send_message
        await send(message, ephemeral=True, allowed_mentions=pcl_ui.NONE)
    except discord.HTTPException:
        pass


async def owner(i, gid, uid, admin=False):
    if (not i.guild or i.guild_id != gid or i.guild.id != gid or gid != database.membership_guild_id()
            or i.user.id != uid or i.user.bot):
        raise store.Unavailable()
    if admin:
        await release.authorize(i.guild, uid)


class Private(ui.LayoutView):
    def __init__(self, i, *, admin=False, color=pcl_ui.TEAL):
        super().__init__(timeout=480)
        self.uid, self.gid = i.user.id, i.guild_id
        self.admin = admin
        self.box = ui.Container(accent_colour=color)
        self.add_item(self.box)
        self.lock = asyncio.Lock()

    async def on_error(self, interaction, error, item):
        # Never log an interaction, personal data or attachment payload.
        await deny(interaction)

    async def run(self, i, action, *args):
        await i.response.defer(ephemeral=True)
        async with self.lock:
            await owner(i, self.gid, self.uid, self.admin)
            if self.is_finished() or i.is_expired():
                raise store.Unavailable()
            if action == "close":
                await i.edit_original_response(view=pcl_ui.layout(content="Wrapped closed."), attachments=[])
                self.stop()
                return
            replacement = await self.navigate(i, action, *args)
            if replacement:
                await i.edit_original_response(view=replacement, allowed_mentions=pcl_ui.NONE)
                self.stop()

    def button(self, label, action, *args, style=discord.ButtonStyle.secondary):
        button = ui.Button(label=label, style=style)
        button.callback = lambda i: self.run(i, action, *args)
        return button

    def selector(self, seasons, offset):
        selection = ui.Select(placeholder="Choose a season", options=[
            discord.SelectOption(label=s.label, value=str(n))
            for n, s in enumerate(seasons[offset:offset+25], offset)])
        selection.callback = lambda i: self.run(i, "choose", int(selection.values[0]))
        self.box.add_item(ui.ActionRow(selection))
        buttons = []
        if offset:
            buttons.append(self.button("Newer", "browse", offset-25))
        if offset+25 < len(seasons):
            buttons.append(self.button("Older", "browse", offset+25))
        buttons.append(self.button("Close", "close"))
        self.box.add_item(ui.ActionRow(*buttons))


class Story(Private):
    def __init__(self, i, data, seasons, index, page=0, *, demo=False, browse=None):
        super().__init__(i, admin=demo, color=ACCENTS[page])
        self.data, self.seasons, self.index, self.demo = data, seasons, index, demo
        if browse is not None:
            self.box.add_item(ui.TextDisplay("## PCL | Your released seasons"))
            self.selector(seasons, browse)
            return
        if isinstance(data, int):
            self.box.add_item(ui.TextDisplay("## PCL | Wrapped\n" + clean(seasons[index].label, 80) +
                f"\nYou played **{data}** eligible games. You need **five** completed standard PCL games."))
            self.selector(seasons, 0)
            return
        title, lines = pages(data)[page]
        self.name = "Aurora" if demo else i.user.display_name
        header = ("-# " + ("FICTIONAL PREVIEW  •  " if demo else "") +
                  f"PCL WRAPPED  /  {clean(data['season'], 80)}\n## {title}")
        if page == 0:
            header += "\n**" + clean(self.name) + "**"
        if page == 0 and not demo:
            self.box.add_item(ui.Section(header, accessory=ui.Thumbnail(i.user.display_avatar.url)))
        else:
            self.box.add_item(ui.TextDisplay(header))
        self.box.add_item(ui.Separator())
        for value in filter(None, lines):
            self.box.add_item(ui.TextDisplay(value))
        if page == 6:
            self.box.add_item(ui.Section("**Keep your recap**\nPrivate portrait PNG",
                accessory=self.button("Download My Wrapped", "download", style=discord.ButtonStyle.primary)))
        self.box.add_item(ui.Separator())
        self.box.add_item(ui.TextDisplay("-# " + "●"*(page+1) + "○"*(6-page) + f"   {page+1} / 7"))
        buttons = []
        if page:
            buttons.append(self.button("Previous", "page", page-1))
        if page < 6:
            buttons.append(self.button("Next", "page", page+1, style=discord.ButtonStyle.primary))
        if page < 5:
            buttons.append(self.button("Summary", "page", 6))
        if page == 6:
            buttons.append(self.button("Start", "page", 0))
        if not demo:
            buttons.append(self.button("Seasons", "browse", 0))
        buttons.append(self.button("Close", "close"))
        self.box.add_item(ui.ActionRow(*buttons))

    async def live(self):
        if not self.demo:
            await asyncio.to_thread(store.live, self.gid, self.seasons[self.index])

    async def navigate(self, i, action, target=None):
        await self.live()
        if action == "download":
            from wrapped_graphic import poster
            avatar = None
            if not self.demo:
                try:
                    avatar = await i.user.display_avatar.with_size(256).with_format("png").read()
                except (discord.HTTPException, ValueError):
                    pass
            raw = await asyncio.to_thread(poster, self.data, self.name, avatar)
            await owner(i, self.gid, self.uid, self.demo)
            await self.live()
            with BytesIO(raw) as buffer:
                file = discord.File(buffer, filename="PCL-Wrapped.png")
                try:
                    await i.followup.send(file=file, ephemeral=True, allowed_mentions=pcl_ui.NONE)
                finally:
                    file.close()
            return
        if action == "browse":
            return Story(i, None, self.seasons, self.index, browse=target)
        if action == "choose" and 0 <= target < len(self.seasons):
            return await load_story(i, self.seasons, target)
        if action == "page" and 0 <= target < 7:
            return Story(i, self.data, self.seasons, self.index, target, demo=self.demo)
        raise store.Unavailable()


async def load_story(i, seasons, index):
    data = await asyncio.to_thread(store.load, i.guild_id, seasons[index], i.user.id)
    await asyncio.to_thread(store.live, i.guild_id, seasons[index])
    return Story(i, data, seasons, index)


async def start(i, announcement=False):
    await owner(i, i.guild_id, i.user.id)
    seasons = await asyncio.to_thread(store.list_seasons, i.guild_id)
    if not seasons:
        return pcl_ui.layout(content="No PCL Wrapped seasons have been released yet.")
    index = 0
    if announcement:
        index = next((n for n, s in enumerate(seasons) if s.message == i.message.id
                      and s.channel == i.channel_id and release.owned(i.message, i.guild_id, s, i.guild.me.id)), None)
        if index is None:
            raise store.Unavailable()
    return await load_story(i, seasons, index)


class Announcement(ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(label="View My Wrapped", custom_id=release.BUTTON)
    async def open(self, i, button):
        await i.response.defer(ephemeral=True, thinking=True)
        try:
            await i.edit_original_response(view=await start(i, True), allowed_mentions=pcl_ui.NONE)
        except Exception:
            await deny(i)

    async def on_error(self, interaction, error, item):
        await deny(interaction)


class Management(Private):
    def __init__(self, i, seasons, cid, selected=0, *, mode="status", note="", offset=None):
        super().__init__(i, admin=True)
        self.seasons, self.cid, self.selected = seasons, cid, selected
        self.box.add_item(ui.TextDisplay("## Season Management · PCL Wrapped\n" +
            (f"New announcements  <#{cid}>" if cid else "Select an announcement channel.")))
        if note:
            self.box.add_item(ui.TextDisplay(note))
        if offset is not None:
            self.selector(seasons, offset)
            return
        if mode == "setup":
            selector = ui.ChannelSelect(placeholder="Choose announcement channel", channel_types=[discord.ChannelType.text])
            selector.callback = lambda j: self.run(j, "destination", selector.values[0].id)
            self.box.add_item(ui.ActionRow(selector))
        if mode == "confirm":
            self.box.add_item(ui.ActionRow(self.button("Confirm destination", "save"), self.button("Cancel", "status")))
            return
        buttons = [self.button("Setup", "setup"), self.button("Synthetic preview", "preview")]
        if seasons:
            season = seasons[selected]
            state = "Released" if season.active else "Unreleased"
            target = season.channel or cid
            self.box.add_item(ui.TextDisplay(f"### {clean(season.label, 80)}\n**{state}**  ·  {season.eligible} eligible"
                f"\n{season.placed} placement snapshots  ·  {season.observed} players with game observations"
                + (f"\nAnnouncement  <#{target}>" if target else "")))
            if mode in ("publish", "withdraw") and (mode == "withdraw") == season.active and target:
                self.box.add_item(ui.TextDisplay("Withdraw access without deleting statistics?" if season.active
                    else "Release this finalized season and publish the generic announcement?"))
                self.box.add_item(ui.ActionRow(self.button("Confirm " + mode, "commit", mode,
                    style=discord.ButtonStyle.danger if season.active else discord.ButtonStyle.primary),
                    self.button("Cancel", "status")))
                return
            buttons.append(self.button("Seasons", "browse", 0))
            if season.active:
                buttons.append(self.button("Withdraw", "withdraw"))
            elif target:
                buttons.append(self.button("Publish", "publish"))
        else:
            self.box.add_item(ui.TextDisplay("No finalized seasons with unambiguous player archives."))
        buttons.append(self.button("Close", "close"))
        self.box.add_item(ui.ActionRow(*buttons))

    async def navigate(self, i, action, value=None):
        if action == "preview":
            return Story(i, sample(), [], 0, demo=True)
        if action == "browse":
            return Management(i, self.seasons, self.cid, offset=value)
        if action == "choose" and 0 <= value < len(self.seasons):
            return Management(i, self.seasons, self.cid, value)
        if action == "destination":
            await release.destination(i.guild, value)
            return Management(i, self.seasons, value, self.selected, mode="confirm",
                              note="Existing announcements keep their original destination.")
        if action == "save":
            await release.destination(i.guild, self.cid)
            await release.authorize(i.guild, i.user.id)
            await asyncio.to_thread(release.select_destination, self.gid, self.cid)
        if action == "commit":
            season = self.seasons[self.selected]
            await release.publish(i.guild, season, value, self.uid, season.channel or self.cid)
        if action in ("setup", "publish", "withdraw"):
            return Management(i, self.seasons, self.cid, self.selected, mode=action)
        return await management(i)


async def management(i, mode="status"):
    await release.authorize(i.guild, i.user.id)
    seasons = await asyncio.to_thread(store.list_seasons, i.guild_id, False)
    cid = await asyncio.to_thread(release.configured, i.guild_id)
    readiness = await asyncio.to_thread(store.readiness)
    return Management(i, seasons, cid, mode="withdraw" if mode == "unpublish" else mode, note=readiness)


class Launcher(ui.LayoutView):
    def __init__(self, ctx, action):
        # The only prefix response is a transient, owner-bound launcher.
        super().__init__(timeout=120)
        self.uid, self.gid = ctx.author.id, ctx.guild.id
        self.opened = False
        button = ui.Button(label="Open privately", style=discord.ButtonStyle.primary)

        async def click(i):
            await i.response.defer(ephemeral=True, thinking=True)
            try:
                await owner(i, self.gid, self.uid, bool(action))
                if self.opened or self.is_finished():
                    raise store.Unavailable()
                self.opened = True
                if action == "preview":
                    view = Story(i, sample(), [], 0, demo=True)
                elif action:
                    view = await management(i, action)
                else:
                    view = await start(i)
                await i.edit_original_response(view=view, allowed_mentions=pcl_ui.NONE)
            except Exception:
                await deny(i)

        button.callback = click
        self.add_item(ui.Container(ui.Section("**PCL | Wrapped**", accessory=button), accent_colour=pcl_ui.TEAL))


def register(bot):
    def install(action, description):
        async def launch(ctx):
            if ctx.guild.id != database.membership_guild_id():
                return
            await ctx.send(view=Launcher(ctx, action), delete_after=120, allowed_mentions=pcl_ui.NONE)
        if action:
            launch = commands.has_guild_permissions(administrator=True)(launch)
        ref = catalog.Reference("Season Management" if action else "Seasonal Titles",
                                catalog.ADMIN if action else catalog.PLAYER, description)
        bot.command(name="wrapped"+action, extras={"directory": ref}, ignore_extra=False)(
            commands.guild_only()(launch))

    for action, purpose in (("", "Open your private recap for released seasons. Five standard games required."),
                            ("setup", "Choose the Wrapped announcement channel."),
                            ("status", "Check archive coverage and release status."),
                            ("preview", "Preview a fictional season privately."),
                            ("publish", "Confirm release of a finalized season."),
                            ("unpublish", "Withdraw a released recap without deleting archives.")):
        install(action, purpose)

    async def dashboard(page, i):
        try:
            await i.edit_original_response(view=await management(i), allowed_mentions=pcl_ui.NONE)
        except Exception:
            await deny(i)
    bot.staff_dashboard.routes["PCL Wrapped"] = dashboard

    lock = asyncio.Lock()

    async def restore():
        if lock.locked():
            return
        async with lock:
            if not getattr(bot, "wrapped_view", None):
                view = Announcement()
                bot.add_view(view)
                bot.wrapped_view = view
            guild = bot.get_guild(database.membership_guild_id())
            if guild:
                try:
                    seasons = await asyncio.to_thread(store.list_seasons, guild.id)
                except Exception:
                    logging.warning("Wrapped restoration unavailable")
                    return
                for season in seasons:
                    try:
                        await release.publish(guild, season, "restore")
                    except Exception:
                        logging.warning("Wrapped announcement requires repair")

    bot.add_listener(restore, "on_ready")
    bot.add_listener(restore, "on_resumed")
