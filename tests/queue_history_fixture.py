"""Discord transport for isolated end-to-end result delivery."""

from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
import discord
from test_pcl_ui import wire


class Server:
    def __init__(self):
        self.id = 42
        self.me = NS(id=9)
        self.queues = Channel(self, 10, "queues")
        self.history = Channel(self, 11, "match-history")
        self.text_channels = [self.queues, self.history]
        self.sequence = 1200000000000000000
        self.staff = NS(
            id=99, guild_permissions=NS(administrator=True), send=AsyncMock()
        )

    def get_channel(self, cid):
        return next((c for c in self.text_channels if c.id == cid), None)

    def get_member(self, uid):
        return None

    def context(self, channel):
        return NS(guild=self, author=self.staff, channel=channel, send=channel.send)


class Channel:
    def __init__(self, guild, cid, name):
        self.guild, self.id, self.name = guild, cid, name
        self.mention = f"<#{cid}>"
        self.posts = {}
        self.access = True

    def permissions_for(self, member):
        return discord.Permissions.all() if self.access else discord.Permissions.none()

    async def send(self, *args, **payload):
        self.guild.sequence += 1
        post = NS(id=self.guild.sequence, author=self.guild.me, channel=self)

        async def edit(**kw):
            post.view = kw.get("view")
            if kw.get("embed") is not None:
                assert not post.view and not getattr(getattr(post, "flags", None), "components_v2", False)
                post.components = []
                post.flags = discord.MessageFlags()
                post.embeds = [discord.Embed.from_dict(kw["embed"].to_dict())]
            if post.view:
                message = wire(post.view)
                post.components = message.components
                post.flags = message.flags
                post.embeds = []
            return post

        async def delete():
            del self.posts[post.id]

        post.edit = edit
        post.delete = delete
        await edit(**payload)
        self.posts[post.id] = post
        return post

    async def fetch_message(self, mid):
        if mid not in self.posts:
            raise discord.NotFound(NS(status=404, reason="missing"), {"code": 10008})
        return self.posts[mid]

    async def history(self, **kwargs):
        for msg in reversed(list(self.posts.values())):
            yield msg
