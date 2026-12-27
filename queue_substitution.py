"""Staff-initiated, consent-only replacements before Open Queue teams exist."""
import asyncio
import hashlib
import json
import time
from types import SimpleNamespace

import discord
import psycopg

import staff_audit
import three_roles
from staff_dashboard_views import Denied, Page, card

STALE = "This offer is no longer available. Check the current queue."


def available(a):
    if not getattr(a, "queue_snapshot_restored", False) or not getattr(a, "bot", None):
        return False
    check = a.ready_check or {}
    return (a.queue_message_id and a.active_queue_type in ("open", "diamond", "emerald")
            and len(a.player_queue) == 10 and bool(a.waitlist_queue)
            and not (getattr(a.bot, "season_transition", False) or a.queue_locked or a.queue_test_mode
                     or a.captain_draft or a.last_teams_message_id
                     or getattr(a, "pending_team_post", None) or check.get("passed"))
            and (not check or (check.get("deadline", 0) and time.time() < check["deadline"]
                               and check["confirmed"] != check["players"])))


def signature(a):
    # Ignore ready acknowledgements and timer extensions. Bind all displayed ratings,
    # locked roles, membership and order to this panel, including after a restart.
    raw = json.dumps([a.queue_message_id, a.game_number, a.active_queue_type,
                       list(a.player_queue.items()), list(a.waitlist_queue.items())], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def current(a):
    data = getattr(a.bot, "replacement", None)
    if data and available(a) and data["state"] == signature(a):
        return data
    return {}


def validate(a, state):
    expiry = a.queue_expiration_timestamp()
    if (not a.queue_snapshot_restored or not available(a) or signature(a) != state
            or (expiry and expiry.timestamp() <= time.time())):
        raise Denied("Queue changed. Reopen Replace player.")


def active_signature(a):
    # A new waitlist signup must not displace a confirmed substitution.
    raw = json.dumps([a.queue_message_id, a.game_number, a.active_queue_type,
                      list(a.player_queue.items())], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def exception_cap(a):
    proof = getattr(a.bot, "substitution_exception", None)
    if (isinstance(proof, dict) and not a.queue_test_mode and not a.queue_locked and not a.captain_draft
            and a.active_queue_type in ("open", "diamond", "emerald")
            and proof["state"] == active_signature(a)):
        return proof["cap"]
    return None


def projected_plan(players):
    plan = three_roles.balance(players)
    if plan:
        return plan
    cap = three_roles.minimum_lane_cap(players)
    if cap is not None:
        return three_roles.balance(players, substitution_cap=cap)


def projection(trial, uid):
    plan = projected_plan(list(trial.values()))
    missing_role = plan is None
    if missing_role:
        # A wider gap cannot create a missing role. Preview a separate,
        # voluntary one-game assignment without modifying registration.
        if len(three_roles.allowed(trial[uid])) == 3:
            volunteer = dict(trial[uid], emergency_fill=True)
            plan = projected_plan(list({**trial, uid: volunteer}.values()))
        if not plan:
            return dict(role=None, gap=None, excess=[], warning="coverage", fill=None)
    blue, red = plan[:2]
    excess = []
    for p, q in zip(blue, red):
        lane = p["assigned_role"]
        gap = abs(p["role_ratings"][lane] - q["role_ratings"][lane])
        if gap > 500:
            excess.append([lane, gap])
        if uid in (p["discord_id"], q["discord_id"]):
            role, own_gap = lane, gap
    if missing_role:
        return dict(role=None, gap=own_gap, excess=excess, warning="coverage", fill=role)
    return dict(role=role, gap=own_gap, excess=excess, warning="gap" if excess else None, fill=None)


def candidates(a, roster, waiting, leaving, skipped, reasons):
    """Keep waitlist order. A warning never consumes the first in-range offer."""
    options = []
    retained = {key: p for key, p in roster.items() if key != leaving}
    for place, (uid, player) in enumerate(waiting.items(), 1):
        if uid in skipped:
            reasons.append(f"#{place} already passed or unavailable")
            continue
        if (uid in roster or uid != player.get("discord_id")
                or player.get("emergency_fill") or not three_roles.registered(player)
                or not a.promotion_eligible(uid, player)):
            reasons.append(f"#{place} unavailable")
            continue
        options.append(dict(uid=uid, place=place, delta=player["rating"] - roster[leaving]["rating"],
                            **projection({**retained, uid: player}, uid)))
        # Always reach the first in-range option even after a run of warnings.
        if len(options) >= 5 and any(not c["warning"] for c in options):
            break
    return options


def actionable(options):
    """Staff may invite a warned player ahead of the first regular match."""
    for row in options:
        yield row
        if not row["warning"]:
            break


def next_regular(options):
    return next((c for c in options if not c["warning"]), None)


def fit(row):
    if row["warning"]:
        return "Not recommended"
    # Compare like units (PCL points) without inventing a probability.
    if row["gap"] <= 400 and abs(row["delta"]) <= 400:
        return "Good fit"
    return "Review lane" if row["gap"] > 400 else "Review rating"


def warning_text(a, row):
    prefix = ""
    if row["warning"] == "coverage":
        if not row["fill"]:
            return "No full role coverage. A volunteer or another signup is needed."
        lane = a.role_display_name(row["fill"])
        if not row["excess"]:
            return f"Missing {lane}. Volunteering would give a {row['gap']:,} PCL lane gap."
        prefix = f"Missing {lane}. With a volunteer, "
    gaps = " · ".join(f"{a.role_display_name(lane)} gap {gap:,}" for lane, gap in row["excess"])
    return f"{prefix}{gaps} (limit 500)."


def exclusions(data, leaving):
    if data.get("leaving") != leaving:
        return []
    expired = data.get("message") and data["until"] <= time.time()
    return data["skipped"] + ([data["choice"]["uid"]] if expired else [])


async def shortlist(a, state, leaving, reasons=None):
    validate(a, state)
    if leaving not in a.player_queue:
        raise Denied(STALE)
    data = current(a)
    skipped = exclusions(data, leaving)
    result = await asyncio.to_thread(candidates, a, a.player_queue.copy(), a.waitlist_queue.copy(),
                                     leaving, skipped, reasons if reasons is not None else [])
    validate(a, state)
    return result


def duration(a):
    seconds = getattr(a, "SUBSTITUTION_SECONDS", 60)
    return max(15, min(180, int(seconds)))


def offer_text(a, choice, deadline):
    lines = [f"**Game #{a.game_number} · Open Queue invitation**"]
    if choice["warning"]:
        lines.append("### ⚠️ Not recommended\n" + warning_text(a, choice))
    if choice["role"]:
        role = a.role_display_name(choice["role"])
        if choice["gap"] > 500:
            lines.append(f"Your projected role is **{role}**.")
        else:
            lines.append(f"Projected **{role}** · Your lane gap **{choice['gap']:,} PCL**")
        lines.append("Accept to join a fresh ready check. Your selected roles still apply.")
    else:
        lines.append("Join the queue with your saved roles. A complete lineup takes priority.")
        if choice["fill"]:
            lane = a.role_display_name(choice["fill"])
            lines.append(f"Or volunteer for **{lane}** this game to complete the lineup. "
                         f"Earn **{three_roles.BONUS} coins** when the result is recorded.")
    lines.append(f"Decline to keep your place. Offer expires <t:{int(deadline)}:R> or if the queue changes.")
    return "\n".join(lines)


def offer_lock(a):
    if not hasattr(a.bot, "replacement_lock"):
        a.bot.replacement_lock = asyncio.Lock()
    return a.bot.replacement_lock


async def invite(page, interaction, state, leaving, choice):
    a = page.app
    async with offer_lock(a):
        options = await shortlist(a, state, leaving)
        await page.service.authorize(page.guild, page.actor, interaction=interaction)
        validate(a, state)
        prior = current(a)
        if prior.get("until", 0) > time.time() or choice not in actionable(options):
            raise Denied("Offer or waitlist changed. Refresh the queue.")
        deadline = time.time() + duration(a)
        expiry = a.queue_expiration_timestamp()
        if expiry:
            deadline = min(deadline, expiry.timestamp())
        if a.ready_check:
            deadline = min(deadline, a.ready_check["deadline"])
        if deadline - time.time() < 10:
            raise Denied("Too little time left in the ready check.")
        skipped = exclusions(prior, leaving)
        try:
            member = await page.guild.fetch_member(choice["uid"])
            if member.bot or member.id != choice["uid"]:
                raise Denied("Player unavailable.")
            validate(a, state)
            msg = await member.send(offer_text(a, choice, deadline), view=Reply(a, timeout=duration(a), choice=choice))
        except (discord.Forbidden, discord.NotFound):
            validate(a, state)
            a.bot.replacement = dict(state=state, leaving=leaving, skipped=skipped + [choice["uid"]],
                                     until=0, message=None)
            await a.flush_queue_snapshot()
            return "Private offer undeliverable. Reopen Replace player for the next candidate. Roster unchanged."
        validate(a, state)
        if time.time() >= deadline:
            raise Denied("Offer expired during delivery. No roster changes.")
        data = dict(state=state, message=msg.id, until=deadline, actor=page.actor,
                    guild=page.guild.id, channel=interaction.channel_id, choice=choice,
                    leaving=leaving, skipped=skipped)
        a.bot.replacement = data
        try:
            await a.flush_queue_snapshot()
        except Exception:
            a.bot.replacement = prior
            raise
        return f"Private offer sent to <@{member.id}>. The roster stays intact until acceptance."


def commit(a, data, accepted, fill=False):
    """Persist the roster and its audit together before retiring the previous timer."""
    uid, leaving = data["choice"]["uid"], data["leaving"]
    old, waiting, check = a.player_queue, a.waitlist_queue, a.ready_check
    prior_exception = getattr(a.bot, "substitution_exception", None)
    if accepted:
        a.player_queue = {k: p for k, p in old.items() if k != leaving}
        a.waitlist_queue = waiting.copy()
        a.player_queue[uid] = a.waitlist_queue.pop(uid)
        if fill:
            a.player_queue[uid] = dict(a.player_queue[uid], emergency_fill=True,
                                       emergency_role=data["choice"]["fill"])
        a.bot.substitution_exception = None
        if data["choice"]["excess"] and (fill or data["choice"]["role"]):
            cap = max(gap for _, gap in data["choice"]["excess"])
            a.bot.substitution_exception = dict(state=active_signature(a), cap=cap)
        a.ready_check = None
        a.bot.replacement = None
    else:
        a.bot.replacement = dict(data, message=None, until=0, skipped=data["skipped"] + [uid])

    def audit(db):
        choice = data["choice"]
        excess = choice["excess"] if fill or choice["role"] else []
        staff_audit.record(db, data["guild"], data["actor"], "Queue",
                           "Substitution accepted" if accepted else "Substitution declined",
                           target=uid, game=a.game_number, key=f"sub-{data['message']}",
                           prior={"departing": leaving}, resulting={"candidate": uid,
                           "warning": choice["warning"], "over_limit": excess,
                           "volunteered": fill})

    try:
        a.save_queue_snapshot(audit=audit)
    except Exception:
        a.player_queue, a.waitlist_queue, a.ready_check = old, waiting, check
        a.bot.replacement = data
        a.bot.substitution_exception = prior_exception
        raise
    if accepted and check:
        a.ready_check = check
        a.cancel_ready_check()


async def respond(a, i, accepted, fill=False):
    async with offer_lock(a):
        data = current(a)
        if (not data or data.get("message") != i.message.id or i.user.id != data["choice"]["uid"]
                or i.guild is not None or data["until"] <= time.time()):
            raise Denied(STALE)
        if fill and not (accepted and data["choice"].get("fill")):
            raise Denied(STALE)
        if accepted:
            guild = a.bot.get_guild(data["guild"])
            await a.bot.staff_dashboard.authorize(guild, data["actor"], interaction=SimpleNamespace(
                guild_id=data["guild"], channel_id=data["channel"]))
            member = await guild.fetch_member(i.user.id)
            if member.bot or member.id != i.user.id:
                raise Denied(STALE)
            options = await shortlist(a, data["state"], data["leaving"])
            if data["choice"] not in actionable(options):
                raise Denied(STALE)
        async with a.result_lock, a.team_generation_lock, a.bot.queue_write_lock:
            validate(a, data["state"])
            if current(a) is not data or data["until"] <= time.time():
                raise Denied(STALE)
            commit(a, data, accepted, fill)
    if not accepted:
        return "Declined. Your waitlist position is unchanged."
    synced = await a.update_queue_message()
    if i.user.id in a.waitlist_queue:
        return "A complete lineup took priority. You kept a waitlist spot."
    if synced and a.ready_check and i.user.id in a.ready_check["players"]:
        return "Accepted. Confirm on the new ready check."
    if synced and a.coverage_blocked():
        return "Accepted. Waiting for a volunteer or another signup to complete both teams."
    return "Accepted. Check the signup panel for the next ready check."


class Reply(discord.ui.View):
    def __init__(self, app, timeout=None, choice=None):
        super().__init__(timeout=timeout)
        self.app = app
        if choice is not None:
            if not choice["role"]:
                self.join.label = "Join queue"
            if choice["fill"]:
                self.volunteer.label = f"Play {app.role_display_name(choice['fill'])}"
            else:
                self.remove_item(self.volunteer)

    async def finish(self, i, accepted, fill=False):
        await i.response.defer()
        try:
            text = await respond(self.app, i, accepted, fill)
        except Denied:
            return await i.followup.send(STALE, ephemeral=True)
        except (discord.HTTPException, psycopg.Error, OSError):
            return await i.followup.send("Unable to verify this response. Check the signup panel.", ephemeral=True)
        await i.edit_original_response(content=text, view=None)

    @discord.ui.button(label="Join game", style=discord.ButtonStyle.success, custom_id="pcl:sub:join")
    async def join(self, i, button):
        await self.finish(i, True)

    @discord.ui.button(label="Volunteer", style=discord.ButtonStyle.primary, custom_id="pcl:sub:fill")
    async def volunteer(self, i, button):
        await self.finish(i, True, fill=True)

    @discord.ui.button(label="Decline", custom_id="pcl:sub:decline")
    async def decline(self, i, button):
        await self.finish(i, False)


async def picker(page, i):
    a = page.app
    state = signature(a)
    validate(a, state)
    detail = Page(page.service, page.guild, page.actor, "Queue", parent=page.refresh)
    detail.embed = card(f"Game #{a.game_number} · Replace player",
                        "Choose who is leaving. The other nine stay registered.")
    pending = current(a)
    if pending.get("until", 0) > time.time():
        detail.embed.description = (f"Waiting for <@{pending['choice']['uid']}> to replace "
                                    f"<@{pending['leaving']}>. Offer expires <t:{int(pending['until'])}:R>.")
    else:
        detail.select("Who is leaving?", {uid: p["name"] for uid, p in a.player_queue.items()},
                      lambda j, uid: preview(page, j, state, int(uid)), 0)
    await detail.show(i)


def comparison(a, row, leaving):
    if row["fill"]:
        lane = f"Needs {a.role_display_name(row['fill'])}"
    elif row["role"]:
        lane = f"{a.role_display_name(row['role'])} gap {row['gap']:,}"
    else:
        lane = "No lane projection"
    return f"{lane} · {row['delta']:+,} PCL vs <@{leaving}>"


async def preview(page, i, state, leaving, offset=0):
    a = page.app
    reasons = []
    options = await shortlist(a, state, leaving, reasons)
    detail = Page(page.service, page.guild, page.actor, "Queue", parent=lambda j: picker(page, j))
    regular = next_regular(options)
    intro = f"Leaving <@{leaving}> · {a.player_queue[leaving]['rating']:,} PCL"
    if regular:
        heading = "Recommended" if fit(regular) == "Good fit" else "First in range"
        intro += f"\n**{heading} · #{regular['place']}**  <@{regular['uid']}>\n"
        intro += "Waitlist order decides among in-range players."
        if options[0] != regular:
            intro += " You can still invite earlier players."
        intro += "\n-# Good fit = lane gap and rating change both within 400. Lane limit 500."
    elif options:
        intro += "\nNo standard matchup. You can still send an invitation."
    else:
        intro += "\nNo eligible replacements left. Nobody has been removed."
    if reasons:
        intro += "\n-# " + " · ".join(reasons[:5])
    detail.embed = card(f"Game #{a.game_number} · Replace player", intro)

    async def confirm(j, choice):
        text = f"Invite <@{choice['uid']}> to replace <@{leaving}> in Game #{a.game_number}?\n"
        if choice["warning"]:
            text += "### ⚠️ Not recommended\n" + warning_text(a, choice) + "\n"
            text += f"{choice['delta']:+,} PCL vs <@{leaving}>."
            if choice["excess"]:
                text += " Only this lineup gets an exception."
        else:
            text += comparison(a, choice, leaving)
        text += f"\nUp to {duration(a)} seconds to reply. No change until acceptance."
        await detail.confirm(j, "offer", text, lambda k: invite(detail, k, state, leaving, choice),
                             choice["uid"], leaving)

    if options:
        offset = min(offset, ((len(options) - 1) // 5) * 5)
    for row in options[offset:offset + 5]:
        name = a.waitlist_queue[row["uid"]]["name"][:32]
        label = discord.utils.escape_markdown(name)
        title = f"**#{row['place']} · {label}**"
        if row["warning"]:
            title = "### ⚠️ Not recommended\n" + title
        else:
            title += f"  ·  {fit(row)}"
        body = title + "\n" + comparison(a, row, leaving)
        if row["warning"]:
            if row["role"] is None:
                if row["excess"]:
                    body += "\n" + warning_text(a, row)
                elif row["fill"]:
                    body += f"\nIf they volunteer, lane gap **{row['gap']:,}**."
                else:
                    body += "\nVolunteer or another signup needed."
            elif len(row["excess"]) == 1 and row["excess"][0][0] == row["role"]:
                body += f"\n**{row['gap'] - 500:,} over the 500 limit.**"
            else:
                body += "\n" + warning_text(a, row)
        enabled = row in actionable(options)
        detail.section(body, f"Invite {name}" if enabled else "Waiting",
                       lambda j, choice=row: confirm(j, choice))
        button = detail.context[-1].accessory
        button.disabled = not enabled
        if enabled:
            button.style = discord.ButtonStyle.danger if row["warning"] else discord.ButtonStyle.primary
    if offset:
        detail.button("Previous", lambda j: preview(page, j, state, leaving, offset - 5), 0)
    if offset + 5 < len(options):
        detail.button("Next", lambda j: preview(page, j, state, leaving, offset + 5), 0)
    await detail.show(i)
