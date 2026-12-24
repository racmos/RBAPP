# API

JSON API of Rift Manager. Everything under `/riftbound/api/v1/` uses the envelope below (the
Jinja web and its flat `{"success": ...}` endpoints were retired, PR 3/3 of the Jinja retirement).

## Envelope

Success:

```json
{"success": true, "data": {}, "meta": {}}
```

Failure:

```json
{"success": false, "error": "Validation Error", "message": "Invalid request data",
 "code": "validation_error",
 "details": [{"field": "name", "message": "Field required", "type": "missing",
              "code": "required"}]}
```

- `error` is the human name, `message` a clear sentence without internals.
- `code` is an `ErrorCode` (`app/api/error_codes.py`); every value has `code.<value>`
  in `frontend/src/i18n/locales/en/errors.json` (checked by `tests/test_error_catalogs.py`).
- Each item of `details` has `field`, `message`, `type` and `code` (a `DetailCode`,
  e.g. `required`, `invalid_value`, `out_of_range` with `params`), when it applies.
- Unexpected failures log the traceback and return a clear message; only a signed-in
  admin sees the exception text, under `detail` (`app/errors.py::unexpected_failure`).

## Response headers (F12-a)

Every response of the app (API, SPA, media, redirects, error pages) carries:

- `X-Request-ID`: the id of this request in the server logs. An incoming `X-Request-ID` matching
  `^[A-Za-z0-9._:-]{1,64}$` (e.g. Nginx's `$request_id`) is kept; otherwise a new 32-character hex id.
  Quote it when reporting a problem.
- `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`,
  `Permissions-Policy: camera=(), microphone=(), geolocation=()`.

HTML responses (`text/html`) also carry `X-Frame-Options: SAMEORIGIN` and
`Content-Security-Policy: frame-ancestors 'self'`. A header the view already set is never
overwritten (e.g. the avatar's own `nosniff`). JSON responses get no CSP.

With `SPA_CSP=enforce` (F12-b) the app document (`/riftbound/app/` and every route that falls back to
`index.html`) and the inline error pages carry the full policy instead, as
`Content-Security-Policy` (it includes `frame-ancestors 'self'`, so there is never a second one); in the
default `report-only` mode the app document carries it as `Content-Security-Policy-Report-Only`. The
policy text and the modes: `docs/frontend.md` → "Content Security Policy".

## API v1 reference

Public endpoints under `/riftbound/api/v1/` (auth and preferences live in
`AGENTS.md` → "API v1"). Later units extend this reference.

### The `lang` preference (English-only app, owner feedback S21)

The React app is English-only. Since F11-f (migration `0028_legacy_schema_cleanup`, D-F11-9)
there is no `lang` preference: `GET /auth/session` and `GET`/`PATCH /me/prefs` carry **five**
keys (`density`, `accent`, `bg_intensity`, `collection_view`, `playset_size`) and the column
`rbuserprefs.rbprf_lang` with its CHECK `rbuserprefs_lang_chk` is gone. An old client that still
sends `lang` in `PATCH /me/prefs` is not refused: like any unknown key it is ignored and nothing
is stored (`tests/test_api_prefs_keys.py`).

### PATCH /me/account

`app/api/v1/me.py` (`api_v1.patch_me_account`, U), logic in `app/services/account.py`: the
signed-in user changes their own email and/or password (the React profile page,
`/riftbound/app/account/profile`; PR 1/3 of the Jinja retirement). Same rules as the Jinja
profile update (PROF-1, PROF-2), plus the optional e-mail and the accounts without a password
of F9-b (S5).

- Body `AccountUpdate` (`app/schemas/validators.py`): `{email?, password?, current_password?}`.
  The `email` key must be **sent** (a value, or `null` / blank to remove it) or a `password`
  given, else 400 (`{}`, `{current_password}` alone and `{password: null}` alone are still the
  400 "Send an email or a new password"). `email`: absent = unchanged; `null` or blank after
  trim = removed (stored NULL); a value is trimmed, at most 120 characters and must contain
  `@`. Removing or changing the e-mail needs neither the password nor a re-authentication.
  `password` is 8-128 characters. Only the fields sent change, all or nothing.
- **Account with a password**: a new password needs `current_password` (missing or empty: the
  400 `validation_error` with `details[{field: "", message: "Value error, current_password is
  required to change the password", type: "value_error", code: "invalid_value"}]`, the same body
  as before F9-b; wrong: 400 `current_password_incorrect`).
- **Account without a password** (OAuth-only, F9-f): `current_password` is ignored; setting the
  first password is a sensitive action and needs a recent re-authentication of the current
  session (see "Profile and re-authentication (F9-b)"), else 403 `reauth_required` and nothing
  of the request is applied.
- 200 -> `{user: UserPayload}`, the fresh user (never a password). A password change stamps
  `password_changed_at`, keeps this session and ends every other session of the user in the same
  transaction (F9-a S9); an email-only change ends nothing.
- 400 `validation_error` with `details[{field, message, type, code}]` (`password` too short,
  `email` invalid, a missing `current_password`, an empty body).
- 400 `current_password_incorrect` (`message` "The current password is incorrect"): nothing is
  written, the email included.
- 403 `reauth_required` (account without a password only, see above).
- 409 `email_taken` (`message` "That email address is already in use"): another account has
  the address, ignoring case; the caller's own address in another case is fine.
- 429 `rate_limited` with `Retry-After`: 10 calls per hour per IP (`ACCOUNT_RATE_LIMIT`,
  shared scope `account`); the limit also caps guesses of the current password.
- 401 `unauthenticated` for anonymous callers.

### Sessions (F9-a)

Every sign-in is a server-side session: one row of `rbsessions` (`app/models/session.py`, logic
`app/services/sessions.py`). The Flask session cookie and the remember cookie hold `s:<token>`
(`secrets.token_urlsafe(32)`); only `sha256(token)` is stored, and no response ever carries the
token or its hash.

- **Lifetime.** A session is active while it is not revoked and, when remembered (`remember: true`
  at login), before its `expires_at` = sign-in + 30 days (absolute: using it never extends it);
  when not remembered, within 12 hours of its last use (or until the browser drops the session
  cookie). `last_seen_at` is written at most once every 5 minutes per session.
- **Forced re-login once.** Cookies made before F9-a hold a plain user id; they load as anonymous
  (`GET /auth/session` -> `authenticated: false`, protected routes 401 `unauthenticated`), so every
  user signs in again once after the deploy. The bodies of `POST /auth/login`, `POST /auth/logout`
  and `GET /auth/session` are unchanged.
- **Ending sessions.** `POST /auth/logout` revokes the current session and expires the remember
  cookie; the old cookies are anonymous afterwards. A password change through `PATCH /me/account`
  revokes every other session of the user (the current one stays). `flask users set-password` and
  `flask users block` revoke all of them. A blocked user is anonymous whatever the session.
- **Purge.** Ended rows are deleted by `flask sessions purge [--dry-run]` and the daily job
  `sessions_purge` (`docs/knowledge/ops-runbook.md` -> "Session purge (F9-a)").

`Session`:

```json
{"id": 12, "current": true, "device": "Firefox on Windows",
 "user_agent": "Mozilla/5.0 (Windows NT 10.0; ...) Firefox/132.0", "ip_prefix": "192.0.2.0/24",
 "created_at": "2030-01-01T12:00:00Z", "last_seen_at": "2030-01-01T12:05:00Z",
 "expires_at": null, "remember": false, "auth_method": "password", "mfa": false}
```

- `device` is computed on read from the User-Agent: browser = first of `Edg/` Edge, `OPR/` or
  `Opera` Opera, `Firefox/` Firefox, `Chrome/` or `CriOS/` Chrome, `Safari/` Safari, else Browser;
  OS = first of Windows, `iPhone`/`iPad` iOS, Android, `CrOS` ChromeOS, `Mac OS X`/`Macintosh`
  macOS, Linux. `"<browser> on <OS>"`, `"<browser>"` without an OS, `"Unknown device"` without a
  User-Agent.
- `user_agent` is the sign-in User-Agent cut to 255 characters (null when absent); `ip_prefix` the
  sign-in address as its IPv4 /24 or IPv6 /48 network (an IPv4-mapped IPv6 address counts as IPv4;
  null when unreadable). The full address is never stored.
- Times are UTC, `%Y-%m-%dT%H:%M:%SZ`; `expires_at` is null for sessions that are not remembered.
  `auth_method` is `password` (`discord` and `google` come with F9-f); `mfa` is false until F9-e.

Endpoints (`app/api/v1/sessions.py`, all U):

| Method | Path | Endpoint | Response |
|---|---|---|---|
| GET | `/me/sessions` | `api_v1.list_my_sessions` | `{items: [Session]}`: the caller's active sessions, the current one first, then by `last_seen_at` newest first; at most 3 SQL statements |
| DELETE | `/me/sessions/<id>` | `api_v1.revoke_my_session` | `{revoked: 1, current}`; ending the current session also signs the caller out like logout (the remember cookie is expired) |
| DELETE | `/me/sessions` | `api_v1.revoke_my_other_sessions` | `{revoked: n}`: every other active session of the caller; `n` may be 0 |

An id that is not one of the caller's active sessions (another user's, unknown, already revoked or
expired) is the 404 envelope and nothing changes. No new error code.

### GET /meta/game

`app/api/v1/meta.py` (`api_v1.meta_game`, P): game metadata for the catalog UI.
Anonymous and signed-in callers get 200; `Cache-Control: no-cache`. Response `data`
is a `GameMeta` (see "Data shapes"): `modes` from `GAME_MODES`; `domains`, `types`,
`supertypes`, `rarities` are the S1 tuples of `app/schemas/game_domain.py` followed by
any other distinct non-empty value found in the data (sorted case-insensitively). Types,
supertypes and domains are base values, never the stored compounds: `rbcar_type`
"Champion Unit" gives type `Unit` and supertype `Champion`, a bare "Token" only supertype
`Token`, and `rbcar_domain` "Body Chaos" gives `Body` and `Chaos`
(`catalog.type_facets` / `catalog.parse_domains`), so only a truly unknown word (type
"Creature", domain "Weird") is appended;
`sets` are every `rbset` row ordered newest first: release date descending, sets without a
date last, then id (owner feedback S19; every set dropdown and set button group of the app
uses this order, `sortSetsNewestFirst` in `frontend/src/lib/sets.ts` for lists that do not come
from here), each with
`{id, name, released_on (ISO|null), card_count}`; `price` is
`{provider: "cardmarket", currency: "EUR", updated_on (ISO|null)}` where `updated_on`
is the newest `rbcm_price` date; `rules` is `{deck: {main_size: 39, total_with_champion: 40,
runes: 12, battlefields: 3, sideboard: 10, copies_max: 3, workbench_max: 100}}` (F5-a:
`DECK_RULES` in `game_domain.py`, the values the deck rules engine `app/services/deck_rules.py`
uses; the UI never hardcodes them; other keys of `rules` are reserved for F15); `conditions` is
`["MT","NM","EX","GD","LP","PL","PO"]` (best to worst) and `languages` the 11 languages of
the collection (`CONDITIONS` / `LANGUAGES` in `game_domain.py`, F3-b). No new error code.

### GET /bans

`app/api/v1/bans.py` (U): `{items: [{name, mode, since, reason, active,
printings: [{set_id, card_id}]}]}` ordered by mode, then name; optional `?mode=1v1|2v2`
(any other value is a 400 `validation_error`). Query validation shares
`validate_query` with `GET /cards` (`app/schemas/validation.py`).

**Effective date (2026-11-19).** `since` is the date a ban applies from. A ban is **in
effect** when `since <= today`, where today is the **UTC** calendar date of the server clock
(`app.utils.clock.utcnow().date()`; Riot announces a ban list with a calendar date and no time
zone, so a ban dated 2026-11-23 applies from 00:00 UTC that day, 01:00 in Madrid). A ban dated
later is **upcoming**: `active: false` (additive key; `true` for bans in effect). Optional
`?status=active|upcoming|all` (default `all`; empty = absent); any other value is a 400
`validation_error` (`details[0]`: field `status`, message "status must be active, upcoming or
all", code `invalid_value`). Upcoming bans are shown but never applied: deck legality (every
deck route and the public deck), the `banned_in` filter of `GET /cards` and the `bans` flags of
every `CardSummary` only count the bans in effect (`app/services/bans.py::ban_map()`); the card
detail `ban_info` lists both (see below), and `CardSummary.upcoming_bans` / `DeckCard.upcoming_bans`
list the upcoming ones (banned stamp). Bans are added with `flask bans add --since`.

### GET /cards

`app/api/v1/cards.py` (`api_v1.list_cards`, U): one slice of the catalog in the
shared `CardSummary` shape, plus disjunctive facet counts. Anonymous → JSON 401.
Filtering, facets and sort MAY run in Python over the full catalog; at most 12 SQL
statements per request. Prices cover every matching card only when `sort` is
`price`/`trend_*` or a price bound is given, otherwise only the returned page.
Response: `data: {items: [CardSummary]}`,
`meta: {page, per_page, total, pages, facets, price_as_of (ISO|null)}`.
Facet key order is canonical (sets by release order, other facets by the
game-domain tuple order, then unknown values alphabetically) and preserved on
the wire (`sort_keys=False`; Flask `jsonify` sorts keys alphabetically).

Parameters (all optional; `extra='ignore'`; a min greater than its max is valid
and yields an empty result):

| Param | Type / domain | Default |
|---|---|---|
| `q` | str ≤ 100 chars (trimmed) | — |
| `text` | str ≤ 100 chars (ability text) | — |
| `set`, `domain`, `type`, `supertype`, `exclude_supertype`, `rarity`, `tag` | repeated str, each ≤ 50 chars, ≤ 50 values | `[]` |
| `domain_match` | `any` \| `all` \| `subset` | `any` |
| `energy_min`, `energy_max`, `power_min`, `power_max`, `might_min`, `might_max` | int 0-99 | — |
| `price_min`, `price_max` | float 0-100000 | — |
| `owned` | `any` \| `owned` \| `missing` | `any` |
| `banned_in` | `1v1` \| `2v2` \| `any` | — |
| `base_only` | bool | `false` |
| `sort` | `number` \| `name` \| `price` \| `trend_7d` \| `trend_30d` \| `rarity` \| `energy` \| `power` \| `might` | `number` |
| `dir` | `asc` \| `desc` | `asc` |
| `page` | int 1-10000 | 1 |
| `per_page` | int 1-200 | 50 (the Cards page offers 50, 100 and 200) |

Filter rules (case-insensitive; OR inside a parameter, AND across parameters):
`q` matches name/tag substring, `card_id`, `key` (`OGN-79a`), or the card `number`
when `q` is digits-only; `text` matches the ability; `set`/`rarity`/parsed
`type`/`supertype` match their lists; `exclude_supertype` drops cards with a listed
supertype (cards without supertype stay). Types, supertypes and domains are base values
(`catalog.type_facets`, `catalog.parse_domains`): "Champion Unit" is type `Unit` and
supertype `Champion`, "Token Battlefield" type `Battlefield` and supertype `Token`, a bare
"Token" supertype `Token` with no type, "Body Chaos" domains `Body` and `Chaos`; a card
counts in the facets under each of its base values and `type=Unit` / `domain=Body` /
`supertype=Token` match it the same way. A card with two base types (owner decision
2026-12-02, "Unit Gear") is listed under EACH of them: `type=Unit` and `type=Gear` both
match it, the type facet counts it once per type and the total once (`catalog.filter_types`,
the one place of this choice; `GET /meta/game` `types` follows it). `CardSummary.type`/`supertype`/`type_raw` are
unchanged (a bare "Token" is still `type: "Token"`, `supertype: null` there); `tag` needs one listed tag; `domain_match` = `any`
shares a domain, `all` requires every listed domain, `subset` requires every card
domain to be listed (a card without domains matches); ranges are inclusive and
exclude null-valued cards once bounded; price bounds apply to `price.market` and
exclude cards without a market price; `owned=owned|missing` filters on
`owned.total`; `banned_in` filters by ban mode (`any` = banned in at least one; bans in
effect today only, an upcoming ban does not match);
`base_only=true` keeps base printings only. `meta.facets` holds `set`, `domain`,
`type`, `supertype`, `rarity` counts computed over the cards matching every filter
except that facet's own, plus the top-30 `tag` list (`{tag, count}`) over the
cards matching every filter except `tag`. Sort ties always break by ascending
`natural_key`; `dir=desc` reverses the main key only; nulls are always last.
`meta.total` counts matching cards, `pages = ceil(total / per_page)` (0 when
total is 0); a page past the end returns `items: []` with 200.

```http
GET /riftbound/api/v1/cards?domain=Fury&sort=price&dir=desc&per_page=2
```

### GET /cards/<set_id>/<card_id>

`app/api/v1/cards.py` (`api_v1.get_card`, U): one card in the shared
`CardSummary` shape plus the keys below. Lookup is exact on both segments;
a missing card answers 404 with the standard envelope. Anonymous → JSON 401.
Filtering, ordering and user scoping run in Python over batched queries
(at most 11 SQL statements: 10 before `in_wishlists`, F3-j follow-ups).

Response: `data: CardDetail` = `CardSummary` plus `ability` (text|null),
`artist` (already in the summary), `set: {id, name, released_on (ISO|null)}`,
`price_detail` (null when unmapped; else `{date, product_id, columns` with the
11 `rbprc_*` columns as floats|null, `foil_product_id`, `foil_columns}` from
the latest rows of the canonical products, foil only when foilable and a
different product), `printings: [CardMini]` (every printing of the name by
`natural_key`, including itself), `related: [CardMini]` (owner decision
2026-12-10, S8: the cards that go with this one in the current user's decks v2:
every other card name of the current versions that hold any printing of this
name, in the legend, champion, main, battlefields and sideboard zones (never the
rune pool or the workbench; cards missing from the catalog skipped), one printing
per name (the printing of the first such deck, decks in name order, content order),
most decks holding both first, then name, at most 12; it reuses the `in_decks`
rows, so it costs no statement. When no deck pairs the card with another, the
fallback: up to 12 base printings of other names sharing ≥1 tag, most shared tags
first, then name), `related_source` (additive: `decks` or `tags`, which of the two
filled `related`; `tags` also when it is empty),
`ban_info` (`ban_info(name)`: `[{mode, since, reason, active}]` in mode order, every ban of
the name, upcoming ones too with `active: false`, so the UI can say "Banned in 1v1 from
23 Nov 2026"; `[]` when the name has no ban at all; the summary `bans` flags stay
active-only), `my_lines` (the current user's
rows of this printing ordered by foil N first, condition, language, id; each
`{id, foil (bool), qty, condition, language, selling, sell_price,
updated_at (UTC `…Z`)}`; the legacy `playset` key, read from the dropped column
`rbcol_playset`, left in F11-f), `in_decks` (the current user's decks v2: the current
version of each deck; `{deck_id, name, qty}` where `deck_id` is the deck id of
`GET /decks/<id>` and the app route `/decks/:id`, and `qty` sums every printing of
the same name over legend, champion, main, runes, battlefields and sideboard, never
the workbench; missing-card entries skipped; only decks with `qty > 0`, ordered by
name; one SQL statement). The legacy `rbdecks` table was dropped in F11-f. `in_wishlists`
(F3-j follow-ups, additive): the current user's wishlists that hold this printing
now, `[{id, name, is_default, qty}]` in the user's list order (`position`); a list
holds it when it has a line of the card's `name_key` whose printing is this
printing or is any printing (NULL set and number; a line of another printing of
the name does not count); `qty` sums those lines of the list (two finishes of the
printing add up); lists without such a line are absent, `[]` when none; never
another user's lists; one SQL statement.

```http
GET /riftbound/api/v1/cards/OGN/79
```

### GET /collection

`app/api/v1/collection.py` (`api_v1.list_collection_groups`, U, F3-b): the signed-in user's
collection as groups. Query via `validate_query` (`CollectionListQuery`): `q` (name
substring, card id, key `SET-ID` or tag), repeated `set`, `domain`, `type`, `rarity`,
`condition`, `language`; `foil=any|foil|nonfoil`, `selling=any|yes|no`,
`has_purchase=any|yes|no`; `sort=number|name|price|qty|value|pl|trend_7d|updated|rarity`
(`number` default; nulls last in both directions; ties by catalog order, non-foil first),
`dir=asc|desc`, `page`, `per_page` 25-200 (default 50). Card filters (`q`, `set`, `domain`,
`type`, `rarity`) drop groups; `type` and `domain` match base values as in `GET /cards`
(`type=Unit` keeps "Champion Unit", `domain=Body` keeps "Body Chaos"); a card with two base
types ("Unit Gear") matches `type` for EACH of them, through the same rule as `GET /cards`
(`catalog.filter_types`, 2026-12-04): `type=Unit` and `type=Gear` both keep it, and with both
it is still one group, counted once in `total_groups`, `totals` and every facet; line filters (`foil`, `selling`, `condition`, `language`,
`has_purchase`) drop lines, and a group lists and adds up only its matching lines.
`data.items` are `CollectionGroup`s; `meta` is `{page, per_page, total_groups, pages,
totals, facets, price_as_of, playset_size}`. `totals` cover every matching line, not only
the page: `{lines, qty, unique (distinct printings), value, cost (null without purchase
prices), pl (null without any), selling_value, foil_pct}`. `facets` are disjunctive group
counts for `set`, `rarity`, `condition`, `language` and `foil` (`{foil, nonfoil}`); there is
no `type` facet (the Type chips of the screen come from `GET /meta/game` `types`, without counts).
Money is rounded half up to 2 decimals, `pl_pct` to 1. At most 10 SQL statements whatever
the size of the collection (10 since F16-b: one batched query for the line locations). Other
users' lines never appear.

Locations (F16-b, additive): repeated `location` (location codes, ignoring case, at most 50) is
a line filter: it keeps the lines with copies in any of those locations (an unknown code
matches nothing; it also applies to `GET /collection/export`). Each line of `GET /collection`
appends `locations` (its first 5 locations in the user's order: `[{location_id, code,
description, qty}]`), `locations_more` (how many more it has) and `unassigned` (copies in no
location). The group keys do not change, and the lines of the write responses (`POST`,
`PATCH`, split, bulk, `GET /cards/<set>/<id>`) do not carry these keys.

```http
GET /riftbound/api/v1/collection?sort=value&dir=desc&per_page=25
```

### GET /collection/export

`app/api/v1/collection.py` (`api_v1.export_collection`, U, F3-d): the collection as a CSV download.
Query: every `GET /collection` filter (`q`, `set`, `domain`, `type`, `rarity`, `condition`,
`language`, `foil`, `selling`, `has_purchase`; `sort`, `dir`, `page` and `per_page` are accepted and
ignored; `type` lists a two-type card under each of its types, as the list does), `format=rbapp|cardmarket` (default `rbapp`; anything else -> 400 `validation_error`) and
`only_selling=true|false` (default false, forced true for `cardmarket`). The answer is
`text/csv; charset=utf-8`, starts with a UTF-8 BOM, is streamed one row at a time (the filtered
lines are held in memory to order them) and carries `Content-Disposition: attachment` and
`X-Rows-Exported: <n>`. A text cell that starts with `=`, `+`, `-`, `@`, a tab or a carriage
return gets a leading `'` so a spreadsheet does not read it as a formula.

