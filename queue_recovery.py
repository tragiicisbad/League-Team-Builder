"""Ordered queue transitions and ready-check checkpoints for the single PCL queue."""
from dataclasses import dataclass
import json

import discord

from ticket_activity import record_event, setup_activity


@dataclass
class Recovery:
    players: dict
    waiting: dict
    removed: tuple
    promoted: tuple


def recover(players, waiting, confirmed, eligible, limit=10):
    # Iterate signup order, never confirmation order or a set of Discord IDs.
    retained = {uid: p for uid, p in players.items() if uid in confirmed}
    remaining = {uid: p for uid, p in waiting.items() if uid not in players and eligible(uid, p)}
    promoted = tuple(remaining)[:max(0, limit - len(retained))]
    for uid in promoted:
        retained[uid] = remaining.pop(uid)
    return Recovery(retained, remaining, tuple(uid for uid in players if uid not in confirmed), promoted)


def checkpoint(check):
    if not check or not check.get("deadline"):
        return None
    return dict(policy=check["policy"].serialize() if check.get("policy") else None, id=check["id"], panel=check["panel"], guild=check["guild"], mode=check["mode"],
                roster=check["roster"], message=check["message"].id, deadline=check["deadline"],
                confirmed=[uid for uid in check["roster"] if uid in check["confirmed"]])


def save(db, snapshot):
    # JSONB and sort_keys=True both destroy the insertion order of object keys.
    payload = json.dumps(snapshot)
    db.execute("""INSERT INTO bot_queue_state (id, payload) VALUES (1, %s)
               ON CONFLICT (id) DO UPDATE SET payload = EXCLUDED.payload""", (payload,))
    return payload


def event(db, check, name, **fields):
    details = {"Queue": check["mode"], "Panel": str(check["panel"]), "Actor": "System", **fields}
    record_event(db, f"queue:{check['id']}:{name}", check["guild"], name, details)


def commit(db, check, snapshot, result):
    row = db.execute("SELECT payload FROM bot_queue_state WHERE id=1 FOR UPDATE").fetchone()
    current = json.loads(row[0]) if row else {}
    saved = current.get("ready") or {}
    if saved.get("id") != check["id"] or set(saved.get("confirmed", ())) != check["confirmed"]:
        raise ValueError("The saved queue has moved on.")
    event(db, check, "Ready check incomplete", Removed=len(result.removed))
    event(db, check, "Priority requeue completed", Retained=len(check["confirmed"]),
          Promoted=len(result.promoted), Waiting=len(result.waiting))
    if result.promoted:
        event(db, check, "Waitlist promotions", Players=", ".join(f"<@{uid}>" for uid in result.promoted))
    return save(db, snapshot)


def expired_embed(result, color):
    total = len(result.players)
    kept = total - len(result.promoted)
    embed = discord.Embed(title="⚠️ Ready Check Incomplete", color=color,
                          description=f"Expired • {kept} of 10 players confirmed.")
    embed.add_field(name="Priority Requeue", value=f"{kept} kept their positions", inline=False)
    embed.add_field(name="Removed", value=str(len(result.removed)))
    embed.add_field(name="Promoted from Waitlist", value=str(len(result.promoted)))
    next_step = "A new ready check will begin shortly." if total == 10 else (
        f"Waiting for {10-total} more player{'s' if total != 9 else ''}.")
    embed.add_field(name="Queue Status", inline=False,
                    value=f"{total}/10 players • {len(result.waiting)} waiting\n{next_step}\n"
                          "**All 10 must confirm again.**")
    return embed
