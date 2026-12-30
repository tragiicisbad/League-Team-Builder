"""Queue and game adapters. Only the existing match services write competitive data."""
import asyncio
import logging
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import discord
import pcl_ui
from staff_dashboard_layout import note
import staff_dashboard_storage as store
from staff_dashboard_views import Denied


def rosters(blue, red):
    return tuple(tuple((p["discord_id"], p.get("assigned_role")) for p in team or ())
                 for team in (blue, red))


def snapshot(a):
    other = getattr(a, "other_game", None) or {}
    return (a.queue_message_id, a.queue_channel_id, a.active_queue_type, tuple(a.player_queue),
            tuple(a.waitlist_queue), a.queue_locked, (a.ready_check or {}).get("id"), a.queue_expire_at,
            a.last_teams_message_id, a.last_teams_channel_id, a.queue_test_mode,
            rosters(a.last_blue_team, a.last_red_team), id(a.captain_draft), getattr(a, "match_revision", 0),
            getattr(a, "game_number", 1), getattr(a, "last_match_history_message_id", None),
            getattr(a, "last_match_history_channel_id", None),
            other.get("game_number"), other.get("queue_type"), other.get("teams_message"), other.get("teams_channel"),
            other.get("history_message"), other.get("history_channel"), bool(other.get("committed_result")),
            other.get("revision"), rosters(other.get("blue"), other.get("red")))


def check(a, expected):
    if expected != snapshot(a):
        raise Denied("Queue or match changed. Refresh before continuing.")


def channel(page, cid):
    if cid:
        dest = page.service.bot.get_channel(cid)
        if dest and dest.guild.id == page.guild.id:
            return dest
    raise Denied("Original game channel unavailable.")


def mentions(ids):
    return " ".join(f"<@{uid}>" for uid in ids) or "—"


def open_diagnosis(a):
    if a.queue_message_id and getattr(a, "queue_snapshot_restored", False):
        return a.current_rescue()


def gap_details(a, diagnosis):
    blue, red, team_gap = diagnosis.plan[:3]
    affected, normal, audit = [], [], []
    for p, q in zip(blue, red):
        lane = p["assigned_role"]
        label = a.role_display_name(lane)
        x, y = p["role_ratings"][lane], q["role_ratings"][lane]
        gap = abs(x - y)
        if gap <= 500:
            normal.append(f"{label} {gap}")
            continue
        first, second = p["discord_id"], q["discord_id"]
        affected.append(f"{a.role_emoji(lane)} **{label} · {gap:,}**\n"
                        f"<@{first}> {x:,} vs <@{second}> {y:,}")
        audit.append(f"{lane} {first}/{second} +{gap - 500}")
    cap = diagnosis.cap
    lines = [f"**Game #{a.game_number} · Open Queue · Admin or Moderator**",
             f"**500 → {cap:,} (+{cap - 500:,})** · Smallest increase for these roles",
             *affected, f"Team totals differ by **{team_gap:,}** points."]
    if normal:
        lines.append("Other lane gaps · " + " · ".join(normal))
    if diagnosis.offers:
        lines.append("A volunteer plan is also available at the usual limit.")
    lines.append("This applies to the listed matchups for one game. A lineup change cancels "
                 "approval. Players see the change in the usual ready check. Approval is logged.")
    return "\n\n".join(lines), " · ".join(audit)[:300]


