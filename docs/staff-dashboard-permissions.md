# Staff dashboard permissions and audit

The configured PCL guild is the only supported guild. The server owner has effective Discord Administrator permissions. Admin and Moderator are the established named staff roles. Membership, a player registration or Verified alone grants no dashboard access.

| Operation | Moderator | Admin | Owner or Discord Administrator |
| --- | --- | --- | --- |
| Open panel, operational data and private navigation | Yes | Yes | Yes |
| Queue, results, swaps, standings and supported player edits | Existing staff rules | Existing staff rules | Existing staff rules |
| Open Queue one-game lane exception | Yes | Yes | Yes |
| Voice status, countdowns, move, recall and repair | Yes | Yes | Yes |
| Voice setup, destination changes and confirmed emergency cleanup | No | No | Yes |
| Account, verification and return self-management | No | Yes | Yes |
| Ticket details and verification | Configured support role and channel access | Same for other users | Channel and feature checks |
| Rename, reassignment, unclaim and wait states | Current claimant only | Same | Same |
| OP.GG player management, missing tracker, reviews and sync | Yes | Yes | Yes |
| OP.GG panel configuration, repair, diagnostics and disable | No | No | Yes |
| Queue decisions | Another player only | Same | Same |
| Team activity | When enabled | When enabled | Yes |
| Audit Center, individual staff metrics, summaries and filtered CSV | Yes | Yes | Yes |
| Undo supported player edits | Other players with editor access | Editor rules including self-management | Editor rules including self-management |
| Dashboard setup and configuration | No | No | Yes |
| Historical identity review and undo | No | Yes | Yes |
| Seasonal title diagnostics and optional achievement hook | No | No | Yes |
| Season transition | No | [Season Management](season-management.md) with typed confirmation | Same |

A support-only role does not grant dashboard access. General staff roles alone do not grant private ticket access. A claimant must still have the configured ticket authority. Never grant a staff role to a player for troubleshooting. Only [self-managing administrators](admin-self-management.md) can review their own return. Queue discipline always requires another staff member. Solo historical approvals remain governed by the historical service.

## Destination checks

- Use a normal server text channel. Deny View Channel to @everyone and all unrelated roles. Grant View Channel and Read Message History to the configured staff roles. Discord Administrators retain implicit visibility. At least one named staff role must exist.
- Remove individual View Channel allows except the bot. Check category sync and effective channel overrides. Unsupported channel types are excluded from selection. The bot uses cached guild text channels and fetches the specific destination for validation.
- The bot needs View Channel, Read Message History, Send Messages, Embed Links and Manage Messages. Optional creation requires Manage Channels and sufficient permission to assign the requested overwrites. The existing role synchronization service needs Manage Roles and correct hierarchy. Never grant the bot Administrator.
- Publication checks the stored destination, bot ownership and either the legacy guild marker or reserved V2 container ID before editing. New posts start with an inert marker. If access becomes unsafe, the worker stops sensitive edits and attempts to replace sensitive content and controls with an inert container. Discord can expose a previously sent message between a permission change and detection. Restrict the channel immediately if the bot loses access.
- Shared controls require the current guild, configured channel and saved message. Private menus bind the initiating user and recheck current staff membership and channel access. The private setup wizard runs in DMs with the originating server and administrator bound. Feature-specific interactions use native checks. Losing server access blocks further dashboard operations. Private menus expire and can be reopened from the permanent panel.

## Storage and attribution

`pcl_staff_panel` has one row per guild. It holds active and candidate channel/message IDs, attempt time, revision, enabled flag, JSON preferences, digest, last successful check and sanitized failure class/reference. The bot needs schema creation and migration rights, SELECT, INSERT and UPDATE. Setup uses PostgreSQL advisory locks. An active publish holds a session lock across Discord requests without a long data transaction.

`pcl_staff_actions` stores dashboard confirmations and managed command requests. The primary key is the Discord request ID. Fields include guild, actor, module, action, resource, selected before/after descriptions, optional reason, creation time and outcome. `pcl_staff_recent` supports recent guild history. Reservation occurs before execution. Finalization transitions a pending request once. A failed or pending operation can have partial external effects. Review authoritative state before retrying. No interface edits or deletes finalized records.

Native flows such as peak verification, public account changes, submission decisions, discipline, history and achievements retain their original audit and reason storage. The [Audit Center](staff-audit.md) shows selected attributable event metadata across entry points without exposing evidence, free-form details or URLs. Native activity cannot always establish which menu launched an operation. Never add the native and dashboard totals together. Ticket and moderation reasons stay in restricted source records. Ticket transcripts stay in the configured private archive.

Diagnostics show operational checks and safe references only. Escalate a failure with the timestamp, operation and reference. Keep credentials, raw exceptions, player data and private content out of public reports.
