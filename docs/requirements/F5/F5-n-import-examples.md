# F5-n: import examples (collection CSV download, deck text placeholder)

| Field | Value |
|---|---|
| Phase / unit | F5 / n (also touches the F3-i collection import) |
| Branch | `feat/import-examples` (from `main` `328cf90`) |
| Depends on | F3-e/F3-i (collection import), F5-e/F5-h (deck text import) |
| Size forecast | ~350 authored lines (tests and docs included) |
| Risk | `Risk: none` (frontend copy and a client-side download; no endpoint, no migration, no data) |
| TDD | ON (strict). Runners: `venv/bin/pytest` (backend), `cd frontend && npx vitest run` (frontend) |
| Save as | `docs/requirements/F5/F5-n-import-examples.md` |

## Objective

Owner request (2026-12-02): a user who imports should see what the input must look like. The
collection import offers a downloadable example CSV in the RBAPP format; the deck import text box
shows an example deck as grey placeholder text that disappears as soon as the user types or pastes.

## Read first

- `AGENTS.md` (Frontend: English only, strings in `frontend/src/i18n/locales/en/*.json`, only
  `src/api/client.ts` calls `fetch`, folder boundaries, axe)
- `docs/api.md` → "GET /collection/export", "Collection import (F3-e)", "Deck import/export (F5-e)"
- `frontend/src/collection/ImportWizard.tsx`, `ExportDialog.tsx` (Blob + temporary link download)
- `frontend/src/decks/DeckCreate.tsx` (`ImportDeckModal`)
- `app/services/collection_import.py`, `app/services/collection_export.py`, `app/services/deck_text.py`

## Scope

In:
- A "Download example file" button in the first step of `/collection/import`, a client-side CSV.
- A multi-line example deck as the `placeholder` of the "Deck text" textarea.
- Backend tests that prove both examples are accepted by the real parsers; docs.

Out:
- No endpoint, no migration, no data change, no new error code, no new dependency.
- No location column (the RBAPP format has none).

## Specs

S1. Collection example download. The first step of the import wizard MUST show a secondary button
"Download example file" (accessible name exactly that) next to the format hint, before the file
input. Pressing it (mouse or keyboard) MUST save `rift-manager-collection-example.csv` from a
`Blob` of type `text/csv;charset=utf-8` built in the browser from one constant
(`frontend/src/collection/importExample.ts`), with no network request, also offline. The content
MUST be a UTF-8 BOM (the export writes one) followed by the RBAPP export header exactly
(`set_id,card_id,name,foil,qty,condition,language,purchase_price,selling,sell_qty,sell_price`,
source `app/services/collection_export.py::RBAPP_HEADER`) and 6 rows written like the export
(comma, minimal quoting, `\n`, `S`/`N`, `Y`/`N`, prices with two decimals, empty when null, card
ids without zero padding as the catalog stores them):

```
set_id,card_id,name,foil,qty,condition,language,purchase_price,selling,sell_qty,sell_price
OGN,66,"Ahri, Alluring",N,1,NM,English,12.50,N,0,
OGN,35,"Vayne, Hunter",N,2,NM,English,,N,0,
OGN,30,"Jinx, Demolitionist",N,1,EX,Spanish,,Y,1,8.00
OGN,251,Loose Cannon,N,1,NM,English,4.00,N,0,
OGN,4,Cleave,S,3,NM,English,,N,0,
OGN,7,Fury Rune,N,12,,,,N,0,
```

  - The format hint stays as it is; next to the button a line (the button's description,
    `aria-describedby`) says: "The example file shows the columns with a few cards; open it in a
    spreadsheet or a text editor." The download is shared with the export through
    `frontend/src/lib/saveBlob.ts` (moved out of `ExportDialog.tsx`, unchanged).
  - There is no frontend CSV parser (the server parses), so the round trip is proven by the backend
    test below.
  - The file is byte-identical to `tests/fixtures/collection_import_example.csv`; posted to
    `POST /collection/import/preview` against a catalog with those cards it gives 200, `format`
    `rbapp` and every row `ok`.

S2. Deck example placeholder. The "Deck text" textarea of "Import a deck" MUST have this exact
`placeholder` (one constant, `frontend/src/decks/importExample.ts`, byte-identical to
`tests/fixtures/deck_import_example.txt`; real OGN cards of the live catalog):

```
Legend:
1 Loose Cannon

Champion:
1 Jinx, Demolitionist

MainDeck:
3 Cleave
3 Hextech Ray
3 Gust
3 Rebuke

Battlefields:
1 Altar to Unity
1 Aspirant's Climb
1 Back-Alley Bar

Rune Pool:
6 Fury Rune
6 Chaos Rune

Sideboard:
1 Seal of Rage
```

  - The placeholder is never sent: an empty textarea still answers "Paste the deck text." and sends
    nothing. The hint "Paste the text a deck site exports (Legend:, Champion:, MainDeck:, ...)." stays
    and stays the textarea's description; the example is not in its accessible name.
  - `deck_text.parse_text` of the fixture gives no warnings and the six blocks in order;
    `build_content` over a catalog with those cards gives no warnings (legality may be partial).
  - The textarea keeps `min-height: 180px` and gets `line-height: 1.4` (13 px text: about 8 lines
    visible on a phone, more than the 6 asked), and its `::placeholder` uses `var(--muted)` (higher
    contrast than the `--muted-2` of the other inputs) at `opacity: 1` (no browser fading).

S3. Docs: `docs/frontend.md` (collection import and deck import), `docs/knowledge/state.md`
(row "F5-n import examples": implemented, not deployed; deploy = pull + frontend build, no
restart), this document.

## API / data contract

none

## UI

- `/collection/import`, step File: format hint, "Download example file" (ghost button), file input,
  paste textarea. New strings `collection:import.example`, `collection:import.exampleHint`.
- "Import a deck" modal on `/decks`: the "Deck text" textarea with the example placeholder.
  String-free (the example is card data, kept in a constant, not in the catalog).

## Acceptance criteria

- [ ] AC1 `frontend/src/collection/ImportWizard.test.tsx` "Download example file" tests (S1)
- [ ] AC2 `tests/test_collection_import_example.py` (S1)
- [ ] AC3 `frontend/src/decks/DecksPage.test.tsx` placeholder tests; `tests/test_deck_import_example.py` (S2)
- [ ] AC4 Lanes green: focused pytest; `cd frontend && npm run lint && npm run typecheck && npx vitest run && npm run build && npm run check:dist`
- [ ] AC5 `docs/knowledge/state.md` and `docs/frontend.md` updated (S3)

## Delivery

- One commit; push and PR only when the owner says so. Never merge.

## After merge

- Deploy to dev: pull + frontend build (`npm ci && npm run build && npm run check:dist`); no restart.
- Live checks: Collection → Import → "Download example file" → the file opens with the header and 6
  rows; uploading it and pressing Review shows 6 OK rows. Decks → Import → the grey example shows
  in the empty box; typing a character hides it; pasting the example and pressing "Import deck"
  imports with no warnings.

## Open questions

none
