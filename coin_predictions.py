"""Discord controls for PCL Coins. One service per bot, one pool per Match Ready post."""
import asyncio
import logging
import time

import discord

import coin_pools as pools
from database import connect


def _house_rules(other_team="the other team"):
    return (f"**If no one picks {other_team}**\n"
            f"You risk up to **{pools.HOUSE_CAP:,} coins**. The rest is refunded when betting closes.\n"
            "**Win** · You get back what you risked plus 50% profit, rounded down.\n"
            "**Loss** · You lose only what you risked.")


def _other_team(side):
    return "Blue" if side == "red" else "Red"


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
    if state == "open" and house and (against_house or not picks):
        card.description += "\n\n" + _house_rules()
        card.set_footer(text="If both teams get picks before betting closes, the amounts can change. "
                             "You could lose your full pick.")
    elif against_house:
        card.set_footer(text=f"Only one team got picks. Anything over {pools.HOUSE_CAP:,} coins "
                             "per person was refunded at close.")
        if state == "locked":
            card.description = ("A win returns the coins at risk plus 50% profit, rounded down. "
                                "A loss costs only those coins.")
    elif state != "void" and (picks or state == "open"):
        if pools.one_sided(picks) or not picks:
            card.set_footer(text="If only one team gets picks, everyone gets a full refund."
                            if state == "open" else "No opposing picks. All coins refunded.")
        else:
            card.set_footer(text="Unmatched coins are refunded. You can get back up to 3× your matched coins.")
    matched = pools.allocation(picks, house=house)
    for side, icon in zip(pools.SIDES, ("🔵", "🔴")):
        total = sum(a for _, team, a in picks if team == side)
        used = sum(matched[u] for u, team, _ in picks if team == side)
        if state == "void":
            value = f"🪙 {total:,} returned"
        elif not total:
            value = "No picks"
        elif against_house:
            value = f"🪙 **{total:,}**\n{used:,} at risk\n{total-used:,} refund"
        else:
            odds = f"{sum(matched.values()) / used:.2f}× matched stake" if used else "No match"
            value = f"🪙 **{total:,}**\n{odds}\n{total-used:,} unmatched"
        card.add_field(name=f"{icon} {side.upper()} TEAM", value=value)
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


def _against_house(db, post, side):
    # A house-enabled game switches to player matching as soon as both sides have picks.
    return pools.house_enabled(db, post) and db.execute(
        "SELECT 1 FROM pcl_picks WHERE post=%s AND side<>%s LIMIT 1", (post, side)
    ).fetchone() is None


def _preview(side, amount, used, profit, house):
    card = discord.Embed(title=f"Review your pick · {side.title()} team",
                         color=0x4285F4 if side == "blue" else 0xED4245)
    units = "coin" if amount == 1 else "coins"
    if house:
        other = _other_team(side)
        terms = _house_rules(other)
        if amount == 1:
            terms = (f"**If no one picks {other}**\n"
                     "A win gives your coin back with no profit. 50% of 1 coin rounds down to 0. "
                     "A loss costs 1 coin.")
        warning = f"If someone picks {other} before betting closes, these amounts can change."
    else:
        terms = "Only matched coins are at risk. You get the rest back when betting closes."
        warning = "These amounts can change until betting closes."
    card.description = f"🪙 **{amount:,} PCL {units.title()}**\n\n{terms}\n\n**If betting closed now**"
    card.add_field(name="Win", value=f"+{profit:,} net" if profit else "0 net")
    card.add_field(name="Loss", value=f"−{used:,} net" if used else "0 net")
    card.add_field(name="Refund", value=f"{amount-used:,}")
    risk = f"all {amount:,} coins" if amount > 1 else "your coin"
    card.set_footer(text=f"{warning} You could lose {risk}. Your pick is final.")
    return card


