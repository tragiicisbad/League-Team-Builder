"""Private, panel-bound prompts. No signup or volunteer consent on timeout."""
import asyncio

import discord

import three_roles as rules


class ThirdRole(discord.ui.View):
    def __init__(self, app, uid, player):
        super().__init__(timeout=180)
        self.app, self.uid = app, uid
        self.panel, self.mode = app.queue_message_id, app.active_queue_type
        self.original = rules.preferences(player)
        self.values = list(self.original)
        self.lock = asyncio.Lock()
        self.menus = []
        for index, label in enumerate(("Primary", "Secondary", "Third")):
            menu = discord.ui.Select(row=index, placeholder=f"{index+1} · {label} role",
                options=[app.role_option(r) for r in (*rules.ROLES, "Fill")])
            async def select(i, index=index):
                await self.choose(i, index)
            menu.callback = select
            self.menus.append(menu)
            self.add_item(menu)
        self.refresh()

    def refresh(self):
        for menu, value in zip(self.menus, self.values):
            for option in menu.options:
                option.default = option.value == value
        self.save.disabled = not rules.registered(dict(zip(rules.KEYS, self.values)))

    def prompt(self):
        return ("**Choose your three roles**\n"
                "1 · Primary   /   2 · Secondary   /   3 · Backup\n"
                "All three roles count toward your Elo. We strongly prioritize your first two and use your third as a backup.\n"
                "Choose Fill to allow all five roles.\n"
                "Picking a role already on the list swaps its position.")

    def current(self, i):
        a = self.app
        return (i.user.id == self.uid and a.queue_snapshot_restored and a.bot.is_ready()
                and a.queue_message_id == self.panel and a.active_queue_type == self.mode
                and a.queue_channel_id == i.channel_id and not self.is_finished())

    async def choose(self, i, index):
        async with self.lock:
            value = i.data["values"][0]
            if not self.current(i) or value not in (*rules.ROLES, "Fill"):
                return await i.response.send_message("Press JOIN on the current queue.", ephemeral=True)
            if value in self.values:
                self.values[self.values.index(value)] = self.values[index]
            self.values[index] = value
            self.refresh()
            await i.response.edit_message(content=self.prompt(), view=self)

    @discord.ui.button(label="Save & join", style=discord.ButtonStyle.success, row=3)
    async def save(self, i, button):
        await i.response.defer()
        async with self.lock:
            if not self.current(i) or button.disabled:
                return await i.followup.send("Check your choices and the current queue.", ephemeral=True)
            await self.commit(i)

    async def commit(self, i):
        a = self.app
        try:
            outcome = await a.save_signup_preferences(
                i.user, *self.values, can_continue=lambda: self.current(i), expected=self.original)
            if outcome is None:
                self.stop()
                return await i.edit_original_response(content="Profile or queue changed. Press JOIN again.", view=None)
            player = await asyncio.to_thread(a.get_player, self.uid)
            player = await asyncio.to_thread(a.prepare_queue_player, self.uid, player, i.user)
            if not self.current(i):
                return await i.followup.send("Role saved. Press JOIN on the current panel.", ephemeral=True)
            if self.uid in a.player_queue or self.uid in a.waitlist_queue:
                a.refresh_player_in_queues(self.uid)
            else:
                a.place_queue_player(self.uid, player)
            a.touch_queue_activity()
            self.stop()
            synced = await a.update_queue_message()
            text = "You're registered." if self.uid in a.player_queue else "Check the waitlist."
            if not synced:
                text = "Panel sync pending. Check your position."
        except ValueError as exc:
            text = str(exc)
        await i.edit_original_response(content=f"Saved · {' / '.join(self.values)}. {text}", view=None)


class Volunteer(discord.ui.View):
    def __init__(self, app, uid):
        super().__init__(timeout=90)
        self.app, self.uid, self.state = app, uid, app.signup_sync.version()

    @discord.ui.button(label="Allow Fill for this game", style=discord.ButtonStyle.success)
    async def agree(self, i, button):
        a = self.app
        if (self.is_finished() or i.user.id != self.uid or self.state != a.signup_sync.version()
                or not a.coverage_blocked() or self.uid not in a.player_queue):
            return await i.response.send_message("Queue changed. Check the current panel.", ephemeral=True)
        a.player_queue[self.uid] = dict(a.player_queue[self.uid], emergency_fill=True)
        self.stop()
        await i.response.edit_message(content="Volunteered for this game. Your saved roles are unchanged.", view=None)
        await a.update_queue_message()

    @discord.ui.button(label="Keep my roles")
    async def decline(self, i, button):
        if i.user.id != self.uid:
            return
        self.stop()
        await i.response.edit_message(content="Your position and preferences are unchanged.", view=None)
