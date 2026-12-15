"""Requester-bound DM sessions for historical relationship recovery."""

import asyncio
from contextlib import suppress
import logging
import time

import discord
from discord.ext import commands

import database
import historical_identity_recovery as recovery
from player_analytics import NO_MENTIONS
from relationship_discord import safe, season_name


async def authorized(guild, uid):
    if guild.id != database.membership_guild_id():
        return False
    try:
        return (await guild.fetch_member(uid)).guild_permissions.administrator
    except discord.HTTPException:
        return False


def dashboard(a, page=0):
    n, k = a.counts, a.kinds
    total, eligible = n["rows"], n["eligible"]
    potential = eligible + n["potential"]

    def coverage(count):
        return f"{count / total:.1%}" if total else "N/A"

    embed = discord.Embed(title="📊 PCL Historical Match Recovery", color=discord.Color.teal(),
        description=f"**{total} saved results · {eligible} eligible** ({coverage(eligible)})\n"
        f"{n['native']} native · {n['snapshot']} tournament · {n['recovered']} recovered\n"
        f"{len(a.ready)} ready for approval · {n['potential']} potentially recoverable including ready\n"
        f"{n['partial']} partial or colliding · {n['unknown']} unidentified\n"
        f"Potential coverage **{coverage(potential)}** with distinct single candidates confirmed.")
    embed.add_field(name="Roster occurrences", inline=False, value=
        f"⚪ {k['linked'] + k['native']} linked · 🟢 {k['verified']} verified · {k['confirmed']} staff confirmed\n"
        f"🟡 {k['probable']} probable · 🟠 {k['ambiguous']} ambiguous · 🔴 {k['unresolved']} unresolved\n"
        f"{len(a.players)} distinct linked IDs · {len(a.aliases)} legacy aliases under review")
    embed.add_field(name="Excluded", inline=False, value=
        f"{n['duplicates']} extra copies · {n['conflict']} conflicting keys · {n['unsupported']} unsupported\n"
        f"{n['invalid']} invalid results · {n['incomplete']} incomplete · {n['stale']} stale mappings")
    for season, stats in list(a.seasons.items())[page*6:page*6+6]:
        embed.add_field(name=season_name(season), inline=False,
                        value=f"{stats['eligible']} eligible / {stats['rows']} saved · {stats['ready']} ready")
    embed.set_footer(text="Read-only snapshot · No historical results changed.")
    return embed


def slot_label(m, i):
    return f"{season_name(m.season)} #{m.number} · {safe(m.played)} · {'Blue' if i < 5 else 'Red'} {i%5+1}"


def preview_embed(a, plan, index):
    count = len(plan.slots)
    key, i = plan.slots[index]
    m = a.matches[key]
    change = count if plan.action == "apply" else -count if plan.action in ("undo", "revoke") else 0
    if plan.action == "undo":
        change += sum(a.matches[k].dormant for k, _ in plan.slots)
    current = a.counts["eligible"]
    embed = discord.Embed(title=f"⚠️ Preview · {plan.action}", color=discord.Color.orange(),
        description=f"{plan.batch or 'Scoped review'}\n**{count} affected matches** · Eligible {current} → {current+change}\n"
        "0 native IDs overwritten · 0 ratings or outcomes changed")
    if plan.action == "apply":
        people = [c.uid for match in a.ready for c in match.choices if c.kind != "native"]
        embed.description += f"\n{len(people)} roster links · {len(set(people))} distinct players"
    if plan.uid:
        embed.description += f"\nProposed player · {safe(a.registry[plan.uid])} (`{plan.uid}`)"
    if plan.note:
        embed.description += f"\nPrivate note · {safe(plan.note)}"
    if i is not None:
        c = m.choices[i]
        embed.add_field(name=slot_label(m, i), value=f"{safe(m.team[i].name)} · {c.kind} · {c.uid or 'No unique ID'}\n{c.evidence}")
    else:
        for j, c in enumerate(m.choices):
            if c.kind != "native":
                embed.add_field(name=f"{j+1} · {safe(m.team[j].name) if m.team else 'Inactive link'}", inline=False,
                                value=f"{c.uid} · {c.kind} · {c.actor or c.evidence}")
        embed.description += f"\n{season_name(m.season)} #{m.number} · {safe(m.played)}"
    remaining = max(0, int(plan.expires-time.monotonic()))
    embed.set_footer(text=f"Detail {index+1}/{count} · {remaining}s left · Cancel to leave unchanged")
    return embed


