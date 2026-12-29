"""Opt-in PCL captain auction. Only a finished match moves coins.

The leader's reservation belongs to the exclusive ready roster, then travels
with the drafted player in the existing game snapshot. No debit to refund on
outbid, staff excuse, cancellation or abandoned recovery.
"""
import asyncio
import copy
import logging
import math
import os
import random
import time

import discord
import pcl_ui


# Only this service/environment pair participates in the PCL live trial.
# Railway identifiers are routing metadata, not credentials.
LIVE_SERVICE = "5efa954f-8741-41f3-8c42-713dd90f8c16"
LIVE_ENVIRONMENT = "38e525fd-1664-4fab-9c23-845ce92e9633"


def enabled():
    override = os.getenv("PCL_CAPTAIN_AUCTIONS")
    if override is not None:
        return override.strip() == "1"
    return (os.getenv("RAILWAY_SERVICE_ID") == LIVE_SERVICE
            and os.getenv("RAILWAY_ENVIRONMENT_ID") == LIVE_ENVIRONMENT)


# Pause bidding independently of wallet, rewards, predictions and existing settlements.
BIDDING_PAUSED = False
OPENING_BID = 30
BID_STEP = 5
MAX_CAPTAIN_GAP = 400


def bidding_enabled():
    return not BIDDING_PAUSED and enabled()


def eligible_pairs(roster, order, excluded=()):
    """Original rating slots are fixed even after staff excuse a pair."""
    from three_roles import possible
    if len(order) != 10 or len(roster) != 10 or set(order) != set(roster):
        return []
    guaranteed = any("third_role" in p for p in roster.values())
    pairs = []
    for a, b in zip(order[::2], order[1::2]):
        if a in excluded or b in excluded:
            continue
        if abs(roster[a]["rating"] - roster[b]["rating"]) > MAX_CAPTAIN_GAP:
            continue
        if not guaranteed or possible(roster, [[a], [b]]):
            pairs.append((a, b))
    return pairs


def draw_options(roster, order, participation, excused):
    """Use the fixed bottom pair only after exhausting all ordinary options."""
    from captain_eligibility import pool
    from three_roles import possible

    if len(order) != 10 or len(roster) != 10 or set(order) != set(roster):
        return [], False
    excluded = set(excused)
    if participation is not None:
        allowed, _ = pool(participation, excused)
        excluded = set(roster) - allowed
    pairs = eligible_pairs(roster, order, excluded)
    if pairs:
        return pairs, False

    # The original tie-broken order runs from lowest to highest rating.
    a, b = order[:2]
    if a in excused or b in excused:
        return [], False
    if any("third_role" in p for p in roster.values()) and not possible(roster, [[a], [b]]):
        return [], False
    return [(a, b)], True


