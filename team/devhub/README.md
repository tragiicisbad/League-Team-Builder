# GitHub reporting for PCL DevHub

Every coding agent reports milestones automatically. The repository is public. Use short public engineering summaries only. Exclude credentials, personal data, private board content, ticket information, player data, logs and environment files. Review text before sending. Validation is a guardrail, not a secret scanner.

## One-time setup

Use Python 3.10+, Git and GitHub CLI on Windows, macOS or Linux. Use your own existing authenticated github.com account with repository push access. Run `gh auth status` locally. Never share credentials. No owner plugin, shared key, extra service or scheduled runner is required.

## Agent checklist

1. Fetch main and read the collaboration board. Check existing IDs with `identify` and compare open PRs. Reuse an existing claim and approved DevHub ID where applicable. The suggestions claim maps to PCL-95abe4de. Keep acceptance work separate.
2. Follow the normal board-only claim procedure. Start from updated main after the claim lands. A report cannot claim work or approve an idea.
3. Publish meaningful milestones without prompting the developer. Replace the example ID below. Omit `--publish` for a local preview. Pass `--devhub PCL-xxxxxxxx` for an existing manual card. Use the same ID throughout. Never create another card for an existing project.
4. Use one worktree per agent. The session ID persists under the worktree Git directory. For parallel agents in one checkout, each must pass its own stable `--session` UUIDv4 and `--agent` label. Use the same agent session to unblock.
5. Record checks, PR number, handoff and remaining acceptance. Validate before handoff. Preserve the claim on main until implementation merges.

```sh
python team/devhub/scripts/report.py identify --project example-project-01
python team/devhub/scripts/report.py start --project example-project-01 --title "Example" --note "Claim landed" --publish
python team/devhub/scripts/report.py task --project example-project-01 --note "Validate fixtures" --publish
python team/devhub/scripts/report.py progress --project example-project-01 --percent 50 --note "Core implementation done" --publish
python team/devhub/scripts/report.py done --project example-project-01 --note "Validate fixtures" --publish
python team/devhub/scripts/report.py blocked --project example-project-01 --note "Waiting for dependency" --publish
python team/devhub/scripts/report.py unblock --project example-project-01 --note "Dependency available" --publish
python team/devhub/scripts/report.py test --project example-project-01 --percent 85 --note "Unit tests passed, integration pending" --publish
python team/devhub/scripts/report.py pr --project example-project-01 --pr 123 --percent 90 --note "Regression checks passed and PR opened" --publish
python team/devhub/scripts/report.py complete --project example-project-01 --integration "Review pending" --deployment "Pending" --verification "Needs acceptance" --note "Implementation handed off" --publish
python team/devhub/scripts/report.py validate --remote
```

Use exact checklist labels for task and done. Optional fields include description, priority, dependency, branch and full commit SHA. Use 0 for an identified idea on the board, 10 after investigation and claim, 25 underway, 50 core, 75 integrated, 85 testing and 90 only with passing tests and an open PR. Omit the percentage when unchanged. Blockers preserve progress. GitHub merge evidence supports 95. Only human developers decide approval, retirement, release and 100% live acceptance. Deployment and verification notes are evidence only.

## Resume and verify

Run `identify --project CLAIM` first. If resuming, recover the prior session UUID from the signed blocked event on the reporting branch. Publish `unblock` with that UUID, the existing claim and the prior PR number. Use the same developer account and worktree session. Skip `start` for a resumed project. Each developer clears only their own blockers. Carry forward progress only when supported by the existing evidence.

Run `python team/devhub/scripts/report.py validate --remote` to check local files and the remote chain. This fetches the reporting branch, checks GitHub signatures and account IDs, follows parents to the pinned anchor and compares each committed file with its signed JSON. The summary lists actual authors and blocked sessions. Local validation alone cannot confirm remote events. The remote check requires network access and the expected origin.

Each editor should publish a real milestone for their own claimed work. Confirm its SHA and author on GitHub, then compare the activity timeline and PR in DevHub. Check that a repeat sync adds no duplicate, that a pause survives refresh, and that resuming the same session clears it. Check the sync status for failed resources and compare the latest report SHA and PR head before confirming live acceptance.

## Transport and recovery

Each publish creates one GitHub-signed single-parent commit on `devhub-reports-v1` using GraphQL createCommitOnBranch and an expected head. One schema v1 JSON file under `team/devhub/updates/<event UUID>.json` accompanies the identical JSON message body. The Site reads the signed body to avoid per-file calls. Never merge, rebase, delete or force-push that branch. It starts at 01011f20f3c64b52320b9040924c76b5a7bebccc. Do not stage reporting files on feature branches. Only publish needs GitHub write access. No source push is necessary for visibility. Branches, commits and PR evidence require normal pushes.

If unavailable, keep a public-safe local handoff outside tracked files, mark shared status unverified and continue only within existing claims. After recovery run identify (last 100 commits), check the reporting branch for ambiguous deliveries and publish missing milestones once. Never request another developer's credentials. Keep schema v1 readable. Add a versioned parser and fixtures on both sides before using a newer version.

## Site reconciliation (deployed v8)

An open, visible DevHub tab requests sync every five minutes. GitHub activity → Preview sync reads a proposed snapshot without applying board changes. Manual refresh shares the server lease, cache, 30-second coalescing and rate-limit backoff. Closing every tab pauses polling until the next visit or owner sync. Reports remain on GitHub.

The private Site validates repository identity, GitHub web-flow signatures, approved numeric author IDs and the schema. The CLI checks current repository push access. Revoke a departing developer in GitHub, Site access and both ID allowlists. Untrusted forks are excluded. GitHub owns claims, commits, branches, PR status and available checks. Reports supply activity in signed branch order, deduplicated by event UUID. Manual Site decisions, votes, attachments, discussions and priorities stay on the Site. Use matching IDs and avoid repeating notes through the optional owner plugin.

Normal cycles make up to four REST requests plus changed team files from raw GitHub. Supplemental branches, checks, merge authors and reviews rotate. Shared unauthenticated capacity can run out. Wait for the displayed retry time. On incomplete history or repeated failures verify branch continuity and last successful SHA before retrying. Check recent PRs directly when no checks appear. The Site uses bounded history windows and preserves its last snapshot on failure. Never infer deployment from a merge.

To roll back, revert the reporting PR, stop publishing and restore the prior private Site version with its original audience. Retain the reporting branch and board database. Do not reset existing projects.


## Pending synchronization candidate

The private candidate separates cached dashboard reads from authenticated GitHub updates. A dedicated receiver and owner-approved GitHub App require separate configuration. Follow the [independent acceptance checklist](acceptance.md) after authorization. Keep using the same signed reporting protocol and never share credentials. Current v8 behavior above remains applicable until the owner verifies deployment.
