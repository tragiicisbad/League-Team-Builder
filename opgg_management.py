"""Staff workflows for the same public OP.GG approval used by player profiles."""

import pcl_ui
import asyncio
from collections import Counter
import csv
from dataclasses import dataclass, replace
import io
import logging
import re
from uuid import uuid4

import discord
import self_management as self_mgmt
from discord.ext import commands
import psycopg

from database import ACTIVE_LEADERBOARD_PLAYER, connect, membership_guild_id
from opgg_profiles import Profile, league_of_graphs_url, parse_profile
from profile_accounts import (ProfileLinkError, approve_profile, approved_profile_url, change_public_profile,
                              lock_account_links, public_profile_owner_conflict, stored_public_profile)
from opgg_saved import preview_saved, publish_saved
from ticket_activity import record_event


PAGE_SIZE = 8
MAX_ROWS = 100
MAX_CSV_BYTES = 64 * 1024
NO_MENTIONS = discord.AllowedMentions.none()
SUBMISSION = re.compile(r"(?:([0-9]{1,19})|<@!?([0-9]{1,19})>)")
READY, LINKED, REPLACE, DUPLICATE, INVALID, CONFLICT = (
    "Ready", "Already linked", "Replacement needed", "Duplicate", "Invalid", "Ownership conflict"
)
OPERATION_ERROR = "Could not complete the OP.GG operation. Please reopen the command and try again."


@dataclass(frozen=True)
class ImportRow:
    line: int
    player_id: int | None = None
    profile: Profile | None = None
    status: str = INVALID
    reason: str = ""
    previous: str | None = None


def player_id_from_text(value):
    match = SUBMISSION.fullmatch(value)
    if match:
        uid = int(match[1] or match[2])
        if 0 < uid < 2**63:
            return uid
    return None


def parse_import(text, *, csv_file=False):
    if csv_file:
        try:
            reader = csv.reader(io.StringIO(text.lstrip("\ufeff")), strict=True)
            if [cell.strip().lower() for cell in next(reader, [])] != ["discord_id", "opgg_url"]:
                raise ProfileLinkError("CSV header must be discord_id,opgg_url.")
            entries = [(reader.line_num, entry) for entry in reader if any(cell.strip() for cell in entry)]
        except csv.Error as error:
            raise ProfileLinkError("The CSV file could not be parsed.") from error
    else:
        entries = [(number, line.split()) for number, line in enumerate(text.splitlines(), 1) if line.strip()]
    if not entries or len(entries) > MAX_ROWS:
        raise ProfileLinkError(f"Submit between 1 and {MAX_ROWS} account rows at a time.")
    rows = []
    for number, fields in entries:
        if len(fields) != 2:
            rows.append(ImportRow(number, reason="Expected a Discord ID and one OP.GG URL."))
            continue
        uid = player_id_from_text(fields[0].strip())
        profile = parse_profile(fields[1].strip())
        if uid is None:
            rows.append(ImportRow(number, reason="Invalid Discord ID or mention."))
        elif profile is None or not profile.name:
            rows.append(ImportRow(number, uid, reason="Invalid OP.GG URL or missing Riot ID tagline."))
        else:
            rows.append(ImportRow(number, uid, profile, READY))
    return rows


def profile_key(profile):
    # Existing ownership uniqueness is by Riot ID and tagline across regions.
    return profile.name.lower(), profile.tag.lower()


def inspect_account(conn, row, staff_id, guild_members, guild_id=None, proof=None):
    if row.player_id == staff_id and not self_mgmt.authorized(proof, guild_id, staff_id):
        return replace(row, status=INVALID, reason="Another staff member must manage your own link.")
    if row.player_id not in guild_members:
        return replace(row, status=INVALID, reason="Player is not a current server member.")
    if conn.execute("SELECT 1 FROM players WHERE discord_id = %s", (row.player_id,)).fetchone() is None:
        return replace(row, status=INVALID, reason="Player has no registered profile.")
    previous = stored_public_profile(conn, row.player_id)
    current = parse_profile(previous) if previous else None
    if public_profile_owner_conflict(conn, row.player_id, row.profile):
        return replace(row, status=CONFLICT, reason="Riot ID is associated with another player.")
    if current and current.name and current.region == row.profile.region and profile_key(current) == profile_key(row.profile):
        return replace(row, status=LINKED, previous=previous)
    if previous is not None:
        return replace(row, status=REPLACE, previous=previous, reason="Review the existing public link before replacing it.")
    return row


