# Card data audit (2026-12-02)

Read-only audit of the card catalog against independent reference sources, after
'The Good Stuff' (RAD-106) turned out to be stored as Body while the printed card is
Chaos. Nothing in the code or the database was changed; this file is the only output.

## Summary

- **Riot's gallery is wrong for Radiance (RAD).** 49 base RAD cards have a wrong
  `type` and/or `domain` in Riot's own gallery data, and therefore in ours: 36 types and
  29 domains, 65 field values. 13 of them have an empty type and/or domain. Two independent
  community databases agree with each other on every one of these values. Riot's own
  printed card image agrees with them in every case checked (RAD-001, RAD-101, RAD-106).
- **6 Vendetta (VEN) cards have a wrong rarity, and one a wrong type**, again
  copied from Riot's gallery. All six were confirmed on the printed card (rarity gem).
- **5 promo copies inherit the errors:** RADX-041, RADX-087, RADX-127, RADX-130 and VENX-058.
  No PLAT card is affected.
- **No discrepancy was found in OGN, OGS, SFD or UNL**, or in the small sets
  (KDA, T1, SGN, PROK, W26) for the fields audited.
- The sync (`app/services/riot_sync.py`) copies the gallery faithfully: over the 1204
  gallery cards with a plain number, our data differs from the gallery in only 2 places:
  RAD-106 (the owner's fix) and UNL-238 (the S15 Showcase rarity rule). The errors come
  from Riot's data, not from our parser. Nothing in the sync stops it from writing them
  again (see "Hardening proposals").

## Sources and their reliability

| Source | What it is | Independent of Riot's gallery? | Used for |
|--------|------------|-------------------------------|----------|
| Riot gallery `https://playriftbound.com/en-us/card-gallery/` (the old `riftbound.leagueoflegends.com` URL our scraper uses now answers 301 to it) | Riot's official data; what `riot_sync` reads | Reference being audited | Confirming that our DB is the same as the gallery (1 request) |
| Printed card images on Riot's CDN (`cmsassets.rgpub.io`, the `cardImage.url` of the gallery) | The real card: frame colour and domain icon, type line, rarity gem (circle = Common, triangle = Uncommon) | **Yes in practice.** The image is the printed card; the gallery's metadata is typed separately and disagrees with it | Tie-breaker for 10 cards: RAD-001, RAD-101, RAD-106, UNL-068, VEN-053, VEN-058, VEN-094, VEN-102, VEN-116, VEN-127 |
| dotgg / riftbound.gg bulk API `https://api.dotgg.gg/cgfw/getcards?game=riftbound&mode=indexed` (1937 entries, one request) | Community database with its own images (`static.dotgg.gg`) and its own corrections (RAD-106 = Chaos) | **Yes** | Main reference A |
| Piltover Archive `https://piltoverarchive.com/cards?page=1..31` (1460 printings; robots.txt allows `/cards?page=`) | Community database with its own CDN and its own data model | **Yes** (it has its own typos, see below) | Main reference B |
| riftbound.org card pages, for example `https://riftbound.org/cards/rad-radiance/rad-001-167/amateur-demolitionist` (3 pages) | Community site that uses Riot's ids | **Partly.** RAD is corrected, but VEN-102's rarity is Riot's (wrong) value | Spot checks only |
| Riftcodex API `https://api.riftcodex.com/cards` (1451 entries) | Uses Riot's CMS image URLs and accessibility texts; no RAD set | **No, it copies Riot** (same wrong VEN rarities) | Shown as "Riot copy" in the working data only |
| riftdb.gg | Community database | Not used: its robots.txt disallows the ClaudeBot / anthropic-ai crawlers, so it was respected and not fetched | - |

Known errors in the references themselves (they agree with our data, so they are **not**
discrepancies): Piltover Archive has "Stagazer" for VEN-098 Stargazer, might 6 for
UNL-068 Spectral Centaur (the printed card shows 5, like ours), "Basic Unit" for UNL-102
Crowd Favorite, and "Recruit v2/v3" token names. dotgg lists VEN-058 as type "Unit, Gear",
which matches the printed "UNIT GEAR" line.

## Method

1. Input: `/tmp/audit/cards.csv` (1877 rows exported from our DB: set, id, name, type,
   domain, energy, power, might, rarity, tags). The DB itself was not read.
2. Downloads (about 75 polite requests in total, spaced 1 to 3 s, no credentials): the dotgg
   bulk JSON (1 request), the Piltover Archive card list (31 pages), the Riftcodex API (15
   pages), the Riot gallery (1 request), 3 riftbound.org card pages and 10 card images.
3. Matching by `(set, card number)` on the base printing (plain numeric id). Fields:
   name, type (supertype + type, "Champion Legend" read as "Legend" as `normalise_type`
   does), domain (as a set, so the order does not matter), energy, power (empty = 0),
   might (for gear the equip bonus `mightBonus`; `0` on a non-unit = empty), rarity.
4. Confidence:
   - **certain**: both independent references (dotgg and Piltover Archive) agree with each
     other and differ from ours. When a printed card was checked, it is noted.
   - **probable**: only one independent reference has the card and it differs.
   - **unclear**: the references disagree with each other. Each of these was resolved by
     the printed card or by the reference's own typo, and none was a discrepancy in our data.
5. Internal checks on the CSV with no web data (section "Internal sanity checks").

## Coverage

Base printings (plain numeric ids) compared field by field:

| Set | Compared | Both references | One reference only |
|-----|---------:|----------------:|-------------------:|
| OGN | 310 | 298 | 12 |
| OGS | 24 | 24 | 0 |
| SFD | 251 | 221 | 30 |
| UNL | 238 | 219 | 19 |
| VEN | 197 | 166 | 31 |
| RAD | 184 | 167 | 17 |
| **Total** | **1204** | **1095** | **109** |

A first pass against dotgg alone also covered the alternate arts (`a`), runes (`r0x`) and
tokens (`t0x`) of the base sets: 1396 rows. No other difference was found there, apart
from the tokens listed under "Probable" below.

Not compared against a reference (673 rows):

- 261 promo rows (OGNX, SFDX, UNLX, VENX, RADX, OGSX) and 116 PLAT rows. They are copies of
  base cards and were checked through their base card: same name, same values. The copies
  that carry a base card's error are listed in the table.
- 262 non-numeric rows of the base sets: signed / overnumbered `s`, `sp`, and the alt
  arts / runes / tokens that the first pass did not match. Their sibling consistency was
  checked instead (internal checks).
- 34 rows of KDA (5), SGN (8), T1 (15), PROK (5) and W26 (1). The references list them only
  as promos with other ids. A manual look found that the KDA, SGN and T1 domains and types
  match the dotgg promo entries.

## Discrepancies

### Certain (72 field values on 55 cards)

"Ours" is also Riot's gallery value in every row. Fix the base card and the copies in the last column.

| # | Card | Name | Field | Ours (= Riot gallery) | dotgg | Piltover Archive | Extra evidence | Copies with the same value |
|---|------|------|-------|------|-------|------------------|----------------|------|
| 1 | RAD-001 | Amateur Demolitionist | domain | Chaos | Fury | Fury | printed card (Riot image) agrees with the references; riftbound.org agrees with the references | - |
| 2 | RAD-003 | Bilgewater Tracker | domain | Body | Fury | Fury | - | - |
| 3 | RAD-004 | Brawl | domain | Chaos | Fury | Fury | - | - |
| 4 | RAD-006 | Scorched Earth | type | (empty) | Spell | Spell | - | - |
| 5 | RAD-006 | Scorched Earth | domain | (empty) | Fury | Fury | - | - |
| 6 | RAD-007 | Rally for War | type | Gear | Spell | Spell | - | - |
| 7 | RAD-009 | Antagonistic Apparatus | type | (empty) | Unit | Unit | - | - |
| 8 | RAD-009 | Antagonistic Apparatus | domain | (empty) | Fury | Fury | - | - |
| 9 | RAD-012 | Runeblade Anvil | type | Unit | Gear | Gear | - | - |
| 10 | RAD-012 | Runeblade Anvil | domain | Chaos | Fury | Fury | - | - |
| 11 | RAD-016 | Coalesced Energy | type | Spell | Unit | Unit | - | - |
| 12 | RAD-016 | Coalesced Energy | domain | Mind | Fury | Fury | - | - |
| 13 | RAD-017 | Detonation Amplifier | domain | Chaos | Fury | Fury | - | - |
| 14 | RAD-022 | Whirling Twirligig | type | (empty) | Gear | Gear | - | - |
| 15 | RAD-022 | Whirling Twirligig | domain | (empty) | Fury | Fury | - | - |
| 16 | RAD-024 | Blossoming Dreamroot | domain | Chaos | Calm | Calm | - | - |
| 17 | RAD-025 | Consult the Heavens | type | Unit | Spell | Spell | - | - |
| 18 | RAD-026 | Entrenched Boar | type | (empty) | Unit | Unit | - | - |
| 19 | RAD-026 | Entrenched Boar | domain | (empty) | Calm | Calm | - | - |
| 20 | RAD-033 | Command: Attack | type | Gear | Spell | Spell | - | - |
| 21 | RAD-034 | Hunker Down | type | (empty) | Spell | Spell | - | - |
| 22 | RAD-035 | Invigorating Bloom | type | Unit | Gear | Gear | - | - |
| 23 | RAD-039 | Ephemeral Ward | type | Unit | Gear | Gear | - | - |
| 24 | RAD-041 | Hush | type | (empty) | Spell | Spell | - | RADX-41 |
| 25 | RAD-041 | Hush | domain | (empty) | Calm | Calm | - | RADX-41 |
| 26 | RAD-044 | Hunting Blind | type | Unit | Gear | Gear | - | - |
| 27 | RAD-046 | Resplendent Rostrum | type | Spell | Gear | Gear | - | - |
| 28 | RAD-047 | Fanfare | type | (empty) | Spell | Spell | - | - |
| 29 | RAD-047 | Fanfare | domain | (empty) | Mind | Mind | - | - |
| 30 | RAD-049 | Industrious Mechsmith | type | (empty) | Unit | Unit | - | - |
| 31 | RAD-049 | Industrious Mechsmith | domain | (empty) | Mind | Mind | - | - |
| 32 | RAD-056 | Improvised Projectile | type | Gear | Spell | Spell | - | - |
| 33 | RAD-059 | Supernova | type | Unit | Spell | Spell | - | - |
| 34 | RAD-059 | Supernova | domain | Order | Mind | Mind | - | - |
| 35 | RAD-062 | Gravity Field | domain | Calm | Mind | Mind | - | - |
| 36 | RAD-064 | Scrutinizing Scope | type | Spell | Gear | Gear | - | - |
| 37 | RAD-067 | Clocktower Guardian | domain | Fury | Mind | Mind | - | - |
| 38 | RAD-069 | Zero Point Inflection | type | Spell | Gear | Gear | - | - |
| 39 | RAD-071 | Nazuman Ntofo | domain | Order | Body | Body | - | - |
| 40 | RAD-072 | Overloaded Traveler | type | Spell | Unit | Unit | - | - |
| 41 | RAD-073 | Pillaged Armory | domain | Calm | Body | Body | - | - |
| 42 | RAD-081 | Elnuk Herd | domain | Fury | Body | Body | - | - |
| 43 | RAD-087 | Portable Portal | type | Unit | Gear | Gear | - | RADX-87 |
| 44 | RAD-093 | Disposal Expert | domain | Fury | Chaos | Chaos | - | - |
| 45 | RAD-097 | Siren of the Shallows | type | Spell | Unit | Unit | - | - |
| 46 | RAD-101 | An Offer You Can't Refuse | type | Gear | Spell | Spell | printed card (Riot image) agrees with the references; riftbound.org agrees with the references | - |
| 47 | RAD-102 | Demon Shade | domain | Fury | Chaos | Chaos | - | - |
| 48 | RAD-104 | Pitiless Stalker | type | (empty) | Unit | Unit | - | - |
| 49 | RAD-104 | Pitiless Stalker | domain | (empty) | Chaos | Chaos | - | - |
| 50 | RAD-108 | Bushwhack Trap | type | Unit | Gear | Gear | - | - |
| 51 | RAD-108 | Bushwhack Trap | domain | Fury | Chaos | Chaos | - | - |
| 52 | RAD-111 | Mechanical Bandit | domain | Fury | Chaos | Chaos | - | - |
| 53 | RAD-120 | Meticulous Restorationist | type | Gear | Unit | Unit | - | - |
| 54 | RAD-121 | One-Two Punch | type | (empty) | Spell | Spell | - | - |
| 55 | RAD-121 | One-Two Punch | domain | (empty) | Order | Order | - | - |
| 56 | RAD-123 | Protector's Shield | type | (empty) | Gear | Gear | - | - |
| 57 | RAD-123 | Protector's Shield | domain | (empty) | Order | Order | - | - |
| 58 | RAD-124 | Burn Away | type | Gear | Spell | Spell | - | - |
| 59 | RAD-124 | Burn Away | domain | Body | Order | Order | - | - |
| 60 | RAD-127 | Rousing Display | type | (empty) | Spell | Spell | - | RADX-127 |
| 61 | RAD-130 | Battlefield Armorer | type | Spell | Unit | Unit | - | RADX-130 |
| 62 | RAD-131 | Demacian Illuminators | type | Spell | Unit | Unit | - | - |
| 63 | RAD-134 | Raucous Anthem | type | (empty) | Spell | Spell | - | - |
| 64 | RAD-134 | Raucous Anthem | domain | (empty) | Order | Order | - | - |
| 65 | RAD-136 | Dockside Lock-Up | type | Unit | Gear | Gear | - | - |
| 66 | VEN-053 | Otterpus | rarity | Uncommon | Common | Common | printed card (Riot image) agrees with the references | - |
| 67 | VEN-058 | Patched Porobot | type | Unit | Unit Gear | Unit Gear | printed card (Riot image) agrees with the references | VENX-58 |
| 68 | VEN-058 | Patched Porobot | rarity | Common | Uncommon | Uncommon | printed card (Riot image) agrees with the references | VENX-58 |
| 69 | VEN-094 | Mask Mother | rarity | Uncommon | Common | Common | printed card (Riot image) agrees with the references | - |
| 70 | VEN-102 | Ravenbloom Prefect | rarity | Common | Uncommon | Uncommon | printed card (Riot image) agrees with the references; riftbound.org says Common (copies Riot) | - |
| 71 | VEN-116 | Dragon Form | rarity | Uncommon | Common | Common | printed card (Riot image) agrees with the references | - |
| 72 | VEN-127 | Lacerate | rarity | Common | Uncommon | Uncommon | printed card (Riot image) agrees with the references | - |

How to read the RAD rows: many RAD types are swapped between Unit, Spell and Gear in
Riot's data. Our own data shows these errors too. A "Spell" with might
(RAD-016, 072, 097, 130, 131) and a "Unit" without might (RAD-012, 025, 035, 039, 044,
059, 087, 108, 136) are both impossible.

### Probable (one reference, low impact)

Tokens stored with an empty type, domain and rarity. dotgg gives these values, and
Piltover Archive has no base token entry for most of them:

| Card | Name | Ours | dotgg |
|------|------|------|-------|
| RAD-t02 | Bomb | type, domain, rarity empty | Token Gear, Colorless, Common |
| RAD-t04 | Empowered | type, rarity empty | Token (no type), Common |
| RAD-t06 | Mech | type, domain, rarity, might empty | Token Unit, Colorless, Common, might 3 |
| SFD-t01 | Mech | type, domain, rarity, might empty | Token Unit, Colorless, Common, might 3 |
| SFD-t02 | Sand Soldier | type, domain, rarity, might empty | Token Unit, Colorless, Common, might 2 |
| VEN-t01 | Empowered | type, rarity empty | Token (no type), Common |
| VEN-t03 | Mech | type, domain, rarity, might empty | Token Unit, Colorless, Common, might 3 |
| VEN-t05 | Shadow Clone | type, domain, rarity, might empty | Token Unit, Colorless, Common, might 0 |

Also with an empty type and domain, with no reference entry (internal check only):
VEN-t06 Tentacle, RADX-t02t05 Bomb, VENX-t05t06 Shadow Clone // Tentacle, and the promo
runes UNLX-r02b, UNLX-r02c (Calm Rune) and VENX-r05b, VENX-r05c (Chaos Rune). Every other
printing of those runes is "Basic Rune" with its domain.

### Unclear / informational (no change proposed)

- OGN-271/272/273 "Recruit (DE)", "Recruit (NX)", "Recruit (ZN)": Riot names them
  "Recruit (271) // Buff" and so on, dotgg "Recruit // Buff (NX)". Ours is a naming choice,
  not an error.
- UNL-238: the gallery says Epic and we store Showcase. This is the intended S15 rule.

## Internal sanity checks (no web)

Run over all 1877 rows. These checks need no reference and could run after every sync
(proposal 2).

| Check | Hits | Result |
|-------|-----:|--------|
| Empty type | 30 | 13 RAD cards (all confirmed wrong above), RADX-041 / RADX-127 (copies), 9 base tokens, 2 X tokens, 4 X runes |
| Unit without might | 10 | All RAD (confirmed: they are Gear or Spell) plus the copy RADX-087 |
| Spell with might | 6 | All RAD (confirmed: they are Units) plus the copy RADX-130 |
| Domain out of its number block (a set is numbered in domain blocks; a card whose two neighbours share a domain different from its own) | 11 | All RAD, all confirmed: RAD-012, 059, 062, 067, 071, 073, 081, 102, 108, 111, 124 |
| Rarity out of order inside a domain block (commons, then uncommons, rares, epics) | 8 | VEN-053, 058, 094, 102, 127 confirmed; VEN-054 and VEN-101 are false positives caused by their wrong neighbours; OGS-008 is a starter deck with no such order |
| Same-name siblings with a different domain / type / energy / power / might | 2 names | Only the empty X runes above; every base, alt art, promo and PLAT copy is otherwise consistent |
| Champion unit or signature card outside its legend's domains | 0 | - |
| Rune whose domain is not its name | 0 | - |
| Battlefield with a domain, or stats on a Legend / Battlefield / Rune | 0 | - |
| Legend without exactly two domains | 0 | - |
| Non-legend with two domains (signature cards excepted) | 0 | - |

The block and order checks found 11 of the 29 RAD domain errors and 5 of the 6 VEN rarity
errors with no web data. They miss errors at the edge of a block or next to another error.

## Hardening proposals (ranked; not implemented)

1. **Per-field locks that survive the sync** (highest value, small). Today a manual fix is
   undone or questioned again: in a set's `pre_release` / `post_release` window `_apply`
   (`riot_sync.py:317`, `_apply` at :375) writes the gallery value straight over it, and in
   the `monthly` window `_propose` (:384) opens a pending change for it again on the 1st of
   the month (the owner's RAD-106 fix will come back as a pending Chaos → Body proposal).
   A rejected proposal is not raised again (`latest_rejected`, :399), but only outside the
   active windows. Proposal: a `rbcar_locked_fields` column (text array or JSON, like
   `rbproducts.rbpdt_kind_locked` / `rbpdt_set_locked`) or a small `rbcardoverrides` table
   `(set, card, field, value, reason, created_by, created_at)`. Then:
   - `_diff` (:361) skips locked fields and counts them as `locked` in the set summary;
   - `PATCH /admin/cards/<set>/<id>` (`app/api/admin/cards.py::update_card`) locks every
     `SYNCED_FIELDS` field the admin changes, with a way to unlock;
   - approving a change unlocks the field, and rejecting one locks it.
   The work is one migration, a list in `app/models/card_change.py` and tests in the sync.
2. **Post-sync sanity checks** (`app/services/card_sanity.py`, pure, no network). These are
   the checks of the table above: empty type or domain, Unit without might, Spell with
   might, domain out of its number block, rarity out of order, champion outside its
   legend's domains, sibling mismatches. Run them at the end of `_process_set`
   (`riot_sync.py:272`) and store the findings in the job result (`sets[].warnings`). Show a
   counter on `GET /admin/overview` and the list on the Riot admin screen. Stricter
   variant: a gallery value that would *introduce* a violation goes to `rbcardchanges` as a
   proposal even in an active window, instead of being applied.
3. **`flask cards audit --reference FILE [--set S] [--fields ...]`**, a CLI in
   `app/cli/cards.py` or next to `flask riot` in `app/cli/riot.py`. It compares the DB with
   a reference CSV/JSON on disk (columns as in `/tmp/audit/cards.csv`) and prints one line
   per difference: `SET-ID field ours -> reference`. It exits 1 when there is a difference
   and has a `--include-copies` option for the X/PLAT siblings. The command makes no network
   call: the owner prepares the reference file by hand from community sources (their terms
   apply), so tests stay offline.
4. **Propagate a base fix to its copies.** RADX-041, 087, 127, 130 and VENX-058 inherit the
   base error. After a locked fix (proposal 1), the admin card editor could offer "apply to
   the N copies with the same old value" (same name, X set or PLAT). Alternatively, the
   sibling check of proposal 2 flags them.
5. **Changelog and runbook note.** Record a `card.override` audit action when a field is
   locked or unlocked (`app/services/audit.py`). Add a short ops-runbook entry explaining
   that Riot's gallery metadata can be wrong, the printed card image decides, and fixes
   must be locked.
6. **Gallery URL.** `riot_scraper.py:21-22` still points to
   `riftbound.leagueoflegends.com`, which now answers 301 to
   `https://playriftbound.com/en-us/card-gallery/`. `requests` follows the redirect, so it
   works today, but the constant should move to the new host before the redirect is removed.

## Suggested next steps for the owner

- Fix the 72 certain values (49 RAD cards, 6 VEN cards) and the 5 copies, ideally once
  proposal 1 exists, so the next sync does not undo them. Without it, reject each
  resulting proposal on the monthly run.
- Optionally report the RAD and VEN errors to Riot: the gallery itself is wrong.

## Follow-up (2026-12-04)

Done in the real database after the owner's decisions, each with a backup and a CSV of the rows before
(`~/backups/rbapp/riftbound_pre_fix_*`), one audit row per value and one `rejected` change row so the sync does
not bring Riot's value back:

- RAD-106 domain Body -> Chaos; 70 values on 53 Radiance cards (49 base + 4 promo copies).
- 7 Vendetta rarity values (VEN-053, 094, 116, 102, 127, 058 and the copy VENX-58).
- VEN-058 and VENX-58 type -> `Unit Gear` (two-type cards, shipped in the app on 2026-12-03).
- 4 tokens (VEN-t05, SFD-t01, SFD-t02, RAD-t02): type, domain `Colorless`, rarity, might.

Still open: 11 tokens and promo runes with empty type/domain that the two references do not cover (RAD-t04,
RAD-t06, RADX-t02t05, UNLX-r02b/c, VEN-t01, VEN-t03, VEN-t06, VENX-r05b/c, VENX-t05t06).

Hardening: proposals 1 (lock), 2 (sanity checks), 6 (gallery URL) and the reference snapshots are deployed; the
cross-check of the sync against the references (proposal 3's idea, `flask cards audit`) is PR 4 of the card guard.
