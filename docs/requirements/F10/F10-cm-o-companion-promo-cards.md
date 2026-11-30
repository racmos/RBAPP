# F10-CM-o: Companion promo sets in Missing cards (OGNX also fills OGSX)

| Field | Value |
|---|---|
| Phase / unit | F10 / CM-o (Cardmarket admin, owner request 2026-11-29) |
| Branch | `feat/cm-companion-promo-cards` (from up-to-date `main`, 62b6e33) |
| Depends on | CM-h (missing promo cards), CM-k/k2 (PLAT), CM-m (extra printings, unpriced = highest), CM-n (#175, no cross-set auto links, `COMPANION_SETS`) |
| Size forecast | ~600 authored lines (tests and docs included) |
| Risk | `Risk: item 6 (plan decisions on real data; the real OGNX expansion cannot be reproduced in a test)` — no migration, no data change |
| TDD | ON (strict). Runners: `venv/bin/pytest` (backend), `cd frontend && npx vitest run` (frontend) |
| Save as | `docs/requirements/F10/F10-cm-o-companion-promo-cards.md` |

## Objective

Owner request (2026-11-29): "En OGN y OGS las cartas tienen su colección y salieron a la vez, pero en la
parte de promos Cardmarket solo tiene un set promo que sería OGNX, pero nosotros en la aplicación las
cartas que coinciden con OGS tienen OGSX y para OGN tienen OGNX, hay que poner una excepción para estos
casos". Cardmarket has ONE promo expansion, "Origins Promos", mapped to our OGNX; its products are the
promos of Origins (OGN → OGNX) and of Proving Grounds (OGS → OGSX). Since CM-n the matcher already links
those products to OGNX or OGSX cards (`COMPANION_SETS = {'OGNX': ('OGSX',)}`), but the Missing cards plan
of OGNX only knows OGN base cards, so the Proving Grounds promos end as "No card of this name in OGN" and
the admin creates the OGSX cards by hand. After this unit the OGNX plan also proposes the missing OGSX
cards (copies of their OGS cards), creates them in the same call, and the Auto-match review points to
OGSX for a product only found in OGS.

## Read first

- `AGENTS.md`, `docs/knowledge/conventions.md`
- `app/services/promo_cards.py` (`base_of`, `_check_set`, `_Plans`, `_pair`, `_target_item`, `plan`,
  `create`, `promo_sets`), `app/api/admin/cardmarket_promo_cards.py`
- `app/services/cardmarket_matcher.py` (`COMPANION_SETS`, `_get_partition_candidates`)
- `app/services/daily_prices.py` (`_no_candidates_item`, `classify_unmapped`)
- `frontend/src/admin/cardmarket/matching/MissingCardsPanel.tsx`, `AutoMatchPanel.tsx` (`ReviewSection`)
- `docs/requirements/F10/F10-cm-n-no-cross-set-auto-links.md` (S8)

## Scope

In:
- The OGNX plan, list entry and creation with the companion promo sets of `COMPANION_SETS`.
- The `suggested_set` hint of the `other_set_only` review items of a set with companions.
- The Missing cards and Auto-match review texts; tests; docs.

Out (do not do, even if tempting):
- Any migration or change to stored data; links already stored (manual links to OGS cards stay).
- The matcher rule of CM-n (`_get_partition_candidates`), manual link / relink / unlink.
- The plans of other promo sets, PLAT (CM-k), Extra printings (CM-m).
- A tie-break for a name that is a base card in both OGN and OGS (it stays `ambiguous_base`).

## Specs

S1. `COMPANION_SETS` (`app/services/cardmarket_matcher.py`) is the single source. The companions of a
promo set P are the sets C of `COMPANION_SETS.get(P, ())` that exist and whose base set `base_of(C)`
exists. When planning P (here OGNX) every card group (the products of one Cardmarket metacard) of P's
expansions picks ONE target set by its base cards:
  - base cards only in P's base (OGN) → target P (OGNX/<id>), exactly as CM-h;
  - no base card in OGN but one in a companion's base (OGS) → target that companion: the proposed card is
    `OGSX/<the id of the OGS card>`, a copy of the OGS card (CM-h `CLONE_FIELDS`, no image), status
    `create`, reason `clone`, `proposed.set_id` = `OGSX`;
  - base cards in OGN AND in OGS (or in two companions' bases) → every product of the group is `manual`,
    reason `ambiguous_base`, with `candidates` = those base cards (sorted by set, then id), `base` null,
    `proposed` null, so the admin decides;
  - no base card at all → the set with a promo card of the name already in the catalog (P first, then the
    companions in order), else `manual` `no_base_card` as CM-h.
  Inside the target set everything is CM-h / CM-m: a promo card of the name already in the target set is
  a target too (`exists` / `in_catalog`), a target id taken by another card of the target set keeps that
  card (`exists`), slots (`_expand_slots` with the links of P and its companions), price order (unpriced
  last = highest, `matcher.price_order`), the promo card's rarity rank, the N/S slots of a common or
  uncommon and `no_slot` for the products left over.
  - Example: OGS/011 `Flash` (Common), no `Flash` in OGN; product 5001 `Flash` (0.40 €) and 5002
    `Flash (Foil)` (1.20 €) of the OGNX expansion → one item `create` `clone`, `proposed {set_id: OGSX,
    card_id: 011}`, products 5001 N and 5002 S, `base` OGS/011.
  - Example: OGSX/007 `Annie, Fiery` exists (made by hand) and OGS/007 is its base → product 5003
    `Annie, Fiery` → `exists` `in_catalog`, `proposed {set_id: OGSX, card_id: 007}`.
  - Example: `Highlander` is OGN/120 and OGS/019 → product 5005 `manual` `ambiguous_base`, `candidates`
    [OGN/120, OGS/019].
  - The manual text of `ambiguous_base` (the 400 of S3) for a promo set: `a base card of this name in
    several sets: OGN-120, OGS-019`; `no_base_card` with companions: `no card of this name in OGN or OGS`.
S2. `GET /admin/cardmarket/promo-cards`:
  - Without `set`: the OGNX entry keeps its shape; `products_missing` and `cards_to_create` count the items
    of both target sets. A set with companions gains `companions: [{id, name, base, base_name}]` (here
    `[{id: 'OGSX', name: <OGSX name>, base: 'OGS', base_name: <OGS name>}]`); a set without companions
    has no `companions` key (additive, the other entries are unchanged).
  - `?set=OGNX`: the same `set` header (with `companions`), items carry `proposed.set_id` of their target
    set; `summary` counts as today (over both targets).
  - `?set=OGSX` (a companion without a mapped expansion of its own) is a 400 `validation_error`, field
    `set`, message `OGSX has no Cardmarket expansion of its own: its products are in OGNX.` (same 400 on
    `POST` with field `set_id`).
S3. `POST /admin/cardmarket/promo-cards {set_id: 'OGNX', product_ids}` creates the chosen cards in OGNX
and/or OGSX in ONE transaction through `catalog_admin.create_cards`, with ONE audit row
`cardmarket.promo_cards.create` (target `set` `OGNX`) whose details keep every existing field and, for a
set with companions, add `sets: {'OGNX': n, 'OGSX': m}` (cards created per set, both keys present). The
400s (manual / unknown products, unusable set) and the 409 are those of CM-h. After the creation,
Auto-match links an OGS promo product of the OGNX expansion to `OGSX/<id>` as a clear case
(`daily_prices.classify_unmapped`, CM-n rule plus its companion exception).
S4. Review hint: an Auto-match review item with `reason_detail: other_set_only` of a product whose
expansion's set has companions gains `detail.suggested_set`: the companion C when ALL `detail.candidates`
are cards of `base_of(C)` (OGS → OGSX), else the mapped set (OGNX). Items of a set without companions are
unchanged (no `suggested_set`). The review row text uses it: `Only found in another set (OGS-011): create
the card in OGSX or link it by hand.` (`detail.suggested_set` when present, else `detail.set_id`).
S5. UI (Prepare → Missing cards):
  - The set select shows OGNX once: `Origins Promos (OGNX), 2 cards to create + OGSX` (the CM-h option
    text, then ` + ` and the companion ids joined by `, `); under the select, when the chosen set has
    companions, a muted line: `The OGNX expansion also holds the promos of OGS: their cards go to OGSX.`
  - Plan rows show the proposed card with its own set (table `OGS-011`, `OGSX-011`; phone card
    `OGS-011 → OGSX-011`); the column header stays `Promo card`; a row whose card goes to a companion set
    is tagged under the card with the set name: `In Proving Grounds Promos`.
  - Reasons for a promo set: `ambiguous_base` → `A base card of this name in several sets: OGN-120,
    OGS-019. Link it by hand.`; `no_base_card` with companions → `No card of this name in OGN or OGS.`
  - The confirm title names every target set of the checked cards: `Create 2 promo cards in OGNX and
    OGSX?` (one set: as CM-h).
  - Strings in the `admin` namespace (catalog check), axe clean, phone layout (cards below 860 px).
S6. Unchanged: the CM-h plans of other promo sets, the PLAT plan (CM-k / CM-k2), Extra printings (CM-m),
the CM-n matcher rule, the routes (authz matrix), and the statement bounds: the list (≤ 9), plan (≤ 9)
and create (≤ 13) statement counts do not grow with the number of products, companion products included.

## API / data contract

- No new endpoint, no migration, no new error code.
- `GET /admin/cardmarket/promo-cards` set header (list entries and `?set=` `set`): optional
  `companions: [{id, name, base, base_name}]`. Promo items may now carry `candidates` (only on
  `ambiguous_base` items of a promo set) and `proposed.set_id` of a companion set.
- Audit `cardmarket.promo_cards.create` details: `sets {<set>: count}` for a set with companions.
- Review item (`GET /admin/cardmarket/review`, Auto-match preview, `daily_prices` result):
  `detail.suggested_set` (optional) on `other_set_only` items of a set with companions.

## UI

- Strings (`admin` namespace): `matching.missing.setOptionCompanions` = `{{option}} + {{companions}}`;
  `matching.missing.companionsNote` = `The {{set}} expansion also holds the promos of {{bases}}: their
  cards go to {{companions}}.`; `matching.missing.inCompanion` = `In {{name}}`;
  `matching.missing.promoReasons.ambiguous_base` = `A base card of this name in several sets: {{refs}}.
  Link it by hand.`; `matching.missing.promoReasons.no_base_card_companions` = `No card of this name in
  {{base}} or {{companions}}.`; `matching.missing.setsJoin` = `{{first}} and {{second}}`.
- No layout change beyond the muted line and the tag.

## Acceptance criteria

- [ ] AC1 OGNX plan with OGS-only names proposes OGSX clones; OGN names stay OGNX; both → ambiguous;
  existing OGSX card → exists; slots / price order per target (`tests/test_promo_cards_companion.py`) (S1)
- [ ] AC2 List entry counts both targets and carries `companions`; `?set=OGSX` 400 message (S2)
- [ ] AC3 One POST creates OGNX and OGSX cards, one audit row with `sets`; then `classify_unmapped` links
  the OGS promo product to OGSX clear (S3)
- [ ] AC4 `suggested_set` OGSX / OGNX; no key for a set without companions (S4)
- [ ] AC5 `MissingCards.test.tsx` (option, note, row, tag, phone, axe, confirm title) and `Lists.test.tsx`
  (review text) (S4, S5)
- [ ] AC6 CM-h, CM-k, CM-m, CM-n suites and the authz matrix green; statement bounds with companion
  products (S6)
- [ ] AC7 Full lanes green: `venv/bin/pytest`; `cd frontend && npm run lint && npm run typecheck && npx
  vitest run && npm run build && npm run check:dist`
- [ ] AC8 `docs/api.md`, `docs/frontend.md`, `docs/knowledge/state.md`, `docs/knowledge/ops-runbook.md`
  updated

## Delivery

- Conventional Commits; one commit for this unit. Push and PR only when the owner says so. PR title:
  `feat(cardmarket): companion promo sets in Missing cards (F10 unit CM-o)`.
- Never merge. The owner merges.

## After merge

- Deploy to dev: pull, restart the backend, frontend build (`cd frontend && npm ci && npm run build &&
  npm run check:dist`). No migration, no backup needed.
- Live check (read-only, admin): Matching → Prepare → Missing cards → OGNX. The select reads `… (OGNX), N
  cards to create + OGSX`; the 12 Proving Grounds products of the Origins Promos expansion (Annie
  Fiery/Stubborn, Decisive Strike, Final Spark, Flash, Garen Commander/Rugged, Highlander, Lux
  Illuminated, Master Yi Honed/Meditative, Tibbers): the ones already linked are not listed; the unlinked
  ones whose OGSX card exists are `In the catalog`; the others propose `OGS-<id> → OGSX-<id>`. A name that
  is also an OGN card shows `A base card of this name in several sets` (by hand, S1).

## Open questions

none

## Log

- 2026-11-29 — written from the owner's request (CM-n S8 follow-up). Decisions in the spec: a name with
  base cards in both OGN and OGS stays `ambiguous_base` (no tie-break); `companions` and the audit `sets`
  appear only for a set with companions (additive, other sets unchanged); the 400 message for OGSX ends
  with a period like the other `SetRefused` messages.