def preview_import(rows, staff_id, guild_members, *, guild_id=None, proof=None):
    players = Counter(row.player_id for row in rows if row.player_id is not None)
    accounts = Counter(profile_key(row.profile) for row in rows if row.profile)
    preview = []
    with connect() as conn:
        for row in rows:
            if row.status != READY:
                preview.append(row)
            elif players[row.player_id] > 1 or accounts[profile_key(row.profile)] > 1:
                problem = "Discord ID repeats in this import." if players[row.player_id] > 1 else "Riot ID repeats in this import."
                preview.append(replace(row, status=DUPLICATE, reason=problem))
            else:
                preview.append(inspect_account(conn, row, staff_id, guild_members, guild_id, proof))
    return preview


def apply_import(rows, staff_id, guild_id, guild_members, *, proof=None):
    counts = Counter()
    with connect() as conn:
        lock_account_links(conn)
        for row in rows:
            if row.status != READY:
                counts["Skipped" if row.status == LINKED or row.status == REPLACE else "Rejected"] += 1
                continue
            result = inspect_account(conn, row, staff_id, guild_members, guild_id, proof)
            if result.status != READY:
                counts["Skipped" if result.status in (LINKED, REPLACE) else "Rejected"] += 1
                continue
            # Serialized with existing approval writers. The surrounding transaction
            # keeps account and audit writes together with the batch activity.
            try:
                with conn.transaction():
                    approve_profile(row.player_id, staff_id, row.profile.url, None, conn=conn,
                                    guild_id=guild_id if row.player_id == staff_id else None, proof=proof)
            except ProfileLinkError:
                counts["Rejected"] += 1
                continue
            counts["Applied"] += 1
        record_event(conn, f"bulk-opgg:{uuid4().hex}", guild_id, "Bulk public OP.GG import",
                     {"Staff": f"<@{staff_id}>", **{key: counts[key] for key in ("Applied", "Skipped", "Rejected")}})
    return counts


def missing_profiles(verified_ids, guild_id):
    if not verified_ids:
        return 0, []
    with connect() as conn:
        rows = conn.execute(f"""SELECT p.discord_id, a.profile_url FROM players p
            LEFT JOIN approved_opgg_profiles a ON a.discord_id = p.discord_id
            WHERE p.discord_id = ANY(%s) AND {ACTIVE_LEADERBOARD_PLAYER}
            ORDER BY lower(p.name), p.discord_id""", (list(verified_ids), guild_id)).fetchall()
        missing = [uid for uid, raw in rows if not (raw and (profile := parse_profile(raw)) and profile.name)]
        evidence = set()
        if missing and all(conn.execute("""SELECT to_regclass('ticket_profiles') IS NOT NULL,
                to_regclass('native_tickets') IS NOT NULL""").fetchone()):
            evidence = {row[0] for row in conn.execute("""SELECT DISTINCT t.owner_id FROM native_tickets t
                WHERE t.guild_id = %s AND t.owner_id = ANY(%s) AND (
                    EXISTS (SELECT 1 FROM ticket_profiles e WHERE e.ticket_id = t.id AND e.game_name IS NOT NULL)
                    OR EXISTS (SELECT 1 FROM staff_opgg_evidence s WHERE s.ticket_scope = t.id AND s.player_id = t.owner_id)
                )""", (guild_id, missing)).fetchall()}
        if missing and conn.execute("SELECT to_regclass('opgg_player_submissions') IS NOT NULL").fetchone()[0]:
            evidence.update(row[0] for row in conn.execute("""SELECT player_id FROM opgg_player_submissions
                WHERE guild_id = %s AND player_id = ANY(%s) AND status = 'pending'""",
                                                          (guild_id, missing)).fetchall())
    return len(rows), [(uid, uid in evidence) for uid in missing]


def summary_text(total, missing):
    linked = total - missing
    percentage = f"{linked / total:.0%}" if total else "N/A"
    return f"Verified players: {total}\nLinked accounts: {linked}\nMissing accounts: {missing}\nCompletion: {percentage}"


def public_link_view(url):
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="View OP.GG", url=url))
    if graphs := league_of_graphs_url(url):
        view.add_item(discord.ui.Button(label="View League of Graphs", url=graphs))
    return view


def public_profile_embed(uid, url, title):
    profile = parse_profile(url)
    embed = discord.Embed(title=title, color=discord.Color.teal(), description=f"Player: <@{uid}>")
    embed.add_field(name="Riot ID", value=discord.utils.escape_markdown(f"{profile.name}#{profile.tag}"))
    embed.add_field(name="Region", value=profile.region.upper())
    return embed


