# Ranked history for onboarding

## What staff can use now

Native tickets and staff peak previews link the submitted OP.GG and corresponding League of Graphs account. **View Profiles** in the ticket and **View All Accounts** in the private preview expose every submitted account for review. In `!edit`, **Check Ranked History** opens the same private, authorized preview. Public `!profile` uses only the existing staff-approved public OP.GG association. Following a link opens a provider page. The bot sends no provider requests, and a link does not establish account existence, ownership, historical coverage, or rank.

The URL builder reuses the validated OP.GG identity and emits `https://www.leagueofgraphs.com/summoner/<region>/<game-name>-<tag>`. League of Graphs uses an encoded plus (`%2B`) for spaces in these routes and percent-encoded UTF-8 for international characters. The supported regions are `na`, `euw`, `eune`, `kr`, `br`, `jp`, `lan`, `las`, `oce`, `tr`, `ru`, `me`, `sg`, `tw`, and `vn`. Legacy `ph` and `th` route to `sg` after Riot's SEA consolidation, retaining the submitted Riot ID and tagline. An unresolved Riot ID, unsupported region, or literal plus in the name gets no League of Graphs link. The original normalized OP.GG remains available. [Provider region listings](https://www.leagueofgraphs.com/rankings/summoners) · [Encoded profile example](https://www.leagueofgraphs.com/summoner/sg/S%C3%B8ren%2BBjergs-Bjerg) · [Riot SEA merge](https://www.leagueoflegends.com/en-sg/news/announcements/the-sea-server-merge-is-coming/)

Staff still open the account pages, compare every submitted account, and manually confirm the highest qualifying Solo/Duo peak. Keep multiple accounts in manual review and record actual evidence. A current rank, season finish, undated season or split peak, or all-time peak is insufficient to establish the rolling metric. Use **No Qualifying Peak** only for the existing manual rating path, and **Apply & Verify** still requires staff action. The existing missing-OP.GG override, adjustments, and synchronization retry remain available during provider outages.

## Provider findings