class QueueGapReview(discord.ui.LayoutView):
    """Only the private response can commit. The shared signup is never a staff panel."""
    module = "Queue"

    def __init__(self, a, i, diagnosis):
        super().__init__(timeout=90)
        self.app, self.guild, self.actor = a, i.guild, i.user.id
        self.channel, self.panel, self.number = i.channel_id, i.message.id, a.game_number
        self.diagnosis = diagnosis
        self.deadline = time.monotonic() + 90
        self.used = False
        self.reply = None
        text, self.reason = gap_details(a, diagnosis)
        accept = discord.ui.Button(label=f"Approve {diagnosis.cap:,} · Start ready check",
                                   style=discord.ButtonStyle.success)
        cancel = discord.ui.Button(label="Cancel")
        accept.callback = self.approve
        cancel.callback = self.cancel
        self.add_item(discord.ui.Container(
            discord.ui.TextDisplay("### Review lane gap\n" + text),
            discord.ui.Separator(),
            discord.ui.TextDisplay("All ten players still need to ready up. This review expires in 90 seconds."),
            discord.ui.ActionRow(accept, cancel), accent_colour=pcl_ui.AMBER))

    def current(self):
        a = self.app
        if (self.is_finished() or time.monotonic() >= self.deadline or not a.bot.is_ready()
                or self.panel != a.queue_message_id or self.channel != a.queue_channel_id
                or self.number != a.game_number or open_diagnosis(a) is not self.diagnosis
                or getattr(a.bot, "season_transition", False)):
            raise Denied("This review is no longer current. Check the latest signup in #queues.")

    async def guard(self, i):
        # Also called by the shared audit service after it reserves the operation.
        self.current()
        actor = await self.guild.fetch_member(self.actor)
        if actor.id != self.actor or not self.app.can_approve_open_gap(self.guild, actor):
            raise Denied("Only an Admin or Moderator can review and approve a lane gap.")
        self.current()

    async def claim(self, i):
        if (self.used or not self.reply or i.message.id != self.reply or i.user.id != self.actor
                or i.guild_id != self.guild.id or i.channel_id != self.channel):
            await i.response.send_message("Open your own review on the current signup.", ephemeral=True)
            return False
        self.used = True
        await i.response.defer()
        return True

    async def cancel(self, i):
        if await self.claim(i):
            self.stop()
            await i.edit_original_response(view=note("Cancelled. No lane gap approved."), allowed_mentions=pcl_ui.NONE)

    async def approve(self, i):
        if not await self.claim(i):
            return

        async def execute(j):
            if not await self.app.allow_open_gap(self.diagnosis, self.actor):
                raise Denied("Approval unavailable. Check the latest signup and ready check in #queues.")
            return f"Game #{self.number} · Approved {self.diagnosis.cap:,} for this lineup. Ready check started."

        try:
            self.current()
            await self.app.bot.staff_dashboard.mutate(
                i, self, f"lane gap {self.diagnosis.cap:,} · Game #{self.number}", execute,
                self.panel, f"Game #{self.number} · Limit 500", self.reason)
        except Denied as exc:
            await i.edit_original_response(view=note(str(exc)), allowed_mentions=pcl_ui.NONE)
        except Exception as exc:
            logging.warning("Queue gap approval interrupted (%s)", type(exc).__name__)
            await i.edit_original_response(view=note("Check the signup and staff log before retrying."),
                                           allowed_mentions=pcl_ui.NONE)
        finally:
            self.stop()


async def review_signup_gap(a, i):
    """A persistent queue button opens a new actor-bound, private review only."""
    await i.response.defer(ephemeral=True, thinking=True)
    diagnosis = open_diagnosis(a)
    if (not i.guild or i.guild_id != i.guild.id or i.guild.id != a.match_guild_id()
            or i.channel_id != a.queue_channel_id
            or not i.message or i.message.id != a.queue_message_id or i.message.author.id != a.bot.user.id
            or getattr(i.message, "webhook_id", None) or not diagnosis or not diagnosis.plan
            or not diagnosis.cap or diagnosis.cap <= 500):
        return await i.edit_original_response(content="No gap to review on this signup. Check #queues.")
    review = QueueGapReview(a, i, diagnosis)
    try:
        await review.guard(i)
    except Denied as exc:
        review.stop()
        return await i.edit_original_response(content=str(exc), allowed_mentions=pcl_ui.NONE)
    except discord.HTTPException:
        review.stop()
        return await i.edit_original_response(content="Could not verify your staff access. Try again.")
    message = await i.edit_original_response(view=review, allowed_mentions=pcl_ui.NONE)
    review.reply = message.id