async def staff_in_guild(guild, actor_id, admin_check):
    try:
        member = await guild.fetch_member(actor_id)
    except discord.HTTPException:
        return False
    return admin_check(member)


async def current_members(guild):
    return {member.id: member async for member in guild.fetch_members(limit=None) if not member.bot}


async def respond_error(interaction, exc):
    if isinstance(exc, ProfileLinkError):
        message = str(exc)
    else:
        logging.warning("OP.GG management operation failed (%s)", type(exc).__name__)
        message = OPERATION_ERROR
    await interaction.followup.send(message, ephemeral=True)


class StaffSession(pcl_ui.View):
    def __init__(self, guild, staff_id, admin_check):
        super().__init__(timeout=300)
        self.guild, self.staff_id, self.admin_check = guild, staff_id, admin_check
        self.lock = asyncio.Lock()
        self.message = None

    async def allowed(self, interaction):
        return (interaction.user.id == self.staff_id
                and (interaction.guild is None or interaction.guild.id == self.guild.id)
                and not self.is_finished()
                and await staff_in_guild(self.guild, self.staff_id, self.admin_check))

    async def interaction_check(self, interaction):
        if await self.allowed(interaction):
            return True
        await interaction.response.send_message("This staff session is unavailable.", ephemeral=True)
        return False

    async def on_timeout(self):
        if self.message:
            for item in self.children:
                item.disabled = True
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


class ConfirmProfileChange(StaffSession):
    def __init__(self, guild, staff_id, admin_check, uid, previous, proposed, *, tracker=None):
        super().__init__(guild, staff_id, admin_check)
        self.uid, self.previous, self.proposed, self.tracker = uid, previous, proposed, tracker

    def embed(self):
        account = parse_profile(self.previous) if self.previous else None
        replacing = self.proposed is not None
        embed = discord.Embed(title="Replace public OP.GG?" if replacing else "Remove public OP.GG?",
                              description=f"Player: <@{self.uid}>", color=discord.Color.orange())
        embed.add_field(name="Current", value=f"[View current OP.GG]({account.url})"
                        if account and account.name else "Invalid saved link", inline=False)
        if replacing:
            embed.add_field(name="Proposed", value=f"[View proposed OP.GG]({self.proposed})", inline=False)
        return embed

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction, button):
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self.lock:
            if not await self.allowed(interaction):
                await interaction.followup.send("This confirmation has expired or already finished.", ephemeral=True)
                return
            try:
                await self.guild.fetch_member(self.uid)
                if not await self.allowed(interaction):
                    raise ProfileLinkError("Your staff session is no longer authorized.")
                url = await asyncio.to_thread(change_public_profile, self.uid, self.staff_id, self.previous,
                                             self.proposed, self.guild.id,
                                             proof=await self_mgmt.fresh_grant(self.guild, self.staff_id, self.uid))
            except (ProfileLinkError, psycopg.Error, discord.HTTPException) as exc:
                await respond_error(interaction, exc)
                return
            self.stop()
        if url:
            await interaction.followup.send(ephemeral=True, **pcl_ui.card(embed=public_profile_embed(self.uid, url, 'OP.GG account updated'),
                view=public_link_view(url)))
        else:
            await interaction.followup.send("Public OP.GG account removed.", ephemeral=True)
        if self.tracker:
            await self.tracker.refresh_display()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction, button):
        async with self.lock:
            self.stop()
            await interaction.response.edit_message(**pcl_ui.card(content='Cancelled.',
                edit=True))


class ProfileEntry(discord.ui.Modal, title="Set public OP.GG profile"):
    url = discord.ui.TextInput(label="OP.GG URL", max_length=500)

    def __init__(self, tracker, uid):
        super().__init__(timeout=300)
        self.tracker, self.uid = tracker, uid

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        tracker = self.tracker
        if not await tracker.allowed(interaction):
            await interaction.followup.send("This staff session is unavailable.", ephemeral=True)
            return
        try:
            await tracker.guild.fetch_member(self.uid)
            result = await asyncio.to_thread(prepare_individual, self.uid, tracker.staff_id, self.url.value, guild_id=tracker.guild.id,
                                             proof=await self_mgmt.fresh_grant(tracker.guild, tracker.staff_id, self.uid))
            if result.status == READY:
                if not await tracker.allowed(interaction):
                    raise ProfileLinkError("Your staff session is no longer authorized.")
                await asyncio.to_thread(change_public_profile, self.uid, tracker.staff_id, None,
                                        result.profile.url, tracker.guild.id,
                                        proof=await self_mgmt.fresh_grant(tracker.guild, tracker.staff_id, self.uid))
        except (ProfileLinkError, psycopg.Error, discord.HTTPException) as exc:
            await respond_error(interaction, exc)
            return
        if result.status == REPLACE:
            view = ConfirmProfileChange(tracker.guild, tracker.staff_id, tracker.admin_check, self.uid,
                                        result.previous, result.profile.url, tracker=tracker)
            view.message = await interaction.followup.send(ephemeral=True, **pcl_ui.card(embed=view.embed(),
                view=view))
        else:
            url = result.profile.url
            title = "OP.GG account already linked" if result.status == LINKED else "OP.GG account linked"
            await interaction.followup.send(ephemeral=True, **pcl_ui.card(embed=public_profile_embed(self.uid, url, title),
                view=public_link_view(url)))
            await tracker.refresh_display()


