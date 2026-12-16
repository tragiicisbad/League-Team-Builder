# League Team Builder • Team workspace

All three teammates and their AI assistants can edit these Markdown files. For an assistant that doesn't load AGENTS.md automatically, paste this at the start of a session.

> Read AGENTS.md and team/README.md. Check the latest shared board and changelog for my task. Tell me if anyone is working on it or it already shipped. Help me claim it before editing and update the team files when done.

## How to work together

1. **Check first.** Fetch origin and check [Active work](ACTIVE.md), [Future changes](FUTURE.md) and [Changelog](CHANGELOG.md) on the latest main. Check open pull requests too. Search by feature and files, even if the titles differ.
2. **Claim the task.** Move its entry from Future to Active, or add a new Active entry for an urgent fix. Use a unique ID like `alex-queue-01`. List your GitHub username, branch and files or functions you expect to touch. Get this small board change onto shared main before coding. A local edit or private branch is invisible to the others. If main requires review, merge a board-only PR first.
3. **Check again.** Refresh main after the claim lands. If claims overlap, agree on one owner or split the scope before editing. When Git reports a conflict, keep unrelated entries and recheck for duplicate claims.
4. **Work on your own branch** from updated main. Update Active when scope changes, work is blocked or a PR is ready. If you stop, move unfinished work back to Future with a handoff note and branch link. Remove canceled tasks. Coordinate before taking over anyone else's claim.
5. **Finish in the code PR.** Remove your Active entry and add a dated [Changelog](CHANGELOG.md) entry in the same change as the code. Put remaining work in Future. This keeps the claim visible on main until the code merges. If a PR closes unmerged, release the claim separately.

## Stacked pull requests

1. Land the board-only claim in `main` once authorized. Keep the implementation PR open.
2. Retarget the implementation PR to `main`. Fetch and check its full diff, including the claim removal. Recheck tests and reviews after synchronization.
3. Immediately before merging, confirm GitHub shows `main` as the base. After merging, fetch and check that the merge commit is an ancestor of `origin/main`, or verify the resulting files if changes were squash-merged or rebased. Treat the work as integrated and release its claim only when the implementation is present on shared `main`.

## Where to look

- Discord commands and queues live in `bot.py`. Storage lives in `database.py`.
- Ratings, standings and Riot integration have separate Python modules at the repo root.
- For native ticket configuration and deployment diagnosis, use the [Railway ticket handoff](../docs/railway-ticket-handoff.md).
- Check `website/README.md` before changing the site. Include relevant files under `frontend/` and `website/` in your claim.
- Run relevant tests from `tests/`. For frontend changes run `npm run build` in `frontend/`. Record skipped checks and why.

## Discord command changes

New and changed commands must include reviewed [directory metadata](../docs/command-directory.md) for category, access, description, argument examples, feature conditions and destructive impact or explicit exclusion. Update this information with permission and behavior changes. Run `python -m unittest discover -s tests -p test_command_directory.py` and resolve unclassified registrations before merging. Never maintain a separate Discord message list.

## Mandatory DevHub reporting

Every agent follows [GitHub milestone reporting](devhub/README.md) without waiting for a request. Read the collaboration guide, fetch main, inspect claims, PRs and recent reports with `python team/devhub/scripts/report.py identify --project CLAIM`. Match the existing project and land the shared claim first. Use the reporter with `--publish` for start, meaningful progress, checklist changes, blockers, tests, the implementation PR and completion with outstanding acceptance. Run `python team/devhub/scripts/report.py validate --remote` before handoff. Resume a paused session with `unblock` instead of starting over. Use your own GitHub identity. Never share credentials or publish private data. The personal plugin is optional. Reuse IDs and avoid duplicate notes. If offline, keep a local handoff, flag missing shared visibility and reconcile before retrying. Agents cannot approve, retire or certify release.