async def gap_control(page, i, expected):
    a = page.app
    diagnosis = open_diagnosis(a)
    if not diagnosis:
        return
    if not diagnosis.plan or not diagnosis.cap or diagnosis.cap <= 500:
        page.embed.add_field(name="Open Queue", value="A wider gap alone cannot fill both teams. "
                             "Check the signup for volunteer options or wait for another player.")
        return
    cap, panel, number = diagnosis.cap, a.queue_message_id, a.game_number

    async def verify(j):
        actor = await page.guard(j)
        check(a, expected)
        channel(page, a.queue_channel_id)
        if not a.can_approve_open_gap(page.guild, actor) or open_diagnosis(a) is not diagnosis:
            raise Denied("The lineup or your access changed. Reopen Queue Diagnostics.")

    if not a.can_approve_open_gap(page.guild, await page.guard(i)):
        return
    check(a, expected)
    if open_diagnosis(a) is not diagnosis:
        raise Denied("The lineup changed. Refresh Queue to review it.")

    async def execute(j):
        await verify(j)
        if not await a.allow_open_gap(diagnosis, page.actor):
            raise Denied("Exception unavailable. Check the current signup before retrying.")
        return f"Game #{number} · Approved up to {cap:,} for the reviewed matchups only."

    async def review(j):
        await verify(j)
        preview, exceptions = gap_details(a, diagnosis)
        await page.confirm(j, f"lane gap {cap:,} · Game #{number}", preview, execute, target=panel,
                           previous=f"Game #{number} · Limit 500", reason=exceptions)

    page.section(f"**Open Queue · Game #{number}**\nSmallest lane limit for the current roles "
                 f"**500 → {cap:,}**. Review before applying.", "Review lane gap", review)