def prepare_individual(uid, staff_id, url, *, guild_id=None, proof=None):
    (row,) = parse_import(f"{uid} {url.strip()}")
    if row.status == INVALID:
        raise ProfileLinkError(row.reason)
    (result,) = preview_import([row], staff_id, {uid}, guild_id=guild_id, proof=proof)
    if result.status in (CONFLICT, INVALID):
        raise ProfileLinkError(result.reason)
    return result


class BatchEntry(discord.ui.Modal, title="Bulk public OP.GG import"):
    entries = discord.ui.TextInput(label="Discord ID and OP.GG URL per line", style=discord.TextStyle.paragraph,
                                   max_length=4000)

    def __init__(self, launcher):
        super().__init__(timeout=300)
        self.launcher = launcher

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        launcher = self.launcher
        if not await launcher.allowed(interaction):
            await interaction.followup.send("This staff session is unavailable.", ephemeral=True)
            return
        try:
            preview = await build_batch_preview(launcher.guild, launcher.staff_id, launcher.admin_check,
                                                self.entries.value)
        except (ProfileLinkError, psycopg.Error, discord.HTTPException) as exc:
            await respond_error(interaction, exc)
            return
        preview.message = await interaction.followup.send(ephemeral=True, **pcl_ui.card(embed=preview.render(),
            view=preview))


class BatchLauncher(StaffSession):
    @discord.ui.button(label="Paste account list", style=discord.ButtonStyle.primary)
    async def paste(self, interaction, button):
        await interaction.response.send_modal(BatchEntry(self))


async def build_batch_preview(guild, staff_id, admin_check, text, *, csv_file=False):
    rows = parse_import(text, csv_file=csv_file)
    members = await current_members(guild)
    preview = await asyncio.to_thread(preview_import, rows, staff_id, members, guild_id=guild.id,
                                      proof=await self_mgmt.fresh_grant(guild, staff_id))
    return BatchReview(guild, staff_id, admin_check, preview)


