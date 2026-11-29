# F10-CM-n: Auto-match never links a product of a mapped expansion to a card of another set

| Field | Value |
|---|---|
| Phase / unit | F10 / CM-n (Cardmarket admin, owner incidents 2026-11-27..29) |
| Branch | `fix/cm-no-cross-set-auto-links` (from up-to-date `main`, 216d6cc) |
| Depends on | CM-b (workbench, `classify_unmapped`), CM-h (promo cards), CM-k/k2 (PLAT), CM-m (extra printings), #161–#163 (auto-match rules, slot owner) |
| Size forecast | ~350 authored lines (tests and docs included) |
| Risk | `Risk: item 6 (matcher decisions on real data; no test on real data would catch a wrong cross-set link)` — no migration, no data change |
| TDD | ON (strict). Runners: `venv/bin/pytest` (backend), `cd frontend && npx vitest run` (frontend) |
| Save as | `docs/requirements/F10/F10-cm-n-no-cross-set-auto-links.md` |

## Objective

Auto-match (the manual **Auto-match → Apply** and the daily `daily_prices` job) must stop linking a
Cardmarket product to a card of another set when the product's expansion is mapped to a set. Three
incidents in two days, owner-visible as **Linked → Conflicts**: promo products (OGNX, SFDX, RADX, UNLX,
VENX) were auto-linked to the base set card (foil slot N/S, confidence 0.7) before their promo cards
existed (157, then 89 wrong links); the new PROK expansion (Cardmarket "Project K Promos Singles", mapped
to set PROK, which has no cards for them yet) got 49 products linked to OGN cards (49 conflict slots); an
OGNX product was re-linked to OGN-13 foil S after the admin unlinked it. Each time the admin unlinked by
hand and every daily run re-created them. After this unit such a product stays unlinked and the review
says where it would have gone, so the admin creates the card in the right set (Missing cards) or links it
by hand.

## Read first

- `AGENTS.md`, `docs/knowledge/conventions.md`
- `app/services/cardmarket_matcher.py` (`_get_partition_candidates`, `auto_match`, `_expand_slots`,
  `_is_rune`), `app/services/daily_prices.py` (`_Candidates`, `_review_item`, `classify_unmapped`,
  `match_clear_cases`, `_owns_the_slot`)
- `app/services/cardmarket_matching.py` (`preview`, `apply`, `review` — all over `classify_unmapped`)
- `frontend/src/admin/cardmarket/matching/AutoMatchPanel.tsx` (`ReviewSection`),
  `frontend/src/api/endpoints.ts` (`CardmarketReviewItem`)
- `docs/api.md` → Auto-match preview / review; `docs/knowledge/ops-runbook.md` → Cardmarket matching

## Scope

In:
- The candidate rule of `_get_partition_candidates` (one function, both auto-match paths use it).
- The review item of a product left out by the rule (`reason_detail`, `detail`).
- The Auto-match review text; tests; docs.

