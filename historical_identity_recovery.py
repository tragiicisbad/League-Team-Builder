"""Private historical review. Only complete, explicitly activated games reach analytics."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from functools import lru_cache
from hashlib import sha256
import json
import re
import secrets
import time
import unicodedata

from psycopg.types.json import Jsonb

import database
from player_analytics import roster
from player_relationships import (Game, MODES, SAVED, assigned, corroborate, decode,
                                  discord_id, tournament_evidence)

TEST_NAMES = {"test" + role for role in ("top", "jungle", "mid", "adc", "support",
                                         "fill1", "fill2", "fill3", "fill4", "fill5")}
LARGE = 25
TTL = 300


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


RANK = re.compile(r"^\[(?:iron|bronze|silver|gold|platinum|emerald|diamond|master|grandmaster|challenger)(?: [iv1-4]+)?\]\s*")


def alias_key(text):
    # Lossy comparisons produce suggestions only. Keep every colliding UID.
    return RANK.sub("", normalize(text).strip("★☆✦✧•| ")).strip("★☆✦✧•| ")


def fingerprint(row):
    # The season changes at rollover. The FK follows the physical result.
    return sha256(repr(row[:3] + row[5:10]).encode()).hexdigest()


def parse(raw):
    try:
        values = json.loads(raw)
    except (TypeError, ValueError):
        return None, "incomplete"
    if isinstance(values, dict):
        values = list(values.values())
    if not isinstance(values, list) or len(values) != 5:
        return None, "incomplete"
    for item in values:
        if isinstance(item, dict):
            if any(item.get(k) is not None and str(item[k]) not in MODES
                   for k in ("queue_type", "mode", "game_mode")):
                return None, "unsupported"
            if "discord_id" in item and not discord_id(item["discord_id"]):
                return None, "conflict"
            if not item.get("discord_id") and not str(item.get("name") or "").strip():
                return None, "incomplete"
        elif not isinstance(item, str) or not item.strip():
            return None, "incomplete"
    team = roster(raw)
    if any(p.discord_id in range(900001, 900011) or
           (not p.discord_id and normalize(p.name) in TEST_NAMES) for p in team):
        return None, "unsupported"
    return team, None


def resolve(rows, evidence):
    """Shared audit and public read path. Yield one interpretation per season key."""
    unique, conflicts = {}, set()
    for row in rows:
        key = row[3], row[4], row[0]
        if key in unique:
            if unique[key][:10] != row[:10] or (unique[key][12] and row[12]):
                conflicts.add(key)
            elif (bool(row[12]), bool(row[11]), row[10]) > (bool(unique[key][12]), bool(unique[key][11]), unique[key][10]):
                unique[key] = row
            continue
        unique[key] = row
    snapshots, uses = {}, Counter()
    for key, raw in unique.items():
        row = raw[:10]
        if row[5] is None and row[0] in evidence:
            hit = corroborate(row, evidence[row[0]], flag_conflicts=True)
            if hit is False:
                conflicts.add(key)
            elif hit:
                snapshots[key] = hit
                uses[hit[0]] += 1
    cached = lru_cache(2048)(parse)
    for key, raw in unique.items():
        row = raw[:10]
        if key in conflicts:
            yield raw, (), None, None, "conflict"
            continue
        if row[7] is not None and row[7] not in MODES:
            yield raw, (), None, None, "unsupported"
            continue
        if not row[0] or row[0] < 1 or row[2] not in ("blue", "red"):
            yield raw, (), None, None, "invalid"
            continue
        blue, error = cached(row[8])
        red, other = cached(row[9])
        if error or other:
            yield raw, (), None, None, error or other
            continue
        team = blue + red
        if row[5] is not None:
            game = decode(row)
            if game and any(p.discord_id and p.discord_id != uid for p, uid in zip(team, game.ids)):
                game = None
            yield raw, team, game, None, "native" if game else "conflict"
            continue
        known = [p.discord_id for p in team if p.discord_id]
        if len(set(known)) != len(known):
            yield raw, (), None, None, "conflict"
            continue
        if len(known) == 10:
            yield raw, team, Game(row[3:5], *row[:3], tuple(known), tuple(p.role for p in team)), None, "native"
            continue
        verified = None
        if key in snapshots:
            token, candidate = snapshots[key]
            verified = decode(candidate)
            if uses[token] != 1 or not verified or any(
                    p.discord_id and p.discord_id != uid for p, uid in zip(team, verified.ids)):
                yield raw, (), None, None, "conflict"
                continue
            if raw[12] and tuple(raw[12]) != verified.ids:
                yield raw, (), None, None, "conflict"
                continue
            if not known:
                # Preserve the established #56 tournament path.
                game = Game(row[3:5], *row[:3], verified.ids, verified.roles, ("snapshot",) * 10)
                yield raw, team, game, None, "snapshot"
                continue
        digest, ids, sources = raw[11:14]
        if ids and digest == fingerprint(row) and len(ids) == len(set(ids)) == 10 and all(
                discord_id(uid) and (not p.discord_id or p.discord_id == uid)
                and (not verified or verified.ids[i] == uid)
                and (sources[i] != "verified" or verified)
                for i, (p, uid) in enumerate(zip(team, ids))):
            game = Game(row[3:5], *row[:3], tuple(ids), tuple(p.role for p in team), tuple(sources))
            yield raw, team, game, verified, "recovered"
        elif ids:
            yield raw, (), None, None, "stale"
        else:
            yield raw, team, None, verified, "legacy"


@dataclass(frozen=True, slots=True)
class Choice:
    kind: str
    uid: int | None
    candidates: tuple = ()
    actor: int | None = None
    evidence: str = ""


@dataclass(slots=True)
class Match:
    key: int
    season: tuple
    number: int
    played: str
    digest: str
    team: tuple
    choices: tuple
    decisions: dict
    batch: str | None
    dormant: bool = False

    @property
    def ids(self):
        return [c.uid for c in self.choices]

    @property
    def ready(self):
        return all(c.kind in ("native", "verified", "confirmed") for c in self.choices) and len(set(self.ids)) == 10


@dataclass
class Audit:
    token: str = ""
    counts: Counter = field(default_factory=Counter)
    kinds: Counter = field(default_factory=Counter)
    seasons: dict = field(default_factory=lambda: defaultdict(Counter))
    matches: dict = field(default_factory=dict)
    registry: dict = field(default_factory=dict)
    groups: dict = field(default_factory=lambda: defaultdict(list))
    players: set = field(default_factory=set)
    aliases: set = field(default_factory=set)
    history: list = field(default_factory=list)
    ready: list = field(default_factory=list)
    directory: dict = field(default_factory=dict)
    completed: set = field(default_factory=set)


def classify(player, candidates, decision=None, verified=None):
    if player.discord_id:
        return Choice("native", player.discord_id, evidence="ID recorded on roster")
    if decision:
        action, uid, actor = decision
        if action == "confirm" and (not verified or verified == uid):
            return Choice("confirmed", uid, candidates, actor, "Explicit scoped staff confirmation")
        if action == "defer" and not verified and candidates == (uid,):
            return Choice("held", uid, candidates, actor, "Excluded from Quick Review")
        if action != "confirm":
            return Choice("unresolved", None, candidates, actor, f"Staff decision · {action} {uid or ''}")
        return Choice("ambiguous", None, candidates, actor, "Snapshot conflicts with decision")
    if verified:
        return Choice("verified", verified, (verified,), evidence="Unique completed tournament snapshot and matching roster")
    if len(candidates) == 1:
        return Choice("probable", candidates[0], candidates, evidence="One normalized registration or snapshot alias only")
    if candidates:
        return Choice("ambiguous", None, candidates, evidence="Several identities recorded this alias")
    return Choice("unresolved", None, evidence="No matching registered or historical alias")


def scan(conn, directory=None):
    audit = Audit(directory=directory or {})
    digest = sha256()
    aliases = defaultdict(set)
    origins = defaultdict(set)

    def remember(uid, name, origin):
        if discord_id(uid) and isinstance(name, str) and name.strip() and uid not in range(900001, 900011):
            alias = alias_key(name)
            if not alias:
                return
            aliases[alias].add(uid)
            origins[alias, uid].add(origin)

    for uid, name, current in conn.execute("""SELECT discord_id,name,true FROM players
            UNION ALL SELECT discord_id,name,false FROM season_player_history ORDER BY 3,1,2"""):
        remember(uid, name, "current registration" if current else "season standings")
        if discord_id(uid) and uid not in range(900001, 900011):
            audit.registry[uid] = name
        digest.update(repr((uid, name, current)).encode())
    for uid, (bot, names) in sorted(audit.directory.items()):
        if not bot:
            for name in names:
                remember(uid, name, "Discord name")
        if uid in audit.registry:
            digest.update(repr((uid, bot, names)).encode())
    for sides in conn.execute("SELECT blue_team,red_team FROM betting_matches WHERE status='settled' ORDER BY id"):
        for side in sides:
            for uid, _, name in assigned(side) or ():
                remember(uid, name, "settled team snapshot")
    evidence = tournament_evidence(conn, None)
    for key in sorted(evidence, key=str):
        for item in sorted(evidence[key], key=repr):
            digest.update(repr(item).encode())
            for uid, _, name in item[2]:
                remember(uid, name, "tournament roster")
    rows = conn.execute(f"""WITH saved AS ({SAVED})
        SELECT number,date_played,winner,season,archived,relationship_ids,relationship_roles,
               relationship_mode,blue_team,red_team,source_key,
               l.fingerprint,l.identities,l.provenance,l.decisions,l.batch,version
        FROM saved s LEFT JOIN history_links l USING(source_key) ORDER BY source_key""").fetchall()
    for idx, raw in enumerate(rows):
        digest.update(repr(raw).encode())
        rows[idx] = raw[:-1]
        audit.seasons[raw[3:5]]["rows"] += 1
    results = list(resolve(rows, evidence))
    audit.counts.update(rows=len(rows), duplicates=len(rows)-len(results))
    for raw, team, game, _, status in results:
        for i, p in enumerate(team):
            if p.name != "Unknown player":
                remember(game.ids[i] if status == "native" else p.discord_id, p.name, "ID-backed roster")
        if team and raw[11] == fingerprint(raw):
            for i, player in enumerate(team):
                decision = raw[14].get(str(i))
                if decision and decision[0] == "confirm":
                    remember(decision[1], player.name, "previous staff decision")
    for name in sorted(aliases):
        digest.update(repr((name, [(uid, sorted(origins[name, uid])) for uid in sorted(aliases[name])])).encode())

    @lru_cache(8192)
    def suggest(player):
        name = alias_key(player.name)
        choice = classify(player, tuple(sorted(aliases.get(name, ()))))
        if choice.kind == "probable":
            if not selectable(audit, choice.uid):
                return Choice("ambiguous", None, choice.candidates, evidence="No eligible registered suggestion")
            label = ("Exact registered name" if audit.registry[choice.uid] == player.name else
                     "Unique normalized alias · " + ", ".join(sorted(origins[name, choice.uid])))
            return replace(choice, evidence=label)
        return choice

    for raw, team, game, verified, status in results:
        season = raw[3:5]
        totals = audit.seasons[season]
        audit.counts[status] += 1
        if game:
            totals["eligible"] += 1
            audit.counts["eligible"] += 1
            audit.players.update(game.ids)
            audit.kinds["linked"] += 10
            if status == "recovered":
                for i, player in enumerate(team):
                    if not player.discord_id:
                        audit.completed.add((season, player.name, game.ids[i]))
            if status != "recovered":
                continue
        if not team or status == "conflict":
            continue
        key, saved, _, provenance, decisions, batch = raw[10:]
        stamp = fingerprint(raw)
        decisions = decisions if saved == stamp else {}
        choices = []
        for i, player in enumerate(team):
            decision = decisions.get(str(i))
            choice = suggest(player)
            if decision or verified:
                choice = classify(player, choice.candidates, decision, verified.ids[i] if verified else None)
            if choice.kind == "confirmed" and not selectable(audit, choice.uid):
                choice = Choice("ambiguous", None, choice.candidates, evidence="Registration no longer eligible")
            choices.append(choice)
        m = Match(key, season, raw[0], raw[1], stamp, team, tuple(choices), decisions, batch)
        audit.matches[key] = m
        if game:
            continue
        repeats = Counter(alias_key(p.name) for p in team)
        suggested = Counter(m.ids)
        for i, c in enumerate(choices):
            if c.kind in ("probable", "held") and (repeats[alias_key(team[i].name)] > 1 or suggested[c.uid] > 1):
                choices[i] = Choice("ambiguous", None, c.candidates, evidence="Alias or candidate repeated in this roster")
        m.choices = tuple(choices)
        for i, c in enumerate(choices):
            audit.kinds[c.kind] += 1
            if c.kind == "native":
                audit.players.add(c.uid)
                continue
            name = team[i].name
            audit.aliases.add(name)
            audit.groups[season, name, c].append((key, i))
        if m.ready:
            audit.ready.append(m)
            totals["ready"] += 1
        if all(m.ids) and len(set(m.ids)) == 10 and not any(c.kind == "held" for c in m.choices):
            audit.counts["potential"] += 1
        elif any(m.ids):
            audit.counts["partial"] += 1
        else:
            audit.counts["unknown"] += 1
    # Even quarantined links must be undoable. Never rebind them to changed data.
    for raw in rows:
        key, stamp, ids, sources, decisions, batch = raw[10:]
        if batch and (key not in audit.matches or not audit.matches[key].batch):
            choices = tuple(Choice(kind, uid, actor=(decisions.get(str(i)) or [None]*3)[2],
                                   evidence="Inactive source") for i, (kind, uid) in enumerate(zip(sources, ids)))
            audit.matches[key] = Match(key, raw[3:5], raw[0], raw[1], stamp, (), choices, decisions, batch, True)
    audit.history = conn.execute("""SELECT id, happened,actor,action,batch,affected
        FROM history_events ORDER BY id DESC""").fetchall()
    digest.update(str(audit.history[0][0] if audit.history else 0).encode())
    audit.token = digest.hexdigest()
    return audit


def audit_history(directory=None):
    with database.connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        return scan(conn, directory)


class ReviewError(ValueError):
    """Safe to display privately."""


@dataclass(frozen=True)
class Preview:
    token: str
    actor: int
    action: str
    slots: tuple
    batch: str | None = None
    uid: int | None = None
    note: str = ""
    selections: tuple = ()
    expires: float = field(default_factory=lambda: time.monotonic() + TTL)

    @property
    def large(self):
        return len(self.slots) >= LARGE


def selectable(audit, uid):
    return uid in audit.registry and not audit.directory.get(uid, (False, ()))[0]


def group_editable(choice):
    return choice.kind in ("probable", "held") or (
        choice.kind == "confirmed" and choice.candidates == (choice.uid,))


def page_preview(audit, actor, selections):
    """Bind only the displayed groups to this approval. Exclusions remain pending."""
    if not 1 <= len(selections) <= 10 or len({g for g, _ in selections}) != len(selections):
        raise ReviewError("Select up to ten distinct groups.")
    slots, assigned = [], set()
    for group, _ in selections:
        choice = group[2]
        if group not in audit.groups or choice.kind != "probable" or not selectable(audit, choice.uid):
            raise ReviewError("Restricted or stale suggestion. Refresh the page.")
        for key, i in audit.groups[group]:
            m = audit.matches[key]
            if m.batch or m.choices[i] != choice or m.ids.count(choice.uid) != 1 or (key, i) in assigned:
                raise ReviewError("Conflicting assignment. Review this occurrence separately.")
            assigned.add((key, i))
            slots.append((key, i))
    if not slots:
        raise ReviewError("No available suggestions.")
    return Preview(audit.token, actor, "page", tuple(slots), selections=tuple(selections))


def preview(audit, actor, action, *, slots=(), batch=None, uid=None, note=""):
    if action == "apply":
        batch = "PCL-RECOVERY-" + secrets.token_hex(6).upper()
        slots = [(m.key, None) for m in audit.ready]
    elif action == "undo":
        if not batch:
            raise ReviewError("Specify the full batch ID from !historyrecoverylog.")
        slots = [(m.key, None) for m in audit.matches.values() if m.batch == batch]
    elif action in ("confirm", "reject", "unresolved", "revoke"):
        if len({key for key, _ in slots}) != len(slots):
            raise ReviewError("Select only one roster slot per match.")
        group = None
        for key, i in slots:
            m = audit.matches[key]
            c = m.choices[i]
            if len(slots) > 1:
                scope = (m.season, m.team[i].name, c)
                if not group_editable(c) or (group is not None and scope != group):
                    raise ReviewError("Review these occurrences individually.")
                group = scope
            if m.dormant or c.kind == "native" or (action == "revoke") != bool(m.batch):
                raise ReviewError("Select an editable historical occurrence.")
            if action == "revoke":
                if len(slots) != 1:
                    raise ReviewError("Revoke one occurrence at a time.")
                batch = m.batch
            if action == "confirm":
                if not selectable(audit, uid):
                    raise ReviewError("Select a registered player from the list.")
                if c.kind == "verified" and uid != c.uid:
                    raise ReviewError("Conflicting tournament evidence. Investigate the source.")
                if any(j != i and other.uid == uid and other.kind in ("native", "confirmed", "verified")
                       for j, other in enumerate(m.choices)):
                    raise ReviewError("That ID already occupies a different roster slot.")
    else:
        raise ReviewError("Unknown review action.")
    if not slots:
        raise ReviewError("No eligible changes in this scope.")
    return Preview(audit.token, actor, action, tuple(slots), batch, uid, note)


def commit(plan, actor, challenge="", directory=None, *, authorize=None):
    """Require fresh authority at entry and again inside the transaction before commit."""
    def check_access():
        if authorize is None or authorize(actor) is not True or time.monotonic() >= plan.expires:
            raise ReviewError("Review expired or access changed. No decisions were saved.")

    check_access()
    if plan.actor != actor or plan.expires <= time.monotonic():
        raise ReviewError("Expired or unauthorized confirmation. Refresh the audit.")
    if plan.action == "page":
        if challenge != "reviewed page":
            raise ReviewError("Review the displayed recommendations first.")
    elif plan.large and challenge != f"CONFIRM {len(plan.slots)}":
        raise ReviewError("Confirmation did not match the preview.")
    with database.connect() as conn:
        conn.execute("SET LOCAL lock_timeout='3s'")
        if not conn.execute("SELECT pg_try_advisory_xact_lock(741239551)").fetchone()[0]:
            raise ReviewError("Another administrator is applying changes. Refresh shortly.")
        # Re-read after locking all evidence. Ordinary analytics readers can continue.
        conn.execute("""LOCK TABLE players,season_player_history,matches,season_match_history,
            betting_matches,history_links,history_events IN SHARE MODE""")
        if conn.execute("SELECT to_regclass('riot_games')").fetchone()[0]:
            conn.execute("LOCK TABLE riot_games IN SHARE MODE")
        audit = scan(conn, directory)
        if audit.token != plan.token or plan.expires <= time.monotonic():
            raise ReviewError("Evidence changed or preview expired. Run !historyaudit again.")
        checked = (page_preview(audit, actor, plan.selections) if plan.action == "page" else
                   preview(audit, actor, plan.action, slots=plan.slots, uid=plan.uid, batch=plan.batch))
        if checked.slots != plan.slots:
            raise ReviewError("Scope changed. Refresh the preview.")
        action = plan.action
        updates, details = {}, []
        selected = {slot: enabled for group, enabled in plan.selections for slot in audit.groups[group]}
        changes = {}
        appearances = Counter((audit.matches[key].season, audit.matches[key].team[i].name)
                              for key, i in plan.slots if i is not None)
        for key, i in plan.slots:
            m = audit.matches[key]
            decisions = changes.setdefault(key, dict(m.decisions))
            ids = sources = batch = None
            if action == "apply":
                batch, ids, sources = plan.batch, m.ids, [c.kind for c in m.choices]
            elif i is not None:
                c = m.choices[i]
                decision = ("confirm" if selected[key, i] else "defer") if action == "page" else action
                decisions[str(i)] = [decision, plan.uid if action == "confirm" else c.uid, actor]
            resolution = decisions.get(str(i)) if i is not None else None
            self_confirmed = bool(resolution and resolution[:2] == ["confirm", actor])
            details.append(dict(key=key, season=m.season, number=m.number, digest=m.digest, slot=i,
                                decision=resolution, self_confirmation=self_confirmed,
                                alias=m.team[i].name if i is not None else None,
                                appearances=appearances[m.season, m.team[i].name] if i is not None else None,
                                self_links=[j for j, c in enumerate(m.choices)
                                            if i is None and c.kind == "confirmed" and c.uid == c.actor],
                                candidates=list(m.choices[i].candidates) if i is not None else [],
                                links=[[j, c.uid, c.kind, c.actor, c.evidence] for j, c in enumerate(m.choices)
                                       if (i is None or i == j) and c.kind != "native"]))
            updates[key] = (key if key > 0 else None, -key if key < 0 else None,
                            m.digest, Jsonb(decisions), batch, ids, sources)
        with conn.cursor() as cur:
            cur.executemany("""INSERT INTO history_links
                (live_id,archive_id,fingerprint,decisions,batch,identities,provenance)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT(source_key) DO UPDATE SET fingerprint=excluded.fingerprint,
                decisions=excluded.decisions,batch=excluded.batch,identities=excluded.identities,
                provenance=excluded.provenance""", list(updates.values()))
        conn.execute("""INSERT INTO history_events(actor,action,batch,affected,detail)
            VALUES (%s,%s,%s,%s,%s)""", (actor, action, plan.batch, len(details),
            Jsonb(dict(note=plan.note, target=plan.uid, matches=details))))
        check_access()


def event_detail(event_id, index):
    with database.connect() as conn:
        return conn.execute("""SELECT detail->>'note', detail->>'target', detail->'matches'->%s::int
            FROM history_events WHERE id=%s""", (index, event_id)).fetchone()
