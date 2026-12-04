# F13-i — Card data guard (design, for owner decision)

Status: G1 lock, G2 sanity checks and G3 reference snapshots DEPLOYED (2026-12-03/04); G4 cross-check in progress; G5 copies offer later. Decisions 2026-12-02 (answers below) · Owner request 2026-12-02 · Evidence: `docs/knowledge/card-audit-2026-12-02.md`

## Problem

Riot's gallery is the only source of the catalog, and it can be wrong (RAD-106 domain, 49 Radiance
cards, 6 Vendetta rarities). Our sync copies it faithfully, so a wrong gallery value reaches the
catalog and a manual fix is undone or questioned again by the next sync:

- `pre_release` / `post_release` windows: `_apply` (`app/services/riot_sync.py`) writes the gallery
  value over a manual fix.
- `monthly` window: `_propose` opens a pending change for it again, unless the same new value was
  already rejected (`latest_rejected`).
- New cards (`card is None`): inserted with whatever the gallery says.

Owner asks: (1) a lock so a corrected field is not overwritten, (2) hold an update while it is wrong,
cross-checking **two more reliable sources besides the official gallery**, so it does not happen again
when the new collection is loaded.

## Design

### Principle: a Riot value that is already decided against never wins

A "decision" is a row in `rbcardchanges`: `rejected` = "we do not want that value". The manual fixes made
on 2026-12-02 already left such rows (71 + 9). Reusing them as locks needs **no migration**.

### G1 — Lock by rejected value (no migration)

- `_diff` / the window logic: before `_apply` or `_propose`, a field whose gallery value equals the
  latest `rejected` `new_value` of that card and field is skipped and counted as `locked` in the set
  summary. This makes the active windows respect a rejection (today only the monthly one does).
- `PATCH /admin/cards/<set>/<id>` (`app/api/admin/cards.py`): when an admin changes a `SYNCED_FIELDS`
  field, the old value is stored as a `rejected` row (the Riot value that was replaced) in the same
  transaction, plus an audit action `card.override`.
- Approving a change (`change_review.apply_change`) is unchanged; rejecting one locks it already.
- If Riot later publishes a **third** value the field is proposed again, which is what we want.
- Fix the gallery URL (`riot_scraper.py:21-22` → `playriftbound.com`, the old host answers 301).

### G2 — Sanity checks after each sync (offline, no network)

`app/services/card_sanity.py`, pure rules from the audit: empty type/domain, Unit without might, Spell with
might, domain outside its number block, rarity out of order in a block, champion outside its legend's
domains, sibling mismatches. Run at the end of each set in the sync; findings go to the job result
(`sets[].warnings`), a counter on `GET /admin/overview` and the list on the Riot admin screen. They only
report: they never change data.

### G3 — Reference snapshots (two independent sources, never during the sync)

- Sources (found independent of Riot's gallery in the audit): the dotgg / riftbound.gg bulk API
  (`api.dotgg.gg/cgfw/getcards?game=riftbound`, one request) and Piltover Archive (`/cards?page=1..N`,
  robots.txt allows it). Not used: riftdb.gg (robots blocks bots), Riftcodex (copies Riot).
- `flask cards reference refresh`: fetches both, normalises to `{set, id, name, type, domain, energy,
  power, might, rarity}` and writes two snapshot files under a new `REFERENCE_DIR` (default
  `<project>/data/reference`, git-ignored). Polite: identifying User-Agent, one request per second,
  a failure keeps the old snapshot. A weekly systemd timer runs it (template in `docs/systemd/`).
- **The sync never calls these sites.** It only reads the snapshots, so a site being down, slow or changed
  can never block or break a sync. A snapshot older than 30 days is reported as stale on the overview.
- Parsers are tested with saved fixtures (no test reaches the internet).

### G4 — Cross-check in the sync (the "hold")

For every `SYNCED_FIELDS` field in {type, domain, energy, power, might, rarity} of a card:

- If **both** snapshots agree on a value `R` and the gallery value `G` differs from `R`, then `G` is held:
  - existing card: not applied even in an active window; a `pending` change is created with
    `new_value = R` (the reference value), `old_value` = stored, flagged `source = reference` in its note
    (existing review UI, approve = apply `R`, reject = keep). If the stored value already equals `R`, nothing
    is proposed (the gallery is just wrong): counted as `held_by_reference`.
  - new card (insert): inserted with the gallery value so the card exists, and a `pending` change proposes
    `R` for each disagreeing field, so the owner fixes a whole new set with one bulk approve.
- Only when **both** references agree; one disagreeing source is only a warning in the job result.
- Names and numbers are matched on `(set, id)` of base printings; copies (X sets, PLAT) are skipped and
  inherit from their base card (G5).
- No snapshot, or a card missing from them: no check, no hold, a warning counter.

### G5 — Offline audit command and copies

- `flask cards audit [--set S]`: compares the database with the snapshots and prints
  `SET-ID field ours -> reference`, exit 1 when any differs. No network.
- Copies: when the admin fixes a base card, the card editor offers "apply to the N copies with the same
  old value" (same name, `X` set or PLAT).

## Delivery (one PR each, none needs a migration)

| PR | Content | Size |
|----|---------|------|
| 1 | G1 lock by rejected value + `card.override` audit + gallery URL | small |
| 2 | G2 sanity checks + job result + overview counter + Riot admin list | medium |
| 3 | G3 parsers, snapshots, `flask cards reference refresh`, timer template, `REFERENCE_DIR`, runbook | medium |
| 4 | G4 cross-check in the sync + G5 `flask cards audit` + copies offer | medium |

PR 1 alone already stops the situation seen on 2026-12-02. PRs 3 and 4 are what protects the new collection.

## Owner decisions

1. **Lock model.** Rejected rows as locks (recommended: no migration, one concept) or a dedicated
   per-field lock table (explicit "locked" badge in the card editor, needs a migration in its own PR).
2. **Reference sources at runtime.** Weekly refresh from the server by timer (recommended) or only a file you
   prepare by hand and drop in `REFERENCE_DIR`. Both sites are community services whose terms we have not
   reviewed: automatic fetching is your call.
3. **New sets.** Insert as Riot says and propose the reference value as pending changes (recommended) or do
   not insert a card at all while the references disagree.

## Out of scope

Power/energy have shown no discrepancy; images are not compared; no change to the Riot schedule.

## Decisions (owner, 2026-12-02)

1. **Lock model:** rejected rows are the locks (no migration).
2. **Reference sources:** weekly automatic refresh from the server by timer; the sync only reads the saved snapshots.
3. **New sets:** insert the card as Riot says and propose the reference value as pending changes.
