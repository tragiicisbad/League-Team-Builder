# Future changes

Add, edit, reorder or remove proposals here. Move an item to [Active work](ACTIVE.md) when claimed. Describe what would count as done so another teammate can pick it up.

```md
## task-id — Short title
- Goal — What should change for users?
- Done when — Observable result or test
- Notes — Dependencies, relevant files or open questions
```

## Proposed work

## 70xrightt-captains-03 — Select the two lowest-rated captains
- Goal — For Captains Draft only, always select the two eligible players with the lowest PCL ratings as captains instead of selecting two closely rated players.
- Done when — The two lowest-rated eligible players are consistently selected, rating ties are handled predictably, and staff replacement controls respect the lowest-rated requirement. Alternating draft picks and randomized priority and side selection remain intact.
- Notes — Deferred until explicitly authorized. Depends on the resolution of [PR #1](https://github.com/tragiicisbad/League-Team-Builder/pull/1) and [PR #2](https://github.com/tragiicisbad/League-Team-Builder/pull/2). Expected implementation files are `bot.py` and `tests/test_captains.py`.

## Ideas to check

The original [project notes](../docs/notes) mention Riot API support, season stats, player stats, leaderboards and live game tracking. Some of this already exists. Check current behavior and list only specific missing features above.
