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


async def offer_fill(a, i):
    uid = i.user.id
    player = a.player_queue.get(uid)
    if not a.coverage_blocked() or not player:
        return await i.response.send_message("Available to queued players when a full queue cannot start.", ephemeral=True)
    if player.get("emergency_role"):
        lane = a.role_display_name(player["emergency_role"])
        return await i.response.send_message(
            f"You volunteered for **{lane}**. You can withdraw while the queue is waiting.",
            ephemeral=True, view=Volunteer(a, uid, withdraw=True))
    if len(rules.allowed(player)) != 3:
        return await i.response.send_message("You're already available for all roles.", ephemeral=True)
    if a.active_queue_type == "captains":
        return await i.response.send_message(
            "**Volunteer for this game?**\nAllow all five roles for this queue only. "
            "Earn 20 coins if you play outside your three roles and the result is recorded. "
            "You can decline without losing your place.",
            ephemeral=True, view=Volunteer(a, uid))

    state = a.signup_sync.version()
    await i.response.defer(ephemeral=True, thinking=True)
    if a.active_queue_type == "open":
        import rescue_ui
        import pcl_ui
        diagnosis = a.current_rescue()
        if state != a.signup_sync.version() or not diagnosis:
            return await i.followup.send("Queue changed. Check the current panel.", ephemeral=True)
        offer = diagnosis.offers.get(uid)
        control = {"view": Volunteer(a, uid, offer.role)} if offer else {}
        return await i.followup.send(
            rescue_ui.private_text(a, uid, diagnosis), ephemeral=True, allowed_mentions=pcl_ui.NONE, **control)
    offer = await asyncio.to_thread(rules.fill_offer, a.player_queue.copy(), a.waitlist_queue.copy(), uid)
    if state != a.signup_sync.version() or not a.coverage_blocked():
        return await i.followup.send("Queue changed. Check the current panel.", ephemeral=True)
    if not offer:
        return await i.followup.send(
            "No suitable fill role for you right now. Your queue position is unchanged.", ephemeral=True)
    role, ready = offer
    text = (f"**Emergency Fill**\nIf you accept, you'll play **{a.role_display_name(role)}** this game.\n"
            f"Earn **{rules.BONUS} coins** when the result is recorded. Your saved roles stay the same.")
    if not ready:
        text += "\nWe still need another volunteer or a new signup to start."
    await i.followup.send(text, ephemeral=True, view=Volunteer(a, uid, role))


class Volunteer(discord.ui.View):
    def __init__(self, app, uid, role=None, withdraw=False):
        super().__init__(timeout=90)
        self.app, self.uid, self.state = app, uid, app.signup_sync.version()
        self.role, self.withdraw = role, withdraw
        if withdraw:
            self.agree.label = "Withdraw Fill"
            self.agree.style = discord.ButtonStyle.secondary
            self.decline.label = "Stay volunteered"
        elif role:
            self.agree.label = f"Play {app.role_display_name(role)}"

    @discord.ui.button(label="Allow Fill for this game", style=discord.ButtonStyle.success)
    async def agree(self, i, button):
        a = self.app
        if (self.is_finished() or i.user.id != self.uid or self.state != a.signup_sync.version()
                or not a.coverage_blocked() or self.uid not in a.player_queue):
            return await i.response.send_message("Queue changed. Check the current panel.", ephemeral=True)
        player = dict(a.player_queue[self.uid])
        if self.withdraw:
            player.pop("emergency_fill", None)
            player.pop("emergency_role", None)
            text = "Fill withdrawn. You kept your queue position."
        elif self.role:
            if a.active_queue_type == "open":
                diagnosis = a.current_rescue()
                offer = diagnosis.offers.get(self.uid) if diagnosis else None
                if not offer or self.role != offer.role:
                    return await i.response.send_message("Queue changed. Check the current panel.", ephemeral=True)
            player.update(emergency_fill=True, emergency_role=self.role)
            text = f"Volunteered for **{a.role_display_name(self.role)}** this game. Your saved roles are unchanged."
        elif a.active_queue_type == "captains":
            player["emergency_fill"] = True
            text = "Volunteered for this game. Your saved roles are unchanged."
        else:
            return await i.response.send_message("Preview your role again.", ephemeral=True)
        a.player_queue[self.uid] = player
        self.stop()
        try:
            await i.response.edit_message(content=text, view=None)
        finally:
            await a.update_queue_message()

    @discord.ui.button(label="Keep my roles")
    async def decline(self, i, button):
        if i.user.id != self.uid or self.is_finished():
            return
        self.stop()
        await i.response.edit_message(content="Your position and preferences are unchanged.", view=None)
