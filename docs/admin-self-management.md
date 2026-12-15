# Administrator self-management

In the PCL server, the guild owner, a member with Discord Administrator, or a member holding the exact **Admin** role defined by `pcl_roles.ADMIN_ROLE_NAME` may manage their own registration. No second approval, new role, environment flag or developer mode is required. Keep that role restricted and uniquely named. Native Discord permissions still govern channel access and the bot's ability to synchronize roles.

## Authorization audit

| Surface | Policy |
| --- | --- |
| Native checklist and dashboard | Administrators may claim, release, rename, set wait states, hold, cancel or resume auto-close, and confirm closure of their own ticket. A named Admin outside configured support can query only their own case. Existing claimant and channel checks apply. |
| Assignment | No taking over a claim, transfer to the owner or transfer to the current claimant. Release first, then the administrator can claim their own open ticket. |
| Ratings and verification | Self-service for administrators includes `!edit`, `!setrank`, `!setrating`, `!setrolerating`, `!setavoidrole`, dashboard preferences, peak preview, evidence review, ratings and verification. Direct staff commands now enforce the same self-target rule as the editor. Selections are separate for each editor. Ordinary signup and personal role preferences remain available. |
| OP.GG | The owner still submits through the player form. Administrators can manage their own public link, including individual and bulk review, replacement, removal and submission approval or rejection. The private review channel, existing consent, Verified status and ownership checks still apply. |
| Returning players | Administrators may review their own case. Existing moderation checks, evidence requirements, cycle freshness, reassessment, active restrictions and native-only permissions still apply. |
| Exclusions | Moderators, support-only members and ordinary players cannot use these administrative self-actions. Queue discipline still requires another moderator. Historical identity self-confirmation keeps its own policy. No change to resets, deletions, migrations, setup, sandbox isolation, captain controls, profile comparisons or private session ownership. |

## Implementation and recovery

Use `self_management.allowed` for the specific target, with the existing feature check for everyone else. Fetch the actor again before a consequential action. Never persist or reuse a SelfGrant across interactions. OP.GG writers reject self-updates without a matching actor and guild. Staff status alone never enables the exception.

Private `ticket_activity` records include **Administrative self-action**, administrator, target, event time, action, ticket where applicable and relevant changes. Existing account audit and dashboard history remain in place. The closure transaction creates a matching `native_ticket_self_closures` checkpoint for a confirmed owner closure. The worker may resume that already committed decision after a restart without relying on the actor's current role. A missing or mismatched checkpoint blocks cleanup. The usual channel identity, archive destination, transcript parts and archive receipt checks still run. Never fabricate a checkpoint or delete a channel to clear an error.

Deploy through the normal reviewed release. Native ticket initialization creates the additive table automatically. Before rollback, let committed self-closures finish or retain the channels for recovery with the corrected build. Older workers reject owner closures. Keep the table and audit history.

## Isolated Discord acceptance

1. Use a test guild, disposable database and private archive. Test separate owner, Administrator, Admin-only, Moderator-only and ordinary accounts.
2. Open a real fixture signup. Claim, unclaim and reclaim. Try managing another claimant's ticket. Remove Admin before confirming **Close** and verify no archive or deletion. Repeat for OP.GG replacement.
3. Restore Admin. Review a consented submission, edit a role rating and use **Set Peak Rank**. Verify a missing-evidence case needs its existing confirmation. Verify a valid case once. Cancel and resume the five-minute countdown. Check the private audit and ensure ordinary and Moderator self-actions fail.
4. Repeat on a returning fixture requiring reassessment. Confirm approval remains blocked until every review is complete.
5. Revoke archive upload in the isolated guild, confirm self-closure and verify channel retention. Restore access and restart. Verify a single complete private transcript, deletion of only the original managed channel and no duplicate after another restart. Check another player's normal staff workflow.