| Source | Available evidence and technical dependency |
| --- | --- |
| League of Graphs | Public pages distinguish Solo/Duo and Flex and display ranks, LP, and season-associated statistics. This review did not establish the dates, observation frequency, full split/reset/decay coverage, historical Master+ LP precision, or an exact rolling peak guarantee for a supported feed. The provider requires written permission for automated collection. No documented partner API, published integration quota or pricing was verified. Ask for written permission, a supported schema, and a coverage contract before building an adapter. [Public profile example](https://www.leagueofgraphs.com/summoner/vn/BLG%2Bknight1-4165) · [Terms of use](https://www.leagueofgraphs.com/terms-of-use) · [Provider contact](https://www.leagueofgraphs.com/contact) |
| Riot Games | ACCOUNT-V1 resolves a Riot ID to PUUID via regional routing. LEAGUE-V4 platform routes expose current queue entries and tier/division/LP. MATCH-V5 regional routes provide dated game records, queue and participant metadata, with no authoritative per-match or historical league rank/LP series. A match list cannot establish promotions, ranked resets or decay. The existing `riot_integration.py` already resolves accounts and stores PUUIDs for approved workflows. The preview does not start using those PUUIDs for a new purpose. [API catalog](https://developer.riotgames.com/apis) · [League API and routing](https://developer.riotgames.com/docs/lol) |
| OP.GG | Useful for submitted profiles and manual review. Its help center says the game data it uses is not provided to third parties. No authorized rolling history API, coverage contract, quota or price was established. [Data access policy](https://help.op.gg/hc/en-us/articles/31091405109401-Can-I-use-OP-GG-data) |
| Mobalytics | Public profiles provide a manual comparison surface. The public builds widget is a distinct product, and no authorized user ranked-history endpoint or full coverage guarantee, quota or price was established. Its terms restrict automated access. [LoL profiles](https://mobalytics.gg/lol) · [Widget documentation](https://mobalytics.gg/builds-widget-documentation/) · [Terms](https://mobalytics.gg/terms/) |

The documented Riot personal-key limits are 20 requests/second and 100/two minutes, and the documented starting production limits are 500/ten seconds and 30,000/ten minutes, per region. Method/service limits and `Retry-After` may be stricter. Register the planned feature with Riot and obtain the correct key/access before making requests for use by a community. The documentation does not establish a cost for a hypothetical licensed historical feed. This implementation requests no keys, makes no API calls, creates no paid subscriptions, and needs no new Railway variables or configuration template. [Riot access and rate limits](https://developer.riotgames.com/docs/portal)

## Evidence contract and comparison

`ranked_history.py` evaluates dated reports without doing I/O. For the sandbox and a future adapter, the default window is inclusive by UTC calendar date. Subtract one calendar year, clamping February 29 to February 28 when necessary. Confirm UTC boundary policy before using live data. Provider season or split labels alone do not qualify. An adapter must establish the stable identity and preserve the source, queue, date, actual tier/division/LP and explicit coverage. A Riot ID rename or transfer requires reliable identity continuity and verified coverage in all relevant regions. Neither a link nor a same-name match supplies that evidence.

| Status | Criteria and outcome |
| --- | --- |
| Historical peak confirmed | A resolved identity has a valid dated Solo/Duo observation and an explicitly complete report spanning the window. Usable reports do not contradict its peak. Only this state can seed a proposal in the sandbox. |
| Partial historical coverage | A usable report lacks a completeness guarantee, has gaps, or contains invalid/undated Solo/Duo observations. Show the highest eligible observation when available. Staff must confirm the peak. |
| Current rank available only | The report provides current Solo/Duo rank but no eligible historical observation or complete no-history result. Current rank never seeds the peak. |
| No qualifying Solo/Duo history | A resolved complete report has no eligible Solo/Duo observation in the window. Flex, ARAM, normals and other queues are excluded. Incomplete data cannot prove a no-history result. |
| Conflicting historical evidence | A complete report disagrees with another complete peak, a documented no-history result, or a higher observed result. No automatic proposal. |
| Account identity unresolved / External provider unavailable | No usable verified identity or no available report. Keep manual entry and verification overrides. |
| Mixed Master+ tiers require manual review | Compare LP exactly within the same Master+ tier. Withhold a cross-tier recommendation while tier-versus-LP precedence remains undecided. The existing calculator still owns bracket conversion and lane floors. |

The evaluator uses the existing PCL standard rank ordering. Multiple distinct accounts, ambiguous inputs and conflicts still require review. A real report could initially be pending during a lookup, then cache only its validated result against the normalized account and evaluation window. A staff-selected peak remains a manual judgment. This phase stores no external historical payloads or new database schema, and does not automatically set production ratings or verification. The preview does not call an external provider.

## Sandbox and acceptance

Clear an existing test session with `!testsignup clear` before every scenario. Open its calculator with **Set Peak Rank**. All ranks, dates and availability in these scenarios are fictional.

- `!testsignup peak` prefills Platinum I despite a current Gold II reading. Expect Top, Jungle and Support at 1500, Mid at 1900, ADC at 1700. Use **Change Peak** to select a different rank. No values are saved by previewing.
- `!testsignup partial` shows an observed Platinum I with incomplete coverage and keeps manual rank selection.
- `!testsignup decay` prefills the historical peak despite a lower current rank.
- `!testsignup master` shows Master 401 LP and the 401–600 bracket. The preview prefills five ratings using the 3200 bracket and the 2800 Master floor. Staff review is still required.
- `!testsignup providerdown` shows simulated unavailability. Manual peak entry and normal staff review still work.
- Add a second fictional OP.GG account to a sandbox ticket and reopen **Set Peak Rank**. Confirm the old fixture is inapplicable, both links are visible under **View All Accounts**, and review is still required. Confirm a public profile exposes no private account links. Exercise the missing-evidence fallback separately with `!testsignup noopgg`.

Provider link structure was checked against public League of Graphs rankings and example pages. Unit and sandbox tests exercise encoding, coverage and prefilling without provider requests. A live guild must still confirm link rendering, private visibility and staff actions. Do not test with production player records.

## Next decision

Obtain a documented source with written access, stable identity, exact Solo/Duo tier/division/LP, timestamps, gap indicators, terms for caching and retention, and known coverage across rank changes. Validate it against known histories before wiring an asynchronous adapter. Set timeouts, per-provider concurrency limits, bounded retries with `Retry-After`, in-flight request coalescing, result TTLs, and snapshot invalidation. A deliberate staff refresh must reauthorize, deduplicate, and reject results when account or ticket evidence changes. These controls and any credentials belong to the approved adapter.

Permitted Riot snapshots could support future **observed** history. For 100 resolved accounts, a daily capture is about 100 ranked-entry requests/day plus initial or changed Riot ID resolution, about 36,500 daily observation rows/year at constant membership. Hourly samples would be about 2,400 requests/day and 876,000 rows/year before compaction. Confirm application scope, quotas, storage and retention before polling. Periodic sampling misses short promotions or decay changes and cannot backfill evidence from before collection began. Closing that coverage gap, validating account ownership and isolating exceptions remain prerequisites for unattended verification.
