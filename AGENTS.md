# League Team Builder

Before changing code, read [the team guide](team/README.md), [active work](team/ACTIVE.md), [future changes](team/FUTURE.md) and [recent changes](team/CHANGELOG.md). Follow the claim and handoff steps in the guide.

Check the latest shared main branch for overlapping work. If you cannot verify or publish a claim, tell your teammate it is local and coordinate with the team before overlapping edits. Never overwrite another person's work.

Keep the board current as part of each change. Include the task ID in the branch or PR and record what you tested. Keep tokens, .env contents, database records and player information out of shared notes.

## Railway and Native Ticket Configuration

Before troubleshooting Railway, native tickets, signup testing, onboarding, or Discord ticket permissions, read the [Railway ticket handoff](docs/railway-ticket-handoff.md). It covers reported errors, configuration, diagnostics, and acceptance tests. Update it when ticket startup or deployment requirements change.

## Discord command changes

New and changed commands must include reviewed [directory metadata](docs/command-directory.md) for category, access, description, argument examples, feature conditions and destructive impact or explicit exclusion. Update this information with permission and behavior changes. Run `python -m unittest discover -s tests -p test_command_directory.py` and resolve unclassified registrations before merging. Never maintain a separate Discord message list.

## Mandatory DevHub reporting

Every agent follows [GitHub milestone reporting](team/devhub/README.md) without waiting for a request. Read the collaboration guide, fetch main, inspect claims, PRs and recent reports with `python team/devhub/scripts/report.py identify --project CLAIM`. Match the existing project and land the shared claim first. Use the reporter with `--publish` for start, meaningful progress, checklist changes, blockers, tests, the implementation PR and completion with outstanding acceptance. Run `python team/devhub/scripts/report.py validate --remote` before handoff. Resume a paused session with `unblock` instead of starting over. Use your own GitHub identity. Never share credentials or publish private data. The personal plugin is optional. Reuse IDs and avoid duplicate notes. If offline, keep a local handoff, flag missing shared visibility and reconcile before retrying. Agents cannot approve, retire or certify release.