class BatchReview(StaffSession):
    def __init__(self, guild, staff_id, admin_check, rows):
        super().__init__(guild, staff_id, admin_check)
        self.rows = rows
        self.page = 0
        self.conflicts_only = False
        self.applied = False
        self.replacement_picker = None

    def render(self):
        counts = Counter(row.status for row in self.rows)
        rows = ([row for row in self.rows if row.status in (REPLACE, CONFLICT, DUPLICATE, INVALID)]
                if self.conflicts_only else self.rows)
        pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
        self.page = min(max(self.page, 0), pages - 1)
        visible = rows[self.page * PAGE_SIZE:(self.page + 1) * PAGE_SIZE]
        self.previous.disabled = self.page == 0
        self.next_page.disabled = self.page + 1 == pages
        self.apply.disabled = self.applied or counts[READY] == 0
        self.review.label = "Show All" if self.conflicts_only else "Review Conflicts"
        if self.replacement_picker:
            self.remove_item(self.replacement_picker)
            self.replacement_picker = None
        replacements = {str(row.line): row for row in visible if row.status == REPLACE}
        if self.conflicts_only and replacements:
            picker = discord.ui.Select(placeholder="Review one replacement", row=1, options=[
                discord.SelectOption(label=f"Line {row.line} · Discord ID {row.player_id}", value=line)
                for line, row in replacements.items()
            ])

            async def open_replacement(interaction):
                async with self.lock:
                    if self.is_finished() or picker is not self.replacement_picker:
                        await interaction.response.send_message("This page changed. Select again.", ephemeral=True)
                        return
                    row = replacements[picker.values[0]]
                    confirmation = ConfirmProfileChange(self.guild, self.staff_id, self.admin_check, row.player_id,
                                                        row.previous, row.profile.url)
                    await interaction.response.send_message(ephemeral=True, **pcl_ui.card(embed=confirmation.embed(),
                        view=confirmation))
            picker.callback = open_replacement
            self.add_item(picker)
            self.replacement_picker = picker
        summary = " · ".join(f"{key}: {counts[key]}" for key in (READY, LINKED, REPLACE, CONFLICT, DUPLICATE, INVALID))
        embed = discord.Embed(title="Bulk OP.GG import", color=discord.Color.teal(),
                              description=f"Total submitted: {len(self.rows)}\n{summary}")
        for row in visible:
            player = f"<@{row.player_id}>" if row.player_id else "Unknown player"
            account = (f" · {discord.utils.escape_markdown(discord.utils.escape_mentions(row.profile.name))}"
                       f"#{row.profile.tag}" if row.profile else "")
            embed.add_field(name=f"Line {row.line} · {row.status}", value=f"{player}{account}\n{row.reason}".strip(),
                            inline=False)
        embed.set_footer(text=f"Page {self.page + 1}/{pages} · Confirm only accounts approved for public display.")
        return embed

    @discord.ui.button(label="Apply Valid Entries", style=discord.ButtonStyle.success, row=0)
    async def apply(self, interaction, button):
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self.lock:
            if self.applied or not await self.allowed(interaction):
                await interaction.followup.send("This import has expired or already finished.", ephemeral=True)
                return
            try:
                members = await current_members(self.guild)
                if not await self.allowed(interaction):
                    raise ProfileLinkError("Your staff session is no longer authorized.")
                counts = await asyncio.to_thread(apply_import, self.rows, self.staff_id, self.guild.id, members,
                                                 proof=await self_mgmt.fresh_grant(self.guild, self.staff_id))
            except (ProfileLinkError, psycopg.Error, discord.HTTPException) as exc:
                await respond_error(interaction, exc)
                return
            self.applied = True
            if not self.conflicts_only:
                self.conflicts_only = True
                self.page = 0
            if self.message:
                try:
                    await self.message.edit(**pcl_ui.card(embed=self.render(),
                        view=self,
                        edit=True))
                except discord.HTTPException:
                    pass
            result = " · ".join(f"{key}: {counts[key]}" for key in ("Applied", "Skipped", "Rejected"))
            await interaction.followup.send(result, ephemeral=True)

    @discord.ui.button(label="Review Conflicts", row=0)
    async def review(self, interaction, button):
        async with self.lock:
            self.conflicts_only, self.page = not self.conflicts_only, 0
            await interaction.response.edit_message(**pcl_ui.card(embed=self.render(),
                view=self,
                edit=True))

    @discord.ui.button(label="Previous", row=0)
    async def previous(self, interaction, button):
        async with self.lock:
            self.page -= 1
            await interaction.response.edit_message(**pcl_ui.card(embed=self.render(),
                view=self,
                edit=True))

    @discord.ui.button(label="Next", row=0)
    async def next_page(self, interaction, button):
        async with self.lock:
            self.page += 1
            await interaction.response.edit_message(**pcl_ui.card(embed=self.render(),
                view=self,
                edit=True))

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.danger, row=0)
    async def cancel(self, interaction, button):
        async with self.lock:
            self.stop()
            await interaction.response.edit_message(**pcl_ui.card(content='Import preview closed.',
                edit=True))