class Inputs(discord.ui.Modal):
    def __init__(self, view, title, fields, submit):
        super().__init__(title=title, timeout=recovery.TTL)
        self.panel, self.submit_action = view, submit
        for label, default, limit, required in fields:
            self.add_item(discord.ui.TextInput(label=label, default=default, max_length=limit, required=required))

    async def on_submit(self, interaction):
        await self.panel.dispatch(interaction, lambda: self.submit_action(*(c.value.strip() for c in self.children)))


class Session:
    def __init__(self, guild, uid, message):
        self.guild, self.uid, self.message = guild, uid, message
        self.lock = asyncio.Lock()
        self.current = self.audit = None

    async def run(self, function, *args):
        await self.message.edit(content="Checking historical results privately…", embed=None, view=None)
        task = asyncio.create_task(asyncio.to_thread(function, *args))
        start = time.monotonic()
        while not (await asyncio.wait([task], timeout=12))[0]:
            with suppress(discord.HTTPException):
                await self.message.edit(content=f"Still processing · {int(time.monotonic()-start)}s elapsed")
        return task.result()

    async def show(self, screen="audit", **kwargs):
        view = Panel(self)
        embed = await getattr(view, screen)(**kwargs)
        if self.current:
            self.current.stop()
        self.current = view
        await self.message.edit(content=None, embed=embed, view=view, allowed_mentions=NO_MENTIONS)

    async def refresh(self, target="audit", batch=None):
        self.audit = await self.run(recovery.audit_history)
        if target in ("apply", "undo"):
            if target == "apply" and not self.audit.ready:
                count = self.audit.counts["eligible"]
                return await self.show("notice", reason=f"Recovery preview · {count} eligible → {count} projected. "
                                       "No complete verified or staff-confirmed matches ready. Review !historyaudit.")
            plan = await asyncio.to_thread(recovery.preview, self.audit, self.uid, target, batch=batch)
            return await self.show("preview", plan=plan)
        await self.show(target)

    async def error(self, exc):
        if isinstance(exc, recovery.ReviewError):
            reason = str(exc)
        else:
            logging.warning("Historical review failed (%s)", type(exc).__name__)
            reason = "Review unavailable. Check !historyrecoverylog before retrying."
        await self.show("notice", reason=reason)