- **RBAPP** (`rbapp_collection_<YYYYMMDDHHMMSS>.csv`, UTC): comma, minimal quoting, `\n`; header
  `set_id,card_id,name,foil,qty,condition,language,purchase_price,selling,sell_qty,sell_price`;
  one row per line in `sort=number` order; `foil` `S`/`N`, `selling` `Y`/`N`, prices with a dot and
  two decimals, empty when null. Re-importable by F3-e.
- **Cardmarket** (`<YYYYMMDDHHMMSS>_cardmarket.csv`): same bytes as the old Jinja export
  (`QUOTE_ALL`, `\n`, header `name,language,quantity,price`, ordered by card name then non-foil
  first): only `selling` lines with `sell_qty` > 0; `name` is the Cardmarket product name of the
  mapped product (exact foil mapping, else unclassified, else any; newest `rbcm_products` row),
  else the card name; `quantity` is `sell_qty`; `price` is `sell_price`, else the market price,
  else `0.00`, formatted with `{:.2f}` like the Jinja export. A golden test compares the output with
  the Jinja route's bytes, frozen in `tests/fixtures/collection_export_cardmarket_golden.csv` before the
  route was removed.

### Collection import (F3-e)

Two steps, both `U`, JSON bodies. Only the RBAPP format (the file `GET /collection/export` writes)
is read; other formats wait for the owner's samples.

- `POST /collection/import/preview` `{text, format?: "auto"|"rbapp"}` -> 200 `{preview_id, format,
  rows, summary: {total, ok, warning, error, skipped, will_load, printings}}` (`skipped` = rows
  marked `charged` `S`, `will_load` = `ok`, `printings` = distinct (set, card, foil) of the `ok`
  rows: what `replace` would replace). `text` is at most 2 MB and 10 000 data
  rows (else `validation_error`, field `text`, `out_of_range`, `params.max`). A UTF-8 BOM is
  stripped; the header is required and must contain every RBAPP column (any order, any case,
  extra columns ignored), else 400 `import_format_unknown`. The cell separator is `,` or `;`
  (owner request 2026-12-02: Excel with Spanish regional settings saves `;`), chosen from the
  header line (the first line; a blank first line is still `import_format_unknown`): the
  separators are tried in the order of their count outside quotes on that line (`,` first on a
  tie) and the first one that gives every RBAPP column wins; neither = `import_format_unknown`.
  Every data row is read with that separator, so a mixed file (comma header, `;` rows or the
  reverse) shows its rows as errors (`card_not_found`), never a silent misreading. `format` stays
  `rbapp` for both separators. Nothing is written to the collection.
  The parsed rows are stored in `rbimportpreviews` for 30 minutes; expired previews are deleted at
  the start of every preview request and a user keeps only their latest one.
- Each row is `{line (1-based, header = 1), status: ok|warning|error|skipped, reason_codes,
  similar_id, similar_name, card? (CardSummary when resolved), set_id, card_id, foil, qty,
  condition, language, purchase_price, selling, sell_qty, sell_price}`. Reason codes: errors `card_not_found`, `invalid_value` (foil,
  language or selling), `foil_not_allowed`, `invalid_qty` (1-9999), `invalid_price` (empty or >= 0
  up to 999999.99, `.` or `,` as decimal separator whatever the cell separator: `12,50` unquoted in a
  `;` file or quoted `"12,50"` in a comma file = 12.50; more than two decimals are rounded half up,
  so `1,234` = 1.23, never 1234; a thousands separator is not read, `1.234,50` is
  `invalid_price`), `invalid_sell_qty` (0-`qty`); warnings
  `name_mismatch` (the name does not match the card of the code, `name_key` compare),
  `unknown_condition`, `duplicate_row` (same merge key as an earlier row that is not `skipped`);
  neutral `already_charged` (status `skipped`: the row's `charged` cell is `S`, any case, so it was
  loaded by an earlier import; it is never loaded again, is not checked for duplicates and gets no
  suggestion). Only `ok` rows load (owner request 2026-12-03): warnings and errors never do. `set_id` is upper-cased and `card_id` lower-cased;
  `foil` accepts `S|N|true|false|1|0`; an empty `sell_qty` is 0, or `qty` when `selling` is `Y`;
  a leading `'` that the export adds before formula-like text is removed. A data row read as one
  cell that is itself a line of the file's separator is split again with that separator (owner
  feedback 2026-12-02: Excel with `;` as the list separator opens a comma file as one column and
  saves the lines that hold a `"`, the names with a comma, as one quoted cell; a `;` file can do
  the same in a spreadsheet that uses `,`); a one-cell row without the separator stays as it is.
  Only one-cell rows are split, so a quoted name holding `,` or `;` in a normal row is never cut.
  The example file of the wizard stays comma-separated.
