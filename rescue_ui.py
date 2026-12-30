"""Open Queue signup and private replies for a precomputed, current lineup."""
import discord

import pcl_ui
import three_roles


def _name(a, uid):
    # Show the seat when names collide. Never mention or link a volunteer.
    def clean(p):
        text = " ".join(p["name"].split())[:18]
        return discord.utils.escape_markdown(text.replace("@", "＠").replace("<", "‹"), ignore_links=False)

    name = clean(a.player_queue[uid])
    if not name or sum(clean(p) == name for p in a.player_queue.values()) > 1:
        return f"Seat {tuple(a.player_queue).index(uid) + 1:02} {name}".strip()
    return name


def _joined(names):
    return " or ".join(names) if len(names) <= 2 else ", ".join(names[:-1]) + " or " + names[-1]


def _accepted(a):
    return {uid: p["emergency_role"] for uid, p in a.player_queue.items() if p.get("emergency_role")}


def _choices(a, diagnosis):
    lanes = {}
    for uid, offer in diagnosis.offers.items():
        lanes.setdefault(offer.role, []).append(f"**{_name(a, uid)}**")
    return lanes


def gap_notice(a, plan):
    """Show the approved matchups on the existing signup and single ready post."""
    lines = ["**One-game lane exception**"]
    for left, right in zip(*plan[:2]):
        role = left["assigned_role"]
        x, y = left["role_ratings"][role], right["role_ratings"][role]
        if abs(x - y) > 500:
            lines.append(f"**{a.role_display_name(role)} 500 → {abs(x - y):,}** · "
                         f"{_name(a, left['discord_id'])} {x:,} vs {_name(a, right['discord_id'])} {y:,}")
    return "\n".join(lines)


def _gap(a, diagnosis):
    blue, red = diagnosis.plan[:2]
    gaps = []
    for left, right in zip(blue, red):
        role = left["assigned_role"]
        diff = abs(left["role_ratings"][role] - right["role_ratings"][role])
        if diff > 500:
            gaps.append(f"{a.role_display_name(role)} {diff:,}")
    return (f"### Lane gap over the 500 limit · {', '.join(gaps)}\n"
            f"All roles are covered. The smallest workable limit is **{diagnosis.cap:,}**.\n"
            "No volunteer needed. Admins and Moderators can review this lineup or wait for a new signup.\n"
            "-# Staff · Review gap opens a private one-game approval.")


def summary(a, diagnosis):
    """Concise header above the signup controls, using the same plan as consent."""
    accepted = _accepted(a)
    if not diagnosis.offers:
        if diagnosis.cap:
            return _gap(a, diagnosis)
        missing = ", ".join(map(a.role_display_name, diagnosis.missing))
        reason = f"Need more coverage for **{missing}**." if missing else "These roles and lane gaps don’t fit."
        return (f"### Waiting for a new signup\n{reason} No fill plan works within 500. "
                "Raising the limit alone can’t cover every role. Everyone keeps priority.")

    lanes = _choices(a, diagnosis)
    one = all(o.ready for o in diagnosis.offers.values())
    need = 1 if one else len(diagnosis.offers)
    lines = []
    if accepted or not one:
        lines.append(f"### Emergency Fill · {len(accepted)} of {len(accepted) + need} accepted")
        for uid, role in accepted.items():
            lines.append(f"{a.role_emoji(role)} **{a.role_display_name(role)}** · {_name(a, uid)} · ✓ Accepted")
    elif len(lanes) == 1:
        role = next(iter(lanes))
        text = "1 more {} needed" if role in diagnosis.missing else "1 volunteer for {}"
        lines.append(f"### {a.role_emoji(role)} {text.format(a.role_display_name(role))}")
    else:
        lines.append("### Emergency Fill · 1 volunteer needed")
    for role, names in lanes.items():
        label = a.role_display_name(role)
        if one and not accepted:
            lines.append(f"{_joined(names)} can cover {label}.")
        else:
            for name in ([_joined(names)] if one else names):
                lines.append(f"{a.role_emoji(role)} **{label}** · {name} · Waiting")
    if len(diagnosis.offers) == 1:
        uid, offer = next(iter(diagnosis.offers.items()))
        lines.append(f"{_name(a, uid)}, tap **Review {a.role_display_name(offer.role)}** if you’d like to fill.")
    elif one:
        lines.append("Only one needs to volunteer. Everyone else can wait.")
    else:
        lines.append("Each listed player must accept their own role for this plan.")
    if diagnosis.cap:
        lines.append(f"Filling keeps the 500 limit. Admins and Moderators can review a {diagnosis.cap:,} alternative here.")
    lines.append(f"-# Private review · +{three_roles.BONUS} PCL Coins for playing off-role in a recorded game")
    return "\n".join(lines)