class Panel(discord.ui.View):
    def __init__(self, session):
        super().__init__(timeout=recovery.TTL)
        self.s, self.a = session, session.audit
        self.deadline = time.monotonic() + recovery.TTL

    async def dispatch(self, interaction, action, modal=False):
        if interaction.user.id != self.s.uid or interaction.guild is not None:
            return await interaction.response.send_message("Private review only.", ephemeral=True)
        if not modal:
            await interaction.response.defer()
        async with self.s.lock:
            if (self.s.current is not self or self.is_finished() or time.monotonic() >= self.deadline
                    or not await authorized(self.s.guild, self.s.uid)):
                send = interaction.response.send_message if modal else interaction.followup.send
                return await send("Unavailable or expired. Restart with !historyaudit.", ephemeral=True)
            if modal:
                return await interaction.response.send_modal(action())
            try:
                await action()
            except Exception as exc:
                await self.s.error(exc)

    async def on_timeout(self):
        async with self.s.lock:
            if self.s.current is self:
                with suppress(discord.HTTPException):
                    await self.s.message.edit(content="Private review expired.", embed=None, view=None)

    def button(self, label, action, *, modal=False, danger=False):
        b = discord.ui.Button(label=label, style=discord.ButtonStyle.danger if danger else discord.ButtonStyle.secondary)
        b.callback = lambda interaction: self.dispatch(interaction, action, modal)
        self.add_item(b)

    def pages(self, i, count, go, prefix=""):
        if i:
            self.button(prefix+"Previous", lambda: go(i-1))
        if i+1 < count:
            self.button(prefix+"Next", lambda: go(i+1))
        if count > 8:
            async def jump(value):
                if not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= count:
                    raise recovery.ReviewError("Invalid page.")
                await go(int(value)-1)
            self.button(prefix+"Jump", lambda: Inputs(self, "Go to detail", [
                (f"Number 1–{count}", None, 9, True)], jump), modal=True)

    async def notice(self, reason):
        self.button("Refresh Audit", self.s.refresh)
        return discord.Embed(title="Historical review", description=reason)

    async def audit(self, page=0):
        for label, mode in (("Review Candidates", "candidate"), ("Review Ambiguous", "ambiguous"),
                            ("Review Unresolved", "unresolved")):
            self.button(label, lambda mode=mode: self.s.show("review", mode=mode))
        self.button("Preview Recovery", lambda: self.s.refresh("apply"))
        self.button("Recovery History", lambda: self.s.show("history"))
        self.button("Refresh Audit", self.s.refresh)
        self.pages(page, (len(self.a.seasons)+5)//6, lambda p: self.s.show(page=p))
        return dashboard(self.a, page)

    async def review(self, mode, page=0, index=0, group=False, candidate_page=0):
        groups = [(k, v) for k, v in self.a.groups.items() if k[2].kind == mode or
                  (mode == "candidate" and k[2].kind in ("probable", "verified", "confirmed"))]
        if not groups:
            return await self.notice("No occurrences in this category.")
        (season, name, c), entries = groups[page]
        key, i = entries[index]
        m = self.a.matches[key]
        times = sorted(self.a.matches[k].played for k, _ in entries)
        scope = entries if group else [entries[index]]
        embed = discord.Embed(title=f"🔍 {safe(name)} · {c.kind}", description=
            f"{slot_label(m, i)}\n{c.evidence} · {c.actor or ''}\n"
            f"{len(entries)} occurrences with this evidence · {safe(times[0])} to {safe(times[-1])}\n"
            f"**Selected scope · {len(scope)} occurrence(s)**")
        ids = sorted(set(c.candidates) | ({c.uid} if c.uid else set()))
        embed.add_field(name="Candidates · verify independently", value="\n".join(
            f"{safe(self.a.registry.get(uid, 'Historical'))} · `{uid}`" for uid in ids[candidate_page*7:candidate_page*7+7]) or "No suggestion")
        embed.set_footer(text=f"Group {page+1}/{len(groups)} · Occurrence {index+1}/{len(entries)} · Next skips")

        async def propose(action, uid=None, note=""):
            plan = await asyncio.to_thread(recovery.preview, self.a, self.s.uid, action, slots=scope, uid=uid, note=note)
            await self.s.show("preview", plan=plan)

        def form(default=None):
            return Inputs(self, "Review player identity", [
                ("Registered Discord ID", str(default) if default else None, 19, True),
                ("Private supporting note", None, 300, False)],
                lambda value, note: propose("confirm", recovery.discord_id(value), note))

        if c.uid:
            self.button("Confirm Identity", lambda: form(c.uid), modal=True)
        if c.candidates or c.uid:
            self.button("Reject Candidate" if c.uid else "Reject Candidates", lambda: propose("reject"))
        self.button("Select Different Player", form, modal=True)
        if page + 1 < len(groups):
            self.button("Skip", lambda: self.s.show("review", mode=mode, page=page+1))
        self.button("Mark Unresolved", lambda: propose("unresolved"))
        if len(entries) > 1 and c.kind == "probable" and len({k for k, _ in entries}) == len(entries):
            self.button("Single Match" if group else "Select Season Group",
                        lambda: self.s.show("review", mode=mode, page=page, index=index, group=not group))
        self.pages(candidate_page, (len(ids)+6)//7, lambda p: self.s.show(
            "review", mode=mode, page=page, index=index, group=group, candidate_page=p), "Candidate ")
        self.pages(index, len(entries), lambda p: self.s.show("review", mode=mode, page=page, index=p), "Match ")
        self.pages(page, len(groups), lambda p: self.s.show("review", mode=mode, page=p))
        self.button("Dashboard", self.s.show)
        return embed

    async def preview(self, plan, index=0):
        self.pages(index, len(plan.slots), lambda p: self.s.show("preview", plan=plan, index=p), "Details ")
        if plan.action == "undo" and not self.a.matches[plan.slots[index][0]].dormant:
            async def revoke(value):
                if value not in map(str, range(1, 11)):
                    raise recovery.ReviewError("Choose a displayed roster slot.")
                sub = recovery.preview(self.a, self.s.uid, "revoke", slots=[(plan.slots[index][0], int(value)-1)])
                await self.s.show("preview", plan=sub)
            self.button("Revoke One Link", lambda: Inputs(self, "Preview single revocation",
                        [("Displayed slot number", None, 2, True)], revoke), modal=True)

        async def apply(challenge=""):
            await self.s.run(recovery.commit, plan, self.s.uid, challenge)
            await self.s.show("notice", reason=f"Saved · {plan.action} · {len(plan.slots)} matches "
                              f"{plan.batch or ''}\nRefresh to review coverage or preview recovery.")

        label = {"apply": "Confirm Recovery", "confirm": "Save Identity", "undo": "Confirm Undo",
                 "reject": "Confirm Rejection", "revoke": "Confirm Revocation",
                 "unresolved": "Save Unresolved"}[plan.action]
        if plan.large:
            self.button(label, lambda: Inputs(self, "Large batch confirmation",
                        [(f"Type CONFIRM {len(plan.slots)}", None, 24, True)], apply), modal=True, danger=True)
        else:
            self.button(label, apply, danger=True)
        self.button("Cancel", self.s.show)
        return await asyncio.to_thread(preview_embed, self.a, plan, index)

    async def history(self, page=0, index=0):
        if not self.a.history:
            return await self.notice("No recorded recovery activity.")
        event, date, actor, action, batch, count = self.a.history[page]
        note, target, detail = await asyncio.to_thread(recovery.event_detail, event, index)
        embed = discord.Embed(title=f"Recovery history · {action}", description=
            f"{date:%Y-%m-%d %H:%M %Z} · Staff `{actor}`\n{batch or 'Manual decision'} · {count} matches\n"
            f"{season_name(detail['season'])} #{detail['number']} · {target or ''}\n{safe(note)}")
        for j, uid, kind, approver, evidence in detail["links"]:
            embed.add_field(name=f"Slot {j+1} · {uid or 'Unknown'} · {kind}",
                            value=f"{evidence} · {approver or actor}", inline=False)
        embed.set_footer(text=f"Event {page+1}/{len(self.a.history)} · Match {index+1}/{count}")
        if action == "apply":
            self.button("Preview Undo", lambda: self.s.refresh("undo", batch))
        self.pages(index, count, lambda i: self.s.show("history", page=page, index=i), "Match ")
        self.pages(page, len(self.a.history), lambda p: self.s.show("history", page=p))
        self.button("Dashboard", self.s.show)
        return embed


def register_history(bot):
    @bot.command(name="historyaudit", aliases=["historyrecover", "historyrecoverylog", "historyundo"])
    @commands.guild_only()
    @commands.has_guild_permissions(administrator=True)
    async def history(ctx, batch_id: str = ""):
        if not await authorized(ctx.guild, ctx.author.id):
            return await ctx.send("Private review requires the configured PCL guild and Administrator access.")
        try:
            message = await ctx.author.send("Starting private history review…")
        except discord.HTTPException:
            return await ctx.send("Private delivery unavailable. Enable direct messages and retry.")
        session = Session(ctx.guild, ctx.author.id, message)
        target = {"historyrecover": "apply", "historyundo": "undo",
                  "historyrecoverylog": "history"}.get(ctx.invoked_with.lower(), "audit")
        try:
            await session.refresh(target, batch_id.upper())
        except Exception as exc:
            await session.error(exc)