class SavedReview(StaffSession):
    def __init__(self, tracker):
        super().__init__(tracker.guild, tracker.staff_id, tracker.admin_check)
        self.tracker = tracker
        self.preview = tracker.saved.copy()
        self.page = 0
        self.outcomes = None

    def render(self):
        ready = sum(bool(link.url) for link in self.preview.values())
        if self.outcomes is None:
            title = "Review saved OP.GG links"
            summary = f"Eligible: {ready} · Skipped: {len(self.preview) - ready}"
            self.confirm.disabled = not ready
            lines = [f"<@{uid}> · " + (f"<{link.url}>" if link.url else link.reason)
                     for uid, link in sorted(self.preview.items(), key=lambda item: not item[1].url)]
        else:
            title = "Saved OP.GG publication"
            counts = Counter(self.outcomes.values())
            skipped = len(self.outcomes) - counts["Published"] - counts["Failed"]
            summary = f"Published: {counts['Published']} · Skipped: {skipped} · Failed: {counts['Failed']}"
            lines = [f"<@{uid}> · {reason}" for uid, reason in self.outcomes.items()]
        # Six maximum-length canonical URLs fit in a single Discord card.
        pages = max(1, (len(lines) + 5) // 6)
        self.page = min(max(0, self.page), pages - 1)
        self.previous.disabled = self.page == 0
        self.next_page.disabled = self.page + 1 == pages
        body = "\n".join(lines[self.page * 6:self.page * 6 + 6])
        embed = discord.Embed(title=title, description=f"{summary}\n\n{body}", color=discord.Color.teal())
        scope = " · Confirm publishes all eligible pages" if self.outcomes is None else ""
        embed.set_footer(text=f"Page {self.page + 1}/{pages}{scope}")
        return embed

    async def turn(self, interaction, step):
        async with self.lock:
            self.page += step
            await interaction.response.edit_message(**pcl_ui.card(embed=self.render(), view=self, edit=True))

    @discord.ui.button(label="Previous")
    async def previous(self, interaction, button):
        await self.turn(interaction, -1)

    @discord.ui.button(label="Next")
    async def next_page(self, interaction, button):
        await self.turn(interaction, 1)

    @discord.ui.button(label="Confirm Publication", style=discord.ButtonStyle.success)
    async def confirm(self, interaction, button):
        await interaction.response.defer()
        async with self.lock:
            if self.outcomes is not None or not await self.allowed(interaction):
                await interaction.followup.send("This review is unavailable.", ephemeral=True)
                return
            try:
                members = await self.tracker.verified_members()
                proof = await self_mgmt.fresh_grant(self.guild, self.staff_id)
                if not await self.allowed(interaction):
                    raise ProfileLinkError("Your staff session is no longer authorized.")
                self.outcomes = await asyncio.to_thread(publish_saved, self.preview, members,
                                                        self.guild.id, self.staff_id, proof)
            except (ProfileLinkError, psycopg.Error, discord.HTTPException) as exc:
                await respond_error(interaction, exc)
                return
            self.remove_item(self.confirm)
            self.remove_item(self.cancel)
            self.page = 0
            try:
                await interaction.edit_original_response(**pcl_ui.card(embed=self.render(), view=self, edit=True))
            finally:
                await self.tracker.refresh_display()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.danger)
    async def cancel(self, interaction, button):
        async with self.lock:
            if self.outcomes is not None or self.is_finished():
                await interaction.response.send_message("This review has finished.", ephemeral=True)
                return
            self.stop()
            await interaction.response.edit_message(**pcl_ui.card(content="Publication cancelled.", edit=True))