async def queue(page, i):
    a = page.app
    expected = snapshot(a)
    number = getattr(a, "game_number", 1)
    other = getattr(a, "other_game", None)
    panel = a.queue_message_id
    size = len(a.player_queue)
    waiting = list(a.waitlist_queue)
    mode = a.QUEUE_TYPES[a.active_queue_type]
    if panel:
        channel(page, a.queue_channel_id)
    ready = a.ready_check or {}
    confirmed = ready.get("confirmed", set())
    started = f"<t:{int(a.queue_started_at.timestamp())}:R>" if a.queue_started_at else "—"
    page.embed.description = (f"Game #{number} · {mode if panel else 'No queue'} · {'Locked' if a.queue_locked else 'Unlocked'}"
        f" · Test {a.queue_test_mode}\nStarted {started} · Ends {a.queue_expiration_text() or '—'}\n"
        f"Panel {panel or '—'} · Check {ready.get('id', 'inactive')}\n"
        f"**Active {size}/10**\n{mentions(a.player_queue)}\n**Waiting {len(waiting)}**\n{mentions(waiting[:15])}")
    if other:
        page.embed.add_field(name=f"Game #{other['game_number']} in progress",
                             value=f"Open Matches for its result post. Queue controls affect Game #{number} only.")
    if ready:
        page.embed.add_field(name=f"Confirmed {len(confirmed)}/10", value=mentions(confirmed))
        page.embed.add_field(name="Waiting for", value=mentions(uid for uid in a.player_queue if uid not in confirmed))
    if panel and a.active_queue_type == "captains":
        import draft_departure_ui
        draft_departure_ui.add(page)

    async def apply(j, action, value=None):
        if action in ("Refresh Draft Controls", "Resume Interrupted Draft"):
            draft = a.captain_draft
            if not draft:
                raise Denied("No active draft.")
            # Final confirmation acquires the team lock inside this mutex.
            async with draft.mutex:
                await page.guard(j)
                check(a, expected)
                if channel(page, a.queue_channel_id).id != draft.channel.id:
                    raise Denied("Draft channel changed.")
                if not await draft.repair(action == "Resume Interrupted Draft"):
                    raise Denied("Check the saved roster, deadline and message. Use Resume for a deleted post.")
                return "Draft controls restored. Picks, roles and confirmations preserved."
        async with a.result_lock, a.team_generation_lock:
            await page.guard(j)
            check(a, expected)
            if (a.ready_check or {}).get("passed"):
                raise Denied("Check completed. Wait for team generation.")
            if action == "Create":
                if a.player_queue or a.waitlist_queue:
                    raise Denied("Existing queue recovery in progress.")
                dest = discord.utils.get(page.guild.text_channels, name=a.GAMETIME_CHANNEL_NAME)
                if not dest or not await a.create_queue_message(dest, replace_existing=False, queue_type=value):
                    raise Denied("Check #queues and current signup.")
                return f"Created {a.QUEUE_TYPES[value]} in {dest.mention}"
            dest = channel(page, a.queue_channel_id)
            if action == "Clear":
                previous_game = a.last_teams_message_id
                await a.clear_5v5_queue_state_unlocked("Staff dashboard clear")
                if previous_game:
                    import staff_audit
                    await staff_audit.observed(page.guild.id, page.actor, "Matches", "Match cancelled",
                                               game=previous_game, key=j.id)
                await a.delete_queue_message()
                await a.update_queue_message()
                await a.ensure_queue_launcher(repost=True)
                return "Queue cleared"
            if action == "Repair Ready Check":
                await a.discover_expired_checks(dest)
                await a.retry_retirements(force=True)
                check(a, expected)
                if a.ready_check and not await a.repair_ready_check(a.ready_check, dest):
                    raise Denied("Check ended or unavailable. Refresh Queue Diagnostics.")
                return f"Checked ready panels. {len(getattr(page.service.bot, 'pending_ready_edits', {}))} still pending repair."
            if action == "Refresh Queue Panel":
                await a.update_queue_message(refresh_only=True)
                return "Queue panel updated"
            if a.last_teams_message_id or a.captain_draft or getattr(a, "pending_team_post", None):
                raise Denied("A draft or game is in progress.")
            if action == "Start ready check":
                await a.start_ready_check(dest)
                if not a.ready_check:
                    raise Denied("Check eligibility, ten-player roster and queue status.")
                return "Ready check active"
            if action == "Duration":
                seconds = a.parse_queue_duration(value)
                if not seconds or seconds <= 0:
                    raise Denied("Use a positive duration such as 30m or 2h.")
                expires = datetime.now() + timedelta(seconds=seconds)
                a.cancel_ready_check()
                a.queue_expire_at = expires
                a.restart_queue_expire_task()
            elif action == "Lock":
                a.cancel_ready_check()
                a.queue_locked = True
                a.stop_queue_expire_task()
            elif action == "Unlock":
                a.queue_locked = False
                a.touch_queue_activity()
                a.refill_active_queue_from_waitlist()
            await a.update_queue_message()
            return f"{action} applied · {a.queue_expiration_text() or 'No timer'}"

    async def request(j, action, value=None):
        await page.confirm(j, action, f"Game #{number} · {value or mode} · {size} active · {len(waiting)} waiting\n"
            f"Panel {panel or 'new'} · Lock or timer changes interrupt the current check."
            + (f"\nClear Game #{number} and refund its active bets." if action == "Clear" else ""),
            lambda k: apply(k, action, value), panel or value, mode)

    async def waitlist(j, n=0):
        from staff_dashboard_views import Page
        detail = Page(page.service, page.guild, page.actor, "Queue", parent=page.refresh)
        detail.embed.description = "\n".join(f"{k}. <@{uid}>" for k, uid in enumerate(waiting[n:n+20], n+1))
        if n:
            detail.button("Previous", lambda k: waitlist(k, n-20))
        if n+20 < len(waiting):
            detail.button("Next", lambda k: waitlist(k, n+20))
        await detail.show(j)

    if not panel and not a.queue_locked:
        page.select("Create queue", a.QUEUE_TYPES, lambda j, key: request(j, "Create", key), 0)
    if panel:
        try:
            data = await asyncio.to_thread(store.rows, """SELECT details::jsonb->>'Retained' retained
                FROM ticket_activity WHERE guild_id=%s AND title='Priority requeue completed'
                AND details::jsonb->>'Panel'=%s ORDER BY created_at DESC LIMIT 1""", page.guild.id, str(panel))
            if data:
                page.embed.add_field(name="Last priority recovery", value=f"{data[0]['retained']} retained")
        except Exception:
            page.embed.add_field(name="Priority history", value="⚪ unavailable")
        for label in ("Refresh Queue Panel", "Clear"):
            page.button(label, lambda j, label=label: request(j, label), 1)
        if not a.last_teams_message_id and not a.captain_draft and not getattr(a, "pending_team_post", None):
            action = "Unlock" if a.queue_locked else "Lock"
            page.button(action, lambda j: request(j, action), 1)
            if not a.queue_locked:
                page.form("Set duration", [("Duration", "30m")], lambda j, v: request(j, "Duration", v), 1)
                if not ready and size == 10 and not a.queue_test_mode and not open_diagnosis(a):
                    page.button("Start ready check", lambda j: request(j, "Start ready check"), 1)
    async def diagnostics(j):
        from staff_dashboard_views import Page
        check(a, expected)
        detail = Page(page.service, page.guild, page.actor, "Queue", parent=page.refresh)
        draft = a.captain_draft
        detail.embed = discord.Embed(title="Queue Diagnostics", color=0x16B8AD)
        detail.embed.description = (
            f"Game #{number} • {size} registered • {len(waiting)} waiting\n"
            f"Ready responses {len(confirmed)}/10 • Pending acknowledgements {len(ready.get('pending', []))}\n"
            f"Delivery {'uncertain • penalties suspended' if ready.get('uncertain') else 'no interruption recorded'}\n"
            f"Pending final edits {len(getattr(page.service.bot, 'pending_ready_edits', {}))}\n"
            f"Last snapshot write {getattr(page.service.bot, 'queue_write_ms', '—')} ms • "
            f"Persistence loop interval {getattr(page.service.bot, 'queue_tick_ms', '—')} ms")
        sync = getattr(a, "signup_sync", None)
        if sync:
            owner = "Held" if getattr(page.service.bot, "queue_owner", False) else "Unknown"
            status = ("Retry pending" if sync.failures else
                      "Verified" if sync.verified == sync.version() else "Awaiting verification")
            detail.embed.add_field(name="Signup delivery",
                value=f"{status} • {sync.failures} consecutive failures • Worker lock {owner}")
        if draft:
            detail.embed.add_field(name="Draft • " + ("Interrupted" if draft.interrupted else "Active"),
                value=f"{draft.turn} picks • {sum(map(len, draft.assignments))}/10 roles • {sum(draft.confirmed)}/2 confirmed")
        await gap_control(detail, j, expected)
        await detail.show(j)

    import queue_substitution
    if queue_substitution.available(a):
        async def replace(j):
            check(a, expected)
            await queue_substitution.picker(page, j)
        page.button("Replace player", replace, 3)
    page.button("Queue Diagnostics", diagnostics, 3)
    if panel:
        page.button("Repair Ready Check", lambda j: request(j, "Repair Ready Check"), 3)
    if panel and a.captain_draft:
        for label in ("Refresh Draft Controls", "Resume Interrupted Draft"):
            page.button(label, lambda j, label=label: request(j, label), 3)
    if waiting:
        page.button("Waitlist", waitlist, 2)
    import rematch_discord
    page.button("Rematches", lambda j: rematch_discord.manage(page, j), 2)
    for name in ("Matches", "Moderation", "Voice Management"):
        page.button(name, lambda j, name=name: page.service.open(j, page.guild, name), 2)
    await page.show(i)


