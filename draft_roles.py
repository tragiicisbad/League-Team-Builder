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
        bars += ["**Paired picks**", *pairs, "Pick one and the opponent spends their next pick on the other."]
    bars.append("Fill counts once in every role until picked. Tap a role to see who’s left.")
    return "\n".join(bars)


def attachment(d):
    from io import BytesIO
    from pathlib import Path
    from PIL import Image, ImageDraw, ImageFont
    if not getattr(d.channel.permissions_for(d.channel.guild.me), "attach_files", False):
        return None
    try:
        root = Path(__file__).parent / "assets" / "wrapped"
        font = ImageFont.truetype(str(root / "DejaVuSans-Bold.ttf"), 27)
        small = ImageFont.truetype(str(root / "DejaVuSans-Bold.ttf"), 20)
        image = Image.new("RGB", (1000, 350), "#1c1d23")
        draw = ImageDraw.Draw(image)
        for i, (role, ids, paired) in enumerate(rows(d)):
            y = 47 + i*64
            tint = "#ffca7a" if paired else "#67d8c2"
            draw.text((30,y), role, "#ededf3", font, anchor="lm")
            draw.rounded_rectangle((192,y-10,774,y+10), 10, "#353740")
            if ids:
                draw.rounded_rectangle((192,y-10,192+round(len(ids)*582/8),y+10),10,tint)
            draw.text((817,y), str(len(ids)), tint if ids else "#9899a5", font, anchor="mm")
            if paired:
                draw.rounded_rectangle((857,y-20,976,y+20),10,"#473824")
                draw.text((916,y), "PAIRED", tint, small, anchor="mm")
        stream = BytesIO()
        image.save(stream, format="PNG")
        stream.seek(0)
        return discord.File(stream, filename="roles.png")
    except OSError:
        return None


def controls(d, admin):
    lanes, moves = info(d)
    for role, ids in lanes.items():
        button = discord.ui.Button(label=role, row=0, disabled=not ids)

        async def show(i, role=role, ids=ids):
            lines = [f"**{role} · {len(ids)} available**"]
            for u in ids:
                opt = d.draft_player_option(u, show_preferences=True)
                lines.append(f"**{label(d,u)}** · {opt.description}")
            await i.followup.send("\n".join(lines), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        d.bind(d, button, show)

    async def open_picker(i):
        side = d.order[d.turn]
        if i.user.id != d.captains[side] and not admin(i.user):
            return await i.followup.send("Only the current captain can pick.", ephemeral=True)
        turn, actor = d.turn, i.user.id

        def current(click):
            return (click.user.id == actor and turn == d.turn and not d.completed
                    and (actor == d.captains[side] or admin(click.user)))

        def private():
            view = discord.ui.View(timeout=150)
            view.side = "pick"
            return view

        menu = private()
        options = []
        for uid, picks in moves.items():
            opt = d.draft_player_option(uid, show_preferences=True)
            if len(picks) > 1:
                _, t, other = picks[1]
                opt.description = (opt.description + f" · {TEAMS[t]} gets {label(d, other, 18)}")[:100]
            options.append(opt)
        select = discord.ui.Select(placeholder="Draft a player", options=options)

        async def choose(click):
            uid = int(click.data["values"][0])
            if not current(click) or uid not in moves:
                return await click.followup.send("Reopen the current draft.", ephemeral=True)
            picks = moves[uid]
            confirm = private()
            caption = {1: "Confirm pick", 2: "Confirm both picks"}.get(len(picks), "Confirm all picks")
            summary = [f"**{caption}?**"]
            for n, t, u in picks:
                summary.append(f"#{n+1} · **{TEAMS[t]}** · {label(d,u)}" + (" · automatic" if u != uid else ""))
            remaining = [n for n in rules.slots(d.order, d.teams) if n not in {x[0] for x in picks}]
            if remaining:
                summary.append(f"{TEAMS[d.order[remaining[0]]]} picks next at #{remaining[0]+1}.")

            async def back(event):
                await event.edit_original_response(content="**Draft a player**", view=menu)
                confirm.stop()

            async def commit(event):
                if not current(event) or info(d)[1].get(uid) != picks:
                    return await event.followup.send("Reopen the current draft.", ephemeral=True)
                for _, t, u in picks:
                    d.teams[t].append(u)
                left = rules.slots(d.order, d.teams)
                d.turn = left[0] if left else len(d.order)
                if not left:
                    for t in (0, 1):
                        d.complete_forced(t)
                text = d.pick_prompt() if left else "Teams drafted. Review the locked roles and confirm your lineup."
                await d.publish(event, "\n".join(summary[1:1+len(picks)])+"\n"+text, public=True)
                menu.stop()
                confirm.stop()
                await event.edit_original_response(content="Picks saved.", view=None)

            d.bind(confirm, discord.ui.Button(label=caption, style=discord.ButtonStyle.success), commit)
            d.bind(confirm, discord.ui.Button(label="Go back"), back)
            await click.edit_original_response(content="\n".join(summary), view=confirm)

        d.bind(menu, select, choose)
        await i.followup.send("**Draft a player**", view=menu, ephemeral=True)

    d.bind(d, discord.ui.Button(label="Draft a player", row=1, style=discord.ButtonStyle.primary), open_picker)