def explain(a, diagnosis):
    if not diagnosis.offers:
        return summary(a, diagnosis)
    if diagnosis.missing:
        counts = []
        for role in diagnosis.missing:
            available = sum(role in three_roles.allowed(p) for p in a.player_queue.values())
            counts.append(f"{a.role_display_name(role)} · {available}/2 spots covered")
        reason = " · ".join(counts) + ". Raising the limit alone won’t cover all roles."
    elif diagnosis.cap:
        reason = ("Every role fits, but at least one lane would exceed 500. "
                  "This fill plan keeps the regular limit.")
    else:
        reason = "Some players cover overlapping roles. No assignment covers both teams with the current choices."
    return reason + "\n" + summary(a, diagnosis)


async def _info(a, interaction):
    diagnosis = a.current_rescue()
    if diagnosis is None:
        text = "The queue changed. Check the latest signup."
    elif interaction.user.id in _accepted(a):
        from role_prompts import offer_fill
        return await offer_fill(a, interaction)
    else:
        text = explain(a, diagnosis)
    await interaction.response.send_message(text, ephemeral=True, allowed_mentions=pcl_ui.NONE)


def configure(a, view, diagnosis, *, register=False):
    """Install stable routes at startup. Only render useful controls on the post."""
    from staff_dashboard_queue import review_signup_gap

    def gap_button(row):
        button = discord.ui.Button(label="Staff · Review gap", custom_id="pcl:queue:review-gap", row=row)
        button.callback = lambda i: review_signup_gap(a, i)
        view.add_item(button)

    info = discord.ui.Button(label="Why these players?", custom_id="pcl:queue:fill-info", row=0)
    info.callback = lambda i: _info(a, i)
    if register:
        view.add_item(info)
        gap_button(0)
        return
    if diagnosis is None:
        return
    accepted = _accepted(a)
    gap = diagnosis.plan and diagnosis.cap and diagnosis.cap > 500
    if not diagnosis.offers:
        if not accepted:
            view.remove_item(view.volunteer)
            if gap:
                gap_button(0)
            return
        view.volunteer.label = "My fill"
    else:
        roles = {o.role for o in diagnosis.offers.values()}
        view.volunteer.style = discord.ButtonStyle.primary
        if len(roles) == 1:
            role = next(iter(roles))
            view.volunteer.label = f"Review {a.role_display_name(role)}"
            emoji = discord.PartialEmoji.from_str(a.role_emoji(role))
            cached = getattr(a.bot, "get_emoji", lambda _: None)(emoji.id) if emoji.id else None
            if cached and cached.is_usable():
                view.volunteer.emoji = emoji
        else:
            view.volunteer.label = "Review my role"
        if accepted:
            info.label = "My fill"
        elif len(diagnosis.offers) == 2:
            info.label = "Why these two?"
        elif len(diagnosis.offers) == 1:
            info.label = "Why this player?"
        view.add_item(info)
    # Reattach to update discord.py's internal row weights and rendered row.
    for item in (view.generate_teams, view.clear_queue, view.test_fill, view.join, view.leave):
        view.remove_item(item)
        item.row += 1
        view.add_item(item)
    if gap:
        gap_button(1)
    view.primary_row = 2


def private_text(a, uid, diagnosis):
    offer = diagnosis.offers.get(uid)
    if not offer:
        return ("**You’re all set.** Your click doesn’t change your position. No need to try again.\n"
                + explain(a, diagnosis))
    player = a.player_queue[uid]
    lane = a.role_display_name(offer.role)
    saved = " / ".join(map(a.role_display_name, three_roles.preferences(player)))
    next_step = ("If the lineup holds, the normal ready check follows." if offer.ready else
                 "We still need another volunteer or a new signup to start.")
    return (f"-# Game #{a.game_number} · Emergency Fill · 90 seconds to decide\n"
            f"### {a.role_emoji(offer.role)} {_name(a, uid)}, fill {lane}?\n"
            f"If you accept, you'll play **{lane}** this game. Your saved roles stay {saved}.\n"
            f"**{lane} rating** · {offer.rating:,}\n"
            f"**Projected lane gap** · {offer.gap:,} points · within the 500 limit\n"
            f"Earn **+{three_roles.BONUS} PCL Coins** if you play {lane} and the result is recorded.\n"
            f"-# {next_step}")
