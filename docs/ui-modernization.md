# Discord modernization checklist

Task 70xrightt-discord-ui-01. Work in an isolated checkout. The profile claim and staff dashboard are separate.

| Status | Interface inventory | Owner files |
|---|---|---|
| Implemented | Container composition, severity, progress, timestamp, nested discovery, ownership and session lifecycle | pcl_ui.py |
| Implemented | Launcher, signup, waitlist, expiry, ready check, priority recovery, penalty DMs and confirmations | bot.py, queue_recovery.py, queue_enforcement.py, queue_commands.py |
| Implemented | Team generation, captain role selectors and pick controls, confirmation, cancellation, results and history | bot.py |
| Implemented | Ratings, win rate, role and Mayrams standings, seasonal boards, titles, ceremony and Hall of Fame | bot.py, season_standings.py, seasonal_title_discord.py, seasonal_title_admin.py |
| Implemented | Account setup, submissions, review queue, public link cards, missing tracker and import previews | opgg_submissions.py, opgg_management.py |
| Implemented | Signup, checklist, staff management, evidence, peak preview, return, manual override, reminders, countdown and archival | ticketing.py, returning.py, ticket_completion.py, ticket_reminders.py, signup_sandbox.py, ticket_activity.py |
| Implemented | Registration, editing, role forms, command feedback, historical identity review and diagnostics | bot.py, history_recovery_discord.py |
| Preserved | Staff dashboard shared and ephemeral navigation, interaction health | staff_dashboard*.py |
| Reserved | Profile, role analytics and relationships | 70xrightt-profile-v2-01 |

The baseline uses embed builders with flat controls and view-only edits. Several persistent services identify their messages by embed footer. Conversion must include readers, message updates, timeout edits and transcript capture. Preserve plain text for short feedback, native modals for input and files for evidence.