class MissingTracker(StaffSession):
    def __init__(self, guild, staff_id, admin_check, verified_role_name):
        super().__init__(guild, staff_id, admin_check)
        self.verified_role_name = verified_role_name
        self.members = {}
        self.total, self.rows, self.page = 0, [], 0
        self.selected = None
        self.picker = None
        self.saved = {}

    async def verified_members(self):
        role = discord.utils.get(self.guild.roles, name=self.verified_role_name)
        if role is None:
            raise ProfileLinkError(f"The server has no {self.verified_role_name} role.")
        members = await current_members(self.guild)
        return {uid: member for uid, member in members.items() if role in member.roles}

    async def load(self):
        self.members = await self.verified_members()
        self.total, self.rows = await asyncio.to_thread(missing_profiles, self.members, self.guild.id)
        proof = await self_mgmt.fresh_grant(self.guild, self.staff_id) if self.staff_id in self.members else None
        self.saved = await asyncio.to_thread(preview_saved, [uid for uid, _ in self.rows],
                                             self.guild.id, self.staff_id, proof)
        self.selected = None

    async def refresh_display(self):
        async with self.lock:
            if self.is_finished() or not await staff_in_guild(self.guild, self.staff_id, self.admin_check):
                return
            try:
                await self.load()
                if self.message:
                    await self.message.edit(**pcl_ui.card(embed=self.render(),
                        view=self,
                        edit=True))
            except (ProfileLinkError, psycopg.Error, discord.HTTPException) as exc:
                logging.warning("OP.GG tracker refresh failed (%s)", type(exc).__name__)

    def render(self):
        pages = max(1, (len(self.rows) + PAGE_SIZE - 1) // PAGE_SIZE)
        self.page = min(max(0, self.page), pages - 1)
        visible = self.rows[self.page * PAGE_SIZE:(self.page + 1) * PAGE_SIZE]
        self.previous.disabled = self.page == 0
        self.next_page.disabled = self.page + 1 == pages
        ready = sum(bool(link.url) for link in self.saved.values())
        self.publish.label = f"Publish Saved OP.GG Links ({ready})"
        self.publish.disabled = ready == 0
        self.add.disabled = self.selected not in {uid for uid, _ in visible}
        if self.picker:
            self.remove_item(self.picker)
            self.picker = None
        if visible:
            picker = discord.ui.Select(placeholder="Select a missing player", row=1, options=[
                discord.SelectOption(label=self.members[uid].display_name[:100], value=str(uid),
                                     description=getattr(self.members[uid], "name", None), default=uid == self.selected)
                for uid, _ in visible
            ])

            async def selected(interaction):
                async with self.lock:
                    if self.is_finished() or picker is not self.picker:
                        await interaction.response.send_message("This page changed. Select again.", ephemeral=True)
                        return
                    self.selected = int(picker.values[0])
                    await interaction.response.edit_message(**pcl_ui.card(embed=self.render(),
                        view=self,
                        edit=True))
            picker.callback = selected
            self.add_item(picker)
            self.picker = picker
        embed = discord.Embed(title="PCL — OP.GG registration progress", color=discord.Color.teal(),
                              description=summary_text(self.total, len(self.rows)))
        lines = [f"{self.page * PAGE_SIZE + index}. <@{uid}>" + (" · Private evidence on file" if pending else "")
                 for index, (uid, pending) in enumerate(visible, 1)]
        for index, (uid, _) in enumerate(visible):
            link = self.saved.get(uid)
            if link and link.reason != "No saved link":
                lines[index] += f" · {link.reason}"
        embed.add_field(name="Missing OP.GG accounts", value="\n".join(lines) or "No missing accounts.", inline=False)
        embed.set_footer(text=f"Page {self.page + 1}/{pages} · Confirm public display approval before linking.")
        return embed

    @discord.ui.button(label="Publish Saved OP.GG Links (0)", style=discord.ButtonStyle.success, row=2)
    async def publish(self, interaction, button):
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self.lock:
            try:
                if not await self.allowed(interaction):
                    raise ProfileLinkError("This staff session is unavailable.")
                await self.load()
                review = SavedReview(self)
                review.message = await interaction.followup.send(
                    **pcl_ui.card(embed=review.render(), view=review), ephemeral=True, wait=True)
            except (ProfileLinkError, psycopg.Error, discord.HTTPException) as exc:
                await respond_error(interaction, exc)

    @discord.ui.button(label="Add OP.GG", style=discord.ButtonStyle.success, row=0)
    async def add(self, interaction, button):
        async with self.lock:
            if self.selected is None:
                await interaction.response.send_message("Select a missing player first.", ephemeral=True)
                return
            await interaction.response.send_modal(ProfileEntry(self, self.selected))

    @discord.ui.button(label="Previous", row=0)
    async def previous(self, interaction, button):
        async with self.lock:
            self.page -= 1
            self.selected = None
            await interaction.response.edit_message(**pcl_ui.card(embed=self.render(),
                view=self,
                edit=True))

    @discord.ui.button(label="Next", row=0)
    async def next_page(self, interaction, button):
        async with self.lock:
            self.page += 1
            self.selected = None
            await interaction.response.edit_message(**pcl_ui.card(embed=self.render(),
                view=self,
                edit=True))

    @discord.ui.button(label="Refresh", row=0)
    async def refresh(self, interaction, button):
        await interaction.response.defer()
        async with self.lock:
            try:
                await self.load()
            except (ProfileLinkError, psycopg.Error, discord.HTTPException) as exc:
                await respond_error(interaction, exc)
                return
            await interaction.edit_original_response(**pcl_ui.card(embed=self.render(),
                view=self,
                edit=True))


def register_opgg_commands(bot, admin_check, verified_role_name):
    async def staff_guild(ctx):
        configured = membership_guild_id()
        if ctx.guild:
            candidates = [ctx.guild] if not configured or ctx.guild.id == configured else []
        else:
            candidates = ([bot.get_guild(configured)] if configured else
                          [guild for guild in bot.guilds if guild.get_member(ctx.author.id)])
        authorized = [guild for guild in candidates if guild and await staff_in_guild(guild, ctx.author.id, admin_check)]
        if len(authorized) == 1:
            return authorized[0]
        await ctx.send("Use this command as staff in the configured PCL server or an unambiguous bot DM.")
        return None

    async def send_private(ctx, *, content=None, embed=None, view=None):
        try:
            message = await ctx.author.send(**pcl_ui.card(content=content,
                embed=embed,
                view=view,
                allowed_mentions=NO_MENTIONS))
        except discord.Forbidden:
            await ctx.send("Enable DMs from the server to use this private workflow.")
            return
        if isinstance(view, StaffSession):
            view.message = message

    @bot.command()
    @commands.guild_only()
    async def setopgg(ctx, member: discord.Member, *, url: str):
        guild = await staff_guild(ctx)
        if guild is None:
            return
        try:
            await guild.fetch_member(member.id)
            row = await asyncio.to_thread(prepare_individual, member.id, ctx.author.id, url, guild_id=guild.id,
                                          proof=await self_mgmt.fresh_grant(guild, ctx.author.id, member.id))
            if row.status == REPLACE:
                view = ConfirmProfileChange(guild, ctx.author.id, admin_check, member.id, row.previous, row.profile.url)
                await send_private(ctx, embed=view.embed(), view=view)
                return
            if row.status == READY:
                if not await staff_in_guild(guild, ctx.author.id, admin_check):
                    raise ProfileLinkError("You are no longer authorized to approve accounts.")
                await asyncio.to_thread(change_public_profile, member.id, ctx.author.id, None, row.profile.url, guild.id,
                                        proof=await self_mgmt.fresh_grant(guild, ctx.author.id, member.id))
            title = "OP.GG account already linked" if row.status == LINKED else "OP.GG account linked"
            await ctx.send(**pcl_ui.card(embed=public_profile_embed(member.id, row.profile.url, title),
                view=public_link_view(row.profile.url),
                allowed_mentions=NO_MENTIONS))
        except (ProfileLinkError, psycopg.Error, discord.HTTPException) as exc:
            await ctx.send(str(exc) if isinstance(exc, ProfileLinkError) else OPERATION_ERROR)

    @bot.command()
    @commands.guild_only()
    async def removeopgg(ctx, member: discord.Member):
        guild = await staff_guild(ctx)
        if guild is None:
            return
        try:
            def read():
                with connect() as conn:
                    return stored_public_profile(conn, member.id)
            previous = await asyncio.to_thread(read)
        except psycopg.Error:
            await ctx.send(OPERATION_ERROR)
            return
        if previous is None:
            await ctx.send("No approved public OP.GG account is linked.")
            return
        view = ConfirmProfileChange(guild, ctx.author.id, admin_check, member.id, previous, None)
        await send_private(ctx, embed=view.embed(), view=view)

    @bot.command()
    @commands.guild_only()
    async def opgg(ctx, member: discord.Member = None):
        member = member or ctx.author
        try:
            url = await asyncio.to_thread(approved_profile_url, member.id)
        except psycopg.Error:
            await ctx.send(OPERATION_ERROR)
            return
        if url:
            await ctx.send(**pcl_ui.card(embed=public_profile_embed(member.id, url, 'Public OP.GG profile'),
                view=public_link_view(url),
                allowed_mentions=NO_MENTIONS))
        else:
            await ctx.send("No approved public OP.GG account is linked.")

    @bot.command()
    async def bulkopgg(ctx):
        guild = await staff_guild(ctx)
        if guild is None:
            return
        attachments = ctx.message.attachments
        if not attachments:
            await send_private(ctx, content=f"Bulk OP.GG import for **{guild.name}**. Paste a list below, or send "
                               "`!bulkopgg` with a CSV attachment directly in this DM.",
                               view=BatchLauncher(guild, ctx.author.id, admin_check))
            return
        if ctx.guild is not None:
            await ctx.send("Submit CSV attachments in a bot DM with `!bulkopgg`.")
            return
        if len(attachments) != 1 or not attachments[0].filename.lower().endswith(".csv") or attachments[0].size > MAX_CSV_BYTES:
            await ctx.send("Attach one UTF-8 CSV file up to 64 KiB.")
            return
        try:
            async with ctx.typing():
                text = (await attachments[0].read()).decode("utf-8-sig")
                preview = await build_batch_preview(guild, ctx.author.id, admin_check, text, csv_file=True)
            await send_private(ctx, embed=preview.render(), view=preview)
        except UnicodeDecodeError:
            await ctx.send("Save the CSV file as UTF-8 and try again.")
        except (ProfileLinkError, psycopg.Error, discord.HTTPException) as exc:
            await ctx.send(str(exc) if isinstance(exc, ProfileLinkError) else OPERATION_ERROR)

    @bot.command()
    @commands.guild_only()
    async def missingopgg(ctx):
        guild = await staff_guild(ctx)
        if guild is None:
            return
        tracker = MissingTracker(guild, ctx.author.id, admin_check, verified_role_name)
        try:
            async with ctx.typing():
                await tracker.load()
            await send_private(ctx, embed=tracker.render(), view=tracker)
        except (ProfileLinkError, psycopg.Error, discord.HTTPException) as exc:
            await ctx.send(str(exc) if isinstance(exc, ProfileLinkError) else OPERATION_ERROR)