def setup(connect):
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS pcl_captain_coins (
            guild BIGINT NOT NULL, game BIGINT NOT NULL, player BIGINT NOT NULL,
            earned SMALLINT NOT NULL CHECK (earned IN (2,4,5,8,25,28)),
            spent BIGINT NOT NULL CONSTRAINT pcl_captain_spend_v2
                CHECK (spent=0 OR (spent>=20 AND spent%2=0) OR (spent>=30 AND spent%5=0)),
            PRIMARY KEY (guild,game,player))""")
        import coin_pools
        coin_pools.setup(db)
        # Upgrade the original generated constraint once. Existing ledger rows stay intact.
        if hasattr(db, "info"):  # PostgreSQL catalog migration for existing ledgers
            db.execute("""DO $$ BEGIN
                IF NOT EXISTS (SELECT FROM pg_constraint WHERE conrelid='pcl_captain_coins'::regclass
                               AND conname='pcl_coin_reward_fill_v1') THEN
                    ALTER TABLE pcl_captain_coins DROP CONSTRAINT IF EXISTS pcl_coin_reward_range,
                        DROP CONSTRAINT IF EXISTS pcl_captain_coins_earned_check,
                        ADD CONSTRAINT pcl_coin_reward_fill_v1 CHECK (earned IN (2,4,5,8,25,28));
                END IF;
                -- Keep historical even bids valid, including pending results.
                IF NOT EXISTS (SELECT FROM pg_constraint WHERE conrelid='pcl_captain_coins'::regclass
                               AND conname='pcl_captain_spend_v2') THEN
                    ALTER TABLE pcl_captain_coins DROP CONSTRAINT IF EXISTS pcl_captain_coins_spent_check,
                        ADD CONSTRAINT pcl_captain_spend_v2
                        CHECK (spent=0 OR (spent>=20 AND spent%2=0) OR (spent>=30 AND spent%5=0));
                END IF;
            END $$""")
        db.execute("CREATE INDEX IF NOT EXISTS pcl_wallet ON pcl_captain_coins(guild,player)")


def balance(db, guild, player):
    from coin_pools import available
    return available(db, guild, player)


def wallet(guild, player):
    from database import connect
    with connect() as db:
        return balance(db, guild, player)


def settle(db, guild, game, roster, winners):
    from three_roles import bonus
    # Called inside the official result transaction under its advisory lock.
    for p in roster:
        uid = p["discord_id"]
        reward = 8 if uid in winners else 5
        replay = bool(p.get("series_id"))
        db.execute("""INSERT INTO pcl_captain_coins(guild,game,player,earned,spent)
            VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                   (guild, game, uid, reward // 2 if replay else reward + bonus(p), 0 if replay else p.get("captain_price", 0)))


def begin():
    now = time.time()
    return dict(end=now+30, limit=now+60, bids=[], closed=False, pricing=2)


def live(draft):
    return bool(draft.auction and not draft.auction["closed"])


def leader(a):
    return a["bids"][-1] if a and a["bids"] else (None, 0)


def next_bid(price):
    return max(OPENING_BID, (price // BID_STEP + 1) * BID_STEP)


def offer(a, uid, amount, funds, now):
    previous, price = leader(a)
    if a["closed"] or now >= a["end"]:
        raise ValueError("Bidding has closed.")
    if previous == uid:
        raise ValueError("You already lead this auction.")
    minimum = next_bid(price)
    if type(amount) is not int or amount < minimum or amount % BID_STEP:
        raise ValueError(f"Bid at least {minimum} coins in multiples of {BID_STEP}.")
    if funds < amount:
        raise ValueError(f"You have {funds} coins available.")
    if "pricing" not in a:
        # Preserve the old leader until a new bid succeeds.
        a["pricing"] = 2
        a["bids"] = []
    a["bids"] = a["bids"][-3:] + [[uid, amount]]
    a["end"] = min(a["limit"], max(a["end"], now+5))
    return previous


def required_opponent(order, winner):
    """Read the original ten-player order, lowest PCL rating first, ties already drawn."""
    if len(order) == 10:
        if winner == order[-2]:  # #2 faces #1
            return order[-1]
        if winner == order[1]:   # #9 faces #10
            return order[0]
    return None


def pair(d):
    winner, _ = leader(d.auction)
    required = required_opponent(d.eligibility_order, winner)
    if required is not None and required in d.excused:
        # Release the bid rather than charging for a different matchup.
        # Both players stay in the draft pool, ineligible only as captains.
        d.excused.add(winner)
    eligible = [u for u in d.eligibility_order if u not in d.excused]
    if winner is None or winner in d.excused:
        d.captains = eligible[:2]
    elif required is not None:
        d.captains = [winner, required]
    else:
        def gap(u):
            return abs(d.roster[u]["rating"] - d.roster[winner]["rating"])
        others = [u for u in eligible if u != winner]
        nearest = min(map(gap, others))
        d.captains = [winner, random.choice([u for u in others if gap(u) == nearest])]
    d.teams = [[u] for u in d.captains]


def restore(d, a):
    if a is None:
        return True
    try:
        if (type(a["closed"]) is not bool or not 0 <= a["limit"]-a["end"] <= 30
                or not 0 < a["end"] <= a["limit"] <= time.time()+61
                or len(a["bids"]) > 4 or not enabled() and not a["closed"]
                or not a["closed"] and (d.started or d.priority_captain is not None or d.excused)):
            return False
        # Unversioned snapshots were published before the bidding pause.
        legacy = "pricing" not in a
        if not legacy and a["pricing"] != 2:
            return False
        floor, step = (20, 2) if legacy else (OPENING_BID, BID_STEP)
        last = floor - step
        for uid, amount in a["bids"]:
            if uid not in d.roster or type(amount) is not int or amount <= last or amount % step:
                return False
            last = amount
        winner, _ = leader(a)
        if a["closed"] and winner is not None and winner not in d.excused and winner not in d.captains:
            return False
    except (KeyError, ValueError, TypeError, IndexError):
        return False
    d.auction = copy.deepcopy(a)
    return True


def panel(d):
    a = d.auction
    uid, price = leader(a)
    high = f"{d.draft_label(uid)} • **{price} coins**" if price else "No bids yet"
    minimum = next_bid(price)
    embed = discord.Embed(title="Captain auction", color=0xF7CB72,
        description=f"{high}\nNext bid **{minimum}+** in steps of {BID_STEP}  •  Ends <t:{math.ceil(a['end'])}:R>\n"
                    "By lobby PCL rating, a winning #2 faces #1 and a winning #9 faces #10. "
                    "Other winners face the closest eligible rating. No bids? The two lowest captain.")
    if price:
        embed.add_field(name="Recent bids", value="\n".join(
            f"{d.draft_label(u)}  ·  {v}" for u,v in reversed(a["bids"])))
    embed.set_footer(text="Public bids • Final 5 seconds extend up to 60 seconds total • Only the winner pays")
    return embed


class Custom(discord.ui.Modal, title="Public captain bid"):
    amount = discord.ui.TextInput(label="Total coins, multiples of 5", max_length=18)

    def __init__(self, draft):
        super().__init__(timeout=60)
        self.draft = draft

    async def on_submit(self, interaction):
        raw = self.amount.value.strip()
        if not raw.isascii() or not raw.isdecimal():
            return await interaction.response.send_message("Enter a whole number.", ephemeral=True)
        await submit(self.draft, interaction, int(raw))


async def redraw(d, content):
    embed = await d.embed()
    if d.is_finished() or not d.auction_current():
        raise ValueError("This roster has changed.")
    with d.replacing_controls():
        d.refresh_controls()
        await d.message.edit(**pcl_ui.card(split=True, content=content, embed=embed,
            view=d, edit=True, allowed_mentions=discord.AllowedMentions.none()))


async def submit(d, i, amount):
    await i.response.defer(ephemeral=True, thinking=True)
    uid = i.user.id
    notify = None
    async with d.mutex:
        if not await d.valid(i):
            return
        try:
            if uid not in d.roster or uid in d.excused or not live(d):
                raise ValueError("Only eligible players in this live auction can participate.")
            funds = await asyncio.to_thread(wallet, d.channel.guild.id, uid)
            if not await d.valid(i):
                return
            if amount is None:
                high, price = leader(d.auction)
                held = price if high == uid else 0
                return await i.followup.send(f"{funds-held} available • {held} reserved. "
                    "Completed game +5, win +3 extra.", ephemeral=True)
            before = copy.deepcopy(d.auction)
            previous = offer(d.auction, uid, amount, funds, time.time())
            try:
                await redraw(d, "Live captain bidding")
            except BaseException:
                d.auction = before
                d.register_again()
                raise
            await d.checkpoint()
            notify = d.channel.guild.get_member(previous) if previous is not None else None
            reply = f"Leading at {amount} coins. Your bid is reserved until outbid or canceled."
        except ValueError as exc:
            reply = str(exc)
        except Exception:
            logging.exception("Auction interaction failed")
            reply = "Could not confirm the bid. Check the current auction."
    await i.followup.send(reply, ephemeral=True)
    if notify:
        try:
            await notify.send(f"Outbid at {amount} coins. Your reservation was released. {d.message.jump_url}")
        except discord.HTTPException:
            pass


def controls(d):
    _, price = leader(d.auction)
    def add(label, amount):
        button = discord.ui.Button(label=label, style=discord.ButtonStyle.primary
                                   if amount else discord.ButtonStyle.secondary)

        async def callback(i):
            if amount == "custom":
                return await i.response.send_modal(Custom(d))
            # Send the absolute price displayed on this button, never reprice a stale click.
            await submit(d, i, amount)

        button.custom_id = "pcl:draft:" + button.custom_id
        button.callback = callback
        d.add_item(button)

    if price:
        for step in (BID_STEP, 10, 20):
            total = next_bid(price) + step - BID_STEP
            add(f"+{total-price} ({total})", total)
    else:
        add(f"Bid {OPENING_BID}", OPENING_BID)
    add("Custom bid", "custom")
    add("My coins", None)


async def close_at_deadline(d):
    while live(d) and not d.is_finished() and d.auction_current():
        await asyncio.sleep(max(0, d.auction["end"] - time.time()))
        async with d.mutex:
            if not live(d) or not d.auction_current() or d.is_finished():
                return
            if time.time() < d.auction["end"]:
                continue
            old = d.captains, d.teams
            d.auction["closed"] = True
            pair(d)
            try:
                await redraw(d, d.setup_content())
            except Exception:
                d.captains, d.teams = old
                d.auction["closed"] = False
                logging.exception("Retrying auction close")
            else:
                await d.checkpoint()
                return
        await asyncio.sleep(2)