- `POST /collection/import/commit` `{preview_id, mode: "add"|"replace"}` -> 200 `{created, merged,
  replaced, skipped, charged, not_charged, already_charged, rows, result_file}`. An unknown,
  expired or another user's preview -> 410 `import_expired`. Only the `ok` rows load (owner request
  2026-12-03), in one transaction (all of them or none; a failure loads nothing and keeps the
  preview); every other row is left out and reported, so the load is partial by design: `add` adds
  each `ok` row with the merge rule of `POST /collection`; `replace` first deletes the user's lines
  of every (set, card, foil) of the **loaded** rows (`replaced` counts them); a row that does not
  load never deletes anything, and printings not in the file are untouched. `charged` = rows
  loaded now, `not_charged` = warning and error rows, `already_charged` = `skipped` rows,
  `skipped` = `not_charged + already_charged` (rows not loaded by this commit). A preview without
  `ok` rows is still a 200 that loads nothing (`charged: 0`) and returns its result file. `rows` =
  one `{line, charged: "S"|"N", reason_codes, similar_id, similar_name}` per data row (`S` for a
  loaded or `skipped` row). `result_file` = `{name: "rbapp_import_result_<UTC yyyymmddHHMMSS>.csv",
  text}`, the result CSV built by the server (no other route; the wizard saves it from memory): a
  UTF-8 BOM, `,` separator, `\n` line ends, minimal quoting, every cell through the export's formula
  guard (`collection_export.defuse`: a cell starting with `=`, `+`, `-`, `@`, tab or CR gets a
  leading `'`, which the import removes again), header exactly
  `set_id,card_id,name,foil,qty,condition,language,purchase_price,selling,sell_qty,sell_price,charged,similar_id,similar_name,reason`,
  one line per data row in file order: the 11 RBAPP cells as written (trimmed, the export's `'`
  removed; a `;` file comes back comma-separated with its cells unchanged, e.g. `12,50`), `charged`,
  the suggestion and `reason` = the reason codes joined by `;` (empty for a loaded row). Re-upload:
  the result file is a valid import file (extra columns are ignored, `charged` `S` rows are
  `skipped`), so the user fixes the `N` rows and uploads the whole file again: only the fixed rows
  load and nothing is loaded twice. The preview is deleted when the commit succeeds. The commit never
  reads the text again: it applies the rows the preview stored (with the written cells and the
  suggestions), so a `;` file commits exactly what it previewed. A preview stored before this change
  commits with empty written cells in its result file.
- Suggestions (`similar_id`, `similar_name`; empty strings when there is nothing to propose) are
  computed at preview time only for `warning` and `error` rows, from the catalog the preview already
  read (no extra query, whatever the number of rows): when the written (set, card) exists and its
  `name_key` equals the written name's, nothing; when it exists, `similar_name` = its catalog name
  (what that code really is, also when the name cell is empty); `similar_id` = the card id **in the
  written set** whose name best matches the written one: both names through
  `cardmarket_matcher.normalize_name` (else `name_key`), `difflib.SequenceMatcher` ratio >= 0.6
  (quick-ratio prefilter), ties by a plain numeric id first, then the lowest number, then natural
  order (so `45` before `300` before `12a`; alt and signed printings only when no plain one has
  that name); empty when the name is empty, the set has no cards (unknown set) or the best match is
  the written id. When the written code has no card, `similar_name` = the catalog name of the
  `similar_id` card, so one round of fixing is enough (owner decision 2026-12-03). Each distinct
  (set, normalised written name) is matched once per preview, at most 2000 (`SUGGEST_MAX`); later
  ones get no `similar_id`. Measured on the SQLite test database with 5 sets x 300 cards: 500
  distinct non-OK names ~0.95 s (about 2 ms each).

### Collection writes (F3-c)

`app/api/v1/collection.py`, all `U`, JSON bodies, scoped to the signed-in user: a line that is not
theirs answers 404 (never 403). Every write stamps `rbcol_chadat`; money is rounded half up to 2
decimals; lines come back as `CollectionLine` plus `set_id` and `card_id`.

- `POST /collection` `{set_id, card_id, foil, qty 1-9999, condition?, language?, purchase_price?,
  selling?, sell_qty?, sell_price?}` -> 201 `{line, merged}`. An identical line (same card, foil,
  condition, language, purchase price, selling flag and sell price, NULL-safe) is merged: `qty` and
  `sell_qty` are added in SQL. `selling: true` without `sell_qty` sells every copy; without
  `sell_price` it asks market x 1.05 (null without a market). Errors: unknown card ->
  `validation_error` on `card_id`; `foil: true` on a card with no foil version -> 400
  `foil_not_allowed`; `sell_qty` > `qty` -> 409 `insufficient_quantity`.
- `PATCH /collection/<id>` any of `qty, condition, language, purchase_price, selling, sell_qty,
  sell_price, if_updated_at` -> the line. Lowering `qty` below `sell_qty` lowers `sell_qty`;
  `sell_qty` > `qty` -> 409 `insufficient_quantity` (`params.available` = the quantity);
  `selling: true` on a line with nothing for sale sells every copy and, without any price, asks
  market x 1.05; `selling: false` keeps `sell_qty` and `sell_price`. The edit is applied only if the
  line still has the change time it was read with: a different `if_updated_at` (ISO, compared to the
  second) or a concurrent change -> 409 `stale_line`, nothing changed.
- `DELETE /collection/<id>` -> `{deleted: <line>}`; posting that object back to `POST /collection`
  restores the line (undo).
- `POST /collection/<id>/split` `{qty, condition?, language?, purchase_price?, selling?, sell_price?}`
  -> `{source, target, merged}`: moves `qty` copies (at least one stays, else 409
  `insufficient_quantity` with `available = quantity - 1`) into a new line made from the source with
  the given fields replaced, or into an identical existing line (quantity added in SQL). The source
  `sell_qty` is clamped to its new quantity; the target sells all its copies when `selling` is true,
  none otherwise. A split that changes nothing moves nothing (`merged: true`, source = target).
- `POST /collection/bulk` `{ids: 1-1000, set: {condition?, language?, selling?,
  sell_qty_rule: all|none|keep_n, keep: 1-9, sell_price?, purchase_price?}}` -> `{updated: n}`, or
  `{ids, delete: true}` -> `{deleted: [lines]}`. All or nothing: an id that is not the user's -> 404
  and nothing changes. `keep_n` sells `max(0, qty - keep)`.
  Locations (F16-x): without `set.location_id` every line keeps its locations (the other fields are
  changed in place). `location_id: <id>` (a location of the user, else the 404 envelope) puts all
  the copies of each line there (its assignment becomes `{id: quantity}`, unassigned copies
  included); `location_id: null` makes them all unassigned. `location_id` alone is a non-empty
  `set` (`null` included) and combines with the other fields in the same transaction. A locked
  location whose quantity would change on any line (a locked target, or copies of a line in a
  locked location) -> 409 `location_locked` with `params {codes: "B001-F001-P0002, DECK-001"}`
  (the user's order, joined with ", ") and nothing changes, the other fields included. A bad
  `location_id` (0, negative, not an integer) -> 400 `validation_error`.
- `POST /collection/keep-playset` `{set_id, card_id, keep}` -> `{name, keep_playset, kept,
  playset_size, playset_short}`: inserts or deletes the `rbkeepplayset` row of the card name
  (idempotent). `kept` counts the copies not for sale of every printing of the name.
- `GET`/`PATCH /me/prefs` also carry `playset_size` (`null` = 3, otherwise 1-9; out of range ->
  `validation_error`, `out_of_range`, `params {min: 1, max: 9}`).

New error codes: `foil_not_allowed` (400), `insufficient_quantity` (409, `params.available`),
`stale_line` (409).

### GET /products

`app/api/v1/products.py` (`api_v1.list_products`, U, F14-b): the sealed product catalog
(`rbproducts`, only `rbpdt_type = 'nonsingle'`; hidden products appear only to users who own
them, F14-c). Query via
`validate_query` (`ProductListQuery`): `q` (case-insensitive name substring), repeated `kind` and
`set` (case-insensitive), `owned=any|owned|missing` (F14-c: `owned` = the caller has at least one
copy in `rbuserproducts`, `missing` = none; it also narrows the facets and `total`), `listed=true|any` (default `true`: only products in the latest Cardmarket file),
`sort=name|price|change_7d|change_30d` (default `name`; nulls last in both directions, ties by
name), `dir=asc|desc`, `page`, `per_page` 24-96 (default 48). Any other value -> 400
`validation_error`. `data.items` are `ProductSummary`s; `meta` is `{page, per_page, total,
pages, facets: {kind, set}, price_as_of}`. The facets are disjunctive counts (each ignores its
own filter): `kind` in the `PRODUCT_KINDS` order (`booster`, `booster_box`, `champion_deck`,
`sealed_box_set`, `accessory`, `other`: the owner's taxonomy of 2026-11-20, migration
`0033_product_kinds`; a `kind` that is not one of them matches nothing), `set` by set release order then unknown set
ids by name; products with a NULL kind or set are not counted. `price_as_of` is the newest
`rbcm_price` date (as in `GET /cards`). At most 10 SQL statements whatever the size of the
catalog (6 today: the caller's owned quantities are one more).

```http
GET /riftbound/api/v1/products?kind=booster_box&sort=price&dir=desc
```

### GET /products/<id>

`api_v1.get_product` (U): `ProductSummary` + `{description, columns: {avg7, trend, low, avg30}
(floats or null, the product's latest `rbcm_price` row) | null (no row), lines}`. `lines`
(F14-c) are the caller's `rbuserproducts` lines of the product, oldest first, each an
`OwnedProductLine` without `product`: `{id, quantity, purchase_price|null, note|null,
value|null, pl_abs|null, pl_pct|null, updated_at}` (`[]` when the caller owns none; another
user's lines are never shown). A missing id, a product that is not a non-single, or a hidden one
the caller does not own answers the 404 envelope; an unlisted product is shown with
`listed: false`. At most 6 SQL statements.

### GET /products/<id>/prices

`api_v1.get_product_prices` (U): `{range, points: [{date (ISO), value, avg7, trend, low}]}`,
ascending, one point per `rbcm_price` row of the product. Query `range: 30d|90d|1y|all = 90d`
(`ProductPricesQuery`; a bad range -> 400 `validation_error`, `field: "range"`,
`code: invalid_value`); the window runs from the latest row - 30/90/365 days inclusive (`all` =
every row). `value` follows the product rule below; a product without rows answers
`points: []`. Same 404 cases as the detail (a hidden product's history is shown to its owners).

### Owned products (F14-c)

`app/api/v1/me_products.py` (U), logic in `app/services/user_products.py`. The caller's sealed
products (`rbuserproducts`). The products total is **never** part of the collection value:
`GET /collection`, its totals and every F3 field ignore these lines; the daily snapshot keeps
them apart in `rbvsn_products_value`.

`OwnedProductLine` = `{id, product: ProductSummary, quantity, purchase_price|null, note|null,
value|null, pl_abs|null, pl_pct|null, updated_at (UTC, "YYYY-MM-DDTHH:MM:SSZ")}`, keys in this
order. `product.owned_qty` adds up all the caller's lines of that product. `value` = product
price (`ProductSummary.price.value`) x quantity, null without a price; P/L as F3-b: `pl_abs` =
(price - purchase) x quantity and `pl_pct` = (price - purchase) / purchase x 100, both only with a
price and a purchase price above 0. Money is rounded half up to cents, `pl_pct` to one decimal.

- `GET /me/products` (`api_v1.list_my_products`) -> `{items: [OwnedProductLine], total: {value,
  lines, qty, unpriced}}`: ordered by product name (case-insensitive), then id; hidden products
  the caller owns are included. `total.value` = sum of the priced line values (0 when none),
  `lines` = number of lines, `qty` = copies, `unpriced` = lines without a price. No pagination.
  At most 6 SQL statements whatever the number of lines.
- `POST /me/products` (`api_v1.create_my_product`) body `{product_id (int >= 1), quantity (strict
  int 1-9999), purchase_price? (0-999999.99 or null), note? (up to 200 characters, trimmed; empty =
  null)}` -> 201 `{line, merged}`. An unknown `product_id` or one that is not a non-single -> 400
  `validation_error` with `details: [{field: "product_id", message: "unknown product", type:
  "value_error", code: "invalid_value"}]` (a hidden non-single can be added). A line of the same
  product with the same purchase price (NULL-safe) gets the quantity added in SQL (`merged:
  true`); it keeps its note, or takes the sent one when it had none. A merge past 9999 copies ->
  400 `validation_error`, `field: "quantity"`, `code: out_of_range`, `params: {max: 9999}`, and
  nothing changes. Extra keys are ignored, so a deleted line can be posted back with its
  `product_id`.
- `PATCH /me/products/<id>` (`api_v1.update_my_product`) any of `{quantity, purchase_price,
  note}` (same domains; `quantity: null` is a 400; `null` clears the price or the note) -> 200 the
  `OwnedProductLine`. No merge on edit. `updated_at` is refreshed.
- `DELETE /me/products/<id>` (`api_v1.delete_my_product`) -> 200 `{deleted: OwnedProductLine}`
  (its `product.owned_qty` no longer counts the line).

An id that does not exist or is another user's line -> the 404 envelope (PATCH/DELETE).

### Locations (F16-b)

`app/api/v1/locations.py`, all `U`, logic in `app/services/locations.py` (F16-a). Everything is
scoped to the signed-in user: a location or line id that is not theirs (or does not exist) ->
the 404 envelope, never 403.

`Location` = `{id, code, description|null, position (1..n, the user's order), locked (bool),
deck_id|null (the mounted deck, F16-e), copies (copies kept there), cards (lines kept there),
is_default (bool)}`, keys in this order. `code` is 1-32 letters, digits or `-`, unique per user
ignoring case; `description` is up to 200 characters (trimmed; empty = null).

Default location (owner feedback 2026-12-10, S11 / L2; migration `0034_default_location`,
column `rblocations.rbloc_is_default`): a user has at most one default location (partial unique
index `rblocations_user_default_uq`), and exactly one while they have any location. The first
location a user creates (any new one while they have no default) is the default; "mark as
default" moves it; deleting the default promotes the remaining location with the lowest
position, and deleting the last location leaves none. A locked location can be the default and
be locked or unlocked like any other; reorder and rename never move it. The migration gave every
user who already had locations the one with the lowest position. The collection writes and the
import do not read it (the "a location must exist" rule lives in the add dialog).

- `GET /locations` (`api_v1.list_locations`) -> `{data: {items: [Location]}, meta:
  {unassigned_copies}}` in the user's order; `unassigned_copies` = the copies of all the user's
  lines that are in no location.
- `POST /locations` (`api_v1.create_location`) `{code, description?}` -> 201 `Location`, last in
  the order. A code the user already has (ignoring case) -> 409 `already_exists`; a bad code ->
  400 `validation_error` on `code` (`required`, `too_short`, `too_long` with `params.max` 32,
  `invalid_format`, or `invalid_value` when it is not a string).
- `GET /locations/next-code?bump=block|row|pack[&after=CODE]` (`api_v1.suggest_location_code`)
  -> `{code}`: the suggested `B001-F001-P0001` code (F16-R1a, D6): the chosen part goes up by one,
  the parts to its right restart at 1, widths and case are kept and codes the user already has
  are skipped. Without `after` it follows the user's newest location with that pattern, or is
  `B001-F001-P0001` when there is none; `after` without the pattern (`DECK-001`, `Binder`) or a
  result over 32 characters -> `code: null`. `bump` is required; another value -> 400.
- `PATCH /locations/<id>` (`api_v1.update_location`) any of `{code, description, locked}` ->
  `Location`. Only the sent keys change; `description: null` clears it; `code: null` or
  `locked: null` -> 400. A **locked location can be renamed** (code and description are only
  labels); what a lock makes read-only is the copies it holds. A duplicate code -> 409
  `already_exists` and nothing changes.
- `DELETE /locations/<id>` (`api_v1.delete_location`) -> `{deleted: Location}` (with its counts
  before the delete). Its copies become unassigned (line totals do not change) and the order
  closes up. A locked deck location (`deck_id` set) -> 409 `location_locked`; a locked ordinary
  location can be deleted. Deleting the default promotes the remaining location with the lowest
  position (`deleted.is_default` is `true`; `GET /locations` shows the new one).
- `POST /locations/<id>/default` (`api_v1.set_default_location`, "mark as default"), no body (a
  body is ignored) -> `Location` with `is_default: true`. The previous default is unmarked in the
  same transaction; idempotent; a locked location can be marked. A foreign or unknown id -> the
  404 envelope and nothing changes. CSRF token required like every unsafe route; refused for a
  personal API key (read only).
- `PUT /locations/order` (`api_v1.reorder_locations`) `{ids}` -> `{items: [Location]}`: every
  location id of the user, each once, in the new order (positions 1..n). A missing, repeated,
  foreign or unknown id -> 400 `validation_error` on `ids` (`invalid_value`); nothing changes.

Copies of one collection line (F16-R4). `LineLocations` = `{locations: [{location_id, code,
description|null, locked, qty}] (the user's order), unassigned, total (the line quantity)}`.

- `GET /collection/<id>/locations` (`api_v1.get_line_locations`) -> `LineLocations`.
- `PUT /collection/<id>/locations` (`api_v1.put_line_locations`) `{assignments: [{location_id,
  qty (1-9999)}]}` (each location at most once, else 400) -> `LineLocations`. Replaces the line's
  assignment atomically; a location of the line that is not sent loses its copies (`[]` frees
  them all). A locked location whose quantity would change (raised, lowered or dropped) -> 409
  `location_locked`, so a locked location must be sent with its current quantity; then, a sum
  above the line quantity -> 409 `location_over_quantity` with `params {max: <line quantity>,
  requested: <sum>}`. Nothing changes on any error.
- `POST /collection/<id>/locations/move` (`api_v1.move_line_locations`) `{from_location_id|null,
  to_location_id|null, qty (1-9999)}` -> `LineLocations`; `null` is unassigned, the two sides must
  differ (else 400). From unassigned, more than the unassigned copies -> 409
  `location_over_quantity` (`params {max: <unassigned>, requested}`); from a location, more than
  it holds -> 409 `insufficient_quantity` (`params.available`); a locked side -> 409
  `location_locked`.

New error codes: `location_over_quantity` (409, `params.max`, `params.requested`) and
`location_locked` (409). `insufficient_unlocked` (deck mount) arrives with F16-e.

### Decks (F5-d)

`app/api/v1/decks.py`, all `U`, logic in `app/services/decks.py`, rules from
`app/services/deck_rules.py` (F5-a). Only the owner sees a deck (D-F5-9): another user's deck,
an unknown id or an unknown version seq -> the 404 envelope on every route, never 403;
anonymous -> 401 `unauthenticated`. Text import/export: "Deck import/export (F5-e)" below; the
share link and the public deck: "Deck sharing (F5-g)" below; the deck against the collection
and "missing to wishlist": "Deck vs collection (F5-f)" below.

Shapes (keys in this order):

- `Content` = content v2 (F5-R6, `app/schemas/deck_content.py`): `{v: 2, legend: ref|null,
  champion: ref|null, main: [line], runes: [line], battlefields: [ref], sideboard: [line],
  workbench: [line]}`, `ref = {set, id}`, `line = {set, id, qty ≥ 1}`. Printings are kept.
- `DeckCard` = `CardMini` (`set_id, card_id, key, name, domains, type, supertype, rarity,
  image_src, image_thumb_src, is_base, market, owned_total`) + `bans, upcoming_bans` (as in
  `CardSummary`, banned stamp 2026-12-10: from the one ban query the deck routes already run, no
  extra SQL statement; the public deck carries them too, ban status being public game data) +
  `tags, energy, power, might, variants, keywords` (the last five added by F5-i). `market` is the non-foil price chain of the
  printing; `owned_total` the caller's copies of that printing. `energy`, `power`, `might` are
  `int | null` as stored; `variants` (≥ 1) counts the catalog printings that share the card's
  `name_key`, every set included (the "N alt arts" badge is `variants - 1`); `keywords` are the
  `[Name]` markers of the ability text (`catalog.keywords_of`, **approximate**: no column stores
  them): a trailing number dropped (`[Assault 2]` -> `Assault`), reminder text in parentheses,
  markers of fewer than two letters (`[2]`, `[>]`, `[A]`) and `:rb_*:` symbols skipped, each word
  capitalised, distinct, in order of first appearance. They come from the card rows the request
  already reads: no extra SQL statement.
- `Legality` = `{"1v1": Result, "2v2": Result}`, `Result = {legal, issues: [{code, params}],
  completeness: {legend, champion, main, runes, battlefields, sideboard: {have, need, missing}}}`
  (`deck_rules.validate`, issue codes in `F5-a-deck-rules-engine.md`). Always computed on read,
  with the bans in effect at that moment (`ban_map`, by `name_key`; a ban dated after today,
  UTC, is not applied yet); never stored.
- `DeckHead` = `{id, name, mode, visibility, created_at, updated_at, share}` (ISO UTC, `Z`);
  `share` = `{slug, url} | null` (F5-g, additive: every shape built on `DeckHead` carries it).
- `DeckListItem` = `DeckHead` + `{legend: DeckCard|null, champion: DeckCard|null, domains,
  counts: {main, runes, battlefields, sideboard, workbench}, value, value_unpriced, legal:
  {"1v1": bool, "2v2": bool}, issues: {"1v1": [code], "2v2": [code]}}`. `counts` sum the copies
  of each zone (battlefields: entries); the workbench is its own count and never part of `main`.
  `issues` are the distinct issue codes in engine order.
- `DeckDetail` = `DeckHead` + `{current_seq, content, cards: {"<set>-<id>": DeckCard},
  unknown_cards: [{zone, set, id}], domains, counts, value, value_unpriced, legality}`.
  `cards` holds every known printing of the content; a printing missing from the catalog is
  left out of `cards` and of the legality and listed in `unknown_cards` (it still counts in
  `counts` and as unpriced).
- `VersionItem` = `{seq, note|null, created_at, is_current}`; `VersionDetail` = `VersionItem` +
  `{content, cards, unknown_cards, domains, counts, value, value_unpriced, legality}`.

**Value rule** (EUR): Σ market price × copies over legend, champion, main, runes, battlefields
and sideboard, rounded to cents. The workbench never counts (product.md). `value_unpriced` = the
copies of those zones without a price (cards missing from the catalog included).

Routes:

- `GET /decks` (`api_v1.list_decks`) -> `{items: [DeckListItem]}`, newest `updated_at` first
  (then id descending). 9 SQL statements whatever the number of decks (user, heads, current
  versions, cards, sets, bans, prices ×2, owned copies).
- `POST /decks` (`api_v1.create_deck`) `{name (trimmed, 1-80), mode: 1v1|2v2}` -> 201
  `DeckDetail`: private, version 1 with the empty content as the current version. A name the
  caller already has (exact) -> 409 `already_exists`; another user's name is free.
- `GET /decks/<id>` (`api_v1.get_deck`) -> `DeckDetail` of the current version.
- `PATCH /decks/<id>` (`api_v1.update_deck`) any of `{name, mode, visibility: private|public}` ->
  `DeckDetail`. Only the sent keys change, none is nullable (400); a taken name -> 409
  `already_exists`. No version is created; `updated_at` is refreshed.
- `DELETE /decks/<id>` (`api_v1.delete_deck`) -> `{deleted: DeckHead}`; every version goes too.
- `POST /decks/<id>/duplicate` (`api_v1.duplicate_deck`) optional JSON body `{name?}` (no body,
  `{}`, `null` or a blank name = the default name; otherwise trimmed, 1-80 like `POST /decks`)
  -> 201 `DeckDetail` of a **new** deck of the caller: same `mode`, the source's **current**
  content copied as stored (every zone, workbench included; cards missing from the catalog and
  hard limits kept, no rules check), `visibility` private, no share link, its own version 1
  (`current_seq` 1, note null). Not copied: the version history and the version notes. Default
  name: the first free `<name> (copy)`, `<name> (copy 2)`, `<name> (copy 3)`... among the
  caller's decks, the source name cut (trailing spaces dropped) so the whole fits 80. An
  explicit name the caller already has -> 409 `already_exists` (as `POST /decks`); an invalid
  one -> 400 `validation_error`; a body that is not JSON -> 400. The source is not changed
  (`updated_at` and current version kept). Another user's deck or an unknown id -> 404. No
  audit row (deck writes are not audited). 16 SQL statements whatever the number of cards.
- `PUT /decks/<id>/content` (`api_v1.put_deck_content`) `{content: Content}` -> `DeckDetail`.
  Autosave (D-F5-3): rewrites the **current** version in place, refreshes the head's
  `updated_at`, creates no version. The shape is `DeckContentV2` (400 `validation_error`, fields
  like `content.main.0.qty`). A card not in the catalog -> 400 `validation_error` with one detail
  per card `{field: "content.main.1", message: "unknown card XXX-9", type: "value_error", code:
  "invalid_value"}`. A hard limit (F5-R9, `deck_rules.hard_limit_violations`: copies per name > 3
  over main + sideboard + workbench + champion, sideboard > 10, workbench > 100 distinct names,
  battlefields > 3, runes > 12, a token outside the workbench) -> 400 `deck_limit_exceeded` with
  `params` = the first violation `{rule: copies|sideboard|workbench|battlefields|runes|token,
  max, name?}` and a `message` naming them all (`The deck goes over a limit: copies (max 3)
  ("Desert Scout"); runes (max 12).`). Nothing is stored on any error. Soft rules (sizes not
  reached, identity, champion tag, bans) never block: they come back in `legality`.
- `GET /decks/<id>/versions` (`api_v1.list_deck_versions`) -> `{items: [VersionItem]}`, newest
  seq first.
- `POST /decks/<id>/versions` (`api_v1.create_deck_version`) `{note?: ≤ 200, trimmed, empty =
  null}` (send `{}` for no note; a JSON body is required) -> 201 `VersionDetail`: a copy of the
  current content as a **new** version (next seq), which becomes the current one; the older
  versions never change again through autosave.
- `GET /decks/<id>/versions/<seq>` (`api_v1.get_deck_version`) -> `VersionDetail`.
- `POST /decks/<id>/versions/<seq>/restore` (`api_v1.restore_deck_version`) -> 201
  `VersionDetail`: version `seq` is copied into a **new** version (next seq, note `Restored from
  version <seq>.`), which becomes the current one. No version is overwritten or deleted.
- `GET /decks/<id>/diff?a=&b=` (`api_v1.diff_deck_versions`, both ≥ 1, else 400 "Invalid query
  parameters") -> `{a, b, zones: {legend, champion, main, runes, battlefields, sideboard,
  workbench: {added, removed, changed}}, cards: {"<set>-<id>": DeckCard}}`. Entries
  `{set, id, before, after}` (copies; 1 for legend, champion and each battlefield) compare
  printings (set, id) from `a` to `b`: `added` only in `b`, `removed` only in `a`, `changed`
  in both with another quantity; ordered by card name (`name_sort_key`), then set and id.
  `cards` names every printing in an entry that is in the catalog.

New error code: `deck_limit_exceeded` (400, `params {rule, max, name?}`). Legality issues are
never HTTP errors.

### Deck import/export (F5-e)

`app/api/v1/decks.py`, all `U`, logic in `app/services/decks.py` over the pure
`app/services/deck_text.py`. One format only (owner, 2026-11-04): the common text every deck site
exports (`docs/requirements/F5/samples/deck-export-text-1.txt`):

```
Legend:
1 Riven, The Exile

Champion:
1 Riven, Broken Blade

MainDeck:
3 Discipline
...

Battlefields:
1 Star Spring

Rune Pool:
7 Chaos Rune
5 Calm Rune

Sideboard:
2 Decree of Focus
```

`format` is `auto` (default) or `text` (the same); anything else -> 400 `import_format_unknown`
(`The deck format is not recognised. Use the text format.`). `text` is at most 64 KB (UTF-8) and
2000 lines (a final newline ends a line), else 400 `validation_error` (`details[0]` `{field:
"text", code: "too_long", params: {max: 65536 | 2000}}`).

**Parser.** Lines split on `\r\n`, `\r` or `\n`, trimmed; blank lines ignored. Headers: case-insensitive,
with or without a final `:` / `：`, spaces collapsed: `Legend(s)`, `Champion(s)`, `Chosen Champion`,
`MainDeck`, `Main Deck`, `Main`, `Battlefield(s)`, `Rune Pool`, `Runes`, `Rune`, `Sideboard`,
`Side Board` (and the prototype's Spanish ones). Card lines: `N Name`, `Nx Name`, `N x Name`; a
line without a quantity is 1. The same name twice in a block is one line (quantities added).
Resolution: an explicit id `SET-ID` (the whole text, a final parenthesis `Name (OGN-247)` or a
final square bracket `Name [OGN-247]`) wins when it exists; else the `name_key` of the name (case,
typographic apostrophes, spaces); else a legend written `Tag, Name` (legends store the bare name,
the champion is a tag); else the name without accents. A name gives its base printing (`is_base`).
Ids ignore the case of the set and of the suffix and the leading zeros of the number: `[RAD-043]`,
`[rad-43]` and `(RAD-0043)` are `RAD` `43`, `[VEN-044A]` is `44a`, `[VEN-T04]` is `t04`.

**Square brackets** (owner, 2026-11-05: the export of the deck sites the owner uses ends each line
with its printing, `1 Riven, Broken Blade [RAD-043]`) are always a printing, never silently
replaced by another one: a bracket id that is not in the catalog loads the base printing of the
written name with `printing_unknown`, or nothing with `unknown_card` `params {id}` when the name
is not known either; an id whose card has another name than the written one loads that printing
with `name_mismatch` (also for a parenthesis id). A parenthesis that is not an id (`(Alt Art)`)
is not a warning: the name before it is read. The export never writes brackets (unchanged).

`Warning` = `{line: int|null, text, reason_code, params}` (`line` 1-based, `text` the trimmed
line), in line order, then the hard limits:

| reason_code | When | Effect |
|---|---|---|
| `no_zone` | a card line before any header or after an unknown one | placed by type (Legend -> legend, Champion Unit -> champion, Battlefield, Rune, else main) |
| `zone_unknown` | a `...:` line that is not a known header | its lines get `no_zone` |
| `quantity_invalid` | quantity outside 1..99 | line skipped |
| `unknown_card` (`params {id}` when written `Name [SET-NNN]`, else `{}`) | no card matches | not in the content |
| `printing_unknown` (`params {id, name}`) | the `[SET-NNN]` printing is not in the catalog, the name is | the base printing of the name |
| `name_mismatch` (`params {written, found}`) | the explicit printing exists but its card is not the written name (`found` = its text name) | **that printing** |
| `ambiguous_card` | only the accent-free match, and it fits several names | not in the content |
| `wrong_zone` (`params {name, zone}`) | the card's type does not belong in the block | **kept in that block**; legality flags it (`card_off_identity`) |
| `slot_taken` (`params {name, zone, to, qty}`) | a second legend / champion (or qty > 1) | extra legends -> workbench, extra champions -> main |
| `hard_limit` (`line: null`, `params` = the `deck_limit_exceeded` params) | the content breaks a hard limit (F5-R9) | **imported as is**; legality reports it |

- `POST /decks/import/preview` (`api_v1.preview_deck_import`) `{text, format?}` -> 200
  `{deck_preview: {content, cards, unknown_cards, domains, counts, value, value_unpriced,
  legality}, warnings: [Warning], counts: {lines, copies, unresolved}}`. `deck_preview` is what
  `GET /decks/<id>` gives for that content (legality in both modes with `completeness`).
  `counts`: card lines after merging, copies placed, copies left out. Writes nothing.
- `POST /decks/import` (`api_v1.import_deck`) `{text, format?, name?, mode?: 1v1|2v2 (default
  1v1)}` -> 201 `DeckDetail` + `warnings`: a new private deck whose version 1 (current) is the
  imported content. Name: `name` (trimmed; blank = none), else the legend's text name (`Riven,
  The Exile`), else `Imported deck`; a name the caller already has gets ` (2)`, ` (3)`... (cut
  so it fits 80). It loads with warnings and hard limits: the content is stored **as is**, so
  `PUT …/content` keeps answering `deck_limit_exceeded` until every hard limit is fixed (F5-e L3).
- `GET /decks/<id>/export?format=text` (`api_v1.export_deck`, `format` defaults to `text`) ->
  200 `text/plain; charset=utf-8`, `Content-Disposition: attachment; filename="<slug>.txt"`
  (deck name, accents folded, lowercase, runs of other characters `-`; `deck` when empty).
  Blocks in the order above, `Header:` then `N Name` lines, a blank line between blocks, a final
  newline, empty blocks omitted (an empty deck is an empty file), the workbench never exported.
  Lines keep the content order (the order the deck was imported or built in), one line per
  name with the total of its printings; a legend prints `Tag, Name` (first tag) unless its name
  already starts with a tag; a printing missing from the catalog prints `SET-ID`. Importing the
  export gives the same content (printings of one name come back as the base printing).

### Deck sharing (F5-g)

`app/api/v1/decks.py` over `app/services/deck_share.py`. A deck can have one read-only share
link (`rbdeckheads.rbdkh_share_slug`); `visibility` only decides whether the public view names
the owner (D-F5-4). There is no public index of decks: a deck is reachable only through its
link.

- `POST /decks/<id>/share` (`api_v1.share_deck`, U, no body) -> 200 `{slug, url}`. `slug` = 22
  url-safe random characters (`secrets.token_urlsafe(16)`, 128 bits; `[A-Za-z0-9_-]{22}`),
  unique (a taken slug is drawn again). `url` = `<request host>/riftbound/app/d/<slug>` (the
  F5-m page; built with `url_for`, never a fixed host). Idempotent: a deck that already has a
  slug gets the same one. The deck's `updated_at` does not change.
- `DELETE /decks/<id>/share` (`api_v1.unshare_deck`, U) -> 200 `{share: null}`; the slug is
  cleared and its URL answers 404 at once. A deck without a link answers the same (no-op).
  Sharing again draws a **new** slug; the old one stays dead. Deleting the deck kills its link.
- Both: owner only; another user's deck or an unknown id -> 404 envelope, nothing changes;
  anonymous -> 401 `unauthenticated`.
- `GET /decks` items and every `DeckDetail` carry `share` (`DeckHead`).

`GET /public/decks/<slug>` (`api_v1.public_deck`, **P**): no login, never touches the session
(no `Set-Cookie`), rate limited **60 per minute per IP** (Flask-Limiter, in-memory per worker;
over it -> 429 `rate_limited` with `Retry-After`, unknown slugs count too), `Cache-Control:
no-store` on every answer (a revoked link must stop working at once). An unknown, revoked or
malformed slug -> the same 404 envelope (`The requested resource was not found`), no hint of
which. 200 -> `PublicDeck` (keys in this order):

```
{name, mode, visibility, owner: {username} | null, updated_at,
 content: {v, legend, champion, main, runes, battlefields, sideboard},
 cards: {"<set>-<id>": DeckCard}, unknown_cards, domains,
 counts: {main, runes, battlefields, sideboard}, value, value_unpriced, legality}
```

- `owner` is `{username}` only when `visibility` is `public`; a shared private deck is
  anonymous (`null`).
- The **workbench is left out** everywhere: not in `content`, `cards`, `counts`, `value` or
  `legality` (legality is computed on the shown content, so a workbench card never shows up
  in an issue). Everything else is computed on read as in `GET /decks/<id>` (both modes, bans
  of the moment, non-foil market prices).
- `DeckCard.owned_total` is `null`: neither the owner's nor the viewer's collection is read.
- Never returned: deck id, user id, email, `created_at`, `current_seq`, versions and notes, the
  slug itself or any other deck's slug.
- 7 SQL statements (head + owner username, current version, cards, sets, bans, prices ×2).

### Deck vs collection (F5-f)

`app/api/v1/decks.py` over `app/services/deck_vs_collection.py` (F5-R11 and its 2026-11-11
amendment; owner decision 5 of `docs/requirements/F3/F3-f-wishlists-design.md`). Both routes
are U and owner only: another user's deck or an unknown id -> the 404 envelope; anonymous ->
401 `unauthenticated`. The public deck (`GET /public/decks/<slug>`) is not touched.

Counting (product.md DECK-1): copies count per card **name** (`name_key`) across printings, over
legend, champion, main, runes, battlefields and sideboard of the **current version**; the
workbench is not part of the deck. For each name: `need` = the copies the deck uses (every
printing and zone added), `have` = the copies of that name in the caller's collection (every
printing, foil or not, every line **including the copies marked for sale**), `missing = max(0,
need - have)`. A name stands for **the deck's printing of it**: the first one in deck order
(content order: legend, champion, main, runes, battlefields, sideboard). Cards missing from the
catalog are left out (they have no name). The price of a name is the deck value's price of that
printing (`price_summaries` market, the non-foil chain, EUR).

`GET /decks/<id>/vs-collection` (`api_v1.deck_vs_collection_view`) -> 200 (keys in this order):

```
{missing: [{card: CardMini, zone, need, have, missing}], complete, names, cost_eur,
 owned_value, unpriced}
```

- `missing` lists only the names with `missing > 0`, ordered by section (`zone` = the first
  section that uses the name, in the content order above), then by name (`name_sort_key`).
  `card` is the `CardMini` of the deck's printing (`owned_total` = the caller's copies of that
  printing, `market` its price).
- `complete` = names fully owned, `names` = every name of the deck.
- `cost_eur` = sum over the missing names of `missing x price`; names without a price add 0 and
  are counted in `unpriced` (names, not copies).
- `owned_value` = sum over **every** name of `min(need, have) x price` (what the caller already
  owns toward the deck).
- 8 SQL statements whatever the size of the deck (user, head, current version, cards, sets,
  prices x2, the caller's copies of the deck's names).

`POST /decks/<id>/missing-to-wishlist` (`api_v1.missing_to_wishlist`), body `{wishlist_id?}`
(optional; absent, empty or `null` = the caller's default list, created like the first `GET
/wishlists` does; a non-integer or < 1 -> 400 `validation_error`; another user's list or an
unknown id -> 404). One **by-printing** line per missing name: the deck's printing, foil `any`,
no max price, no note, in the `vs-collection` order. -> 200 (keys in this order):

```
{wishlist: {id, name}, added, merged, unchanged,
 skipped: [{card: CardMini, missing, reason: "list_full" | "qty_cap"}], total_missing_names}
```

- **The line is raised to the missing count, never summed.** A line of the list with the same
  target (name, printing, foil `any`) below `missing` is set to `missing` (`merged`; it keeps its
  max price and note); one already at or above it is left alone (`unchanged`). So a second call
  changes nothing: only "the number of cards missing in that deck" is ever wanted. This is not
  the `POST /wishlists/<id>/lines` merge (which adds quantities). A by-name line, or a line of the
  same printing with foil `N` or `S`, is another target (A2) and is not looked at.
- **Limits.** A new line needs room in the list (100 lines): the names that do not fit are
  skipped with `list_full` (`missing` = all their copies) and the rest goes on, in order; raising
  an existing line never needs room. A `missing` above 99 writes 99 and reports the rest
  (`missing` = the copies left out) with `qty_cap`. Never all-or-nothing, never a 409: one
  transaction, 200 whenever the deck and the list are valid (nothing missing -> `added: 0`).
- `total_missing_names` = the names with missing copies. The deck itself never changes.
- 12 SQL statements whatever the number of missing names (the 8 above, the lists, the lines of
  the list, one INSERT for the new lines, the list's date); raised lines add their UPDATE.

### Deck to collection (2026-12-24)

"Add deck to collection" (owner request 2026-12-24): `app/api/v1/decks.py`, both `U`, logic in
`app/services/deck_to_collection.py`. Only the owner: another user's deck or an unknown id ->
the 404 envelope. Both read the deck's **current version** in the dialog's zones, in this
order: `legend`, `champion`, `main`, `battlefields`, `runes`, `sideboard` (the workbench is not
part of the deck). Cards missing from the catalog are left out.

`GET /decks/<id>/to-collection` (`api_v1.deck_to_collection_preview`) -> 200 (keys in this
order):

```
{zones: [{zone, copies, lines: [{card: CardMini, qty,
          printings: [{set_id, card_id, image_src, rarity, is_base, foilable}]}]}],
 defaults: {condition: "NM", language: "English"}}
```

- Every zone is listed, empty ones too (`copies: 0`, `lines: []`); `copies` = the zone's
  copies, `lines` one per printing of the zone in content order, `card` the deck's printing
  (`market` its price, `owned_total` the caller's copies of it).
- `printings` = every printing of the card **name** (alt arts), in set and number order;
  `foilable` = the printing can be foil (`catalog.is_foilable`: common or uncommon, never a
  rune).
- 8 SQL statements whatever the size of the deck (user, head, current version, cards, sets,
  prices x2, the caller's copies of the deck's printings).

`POST /decks/<id>/to-collection` (`api_v1.deck_to_collection_add`), body `DeckToCollection`:

```
{copies: [{set, id, foil (bool, default false), qty (1..99)}] (1..200 items),
 condition? (CONDITIONS or null), language? (<= 40 characters or null), location_id (int)}
```

- Absent or `null` condition / language = `NM` / `English` (S4).
- Every copy must be a printing of a card **name of the deck** (any printing of it, so an alt
  art is fine): an unknown card (`unknown card SET-ID`) or another name (`SET-ID is not in the
  deck`) -> 400 `validation_error` with `details[].field` `copies.<index>` (`invalid_value`).
  At most the deck's copies of each name (every zone above added): more -> 400
  `validation_error`, `field` `copies`, `more copies of NAME than the deck has (N)`
  (`out_of_range`).
- `foil: true` on a printing without a foil version -> 400 `foil_not_allowed`.
- `location_id` is required (absent -> 400 `validation_error`); another user's or an unknown
  location -> 404; a locked one -> 409 `location_locked` `params {codes}`.
- Copies with the same printing and foil are one collection line, added like `POST
  /collection` does (merged into the caller's identical line: same condition, language, no
  purchase price, not for sale); the added copies go to the location (on top of what the line
  already has there; its other locations are kept). Everything is checked first and the add is
  **one transaction, all or nothing**.
- -> 200 `{added: {copies, lines, merged}, location: {id, code}}`: `lines` = the distinct
  printing + foil choices, `merged` = those that joined an existing line.
- Statements: 8 + 2 per distinct line (session, head, version, the cards of the deck and the
  copies; per line its identical-line SELECT and its INSERT or UPDATE; the location, the lines'
  quantities, their assignments, one INSERT of the assignments).

### Wishlists (F3-f-2)

`app/api/v1/wishlists.py`, all `U`, logic in `app/services/wishlists.py`, tables of migration
`0026_wishlists` (design: `docs/requirements/F3/F3-f-wishlists-design.md`). Everything is scoped
to the signed-in user: a list id that is not theirs (or does not exist), or a line id that is
not in the list of the URL, -> the 404 envelope on every route, never 403. Price alerts
(`/wishlist-alerts`, the `price_alerts` job) are in "Wishlist alerts (F4-g-2)" below; "missing
cards to a wishlist" is `POST /decks/<id>/missing-to-wishlist` in "Deck vs collection (F5-f)"
above.

`Wishlist` = `{id, name, is_default (bool), position (1..n, the user's order), line_count,
created_at, updated_at}` (UTC `YYYY-MM-DDTHH:MM:SSZ`), keys in this order. Names are trimmed,
1-80 characters, unique per user ignoring case.

- `GET /wishlists` (`api_v1.list_wishlists`) -> `{items: [Wishlist]}` in the user's order. The
  **first call of a user without lists creates the default list** `Wishlist` (position 1,
  `is_default: true`); later calls create nothing (a concurrent first call hits the unique
  indexes, rolls back and reads the other one's list). 2 SQL statements (lists, line counts).
- `POST /wishlists` (`api_v1.create_wishlist`) `{name}` -> 201 `Wishlist`, last in the order.
  A user's **first** list (no `GET` before) is the default. A name the user already has
  (ignoring case) -> 409 `already_exists`; the 21st list -> 409 `wishlist_limit` with
  `params {scope: "lists", max: 20}`; a blank or longer name -> 400 `validation_error` on
  `name`.
- `PATCH /wishlists/<id>` (`api_v1.update_wishlist`) any of `{name, is_default}` -> `Wishlist`.
  `is_default: true` stars the list and unstars the previous default in the same transaction
  (one default per user). `is_default: false` on the default list -> 400 `validation_error` on
  `is_default` (there is always a default: star another list instead); on another list it
  changes nothing. `null` for either key -> 400; a taken name -> 409 `already_exists`.
- `DELETE /wishlists/<id>` (`api_v1.delete_wishlist`) -> `{deleted: Wishlist, lines:
  [WishlistLine]}` (as they were, so the UI can rebuild the list for an Undo). Deletes the list
  and its lines; the order closes up. **The default list cannot be deleted** -> 409
  `wishlist_default` until another list is starred (so the only list cannot be deleted either).
  Price alerts already raised are kept (A5).
- `PUT /wishlists/order` (`api_v1.reorder_wishlists`) `{ids}` -> `{items: [Wishlist]}`: every
  list id of the user, each once. Missing, repeated, foreign or unknown ids, or `[]` -> 400
  `validation_error` on `ids`; nothing changes. Positions are renumbered in two steps like
  locations (the per-user unique position is checked row by row).

**Lines.** A line's target is a card name plus either a printing (`set_id` + `card_id`) or
none (by name: any printing), plus a foil wish `any` | `N` (non-foil) | `S` (foil).

`WishlistLine` (contract, additive changes only) = `{id, list_id, name, set_id|null,
card_id|null, card: CardMini|null, foil, qty (1..99), max_price|null (EUR, 2 decimals),
note|null, created_at, updated_at, market|null, reached|null, owned}`, keys in this order:

- `card`: the `CardMini` of the printing, or of the **base printing** of the name for a by-name
  line (`catalog.base_printing_keys`); `null` when the card left the catalog. Its `market` is
  the non-foil price and `owned_total` the copies of that printing, as everywhere.
- `market` = `{value, source, as_of, set_id, card_id, foil (bool)}`: the price
  (`price_summaries`, the collection's resolution) of the line's printing for its foil wish
  (`N` the non-foil price, `S` the foil price, `any` the cheaper of the two). A **by-name line
  takes the cheapest priced printing** of the name for that foil wish (ties: the first printing
  in catalog order); `set_id`, `card_id` and `foil` say which printing and finish gave it.
  `null` when nothing is priced.
- `reached`: `null` without `max_price`; else `true` when `market.value <= max_price` and
  `false` otherwise (also when there is no market price).
- `owned` = `{this_version: {total, foil}, other_versions: {total, alt_art, foil}}`, copies in
  the caller's collection (never another user's):
  - `this_version`: copies of the line's printing (both finishes; `foil` = the foil ones). A
    by-name line counts **every printing** of the name (A6) and its `other_versions` are all 0.
  - `other_versions.total`: copies of the other printings of the same name (`name_key`).
  - `other_versions.alt_art`: of those, the copies of printings that are **not the base
    printing** of the name. The catalog has no art flag, so alternate arts and later reprints
    both count; the base printing (lowest set and number, digit-only ids first) does not.
  - `other_versions.foil`: the foil copies of the other printings. Only common and uncommon
    cards have a foil version (`catalog.is_foilable`), so for rarer cards it is always 0
    (design decision 4).

Routes:

- `GET /wishlists/<id>/lines[?q=]` (`api_v1.list_wishlist_lines`) -> `{data: {items:
  [WishlistLine]}, meta: {total, line_count, max_lines: 100, market_total, unpriced}}` in the
  order the lines were added (by id), no paging (at most 100). `q` keeps the lines whose name
  contains it (ignoring case and repeated spaces). `total` = lines returned, `line_count` = lines
  in the list, `market_total` = sum of `market.value x qty` of the returned priced lines (EUR),
  `unpriced` = returned lines without a market price. **7 SQL statements whatever the number of
  lines** (list, lines, cards, sets, price mapping, prices, the caller's copies grouped by
  printing and foil); a write answer (POST/PATCH/DELETE line) costs the same read model.
- `POST /wishlists/<id>/lines` (`api_v1.create_wishlist_line`) `{set_id?, card_id?, name?,
  foil = "any", qty = 1 (1..99), max_price? (>= 0, rounded half up to cents; null = none),
  note? (<= 200, trimmed, empty = none)}` -> `{line: WishlistLine, merged}`: **201** when a line
  is created, **200** when it merged. The target is the printing when `set_id` and `card_id` are
  sent (both or neither, else 400; `name` is then ignored), else `name`, matched to the catalog
  by `name_key` (stored with the catalog's spelling). Unknown printing -> 400 `validation_error`
  on `card_id`; unknown name -> 400 on `name`; neither -> 400. `foil: "S"` on a card without a
  foil version (for a by-name line: no printing of the name has one) -> 400 `foil_not_allowed`.
  **Merge (A2):** the same name + printing + foil in the list adds the quantities (capped at
  99), and a sent non-null `max_price` or `note` replaces the line's; a foil copy, another
  printing (alternate art) and a by-name target are different lines. The 101st line -> 409
  `wishlist_limit` `params {scope: "lines", max: 100}`; a merge never counts as a new line.
  Extra keys are ignored, so a deleted line posted back as it is restores it (Undo).
- `PATCH /wishlists/<id>/lines/<line_id>` (`api_v1.update_wishlist_line`) any of `{qty, foil,
  max_price, note}` -> `WishlistLine`. `max_price: null` / `note: null` clear them; `qty: null`
  or `foil: null` -> 400. A foil change to `S` on a card without foil -> 400 `foil_not_allowed`;
  a foil change that gives the target of another line of the list -> **409 `already_exists`**
  (no silent merge: the user edits or deletes the other line).
- `DELETE /wishlists/<id>/lines/<line_id>` (`api_v1.delete_wishlist_line`) -> `{deleted:
  WishlistLine}` (posting it back restores it with a new id).
- `POST /wishlists/<id>/lines/move` (`api_v1.move_wishlist_lines`) `{line_ids (1-100), to_list_id,
  mode: "move"|"copy"}` -> `{moved, merged, skipped}`, atomic. Every line id must be a line of
  the list of the URL (else 404) and `to_list_id` another list of the caller (another user's:
  404; the same list: 400 on `to_list_id`). A line whose target the other list already has is
  **merged** (quantities add, capped at 99; the target line keeps its max price and note and
  takes the moved line's only where it has none): `merged` counts them, `skipped` the ones whose
  target was already at 99 (nothing added). `moved` counts the lines created in the other list.
  With `move` the source lines go away in every case; with `copy` they stay. When the new lines
  do not fit (100 per list) -> 409 `wishlist_limit` `params {scope: "lines", max: 100}` and
  nothing changes.

New error codes: `wishlist_limit` (409, `params.scope` `lists`|`lines`, `params.max`) and
`wishlist_default` (409).

### Wishlist alerts (F4-g-2)

`app/api/v1/wishlist_alerts.py`, all `U`, logic in `app/services/wishlist_alerts.py`, table
`rbwishlistalerts` (migration `0026_wishlists`; design `docs/requirements/F3/F3-f-wishlists-design.md`
D2, A3, A5 and "As built (F4-g-2)"). Everything is scoped to the signed-in user: another user's
alert id (or an unknown one) -> the 404 envelope.

**How alerts are raised** (job `price_alerts`, queued by `daily_prices` after `value_snapshot` and
`products_refresh`; `flask jobs enqueue price_alerts` by hand, no params). For the price date of the
latest Cardmarket load (the newest `rbcm_price` date, the app's `price_as_of`, not the wall-clock
day), every wishlist line **with** a `max_price` is priced exactly as `WishlistLine.market` (the
line's printing for its foil wish; a by-name line takes the cheapest priced printing of the name).
The lines of one user are grouped by the alert target `(name_key, set_id, card_id)`: a printing
target and the by-name target of the same name alert separately; the finishes of one printing share
one alert; lines of the same target in several lists share one alert. A group raises **one alert
for that user, target and price date when any of its priced lines is at or below its max price**;
the alert stores the **lowest max price among the lines that were met** (`max_price`) and that
line's market (`price`; ties: the lower price). Lines without a max price are never read; lines
without a market price take no part. Re-running the job for the same price date creates nothing
(the rows already there are skipped and the INSERT ignores conflicts on the unique index); the next
load raises the alert again while the price stays at or below the max (no arming state). Alerts are
not linked to a list: deleting a list keeps them (A5). The job result is `{price_date,
lines_checked, cards_checked, alerts_created, skipped_no_price}` (lines with a max price, user +
target groups, alerts inserted, groups without a priced line); no price load at all -> the job ends
`error` with `price_alerts: no Cardmarket prices loaded`; any param -> `price_alerts takes no params`.
7 SQL statements whatever the number of lines (price date, lines, cards, price mapping, prices, the
day's alerts, one INSERT).

`WishlistAlert` (contract, additive changes only) = `{id, name, card: CardMini|null, set_id|null,
card_id|null, price, max_price, price_date (YYYY-MM-DD), created_at, read_at|null}` (UTC
`YYYY-MM-DDTHH:MM:SSZ`), keys in this order. `card` is the printing, or for a by-name alert (`set_id`
and `card_id` null) the base printing of the name, as `WishlistLine.card` (its `market` is today's
non-foil price and `owned_total` the caller's copies of that printing); `null` when the printing
left the catalog. `price` is the market price reached and `max_price` the threshold that was met.

- `GET /wishlist-alerts[?unread=true&page=1&per_page=25]` (`api_v1.list_wishlist_alerts`) ->
  `{data: {items: [WishlistAlert]}, meta: {page, per_page, total, pages, unread_count}}`, newest first
  (raised time, then id). `unread=true|false` (default false) keeps the unread ones; `page` >= 1;
  `per_page` 25 | 50 | 100 (default 25); anything else -> 400 `validation_error` on that field. `total`
  and `pages` count what matches the filter (`pages` 0 when nothing does); `unread_count` is every
  unread alert of the caller, whatever the filter. A page after the last is `items: []`. **2 SQL
  statements when the page is empty** (counts, page), **7 with alerts on it** (+ cards, sets, price
  mapping, prices, the caller's copies), whatever the page size. The SPA's unread badge reads
  `?unread=true&per_page=25` for its `meta.unread_count` (no separate count endpoint; `GET /wishlists`
  is unchanged).
- `GET /wishlist-alerts/<id>/lists` (`api_v1.wishlist_alert_lists`) -> `{items: [{id, name,
  is_default, qty, max_price|null}]}`: the caller's wishlists that hold the card **now**, in the
  user's list order. A by-name alert matches every line of the name; a printing alert matches the
  lines of that printing and the by-name lines of the name. `qty` adds the matching lines of the list
  (every finish), `max_price` is their lowest max price (null when none has one). A deleted list is
  simply not there. 2 SQL statements.
- `POST /wishlist-alerts/read` (`api_v1.read_wishlist_alerts`) `{ids?: [int >= 1] (at most 500)}` ->
  `{marked}`. `ids` absent, `null` or `[]` marks **every** unread alert of the caller; otherwise the
  unread ones among `ids`. Alerts already read keep their `read_at`; unknown ids and other users' ids
  are **ignored** (never a 404, never touched), so `marked` counts only what changed. A bad body
  (`ids` not a list of positive integers, more than 500) -> 400 `validation_error`, nothing changes.

### GET /cards/<set_id>/<card_id>/prices

`app/api/v1/cards.py` (`api_v1.get_card_prices`, U): daily price history.
Query `range: 30d|90d|1y|all = 90d` via `validate_query` (bad range → 400
`validation_error`, `field: "range"`, `code: invalid_value`). A missing card
answers 404; an unmapped card answers 200 with `product_id: null` and
`points: []`. Otherwise N product = canonical non-foil product; the window runs
from latest − 30/90/365 days inclusive (`all` = every row); one ascending point
per N row `{date, market (foil N), low, avg7, avg30, market_foil (same-date
foil-product row, foil S; null when not foilable or no row that day)}`.
At most 4 SQL statements.

```http
GET /riftbound/api/v1/cards/OGN/79/prices?range=30d
```

### Profile and re-authentication (F9-b)

Migration `0030_user_profile`: a private profile per user (`rbuserprofile`, model
`RbUserProfile`, logic `app/services/profile.py`), an optional e-mail (`rbusers.email` NULL =
none, unique when present, compared ignoring case) and accounts without a password
(`rbusers.password_hash` NULL, prepared for the OAuth sign-up of F9-f), plus
`rbusers.password_changed_at` (stamped at registration, on a password change through
`PATCH /me/account` and by `flask users set-password`; NULL = unknown for older accounts).

- **Registration.** `POST /auth/register` accepts `email` absent, `null` or blank (stored NULL);
  a present e-mail keeps its rules (format, at most 120, unique ignoring case -> 409
  `email_taken`). Several accounts may have no e-mail.
- **Login without a password.** A password login of an account without a password runs the same
  dummy hash check as an unknown user and answers 401 `invalid_credentials`, exactly like a wrong
  password; it counts no failure (never locks).
- **User payload.** `UserPayload` (below) gains `display_name` and `avatar_url` on
  `GET /auth/session`, `POST /auth/login`, `PATCH /me/account` and `GET /me`; `email` may be null.
- **`GET /meta/config`** gains `countries`: the 249 officially assigned ISO 3166-1 alpha-2 codes,
  sorted, upper case (`COUNTRY_CODES` in `app/schemas/profile_domain.py`). The SPA names them with
  `Intl.DisplayNames(['en'], {type: 'region'})`.

Endpoints (`app/api/v1/me.py`, all U):

| Method | Path | Endpoint | Response |
|---|---|---|---|
| GET | `/me` | `api_v1.get_me` | `{user, profile, security}`; never creates a profile row; at most 5 SQL statements |
| PATCH | `/me` | `api_v1.patch_me` | body `ProfilePatch`; 200 with the `GET /me` body |
| POST | `/me/reauth` | `api_v1.me_reauth` | body `ReauthRequest`; 200 `{reauth_until}`; 20 per hour per IP |

`GET /me`:

```json
{"user": {"id": 7, "username": "ada", "email": null, "is_admin": false,
          "display_name": "Ada", "avatar_url": null},
 "profile": {"display_name": "Ada", "bio": null, "country": "ES", "city": null,
             "avatar_url": null, "updated_at": "2030-01-01T12:00:00Z"},
 "security": {"has_password": true, "password_changed_at": null,
              "member_since": "2030-01-01T12:00:00Z",
              "mfa": {"available": true, "enabled": false, "pending": false,
                      "recovery_codes_left": 0},
              "sessions_active": 2, "api_key": null, "connections": [],
              "reauth_until": "2030-01-01T12:10:00Z"}}
```

- `profile`: every key null when the user has no profile row; `avatar_url` is the versioned
  avatar URL or null (F9-c, see "Avatar (F9-c)").
- `security`: `member_since` = `rbusers.created_at`; `sessions_active` = the caller's active
  sessions (F9-a rule); `reauth_until` = the current session's `reauth_at` + 10 minutes when that
  is still in the future, else null. `mfa` = `{available, enabled, pending,
  recovery_codes_left}` (F9-d S14, see "Two-factor authentication (F9-d)"); `api_key` =
  `{prefix, created_at, last_used_at}` or null (F9-h S6, see "Personal API key (F9-h)");
  `connections` (F9-f) keeps this value until that unit. Times use the F9-a format (UTC, `%Y-%m-%dT%H:%M:%SZ`).

`PATCH /me` (`ProfilePatch`): absent = unchanged; `null` or a blank string (after trim) = cleared.
Every rule is a 400 `validation_error` with the detail code shown, and nothing is stored
(all-or-nothing):

- `display_name`: trimmed, at most 40 characters (`too_long` `{max: 40}`), no control characters
  (`invalid_format`);
- `bio`: trimmed, at most 240 characters (`too_long` `{max: 240}`), line breaks (`\n`, `\r`)
  allowed, other control characters refused (`invalid_format`);
- `country`: one of `COUNTRY_CODES`, case-insensitive, stored upper case (`invalid_value`);
- `city`: trimmed, at most 80 characters (`too_long` `{max: 80}`), no control characters
  (`invalid_format`).

Unknown keys are ignored (`username`, `email`, `is_admin` in this body change nothing). The first
successful PATCH creates the row; every PATCH sets `updated_at`. Example:
`{"display_name": "  Ana  ", "country": "es"}` -> `display_name` "Ana", `country` "ES", `bio`
and `city` unchanged.

**Re-authentication rule** (`app/security.py`, decorator `reauth_required`): a sensitive request
passes when the **current session**'s `reauth_at` is within the last 10 minutes
(`REAUTH_WINDOW`); a sign-in sets it (F9-a), and so does `POST /me/reauth`. Otherwise:

```json
{"success": false, "error": "Forbidden", "message": "Confirm your identity to continue",
 "code": "reauth_required", "params": {"methods": ["password"]}}
```

with status 403 and nothing of the request applied. `methods` lists what the caller can use, in
this order: `password` (when the account has one), `totp` (F9-d, when 2FA is enabled), `discord`,
`google` (F9-f, linked providers); today `password` and `totp` exist, so an account without a
password and without 2FA gets `[]`. Sensitive actions (each unit applies the rule to its own route): setting a first
password on an account without one (`PATCH /me/account`, F9-b); `POST /me/2fa/setup`, `/enable`,
`/disable`, `/recovery-codes` (F9-d); `POST /me/api-key` (F9-h); `DELETE /me/connections/<provider>`
and the OAuth `link` intent (F9-f). Not sensitive: profile, avatar, e-mail change or removal,
password change with the current password, revoking sessions, revoking the API key, logout.

`POST /me/reauth` (`ReauthRequest`: exactly one of `password` (1-1024 characters) or `code`):
200 `{reauth_until}` and only the current session's `reauth_at` = now.

- `password`, account with a password: wrong -> 400 `current_password_incorrect`, nothing
  written; it never touches the login failure counter (`failed_login_count`) or the lock.
- `password`, account without one -> 400 `validation_error` (`field` `password`, `invalid_value`,
  "This account has no password").
- `code`, 2FA on (F9-d S13): checked like every TOTP code (one step either side, a step never
  accepted twice; the accepted step is stored with `reauth_at`). Wrong or replayed -> 400
  `{"error": "Bad Request", "message": "The code is not valid", "code": "mfa_invalid"}`;
  recovery codes are **not** accepted here (same 400, the code is not spent). Never counted as a
  login failure. 503 "Two-factor authentication is not available" when the stored secret cannot
  be decrypted or the server has no key.
- `code`, 2FA off (or only a pending setup) -> 400 `validation_error` (`field` `code`,
  `invalid_value`, "Two-factor authentication is not enabled").
- both or neither -> 400 `validation_error`.
- 429 `rate_limited` with `Retry-After` after 20 calls per hour per IP (shared scope `reauth`).

New error code `reauth_required` (403), `code.reauth_required` "Confirm your identity to
continue." in `frontend/src/i18n/locales/en/errors.json`.

### Avatar (F9-c)

A profile photo per user (D-F9-12: signed-in users see each other's; anonymous visitors never
do). No migration: the columns `rbupf_avatar_file` (the stem `<user id>-<version>`, NULL = no
avatar) and `rbupf_avatar_version` (bumped on every change) come from `0030_user_profile`. Logic
in `app/services/avatars.py`, the only module that knows `AVATAR_DIR`; routes in
`app/api/v1/avatars.py`. No screen yet (F9-i).

| Method | Path | Auth | Endpoint | Response |
|---|---|---|---|---|
| POST | `/me/avatar` | U | `api_v1.upload_my_avatar` | `{avatar_url}` / 400 `image_invalid` / 413 `file_too_large` |
| DELETE | `/me/avatar` | U | `api_v1.delete_my_avatar` | `{avatar_url: null}` |
| GET | `/users/<int:id>/avatar` | U | `api_v1.user_avatar` | WebP bytes |

`POST /me/avatar`: `multipart/form-data`, field `file` (its file name and content type are never
used).

- A request body over 5 MB + 64 KB (5,308,416 bytes) is refused before it is read (per-request
  `request.max_content_length`, set before the CSRF check reads the form), and a file over 5 MB
  (5,242,880 bytes) is refused; both answer 413:

  ```json
  {"success": false, "error": "Payload Too Large", "message": "The file is too large",
   "code": "file_too_large", "params": {"max_mb": 5}}
  ```
- No `file` part -> 400 `validation_error` (`field` `file`, `code` `required`).
- 20 per hour per IP (shared scope `avatar`); the 21st -> 429 `rate_limited` with `Retry-After`.
- The format is decided by Pillow only: JPEG, PNG, WebP or GIF (first frame). Any other format, a
  truncated or damaged file, an image over 25 megapixels (checked on the header before decoding;
  Pillow's decompression-bomb warning counts as a refusal too) or under 64 px on either side ->

  ```json
  {"success": false, "error": "Validation Error", "message": "The file is not a supported image",
   "code": "image_invalid"}
  ```

  Nothing is written on any refusal.
- Processing: EXIF orientation applied, RGB (RGBA when the source has alpha), centre square crop
  to the shorter side, LANCZOS resize to 256x256 and 64x64, WebP quality 85 re-encoded from the
  bare pixels: no EXIF (GPS included), XMP or ICC data of the upload survives.
- Storage: version `n` = current + 1, files `<user id>-<n>-256.webp` and `<user id>-<n>-64.webp`
  in `AVATAR_DIR` (written to a temporary name and moved into place with `os.replace`); then the
  profile row (created if missing) gets the stem, the version and `updated_at`, committed; then
  the previous version's files are deleted (a failure is logged, never an error). 200
  `{"avatar_url": "/riftbound/api/v1/users/7/avatar?v=3"}`.

`DELETE /me/avatar` -> 200 `{"avatar_url": null}`: clears the stem, bumps the version (cached
URLs change), deletes the files. Without an avatar it answers the same and changes nothing.

`avatar_url` (in `UserPayload` and `GET /me` `profile`) = `/riftbound/api/v1/users/<id>/avatar?v=<n>`
when the user has an avatar, else null.

`GET /users/<int:id>/avatar?size=256|64&v=<n>`: any signed-in user may read any user's avatar;
anonymous -> 401 `unauthenticated` (never the image). `size` absent = 256; any other value -> 400
`validation_error` (`field` `size`, `invalid_value`, message "Invalid query parameters"). Unknown
user, no avatar or a missing file -> 404 envelope. 200: `image/webp`, `X-Content-Type-Options:
nosniff`, `Cache-Control: private, max-age=31536000, immutable` when `v` equals the current
version, otherwise `private, no-cache`; never `public`, no `Expires`. The file path is built only
from the stored stem and the size.

**413 everywhere** (`app/errors.py`): any `RequestEntityTooLarge` answers with the `wants_json()`
rule: JSON gets the body above (`params.max_mb` = the request's limit in whole MB, left out when
the request has none), browsers the inline error page "413 Payload Too Large".

New error codes: `image_invalid` (400) "That file is not a supported image. Use a JPEG, PNG, WebP
or GIF of at least 64 by 64 pixels." and `file_too_large` (413) "The file is too large (maximum
{{max_mb}} MB)." (`frontend/src/i18n/locales/en/errors.json`).

### Two-factor authentication (F9-d)

Migration `0031_mfa`: `rbusermfa` (model `RbUserMfa`: the Fernet ciphertext of the TOTP secret,
`rbmfa_enabled_at` NULL = pending setup, `rbmfa_last_step` = last accepted step) and
`rbrecoverycodes` (model `RbRecoveryCode`: sha256 of each recovery code, `rbrco_used_at`). Logic
in `app/services/mfa.py`, the only module that knows `TOTP_ENCRYPTION_KEY`; routes in
`app/api/v1/mfa.py`. Optional for every user, admins included. Sign-in asks for the code since
F9-e (see "Two-factor sign-in (F9-e)"); no screen yet (F9-j).

| Method | Path | Auth | Endpoint | Body | Response |
|---|---|---|---|---|---|
| POST | `/me/2fa/setup` | U (re-auth) | `api_v1.mfa_setup` | none | `{secret, otpauth_uri, qr}`, `no-store` |
| POST | `/me/2fa/enable` | U (re-auth) | `api_v1.mfa_enable` | `MfaCode` | `{recovery_codes, revoked_sessions}`, `no-store` |
| POST | `/me/2fa/disable` | U (re-auth) | `api_v1.mfa_disable` | `MfaCode` | `{revoked_sessions}` |
| POST | `/me/2fa/recovery-codes` | U (re-auth) | `api_v1.mfa_recovery_codes` | none | `{recovery_codes, revoked_sessions}`, `no-store` |

`MfaCode` = `{"code": "<1-32 characters>"}` (absent, empty or longer -> 400 `validation_error`).

Rules shared by the four routes, checked in this order:

1. Signed in (401 `unauthenticated`).
2. `20/hour` per IP, one counter for the four (scope `mfa_manage`); the 21st -> 429
   `rate_limited` with `Retry-After`.
3. 2FA available: without a usable `TOTP_ENCRYPTION_KEY` (a development server without one), and
   when a stored secret cannot be decrypted (the key changed; logged with the user id, never the
   secret), the answer is 503 and nothing is kept:

   ```json
   {"success": false, "error": "Service Unavailable",
    "message": "Two-factor authentication is not available"}
   ```
4. The body (`MfaCode`) on enable and disable.
5. A recent re-authentication of the current session (403 `reauth_required`, see above; nothing
   applied).

A wrong code is always **400** `mfa_invalid` here (a 401 would make the SPA treat the user as
signed out) and never touches `failed_login_count`:

```json
{"success": false, "error": "Bad Request", "message": "The code is not valid",
 "code": "mfa_invalid"}
```

**Codes.** TOTP with SHA-1, 6 digits, 30-second steps (authenticator-app defaults). Spaces are
removed; anything but 6 ASCII digits is refused. A code is accepted when it equals (constant-time
comparison) the code of step `s` in `current - 1 .. current + 1` (`current = unix time // 30`)
**and** `s` is later than the last accepted step; `s` is then stored in the same transaction as
the change. Example: a code accepted at step 100 is refused at steps 100 and 101; the code of step
101 is accepted.

**Recovery codes.** 10 per generation, each 10 characters of `abcdefghjkmnpqrstuvwxyz23456789`,
shown once as `xxxxx-xxxxx`; stored only as sha256 of the normalised code (lower case, no spaces
or hyphens), so `ABCDE FGHJK` and `abcde-fghjk` are the same code. Each works once; a new
generation deletes every previous code.

`POST /me/2fa/setup` (no body): 2FA already on -> 409 `already_exists` "Two-factor authentication
is already on". Otherwise a new 160-bit secret replaces any earlier pending one (`last_step`
cleared) and the answer is the only time it is shown:

```json
{"secret": "ABCD EFGH IJKL MNOP QRST UVWX YZ23 4567",
 "otpauth_uri": "otpauth://totp/Rift%20Manager:ada?secret=ABCDEFGHIJKLMNOPQRSTUVWXYZ234567&issuer=Rift%20Manager",
 "qr": "data:image/svg+xml;charset=utf-8,..."}
```

`secret` is grouped by 4 (the text alternative of the QR); `qr` is the QR code of `otpauth_uri`
(segno, error level M) as an SVG data URI.

`POST /me/2fa/enable {code}`: no pending setup -> 404 envelope "Two-factor authentication is not
set up"; already on -> 409 `already_exists`; wrong or replayed code -> 400 `mfa_invalid`, nothing
changes. Success, in one transaction: `enabled_at = now`, the step stored, 10 new recovery codes,
the current session marked `mfa = true`, every **other** session of the user revoked ->
`{"recovery_codes": ["abcde-fghjk", ...10], "revoked_sessions": 1}`.

`POST /me/2fa/disable {code}` (a TOTP code or a recovery code): 2FA not on (none or only pending)
-> 404 envelope "Two-factor authentication is not on"; wrong, replayed or used code -> 400
`mfa_invalid`, nothing changes. Success: the `rbusermfa` row and every recovery code of the user
are deleted and every other session is revoked -> `{"revoked_sessions": 1}`.

`POST /me/2fa/recovery-codes` (no body): not on -> 404 envelope; otherwise 10 new codes replace
the old ones and every other session is revoked -> `{"recovery_codes": [...], "revoked_sessions": n}`.

`GET /me` `security.mfa` = `{available, enabled, pending, recovery_codes_left}`: `available` is
false without a usable key; `pending` = a setup without `enabled_at`; `recovery_codes_left` =
unused codes (0 when off). `POST /me/reauth` accepts a TOTP code when 2FA is on (see above), and
`reauth_required.params.methods` then includes `totp`.

`flask users reset-2fa USERNAME` (the owner's way out until the F10 admin reset, service
`mfa.reset(user)`): deletes the user's 2FA row and recovery codes and ends all their sessions ->
`Two-factor authentication removed for '<username>'; <n> session(s) ended`; without 2FA ->
`'<username>' has no two-factor authentication` (exit 0, nothing changed); unknown user -> `No
such user` (exit 1).

New error code `mfa_invalid` (400) "That code is not valid. Check your authenticator app and try
again." (`frontend/src/i18n/locales/en/errors.json`). Frontend (types and endpoints only):
`MfaSetup`, `RecoveryCodes`, `setupMfa`, `enableMfa`, `disableMfa`, `regenerateRecoveryCodes`.

### Two-factor sign-in (F9-e)

A user with 2FA on (`rbusermfa.rbmfa_enabled_at` set) signs in in two steps: the password, then
a code. Routes in `app/api/v1/auth.py`, logic in `app/services/auth.py` (`authenticate`,
`second_factor`) and `app/services/sessions.py` (`sign_in`). No migration; no screen yet (F9-j).

| Method | Path | Auth | Endpoint | Body | Response |
|---|---|---|---|---|---|
| POST | `/auth/login` | P | `api_v1.auth_login` | `LoginRequest` | `{user}`, or `{mfa_required, methods}` with 2FA on |
| POST | `/auth/mfa` | P (pending step) | `api_v1.auth_mfa` | `MfaSignIn` | `{user, recovery_code_used, recovery_codes_left}` |
| GET | `/auth/session` | P | `api_v1.auth_session` | none | adds `mfa_pending: true` during the step |

**One way in.** Every session is created by `sessions.sign_in(user, *, remember, auth_method,
mfa_passed)`, the only caller of `flask_login.login_user` in the app (a test greps `app/`). For a
user with 2FA on it raises `SecondFactorRequired` and creates nothing unless `mfa_passed` is true;
the session row stores `rbses_mfa = mfa_passed`.

**`POST /auth/login`.** Wrong password, locked and blocked answers are unchanged, and so is the
answer for an account without 2FA (`{user}` and the session). With 2FA on and the right password
(account not blocked or locked):

```json
{"success": true, "data": {"mfa_required": true, "methods": ["totp", "recovery"]}}
```

No session row, no `login_user`, no remember cookie; `failed_login_count`, `locked_until` and
`last_login_at` are **not** touched (they change only when the code is right). The Flask session
(the signed cookie) stores the pending step `mfa_pending = {uid, remember, method: "password",
started_at, attempts: 0}`, replacing any earlier one. A client that was signed in (as anybody)
is signed out first, as by a logout (its session revoked, the remember cookie expired), so the
client has no identity during the step.

**The pending step** lasts 5 minutes from `started_at` and allows 5 wrong codes. It is removed on
success, on expiry, after the 5th wrong code, on `POST /auth/logout` and when any new
`POST /auth/login` starts. It never authenticates anything: while it exists every signed-in route
answers 401 `unauthenticated`, and `GET /auth/session` answers `{"authenticated": false,
"csrf_token": "...", "mfa_pending": true}` (the key appears only while a live step exists).
`POST /auth/logout` with only a pending step removes it and answers `{}`; with neither a session
nor a step it is the usual 401.

**`POST /auth/mfa`** (CSRF token required like every unsafe route; `10/minute;50/hour` per IP,
its own counter, scope `mfa`: the 11th in a minute -> 429 `rate_limited`). Body `MfaSignIn`:
exactly one of `code` (TOTP) or `recovery_code`, each 1-64 characters; both, neither, empty or
longer -> 400 `validation_error` (nothing counted). Then, in this order:

1. No live pending step (none, expired, 5 wrong codes used), or its user is deleted, blocked or no
   longer has 2FA -> 401, step removed:

   ```json
   {"success": false, "error": "Unauthorized", "message": "The sign-in step expired",
    "code": "mfa_expired"}
   ```
2. Account locked (`locked_until > now`) -> 429 `locked` with `Retry-After` and
   `params.retry_after` (the login answer), step removed.
3. A TOTP `code` while 2FA is unavailable (no usable `TOTP_ENCRYPTION_KEY`, or the secret cannot
   be decrypted) -> 503 "Two-factor authentication is not available", nothing counted, the step
   kept; a `recovery_code` still works.
4. Wrong, replayed or malformed TOTP code, unknown or used recovery code -> `attempts + 1` and one
   login failure counted exactly like a wrong password (`failed_login_count + 1`, the same lock
   lengths). When that failure locks the account -> 429 `locked` (step removed); otherwise 401:

   ```json
   {"success": false, "error": "Unauthorized", "message": "The code is not valid",
    "code": "mfa_invalid"}
   ```

   The 5th wrong code removes the step (the next call is `mfa_expired`).
5. Right code -> `failed_login_count = 0`, `locked_until = NULL`, `last_login_at = now`, the TOTP
   step (or the recovery code as used) and the new session (`rbses_mfa = true`, `auth_method` of
   the step, a remember cookie only when the login sent `remember: true`) in one transaction; the
   step removed:

   ```json
   {"success": true, "data": {"user": {"id": 7, "username": "ada", "email": null,
     "is_admin": false, "display_name": null, "avatar_url": null},
     "recovery_code_used": false, "recovery_codes_left": 10}}
   ```

**Lockout coupling** (default settings: the 5th consecutive failure locks 15 minutes, then 30,
60 ... 24 h). A user with 0 failures gives the right password (`mfa_required`), then 4 wrong codes
(401 `mfa_invalid` each, `failed_login_count` 4) and a 5th wrong code -> 429 `locked`,
`Retry-After: 900`; the right password during the lock -> 429 `locked`. Wrong passwords and wrong
codes add up (3 wrong passwords + right password + 2 wrong codes = locked). A right code after 3
wrong ones resets the count to 0. The 401 answers of `/auth/mfa` never sign the SPA out
(`AUTH_ANSWER_PATHS` in `frontend/src/api/client.ts`).

The pending step lives in the signed cookie, so its `attempts` counter is per copy of the cookie;
the account's `failed_login_count` (in the database) is shared and is what bounds guessing: a
copied cookie still needs the code and its wrong codes lock the same account.

New error code `mfa_expired` (401) "The sign-in step expired. Sign in again." Frontend (types and
endpoints only): `LoginResult`, `SessionData.mfa_pending`, `MfaSignInBody`, `MfaSignInResult`,
`completeMfa`.

### Personal API key (F9-h)

Each user can have **one read-only API key** to read their own data from scripts or other tools
with a plain HTTP client. It never changes anything, never reaches account or admin routes and
never creates a browser session. Migration `0032_api_keys`: `rbapikeys` (model `RbApiKey`); logic
in `app/services/api_keys.py`; routes in `app/api/v1/api_key.py`. No screen yet (F9-j).

**Format.** `rb_live_` + 40 lower-case hex characters (160 random bits), for example
`rb_live_<40 hex characters>`. Only `sha256(key)` and the first 14 characters (`rb_live_` + 6 hex,
the `prefix` shown to the user) are stored; the key is shown once, in the `POST` answer, and is
never stored or logged. A lost key cannot be recovered: create a new one.

| Method | Path | Auth | Endpoint | Body | Response |
|---|---|---|---|---|---|
| GET | `/me/api-key` | U | `api_v1.get_my_api_key` | none | `{api_key: ApiKeyInfo \| null}` |
| POST | `/me/api-key` | U (re-auth) | `api_v1.create_my_api_key` | none | 201 `{key, api_key}`, `no-store` |
| DELETE | `/me/api-key` | U | `api_v1.delete_my_api_key` | none | `{api_key: null}` (idempotent) |

`ApiKeyInfo` = `{prefix, created_at, last_used_at}` (F9-a time format; `last_used_at` null until
the first use). `POST` needs a recent re-authentication of the current session (403
`reauth_required`, see "Profile and re-authentication (F9-b)") and **replaces** an existing key in
the same transaction: the old key stops working at once. `GET /me` `security.api_key` is the same
`ApiKeyInfo` or null.

```json
{"key": "rb_live_<40 hex characters>",
 "api_key": {"prefix": "rb_live_<6 hex>", "created_at": "2030-01-01T12:00:00Z",
             "last_used_at": null}}
```

**Using the key.** Send it in the `Authorization` header with the `Bearer` scheme (any case), on
`GET` (or `HEAD`) requests under `/riftbound/api/v1/`:

```bash
curl -H "Authorization: Bearer rb_live_<your key>" https://<your-host>/riftbound/api/v1/collection
```

A request under `/riftbound/api/v1/` with a `Bearer` header is authenticated **only** by the key:
its cookies are removed before the app reads them (a WSGI guard in `app/services/api_keys.py`),
so a session or remember cookie sent with it is ignored, and a bad key is never answered from a
cookie session. Outside `/riftbound/api/v1/` the header is ignored and nothing changes. Another
scheme (`Basic ...`) is not a key: the request is handled as usual.

Checks, in this order, in the first `before_request` hook (before the CSRF check, so a refused key
never reaches it):

1. The value is not `rb_live_` + 40 lower-case hex, no key has that hash, or its user is blocked
   -> **401**:
   `{"success": false, "error": "Unauthorized", "message": "The API key is not valid", "code": "api_key_invalid"}`.
   A malformed value costs no database statement; otherwise the key is found by its sha256 (one
   `SELECT`, the key joined with its user), so nothing is compared character by character.
2. **Rate limit**: 60 requests a minute per key (Flask-Limiter's storage, key = the key's row id,
   scope `api_key`; refused requests with a valid key count too); the 61st -> 429 `rate_limited`
   with `Retry-After`. Limits are per worker (memory storage, see the F9 risks). Cookie requests
   keep their own limits.
3. `last_used_at` is written when it is null or at least a minute old (one `UPDATE`).
4. The method is not `GET` or `HEAD` -> **403**:
   `{"success": false, "error": "Forbidden", "message": "API keys can only read data", "code": "api_key_read_only"}`.
5. The path is on the **deny list** -> the same 403 `api_key_read_only`. Prefix match on the path
   after `/riftbound/api/v1` (repeated `/` collapsed; the matched URL rule is checked too):
   `/auth/`, `/admin/`, `/me/account`, `/me/reauth`, `/me/sessions`, `/me/2fa`, `/me/api-key`,
   `/me/avatar`, `/me/connections`, and exactly `/me`.
6. Otherwise the request runs as the key's user: `GET /collection`, `/decks`, `/wishlists`,
   `/me/products`, `/me/prefs`, `/cards`, ... answer as for a signed-in user.

Examples: `GET /riftbound/api/v1/collection` with a valid key -> 200 with the user's collection;
`POST /riftbound/api/v1/collection` with a valid key -> 403 `api_key_read_only`;
`GET /riftbound/api/v1/admin/overview` with an admin's key -> 403 `api_key_read_only`;
`GET /riftbound/api/v1/health` with a bad key -> 401 `api_key_invalid`.

Other rules:

- **No session.** A key request never creates or changes a session: the answer carries no
  `Set-Cookie` (session, remember or CSRF; the request's Flask session is the null session, which
  is never saved), no `rbsessions` row is created and `rbses_last_seen_at` is untouched.
- **No admin.** Admin rights never apply through a key: the deny list refuses `/admin/` and
  `require_admin` refuses any key request.
- **CSRF keeps no exemption.** A key only ever authenticates `GET`/`HEAD`; every unsafe request
  with a key is refused before the CSRF check (`tests/test_authz_matrix.py::TestApiKeys` sends
  POST/PUT/PATCH/DELETE with a valid key to every rule under the API).
- **Independence.** Two-factor authentication does not apply to key requests (the key was created
  after a re-authentication); password changes and ending sessions leave the key alone;
  `flask users block` makes it invalid (401) and `flask users unblock` makes it work again. A
  deleted user's key is deleted with them (`ON DELETE CASCADE`).

New error codes `api_key_invalid` (401) "The API key is not valid." and `api_key_read_only` (403)
"API keys can only read data." Frontend (types and endpoints only): `ApiKeyInfo`, `ApiKeyCreated`,
`SecuritySummary.api_key`, `getApiKey`, `createApiKey`, `deleteApiKey`.

## Data shapes

Additive changes only: new keys may be appended, existing keys are never renamed,
retyped or removed without a new unit.

`UserPayload` (F9-b S6) = the `user` of `GET /auth/session`, `POST /auth/login`,
`POST /auth/mfa` (F9-e), `PATCH /me/account` and `GET /me`: `{id, username, email|null, is_admin, display_name|null,
avatar_url|null}`. `display_name` is the profile value; `avatar_url` is
`/riftbound/api/v1/users/<id>/avatar?v=<n>` when the user has an avatar, else null (F9-c S8).

`MetaConfig` = the `data` object of `GET /meta/config`: `{env, registration_open, captcha:
{provider, required_for: [str]}, csrf: {header}, countries: [str]}` (`countries` since F9-b).

`GameMeta` = the `data` object of `GET /meta/game`:
`{modes: [str], domains: [str], types: [str], supertypes: [str], rarities: [str],
sets: [{id, name, released_on (ISO|null), card_count}] (newest first, undated last),
price: {provider, currency, updated_on (ISO|null)}, rules: {deck: {main_size, total_with_champion,
runes, battlefields, sideboard, copies_max, workbench_max}},
conditions: [str], languages: [str]}`.

`CardSummary` = the object `app/services/catalog.py::card_summary` builds for one
card (F2-c/F2-d return it): `{set_id, card_id, key ("<set>-<id>"), number (natural
card number|null), name, domains: [str], type, supertype|null, type_raw, types: [str], tags: [str],
energy|power|might (int|null), rarity, image_src, image_thumb_src (null until F2-l),
foilable, is_base, price: {market, market_source, market_foil, market_foil_source,
trend_7d_pct, trend_30d_pct, as_of}|null, bans: {<mode>: bool} (bans in effect today,
UTC; an upcoming ban is `false`), upcoming_bans: {<mode>?: "YYYY-MM-DD"} (the bans dated
after today, mode -> `since`; `{}` when none),
owned: {total, foil}}` (`market_source` is the `rbprc_*` column the value came from).
`upcoming_bans` (additive, banned stamp 2026-12-10) comes from the one ban query every caller
already runs (`ban_map(include_upcoming=True)`; `bans` keeps only the bans in effect from it), so
it adds no SQL statement to `GET /cards`, the card detail or `GET /collection`. The collection
import preview reads only the bans in effect: its `upcoming_bans` is always `{}`. The app draws
the banned stamp over a card image from these two fields (red: in effect; orange: upcoming).
Two-type cards (owner decision 2026-12-02): `rbcar_type` may end with two base types
("Unit Gear", "Champion Unit Gear"). `type` is then the primary one, the first of
`CARD_TYPES` (`catalog.TYPE_PRECEDENCE`: Unit wins over Gear; any other pair takes the one
listed first), `supertype` the leading words (no phantom `Unit`), and the deck rules see only
`type` (one slot per copy). `types` (additive, 2026-12-02) lists every base type in the stored
order (`["Unit", "Gear"]`); a one-type card has `[type]` (`["Unit"]` for "Champion Unit",
`["Token"]` for a bare "Token"), a card without a type `[]`. `CardMini` and the deck cards
keep `type`/`supertype` only (the primary type).

`ProductSummary` (F14-b) is a contract for the product screens: additive changes only.
`ProductSummary` = `{id, name, kind|null, category|null, set_id|null, image_src
(`/riftbound/media/products/<rbpdt_image>` when the product has an image, else null; F14-d),
listed (bool), price: {value|null,
source (avg7|trend|low)|null, change_7d_pct|null, change_30d_pct|null, as_of (ISO)}|null,
owned_qty}`. `value` is the first of `rbprc_avg7`, `rbprc_trend`, `rbprc_low` of the latest row
that is not NULL and not 0 (no foil columns; `app/services/product_prices.py`); the changes use
the `CardSummary` reference-row rule (newest row on or before latest - 7/30 days) and rounding
(1 decimal) on that value; `price` is null when the product has no `rbcm_price` row. `owned_qty`
(F14-c) is the number of copies in the caller's `rbuserproducts` lines (0 when none).

`CollectionLine` and `CollectionGroup` (F3-b) are contracts for the collection screens, the
value snapshots and the sales: additive changes only.
`CollectionLine` = `{id, foil (bool), qty, condition|null, language|null,
purchase_price|null, selling (bool), sell_qty, sell_price|null, updated_at (UTC,
"YYYY-MM-DDTHH:MM:SSZ"), market|null, value|null, pl_abs|null, pl_pct|null}`: `market` is the
price of the line's own foil, `value` = market x qty, `pl_abs` = (market - purchase) x qty and
`pl_pct` = (market - purchase) / purchase x 100, both null unless there is a market price and
a purchase price above 0. In `GET /collection` (F16-b) each line also carries `locations`
(first 5, `[{location_id, code, description, qty}]`), `locations_more` and `unassigned`.
`CollectionGroup` = `{key ("<set>-<id>:N" or ":S"), card: CardSummary, foil (bool), qty,
sell_qty, value|null, lines: [CollectionLine] (by id), keep_playset, playset_short, kept}`.
`keep_playset` is true when the user marked the card name (`rbkeepplayset`);
`playset_short` is true when it is kept and the copies not for sale (`qty - sell_qty`) of
**every** printing and foil of that name, whatever the filters, are fewer than the user's
playset size (3 by default); `kept` is that number of copies (also for names not marked; F3-g). `GET /cards/<set>/<id>` `my_lines[]` also carry
`purchase_price` and `sell_qty`.

## Admin API

`app/api/admin/` (`api_admin`, `/riftbound/api/v1/admin/*`) is admin-only:
`before_request(require_admin)` answers JSON 401 to anonymous callers and JSON 403
to plain users. Bodies use the envelope above; query strings are validated with the
same body. Every write records an `rbadminaudit` row in the same transaction
(`app/services/audit.py`).

### Sets

- `GET /admin/sets` → `{[{id, name, release_date (ISO|null), card_count, declared_count}]}`,
  sets without release date first, then `release_date` descending, then `id`.
- `POST /admin/sets` `{id, name, release_date, declared_count?}` → 201 with the item.
  `id` is trimmed and upper-cased (`^[A-Z0-9]{2,10}$`); `name` 1-100 chars; `release_date`
  is required; `declared_count` 0-999 or null. A duplicate id → 409 `already_exists`
  (`params: {"field": "id"}`). Audit `set.create` with `{name, release_date}`.
- `PATCH /admin/sets/<id>` any of `{id, name, release_date, declared_count}` → 200.
  `release_date` cannot become null (400 `required`); changing `id` needs a set without
  cards, else 409 `set_in_use` (`params: {"cards": n}`); an existing new id → 409
  `already_exists`. Unknown set → 404. Audit `set.update` with `{field: [old, new]}`.
- `DELETE /admin/sets/<id>` → 200 `{"deleted": "<id>"}`; 409 `set_in_use` when cards
  exist. Audit `set.delete`.

### Cards

`AdminCard` = `{set_id, card_id, key ("<set>-<id>"), name, domain, type, tags, energy,
power, might, ability, rarity, artist, image, image_url, image_src, has_image}` (raw columns;
`image_*` from `CARD_IMAGES_DIR`; `has_image` (F13-h S2) = the file named by `image` exists
under `CARD_IMAGES_DIR`).

- `GET /admin/cards` with `set` (repeatable), `rarity` (repeatable, exact,
  case-insensitive), `type`/`domain` (substrings, case-insensitive), `image` =
  `any` (default) | `missing` (no image name **or** its file is not on disk) | `empty` (no
  image name only: the Images screen with "Include files missing on disk" off) | `present`
  (the file exists) (F13-h S2; `missing_image=true` is the older name of `image=missing`),
  `q` (substring of the name, an exact card id, or a `SET-ID` key),
  `sort` = `number` (default: set id, then natural card id) | `name`, `dir` =
  `asc` (default) | `desc`, `page` ≥ 1, `per_page` ∈ {50, 100, 200} (default 50).
  → 200 `{items: [AdminCard], meta: {page, per_page, total, pages}}`. At most 3 SQL
  statements; the file check reads each card folder once (one directory scan per folder of
  the matching cards, never one call per row).
- `POST /admin/cards` (`AdminCardInput`: `set_id` + `card_id` required, `name` required;
  numbers 0-99 or null; texts trimmed, empty → null) → 201. Unknown set → 400
  (`set_id`, `invalid_value`); duplicate key → 409 `already_exists` (`field: card_id`).
  Audit `card.create`. The row is made by `app/services/catalog_admin.py::create_cards`, which
  the missing promo cards (CM-h) reuse: the set must exist and a card is never overwritten.
- `PATCH /admin/cards/<set>/<id>` any `AdminCardInput` field except the keys
  (sending `set_id`/`card_id` → 400 `invalid_value`; `rbcar_banned` or `banned` → 400: bans
  live only in `rbcardbans`, managed with `flask bans`; the column was dropped in F11-f) →
  200. Unknown card → 404. Audit `card.update` with `{field: [old, new]}`.
  Override lock (F13-i G1, owner decision 2026-12-02): every field it changes is a Riot-synced
  field (`SYNCED_FIELDS`), so for each one the same transaction also writes a `rbcardchanges`
  row with status `rejected`, `old_value` = the admin's value, `new_value` = the replaced stored
  value (the Riot value being rejected), `decided_by` = the admin, `decided_at` = `detected_at`
  = now, and one audit row `card.override` `{set, card, field (column name, e.g.
  rbcar_type), old (replaced value), new (admin value)}` (target `card`, `SET-ID`). A value
  equal to the stored one writes nothing; a `pending` change of that field is left as it is
  (approving it later is stale). The rejected row shows in `GET /admin/riot/changes?status=rejected`
  and makes the Riot sync leave that value alone (see "Sync, jobs and change review").
  The write itself is `app/services/catalog_admin.py::edit_card`, shared with the copies apply
  below (F13-i G5).
- `GET /admin/cards/<set>/<id>/copies` (F13-i G5, owner request confirmed 2026-12-04; logic
  `app/services/card_copies.py`) → 200 `{"items": [{set_id, card_id, name, type, domain, tags,
  energy, power, might, ability, rarity, artist, image_src}]}`: the copies of a base card, promo
  copies first. The rules are those of the promo cards (CM-h, CM-k): the **promo copy** is the
  card with the same card id in the set `<set>X` (RAD/41 → RADX/41, OGS/5 → OGSX/5; zero padding
  ignored: RAD/87 → RADX/087); the **plated copy** is the PLAT card whose id is the origin set in
  lower case followed by the card id (SFD/189 → PLAT/sfd189, SFD/244 → PLAT/sfd244; the old
  `PLAT/189` format is not a copy). A card of a promo set or of PLAT (`card_sanity.is_copy`) and a
  card without copies give `[]`; an unknown card is a 404. Two SQL statements.
- `POST /admin/cards/<set>/<id>/copies/apply` (F13-i G5) body `AdminCardCopiesApply`
  (`app/schemas/validators.py`) `{"changes": [{field, old, new}], "copies": [{set_id,
  card_id}]}`: `field` is an admin field name among `name`, `domain`, `type`, `tags`, `energy`,
  `power`, `might`, `ability`, `rarity`, `artist` (never `image` / `image_url`), one change per
  field (1-10); `new` passes the `AdminCardInput` checks and is not empty (a PATCH never clears
  a field) nor equal to `old`; 1-50 copies (a copy listed twice counts once); unknown keys
  refused. Any other body → 400 `validation_error`. Unknown base card → 404. A listed card that
  is not a copy of this card (by the rules above; the base card itself included) → 400
  `validation_error` with one `details[]` item per refused card (`field` `copies.<index>`,
  `code` `invalid_value`) and **nothing is written**. Otherwise, for every copy and change whose
  current value equals `old` (the review's comparison, `change_review.matches`: numbers as
  numbers, NULL = empty text), the value becomes `new` through the PATCH's write path
  (`edit_card`: the field, one `card.update` audit row per copy `{field: [old, new]}`, and per
  value one `rejected` change row + one `card.override` audit row, F13-i G1, so the Riot sync
  never undoes it); a copy whose value is anything else is **skipped**, never overwritten.
  One transaction for the whole call. → 200 `{"applied": [{set_id, card_id, field}],
  "skipped": [{set_id, card_id, field, "reason": "changed"}]}`. Idempotent: a second identical
  call applies nothing (the copies no longer hold `old`). The base card is never touched, no
  card is created and no image changes.
- `POST /admin/cards/<set>/<id>/image` (multipart, field `file`; F13-h S4, S5, S7, S8;
  logic `app/services/image_upload.py`): the upload is decoded, never stored as sent. At most
  10 MB (10 485 760 bytes; else 400 `out_of_range` with `params.max`); PNG, JPEG or WebP by
  magic bytes and Pillow (never the name or content type; else, or a damaged file, 400
  `invalid_format`); at most 25 megapixels, read from the header before any pixel is decoded
  (400 `out_of_range` with `params.max_pixels: 25000000`); a short side of at least 200 px
  (400 `too_small` with `params.min: 200`); no `file` → 400 `required`. Every refusal is the
  `validation_error` body with one `details[]` item on the field `file`, and nothing is
  written. The image is turned upright (EXIF orientation), fitted inside **640 × 894** px
  (ratio 63:88; LANCZOS, never upscaled or cropped) and re-encoded from bare pixels as
  **WebP quality 85** (`method=6`), without any metadata. It is written to a temporary file
  in its folder and moved with `os.replace` as `<set lower>_<card id lower>.webp` in the
  folder `card_image_folder` gives (`ognx/ognx_66.webp`, `plat/plat_sfd189.webp`; created when
  missing); when that name is taken (a file exists or it is the card's current image) the
  name is `<stem>-<n>.webp`, n = 2, 3, …, so a browser never reuses the old URL. `image`
  becomes the new name (`image_url` is not written). → 200 `AdminCard` + `{width, height,
  bytes, previous}` (`image` is the new name, `bytes` the stored size, `previous` the name it
  replaced or null). Audit `card.image` with `{image, bytes_in, bytes_out, width, height}`.
  The previous file is **kept** for the Undo (S7); after the commit the card's older files of
  its own name (`<stem>.<png|jpg|jpeg|webp>`, `<stem>-<n>.webp`) other than the new one and
  `previous` are deleted when no card row names them.
- `DELETE /admin/cards/<set>/<id>` → 200 `{"deleted": "<SET>-<id>"}`; 409 `card_in_use`
  (`params: {"collection_lines": n, "decks": m}`) when a collection line or a deck of any
  user references it. `decks` counts the distinct decks v2 of any user (the **current**
  version only, every zone — legend, champion, main, runes, battlefields, sideboard **and the
  workbench**: a workbench line is still a reference that would dangle). Two SQL statements
  (the legacy `rbdecks` scan left with the table in F11-f). The image file is not deleted. Audit `card.delete`.

### Products (F14-d)

`app/api/admin/products.py`, logic in `app/services/product_list.py` (list) and
`app/services/products.py` (`apply_admin_patch`, `expansion_set`). Only non-singles
(`rbpdt_type = 'nonsingle'`); hidden ones included. `AdminProduct` = `ProductSummary` +
`{hidden, kind_locked, set_locked, rbpdt_type, updated_at (UTC "YYYY-MM-DDTHH:MM:SSZ"|null),
image, has_image}` (`owned_qty` is the calling admin's copies; `image` = the stored file name
and `has_image` = that file exists in `PRODUCT_IMAGES_DIR`, F13-h S2).

- `GET /admin/products` (`AdminProductQuery`) with `q` (case-insensitive name substring, or
  an exact product id), `kind` (repeatable, one of the `PRODUCT_KINDS`), `hidden` and
  `listed` = `any` (default) | `yes` | `no`, `no_set` (`true`: no set), `image` = `any`
  (default) | `missing` | `empty` | `present` (as `GET /admin/cards`, F13-h S2; `no_image=true`
  is the older name of `image=missing`), `sort` = `name` (default) | `updated` (`rbpdt_updated_at`, nulls last in both
  directions, ties by name), `dir` = `asc` (default) | `desc`, `page` ≥ 1, `per_page` ∈
  {50, 100, 200} (default 50); anything else → 400 `validation_error`. → 200
  `{items: [AdminProduct], meta: {page, per_page, total, pages}}`. Three SQL statements (plus
  the session user) and one directory scan of `PRODUCT_IMAGES_DIR` whatever the size of the
  catalog.
- `PATCH /admin/products/<id>` any of `{hidden (bool), kind, set_id}` (a key that is absent
  is not touched; other keys → 400). `kind` in `PRODUCT_KINDS` (`booster`, `booster_box`,
  `champion_deck`, `sealed_box_set`, `accessory`, `other`; the old `box`, `case`, `bundle`,
  `starter`, `sleeves` and the virtual `card` / `unused` are a 400) sets it and
  `kind_locked = true`; `kind: null` unlocks it and recomputes it from the category
  (`kind_for`, with the product name since CM-g; a not used category, Cardmarket Sets or
  Sealed Products, gives `other`). `set_id` = an existing set id or `null` sets it and `set_locked = true`;
  `"auto"` unlocks it and recomputes it from the expansion of the product's latest
  non-single `rbcm_products` row (null when unmapped or absent). The daily
  `products_refresh` never changes a locked kind or set. An unknown set → 400 (`set_id`,
  `invalid_value`), a bad kind or `hidden` → 400; nothing is changed. A missing id or a
  product that is not a non-single → 404. `rbpdt_updated_at` moves only on a change. →
  200 `AdminProduct`. Audit `product.update` with `{field: [old, new]}` of what changed
  (`hidden`, `kind`, `kind_locked`, `set_id`, `set_locked`); no change, no row.
- `POST /admin/products/<id>/image` (multipart, field `file`; F13-h): the card image rules
  above with a minimum short side of **120 px** and the box **640 × 640** px; stored as
  `<id>.webp` in `PRODUCT_IMAGES_DIR` (`<id>-<n>.webp` when taken; the client file name is
  never used). `rbpdt_image` becomes the new name. → 200 `AdminProduct` + `{width, height,
  bytes, previous}`. Audit `product.image` with `{image, bytes_in, bytes_out, width, height}`.
  The previous file is kept for the Undo; the product's older `<id>.<ext>` / `<id>-<n>.webp`
  files that no row names are deleted at the next upload, any other name is left. Same 404
  cases.

Product images are served publicly at `GET /riftbound/media/products/<filename>`
(`media.product_image`): a plain file name with a `png`, `jpg`, `jpeg` or `webp`
extension inside `PRODUCT_IMAGES_DIR`, cached a week, no `Set-Cookie`; anything else is a
404 (same rules as `media.card_image`).

### Images (F13-h)

`app/api/admin/images.py`, logic in `app/services/image_upload.py`. The uploads are the two
routes above; these routes serve the Admin → Images screen.

- `GET /admin/images/summary` (no parameter) → 200 `{cards: {missing, total}, products:
  {missing, total}}`: `missing` counts the items with no image name or whose file is not on
  disk (`image=missing`); products are the non-singles. Two SQL statements and one directory
  scan per card folder plus one of the products root.
- `POST /admin/images/undo` `{type: "card"|"product", set_id + card_id | product_id, image,
  previous}` (S3): when the item's image is still `image`, it becomes `previous` (null = no
  image) and the file `image` is deleted when no row names it. → 200 `AdminCard` /
  `AdminProduct`. Audit `card.image_undo` / `product.image_undo` with `{image: previous,
  replaced: image}`. The image changed meanwhile → 409 (`Conflict`, no `code`); unknown item →
  404; a missing key or a name that is not a plain file name → 400 `validation_error`.
- `POST /admin/images/finalize` `{type: "card"|"product", image, set_id?}` (S7: the SPA calls
  it when the Undo toast of an upload goes away) → 200 `{deleted: bool}`: the file is deleted
  only when it is a regular file (not a symlink) inside `CARD_IMAGES_DIR` (in the folder
  `card_image_folder(image, set_id)` gives) or `PRODUCT_IMAGES_DIR`, and no card / product row
  names it; otherwise nothing happens and `deleted` is false. A name that is not a plain file
  name → 400 `validation_error`. No audit row (no data changes).

`flask images prune-orphans [--dry-run]` lists (and without `--dry-run` deletes) the image
files of both roots that no row names; see `docs/knowledge/ops-runbook.md` → "Card images".

### Sync, jobs and change review

- `POST /admin/riot/sync` body `{sets?: [codes]}` (codes upper-cased; unknown → 400
  `validation_error`, `field: sets`, `invalid_value`, `params: {values: [...]}`) → 202
  `{"job_id": n}`; the job runs `riot_sync` with `trigger=manual`. Active sync → 409
  `job_running`. Audit `riot.sync_requested`. A scheduled run with nothing due ends
  `success` with `{"message": "nothing due", "sets": []}` and fetches nothing.
  Each set of the job `result` counts `images: {downloaded, existing, failed}` over every
  card of the set with an image URL (inserted, unchanged, applied, proposed and missing
  from the gallery): a missing file is downloaded, never overwritten. A proposed card keeps
  its stored `image`/`image_url`; only the ones it lacks come from the gallery.
  Comparison rules (owner feedback 2026-10-29, `riot_sync.gallery_value`): non-Legend,
  non-Signature names are "Name, Subtitle" (a bare gallery name equal to the start of a stored
  "Name, Subtitle" is no change); "Champion Legend" is "Legend"; with a set `rbset_ncard`, a card
  numbered above it is Showcase and at or below it a gallery "Showcase" keeps the stored
  rarity; image URLs are compared without query string and fragment. A rule that says "same"
  means no proposal and no write.
  Card ids (owner requirement 2026-11-18, `riot_scraper.card_key`): the set is the gallery
  filter's `set.value.id` (trimmed, upper case; the gallery id prefix only when it is missing
  or not letters and digits); the card id is the rest of the gallery id: `ogn-079a-298` →
  `79a`, `sfd-227-star-221` → `227s`, `sfd-t03` → `t03` (unchanged), runes `rad-r01` /
  `rad-r01a` → `r01` / `r01a`, special prints `rad-sp1-005` → `sp1` (the `005` is the
  printed total), any other shape → the rest lower case, segments joined by `-`, only letters
  and digits, leading zeros stripped (`rad-promo-007` → `promo-7`). New ids are lower case
  (like tokens, admin-created ids and the CSV import lookup); the image is
  `<set lower>_<card id>.png` in the set's folder. Runes and special prints have no number,
  so the Showcase rule never applies to them. The job `result.gallery` is
  `{cards, unparsed, unparsed_ids, set_codes}`: `unparsed` counts the gallery items skipped
  (no recognisable set, nothing left of the card id, or a second item for a card already
  read) and `unparsed_ids` names at most 10 of them (items without an id are only counted);
  Admin → Riot shows them in the job detail.
  Locks (F13-i G1, `riot_sync._locked_fields`): for a stored card, a differing field is
  **locked** when a `rejected` row of that card and field, newer than its latest `approved` row,
  has the gallery value as `new_value` (compared like the proposals: text, numbers as numbers so
  `'3'` is `3`, NULL and empty text equal). A locked field is never applied (also in the
  `pre_release` / `post_release` windows) nor proposed; the other fields of the card follow the
  normal path. Only `rejected` rows lock (`pending`, `obsolete` and `approved` never do); a newer
  `approved` row ends the older locks; a third Riot value (no rejected row has it) is applied or
  proposed as usual. Rows come from the review (`.../reject`) or from an admin edit of the
  card (`PATCH /admin/cards/<set>/<id>`). Each set of the job `result` counts `locked` (locked
  fields; a card whose only differences are locked also counts as `unchanged`) and the result
  has the total `locked` (additive keys). Riot X → Y → X: when X was rejected and Y later
  approved, X is not locked, so an active window applies it again; the monthly window keeps its
  older rule (`_propose`: the latest rejected value of a field is never proposed again) and skips
  it.
  Card checks (F13-i G2, `riot_sync._attach_warnings`, rules in `app/services/card_sanity.py`):
  after a set's inserts and applies, the sanity rules run over the set's stored cards (plus the
  printings of the same names in other sets, for `sibling_mismatch`; one SELECT). Each set of the
  `result` gains `warnings` (at most 20 `{card: "SET-ID", rule, message}`, ordered by card
  number then rule), `warnings_total` (every finding of the set) and `warnings_error` (rules that
  raised, or 1 when the cards could not be read; logged, never raised); the `result` gains the
  totals `warnings_total` and `warnings_error` (additive keys; a scheduled run with nothing due
  has neither). The checks only report: they never change a card, never fail a set or the job,
  and a set that failed (`error`) has `warnings: []`. The rules are listed under
  `GET /admin/riot/checks`.
  Reference cross-check (F13-i G4, owner decisions 2026-12-02/04, `riot_sync._reference_lookup`,
  `_held_fields`, `_propose_reference`; comparison in `app/services/card_reference_check.py`):
  the sync reads the two reference snapshots (`REFERENCE_DIR`, files only, never the sites) and
  checks a card only when **both** load, **neither is stale** (> 30 days at the run's time),
  **both carry the card** and **agree on the field** after normalising (numeric fields: None,
  `''`, `0`, `'0'` are 0; domain: set of words, order and case ignored, `Colorless` = empty;
  type: set of words; rarity: exact text, empty = None; names are never compared). Fields:
  type, domain, energy, power, might, rarity. Copies (`*X` sets, PLAT) are never checked.
  **Hold**: for a stored card, a differing gallery field (after the G1 locks, which still win and
  count `locked`) whose value contradicts the agreed reference value is dropped from the diff:
  neither applied (also in `pre_release` / `post_release`) nor proposed; counted
  `held_by_reference`. **Propose**: after the card's applies (and right after an insert: a new
  card is inserted as the gallery says), each field whose stored value differs from the agreed
  reference value gets one `pending` change with `new_value` = the reference value as the dotgg
  snapshot spells it (`old_value` = stored): a pending row of that field holding another value is
  refreshed to it (`detected_at`, `job_id`), one already holding it (normalised) is left alone,
  and nothing is written when that value is locked (a `rejected` row with it newer than the
  field's latest `approved` row: the owner said no). Reference proposals are never applied by the
  sync, in any window; approve/reject them like any change. Each set gains, and the `result`
  totals: `held_by_reference`, `reference_proposed` (rows created or set to the reference value),
  `reference_checked` (cards both snapshots carry), `reference_skipped` (cards missing from one
  or both, plus cards whose snapshots disagree on a field, which is then not checked),
  `reference_error` (a failing check: logged, the card synced as without references; a failing
  proposal is rolled back alone); the `result` gains `reference`: `ok`, `none` (a snapshot
  missing or unreadable) or `stale`. With `none` / `stale` the sync is the one of before G4 and
  every counter is 0 (additive keys; a scheduled run with nothing due has none of them).
- `GET /admin/jobs` with `kind`, `status`, `limit` (1-100, default 20), newest first →
  `items[]` of `{id, kind, status, requested_by (username|null), requested_at,
  started_at, finished_at, message}`. `GET /admin/jobs/<id>` adds `params` and `result`;
  404 when missing.
- `GET /admin/riot/changes` with `status` (`pending` default, `approved`, `rejected`,
  `obsolete`, `all`), `set`, `field`, `q` (name substring or card id), `page` ≥ 1,
  `per_page` 50, 100 or 200 (default 50; any other value → 400 `validation_error`) →
  `items[]` of `{id, set_id, card_id, card_name, image_src, field,
  old_value, new_value, status, detected_at, job_id, decided_at, decided_by
  (username|null), reference}`, newest first; `meta = {page, per_page, total, pages,
  counts: {pending, approved, rejected, obsolete}}` (global counts).
  `reference` (F13-i G4, additive, computed on read, no column): `true` when both reference
  snapshots, as the sync would use them now (both readable, neither stale), carry the card and
  agree with the row's `new_value` on a compared field (type, domain, energy, power, might,
  rarity; normalised like the sync); else `false` (also on every row while a snapshot is missing
  or stale). The approve and reject answers carry it too. `reference=true|false` filters on it
  (any other value → 400 `validation_error`; combined with the other filters; `total` / `pages`
  count the filtered rows; read in one query and paged after the flag is computed). With
  `reference=true` while a snapshot is missing or stale the list is empty. Selecting the page and
  `POST .../bulk` therefore approves a whole reference batch (bulk takes the ids it is given).
  `obsolete` (S17): a pending proposal the sync rules no longer produce, set by
  `flask riot recheck-pending` (`decided_by` null); it is final, like approved and rejected.
- `GET /admin/riot/checks` (F13-i G2, `api_admin.list_card_checks`, read only) with `rule` (one
  of the rule names below), `page` ≥ 1, `per_page` 50, 100 or 200 (default 50; any other value or
  an unknown parameter → 400 `validation_error`, "Invalid query parameters") → `items[]` of
  `{set_id, card_id, card ("SET-ID", what `GET /admin/cards?q=` finds), name, rule, message}`
  ordered by set, card id (natural) and rule; `meta = {page, per_page, total (after the rule
  filter), pages, errors (rules that raised; logged), rules (every rule name, in order),
  by_rule: {rule: count} (the whole catalog, whatever the filter)}`. Computed on read from the
  stored catalog with one SELECT (about 40 ms for the 1877 cards of 2026-12-02 on the test
  SQLite: 11 ms the SELECT, 19 ms the rules); a page beyond the last is `items: []`. Rules
  (`app/services/card_sanity.py`; copies = a set id ending in `X` and `PLAT`, checked only by the
  first two):
  - `empty_type`: no type (blank). Tokens and copies included.
  - `empty_domain`: no domain, except a Battlefield (primary type).
  - `unit_without_might`: primary type Unit (`Champion Unit`, `Unit Gear`, ...) and might NULL
    (0 is a might).
  - `spell_with_might`: primary type Spell and a might other than NULL or 0.
  - `domain_out_of_block`: a set numbers its main-deck cards in domain blocks. Among a base
    set's cards with a plain number, one colour (not Colorless, not a Legend pair), type
    Unit / Spell / Gear and a rarity other than Showcase, in number order: a card whose two
    neighbours share a domain other than its own.
  - `rarity_out_of_order`: the same cards with rarity Common..Epic, split into blocks where the
    domain changes; a card whose two neighbours are in order (lower ≤ higher) but whose rarity
    is not between theirs. A set whose blocks go down in rarity at least as often as up has no
    rarity order (a starter set: OGS) and is skipped. When two adjacent cards are both out of
    order (one wrong rarity makes its neighbour look wrong), the names decide: a block lists
    each rarity alphabetically, so only the card whose name continues the run of its
    neighbour's rarity is reported (both when the names do not tell). This drops the three
    false positives of the audit of 2026-12-02 (VEN-054, VEN-101, OGS-008) and keeps its five
    confirmed errors.
  - `champion_outside_legend_domains`: a Champion Unit whose domains are not all among those of
    a Legend of its champion in the same set (champion = the unit's name before the comma; a
    Legend whose tags include it). No such Legend: nothing reported.
  - `sibling_mismatch`: the base-set printings of one name and type family (alt arts, runes,
    tokens; not copies, not signed or special ids containing `s` or `fnd`) whose domain differs
    from the majority of the group (every one when there is no majority).
- `POST /admin/riot/changes/<id>/approve`: pending only (else 409 `change_decided`); the
  card must still hold the old value (else 409 `change_stale`, nothing written). Numbers are
  parsed back to int; an approved `image_url` re-downloads the image over the card's file
  (a failure keeps the approval and adds `warnings: ["image_download_failed"]`). Audit
  `riot.change_approve`. → 200 with the item.
- `POST /admin/riot/changes/<id>/reject`: pending only → `rejected`. Audit
  `riot.change_reject`. → 200 with the item.
- `POST /admin/riot/changes/bulk` body `{ids: [1..500], action: "approve"|"reject"}` →
  200 `{"results": [{"id", "outcome": "approved"|"rejected"|"stale"|"decided"|"not_found"}],
  "counts": {...}}`; each id in its own transaction, ascending id order.
- `GET /admin/overview` gains `riot`: `{pending_changes, active_sets: [{id, name, window,
  next_run_at}], last_sync: {job_id, status, finished_at, trigger} | null,
  placeholder_sets: [codes whose name equals their id and have no release date]}`.
- `GET /admin/overview` gains `cardmarket` (CM-e, additive): `{last_load: {date
  ("YYYY-MM-DD"), status} | null, loaded_today, job_status (status of the latest
  `daily_prices` job) | null, unmatched, unmapped_expansions}`, the same values as
  `GET /admin/cardmarket/status` (one definition: `cardmarket_log.health`). The whole overview
  is at most twelve SQL statements beyond the session user (the Cardmarket part adds five:
  newest load day, its history rows, latest job, unmatched and unmapped COUNTs).
- `GET /admin/overview` gains `card_checks` (F13-i G2, additive): `{total, by_rule: {rule:
  count}}`, every rule of `GET /admin/riot/checks` (zeros included) over the whole stored
  catalog, computed on read. The two card counters and the checks share one SELECT of the cards
  (it replaces the two card COUNTs), so the overview is eleven statements beyond the session
  user; a rule that raises is logged and left out of the counts.
- `GET /admin/overview` gains `reference` (F13-i G3, additive): `{dotgg: snap | null,
  piltover: snap | null}` with `snap = {fetched_at ("2026-12-06T04:30:05+00:00", UTC),
  count (cards in the snapshot), age_days (whole days since fetched_at), stale (older than
  30 days)}`; `null` when the file is missing or unreadable. Read from the two snapshot files
  under `REFERENCE_DIR` written by `flask cards reference refresh` (no SQL, no network: the
  statement count is unchanged). Runbook: `docs/knowledge/ops-runbook.md` → "Reference
  snapshots (F13-i G3)".

### Cardmarket load log (CM-a)

`app/api/admin/cardmarket.py`, logic in `app/services/cardmarket_log.py`. Computed on read from
`rbcm_load_history`, `rbcm_products`, `rbcm_price`, the matching tables and the `daily_prices`
jobs; no table of its own. A load day is a date of `rbcm_load_history` (the loader's UTC date).
Timestamps are naive UTC ISO strings, as in `GET /admin/jobs`.

- `GET /admin/cardmarket/loads` with `limit` (1-120, default 30; anything else or an unknown
  parameter → 400 `validation_error`) → `{items: [LoadDay]}`, newest day first. `LoadDay` =
  `{date ("YYYY-MM-DD"), files: [{type, rows, status, message, loaded_at}], status,
  products_total, new_products, new_products_sample, unmatched_singles, duration_seconds,
  job_id}`:
  - `files`: the latest history row of each file type (a re-run adds rows), in the order
    `price_guide`, `singles`, `nonsingles`.
  - `status` from those files: all `skipped` → `skipped`; a file in `error` or missing →
    `partial` when another one is `success`, else `error`; otherwise `success` (a skipped
    file only means it had not changed).
  - `products_total`: `rbcm_products` rows of the day (0 when the products were not loaded).
  - `new_products`: products of the day absent on the previous date with products (a
    product that left and came back counts again; removed products are not counted);
    `null` when the day has no products or no earlier date has any (the first load).
    `new_products_sample`: the first 20 by name, `{id_product, name, category, type,
    low_price (rbcm_price low of the day | null)}`.
  - `unmatched_singles`: only on the newest day, the current count of singles of the latest
    product date that are neither mapped (`rbcm_product_card_map`) nor ignored (same id and
    name in `rbcm_ignored`); `null` on older days.
  - `job_id` / `duration_seconds` (finished − started, rounded): the newest `daily_prices`
    job whose `result.validation.date` is the day, else the newest one that was running when
    a file of the day was loaded; `null` when none.
  Seven SQL statements (the session user included) whatever `limit`.
- `GET /admin/cardmarket/loads/<YYYY-MM-DD>` → the `LoadDay` of that day without
  `new_products_sample`, plus `new_products_list` (every new product, at most 500, same item
  shape), `truncated` (more than 500) and `job` (`{id, status, queued_at, started_at,
  finished_at, message, result}` | null; `result` is the stored job result untouched:
  `validation`, `auto_match`, `review`, `review_total`, `queued`). Here `files` lists every
  history row of the day in order (each run); `status` still uses the latest of each type.
  A day without a load, or a value that is not a real `YYYY-MM-DD` date → 404.
- `GET /admin/cardmarket/status` → `{last_load: {date, status, loaded_at (latest file)} |
  null, loaded_today (the newest day is today's UTC date), job: {id, status, queued_at,
  started_at, finished_at, message} | null (the latest `daily_prices` job), unmatched (same
  count as `unmatched_singles`), unmapped_expansions (`rbcm_expansions` without a set),
  prices_as_of ("YYYY-MM-DD" of the newest `rbcm_price` row | null)}`.
- `POST /admin/cardmarket/load` (no body) queues the `daily_prices` job (default
  allow-listed URLs, no params) → 202 `{job_id, job: {id, status, queued_at, started_at,
  finished_at, message}}`. A `daily_prices` job already queued or running → 409
  `job_running`, nothing written. Audit `cardmarket.load` (target `job`, id the job id).

### Cardmarket matching (CM-b)

`app/api/admin/cardmarket_matching.py`, logic in `app/services/cardmarket_matching.py`. Port of
the legacy Jinja admin endpoints of `price_bp` (`/riftbound/price/cardmarket-*`, `ignored/*`; removed
with the Jinja web, PR 3/3 of its retirement).
A **link** is one `rbcm_product_card_map` row: a Cardmarket product id to a card and a foil slot
(`N`, `S` or `null`; two `null`s are the same slot, `null` and `N` are not). **Products are
linked by Cardmarket id**: `rbproducts` is keyed by the Cardmarket id and `products_refresh`
creates the product of every non-single, so there is no product link to write
(`kind: "product"` → 400 `validation_error` on `kind`); creating a missing card or product from
a Cardmarket item is CM-c. **Unmatched** has one definition
(`cardmarket_log.unmatched_clauses`): a product of the latest product date that is neither
linked nor ignored (same id and name in `rbcm_ignored`); the `type=single` total equals
`unmatched` of `GET /admin/cardmarket/status`. **Clear / doubtful** is the decision of the
daily job (`daily_prices.classify_unmapped`, the read-only half of `match_clear_cases`). Writes
are audited in the same transaction (target type `cardmarket_product`, id the Cardmarket id).
Dates are `YYYY-MM-DD`. No job kind (it would need a migration of `ck_rbjobs_kind`): the
apply runs synchronously and is bounded.

- `GET /admin/cardmarket/unmatched` with `q` (name or id, substring), `type`
  (`single`|`nonsingle`; default both, like the legacy list), `category` (substring), `page`,
  `per_page` (25|50|100|200, default 50) → `{items, meta: {page, per_page, total, pages, date
  (latest product date | null)}}`, by name then id. Item `{id_product, name, type, category,
  expansion: {id, name, set_id} | null, low_price (low at the newest `rbcm_price` date, as the
  legacy list), first_seen_date, suggestions}`; `suggestions` (at most 3) `{kind: "card",
  id: "SET-ID", name, set, number, score, free_foils}` by normalised name (the matcher's index,
  legends also as `tags, name`): exact name 1.0, a close name its similarity (≥ 0.75), ×0.9 for
  a card outside the set of the product's expansion; `free_foils` are the slots still free
  (`["N","S"]`, `[null]` or `[]`). A non-single gets `{kind: "product", id, name, set,
  number: null, score: 1.0, free_foils: []}` when the product of the same id exists. Nine SQL
  statements (session user included) whatever the page size.
- `GET /admin/cardmarket/unmatched/<id_product>/candidates` with `q` (2-100 chars) →
  `{product: {id_product, name, type, category, expansion, date (newest row), link: {set_id,
  card_id, foil, match_type} | null}, cards: [{set_id, card_id, name, rarity, type, image_src,
  links: [{id_product, foil}]}], products: [{id, name, set_id, kind, category}]}`. With `q`:
  cards whose name or `SET-ID` contains it (20, by name); without: the suggested cards (20).
  `products` only for a non-single (by name with `q`, else the product of the same id). Any
  Cardmarket id of any date; an unknown one → 404.
- `POST /admin/cardmarket/links` `{id_product, kind?: "card", card: {set_id, card_id}, foil:
  "N"|"S"|null}` → 201 `Link` (`match_type: "manual"`, confidence 1.0). Unknown Cardmarket id →
  404; unknown card → 400 `validation_error` on `card`; already linked → 409 `already_exists`
  `params {field: "id_product", set_id, card_id, foil}` ("Unlink it first"; the legacy map
  silently moved it: use `PUT`); the slot belongs to another product → 409 `already_exists`
  `params {field: "card", linked_id_product}`. Audit `cardmarket.link` `{set_id, card_id, foil}`.
  `Link` = `{id_product, product_name, product_type (newest row), in_latest_load, set_id,
  card_id, card_name, foil, match_type, confidence, low_price, price_date (the product's newest
  price)}`.
- `PUT /admin/cardmarket/links/<id_product>` `{card, foil}` → `{link, previous}`: unlink and
  link in one transaction (its own slot is not a conflict); no link → 404, unknown card → 400,
  slot of another product → 409 as above; any failure leaves the old link. Audit
  `cardmarket.relink` `{from, to}`.
- `DELETE /admin/cardmarket/links/<id_product>` → `{link}` (the removed `Link`, so the client
  can post it back); no link → 404. Audit `cardmarket.unlink` `{set_id, card_id, foil,
  match_type}`.
- `GET /admin/cardmarket/links` with `q` (product name, id, card name or number), `set`
  (substring), `foil` (`N`|`S`|`none`), `match_type` (`auto`|`manual`), `conflicts` (`true`:
  only the slots held by more than one product, the legacy conflict rule), `page`, `per_page`
  → `{items: [Link], meta: {page, per_page, total, pages, conflict_slots}}`; by product name
  (conflicts: by slot). Every link, also of products gone from the latest load. Five SQL
  statements whatever the page size.
- `GET /admin/cardmarket/ignored` → `{items: [{id_product, name, low_price, ignored_at}]}`,
  newest first. `POST` `{id_product, name}` → 201 `{item, created: true}`, or 200 `created:
  false` when already ignored (audit `cardmarket.ignore` only when created). `DELETE
  /ignored/<id_product>?name=` restores that name, or every name of the id → `{removed:
  [{id_product, name}]}`; none → 404. Audit `cardmarket.unignore` `{names}`.
- `POST /admin/cardmarket/auto-match/preview` (no body) → `{date, proposed (pairs the matcher
  proposes), clear, doubtful, links: [{id_product, product_name, low_price, set_id, card_id,
  card_name, foil}], review (first 200), review_total}`; writes nothing.
- `POST /admin/cardmarket/auto-match/apply` `{max_groups?: 1-200 (default 200)}` → `{date,
  linked, clear, remaining_clear, doubtful, links}`: links the first `max_groups` clear cases
  A clear case is the only unmapped product of its set in its metacard group (products of other sets do not
  compete) with one free candidate card, or several products of one set paired with as many single-slot cards
  (rare, epic, showcase, rune) when the cards differ in rank and the products differ in price: the cheaper product
  is the card of the lower rank (`223` before `223s`). Commons and uncommons (foil twins), equal prices, more
  products than cards and several candidate cards stay in the review list (CM-b fix 2026-11-22).
  **Unpriced = highest rarity (CM-m S5, owner decision 2026-11-24):** a product with no price in the latest load
  (no price row, or every price empty) sorts after every priced product of its group (`matcher.price_order`), so it
  takes the highest-rank card; a group with exactly one unpriced product and as many single-slot cards is a clear
  case (the matcher proposes the same order); two or more unpriced products in one group stay ambiguous.
  **No cross-set auto links (CM-n, 2026-11-29):** a product whose expansion is mapped to a set S is matched only
  against the cards of S (the manual Apply and the daily job alike). When S has no card of its name (a promo set
  before its promo cards exist, a new set such as PROK before its cards) the product is never linked or proposed: it
  is a `no_candidates` review item with `reason_detail: "other_set_only"`. Exception: token cards (type starting
  with `Token`) may still be linked across sets, preferring S's base / promo twin (`OGN` <-> `OGNX`), then any set.
  Companion sets (CM-n S8): `cardmarket_matcher.COMPANION_SETS = {'OGNX': ('OGSX',)}` adds extra sets for the
  products of an expansion mapped to a key set (Cardmarket's one "Origins Promos" expansion, mapped to OGNX, holds
  the Origins and the Proving Grounds promos): its products may link to OGNX first, then OGSX, never to OGN / OGS.
  A product of an unmapped expansion is still matched by name across every set. When two products compete for the
  same slot (a cross-set token, an unmapped expansion), the product of the card's own set owns the slot and the
  other one is the conflict (#162). Links already stored are never changed.
  as the daily job does (`auto`, 0.7). The doubtful ones are never linked (the legacy
  auto-match links every proposal; that stays only in the legacy page). Audit
  `cardmarket.auto_match` (target `cardmarket`, id the date) `{linked, clear, doubtful,
  max_groups}`.
- `GET /admin/cardmarket/review` with `reason` (`ignored_pair`|`no_candidates`|`conflict`|
  `ambiguous`), `page`, `per_page` → `{items, meta: {page, per_page, total, pages, date,
  reasons: {reason: count}}}`: the doubtful cases of the latest load, computed now with the
  daily job's rule (the job result keeps only 200 and goes stale after manual links). Item as
  in the job result: `{product_id, name, expansion_id, reason, candidates: [{set, id, name}]}`.
  **CM-m S1 (additive):** an `ambiguous` item whose Cardmarket card group has more unlinked
  products in its set than free slots on the cards of that set (a printing is missing from the
  catalog, e.g. the third printing of a Radiance legend) also carries `reason_detail:
  "more_printings_than_cards"` and `detail: {products, cards, set_id}` (`products` = every
  product of the group in that set, linked ones too; `cards` = the cards of that set found by
  name; e.g. `{products: 3, cards: 2, set_id: "RAD"}`). Other items are unchanged (no key added).
  The same keys appear in the preview `review` and the daily job result.
  **CM-n S1 (additive):** a `no_candidates` item of an expansion mapped to a set that has no card of
  its name, while other sets have one, carries `reason_detail: "other_set_only"` and `detail:
  {set_id, candidates: [{set, id, name}]}` (`set_id` = the mapped set, `candidates` = every card of
  that name in other sets, by set then id; the item's own `candidates` stays `[]`), e.g.
  `{product_id: 900, name: "Annie, Fiery", expansion_id: 6700, reason: "no_candidates",
  candidates: [], reason_detail: "other_set_only", detail: {set_id: "PROK", candidates: [{set:
  "OGN", id: "001", name: "Annie, Fiery"}]}}`. A rune of a set without that rune reads the same.
  **CM-o S4 (additive):** when the mapped set has companion sets (`COMPANION_SETS`, OGNX), the
  `other_set_only` detail also carries `suggested_set`: the companion (OGSX) when every
  `detail.candidates` card is in its base set (OGS = the companion id without its last `X`), else
  the mapped set (`{set_id: "OGNX", suggested_set: "OGSX", candidates: [{set: "OGS", id: "011",
  name: "Flash"}]}`). Items of a set without companions have no `suggested_set`.

Not ported: the legacy unmap by card (`rbset_id` + `rbcar_id`; unlink by Cardmarket id
instead), the legacy unified mapped + unmapped browser (split into `unmatched` and `links`),
card/product upsert (CM-c), unmapped expansions (CM-d), the price CSV (dropped).

### Cardmarket expansions (CM-d)

`app/api/admin/cardmarket_expansions.py`, logic in `app/services/cardmarket_expansions.py`.
Port of the legacy `/riftbound/price/cardmarket-unmapped-expansions` and
`/cardmarket-map-expansion` (the legacy file is unchanged). An expansion is one
`rbcm_expansions` row; `rbexp_rbset_id` is a soft FK to `rbset` (NULL = **not mapped**). The
mapping lets the matcher prefer cards of that set (CM-b suggestions) and lets
`products_refresh` give products the set of their expansion on its next run; prices never
depend on it. **Unmapped** has one definition (`cardmarket_log.unmapped_expansions_count`): the
`unmapped_expansions` of `GET /admin/cardmarket/status` and `meta.unmapped` below. Writes are
audited in the same transaction (target type `cardmarket_expansion`, id the expansion id).

- `GET /admin/cardmarket/expansions` with `unmapped` (`true`|`false`, default `false`) →
  `{items: [{id, name, products_count, singles_count, sealed_count, mapped_set_id | null,
  mapped_set_name | null}], sets: [{id, name, release_date | null}], meta: {unmapped, total,
  date}}`. Every expansion, unmapped first, then by id (`unmapped=true` keeps the unmapped
  ones). Counts are of the latest product date (`date`, `YYYY-MM-DD` or null): `sealed_count` is
  the non-singles. `mapped_set_name` is null when the mapped id is not a set of ours. `sets` are
  every set, newest release first, undated last. Seven SQL statements (session user included)
  whatever the number of expansions and sets.

  Each item also carries the context that tells an expansion apart when Cardmarket gives it no
  name (additive, CM-d samples), all of the latest product date: `sample_products: [{id_product,
  name, type ("single" | "nonsingle"), low_price | null}]`, its 3 dearest singles then its 2
  dearest sealed products by the low price of that day (unpriced last, then by product id; `[]`
  when it has no product on that date); `price_range: {min, max} | null`, the lowest and highest
  low price of its singles (null when none is priced); `first_seen: "YYYY-MM-DD" | null`, the
  earliest Cardmarket `dateAdded` of its products on that date (null when none, or not a date;
  older snapshots are not read); and the **suggested set**: of its products that have a card link
  (`rbcm_product_card_map`), `linked_count` is how many (0 when none) and `suggested_set_id`,
  `suggested_set_name`, `suggested_count` (how many point to it) and `suggested_confidence`
  (`suggested_count / linked_count`, 3 decimals) name the set of ours most of them point to (a
  tie goes to the lower set id; links to an id that is not a set of ours count in `linked_count`
  but are never suggested); all four are null when there is no such set. The `expansion` items
  of `PUT` and `DELETE` below carry the same keys.
- `PUT /admin/cardmarket/expansions/<id>` `{set_id, create_set?: {name, release_date,
  declared_count?}}` → `{expansion (as an item above), previous (set id | null),
  created_set (the `POST /admin/sets` item | null)}`. Without `create_set`, `set_id` must be a
  set of ours (400 `validation_error` on `set_id`, "unknown set"). With `create_set` the set is
  created first, exactly as `POST /admin/sets` does it: the same `AdminSetCreate` validation
  (`set_id` follows its id rule and is upper-cased; field errors are named `set_id` and
  `create_set.<field>`), the same row and the same `set.create` audit row; a set that exists →
  409 `already_exists` `params {field: "set_id"}`. Create, map and audits are one transaction:
  any failure leaves neither the set nor the mapping. Re-mapping a mapped expansion is allowed
  and returns `previous`; the same set again writes nothing. Unknown expansion → 404 (before
  any set is created). Audit `cardmarket.expansion.map` `{name, set_id, previous}`.
- `DELETE /admin/cardmarket/expansions/<id>/mapping` → `{expansion, previous}` (the set id it
  was mapped to, so the client can undo with `PUT`); the set stays. Unknown expansion → 404;
  not mapped → 404 "Cardmarket expansion <id> is not mapped.". Audit
  `cardmarket.expansion.unmap` `{name, previous}`.

- `GET /admin/cardmarket/expansions/<id>/products` (CM-f, read-only; `api_admin.expansion_products`)
  with `q` (name contains, ignoring case; at most 100 characters, trimmed), `type`
  (`all` | `single` | `sealed`, default `all`; sealed = every non-single), `kind` (CM-g: `all`
  default | `card` | one of the `PRODUCT_KINDS` `booster`, `booster_box`, `champion_deck`,
  `sealed_box_set`, `accessory`, `other` | `unused`; the kinds of before 2026-11-20 are a 400;
  combined with `type` and `q`, all must hold), `sort` (`price`
  default: dearest first, unpriced last; `name`: A to Z ignoring case; `added`: newest Cardmarket
  `dateAdded` first, undated last; ties by name ignoring case, then product id), `page` (≥ 1) and
  `per_page` (50 | 100 | 200, default 50); any other parameter or value → 400
  `validation_error` "Invalid query parameters" (an empty value counts as absent) →
  `{expansion: {id, name | null, mapped_set_id | null, mapped_set_name | null}, items:
  [{id_product, name, type ("single" | "sealed"), kind, category | null (the Cardmarket category name),
  category_id | null, date_added ("YYYY-MM-DD" | null: the day of its Cardmarket `dateAdded`,
  null when not a date), price | null, price_source ("low" | "avg7" | "trend" | null), prices:
  {low, trend, avg7, avg30, avg, low_foil, trend_foil} (each a number or null) | null, linked:
  {set_id, card_id, foil ("N" | "S" | null)} | null, catalog: {kind | null, set_id | null} |
  null}], meta: {page, per_page, total, pages, singles, sealed, kinds: [{kind, count}],
  price_range: {min, max} | null, first_seen | null, date | null}}`. Every product of the expansion on the **latest product
  date** (`meta.date`; older snapshots are never read) with that day's `rbcm_price` row only
  (`prices` is null without one; the other columns of the row are not returned). `price` is what
  the product is worth that day and what `sort=price` orders by: a single its `low` (as
  `price_range` and the samples), a sealed product the first of `avg7`, `trend`, `low` that is
  neither null nor 0 (`app/services/product_prices.py::product_price`, D-F14-4); `price_source`
  names the column. `linked` is its `rbcm_product_card_map` row (none after the production
  reset), `catalog` its `rbproducts` row. `total` and `pages` (at least 1) follow the filters; a
  page past the end is empty. `singles`, `sealed`, `price_range` and `first_seen` are of the whole
  expansion whatever the filters, the same figures as its list item (`singles_count`,
  `sealed_count`, ...). `kind` (CM-g) is `card` for a single; `unused` (taxonomy 2026-11-20) for a
  product of a Cardmarket category we do not use (Sets, i.e. `RB Set`, and Sealed Products: never
  imported into the catalog), even when an old catalog row exists; for any other product its
  `rbproducts` kind when it has a catalog row with one (an admin's locked kind wins), else the
  kind of its Cardmarket category and name by the catalog rules
  (`app/services/products.py::kind_for(category, name)`, the same rules as SQL in `kind_sql`;
  `docs/knowledge/ops-runbook.md` → "Product catalog refresh (F14-a)" lists them). `meta.kinds` counts the products of each kind of the
  whole expansion whatever the filters: a list (JSON objects lose their key order), `card` first
  then the `PRODUCT_KINDS` order then `unused`, kinds with no product left out (`[]` without products); the
  counts add up to `singles + sealed`, and the `card` count is `singles`. Unknown expansion →
  404 "Cardmarket expansion <id> not found." (the envelope of `PUT`). Writes nothing. Five SQL
  statements (session user included) whatever the number of products, the filters and the page:
  the expansion with its figures, the latest date, the kind counts with the filtered total, and
  the page.

Not ported: the legacy `rbexp_name` override and the download URLs of the legacy list.

### Missing promo cards (CM-h)

`app/api/admin/cardmarket_promo_cards.py`, logic in `app/services/promo_cards.py` (A, owner
request 2026-11-23). Riot's gallery does not publish the promo sets, so after the production
reset OGNX, SFDX, UNLX, VENX, RADX, ... have no cards and their Cardmarket products cannot be
matched (`no_candidates`, or `conflict` once the matcher falls back from the promo set to its
base set). **Owner rule:** a promo card has the same card id as its base card, in the set whose
id is the base set id followed by `X` (OGN/035 Vayne, Hunter → OGNX/035). A set whose id does
not end in `X` (PROK, ...) or whose base set does not exist is refused until the owner gives its
convention, except **PLAT** (CM-k, below). A **usable promo set** exists, ends in `X`, its base
set (the id without the `X`) exists and at least one Cardmarket expansion is mapped to it
(`rbcm_expansions.rbexp_rbset_id`).

**Plated cards (CM-k, owner decision 2026-11-24, option A).** Set `PLAT` holds the metal copies
of cards of other sets (Cardmarket expansion 6947 'Plated Legends - Metal Cards', one product per
plated card: a legend has two, its normal and its Showcase printing (CM-k2); the product name
does not say the origin set). A plated card is coded
`PLAT-<origin set>-<number>` and, since a card id is letters and digits only
(`^[A-Za-z0-9]{1,10}$`, unchanged), stored as set `PLAT` with the card id = origin set + number in
lower case: `PLAT-SFD-189` → `PLAT/sfd189`. PLAT is usable like a promo set when it exists and an
expansion is mapped to it; it has no base set (`base` and `base_name` are `null`) and its plan
differs (below). Every other set that does not end in `X` keeps its 400.

- `GET /admin/cardmarket/promo-cards` (`api_admin.promo_cards_list`) → `{date | null, sets:
  [{id, name, base, base_name, expansions: [expansion ids], products_missing, cards_to_create}]}`:
  the usable promo sets by id, `date` the latest product date (`YYYY-MM-DD`). `products_missing`
  counts the products whose promo card is still to create (`products_to_create` below),
  `cards_to_create` the cards. Nine SQL statements (session user included) whatever the number of
  sets and products. A set with **companion sets** (CM-o, below) also has `companions: [{id, name,
  base, base_name}]` and its counts include the companions' cards; the other entries have no
  `companions` key.
- `GET /admin/cardmarket/promo-cards?set=OGNX` (the id is upper-cased; any other parameter is a
  400) → `{set: {id, name, base, base_name, expansions}, date, items: [...], summary:
  {cards_to_create, products_to_create, exists, manual, products}}` (`?set=PLAT`: the plated
  cards, below). A set that is not usable →
  400 `validation_error` with the reason as `message` and `details[0].field = "set"`:
  `Set 'X' does not exist.`, `OGN is not a promo set: a promo set id is its base set id followed
  by X (OGN -> OGNX).`, `The base set SFD of SFDX does not exist.`, `No Cardmarket expansion is
  mapped to UNLX: map it in the Expansions tab first.`, `OGSX has no Cardmarket expansion of its
  own: its products are in OGNX.` (a companion set, CM-o). Writes nothing; nine SQL statements
  (session user included) whatever the number of products.

  **Companion sets (CM-o, owner request 2026-11-29).** Cardmarket has one promo expansion,
  "Origins Promos" (mapped to OGNX), with the promos of Origins (OGN → OGNX) and of Proving
  Grounds (OGS → OGSX). `cardmarket_matcher.COMPANION_SETS = {'OGNX': ('OGSX',)}` (CM-n S8) is
  the single source; a companion counts when it exists with its base set. The plan of OGNX
  (header `companions: [{id: "OGSX", name, base: "OGS", base_name}]`) picks one target set per
  card group by its base cards: only in OGN → OGNX as below; only in OGS → OGSX
  (`proposed: {set_id: "OGSX", card_id: <OGS id>}`, a copy of the OGS card, the same pairing,
  slots (the OGSX links count), price order and rank); in OGN **and** OGS → every product
  `manual` / `ambiguous_base`, `base` null, `candidates` = those base cards (by set, then id; the
  only promo-set items with a `candidates` key); no base card → the first of OGNX, OGSX with a
  promo card of the name, else `no_base_card`. An OGSX card already in the catalog is `exists` /
  `in_catalog`. `?set=OGSX` is the 400 above. Same statement counts.

  The products are the **unmatched singles of the latest load** of the set's expansions (not in
  `rbcm_product_card_map`, not an ignored pair). They are grouped by Cardmarket metacard and
  paired as the matcher pairs them (`cardmarket_matcher.auto_match`): the base cards of the
  group's normalised names (`normalize_name`, the card index with the legend composite names
  `_build_card_index`) become the promo cards `{set, base card id lower-cased}` (a promo card
  already in the catalog with that id, or of that name, is used as it is); the products sorted by
  price ascending (`_get_latest_prices`: low, low foil, avg7, avg7 foil of each product's newest
  price day) and the promo cards by `card_rank_key` of the promo card (the promo rank, e.g. a
  promo showcase ranks below a promo epic) are paired one to one over their slots
  (`_expand_slots`): a common or uncommon card has two slots, N then S, so it absorbs two
  products; a rare, epic, showcase or rune card one; a slot of an existing promo card already
  linked is not offered. Items, sorted by product name ignoring case, then price, then id:

  `{product_id, product_ids, product_name, price | null, expansion_id, products: [{id, name,
  price | null, foil: "N" | "S" | null}], base: {set_id, card_id, name, rarity, type} | null,
  proposed: {set_id, card_id} | null, status, reason}`. One item per promo card with every
  product it absorbs (`product_ids` and `products` cheapest first, each with the slot it gets;
  `product_id`, `product_name` and `price` are those of the cheapest), one item per manual
  product. `status` / `reason`: `create` / `clone` (the card is created by `POST`), `exists` /
  `in_catalog` (the promo card is in the catalog: nothing to create, Auto-match pairs it),
  `manual` (`proposed` null, link it by hand) with `no_slot` (more products than slots;
  `base` is the card group's highest base card), `no_base_card` (no card of that name in the
  base set), `no_metacard` (Cardmarket gives no metacard: the matcher skips it) or
  `invalid_base` (the copy would not pass `AdminCardCreate`). `summary` counts the create items
  (`cards_to_create`) and the products of each status.

  **The plan of PLAT** (CM-k, CM-k2) takes every unmatched single of PLAT's mapped expansions on
  the latest load (no metacard needed), groups them by normalised product name and looks for the
  name's **origin cards**: the cards of that name (`normalize_name`, the card index with the
  legend composite names, so `Kennen, Heart of the Tempest` finds OGN/200) among the **plain
  printings** (an all-digit card id, not a rune: `189a`, `244s` and `r01` are never origins) of
  every set but PLAT and the promo sets (`<base>X` whose base set exists). Each origin printing
  is a plated card `{PLAT, <origin set><origin id> lower-cased}` (`sfd189`), `create` / `clone`
  with `base` = that origin (a copy whose id would be over 10 characters, or that fails
  `AdminCardCreate`, is `manual` / `invalid_base`); a PLAT card with that id is `exists` /
  `in_catalog`.

  **Pairing (CM-k2, owner decision A, 2026-11-24).** When the origins of a name are all in **one
  set**, the name's products sorted by price ascending (an unpriced product sorts after every
  priced one: it is the highest rarity, CM-m S5; ties by product id) are paired one to one with its plated cards sorted by
  `card_rank_key` of the plated card (rarity first: common/uncommon < rare < epic < showcase,
  then set and id), each card offering its first free slot (N for a common origin, else null; a
  card whose slots are all linked already is skipped): the cheapest product gets the lowest
  rarity (SFD-189 Rare → `sfd189`), the dearer one the Showcase (SFD-244 → `sfd244`). Products
  left over (more products than printings) are `manual` / `no_slot` with `base` = the origin of
  the highest-ranked printing; printings left over get no item. Origins in **several sets** (a
  reprint, e.g. an OGS card reprinted in OGN) → `manual` / **`ambiguous_base`** for every product
  of the name, `base` null and the origins in `candidates`; no origin → `manual` /
  `no_base_card` (no card of this name in any set). In both cases the one PLAT card of the name
  whose id has the `<set><number>` form (`ogn058`, made by hand) settles it: the cheapest product
  is `exists` / `in_catalog` on it, the others `no_slot`.

  **Stray cards (CM-k2).** A PLAT card of the name whose id is not of the `<set><number>` form
  (letters, digits, then an optional variant letter: `sfd189`, `ogn066a`; the old format
  `PLAT/189`) never counts as the plated card and hides no
  proposal: every PLAT item of that name lists its id in **`stray_cards`** (`["189"]`, sorted;
  `[]` otherwise) so the admin deletes it (and its link) before creating the right card. Every
  PLAT item carries `candidates` (`[{set_id, card_id, name, rarity, type}]` sorted by set and id,
  filled for `ambiguous_base` only, `[]` otherwise) and `stray_cards`; items of the other promo
  sets have neither key. Still nine SQL statements whatever the number of products.
- `POST /admin/cardmarket/promo-cards` `{set_id, product_ids: [1..500 ids ≥ 1]}`
  (`api_admin.promo_cards_create`, `@validate_json(AdminPromoCardsBody)`, CSRF as every write) →
  `{created: [{set_id, card_id, name, base: {set_id, card_id}, product_ids}], skipped: [{set_id,
  card_id, reason: "in_catalog", product_ids}]}`, 201 when a card was created, else 200. Any
  product of an item chooses its card (the order of first appearance in `product_ids`);
  `exists` items are skipped, never overwritten. The plan is recomputed: a product that is not in
  it (`unknown`) or whose item is `manual` refuses the whole call with 400 `validation_error`,
  `details[0] = {field: "product_ids", params: {unknown, manual}}` and a message such as
  `These products get no promo card: 1004 (no card slot left: link it by hand).` or `These
  products are not unmatched products of OGNX: 2001, 9999.`; with companions (CM-o) `… 5005 (a
  base card of this name in several sets: OGN-120, OGS-019).` and `… 1010 (no card of this name in
  OGN or OGS).`; for PLAT `These products get no
  plated card: 4008 (no card of this name in any set).`, `… 4009 (several cards of this name:
  OGN-058, SFD-020).` or `… (its origin card cannot be copied).`; nothing is written. A set that is
  not usable → the 400 of `GET` on `set_id`. The cards are **copies of their base cards**: name,
  domain, type, tags, energy, power, might, ability, rarity and artist; never the image nor the
  image URL (the owner uploads the promo images later); card id = the base card id lower-cased.
  They go through `catalog_admin.create_cards`, the creation of `POST /admin/cards` (the same
  `AdminCardCreate` validation, the set must exist, a card that exists or comes twice is refused:
  409 `already_exists` would answer a race). One transaction with **one** audit row per call:
  `cardmarket.promo_cards.create`, target `set` / the promo set id, details `{set_id, base,
  created, skipped, products, cards: [created card ids, at most 200]}` plus, for a set with
  companions (CM-o), `sets: {OGNX: n, OGSX: m}` (the cards created per set, every key present;
  the OGSX cards are created in the same transaction) (`base` null for PLAT,
  whose plated cards copy their origin cards the same way: `created[].base` is the origin; with
  CM-k2 the two products of a legend create two cards, `sfd189` and `sfd244`). Thirteen SQL statements
  (session user included) whatever the number of cards (one insert for all of them). Nothing is
  linked: Auto-match (or the next daily load) links them afterwards. The normal and foil products
  of a common or uncommon promo card stay `ambiguous` there (owner decision 2026-11-23: the
  daily rule never pairs a foil twin), so they are linked by hand. A created plated card makes
  its PLAT product a clear case (the matcher pairs a product with the cards of its expansion's set
  first), while the products of the origin set keep the origin cards; with both plated cards of a
  legend created, its two PLAT products are clear cases paired by rank and price (cheaper →
  `sfd189`, dearer → `sfd244`; since CM-m S5 an unpriced one is the dearest: PLAT 922477 (1080 €)
  → `rad141`, 922511 (no price) → `rad169`, both clear).

### Missing printings (CM-m)

`app/api/admin/cardmarket_missing_printings.py`, logic in `app/services/missing_printings.py`
(A, owner feedback 2026-11-24). Cardmarket lists three printings of each Radiance legend (Rare,
Showcase and a third, dearer one) while Riot's gallery, so the catalog, has two (`RAD-141`,
`RAD-169`): two unlinked products for one free card is ambiguous by design. **Owner answer
2026-11-24:** the third printing is the **signed** card, id `<id>s` (`RAD-169s`).

- `GET /admin/cardmarket/missing-printings` (`api_admin.missing_printings_list`, no parameter;
  any parameter is a 400) → `{date | null, sets: [{set_id, set_name, groups: [Group]}], summary:
  {groups, cards_to_create, exists, manual}}`, sets by id, groups by name ignoring case. It reads
  the singles of the latest load of the expansions mapped to a set (promo sets `<base>X` and
  `PLAT` excluded: their missing cards are the promo-card plan's), grouped as the matcher groups
  them: `(set, Cardmarket card group)`; products without a card group and ignored pairs do not
  count. The group's cards are the cards of that set found by the matcher's name index (legends
  by their tags too). A group is **listed** when its unlinked products outnumber the free slots
  (`_expand_slots`; a common or uncommon has two) of those cards, the signed copy of the top
  printing left aside. `Group` = `{metacard, name (the cheapest product's), products: [{id, name,
  price | null, linked: {set_id, card_id, foil} | null}] (by price, unpriced last), cards:
  [{set_id, card_id, name, rarity}] (by card_rank_key), base: {set_id, card_id, name, rarity} |
  null (the highest-rank all-digit printing, the one copied), proposed: {set_id, card_id, rarity}
  | null, status, reason}`. `status` / `reason`: `create` / `clone` (proposed = `base` id + `s`,
  rarity `Showcase`); `exists` / `in_catalog` (the signed card is in the catalog: Auto-match links
  it); `manual` (`proposed` null) with `no_plain_printing` (no all-digit printing),
  `foil_pair` (the top printing is a common or uncommon: its products are a normal and a foil
  one), `letter_variant` (the top printing has a letter variant other than `s`, e.g. `066a`),
  `several_extra_products` (more than one product over the free slots: only one extra printing
  is proposed), `id_taken` (a card of another name holds `<id>s`) or `invalid_base` (the copy
  fails `AdminCardCreate`, e.g. an id over 10 characters). Writes nothing; nine SQL statements
  (session user included) whatever the number of groups.
- `POST /admin/cardmarket/missing-printings` `{items: [{set_id, card_id}] (1..200)}`
  (`api_admin.missing_printings_create`, `@validate_json(AdminMissingPrintingsBody)`; set id
  upper-cased, card id lower-cased and `^[A-Za-z0-9]{1,10}$`, repeats ignored; CSRF as every
  write) → `{created: [{set_id, card_id, name, rarity, copy_of: {set_id, card_id}, product_ids
  (the group's unlinked products)}], skipped: [{set_id, card_id, reason: "in_catalog"}]}`, 201
  when a card was created, else 200. The list is recomputed: a card that is not a `create` or
  `exists` proposal refuses the whole call with 400 `validation_error`, `details[0] = {field:
  "items", params: {unknown: ["SET-ID", ...]}}`, message `These cards are not proposed by the
  missing printings list: RAD-174s.`; nothing is written. The cards are **copies of `base`**
  (name, domain, type, tags, energy, power, might, ability, artist; never the image) with the
  rarity `Showcase`, created through `catalog_admin.create_cards` (409 `already_exists` would
  answer a race); an `exists` proposal is skipped, never overwritten. One transaction with **one**
  audit row: `cardmarket.missing_printings.create`, target `cardmarket` / `missing_printings`,
  details `{created, skipped, cards: ["RAD-169s", ...] (at most 200)}`. Thirteen SQL statements
  (session user included) whatever the number of cards. Nothing is linked: Auto-match does
  (CM-m S6: after `RAD-169s` exists, 917370 (45 €) → `RAD-169` and 917487 (450 €, or unpriced) →
  `RAD-169s` are clear cases; 917343 keeps `RAD-141`).

### Audit log (CM-e)

`app/api/admin/audit.py`, logic in `app/services/audit_log.py`. Read-only views of
`rbadminaudit`, the row every admin write records in its own transaction
(`app/services/audit.py::record`). `details` are passed through as stored: they are small
summaries written by the admin code (names, ids, old/new values, counts; at most 4 KB), and no
action stores a password, a hash or a token, so nothing is filtered. Timestamps are naive UTC
ISO strings.

- `GET /admin/audit` with `actor` (case-insensitive substring of the stored username, `%` and `_`
  literal; `system` matches the job and CLI rows), `action`, `target_type`, `target_id` (exact),
  `from`, `to` (`YYYY-MM-DD`, inclusive UTC days; `to` before `from` → 400 on `to`), `page` ≥ 1,
  `per_page` 50, 100 or 200 (default 50); anything else or an unknown parameter → 400
  `validation_error` "Invalid query parameters" → `{items: [AuditItem], meta: {page, per_page,
  total, pages}}`, newest first (equal times: higher id first). `AuditItem` = `{id, created_at,
  actor: {id, username} | null, action, target_type, target_id | null, detail}`: `actor` is null
  for the system (a job or the CLI); a deleted user keeps the stored username with `id` null;
  `detail` is the stored JSON (object, list or null) untouched. Two SQL statements (COUNT and the
  page) beyond the session user, whatever the page size. Dates use `idx_rbadminaudit_created`,
  a target type with an id `idx_rbadminaudit_target`; `actor` and `action` alone scan the table
  (fine at the admin volume; an index on `rbaud_action` would be the first to add if it grows).
- `GET /admin/audit/facets` (no parameters) → `{actions: [{action, count}], target_types:
  [{target_type, count}]}`, by name: the values present, for the filter selects. Two SQL
  statements (two GROUP BYs).

Actions recorded today: `set.create|update|delete`, `card.create|update|image|delete`,
`card.override` (F13-i G1), `product.update|image`, `riot.sync_requested|insert|apply|recheck|change_approve|change_reject`,
`cardmarket.load|link|relink|unlink|ignore|unignore|auto_match`,
`cardmarket.expansion.map|unmap`, `cardmarket.promo_cards.create` (CM-h),
`cardmarket.missing_printings.create` (CM-m). Target types: `set`, `card` (`SET-ID`), `product`,
`cardmarket_product` and `cardmarket_expansion` (Cardmarket ids), `cardmarket` (auto-match, the
load date; the missing printings, `missing_printings`), `job`, `card_change`.
