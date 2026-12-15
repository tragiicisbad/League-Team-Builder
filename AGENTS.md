# League Team Builder

Before changing code, read [the team guide](team/README.md), [active work](team/ACTIVE.md), [future changes](team/FUTURE.md) and [recent changes](team/CHANGELOG.md). Follow the claim and handoff steps in the guide.

Check the latest shared main branch for overlapping work. If you cannot verify or publish a claim, tell your teammate it is local and coordinate with the team before overlapping edits. Never overwrite another person's work.

Keep the board current as part of each change. Include the task ID in the branch or PR and record what you tested. Keep tokens, .env contents, database records and player information out of shared notes.

## Railway and Native Ticket Configuration

Before troubleshooting Railway, native tickets, signup testing, onboarding, or Discord ticket permissions, read the [Railway ticket handoff](docs/railway-ticket-handoff.md). It covers reported errors, configuration, diagnostics, and acceptance tests. Update it when ticket startup or deployment requirements change.

## Discord command changes

New and changed commands must include reviewed [directory metadata](docs/command-directory.md) for category, access, description, argument examples, feature conditions and destructive impact or explicit exclusion. Update this information with permission and behavior changes. Run `python -m unittest discover -s tests -p test_command_directory.py` and resolve unclassified registrations before merging. Never maintain a separate Discord message list.
