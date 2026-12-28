# Private rating-gap report

Run `python rating_gap_report.py PRIVATE_EXPORT NEW_OUTPUT` from the bot checkout. The input must contain `matches.csv`, `players.csv`, `picks.csv` and `coverage.json` from one run of `draft_analysis_export.py`. The report works offline and does not query the bot or change the database. It refuses to replace a directory. Use a private location outside the checkout and any served website.

* `report.html` opens without a network connection or scripts. Expand a queue and group, then a role.
* `summary.json` contains counts, uncertainty and breakdowns by queue and evidence.
* `matchups.csv` has five rows per included game. Team, role and other-four gaps are Blue minus Red. The match key joins to the source export only. Missing values are blank. A zero gap is a real tie. The team outcome repeats across roles, so count distinct games.

## Which results count?

The tool checks file counts, keys, side and role coverage, outcomes, rating reconciliation and draft orders when available. Use only a trusted, unedited export. Structural checks cannot authenticate an export or identify overlapping seasons with different keys.

Each of Draft, Open, Diamond and Emerald is reported separately when available. Known rematches are excluded. **Unchanged** requires an original game, a locked or draft snapshot, explicit zero swaps and an unchanged lineup. **Changed** includes swapped rosters even if another swap restored the starting roles. **Other** includes legacy records, unknown series or swap history, pre-settlement observations and historical film evidence. An old row can count for a recorded team total even when no individual rating is available. Only complete assigned-role snapshots reconciling to both team totals support lane comparisons. Present-day profiles, projected teams and inferred pick orders do not qualify.

**Switched** separates otherwise unchanged Open games that entered team generation as Captains. A later approved exchange takes precedence and places the game under **Changed**. Check both mode columns in the private CSV. Missing original mode does not establish a vote outcome.

Use the first-pick sample only for unchanged drafts with directly recorded first side, consistent original and final captains, and matching roles. The first picker might differ from the priority winner. The report counts manual actions separately from automatic allocations. A missing order contributes no observed actions. Only the dedicated complete-order count establishes coverage.

## Which gaps matter?

The default bands are 1–199, 200–399, 400–999, 1,000–1,999 and 2,000+. The 150–250 and exact 200 views overlap the bands. A win belongs to the higher-rated player's **team**. Compare matchups when the other four teammates together were ahead, tied or behind. The opposition analysis counts each game once and checks whether both teams had a gap of at least 1,000. Use `--opposition 500` to repeat with a different threshold in a new output folder.

Gold is separate. The optional `LaneGoldDiff15` comes from verified position-matched pairs in the exporter. Two opposite values are required. The higher-rated player can be ahead, tied or behind at that time. A blank is unknown, including when no verified timeline exists. These comparisons cannot establish lane victory, player skill or causality.

Wilson 95% intervals describe sampling uncertainty for one call per game under independence. Repeated players, selection, evolving ratings and examining many thresholds limit those intervals. The report omits the interval if a game contributes more than one decision to that row. Define a rule before looking at a fresh set of games and check whether it still holds.

## Private workflow

Use the bot's Python environment and a read-only connection configured outside the command line. Never run database setup as part of analysis. Choose a new private directory each time.

```sh
python draft_analysis_export.py /private/season-export
python rating_gap_report.py /private/season-export /private/season-report
python draft_analysis_export.py /private/history --season-name "$SEASON" --archived-at "$ARCHIVE_STAMP"
python rating_gap_report.py /private/history /private/history-report
```

Both archive selectors must match exactly. Archived rows are never joined to live tables by reused game number. Old archives can lack post keys and supporting facts. The active query uses a repeatable read-only transaction against one current title season. Use the anchor and original-file check in [the recording guide](draft-records.md) to restrict a comparison to later games. Never concatenate separate exports by their player codes. Use a single export for repeated-player work within a season.

The default export omits optional performance metrics. Add `--include-performance` only in the approved private context. It cannot enable collection. In `coverage.json` inspect per-mode counts, excluded records, direct and reviewed captain pairs, missing or conflicted sources, expected and available player slots, fields with observations, full matrices, real decisions, automatic allocations and paired observations. The denominator for available roles is five per game, and for player fields ten per game. Pair observations require two comparable players. An observed zero counts. Unknown swap counts are distinct from zero.

* Positive match gaps favor Blue. Player differences use the player's own perspective. The full team gap is the difference of the five-player sums, not an average. Lock ratings and roles remain available even after accepted exchanges. Draft roles come from the earlier confirmed draft only. Compare `DraftOverallMMR`, `OverallMMR`, `LockMMR` and `preMMR` for pre-pick player rating, lock player rating, initial assignment and final assignment. Incomplete or conflicting assigned ratings suppress the entire set from role comparisons.
* Results can have a valid team total without complete role ratings. Unknown modes are excluded with a reason. A direct first side can survive an incomplete sequence. The main first-pick comparison also requires consistent original and final captains and no swaps. Priority, paid auction context, draft order and map side are separate.
* The report compares Diamond-or-above Solo/Duo counts only with ten ranked labels. Unranked is distinct from a known lower tier. First-choice counts require ten specific primary roles. Film labels can come from a later profile snapshot. Do not treat them as verified signups.
* Disagreement rows count only games where both rules favor a team and they favor opposite sides. The first rule receives the W or L. Also inspect games where the remaining four players differ by at most 200 **combined** points, separately from the focal role's rating gap. That filter, the 150–250 zoom and the 1,000-point opposing gap are descriptive choices.
* The analysis covers completed games. Neither a rating margin nor a gold observation measures a causal effect. Repeated players, rematches with missing lineage, selection into a mode and missing timelines can all bias comparisons. Retain the exact export, thresholds and cut date privately for a later independent check.
