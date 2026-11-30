# F10-CM-p: The Cardmarket loader no longer creates links

| Field | Value |
|---|---|
| Phase / unit | F10 / CM-p (Cardmarket admin, owner incident 2026-11-30) |
| Branch | `fix/loader-no-name-matching` (from up-to-date `main`, 62b6e33) |
| Depends on | F4-b (`daily_prices` job), CM-b (`classify_unmapped`), CM-n (#175, no cross-set auto links) |
| Size forecast | ~250 authored lines (tests and docs included) |
| Risk | `Risk: item 6 (link decisions on real data; no test on real data would catch a wrong link)` — no migration, no data change |
| TDD | ON (strict). Runners: `venv/bin/pytest` (backend), `cd frontend && npx vitest run` (frontend) |
| Save as | `docs/requirements/F10/F10-cm-p-loader-no-name-links.md` |

## Objective

The day after CM-n the daily load linked again the 49 products of the new PROK expansion (Cardmarket
"Project K Promos Singles", mapped to PROK, no PROK cards) and one OGNX product to OGN cards, although
the admin had unlinked and ignored them the day before: 49 conflict slots. Root cause (owner, real data
2026-11-30): the loader itself (`CardmarketLoader._update_product_card_map`, run inside every load) links
every unmapped product whose name equals exactly one card name of the whole catalog (`match_type='auto'`,
confidence 1.0, foil NULL, no audit), ignoring the ignore list, the expansion's mapped set, CM-n, the foil
slots and the promo / plated / printing plans. After this unit a load only loads; links are created only
by the auto-match rules (`daily_prices.match_clear_cases`, right after the load in the same job, and the
manual Auto-match Apply) and by the admin.

## Read first

- `AGENTS.md`, `docs/knowledge/conventions.md`
- `app/services/cardmarket_loader.py` (`run`, `_update_product_card_map`, `_result`)
- `app/jobs/daily_prices.py` (`run`), `app/services/daily_prices.py` (`classify_unmapped`, `add_links`,
  `match_clear_cases`), `app/services/cardmarket_matcher.py` (`auto_match`),
  `app/services/cardmarket_matching.py` (`_new_link`)
- `docs/requirements/F10/F10-cm-n-no-cross-set-auto-links.md`, `docs/knowledge/ops-runbook.md` →
  "No cross-set auto links (CM-n)"

## Scope

In:
- Remove the loader's name-matching step and the counts it feeds.
- A guard test on the writers of `RbcmProductCardMap`; behaviour tests through the loader and the job.
- Docs (runbook, F4-b note, RESET note, state).

Out (do not do, even if tempting):
- Any migration or change to stored links (the wrong links already stored stay until the admin unlinks them).
- The auto-match rules themselves (`classify_unmapped`, `auto_match`, CM-n), the manual link routes, the
  ignore list, the frontend.

## Specs

S1. `CardmarketLoader.run` MUST NOT write `rbcm_product_card_map`: `_update_product_card_map` and its
call are removed, with the "Product Mapping" step and the `unmatched_count` key of the loader result that
only that step fed (no consumer reads them: the job uses `success`, `errors`, `date`; the load log reads
`rbcm_load_history`; the frontend never saw them). Every other key (`success`, `date`, `steps`, `errors`)
and the job result are unchanged in shape.
S2. `daily_prices.match_clear_cases` (daily job) and the manual Auto-match Apply stay the only automatic
writers of links.
S3. A guard test scans `app/` for `RbcmProductCardMap(` constructor calls and asserts the writers are
exactly `services/cardmarket_matching.py::_new_link` (manual link / relink), `services/cardmarket_matcher.py::auto_match`
(write mode) and `services/daily_prices.py::add_links` (called by `match_clear_cases` and Apply); a new
writer fails the test, naming file and function.
S4. Behaviour:
  - Example (PROK): expansion 6700 mapped to PROK (no PROK card), card OGN-001 `Annie, Fiery`, product
    900 `Annie, Fiery` of expansion 6700 on the ignore list; a load leaves 900 unlinked and the
    `match_clear_cases` that follows does not link it either.
  - Example (same set): a product of an expansion mapped to OGN named like the only OGN card of that name
    is linked by the job's `match_clear_cases` (`match_type='auto'`, confidence 0.7) after the load.
  - Existing loader / job tests that asserted the loader's exact-name link (confidence 1.0) are updated,
    each with a one-line reason.
S5. Docs: the runbook CM-n section says the loader itself no longer links by name; F4-b and RESET get a
dated note (history kept); `docs/knowledge/state.md` row "CM-p loader no longer links by name",
implemented, not deployed (deploy = pull + restart).

## API / data contract

none (the loader result loses `unmatched_count` and the "Product Mapping" step; internal, no consumer).

## UI

none

## Acceptance criteria

- [ ] AC1 The loader writes no link (S1, S4) — `tests/test_cm_loader_no_links.py`
- [ ] AC2 Writers guard (S3) — `tests/test_cm_loader_no_links.py`
- [ ] AC3 Same-set product linked by the job after the load (S2, S4)
- [ ] AC4 Full lanes green: `venv/bin/pytest` (frontend untouched)
- [ ] AC5 `docs/knowledge/state.md` updated

## Delivery

- Conventional Commits. Push and PR only when the owner says so. PR title:
  `fix(cardmarket): the loader no longer creates links (F10 unit CM-p)`.
- Never merge. The owner merges.

## After merge

- Deploy to dev: pull, restart the backend; no migration, no frontend build.
- Live check (read-only): after the next load, the products of the new day are unlinked by the loader;
  the links count grows only through the job's `match_clear_cases` step (`auto_match.linked` in the job
  result), never by `match_type='auto'` rows with confidence 1.0 created on or after the deploy.

## Open questions

none