def source(a, gid):
    game = a.riot.pending_game() if a.active_queue_type != "mayram" else None
    if game:
        state = game["snapshot"]
        teams = rosters(state["blue"], state["red"])
        if (state.get("guild_id") != gid or state.get("teams_message_id") != a.last_teams_message_id
                or state.get("channel_id") != a.last_teams_channel_id
                or teams != rosters(a.last_blue_team, a.last_red_team)):
            raise Denied("Tournament identity mismatch. Review the game before submitting a result.")
    return game


def reversible(a, last):
    return (last.get("match_id") and not last.get("rollback_started") and not a.queue_locked
            and not getattr(a, "other_game", None)
            and not (last.get("other") and (a.queue_message_id or a.player_queue or a.waitlist_queue))
            and not a.ready_check and not a.captain_draft and not a.last_teams_message_id
            and last.get("successor") == (a.queue_message_id, tuple(a.player_queue), tuple(a.waitlist_queue)))


def result_link(page, number, cid, mid):
    if cid and mid:
        link = f"https://discord.com/channels/{page.guild.id}/{cid}/{mid}"
        page.embed.add_field(name=f"Game #{number} · Result", value=f"[Open #match-history]({link})", inline=False)
    else:
        page.embed.add_field(name=f"Game #{number} · Result pending",
                             value="Check #match-history permissions and repair the post.")


