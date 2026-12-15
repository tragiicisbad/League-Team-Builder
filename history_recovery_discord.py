"""Requester-bound DM sessions for historical relationship recovery."""

import pcl_ui
import asyncio
from collections import Counter
from dataclasses import replace
from contextlib import suppress
import logging
import time

import discord
from discord.ext import commands

import database
from pcl_roles import ADMIN_ROLE_NAME
import historical_identity_recovery as recovery
from player_analytics import NO_MENTIONS
from relationship_discord import safe, season_name


async def authorized(guild, uid):
    if guild is None or guild.id != database.membership_guild_id():
        return False
    try:
        member = await guild.fetch_member(uid)
        return (getattr(guild, "owner_id", None) == uid or member.guild_permissions.administrator or
                any(role.name == ADMIN_ROLE_NAME for role in getattr(member, "roles", ())))
    except discord.HTTPException:
        return False


def progress(a):
    done = a.completed | {(season, name, c.uid) for season, name, c in a.groups
                          if c.kind in ("verified", "confirmed")}
    pending = sum(c.kind not in ("confirmed", "verified") for _, _, c in a.groups)
    return len(done), len(done) + pending


def dashboard(a, page=0):
    n, k = a.counts, a.kinds
    total, eligible = n["rows"], n["eligible"]
    done, groups = progress(a)
    kinds = Counter(c.kind for _, _, c in a.groups)
    fill = 10 * done // groups if groups else 0
    embed = discord.Embed(title="📊 PCL Historical Match Recovery", color=discord.Color.teal(),
        description=f"**{eligible}/{total} eligible matches** · {n['potential']} potentially recoverable\n"
        f"Potential coverage · {(eligible+n['potential']) / total:.1%}" if total else "No saved results.")
    embed.description += (f"\n{n['native']} native · {n['snapshot']} tournament · {n['recovered']} recovered"
                          f" · {n['partial']} partial · {n['unknown']} unidentified")
    embed.add_field(name="Identity review", inline=False, value=
        f"{sum(k.values())} roster appearances · {len(a.aliases)} aliases under review\n"
        f"🟢 {kinds['verified']} verified · 🟡 {kinds['probable']} recommended groups\n"
        f"🟠 {kinds['ambiguous']} need review · 🔴 {kinds['unresolved']} unmatched · {kinds['held']} held")
    embed.add_field(name=f"{done}/{groups} identity groups resolved", inline=False,
        value=f"{'█'*fill}{'░'*(10-fill)} {done*100//max(1,groups)}% · {len(a.ready)} complete matches ready for recovery")
    embed.add_field(name="Excluded", inline=False, value=
        f"{n['duplicates']} extra copies · {n['conflict']} conflicting keys · {n['unsupported']} unsupported\n"
        f"{n['invalid']} invalid results · {n['incomplete']} incomplete · {n['stale']} stale mappings")
    for season, stats in list(a.seasons.items())[page*6:page*6+6]:
        embed.add_field(name=season_name(season), inline=False,
                        value=f"{stats['eligible']} eligible / {stats['rows']} saved · {stats['ready']} ready")
    embed.set_footer(text="Read-only snapshot · No historical results changed.")
    return embed


def account(a, uid):
    if not uid:
        return "No unique match"
    if uid in a.directory:
        return f"<@{uid}> · {safe(a.directory[uid][1][0])}"
    return f"<@{uid}> · {safe(a.registry.get(uid, 'Historical'))} (registration)"


def member_directory(guild):
    return {m.id: (m.bot, tuple(dict.fromkeys(n for n in
            (m.display_name, m.name, m.global_name, m.nick) if n)))
            for m in getattr(guild, "members", ())}


