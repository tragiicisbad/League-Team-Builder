"""Reprice one settled match in its caller's correction transaction.

The caller checks staff authorization, the match snapshot and both active slots,
supplies any outstanding captain reservations, and commits *all* changes together.
Refresh a settled prediction panel only after the outer commit. Never re-open a
pool or charge a second stake. Legacy betting is a separate, disabled system.
"""
import coin_pools


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _id(value):
    return type(value) is int and 0 < value < 2**63


def _rewards(rows, winners, roster, rematch):
    _require(len(rows) == 10 and {row[0] for row in rows} == roster,
             "A complete ten-player PCL Coin ledger is required.")
    changes = {}
    for uid, earned, spent in rows:
        won = uid in winners
        before, after = (8, 5) if won else (5, 8)
        if rematch:
            before, after = before // 2, after // 2
        # Preserve the original fill bonus and bid. Today's preferences or
        # auction settings are not evidence about the completed game.
        _require(type(earned) is int and earned - before in ((0,) if rematch else (0, 20))
                 and type(spent) is int and spent >= 0 and (not rematch or spent == 0),
                 "The recorded coin reward does not agree with this result.")
        changes[uid] = after - before
    return changes


def _predictions(db, guild, game, post, number, old, new, lock):
    pools = db.execute("""SELECT guild,post,number,state,game FROM pcl_pools
        WHERE post=%s OR (guild=%s AND game=%s)""" + lock, (post, guild, game)).fetchall()
    if not pools:
        # No panel was opened. Neither a stake nor a transfer is implied.
        return "absent", {}
    _require(len(pools) == 1 and pools[0][:3] == (guild, post, number),
             "The prediction panel does not uniquely match this game.")
    state, linked = pools[0][3:]
    items = db.execute("""SELECT player,side,stake,matched,delta FROM pcl_picks
        WHERE post=%s ORDER BY player""" + lock, (post,)).fetchall()
    if state == "void" and linked is None:
        # Swaps can void predictions before settlement. Keep them refunded.
        _require(all(row[4] == 0 for row in items), "A canceled pool has unsettled picks.")
        return "void", {}
    _require(state == old and linked == game, "The prediction outcome needs review.")
    picks = [(uid, side, stake) for uid, side, stake, _, _ in items]
    _require(all(_id(uid) and side in coin_pools.SIDES and _id(stake)
                 for uid, side, stake in picks), "Invalid prediction data.")
    house = coin_pools.house_enabled(db, post)
    matched = coin_pools.allocation(picks, house=house)
    before = coin_pools.payouts(picks, old, house=house)
    after = coin_pools.payouts(picks, new, house=house)
    _require(all((used, paid) == (matched[uid], before[uid])
                 for uid, _, _, used, paid in items),
             "The original payouts do not match the recorded stakes and terms.")
    return "settled", {uid: after[uid] - before[uid] for uid in before}


def correct(db, *, guild, game, post, number, blue, red, old, new, rematch=False,
            apply=False, reserved=None):
    """Preview by default. On apply, call before changing matches.winner.

    game is matches.id, post is result_message_id, number is the public game
    number. Raises ValueError for uncertain evidence. Let exceptions propagate
    through the outer transaction so any updates roll back. The returned
    adjustments are private, keyed by Discord ID.
    """
    _require(all(map(_id, (guild, game, post, number))) and
             type(rematch) is bool and type(apply) is bool and
             old in coin_pools.SIDES and new in coin_pools.SIDES and old != new,
             "Invalid coin correction request.")
    blue, red = tuple(blue), tuple(red)
    _require(len(blue) == len(red) == 5 and all(map(_id, blue + red)) and
             len(set(blue + red)) == 10, "Ten distinct players are required.")
    reserved = {} if reserved is None else reserved
    _require(isinstance(reserved, dict) and all(_id(uid) and type(amount) is int and amount >= 0
                                               for uid, amount in reserved.items()),
             "Invalid captain reservations.")
    lock = " FOR UPDATE" if apply else ""
    if apply:
        _require(not getattr(db, "autocommit", False), "Use a single correction transaction.")
        _require(db.execute("SELECT pg_try_advisory_xact_lock(737015204303)").fetchone()[0],
                 "Another settlement is in progress.")
    row = db.execute("""SELECT winner,relationship_ids FROM matches
        WHERE id=%s AND result_message_id=%s""" + lock, (game, post)).fetchone()
    _require(row and row[0] == old and row[1] and len(row[1]) == 10
             and set(row[1][:5]) == set(blue) and set(row[1][5:]) == set(red),
             "The saved winner or lineups have changed.")
    _require(not db.execute("SELECT 1 FROM betting_matches WHERE message_id=%s" + lock,
                            (post,)).fetchone(), "Legacy betting requires separate review.")
    rows = db.execute("""SELECT player,earned,spent FROM pcl_captain_coins
        WHERE guild=%s AND game=%s ORDER BY player""" + lock, (guild, game)).fetchall()
    rewards = _rewards(rows, set(blue if old == "blue" else red), set(blue + red), rematch)
    pool, picks = _predictions(db, guild, game, post, number, old, new, lock)
    net = dict(rewards)
    for uid, delta in picks.items():
        net[uid] = net.get(uid, 0) + delta
    wallets = coin_pools.balances(db, guild)
    for uid, delta in net.items():
        total, held = wallets[uid]
        _require(delta >= 0 or total + delta >= held + reserved.get(uid, 0),
                 "A corrected payout would overdraw coins or consume another game's hold.")
    if apply:
        for uid, earned, spent in rows:
            changed = db.execute("""UPDATE pcl_captain_coins SET earned=%s
                WHERE guild=%s AND game=%s AND player=%s AND earned=%s AND spent=%s""",
                                 (earned + rewards[uid], guild, game, uid, earned, spent))
            _require(changed.rowcount == 1, "A reward changed during correction.")
        if pool == "settled":
            for uid, delta in picks.items():
                changed = db.execute("""UPDATE pcl_picks SET delta=delta+%s
                    WHERE post=%s AND player=%s AND delta IS NOT NULL""", (delta, post, uid))
                _require(changed.rowcount == 1, "A prediction changed during correction.")
            changed = db.execute("""UPDATE pcl_pools SET state=%s
                WHERE guild=%s AND post=%s AND game=%s AND state=%s""",
                                 (new, guild, post, game, old))
            _require(changed.rowcount == 1, "The prediction outcome changed during correction.")
    return dict(rewards=len(rewards), picks=len(picks), pool=pool, adjustments=net)
