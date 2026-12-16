# Independent reporting acceptance

The private Site and isolated relay are deployed. The repository owner must enable signed webhook deliveries. Confirm a real delivery in GitHub App delivery history and match the imported SHA in GitHub Sync Health. Continue using the reporter from PR #131. Keep the board private. Do not attach a personal token or let one developer publish for another.

## Run independently

70xrightt, cxal-dev and tragiicisbad each use a separate Codex session, own GitHub account and distinct real approved claim. Work concurrently after owner-approved staging or activation. Use the same checkout throughout each session. Do not create duplicate claims, artificial blockers or dummy public milestones.

1. Fetch main, read the collaboration board and verify your own identity with `gh api user --jq .login`. Set CLAIM to your claim ID. Run `python team/devhub/scripts/report.py identify --project CLAIM` with CLAIM replaced throughout. Record the session UUID locally. Land the board claim before starting. For an existing manual association append `--devhub PCL-xxxxxxxx` with the correct ID to every write.
2. Close all dashboard tabs. Each agent runs the commands below at real milestones with accurate public-safe notes. Replace SESSION with your original UUID, NUMBER with your own PR number and all text placeholders with genuine evidence. Use identical checklist labels. For an existing paused session skip start and use unblock with the original session and PR.

```sh
python team/devhub/scripts/report.py start --project CLAIM --session SESSION --title "Project title" --note "Claim landed" --publish
python team/devhub/scripts/report.py task --project CLAIM --session SESSION --note "Checklist label" --publish
python team/devhub/scripts/report.py progress --project CLAIM --session SESSION --percent 25 --note "Work performed" --publish
python team/devhub/scripts/report.py blocked --project CLAIM --session SESSION --note "Actual dependency" --publish
python team/devhub/scripts/report.py unblock --project CLAIM --session SESSION --note "Resolution" --publish
python team/devhub/scripts/report.py done --project CLAIM --session SESSION --note "Checklist label" --publish
python team/devhub/scripts/report.py test --project CLAIM --session SESSION --note "Tests and results" --publish
python team/devhub/scripts/report.py pr --project CLAIM --session SESSION --pr NUMBER --note "Review requested" --publish
python team/devhub/scripts/report.py validate --remote
```

3. For each milestone compare signed SHA, session, author ID and timestamp to the service-side snapshot before any manual refresh. Record receipt and first visible time privately. Verify the saved blocker survives reopening and only the matching developer and session can clear it. Reopen all three accounts and compare main, report checkpoint, claims, tasks, heads, reviews and checks. Repeat a read and a permitted sync and verify one card and event per ID. Confirm manual decisions and history remain intact.
4. Observe a normally authorized merge and confirm the correct PR and head, independent of deployment. Use the normal complete report with integration, deployment and remaining verification once appropriate. Never merge solely to test the board.

| Evidence required | 70xrightt | cxal-dev | tragiicisbad |
|---|---|---|---|
| Separate identity, claim and session | pending | pending | pending |
| Closed-tab delivery within 60 seconds, simultaneous work | pending | pending | pending |
| Start, progress, checklist and pause/resume | pending | pending | pending |
| Test evidence, PR, reviews, checks and merge | pending | pending | pending |
| Same snapshot and no duplicates after repeated reads | pending | pending | pending |

Record genuine observations before changing this table. Only humans can accept a release.