Out (do not do, even if tempting):
- Any migration or change to stored links (existing wrong links stay until the admin unlinks them).
- Manual link / relink / unlink, the link dialog candidates (`cardmarket_matching._Workbench`), the
  Missing cards plans (`promo_cards.py`, `missing_printings.py`, the PLAT plan), the slot owner rule (#162).
- Creating cards automatically.

## Specs

S1. When a product's expansion is mapped to a set S (`RbcmExpansion.rbexp_rbset_id` not null),
auto-match — both `cardmarket_matcher.auto_match` and `daily_prices.classify_unmapped` /
`match_clear_cases` (and therefore the Auto-match Preview / Apply / review endpoints) — MUST consider only
cards of set S. When no card of set S has the product's name, the product MUST NOT be linked or proposed:
it goes to the review with `reason: "no_candidates"`, `candidates: []`, and the new optional
`reason_detail: "other_set_only"` with `detail: {"set_id": S, "candidates": [{"set", "id", "name"}]}`
listing every card of another set with that name (sorted by set, then id), so the admin sees where it
would have gone.
  - Example (PROK): expansion 6700 mapped to PROK, PROK has no card `Annie, Fiery`; OGN-001 `Annie, Fiery`
    is free; product 900 `Annie, Fiery` of expansion 6700 → not linked; review item
    `{product_id: 900, reason: "no_candidates", candidates: [], reason_detail: "other_set_only",
    detail: {set_id: "PROK", candidates: [{set: "OGN", id: "001", name: "Annie, Fiery"}]}}`.
  - Example (promo before its card): an OGNX product whose only card of that name is OGN-013 → not linked
    (no N/S foil slot of OGN-013 is taken); once OGNX-013 exists → clear case to OGNX-013.
  - A rune product of a mapped set without that rune is `no_candidates` as before (it now also carries
    `other_set_only` with the runes of other sets).
S2. Exception: a card whose type starts with `Token` (case-insensitive: `Token`, `Token Unit`,
`Token Gear`, ...) MAY still be linked across sets (Cardmarket repeats one token product in several
expansions while the catalog has one token card per set, e.g. `VEN-t04` Recruit, `UNL-t04` Buff). When
set S has no card of the name, the token cards of the name are the candidates, with the previous
preference (S's base/promo twin set first, then any set); the slot and conflict rules for tokens are
unchanged.
S3. A product whose expansion is not mapped to any set (or has no expansion) keeps today's behaviour: the
name is searched across all sets.
S4. Unchanged: manual links, relinks, unlink, the link dialog candidates, the Missing cards plans
(`promo_cards.py`, `missing_printings.py`, the plated PLAT plan, which read their own origin cards), every
slot owner rule (#162) and the CM-m `more_printings_than_cards` detail.
S5. Products already linked are never touched (no data change, no migration).
S6. The Auto-match review row of an item with `reason_detail: "other_set_only"` shows, under the
candidates line: `Only found in another set (OGN-001): create the card in PROK or link it by hand.` —
the cards as `SET-ID` joined by `, `, the set of `detail.set_id`. Items without the detail keep their row.
S7. Docs: `docs/api.md` (review `reason_detail: other_set_only`), `docs/frontend.md`,
`docs/knowledge/state.md` (row "CM-n no cross-set auto links", implemented, not deployed; deploy = pull +
restart + frontend build), `docs/knowledge/ops-runbook.md` (the rule and what the admin sees), `AGENTS.md`
(only where lines change; CRLF preserved).
S8. Companion sets (owner addendum 2026-11-29). Cardmarket has ONE promo expansion "Origins Promos"
(mapped to OGNX) whose products are the promos of both Origins (OGN → our OGNX) and Proving Grounds (OGS →
our OGSX, which exists in the catalog). An explicit constant in `app/services/cardmarket_matcher.py`,
`COMPANION_SETS = {'OGNX': ('OGSX',)}` (keyed by the set the expansion is mapped to; value = the extra
sets its products may be linked to), widens the S1 rule in both paths: the allowed sets of a product of
an expansion mapped to S are {S} plus `COMPANION_SETS.get(S, ())`, S first (a name in both S and a
companion goes to S), the companion second, then tokens (S2).
  - An OGNX-expansion product whose name exists only as an OGSX card → clear link to OGSX.
  - The same name in OGNX and OGSX → OGNX (own set).
  - A name only in OGS / OGN (base sets) → not linked, `no_candidates` + `other_set_only`.
  - A token across sets is still allowed; an expansion mapped to SFDX is NOT allowed OGSX.
  - The slot owner rule still holds (the product of an expansion mapped to OGSX owns an OGSX slot
    against an Origins Promos product).
  - Out: the Missing cards plan for OGSX (`promo_cards.py`) is a separate follow-up unit.

## API / data contract

- No new endpoint, no migration, no new error code.
- Review item (`GET /admin/cardmarket/review`, `POST /admin/cardmarket/auto-match/preview`, the
  `daily_prices` job result), additive: `reason_detail` ∈ {`more_printings_than_cards`, `other_set_only`};
  for `other_set_only`, `detail` = `{set_id: string, candidates: [{set, id, name}]}`.

## UI

- Auto-match → review row: `admin:matching.review.otherSetOnly` =
  `Only found in another set ({{cards}}): create the card in {{set}} or link it by hand.`
- No layout change.

## Acceptance criteria

- [ ] AC1 PROK case: no link, review `no_candidates` + `other_set_only` with the OGN candidate
  (`tests/test_cm_no_cross_set.py`) (S1)
- [ ] AC2 Promo before its card: not linked; after creating OGNX card → clear to OGNX (S1)
- [ ] AC3 `match_clear_cases` and `auto_match(dry_run=False)` never write a cross-set link (S1)
- [ ] AC4 Token cross-set still links (S2); unmapped expansion still name-searches (S3)
- [ ] AC5 CM-h / CM-k / CM-m suites and the slot owner tests green; existing tests that pinned the old
  fallback updated with a one-line reason (S4)
- [ ] AC6 Review text test in `Lists.test.tsx` (S6)
- [ ] AC6b Companion sets: OGSX clear from an OGNX expansion, OGNX preferred, base sets refused, SFDX
  not given OGSX, token still cross-set, slot owner on a companion card (`tests/test_cm_no_cross_set.py`) (S8)
- [ ] AC7 Full lanes green: `venv/bin/pytest`; `cd frontend && npm run lint && npm run typecheck && npx vitest run && npm run build && npm run check:dist`
- [ ] AC8 `docs/knowledge/state.md`, `docs/api.md`, `docs/frontend.md`, `docs/knowledge/ops-runbook.md` updated (S7)

## Delivery

- Conventional Commits; one commit for this unit. Push and PR only when the owner says so. PR title:
  `fix(cardmarket): no cross-set auto links for mapped expansions (F10 unit CM-n)`.
- Never merge. The owner merges.

## After merge

- Deploy to dev: pull, restart the backend, frontend build (`cd frontend && npm ci && npm run build &&
  npm run check:dist`). No migration, no backup needed.
- Live checks (read-only, admin): Matching → Auto-match → Preview shows 0 clear links whose card set
  differs from the product's mapped set; the review lists the PROK products as "No candidates" with
  "Only found in another set (OGN-…): create the card in PROK or link it by hand."
- The wrong links already stored (Linked → Conflicts) are unlinked by hand once; the daily run no longer
  re-creates them.

## Open questions

none

## Log

- 2026-11-29 — written from the owner's report (three incidents: promo → base links 157 and 89, PROK → OGN
  49, OGNX re-linked to OGN-13 S after an unlink). Tokens keep the cross-set link (S2) per the owner.
- 2026-11-29 — owner addendum S8: companion sets (`COMPANION_SETS = {'OGNX': ('OGSX',)}`), because the
  Cardmarket "Origins Promos" expansion also holds the Proving Grounds promos (our OGSX). The OGSX Missing
  cards plan is a follow-up unit.