def _receipt(total, held, row, house):
    card = discord.Embed(title="My coins", color=0xF7CB72)
    balance = f"Balance {total:,} PCL Coins · {held:,} held across predictions"
    card.set_footer(text=balance)
    if not row:
        card.description = "No pick for this game."
        return card
    _, number, state, side, stake, matched, delta = row
    card.title = f"Game #{number} · {side.title()} team"
    if state == "void":
        card.description = "**Voided · Full refund**\nThis pick no longer affects your balance."
        card.add_field(name="Stake", value=f"{stake:,}")
        card.add_field(name="Refund", value=f"{stake:,}")
        card.add_field(name="Net change", value="0")
        return card
    if state == "open":
        card.description = (f"**Pick confirmed**\n{stake:,} {'coin' if stake == 1 else 'coins'} held until picks close. "
                            "Check back for the final amount at risk.")
        return card
    terms = f"No {_other_team(side)} picks" if house else "Player pool"
    if state == "locked":
        card.description = f"**Locked · {terms}**\nWaiting for the game result."
        if house:
            profit = matched // 2
            card.description += f" A win earns {profit:,} {'coin' if profit == 1 else 'coins'} in profit."
    else:
        result = "Won" if state == side else "Lost"
        if not matched:
            result = "No match · Full refund"
        card.description = f"**{result} · {terms}**"
        if house and state == side and delta == 0:
            card.description += "\n50% of 1 coin rounds down to 0 profit."
        card.color = 0x23A55A if delta > 0 else 0xED4245 if delta < 0 else 0xF7CB72
    card.add_field(name="Stake", value=f"{stake:,}")
    card.add_field(name="At risk" if house else "Matched", value=f"{matched:,}")
    card.add_field(name="Refund", value=f"{stake-matched:,}")
    if delta is not None:
        card.add_field(name="Total back", value=f"{stake+delta:,}")
        card.add_field(name="Net change", value=f"**{delta:+,}**" if delta else "**0**")
        if stake > matched:
            card.set_footer(text=f"Total back includes your refund.\n{balance}")
    return card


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
                card = await asyncio.to_thread(self.receipt, i.guild_id, i.message.id, i.user.id)
            except Exception:
                logging.exception("Could not read prediction receipt")
                return await i.followup.send("Wallet unavailable. Try again shortly.", ephemeral=True)
            await i.followup.send(embed=card, ephemeral=True)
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
            row = db.execute("""SELECT post,number,state,side,stake,matched,delta
                                FROM pcl_picks JOIN pcl_pools USING(post)
                                WHERE guild=%s AND panel=%s AND player=%s AND post>0""",
                             (guild, panel_id, uid)).fetchone()
            house = bool(row and row[2] in ("locked", *pools.SIDES) and _against_house(db, row[0], row[3]))
        return _receipt(total, held, row, house)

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
                        quote = pools.place(db, guild, post, uid, side, stake, own, reserved, preview=preview)
                        return quote, preview and _against_house(db, post, side)
                (amount, used, profit), house = await asyncio.to_thread(save)
        except ValueError as exc:
            return await i.followup.send(str(exc), ephemeral=True)
        except Exception:
            logging.exception("Prediction unavailable")
            return await i.followup.send("Prediction unavailable. Check My coins before retrying.", ephemeral=True)
        if not preview:
            asyncio.create_task(self.refresh(post))
            units = "coin" if amount == 1 else "coins"
            return await i.followup.send(f"Confirmed · {side.title()} · {amount:,} {units}. "
                                         "Select My coins for your receipt.", ephemeral=True)
        view = discord.ui.View(timeout=120)
        confirm = discord.ui.Button(label="Confirm " + side.title(), style=discord.ButtonStyle.success)
        async def commit(interaction):
            await self.submit(interaction, post, side, amount, False)
        confirm.callback = commit
        view.add_item(confirm)
        await i.followup.send(embed=_preview(side, amount, used, profit, house), view=view, ephemeral=True)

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
