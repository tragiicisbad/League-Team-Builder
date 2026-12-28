"""Captain controls for role-guaranteed games."""
import discord
import three_roles as rules

TEAMS = ("Blue", "Red")


def info(d):
    key = (tuple(map(tuple, d.teams)), tuple(d.order),
           tuple((u, rules.preferences(p), bool(p.get("emergency_fill"))) for u, p in d.roster.items()))
    if getattr(d, "_role_key", None) != key:
        d._options = rules.draft_options(d.roster, d.teams, d.order)
        d._role_key = key
    return d._options


def label(d, uid, limit=22):
    return d.draft_embed_name(d.roster[uid]["name"], limit)


def locked_lane(d, side, uid):
    """Check the player, not just current teammates. Undrafted players can still join."""
    only = None
    for role in rules.allowed(d.roster[uid]):
        if d.can_assign(side, role, uid):
            if only is not None:
                return None
            only = role
    return only


def unique(d, side, selected):
    """Only infer lanes that have a single occupant across all legal completions."""
    fixed = {}
    for role in rules.ROLES:
        if role in selected:
            continue
        candidates = []
        for uid in d.teams[side]:
            if uid in selected.values():
                continue
            trial = [{}, {}]
            trial[side] = {**selected, role: uid}
            if rules.possible(d.roster, d.teams, trial):
                candidates.append(uid)
                if len(candidates) > 1:
                    break
        if len(candidates) == 1:
            fixed[role] = candidates[0]
    return fixed


def needs_partner(d, role, uid, picks, ids):
    """A split caused only by roster size is not a role pair."""
    side = picks[0][1]
    opponent = 1 - side
    if not any(team == opponent and u in ids for _, team, u in picks[1:]):
        return False
    teams = [list(t) for t in d.teams]
    teams[side].append(uid)
    for drafted in teams[opponent]:
        locks = [{}, {}]
        locks[opponent][role] = drafted
        if rules.possible(d.roster, teams, locks):
            return False
    return True


def rows(d):
    lanes, moves = info(d)
    for role, ids in lanes.items():
        available = [uid for uid in ids if uid in moves]
        paired = len(ids) == 2 and bool(available) and all(
            needs_partner(d, role, uid, moves[uid], ids) for uid in available)
        yield role, ids, paired


def chart(d):
    lines, pairs = [], []
    for role, ids, paired in rows(d):
        lines.append(f"{role} {len(ids)}")
        if paired:
            pairs.append(f"**{role}** · " + " / ".join(label(d, uid, 15) for uid in ids))
    bars = ["  ·  ".join(lines)]
    if pairs:
        bars += ["**Paired picks** · Each team gets one player from the pair.", *pairs]
    elif any(len(rules.allowed(d.roster[u])) == 5 for u in d.remaining_players()):
        bars.append("Fill counts in all five roles.")
    else:
        bars.append("Players can cover multiple roles.")
    return "\n".join(bars)


def attachment(d):
    from io import BytesIO
    from pathlib import Path
    from PIL import Image, ImageDraw, ImageFont
    if not getattr(d.channel.permissions_for(d.channel.guild.me), "attach_files", False):
        return None
    try:
        root = Path(__file__).parent / "assets" / "wrapped"
        face = str(root / "DejaVuSans-Bold.ttf")
        number = ImageFont.truetype(face, 48)
        title = ImageFont.truetype(face, 28)
        image = Image.new("RGB", (1000, 148), "#1c1d23")
        draw = ImageDraw.Draw(image)
        for i, (role, ids, paired) in enumerate(rows(d)):
            x = 100 + i * 200
            tint = "#ffca7a" if paired else "#67d8c2"
            if paired:
                draw.rounded_rectangle((x-94,6,x+94,142), 14, "#392f23")
            draw.text((x,34), role, tint if paired else "#e1e1e7", title, anchor="mm")
            draw.text((x,84), str(len(ids)), tint if ids else "#9899a5", number, anchor="mm")
            draw.rounded_rectangle((x-76,122,x+76,130), 4, "#393b43")
            if ids:
                draw.rounded_rectangle((x-76,122,x-76+19*len(ids),130), 4, tint)
        stream = BytesIO()
        image.save(stream, format="PNG")
        stream.seek(0)
        return discord.File(stream, filename="roles.png")
    except OSError:
        return None


