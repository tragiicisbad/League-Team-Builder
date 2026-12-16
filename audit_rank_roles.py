"""Private operator audit. Never change a rating, verification or pending operation."""
import argparse
import asyncio
from collections import Counter
import os

import discord

import database
from discord_rank_roles import RANK_ROLE_NAMES, SHARED_ROLE, rank_role_name, sync_member_rank_role
from pcl_ratings import MASTER_TIERS, rank_for_rating
from pcl_roles import VERIFIED_ROLE_NAME
from rating_application import rating_guard


def accounts(gid, uid=None):
    with database.connect() as db:
        db.execute("SET TRANSACTION READ ONLY")
        return db.execute("""
            SELECT p.discord_id, p.rating,
                   EXISTS (SELECT 1 FROM pending_rating_sync s WHERE s.discord_id=p.discord_id),
                   EXISTS (SELECT 1 FROM pcl_return_reviews r WHERE r.guild_id=%s
                           AND r.discord_id=p.discord_id AND current_cycle AND status <> 'approved')
            FROM players p WHERE (%s::bigint IS NULL OR p.discord_id=%s)
        """, (gid, uid, uid)).fetchall()


def status(row, member):
    uid, rating, pending, blocked = row
    if member.bot or member.id != uid or rating is None:
        return "skip"
    expected = rank_role_name(rank_for_rating(rating))
    current = [r.name for r in member.roles if r.name in RANK_ROLE_NAMES]
    if expected != SHARED_ROLE and not set(current).intersection((*MASTER_TIERS, SHARED_ROLE)):
        return "outside scope"
    if pending:
        return "review pending synchronization"
    if blocked or not any(r.name == VERIFIED_ROLE_NAME for r in member.roles):
        return "review membership"
    if sum(r.name == expected for r in member.guild.roles) != 1:
        return "check server roles"
    return "matched" if current == [expected] else "repairable"


async def inspect_account(guild, row, repair=False):
    uid, rating, *_ = row
    member = await guild.fetch_member(uid)
    result = status(row, member)
    if not repair or result != "repairable":
        return result
    if accounts(guild.id, uid) != [row]:
        return "changed, review again"
    if not await sync_member_rank_role(member, rating):
        return "sync failed"
    fresh = await guild.fetch_member(uid)
    if accounts(guild.id, uid) != [row] or status(row, fresh) != "matched":
        return "unconfirmed, review again"
    return "repaired"


async def main(args):
    gid = database.membership_guild_id()
    if not gid or not database.DATABASE_URL or not os.getenv("DISCORD_TOKEN"):
        raise SystemExit("Requires configured guild, database and Discord access. No accounts checked.")
    async with discord.Client(intents=discord.Intents.none()) as client:
        await client.login(os.environ["DISCORD_TOKEN"])
        guild = await client.fetch_guild(gid)
        if args.repair is not None:
            async with rating_guard(gid):
                rows = accounts(gid, args.repair)
                print(await inspect_account(guild, rows[0], True) if rows else "registration missing")
            return
        counts = Counter()
        for row in accounts(gid):
            try:
                result = await inspect_account(guild, row)
            except discord.NotFound as exc:
                result = "not a member" if exc.code == 10007 else "lookup failed"
            except discord.HTTPException:
                result = "lookup failed"
            counts[result] += 1
            if args.private_ids and result not in ("outside scope", "matched", "not a member"):
                print(row[0], result)
        print(dict(counts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-ids", action="store_true", help="Include account IDs in private output")
    parser.add_argument("--repair", type=int, help="Recheck and repair only this verified Discord ID")
    asyncio.run(main(parser.parse_args()))