def swap_control(page, expected, number, mid, cid, blue, red, *, row):
    a = page.app
    options = {}
    teams = ""
    for side, team in (("Blue", blue), ("Red", red)):
        teams += f"**{side}** {mentions(p['discord_id'] for p in team)}\n"
        for p in team:
            options[str(p["discord_id"])] = f"{side} · {p.get('assigned_role', '')} · {p['name']}"

    async def request(j, first, second):
        async def execute(k):
            async with a.result_lock:
                actor = await page.guard(k)
                check(a, expected)
                if mid == a.last_teams_message_id and (
                        a.team_generation_lock.locked() or (a.ready_check or {}).get("passed")
                        or source(a, page.guild.id)):
                    raise Denied("Team generation or tournament in progress.")
                dest = channel(page, cid)
                ctx = SimpleNamespace(guild=page.guild, author=actor, channel=dest, send=dest.send)
                if not await a.swap_players(ctx, first, second, react=False, match_id=mid):
                    raise Denied("Swap rejected. Check game state.")
                return f"Game #{number} · Swap applied"

        await page.confirm(j, "Swap", f"Game #{number} · Match {mid}\n{teams}"
                           f"**Swap** {options[first]} ↔ {options[second]}\nRefund this game's active bets.",
                           execute, mid, teams)

    page.select(f"Game #{number} · Swap two players · active bets refunded", options, request, row, count=2)


