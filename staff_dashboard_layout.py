"""Compact dashboard presentation. All data is supplied by the operational services."""
from dataclasses import dataclass
import hashlib
import json
import re

import discord
from discord import ui

TEAL = 0x27B6A9
# Reserved on dashboard posts only. Discord preserves explicit component IDs.
ROOT = 0x50434C
SECTIONS = (
    ("Queue", "Queue & Matches", "Manage"),
    ("Tickets", "Tickets & Verification", "Manage"),
    ("Players", "Players & Registration", "Manage"),
    ("Moderation", "Moderation", "Manage"),
    ("Statistics", "Season Statistics", "View"),
    ("Health", "System Health", "Details"),
)
ACTIONS = {
    "Community Statistics": "Community Statistics",
    "Suggestions": "Community Suggestions",
    "Dev Hour": "Dev Hour · Patch notes and polls",
    "Season Management": "Season Management",
    "Settings": "Settings & configuration", "Activity": "Staff activity",
    "Action log": "Audit logs", "Refresh": "Refresh dashboard", "History": "Historical recovery",
    "Matches": "Match management", "Verification": "Verification", "OP.GG": "OP.GG management",
    "Open queue": "Open queue", "Find player": "Find player", "Unclaimed tickets": "Unclaimed tickets",
    "Review OP.GG": "Review OP.GG", "Returning players": "Returning players",
    "Queue penalties": "Queue penalties", "Diagnostics": "Diagnostics",
    "Awaiting staff": "Awaiting staff", "Exceptions": "Ticket exceptions",
    "Cleanup": "Recovery & cleanup", "Rank review": "Rank review",
}
CATEGORIES = (
    ("Community", "failures", "Community statistics", "Community Statistics"),
    ("Suggestions", "failures", "Suggestion deliveries", "Suggestions"),
    ("Suggestions", "AWAITING_FINAL_DECISION", "Implementation decisions", "Suggestions"),
    ("Result", "failures", "Repair match-history", "Matches"),
    ("Transition", "attention", "Season deadline or delivery", "Season Management"),
    ("Directory", "failures", "Command directory", "Command Directory"),
    ("Voice", "failures", "Voice lobbies", "Voice Management"),
    ("Attention", "cleanup", "Recovery & cleanup", "Cleanup"),
    ("Attention", "exceptions", "Ticket exceptions", "Exceptions"),
    ("Attention", "returns", "Returning players", "Returning players"),
    ("Attention", "unclaimed", "Unclaimed tickets", "Unclaimed tickets"),
    ("Attention", "staff", "Waiting for staff", "Awaiting staff"),
    ("Attention", "verification", "Pending verification", "Verification"),
    ("Accounts", "pending", "OP.GG submissions", "Review OP.GG"),
    ("Moderation", "reviews", "Queue reviews", "Queue penalties"),
)


def compact(n):
    if n < 10000:
        return f"{n:,}"
    for scale, unit in ((10**9, "B"), (10**6, "M"), (1000, "k")):
        if n >= scale:
            return f"{n/scale:.3g}{unit}"


def registration(state):
    total = len(state)
    if not total:
        return "No verified players"
    linked = sum(approved for approved, _ in state.values())
    missing = sum(not approved and not pending for approved, pending in state.values())
    text = f"{compact(total)} verified • {compact(linked)} linked"
    if missing:
        text += f" • {compact(missing)} missing"
    return text + f"\n{linked/total:.0%} registration complete"


def metrics(data, name, labels):
    row = data.get(name)
    if row is None:
        return "Data unavailable"
    parts = []
    for key, label in labels.items():
        n = row[key]
        if n or key not in ("unclaimed", "verification", "reviews"):
            parts.append(f"{compact(n)} {label.removesuffix('s') if n == 1 else label}")
    return " • ".join(parts)


@dataclass
class Snapshot:
    status: str
    details: dict
    alerts: list
    critical: bool

    def sections(self):
        if self.alerts:
            count = sum(n for _, n, _ in self.alerts)
            title = "🔴 Critical issue" if self.critical else "🟡 Attention required"
            label, n, _ = self.alerts[0]
            body = f"{label} · {n:,}"
            if len(self.alerts) > 1:
                body += f" • {len(self.alerts)-1} more"
            yield "Attention", title, body, f"Review ({count:,})"
        for route, title, label in SECTIONS:
            yield route, title, self.details[route], label

    def preview(self):
        return self.status + "\n\n" + "\n\n".join(
            f"**{title}**\n{text}" for _, title, text, _ in self.sections())


def snapshot(data, queue, progress, gateway, workers, prefs):
    alerts = []
    if prefs.get("notifications", True):
        for area, key, label, route in CATEGORIES:
            value = (data.get(area) or {}).get(key)
            if value:
                alerts.append((label, value, route))
    stopped = workers.count(False)
    # Seasonal player scope may be absent while guild members are loading.
    partial = any(row is None for key, row in data.items() if key != "Season")
    failures = stopped + int(not gateway) + int(partial)
    if failures and prefs.get("notifications", True):
        alerts.insert(0, ("System checks", failures, "Health"))
    critical = bool(failures or len(alerts) >= prefs.get("threshold", 4))
    unknown = workers.count(None)
    running = workers.count(True)
    status = ("🔴 Check system" if failures else "🟡 Partial data" if
              not progress or not queue or unknown else "🟢 Operational")
    health = ("🟡 Data" if partial else "🟢 Database") + (" • 🟢 Gateway" if gateway else " • 🔴 Gateway")
    light = "🔴" if stopped else "⚪" if unknown else "🟢"
    health += f"\n{light} {running}/{len(workers)} workers running" if workers else "\n⚪ Workers unavailable"
    suggestions = data.get("Suggestions") or {}
    summary = ""
    if suggestions.get("PANEL"):
        summary = ("\n**Community Suggestions**\n" + metrics(data, "Suggestions", {
            "PENDING_REVIEW": "pending review", "COMMUNITY_VOTING": "active polls",
            "AWAITING_FINAL_DECISION": "awaiting decision"}))
    return Snapshot(status, {
        "Queue": queue or "Queue unavailable",
        "Tickets": metrics(data, "Tickets", dict(open="open", unclaimed="unclaimed", verification="to verify")),
        "Players": progress or "Verified membership unavailable",
        "Moderation": metrics(data, "Moderation", dict(cooldowns="active cooldowns", reviews="reviews")),
        "Statistics": metrics(data, "Games", dict(completed="games", today="today", week="this week")) + summary,
        "Health": health,
    }, alerts, critical)


def note(text, *, managed=False):
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(ui.TextDisplay(text[:3900]), accent_colour=TEAL,
                               id=ROOT if managed else None))
    view.stop()
    return view


def digest(components):
    # Discord generates IDs on omitted children. Ignore those and the relative
    # time, but compare every nested accessory, label, option and disabled state.
    def clean(value):
        if isinstance(value, list):
            return [clean(v) for v in value]
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items() if k != "id" and v is not None}
        if isinstance(value, str):
            return re.sub(r"Updated <t:\d+:R>", "Updated", value)
        return value
    return hashlib.sha256(json.dumps(clean(components), sort_keys=True).encode()).hexdigest()


def managed(message):
    components = getattr(message, "components", ())
    return bool(getattr(getattr(message, "flags", None), "components_v2", False)
                and len(components) == 1 and components[0].type == discord.ComponentType.container
                and components[0].id == ROOT)
