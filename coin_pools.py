"""Guild PCL Coins. Settle matched and house stakes in the result transaction."""
import time

SIDES = ("blue", "red")
HOUSE_CAP = 500


def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS pcl_pools (
        guild BIGINT NOT NULL, post BIGINT PRIMARY KEY, channel BIGINT NOT NULL,
        panel BIGINT UNIQUE, deadline DOUBLE PRECISION NOT NULL, number BIGINT NOT NULL,
        state TEXT NOT NULL DEFAULT 'open', game BIGINT)""")
    # Only new team panels opt in. Existing pools and duels retain their terms.
    db.execute("""CREATE TABLE IF NOT EXISTS pcl_house_pools (
        post BIGINT PRIMARY KEY REFERENCES pcl_pools(post) ON DELETE CASCADE)""")
    db.execute("""CREATE TABLE IF NOT EXISTS pcl_picks (
        post BIGINT REFERENCES pcl_pools(post), player BIGINT, side TEXT NOT NULL
        CHECK (side IN ('blue','red')), stake BIGINT NOT NULL CHECK (stake>0),
        matched BIGINT, delta BIGINT, PRIMARY KEY(post,player))""")
    db.execute("CREATE INDEX IF NOT EXISTS pcl_pick_wallet ON pcl_picks(player)")


def balances(db, guild, player=None):
    # A hold affects available coins only. Public balances show settled coins.
    suffix = " WHERE player=%s" if player is not None else ""
    args = (guild, guild) + ((player,) if player is not None else ())
    rows = db.execute("""SELECT player, SUM(amount), SUM(held) FROM (
        SELECT player, earned-spent AS amount, 0 AS held FROM pcl_captain_coins WHERE guild=%s
        UNION ALL
        SELECT player, COALESCE(delta,0), CASE WHEN delta IS NULL THEN COALESCE(matched,stake)
        ELSE 0 END FROM pcl_picks JOIN pcl_pools USING(post) WHERE guild=%s
        ) AS ledger""" + suffix + " GROUP BY player", args).fetchall()
    return {uid: (int(total), int(held)) for uid, total, held in rows}


def public(db, guild=None):
    import captain_auction
    from database import membership_guild_id
    if captain_auction.enabled():
        return {uid: total for uid, (total, _) in balances(
            db, guild or membership_guild_id() or 1515283503657259108).items()}


def available(db, guild, uid):
    total, held = balances(db, guild, uid).get(uid, (0, 0))
    return total - held


def split(stakes, target):
    """Whole coins by largest remainder, with deterministic ties."""
    total = sum(stakes.values())
    if not total:
        return dict.fromkeys(stakes, 0)
    parts = [(uid, *divmod(a * target, total)) for uid, a in stakes.items()]
    extra = target - sum(q for _, q, _ in parts)
    ordered = sorted(parts, key=lambda p: (-p[2], p[0]))
    return {uid: q + int(i < extra) for i, (uid, q, _) in enumerate(ordered)}


def house_enabled(db, post):
    return post > 0 and db.execute(
        "SELECT 1 FROM pcl_house_pools WHERE post=%s", (post,)).fetchone() is not None


def one_sided(picks):
    return len({side for _, side, _ in picks}) == 1


def allocation(picks, *, house=False):
    if house and one_sided(picks):
        return {uid: min(stake, HOUSE_CAP) for uid, _, stake in picks}
    out = {}
    for side, opposite in (SIDES, SIDES[::-1]):
        stakes = {uid: a for uid, team, a in picks if team == side}
        opposing = sum(a for _, team, a in picks if team == opposite)
        out.update(split(stakes, min(sum(stakes.values()), 2 * opposing)))
    return out


def payouts(picks, winner, *, house=False):
    if winner not in SIDES:
        raise ValueError("Unknown winner")
    matched = allocation(picks, house=house)
    if house and one_sided(picks):
        return {uid: matched[uid] // 2 if side == winner else -matched[uid]
                for uid, side, _ in picks}
    net = {uid: -matched[uid] for uid, side, _ in picks if side != winner}
    winners = {uid: matched[uid] for uid, side, _ in picks if side == winner}
    net.update(split(winners, -sum(net.values())))
    return net


def get(db, post):
    return db.execute("SELECT player,side,stake FROM pcl_picks WHERE post=%s", (post,)).fetchall()


def place(db, guild, post, uid, side, stake, own, reserved=0, *, preview=False):
    row = db.execute("SELECT state,deadline FROM pcl_pools WHERE guild=%s AND post=%s FOR UPDATE",
                     (guild, post)).fetchone()
    if not row or row[0] != "open" or time.time() >= row[1]:
        raise ValueError("Predictions are closed.")
    if side not in SIDES or (own and side != own):
        raise ValueError("You can only back your own team.")
    picks = get(db, post)
    if any(p[0] == uid for p in picks):
        raise ValueError("You already picked a side for this game.")
    funds = available(db, guild, uid) - reserved
    if stake is None and preview:
        stake = funds
    if type(stake) is not int or not 0 < stake <= funds:
        raise ValueError(f"Enter at least 1 coin. Available after holds: {max(0, funds):,}.")
    picks.append((uid, side, stake))
    if not preview:
        if time.time() >= row[1]:
            raise ValueError("Predictions are closed.")
        db.execute("INSERT INTO pcl_picks(post,player,side,stake) VALUES (%s,%s,%s,%s)",
                   (post, uid, side, stake))
    house = house_enabled(db, post)
    return stake, allocation(picks, house=house)[uid], payouts(picks, side, house=house)[uid]


def finish(db, guild, post, state, game=None):
    row = db.execute("SELECT state,deadline FROM pcl_pools WHERE guild=%s AND post=%s FOR UPDATE",
                     (guild, post)).fetchone()
    if not row or row[0] not in ("open", "locked"):
        return False
    if state == "locked" and (row[0] == "locked" or time.time() < row[1]):
        return False
    picks = get(db, post)
    house = house_enabled(db, post)
    matched = allocation(picks, house=house)
    net = payouts(picks, state, house=house) if state in SIDES else {}
    for uid, _, _ in picks:
        db.execute("UPDATE pcl_picks SET matched=%s,delta=%s WHERE post=%s AND player=%s",
                   (matched[uid], None if state == "locked" else net.get(uid, 0), post, uid))
    db.execute("UPDATE pcl_pools SET state=%s,game=%s WHERE post=%s", (state, game, post))
    return True


def reverse(db, guild, game):
    row = db.execute("SELECT post FROM pcl_pools WHERE guild=%s AND game=%s FOR UPDATE",
                     (guild, game)).fetchone()
    if row:
        db.execute("UPDATE pcl_picks SET delta=0 WHERE post=%s", row)
        db.execute("UPDATE pcl_pools SET state='void',game=NULL WHERE post=%s", row)
        return row[0]