def browse(a, query="", absent=False):
    text = recovery.alias_key(query)
    return sorted((uid for uid, name in a.registry.items()
                   if (uid not in a.directory) == absent and recovery.selectable(a, uid)
                   and any(text in recovery.alias_key(n) for n in (name, *a.directory.get(uid, (False, ()))[1]))),
                  key=lambda uid: (a.registry[uid].casefold(), uid))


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
        done, total = progress(a)
        rows = a.counts["rows"]
        embed.description += (f"\n{done}/{total} groups resolved · {len(a.ready)}/{rows} matches ready"
                              f"\nCoverage {current/rows:.1%} → {(current+change)/rows:.1%}"
                              f" · {total-done} groups outstanding · 0 season statistics changed")
        people = [c.uid for match in a.ready for c in match.choices if c.kind != "native"]
        resolved = sum(a.kinds[k] for k in ("native", "linked", "verified", "confirmed"))
        embed.description += (f"\n{resolved}/{sum(a.kinds.values())} appearances resolved"
                              f" · {len(people)} new links · {len(set(people))} distinct players")
        if any(c.kind == "confirmed" and c.actor == c.uid for match in a.ready for c in match.choices):
            embed.description += "\nIncludes administrator self-confirmations."
    if plan.uid:
        embed.description += f"\nProposed player · {account(a, plan.uid)}"
    if plan.uid == plan.actor:
        embed.description += "\n**Self-confirmation**"
    if plan.note:
        embed.description += f"\nPrivate note · {safe(plan.note)}"
    if i is not None:
        c = m.choices[i]
        embed.add_field(name=slot_label(m, i), value=f"{safe(m.team[i].name)} · {c.kind} · {account(a, c.uid)}\n{c.evidence}")
    else:
        for j, c in enumerate(m.choices):
            if c.kind != "native":
                embed.add_field(name=f"{j+1} · {safe(m.team[j].name) if m.team else 'Inactive link'}", inline=False,
                                value=f"{account(a, c.uid)} · {c.kind} · {c.actor or c.evidence}")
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


class GuildPicker(pcl_ui.View):
    """Optional guild bridge. Only the authorized requester sees the member select."""

    def __init__(self, panel, slots):
        super().__init__(timeout=90)
        self.panel, self.slots = panel, slots

    async def allowed(self, interaction):
        session = self.panel.s
        return (interaction.guild_id == session.guild.id and interaction.user.id == session.uid
                and session.current is self.panel and not self.panel.is_finished()
                and time.monotonic() < self.panel.deadline and await authorized(session.guild, session.uid))

    @discord.ui.button(label="Open private player search")
    async def open_picker(self, interaction, button):
        await interaction.response.defer(ephemeral=True)
        if not await self.allowed(interaction):
            return await interaction.followup.send("Private or expired.", ephemeral=True)
        view = pcl_ui.View(timeout=90)
        select = discord.ui.UserSelect(placeholder="Choose a registered server member")

        async def choose(click):
            await click.response.defer(ephemeral=True)
            async with self.panel.s.lock:
                if not await self.allowed(click):
                    return await click.followup.send("Private or expired.", ephemeral=True)
                try:
                    await self.panel.choose_player(self.slots, select.values[0].id)
                except (recovery.ReviewError, discord.HTTPException):
                    return await click.followup.send("Select an eligible registered member.", ephemeral=True)
                view.stop()
                self.stop()
                await click.followup.send("Review the correction in your DM.", ephemeral=True)
        select.callback = choose
        view.add_item(select)
        await interaction.followup.send(ephemeral=True, **pcl_ui.card(content='Search server members',
            view=view))


class Session:
    def __init__(self, guild, uid, message, channel=None):
        self.channel = channel
        self.guild, self.uid, self.message = guild, uid, message
        self.lock = asyncio.Lock()
        self.current = self.audit = None

    async def run(self, function, *args):
        await self.message.edit(**pcl_ui.card(content='Checking historical results privately…',
            edit=True))
        task = asyncio.create_task(asyncio.to_thread(function, *args))
        start = time.monotonic()
        while not (await asyncio.wait([task], timeout=12))[0]:
            with suppress(discord.HTTPException):
                await self.message.edit(**pcl_ui.card(content=f"Still processing · {int(time.monotonic()-start)}s elapsed", edit=True))
        return task.result()

    async def show(self, screen="audit", **kwargs):
        view = Panel(self)
        embed = await getattr(view, screen)(**kwargs)
        if self.current:
            self.current.stop()
        self.current = view
        await self.message.edit(**pcl_ui.card(embed=embed,
            view=view,
            allowed_mentions=NO_MENTIONS,
            edit=True))

    async def refresh(self, target="audit", batch=None):
        if getattr(self.guild, "chunked", True) is False:
            await self.guild.chunk(cache=True)
            if not self.guild.chunked:
                raise recovery.ReviewError("Member list incomplete. Check the server members intent and retry.")
        self.audit = await self.run(recovery.audit_history, member_directory(self.guild))
        if target in ("apply", "undo"):
            if target == "apply" and not self.audit.ready:
                count = self.audit.counts["eligible"]
                return await self.show("notice", reason=f"Recovery preview · {count} eligible → {count} projected. "
                                       "No complete verified or staff-confirmed matches ready. Review !historyaudit.")
            plan = await asyncio.to_thread(recovery.preview, self.audit, self.uid, target, batch=batch)
            return await self.show("preview", plan=plan)
        await self.show(target)

    async def save(self, plan, challenge=""):
        loop = asyncio.get_running_loop()
        directory = member_directory(self.guild)

        async def validate(actor):
            return await authorized(self.guild, actor) and directory == member_directory(self.guild)

        def authorize(actor):
            pending = asyncio.run_coroutine_threadsafe(validate(actor), loop)
            try:
                return pending.result(timeout=5)
            except TimeoutError:
                pending.cancel()
                return False

        def write():
            recovery.commit(plan, self.uid, challenge, directory, authorize=authorize)

        await self.run(write)

    async def error(self, exc):
        if isinstance(exc, recovery.ReviewError):
            reason = str(exc)
        else:
            logging.warning("Historical review failed (%s)", type(exc).__name__)
            reason = "Review unavailable. Check !historyrecoverylog before retrying."
        await self.show("notice", reason=reason)