def next_team(d):
    """Only advertise a next turn if every selectable pick leads to the same team."""
    left = rules.slots(d.order, d.teams)
    upcoming = set()
    for picks in info(d)[1].values():
        taken = {n for n, _, _ in picks}
        upcoming.add(next((TEAMS[d.order[n]] for n in left if n not in taken), None))
    return upcoming.pop() if len(upcoming) == 1 else None


async def commit_pick(d, event, picks, summary):
    """Commit an already checked move while holding the draft mutex."""
    import draft_record
    draft_record.note_pick(d, picks, "web" if event is None else "discord")
    for _, t, u in picks:
        d.teams[t].append(u)
    left = rules.slots(d.order, d.teams)
    d.turn = left[0] if left else len(d.order)
    if not left:
        for t in (0, 1):
            d.complete_forced(t)
    text = d.pick_prompt() if left else "Teams drafted. Review the locked roles and confirm your lineup."
    await d.publish(event, "\n".join(summary)+"\n"+text, public=True)


def controls(d, admin):
    _, moves = info(d)

    async def open_picker(i):
        side = d.order[d.turn]
        if i.user.id != d.captains[side] and not admin(i.user):
            return await i.followup.send("Only the current captain can pick.", ephemeral=True)
        turn, actor = d.turn, i.user.id

        def current(click):
            return (click.user.id == actor and turn == d.turn and not d.completed
                    and (actor == d.captains[side] or admin(click.user)))

        title = f"**{TEAMS[side]} team · Pick {turn + 1}/{len(d.order)}**"

        def picker(selected=None):
            menu = discord.ui.View(timeout=150)
            menu.side = "pick"
            options = []
            for uid, picks in moves.items():
                opt = d.draft_player_option(uid, show_preferences=True)
                if len(picks) == 2:
                    _, t, other = picks[1]
                    opt.description = (opt.description + f" · {TEAMS[t]} gets {label(d, other, 18)}")[:100]
                elif len(picks) > 2:
                    opt.description = (opt.description + f" · +{len(picks)-1} automatic picks")[:100]
                opt.default = uid == selected
                options.append(opt)
            select = discord.ui.Select(placeholder="Choose a player", options=options, row=0)

            picks = moves.get(selected, ())
            summary = [f"**{TEAMS[t]}** gets {label(d, u)}" + (" automatically" if u != selected else "")
                       for _, t, u in picks]

            async def choose(click):
                uid = int(click.data["values"][0])
                if not current(click) or uid not in moves:
                    return await click.followup.send("Reopen the current draft.", ephemeral=True)
                # Replace controls in place so a late confirmation cannot commit a different selection.
                content, updated = picker(uid)
                await click.edit_original_response(content=content, view=updated)
                menu.stop()

            async def commit(event):
                if selected is None or not current(event) or info(d)[1].get(selected) != picks:
                    return await event.followup.send("Reopen the current draft.", ephemeral=True)
                await commit_pick(d, event, picks, summary)
                menu.stop()
                await event.edit_original_response(content="Picks saved.", view=None)

            d.bind(menu, select, choose)
            d.bind(menu, discord.ui.Button(label="Confirm", row=1, style=discord.ButtonStyle.success,
                                           disabled=selected is None), commit)
            return "\n".join([title, *summary]), menu

        content, menu = picker()
        await i.followup.send(content, view=menu, ephemeral=True)

    d.bind(d, discord.ui.Button(label="Draft a player", row=0, style=discord.ButtonStyle.primary), open_picker)
