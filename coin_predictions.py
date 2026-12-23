"""Discord controls for PCL Coins. One service per bot, one pool per Match Ready post."""
import asyncio
import logging
import time

import discord

import coin_pools as pools
from database import connect


def panel(number, deadline, state, picks, *, house=False):
    title = {"open": "Predict the winner", "locked": "Predictions locked",
             "void": "Canceled · stakes refunded", "blue": "🔵 Blue wins", "red": "🔴 Red wins"}
    card = discord.Embed(title=f"Game #{number} · {title[state]}", color=0x5865F2)
    if state == "open":
        card.description = f"Closes <t:{int(deadline)}:R> · One pick per person. Players back their own side."
    if state in pools.SIDES:
        net = pools.payouts(picks, state, house=house)
        card.description = (f"**{sum(max(0, x) for x in net.values()):,} coins won** · "
                            "Select My coins for your return and net result.")
    against_house = house and pools.one_sided(picks) and state != "void"
    if against_house or (house and not picks and state == "open"):
        label = "House if only one side at close" if state == "open" else "House betting"
        card.description = ((card.description or "") + f"\n🏦 **{label}** · "
                            f"First {pools.HOUSE_CAP} coins per person at risk. "
                            "Wins earn 50% profit rounded down. Excess refunded.").strip()
    matched = pools.allocation(picks, house=house)
    for side, icon in zip(pools.SIDES, ("🔵", "🔴")):
        total = sum(a for _, team, a in picks if team == side)
        used = sum(matched[u] for u, team, _ in picks if team == side)
        odds = f"{sum(matched.values()) / used:.2f}× matched stake" if used else "No match"
        if against_house:
            odds = f"{used:,} vs house" if used else "No picks"
        card.add_field(name=f"{icon} {side.upper()} TEAM", value=(
            f"🪙 **{total:,}**\n{odds}\n{total-used:,} unmatched" if state != "void"
            else f"🪙 {total:,} returned"))
    if against_house:
        card.set_footer(text="Opposing picks before close switch everyone to normal odds."
                        if state == "open" else "House terms locked")
    else:
        card.set_footer(text="Odds lock after 2 minutes · Unmatched coins refunded · 3× maximum return")
    return card


def context(snapshot, post, uid):
    games = (snapshot, snapshot.get("other_game") or {})
    game = next((g for g in games if g.get("teams_message") == post), None)
    if (not game or not game.get("locked") or game.get("committed_result")
            or game.get("test_mode") or game.get("queue_type") == "mayram"):
        raise ValueError("This game is no longer accepting picks.")
    own = None
    reserved = 0
    for g in games:
        if not g.get("locked") or g.get("committed_result"):
            continue
        for side in pools.SIDES:
            for player in g.get(side, []):
                if player["discord_id"] == uid:
                    reserved += player.get("captain_price", 0)
                    if g is game:
                        own = side
    return own, reserved