class Panel(pcl_ui.View):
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
                    await self.s.message.edit(**pcl_ui.card(content='Private review expired.',
                        edit=True))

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

    def menu(self, label, options, choose, multiple=False):
        select = discord.ui.Select(placeholder=label, options=options,
                                   min_values=0 if multiple else 1,
                                   max_values=len(options) if multiple else 1)
        select.callback = lambda interaction: self.dispatch(interaction, lambda: choose(select.values))
        self.add_item(select)

    async def audit(self, page=0):
        for label, mode in (("Quick Review", "probable"), ("Review Suggestions", "probable"),
                            ("Verified Matches", "verified"), ("Needs Review", "ambiguous"),
                            ("Unmatched Players", "unresolved"), ("Reviewed", "confirmed"), ("Held Suggestions", "held")):
            self.button(label, lambda mode=mode: self.s.show("review", mode=mode))
        self.button("Prepare Verified Matches", lambda: self.s.refresh("apply"))
        self.button("Preview Recovery", lambda: self.s.refresh("apply"))
        self.button("Recovery History", lambda: self.s.show("history"))
        self.button("Refresh Audit", self.s.refresh)
        self.pages(page, (len(self.a.seasons)+5)//6, lambda p: self.s.show(page=p))
        return dashboard(self.a, page)

    async def review(self, mode="probable", page=0, excluded=(), feedback=""):
        actor = self.s.uid
        groups = [g for g in self.a.groups if g[2].kind == mode]
        groups.sort(key=lambda g: (-len(self.a.groups[g]), g[0], g[1]))
        titles = {"probable": "Quick Review", "ambiguous": "Needs Review", "verified": "Verified",
                  "unresolved": "Unmatched", "held": "Held Suggestions", "confirmed": "Reviewed"}
        page = min(page, max(0, (len(groups)-1)//10))
        visible = groups[page*10:page*10+10]
        done, total = progress(self.a)
        embed = discord.Embed(title=f"🔍 {titles[mode]} · {done}/{total} resolved",
            description=feedback or "Select a group for evidence, corrections and match details.",
            color=discord.Color.teal())
        options, eligible = [], []
        for pos, g in enumerate(visible):
            season, name, c = g
            state = ("Self-confirmation · " if c.uid == actor else "") + c.evidence
            mark = "🔎"
            option = discord.SelectOption(label=f"{pos+1}. {safe(name)} · {len(self.a.groups[g])}", value=str(pos))
            options.append(option)
            if mode == "probable":
                mark = "☐" if pos in excluded else "☑"
                eligible.append(discord.SelectOption(label=option.label, value=str(pos), default=pos in excluded))
            embed.add_field(name=f"{mark} {pos+1}. {safe(name)} · {len(self.a.groups[g])} appearances",
                            value=f"{account(self.a, c.uid)}\n{season_name(season)} · {state}", inline=False)
        if options:
            self.menu("View Details / Change Player", options, lambda values: self.s.show(
                "details", group=visible[int(values[0])], page=page, excluded=excluded))
        if eligible:
            self.menu("Exclude suggestions · clear to select all", eligible, lambda values: self.s.show(
                "review", mode=mode, page=page, excluded=tuple(map(int, values))), multiple=True)
            selections = tuple((visible[int(o.value)], int(o.value) not in excluded) for o in eligible)
            self.button("Approve Page" if any(v for _, v in selections) else "Hold Page",
                        lambda: self.s.show("attest", selections=selections, page=page, excluded=excluded))
        elif mode == "probable":
            embed.description += "\nNo remaining recommendations you can approve. Check exceptions and preview ready games."
            self.button("Needs Review", lambda: self.s.show("review", mode="ambiguous"))
            self.button("Unmatched", lambda: self.s.show("review", mode="unresolved"))
            self.button("Held Suggestions", lambda: self.s.show("review", mode="held"))
        elif not visible:
            embed.description += "\nNo groups in this category."
        pages = max(1, (len(groups)+9)//10)
        embed.set_footer(text=f"Page {page+1}/{pages} · {len(groups)} groups · Holds saved on page confirmation")
        self.pages(page, pages, lambda p: self.s.show("review", mode=mode, page=p))
        self.button("Preview Recovery", lambda: self.s.refresh("apply"))
        self.button("Dashboard", self.s.show)
        return embed

    async def attest(self, selections, page, excluded):
        plan = await asyncio.to_thread(recovery.page_preview, self.a, self.s.uid, selections)
        selected = [g for g, enabled in selections if enabled]
        count = sum(len(self.a.groups[g]) for g in selected)
        embed = discord.Embed(title="Confirm reviewed suggestions", color=discord.Color.orange(),
            description=f"{len(selected)} groups · {count} appearances · {len(plan.slots)-count} held\n"
                        "I reviewed the checked identities and their scope. Recovery is a separate step.")
        if any(g[2].uid == self.s.uid for g in selected):
            embed.description += "\n**Includes your own historical identity · self-confirmation**"
        for (season, name, c), enabled in selections:
            embed.add_field(name=f"{'☑' if enabled else 'Hold'} {safe(name)} · {season_name(season)}",
                            value=f"{account(self.a, c.uid)} · {len(self.a.groups[season,name,c])} appearances", inline=False)

        async def save():
            before = len(self.a.ready)
            await self.s.save(plan, "reviewed page")
            self.s.audit = await self.s.run(recovery.audit_history, member_directory(self.s.guild))
            delta = len(self.s.audit.ready)-before
            await self.s.show("review", page=page, feedback=f"{len(selected)} groups approved · "
                              f"{len(selections)-len(selected)} held · {delta:+} complete matches ready")
        self.button(f"I reviewed · Save {len(plan.slots)} appearances", save, danger=True)
        self.button("Back", lambda: self.s.show("review", page=page, excluded=excluded))
        return embed

    async def details(self, group, page=0, excluded=(), index=0):
        season, name, c = group
        entries = self.a.groups[group]
        key, i = entries[index]
        m = self.a.matches[key]
        times = [self.a.matches[k].played for k, _ in entries]
        embed = discord.Embed(title=f"🔍 {safe(name)} · {len(entries)} appearances",
            description=f"{account(self.a, c.uid)}\n{c.evidence}\n{slot_label(m, i)}\n"
                        f"{safe(min(times))} to {safe(max(times))}")
        if c.actor:
            embed.description += f"\nReviewed by <@{c.actor}>"
        if c.candidates:
            embed.add_field(name="Possible accounts", value="\n".join(account(self.a, u) for u in c.candidates[:6]))
        if c.uid:
            aliases = sorted({n for _, n, other in self.a.groups if other.uid == c.uid})
            embed.add_field(name="Related aliases", value=", ".join(map(safe, aliases[:8])) or "None")
        embed.set_footer(text=f"Match {index+1}/{len(entries)} · Changes default to this occurrence")
        single = (entries[index],)

        async def propose(action, uid=None, slots=single):
            plan = recovery.preview(self.a, self.s.uid, action, slots=slots, uid=uid)
            await self.s.show("preview", plan=plan)

        if c.kind in ("probable", "held"):
            self.button("Confirm Identity", lambda: propose("confirm", c.uid, entries))
        if c.kind != "verified":
            self.button("Change Player", lambda: self.s.show("picker", slots=single))
            if recovery.group_editable(c) and len(entries) > 1:
                self.button("Change Whole Group", lambda: self.s.show("picker", slots=tuple(entries)))
            self.button("Reject Candidate", lambda: propose("reject"))
            self.button("Mark Unresolved", lambda: propose("unresolved"))
        self.pages(index, len(entries), lambda p: self.s.show("details", group=group, page=page,
                                                               excluded=excluded, index=p), "Match ")
        self.button("Back", lambda: self.s.show("review", mode=c.kind, page=page, excluded=excluded))
        self.button("Dashboard", self.s.show)
        return embed

    async def picker(self, slots, query="", absent=False, page=0):
        ids = browse(self.a, query, absent)
        shown = ids[page*10:page*10+10]
        key, i = slots[0]
        embed = discord.Embed(title=f"Change player · {safe(self.a.matches[key].team[i].name)}",
            description=f"{len(slots)} appearances · {len(ids)} {'historical registrations' if absent else 'members'}")
        for uid in shown:
            embed.add_field(name=safe(self.a.registry[uid]), value=account(self.a, uid), inline=False)

        async def choose(values):
            uid = shown[int(values[0])]
            await self.choose_player(slots, uid, absent)

        if shown:
            self.menu("Select registered player", [discord.SelectOption(
                label=f"{j+1}. {safe(self.a.registry[u])}", value=str(j),
                description=(safe(self.a.directory[u][1][0]) if u in self.a.directory else "Historical")+
                            f" · …{str(u)[-6:]}") for j,u in enumerate(shown)], choose)
        if self.s.channel:
            async def open_server():
                await self.s.channel.send(delete_after=90, **pcl_ui.card(content="**Staff tools** • Member search", view=GuildPicker(self, slots),
                    allowed_mentions=NO_MENTIONS))
                await self.s.message.edit(**pcl_ui.card(content="Open private player search in the original channel within 90 seconds.", edit=True))
            self.button("Post search button in server", open_server)
        self.button("Search by name", lambda: Inputs(self, "Find registration",
            [("Part of a name", query or None, 64, False)],
            lambda value: self.s.show("picker", slots=slots, query=value, absent=absent)), modal=True)
        self.button("Current Members" if absent else "Historical Registrations",
                    lambda: self.s.show("picker", slots=slots, absent=not absent))
        self.pages(page, (len(ids)+9)//10, lambda p: self.s.show(
            "picker", slots=slots, query=query, absent=absent, page=p))
        self.button("Dashboard", self.s.show)
        return embed

    async def choose_player(self, slots, uid, absent=False):
        try:
            member = await self.s.guild.fetch_member(uid)
        except discord.NotFound:
            if not absent:
                raise recovery.ReviewError("Player left. Refresh and use historical registrations.")
        else:
            if member.bot or member.guild.id != self.s.guild.id or member.id != uid:
                raise recovery.ReviewError("Choose a registered human member of this server.")
        plan = recovery.preview(self.a, self.s.uid, "confirm", slots=slots, uid=uid)
        await self.s.show("preview", plan=plan)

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
            await self.s.save(plan, challenge)
            if plan.action in ("confirm", "reject", "unresolved"):
                self.s.audit = await self.s.run(recovery.audit_history, member_directory(self.s.guild))
                return await self.s.show("review", feedback="Decision saved. Continue review.")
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
        if plan.action == "apply":
            self.button("Review Exceptions", self.s.show)
        if plan.action == "confirm":
            async def note(value):
                await self.s.show("preview", plan=replace(plan, note=value), index=index)
            self.button("Add Evidence", lambda: Inputs(self, "Private supporting evidence",
                        [("Review note", plan.note or None, 300, True)], note), modal=True)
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
        if decision := detail.get("decision"):
            embed.description += (f"\n{decision[0]} · {account(self.a, decision[1])}"
                                  f"\n{safe(detail['alias'])} · {detail['appearances']} appearances")
            if detail["self_confirmation"]:
                embed.description += "\n**Self-confirmation · Yes**"
        if detail.get("self_links"):
            embed.description += "\nIncludes self-confirmed identities."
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


async def recovery_access(ctx):
    return await authorized(ctx.guild, ctx.author.id)


def register_history(bot):
    @bot.command(name="historyaudit", aliases=["historyrecover", "historyrecoverylog", "historyundo"])
    @commands.guild_only()
    @commands.check(recovery_access)
    async def history(ctx, batch_id: str = ""):
        if not await authorized(ctx.guild, ctx.author.id):
            return await ctx.send("Private review requires PCL owner, Administrator or Admin role access.")
        try:
            message = await ctx.author.send("Starting private history review…")
        except discord.HTTPException:
            return await ctx.send("Private delivery unavailable. Enable direct messages and retry.")
        session = Session(ctx.guild, ctx.author.id, message, getattr(ctx, "channel", None))
        target = {"historyrecover": "apply", "historyundo": "undo",
                  "historyrecoverylog": "history"}.get(ctx.invoked_with.lower(), "audit")
        try:
            await session.refresh(target, batch_id.upper())
        except Exception as exc:
            await session.error(exc)