async def matches(page, i):
    a = page.app
    expected = snapshot(a)
    number = getattr(a, "game_number", 1)
    other = getattr(a, "other_game", None)
    mid = a.last_teams_message_id
    last = a.last_result_rollback or {}
    old = last.get("match_id")
    active = mid and a.last_blue_team and a.last_red_team and a.queue_locked
    if (active and last.get("last_teams_message_id") == mid) or (
            other and (other.get("committed_result") or last.get("last_teams_message_id") == other["teams_message"])):
        raise Denied("A result may have partially committed. Review before retrying.")
    origin = source(a, page.guild.id) if active else None
    label = f"Match {mid} · Manual" + (f" · Riot {origin['status']}" if origin else "")
    if active:
        channel(page, a.last_teams_channel_id)
        page.embed = a.build_teams_embed(title=label)
        page.embed.add_field(name=a.QUEUE_TYPES[a.active_queue_type],
                             value=f"#{mid} · Generated <t:{int(discord.utils.snowflake_time(mid).timestamp())}:R>")
    elif getattr(a, "pending_team_post", None):
        page.embed.description = (f"Game #{number} · Teams locked. The bot is checking #queues and will retry "
                                  "automatically. Check channel history permissions before clearing a played game.")
    elif a.captain_draft:
        page.embed = await a.captain_draft.embed()
        check(a, expected)
    elif other:
        page.embed.description = f"Game #{number} has no teams yet."
    else:
        page.embed.description = "No active match. Team generation follows the current ready check."
    if len(page.embed) < 5800 and len(page.embed.fields) < 25:
        page.embed.add_field(name="Latest regular result this process", value=(
            f"#{old} · {last.get('winner')}" if old else "Unavailable after restart or rollback"), inline=False)

    async def execute(j, action):
        async with a.result_lock:
            actor = await page.guard(j)
            check(a, expected)
            if a.team_generation_lock.locked() or (a.ready_check or {}).get("passed"):
                raise Denied("Team generation in progress.")
            dest = channel(page, last.get("queue_channel_id") if action == "Rollback" else a.queue_channel_id)
            ctx = SimpleNamespace(guild=page.guild, author=actor, channel=dest, send=dest.send)
            if action == "Generate":
                async with a.team_generation_lock:
                    check(a, expected)
                    await a.generate_teams(ctx)
                if not (a.ready_check or a.last_teams_message_id or a.captain_draft):
                    raise Denied("Unable to generate. Check the signup panel.")
                return "Check game channel for ready check, draft or teams"
            if action == "Rollback":
                if a.last_result_rollback is not last or not reversible(a, last):
                    raise Denied("Rollback unavailable after a new queue or restart.")
                if last.get("last_teams_channel_id"):
                    channel(page, last["last_teams_channel_id"])
                await a.rollback_latest(ctx)
                return f"Rolled back #{old}"
            raise Denied("Record the result on the match-history post.")

    async def request(j, action):
        text = (f"Reverse regular match #{old} and restore its teams, ratings, history and betting state."
                if action == "Rollback" else f"Generate teams for Game #{number}?")
        await page.confirm(j, action, text, lambda k: execute(k, action), old if action == "Rollback"
                           else a.queue_message_id)

    if active:
        if not origin and a.active_queue_type != "mayram":
            swap_control(page, expected, number, mid, a.last_teams_channel_id,
                         a.last_blue_team, a.last_red_team, row=0)
        result_link(page, number, a.last_match_history_channel_id, a.last_match_history_message_id)
    elif a.queue_message_id and not a.captain_draft and not a.queue_locked and len(a.player_queue) == 10:
        page.button("Generate teams", lambda j: request(j, "Generate"), 1)
    elif reversible(a, last):
        page.button("Rollback latest result", lambda j: request(j, "Rollback"), 1)
    if other:
        result_link(page, other["game_number"], other.get("history_channel"), other.get("history_message"))
        if other.get("blue") and other.get("red") and other["queue_type"] != "mayram":
            swap_control(page, expected, other["game_number"], other["teams_message"], other["teams_channel"],
                         other["blue"], other["red"], row=2)
    if active or other or getattr(a, "pending_results", None):
        async def repair(j):
            async with a.result_lock:
                await page.guard(j)
                check(a, expected)
                await a.flush_results(page.guild)
                check(a, expected)
                current_ok = not active or await a.sync_history(page.guild)
                other_ok = not other or await a.sync_history(page.guild, other=other)
                if not current_ok or not other_ok or a.pending_results:
                    raise Denied("Check bot View Channel, Send Messages and Read Message History in #match-history.")
            await page.service.open(j,page.guild,"Matches")
        page.button("Repair result posts" if active and other else "Repair result post", repair, 1)
    page.button("Queue", lambda j: page.service.open(j, page.guild, "Queue"), 1)
    await page.show(i)


def install(service):
    service.routes.update({"Queue": queue, "Open queue": queue, "Matches": matches})
