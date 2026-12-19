"""Read-only POV metadata from the bot's queue_snapshot() on the event loop."""

from hashlib import sha256


def _seat(game, uid, pending):
    if (not isinstance(game, dict) or game.get("locked") is not True
            or game.get("test_mode") is not False or game.get("committed_result") is not None):
        return None

    post, number, revision = (game.get(k) for k in ("teams_message", "game_number", "revision"))
    mode = game.get("queue_type")
    if (type(post) is not int or post <= 0 or str(post) in pending or post in pending
            or type(number) is not int or number <= 0
            or type(revision) is not int or revision < 0
            or mode not in ("open", "diamond", "emerald", "captains", "mayram")):
        return None

    seats = {}
    for side in ("blue", "red"):
        team = game.get(side)
        if not isinstance(team, (list, tuple)) or len(team) != 5:
            return None
        for player in team:
            if not isinstance(player, dict) or player.get("test_player"):
                return None
            member = str(player.get("discord_id"))
            if not member.isascii() or not member.isdigit() or member.startswith("0") or member in seats:
                return None
            role = player.get("assigned_role")
            if mode == "mayram" or role not in ("Top", "Jungle", "Mid", "ADC", "Support"):
                role = None
            seats[member] = side, role

    if uid not in seats:
        return None
    side, role = seats[uid]
    # The game can move to other_game while a new signup opens. Its post and
    # revision move with it. A roster swap increments revision, invalidating consent.
    key = sha256(f"pcl-live:{post}:{revision}".encode()).hexdigest()[:20]
    return dict(id=key, number=number, mode=mode, side=side, role=role)


def match_for(snapshot, discord_id):
    """Find a unique active seat. Callers must separately check broadcast consent."""
    if not isinstance(snapshot, dict):
        return None
    uid = str(discord_id)
    # Pending Discord deliveries live on the outer snapshot, even for other_game.
    pending = snapshot.get("pending_results", {})
    if not isinstance(pending, dict):
        return None
    primary = _seat(snapshot, uid, pending)
    other = _seat(snapshot.get("other_game"), uid, pending)
    if primary and other:
        return None
    return primary or other