class Service:
    def __init__(self, bot, lock, snapshot, scope, drafting):
        self.bot, self.lock, self.snapshot = bot, lock, snapshot
        self.scope, self.drafting = scope, drafting
        self.timers = {}
        self.posts = {}
        self.redraw = asyncio.Lock()
        bot.add_view(self.controls())

    def controls(self, closed=False):
        view = discord.ui.View(timeout=None)
        for key, label, style in (("blue", "Bet Blue", discord.ButtonStyle.primary),
                                  ("red", "Bet Red", discord.ButtonStyle.danger),
                                  ("wallet", "My coins", discord.ButtonStyle.secondary)):
            item = discord.ui.Button(label=label, style=style, custom_id="pcl:predict:" + key,
                                     disabled=closed and key != "wallet")
            async def click(i, key=key):
                await self.choose(i, key)
            item.callback = click
            view.add_item(item)
        return view

    async def choose(self, i, side):
        if side == "wallet":
            await i.response.defer(ephemeral=True, thinking=True)
            try:
                text = await asyncio.to_thread(self.receipt, i.guild_id, i.message.id, i.user.id)
            except Exception:
                text = "Wallet unavailable. Try again shortly."
            await i.followup.send(text, ephemeral=True)
            return
        post = self.posts.get(i.message.id)
        if not post:
            return await i.response.send_message("This pool is closed.", ephemeral=True)
        async def preview(interaction, stake=None):
            await self.submit(interaction, post, side, stake, True)

        class Amount(discord.ui.Modal, title="PCL Coins · " + side.title()):
            amount = discord.ui.TextInput(label="Whole coins", max_length=18)
            async def on_submit(self, interaction):
                value = self.amount.value.strip()
                await preview(interaction, int(value) if value.isdecimal() else 0)

        view = discord.ui.View(timeout=120)
        custom = discord.ui.Button(label="Enter amount")
        all_in = discord.ui.Button(label="All In", style=discord.ButtonStyle.primary)
        async def enter(interaction):
            await interaction.response.send_modal(Amount())
        custom.callback, all_in.callback = enter, preview
        view.add_item(custom).add_item(all_in)
        await i.response.send_message(f"Back **{side.title()}**? Review before confirming.",
                                      view=view, ephemeral=True)

    @staticmethod
    def receipt(guild, panel_id, uid):
        with connect() as db:
            total, held = pools.balances(db, guild, uid).get(uid, (0, 0))
            row = db.execute("""SELECT side,stake,matched,delta FROM pcl_picks JOIN pcl_pools USING(post)
                                WHERE guild=%s AND panel=%s AND player=%s""", (guild, panel_id, uid)).fetchone()
        text = f"🪙 {total:,} PCL Coins · {held:,} held for predictions"
        if row:
            side, stake, matched, delta = row
            text += f"\n{side.title()} · Staked {stake:,}"
            if delta is not None:
                text += f" · Returned {stake+delta:,} · Net {delta:+,}"
            elif matched is not None:
                text += f" · Matched {matched:,} · Refunded {stake-matched:,}"
        return text

    async def submit(self, i, post, side, stake, preview):
        await i.response.defer(ephemeral=True, thinking=True)
        uid = i.user.id
        try:
            async with self.lock:
                guild, _, verified = self.scope()
                if i.guild_id != guild or uid not in verified or i.user.bot:
                    raise ValueError("Only verified PCL members can predict.")
                if self.drafting(uid):
                    raise ValueError("Finish your captain draft before making a prediction.")
                own, reserved = context(self.snapshot(), post, uid)
                def save():
                    with connect() as db:
                        db.execute("SELECT pg_advisory_xact_lock(737015204303)")
                        return pools.place(db, guild, post, uid, side, stake, own, reserved, preview=preview)
                amount, used, profit = await asyncio.to_thread(save)
        except ValueError as exc:
            return await i.followup.send(str(exc), ephemeral=True)
        except Exception:
            logging.exception("Prediction unavailable")
            return await i.followup.send("Prediction unavailable. Check My coins before retrying.", ephemeral=True)
        if not preview:
            asyncio.create_task(self.refresh(post))
            return await i.followup.send(f"Confirmed · {side.title()} · {amount:,} coins.", ephemeral=True)
        view = discord.ui.View(timeout=120)
        confirm = discord.ui.Button(label="Confirm " + side.title(), style=discord.ButtonStyle.success)
        async def commit(interaction):
            await self.submit(interaction, post, side, amount, False)
        confirm.callback = commit
        view.add_item(confirm)
        await i.followup.send(
            f"**{side.title()} · {amount:,} PCL Coins**\nIf locked now: +{profit:,} on a win, "
            f"−{used:,} on a loss, {amount-used:,} refunded.\nOdds can change. Up to {amount:,} at risk. "
            "One final pick, no edits.", view=view, ephemeral=True)

    async def open(self, guild, msg, number, *, finalized=None):
        if guild.id != self.scope_id:
            return
        deadline = (finalized if finalized is not None else msg.created_at.timestamp()) + 120
        if deadline <= time.time():
            return
        try:
            channel = msg.channel
            sent = await channel.send(embed=panel(number, deadline, "open", [], house=True))
            try:
                context(self.snapshot(), msg.id, 0)
            except ValueError:
                await sent.edit(embed=panel(number, deadline, "void", []))
                return
            with connect() as db:
                db.execute("""INSERT INTO pcl_pools(guild,post,channel,panel,deadline,number)
                              VALUES (%s,%s,%s,%s,%s,%s)""",
                           (guild.id, msg.id, channel.id, sent.id, deadline, number))
                db.execute("INSERT INTO pcl_house_pools(post) VALUES (%s)", (msg.id,))
            self.watch(msg.id, sent.id, deadline)
            asyncio.create_task(self.refresh(msg.id))
        except Exception:
            logging.exception("Could not publish prediction panel")

    def watch(self, post, panel_id, deadline):
        self.posts[panel_id] = post
        if post not in self.timers:
            self.timers[post] = asyncio.create_task(self.expire(post, deadline))

    async def expire(self, post, deadline):
        await asyncio.sleep(max(0, deadline-time.time()))
        await self.refresh(post)

    def cancel(self, post):
        if post:
            with connect() as db:
                if pools.finish(db, self.scope_id, post, "void"):
                    asyncio.create_task(self.refresh(post))

    async def recover(self, guild):
        self.scope_id = guild
        with connect() as db:
            rows = db.execute("""SELECT post,panel,deadline FROM pcl_pools
                                 WHERE guild=%s AND post>0 AND state IN ('open','locked')""", (guild,)).fetchall()
        for post, panel_id, deadline in rows:
            try:
                context(self.snapshot(), post, 0)
            except ValueError:
                self.cancel(post)
            else:
                self.watch(post, panel_id, deadline)

    async def refresh(self, post):
        async with self.redraw:
            await self.draw(post)

    async def draw(self, post):
        try:
            with connect() as db:
                pools.finish(db, self.scope_id, post, "locked")
                row = db.execute("SELECT channel,panel,number,deadline,state FROM pcl_pools WHERE post=%s",
                                 (post,)).fetchone()
                if not row:
                    return
                channel, panel_id, number, deadline, state = row
                card = panel(number, deadline, state, pools.get(db, post),
                             house=pools.house_enabled(db, post))
            if state != "open":
                self.posts.pop(panel_id, None)
                timer = self.timers.pop(post, None)
                if timer and timer is not asyncio.current_task():
                    timer.cancel()
            message = self.bot.get_partial_messageable(channel).get_partial_message(panel_id)
            await message.edit(embed=card, view=self.controls(state != "open"))
        except Exception:
            logging.exception("Could not update prediction panel")
