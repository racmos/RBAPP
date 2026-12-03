# Riftbound - Agent Instructions

## Workflow (read first)

This file is the single source of instructions for every AI agent on this repository (Claude Code, gentle-shell, Codex, Gemini, Copilot and others). `CLAUDE.md` only imports it; never put rules in an agent-specific file.

Work arrives as a unit requirement in `docs/requirements/F<n>/F<n>-<x>-<slug>.md` (format: `docs/requirements/TEMPLATE.md`), written by the planner (a Claude Project) from the phase spec `docs/requirements/F<n>/README.md`. The full cycle, roles and rules are in `docs/knowledge/workflow.md`.

- Before changing anything read `docs/knowledge/state.md` (status), `docs/knowledge/conventions.md` (rules) and the requirement's "Read first" list. `docs/knowledge/product.md` holds the owner's binding decisions.
- One phase, or a group of related requirements, = one branch from up-to-date `origin/main` = one PR, with one commit per requirement so a single unit can be reverted. A migration or any change to stored data goes in its own PR (it is deployed with a backup first). Work in a git worktree, never in the deployed checkout (it serves the dev app; see `docs/knowledge/ops-runbook.md`).
- Strict TDD: observe the failing test before the code. Finish with every lane green (`pytest`; `cd frontend && npm run lint && npm run typecheck && npx vitest run && npm run build && npm run check:dist`).
- Update `docs/knowledge/state.md` in the same PR, plus this file and `docs/*.md` when structure, commands, endpoints or conventions change.
- Push, PR creation and merge are the owner's decisions; the owner merges. Deploy to dev only when asked, following `docs/knowledge/ops-runbook.md` and the local `ops.local.md` (git-ignored, never committed).
- A requirement that contradicts the code, `openspec/specs/` or `product.md`: stop and report instead of guessing.

## Project Overview

**Rift Manager** is a web application to manage the Riftbound trading card game:
- Authentication, profiles and roles (user / admin)
- Card sets and individual cards
- Personal collection tracking (quantities, foil, playsets, selling)
- Deck building and deck viewing
- Cardmarket prices (admin tools) and price resolution
- A React single-page app at `/riftbound/app/` (the old Jinja web was retired; `/` redirects to the app until the new landing page of F8)
- A JSON API (`/riftbound/api/v1`) for the React app

## Technology Stack

| Component | Technology |
|-----------|------------|
| Language | Python 3.12 |
| Backend | Flask 3.1.0 |
| Database | PostgreSQL (schema `riftbound`); SQLite in memory for the tests |
| ORM | SQLAlchemy 2.0.36 + Flask-SQLAlchemy 3.1.1 (driver: psycopg 3.2.13) |
| Migrations | Alembic 1.20.0 through Flask-Migrate 4.1.0 |
| Auth | Flask-Login 0.6.3 |
| CSRF | Flask-WTF 1.3.0 |
| Rate limits | Flask-Limiter 4.1.1 (in-memory, per worker) |
| Captcha | altcha 2.3.0 (proof of work, vendored widget) |
| Validation | Pydantic 2.10.5 |
| Images | Pillow 13.0.0 (avatar decoding, metadata strip, WebP output; F9-c) |
| Two-factor | pyotp 2.10.0 (TOTP codes), segno 1.6.6 (QR code as SVG), cryptography 50.0.2 (Fernet encryption of the TOTP secrets; with cffi 2.1.1 and pycparser 3.12) (F9-d) |
| Testing | pytest 8.3.4, pytest-cov 6.0.0 |
| Server | Gunicorn 23.0.0 behind Nginx |
| Frontend | React 19.3.0 + TypeScript 6.0.3 + Vite 8.3.2 in `frontend/` (Node 24, exact pins in `frontend/package.json`); tests with Vitest 5.0.3 |

The exact pins live in `requirements.txt`; if you change one, update this table (a unit that touches the pins re-creates the pin check, see Testing).

## Project Structure

```
riftbound/
├── app/
│   ├── __init__.py          # App factory, extensions (db, migrate, login, csrf, limiter), blueprints
│   ├── errors.py            # Error handlers + wants_json() (JSON or HTML negotiation) + html_error_page() (minimal inline page)
│   ├── security.py          # require_admin (before_request hook of api_admin); reauth_required, REAUTH_WINDOW (10 min re-authentication of the current session, F9-b); apply_security_headers (after_request: nosniff, Referrer-Policy, Permissions-Policy; HTML also X-Frame-Options SAMEORIGIN + CSP frame-ancestors 'self'; never overwrites a view's header, F12-a); APP_CSP_POLICY (the one policy text) + apply_document_csp (per SPA_CSP: report-only on index.html, enforce on index.html and the inline error pages, F12-b)
│   ├── logging_setup.py     # F12-a: RequestLogMiddleware (outermost WSGI: request id from a sane X-Request-ID or uuid4 hex, X-Request-ID response header, one access line per request on stdout `request_id= method= path= status= duration_ms=`, never the query string, share slugs masked), configure_logging (the `app` / `config` loggers on stderr in the same UTC format with the request id, one line per event, e-mails and API keys scrubbed)
│   ├── db_schema.py         # Schema name + Alembic options shared by the app and migrations/env.py
│   ├── api/                 # JSON API
│   │   ├── error_codes.py   # ErrorCode / DetailCode: machine-readable error `code`s
│   │   ├── responses.py     # ok() / fail() envelopes
│   │   └── v1/              # Blueprint api_v1 at /riftbound/api/v1
│   │       ├── __init__.py
│   │       ├── auth.py      # session, captcha, login, logout, register; POST /auth/mfa: the two-factor sign-in step (pending step in the Flask session, F9-e)
│   │       ├── bans.py      # GET /bans (card bans per game mode)
│   │       ├── cards.py       # GET /cards (list; F2-c), GET /cards/<set>/<id> + /prices (detail; F2-d)
│   │       ├── me_products.py # GET/POST /me/products, PATCH/DELETE /me/products/<id> (F14-c)
│   │       ├── wishlists.py   # /wishlists CRUD, star, order; /wishlists/<id>/lines add (merge), edit, delete, move/copy (F3-f-2)
│   │       ├── wishlist_alerts.py # GET /wishlist-alerts (unread filter, paged), /wishlist-alerts/<id>/lists, POST /wishlist-alerts/read (F4-g-2)
│   │       ├── locations.py   # /locations CRUD, order, next-code; /collection/<id>/locations assign and move (F16-b)
│   │       ├── decks.py       # /decks CRUD, PUT content (autosave, hard limits), versions, restore, diff (F5-d); text import preview/import, export (F5-e); share link + public deck (F5-g); vs-collection, missing-to-wishlist (F5-f)
│   │       ├── products.py    # GET /products, /products/<id>, /products/<id>/prices (F14-b)
│   │       ├── collection.py  # GET /collection (F3-b) and its writes: POST, PATCH/DELETE /<id>, split, bulk, keep-playset (F3-c)
│   │       ├── avatars.py   # POST/DELETE /me/avatar, GET /users/<id>/avatar (signed-in only, versioned private cache); body limit before the CSRF check (F9-c)
│   │       ├── me.py        # GET/PATCH /me/prefs (interface preferences), PATCH /me/account (optional email, password; a password change ends the other sessions), GET/PATCH /me (private profile + security summary), POST /me/reauth (F9-b)
│   │       ├── sessions.py  # GET /me/sessions, DELETE /me/sessions/<id>, DELETE /me/sessions: signed-in devices (F9-a)
│   │       ├── mfa.py       # POST /me/2fa/setup|enable|disable|recovery-codes: TOTP two-factor lifecycle (re-auth, 20/hour per IP shared, 503 without a key) (F9-d)
│   │       ├── api_key.py   # GET/POST/DELETE /me/api-key: the personal read-only API key (POST: re-auth, shown once, no-store, replaces) (F9-h)
│   │       └── meta.py      # health, meta/config
│   ├── schemas/             # Pydantic request models
│   │   ├── admin.py         # AdminSetCreate/Patch, AdminCardCreate/Patch/Query
│   ├── cli/                 # Flask CLI groups
│   │   ├── config.py        # flask config check (F12-a): OK / WARN / FAIL per setting (names only), exit 1 on FAIL; is_config_check(argv) makes create_app return minimal_app() so it runs even when the app could not start
│   │   ├── bans.py          # flask bans list|add|remove (card bans per game mode; `add --since` a future date = upcoming ban, marked "not yet in effect" by add and list)
│   │   ├── images.py        # flask images import-legacy (copy the old card images into CARD_IMAGES_DIR), prune-orphans [--dry-run] (list or delete the card / product image files no row names; never scheduled, F13-h)
│   │   ├── jobs.py          # flask jobs enqueue|run-pending|list
│   │   ├── reset.py         # flask reset production-data (RESET-b): empties the database for production; dry run by default, --execute needs --backup and --confirm "RESET <database>"; destructive, never on real data without the rehearsal and runbook of docs/requirements/F12/RESET-production-data-reset.md
│   │   ├── riot.py          # flask riot recheck-pending [--dry-run] (marks stale pending card changes obsolete)
│   │   ├── sessions.py      # flask sessions purge [--dry-run] (deletes ended server-side sessions, F9-a)
│   │   ├── schema.py        # flask schema snapshot
│   │   └── users.py         # flask users create|promote|demote|block|unblock|set-password|list|unlock|reset-2fa
│   ├── api/
│   │   └── admin/           # api_admin blueprint: /riftbound/api/v1/admin/*, admin-only
│   │       ├── overview.py  # GET /admin/overview (catalog counters, riot, cardmarket health: CM-e; card_checks {total, by_rule}: F13-i G2, one SELECT of the cards)
│   │       ├── riot.py      # POST /admin/riot/sync, the /admin/riot/changes review; GET /admin/riot/checks (F13-i G2: card sanity findings, rule filter, paged 50/100/200)
│   │       ├── audit.py     # GET /admin/audit (filters, paged, newest first), GET /admin/audit/facets (CM-e)
│   │       ├── cardmarket.py # GET /admin/cardmarket/loads, /loads/<date>, /status, POST /load (CM-a: load log, "Load now")
│   │       ├── cardmarket_matching.py # /admin/cardmarket/unmatched (+ candidates), /links CRUD (link, relink, unlink, conflicts), /ignored, /auto-match/preview|apply, /review (CM-b)
│   │       ├── cardmarket_expansions.py # /admin/cardmarket/expansions list, PUT map (optionally creating the set like POST /admin/sets), DELETE .../mapping (CM-d); GET .../<id>/products: every product of one expansion on the latest load, read-only (CM-f)
│   │       ├── cardmarket_promo_cards.py # GET /admin/cardmarket/promo-cards (promo sets and PLAT, or `?set=` the plan of one), POST: create the missing promo cards as copies of their base cards (PLAT: of their origin cards, CM-k), one audit row (CM-h)
│   │       ├── cardmarket_missing_printings.py # GET /admin/cardmarket/missing-printings (per set, the card groups with more Cardmarket products than catalog cards and the proposed signed card `<id>s`), POST `{items}`: create them as copies of the highest printing, rarity Showcase, one audit row (CM-m)
│   │       ├── sets.py      # GET/POST /admin/sets, PATCH/DELETE /admin/sets/<id>
│   │       ├── products.py  # GET /admin/products, PATCH /admin/products/<id> (kind/set locks, hidden), POST .../image (F14-d)
│   │       ├── images.py    # GET /admin/images/summary, POST /admin/images/undo, POST /admin/images/finalize (F13-h; uploads stay on the cards / products routes)
│   │       └── cards.py     # GET/POST /admin/cards, PATCH/DELETE + image per card│   ├── jobs/                # Background job kinds; the package is the single import point (create_app)
│   │   ├── registry.py      # JobKind(name, handler, timeout_seconds), register / get / names, JobFailed
│   │   ├── riot_sync.py     # riot_sync: gallery diff, auto-apply vs approval (1800 s)
│   │   ├── products_refresh.py # products_refresh: product catalog from the non-singles of a load (Cardmarket Sets / Sealed Products skipped), queued after daily_prices (600 s, F14-a)
│   │   ├── value_snapshot.py # value_snapshot: daily collection value per user, queued after daily_prices (900 s, F4-c)
│   │   ├── price_alerts.py  # price_alerts: daily wishlist price alerts, queued last after daily_prices (900 s, F4-g-2)
│   │   ├── daily_prices.py  # daily_prices: Cardmarket load, validation, clear auto-match, review list (1800 s)
│   │   ├── sessions_purge.py # sessions_purge: deletes ended server-side sessions, daily timer (300 s, F9-a)
│   │   └── heartbeat.py     # heartbeat: diagnostic kind (60 s)
│   ├── models/              # SQLAlchemy models (Rb prefix)
│   │   ├── ban.py           # RbCardBan (rbcardbans): bans by card name and game mode
│   │   ├── card_change.py   # RbCardChange (rbcardchanges): proposed card changes (pending, approved, rejected, obsolete)
│   │   ├── user.py          # User (rbusers)
│   │   ├── set.py           # RbSet (rbset)
│   │   ├── card.py          # RbCard (rbcards)
│   │   ├── collection.py    # RbCollection (rbcollection)
│   │   ├── deck_v2.py       # RbDeckHead (rbdeckheads), RbDeckVersion (rbdeckversions): decks v2 (F5-c)
│   │   ├── market.py        # RbCardMarket (rbcardmarket)
│   │   ├── cardmarket.py    # Rbcm* models (rbcm_* tables, Cardmarket loader) and RbProducts (rbproducts)
│   │   ├── captcha.py       # RbCaptchaUsed (rbcaptcha_used)
│   │   ├── audit.py         # RbAdminAudit (rbadminaudit): audit trail of admin writes
│   │   ├── job.py           # RbJob (rbjobs): job queue and results, one active job per kind
│   │   ├── session.py       # RbSession (rbsessions): server-side sessions, one row per sign-in, token stored as sha256 (F9-a)
│   │   ├── user_product.py  # RbUserProduct (rbuserproducts): sealed products a user owns (F14-c)
│   │   ├── playset.py       # RbKeepPlayset (rbkeepplayset): card names a user keeps a playset of (F3-a)
│   │   ├── location.py      # RbLocation (rblocations), RbCollectionLocation (rbcollection_locations): storage locations and copies per location (F16-a)
│   │   ├── wishlist.py      # RbWishlist (rbwishlists), RbWishlistLine (rbwishlistlines), RbWishlistAlert (rbwishlistalerts): wishlists, wanted cards, daily price alerts (F3-f-1)
│   │   ├── import_preview.py # RbImportPreview (rbimportpreviews): parsed import rows for 30 minutes (F3-e)
│   │   ├── snapshot.py      # RbValueSnapshot (rbvaluesnaps): daily collection value per user (F4-c)
│   │   ├── profile.py       # RbUserProfile (rbuserprofile): private profile (display name, bio, country, city, avatar), 1:1 with rbusers (F9-b)
│   │   ├── mfa.py           # RbUserMfa (rbusermfa): encrypted TOTP secret, enabled_at (NULL = pending), last_step; RbRecoveryCode (rbrecoverycodes): sha256 of each recovery code, used_at (F9-d)
│   │   ├── api_key.py       # RbApiKey (rbapikeys): one read-only API key per user, sha256 + 14-character prefix, created_at, last_used_at (F9-h)
│   │   └── prefs.py         # RbUserPrefs (rbuserprefs): interface preferences, NULL = Auto; playset size (F3-a)
│   ├── routes/
│   │   ├── media.py         # media_bp: card images from CARD_IMAGES_DIR at /riftbound/media/cards/
│   │   ├── redirects.py     # legacy_redirects: `/`, `/riftbound/` and the old Jinja URLs -> 302 to the app
│   │   └── spa.py           # spa_bp: serves the React build from FRONTEND_DIST at /riftbound/app/
│   ├── services/            # Business logic, no Flask request objects
│   │   ├── avatars.py       # avatars (F9-c), the only module that knows AVATAR_DIR: avatars_root, avatar_path(stem, size), avatar_url(user_id, version), process_image (Pillow only, JPEG/PNG/WebP/GIF, 64 px..25 Mpx, EXIF orientation, square crop, 256/64 WebP without metadata), save_avatar, remove_avatar, stored_avatar
│   │   ├── account.py       # update_account: optional email and/or password of the signed-in user (PATCH /me/account); reauthenticate (POST /me/reauth, F9-b)
│   │   ├── auth.py          # authenticate (lockout; MFA_REQUIRED for a 2FA user, F9-e), second_factor (the code of the sign-in step, counted like a wrong password), register_user, unlock_user
│   │   ├── audit.py         # record() adds an audit row in the caller's transaction
│   │   ├── audit_log.py     # read-only audit log (CM-e): list_audit (filters, paging), facets; details passed through
│   │   ├── data_reset.py    # production data reset (RESET-b): TABLE_POLICY (every metadata table keep / wipe / special), guards (unclassified tables, database, RB_ENV, test name, backup via read_backup_toc / PG_RESTORE, Alembic head, active jobs), build_plan (dry-run counts), execute (one transaction: DELETEs in reverse sorted_tables order, kept users / daily_prices jobs / expansion rows with the mapping cleared, ALTER SEQUENCE RESTART on PostgreSQL, one data.reset audit row, kept tables re-checked before the commit)
│   │   ├── bans.py          # name_key, today (UTC date), in_effect (since <= today), ban_map (in effect; include_upcoming=True for all), card_bans (active only), ban_info (with active), list_bans (status all|active|upcoming), add_ban, remove_ban
│   │   ├── captcha.py       # none / altcha providers, replay store
│   │   ├── cardmarket_log.py # Cardmarket load log computed on read (CM-a): list_loads, load_day, health (status without prices_as_of; the admin overview, CM-e), status, derive_status, unmatched_clauses (the one definition of unmatched), unmatched_count, unmapped_expansions_count (the one definition of unmapped expansions)
│   │   ├── cardmarket_matching.py # matching workbench (CM-b): list_unmatched (suggestions), candidates, link/unlink/relink, list_links (conflicts), ignore list, preview/apply/review over daily_prices.classify_unmapped
│   │   ├── cardmarket_expansions.py # Cardmarket expansions (CM-d): list_expansions (counts of the latest load, mapped set), map_to, unmap; expansion_products (CM-f: one page of the products of an expansion on the latest load with that day's prices, card link and catalog product, plus the whole-expansion figures; CM-g: each product's `kind` (`card`, `unused` for a Cardmarket category we do not use, else the catalog / category kind), `meta.kinds` counts and the `kind` filter; 5 statements)
│   │   ├── promo_cards.py   # missing promo cards (CM-h): a promo set = base id + X, promo card = base card id (owner rule 2026-11-23); promo_sets, plan (unmatched singles of the mapped expansions paired with the base cards as the matcher pairs: normalize_name, _build_card_index, card_rank_key of the promo card, _expand_slots; create / exists / manual), create (copies without the image through catalog_admin.create_cards); plated cards (CM-k, owner decision 2026-11-24): set PLAT (no base set), each origin card of a PLAT product's name (same normalised name, plain all-digit printing, not a rune, any set but PLAT and the promo sets) is copied as PLAT/<origin set><number> lower case (`sfd189`); CM-k2: origins in one set = one plated card per printing, the name's products by price ascending paired with them by card_rank_key (cheaper → Rare `sfd189`, dearer → Showcase `sfd244`), extra products no_slot; origins in several sets = ambiguous_base with `candidates`, none = no_base_card; a PLAT card of the name with an old-format id (`189`) never counts and is listed in `stray_cards`; CM-o: companion promo sets (`companions_of` over `cardmarket_matcher.COMPANION_SETS`, OGNX: OGSX): a card group of the OGNX expansion whose base cards are only in OGS proposes an OGSX copy, both OGN and OGS = ambiguous_base, header `companions`, one create call fills both sets (audit `sets`), `?set=OGSX` refused naming OGNX
│   │   ├── missing_printings.py # extra printings (CM-m, owner answer 2026-11-24: the third Cardmarket printing of a legend is the signed card `<id>s`): plan (per set but the promo sets and PLAT, the `(set, card group)` groups whose unlinked products outnumber the free slots of their cards; proposal = copy of the highest all-digit printing `H` as `H.id + s`, rarity Showcase; status create / exists / manual: no_plain_printing, foil_pair, letter_variant, several_extra_products, id_taken, invalid_base), create (through catalog_admin.create_cards; ItemsRefused for a card not proposed)
│   │   ├── catalog.py       # card parsing, natural sort, foil eligibility, base printings, card_summary (F2-b), rules_card (the deck rules fields of a card); two-type cards (2026-12-02): parse_type / type_facets give the primary type (`TYPE_PRECEDENCE` = `CARD_TYPES` order, Unit before Gear), all_types (`CardSummary.types`), filter_types (the `GET /cards` type filter/facets: a two-type card under each type)
│   │   ├── card_detail.py   # card detail + price history: printings, related, user lines/decks (F2-d)
│   │   ├── card_list.py     # cards list query: filters, disjunctive facets, sort, pagination (F2-c)
│   │   ├── deck_rules.py    # pure deck rules engine (F5-a): validate (issues + completeness), can_add/can_move, hard_limit_violations, apply_legend/champion, auto_runes, deck_domains, sort_names; shared cases tests/fixtures/deck_rules_cases.json
│   │   ├── decks.py         # decks v2 of one user (F5-d): list/detail with legality per mode and value, create/update/delete, save_content (hard limits), snapshot, restore, diff; import_preview, import_deck, export_text (F5-e)
│   │   ├── deck_text.py     # common deck text format (F5-e), pure: parse_text, Resolver (id, name_key, legend `Tag, Name`), build_content (warnings), format_text
│   │   ├── deck_share.py    # share / unshare (22-char slug, unique, idempotent), public_deck (read-only, no workbench, owner only when public) (F5-g)
│   │   ├── deck_vs_collection.py # vs_collection (missing copies per card name, cost, owned value), missing_to_wishlist (over wishlists.raise_lines) (F5-f)
│   ├── catalog_admin.py # set/card lists, create/update/delete, image upload helpers (F13-b); create_cards (the card creation of POST /admin/cards and CM-h: set must exist, never overwrites)
│   │   ├── collection_import.py # CSV import: preview rows with reason codes and suggestions (similar id / name), commit add/replace of the OK rows only + result CSV with charged S/N, `charged` S rows skipped on re-upload (F3-e; owner request 2026-12-03)
│   │   ├── collection_export.py # CSV export rows and stream: RBAPP and Cardmarket formats (F3-d)
│   │   ├── collection_read.py # list_collection: groups, lines, prices, P/L, totals, facets (F3-b)
│   │   ├── collection_write.py # add (merge), edit (stale guard), delete, split, bulk, keep playset (F3-c)
│   │   ├── collection_rules.py # kept_copies, playset_size (F3-a)
│   │   ├── wishlists.py     # wishlists of a user (F3-f-2): lazy default list, 20 lists / 100 lines, star, order, line merge, move/copy; raise_lines (F5-f: lines raised to a count, never summed); WishlistLine read model (market, reached, owned indicators) in a fixed number of statements; cheapest_market (the one line price rule)
│   │   ├── wishlist_alerts.py # price alerts (F4-g-2): raise_alerts(price_date) one alert per user, target and price date (any line at or below its max; idempotent), list_alerts, alert_lists (lists holding the card now), mark_read
│   │   ├── locations.py     # locations CRUD, order, lock, suggest_next_code, assign/move/remove copies, take_copies in order, release (F16-a)
│   │   ├── daily_prices.py  # validate_load, classify_unmapped (read-only clear/doubtful decision, CM-b), add_links, match_clear_cases (daily_prices job, F4-b); CM-m S1: an ambiguous review item whose group has more products than free cards of its set carries `reason_detail: more_printings_than_cards`, `detail {products, cards, set_id}`; `_paired_by_rank` accepts one unpriced product (the highest); CM-n S1: a `no_candidates` item of a mapped set with the name only in other sets carries `reason_detail: other_set_only`, `detail {set_id, candidates}`; CM-o S4: for a set with companion sets also `suggested_set` (the companion when every candidate is in its base set, else the mapped set)
│   │   ├── jobs.py          # enqueue, claim_next, expire_stale, run_pending, list_jobs, last_success_today (job runner); after a success, one GET to HEARTBEAT_URL_<KIND> when set (http/https, 5 s, failure logged without the URL, never changes the job; F12-e)
│   │   ├── prefs.py         # get_prefs / update_prefs (interface preferences)
│   │   ├── profile.py       # user_payload (S6; avatar_url from avatars.py, F9-c), me_payload (GET /me: profile + security summary, mfa from mfa.py), update_profile (PATCH /me) (F9-b)
│   │   ├── mfa.py           # TOTP two-factor (F9-d), the only module that knows TOTP_ENCRYPTION_KEY: available, encrypt/decrypt_secret (Fernet), status (GET /me security.mfa), verify_totp (window ±1 step, replay guard last_step, constant time), recovery codes (10, sha256, single use), setup, enable, disable, regenerate_codes, reset (flask users reset-2fa, F10)
│   │   ├── api_keys.py      # personal read-only API keys (F9-h): new_key (rb_live_ + 40 hex), create (replaces in one transaction), revoke, get_info; bearer auth: BearerCookieGuard (WSGI: a bearer request under /riftbound/api/v1/ loses its cookies), request_user (the Flask-Login request loader, one SELECT), gate (first before_request, before CSRF: 401 api_key_invalid, 60/minute per key, last_used_at, 403 api_key_read_only for unsafe methods and the deny list), via_key
│   │   ├── product_list.py  # products list, detail, price history (F14-b)
│   │   ├── product_prices.py # product_price chain avg7 > trend > low, product_price_summaries (F14-b)
│   │   ├── product_images.py # images_root, product_image_path, product_image_url (PRODUCT_IMAGES_DIR, F14-d)
│   │   ├── product_images.py # images_root, product_image_path, product_image_url (PRODUCT_IMAGES_DIR, F14-d)
│   │   ├── products.py      # kind_for(category, name=None): the owner's taxonomy of 2026-11-20 (Booster -> booster, Booster Boxes / Display / a case -> booster_box, Champion Decks -> champion_deck, Box Sets -> sealed_box_set but a name with `deck` (Trial Decks) -> champion_deck (owner name rule, removable), every Accessories subcategory -> accessory, Cardmarket Sets (`RB Set`) and Sealed Products -> NOT_USED_KIND `unused` (never stored), else other), stored_kind (unused -> other, the admin unlock), kind_sql(category, name) (the same rules as SQL), refresh_products(date): rbproducts catalog (F14-a; skips the not used products, count `skipped`)
│   │   ├── user_products.py # owned products: list with total, add (merge in SQL), edit, delete, products_values (F14-c)
│   │   ├── sessions.py      # server-side sessions (F9-a): sign_in (the one login path and only caller of login_user; refuses a 2FA user without the second factor, F9-e), load_identity (the user loader), revoke/revoke_others/revoke_all, list_active, purge, ip_prefix, device_label
│   │   ├── snapshots.py     # take_snapshots(today): one rbvaluesnaps row per user with a collection (F4-c)
│   │   ├── pricing.py       # resolve_price (+_with_source), batched price_summaries (F2-b)
│   │   ├── card_images.py   # images_root, card_image_path, card_image_url, import_legacy (CARD_IMAGES_DIR); existing_files / cards_with_files: one directory scan per folder (F13-h)
│   │   ├── image_upload.py  # F13-h: the one card/product image upload pipeline: process (PNG/JPEG/WebP by magic bytes, 10 MB, 25 Mpx, min short side 200 card / 120 product, exif_transpose, fit inside 640 × 894 / 640 × 640 without upscaling, WebP q85 method 6 without metadata), store_card_image / store_product_image (`<set>_<id>.webp` / `<id>.webp`, `-<n>` when taken, temp file + os.replace), discard / discard_*_family (previous files: only inside the root, only when no row names them), orphans, summary, undo
│   │   ├── cardmarket_loader.py
│   │   ├── cardmarket_matcher.py  # auto_match, card_rank_key, price_order (CM-m S5: priced ascending, then the unpriced products = the highest rarity); _get_partition_candidates (CM-n: an expansion mapped to a set offers only that set's cards, then its `COMPANION_SETS` (OGNX: OGSX), tokens (`_is_token`) excepted; unmapped expansions search every set)
│   │   ├── riot_scraper.py    # gallery fetch + parse only; writes go through riot_sync.py
│   │   ├── card_sanity.py   # F13-i G2: pure sanity rules over any cards (no DB, no network): check_cards -> Finding(set_id, card_id, rule, message); rules empty_type, empty_domain (Battlefields apart), unit_without_might, spell_with_might (primary type via catalog.parse_type), domain_out_of_block, rarity_out_of_order (starter set without rarity order skipped; adjacent pair decided by the alphabetical rarity runs), champion_outside_legend_domains, sibling_mismatch; copies (*X, PLAT) only by the two empty rules; run_checks logs and counts a failing rule; views_from_rows (the CHECK_COLUMNS fast path)
│   │   └── riot_sync.py     # fetch_gallery, window_for, sync (per-set savepoints); _attach_warnings (F13-i G2: card_sanity findings of each set after its applies, `sets[].warnings` ≤ 20 + `warnings_total` / `warnings_error`, never raises), CHECK_COLUMNS, catalog_findings (one SELECT, the admin screens); _locked_fields (F13-i G1): a gallery value rejected since the field's latest approval (review reject, or the replaced value of an admin card edit: change_review.record_overrides + audit card.override) is never applied nor proposed, counted `locked`
│   ├── schemas/             # Pydantic
│   │   ├── deck_content.py  # DeckContentV2: shape of a v2 deck version (F5-R6), VISIBILITIES (F5-c)
│   │   ├── game_domain.py   # Game enumerations (modes, domains, types, supertypes, rarities) and DECK_RULES (F5-a), the single source for schemas and CHECKs (F2-b; see docs/api.md)
│   │   ├── prefs_domain.py  # Value domains of the interface preferences (schema + model CHECKs)
│   │   ├── profile_domain.py # Profile field limits and COUNTRY_CODES (249 ISO 3166-1 alpha-2 codes; GET /meta/config countries) (F9-b)
│   │   ├── validators.py    # Request schemas
│   │   └── validation.py    # @validate_json decorator
│   ├── utils/
│   │   └── clock.py         # utcnow() (patched in tests)
│   └── static/images/cards/ # `.gitkeep` only: default source of `flask images import-legacy` (never served)
├── migrations/              # Alembic
│   ├── env.py
│   ├── versions/            # 0001_baseline ... one file per revision
│   └── legacy_sql/          # Frozen pre-Alembic SQL (reference only)
├── frontend/                # React app (F1); see "Frontend" below
│   ├── package.json         # Exact pins, scripts (dev, build, lint, typecheck, test, check:dist)
│   ├── assets-src/          # Brand and background sources (never shipped)
│   ├── public/              # Committed icons and favicons (generated by `npm run icons`); licenses/OFL-Manrope.txt, OFL-SpaceGrotesk.txt (the font licences, copied unchanged from the fontsource packages, shipped as dist/licenses/ and checked by check:dist, F12-h)
│   ├── pwa-options.ts       # vite-plugin-pwa options (manifest, Workbox, self-destroying switch)
│   ├── pwa-assets.config.ts # Icon presets for `npm run icons`
│   ├── scripts/             # brand-trace.mjs, make-bg.mjs, icons.mjs, check-dist.mjs (F12-h: the font licences ship; with VITE_LEGAL_FINAL=1 no built file may contain the legal contact placeholder)
│   └── src/
│       ├── app/             # Router, route table, providers, bootstrap (wires everything)
│       ├── api/             # Typed fetch client, CSRF token, ApiError, endpoints
│       ├── auth/            # Session query, guards, safeNext, login and register screens; MfaPage (/login/2fa: the two-step verification after the password, TOTP or recovery code, F9-j)
│       ├── i18n/            # English catalog (only language), translateError, catalog check
│       ├── prefs/           # Preferences: bootstrap, resolve, apply, mirror, optimistic sync, provider
│       ├── pwa/             # Update toast, install prompt and iOS dialog (the service worker comes from vite-plugin-pwa)
│       ├── account/         # Account area (F9-i): AccountLayout (/account/* layout; /account → profile; sticky 264 px sidebar from 1240 px), AccountNav (SectionNav tabs below 1240 px under AccountHeader, AccountSidebar), sections.ts (one list: profile, security, api, interface), queries.ts (meQuery, sessionsQuery, apiKeyQuery, metaConfigQuery, applyUserChange: session + GET /me caches); reauth/ (F9-j: ReauthProvider in AccountLayout, useReauth() → withReauth(action): on 403 `reauth_required` the ReauthDialog (password or TOTP code) then one retry; ReauthCancelled is ignored by callers); ProfilePage (/account/profile: Identity card with AvatarUpload (preview modal, 5 MB check, POST/DELETE /me/avatar), DetailsForm (PATCH /me, changed fields only), Email (Remove email) over PATCH /me/account; 1/2/3 card columns); SecurityPage (/account/security, F9-j: PasswordCard (change, or "Set a password" through re-auth), MfaCard + MfaWizard (QR, code, RecoveryCodes with copy/download/"I saved" gate) and turn off / new codes, SessionsCard (cards < 860 px, table from 860 px, sign out one / this device / all others)); ApiPage (/account/api, F9-j: key card shown once, replace, revoke, curl example with a placeholder); InterfacePage (interface settings and its live preview); strings in the `account` namespace
│       ├── shell/           # AppShell, Topbar, BottomNav, MoreSheet, HomeHub, nav registry, NotFound
│       ├── legal/           # DRAFT legal pages (F12-h), public, outside the shell, no loader and no API call: LegalLayout (/legal → /legal/privacy; back link, wordmark, `Legal pages` nav, the draft note), LegalPage.tsx (PrivacyPage, TermsPage, AboutPage from the `legal` namespace; About links the font licences), legalConfig.ts (LEGAL_DRAFT, LEGAL_LAST_UPDATED, LEGAL_CONTACT: the owner finalises the pages there), LegalLinks (the `Legal` link row of the auth panel and the account area, exported by `legal/index.ts`); app/unauthorized.ts never sends /legal/* to sign in
│       ├── admin/           # Admin area: AdminLayout + adminNav (one entry per screen), Overview (with the Cardmarket band, CM-e; "Card check findings" tile, F13-i G2), Sets, Cards, Products, Riot (RiotChecks.tsx: the Card checks section, rule filter, card links, paging; the job detail shows locked fields and per-set warnings, F13-i G2), Changes; admin/images/ (F13-h): ImagesPage (/admin/images: tabs Cards | Products `?tab=`, counters of /admin/images/summary, filters q / set / kind / `files=off` ("Include files missing on disk" off) / per_page, table from 860 px or cards, Choose file or drop per row), UploadDialog (preview, size, one upload, Undo toast whose onExpire finalizes the replaced file), BulkUploadDialog (up to 50 files matched by name through pure matchFiles.ts, assign by hand, runBatch.ts two at a time), uploadImage.ts; admin/audit/ (CM-e): AuditPage (/admin/audit: filters in the URL, table / cards on phones, readable actions, target links, Details JSON) over pure format.ts; admin/cardmarket/ (CM-a): CardmarketPage (/admin/cardmarket: status header from /admin/cardmarket/status with "Load now" + 3 s job polling, load days table from md / cards on phones with "Show more" to 120, recent daily_prices jobs), DayDetail (files of every run, new products, job and result summary), queries, pure format helpers; admin/cardmarket/matching/ (CM-b): MatchingPage (/admin/cardmarket/matching: status counters, four tabs Prepare | Auto-match | To link | Linked (CM-l; To link default), Prepare = Expansions | Missing cards, To link = To link | Ignored (count), Linked = All links | Conflicts (count, warning tone) through `components/ui/SegmentedControl` (`count`, `tone`), `?tab=` + `?view=` in the URL, old `?tab=conflicts|ignored|expansions|missing` rewritten with a replace by `format.ts::canonicalSearch`, every link built by `format.ts::matchingTabUrl`; the unmapped expansions counter links to Prepare → Expansions), ToLinkPanel (unmatched + suggestion buttons, Ignore), LinkDialog (candidates with images, slot None/N/S, 409 who-holds-it / relink instead), LinkedPanel (links table, Relink/Unlink; conflicts grouped by slot), IgnoredPanel (Restore), AutoMatchPanel (preview/apply clear cases, review by reason), ExpansionsPanel (CM-d: expansions with counts, "Not mapped only", Map to a set / Change with a set select or "Create a new set…" through `SetEditor`, Unmap, Undo toasts; CM-f: "View products" on every row and in the map dialog opens ExpansionProducts, an xl Modal full screen below 860 px with the whole-expansion figures, search / Kind filter with counters (CM-g: All, Cards, each product kind, then a muted "Not used" with its hint (taxonomy 2026-11-20); Cards by default when there are cards) / sort, a list that scrolls inside the dialog (table from 860 px, cards below, a kind badge per row, "Show more") and the row's map form under it), CreateCardForm (CM-c: create the missing card from a Cardmarket item with the cards-admin fields `CardEditor.tsx::CardFields`, then link it; Undo unlinks only), CM-i: every product to link names its expansion (`useExpansionLabel`: `Expansion #6567 (UNLX)` / `(not mapped)`) with "Expansion products" (`ExpansionProductsDialog`: the read-only `ExpansionProducts` on top of the open dialog, item from the cached expansions list) in the To link rows, LinkDialog and CreateCardForm (`ProductFacts`), and CreateCardForm starts with CopyFromCard ("Copy from an existing card": search / set / type over `GET /admin/cards`, "Use this card" fills every field but set, number and image, marked "Copied from SET-ID.", Clear copied data), MissingCardsPanel (CM-h: Prepare → Missing cards, `?tab=prepare&view=missing&set=`: promo set select, the plan as a table from 860 px / cards below, create rows pre-checked, Create N cards with a ConfirmDialog, then Auto-match links them; CM-k: PLAT listed too, Origin card / Plated card columns, origin candidates of an ambiguous_base row; CM-k2: a warning line under a row with `stray_cards`; CM-m: ExtraPrintings under the promo list, the card groups with more Cardmarket printings than cards (`printings=` set filter, table / cards, Create N printings with a ConfirmDialog), and the Auto-match review links an ambiguous `more_printings_than_cards` row there through `matching/format.ts::matchingTabUrl`); admin/cardCode.ts (CM-j/CM-k): readCardCode reads `OGNX-197` and the plated `PLAT-SFD-189` as set + number (`PLAT` / `sfd189`) for useCardNumber, queries (Undo toasts, refresh of every cardmarket query), pure format helpers
│       ├── products/        # ProductsPage (mobile F14-e, desktop rail/tables/panel F14-f), ProductDetail, line sheet, tiles, params ⇄ URL, queries
│       ├── wishlists/       # Wishlists UI (F3-j), a tab of the collection: WishlistsPage (/collection/wishlists: lists menu with the default star in a sheet below 1240 px or a rail from there, lines as cards or a table with inline edits (quantity, finish, max price, note) and owned/price indicators, add, move/copy, Undo), AlertsPage (/collection/wishlists/alerts, F4-g-2: alerts newest first, "Unread only" in the URL, Show more, expand → lists holding the card now (marks it read), Mark all as read), alertQueries (alerts, lists, mark read, unread badge), AddToWishlist (card detail, with "In wishlists:" links from `in_wishlists`), queries; `collection/CollectionTabs.tsx` holds the Collection | Wishlists tabs (badges via `TabBadge`)
│       ├── locations/       # LocationsPage (list F16-c, table/drag/panel F16-d), new and edit sheets with suggested codes, queries (also the line locations the collection uses)
│       ├── decks/           # Decks UI (F5-h): DecksPage (/decks: grid of deck cards from 860 px, one column below; DeckListToolbar over pure deckListParams.ts: search, mode, legality, sort in the URL; DeckCardActions: Open, Duplicate, copy text, share link, delete; New deck, Import), DeckView (/decks/:id: legality, completeness, sections, editing with the rules, autosave; two panes from 960 px with CardBrowser, F5-i), CardBrowser (zone tabs, search, Filter popover with FilterPanel + browserFilters.ts, tile grid that adds through the editor; below 960 px AddCardsSheet opens it per section in a bottom sheet, one zone, filters inline), workspace tabs List | Stats | Collection with DeckStats.tsx (tiles, energy curve, power & runes by domain, unit might, keywords) over pure deckStats.ts (F5-i step 4), DeckCollection.tsx (F5-f: the deck vs the collection, tiles and missing cards from /decks/:id/vs-collection, refreshed on every save) and MissingToWishlist.tsx (list picker → /decks/:id/missing-to-wishlist, result toast), DeckActions (rename/mode, Save as version, Versions, Export menu to the clipboard: Copy decklist with a read-only fallback, Share deck; delete), DeckVersions (Versions modal: newest first, Current badge, per-version diff against the previous one, Restore with confirmation through `editor.reset`), CardZoom (thumb/magnifier button that opens the full card in a modal), ArtSwitch ("N alt arts" → choose the printing of each copy, `editor.changeArt` over pure `setPrinting`), Guarded (control disabled with its reason), editor.ts + useDeckEditor, issues.ts (issue/limit messages, `decks` namespace), queries
│       ├── decks/rules/     # Deck rules library (F5-b): pure TS port of app/services/deck_rules.py (validate, canAdd/canMove, hard limits, applyLegend/Champion, autoRunes, deckDomains, sortNames); RulesContext from /meta/game; cases.test.ts runs tests/fixtures/deck_rules_cases.json
│       ├── collection/      # CollectionPage (mobile F3-g, desktop table/bulk/panel F3-h), items, LineSheet, AddSheet, filters, params ⇄ URL, queries
│       ├── catalog/         # CardsLayout, card detail route/view, queries, outlet context (F2-f); CatalogPage, params, price history (F2-g/h); CardCombobox + topbar card search (F2-k)
│       ├── components/ui/   # Primitives (Brand, Button, Field, Input, Toast, ...)
│       ├── components/card/ # CardImage, placeholder, pips, rarity, ban badge, price (F2-e)
│       ├── lib/             # breakpoints, contrast, format, background, storage, saveBlob (Blob download through a temporary link: export, import example, F5-n)
│       ├── styles/          # Layered tokens, base, background, fonts
│       └── test/            # Vitest setup, MSW server, renderApp, viewport mock, CSS helpers
├── tests/
│   ├── conftest.py          # Fixtures (see Testing)
│   └── test_*.py
├── docs/
│   ├── knowledge/           # Product, architecture, conventions, state, roadmap, workflow, ops runbook
│   ├── licensing.md         # F12-h: the project's own licence (not yet decided), Riot / brand / Cardmarket assets, fonts and their licence files, generated dependency licence tables (scripts/licenses.py), Needs owner review
│   ├── requirements/        # Phase specs (F<n>/README.md) and unit requirements for gentle-shell
│   ├── migrations.md        # Migration runbook
│   ├── nginx_config         # Production Nginx template (F12-f): placeholders only (<PUBLIC_HOST>, <APP_HOST>:5000, <CERT_DIR>, <NGINX_LOG_DIR>), one upstream riftbound_app, per-location client_max_body_size and the 300 s admin location from the code, six limit_req zones, access log without query string, HSTS commented; guarded by tests/test_nginx_template.py
│   ├── production.md        # The owner's go-live guide (F12-f): steps 0-10 (decisions, DNS + certificate, firewall, RB_ENV=production, Nginx, backups, monitoring, CSP scan and flip, go-live checklist, rollback map, first week), linking ops-runbook sections
│   ├── systemd/             # systemd templates: job runner timer (F4-a), daily load timers (F4-b); backup timers riftbound-backup-{daily,weekly,prune} (F12-d; the live riftbound-backup.* nightly kept); rbapp.service.d/production.conf.example (go-live drop-in: EnvironmentFile= + gunicorn -c gunicorn.conf.py, F12-c); riftbound-alert@.service (posts "<unit> failed" through scripts/alert.py) and riftbound-check-host.{service,timer} (hourly check_host.py --alert), with OnFailure=riftbound-alert@%n.service on every job and backup service (F12-e)
│   └── riftbound.service    # systemd unit
├── openspec/                # Spec-driven development artifacts (SDD)
├── .github/
│   └── workflows/           # ci.yml, security.yml, release.yml
├── config.py                # Settings from environment variables; check_settings / validate_settings (start-up checks), server_settings (RB_BIND / RB_WORKERS / RB_THREADS / RB_TIMEOUT), check_environment (flask config check), monitoring_findings (the ALERT_* / HEARTBEAT_URL_* info lines of flask config check, OK or WARN only, F12-e)
├── gunicorn.conf.py         # Gunicorn settings (F12-a): wsgi:application, bind RB_BIND, workers RB_WORKERS or 2 x CPU + 1 capped by RAM, RB_THREADS > 1 = gthread (F12-c), timeout RB_TIMEOUT or 60 (F12-c), graceful 30, max_requests 1000 + jitter, no preload, access log off (the app logs), error log stderr
├── run.py                   # Local entry point (python run.py)
├── scripts/
│   ├── alert.py             # F12-e: `send --title --message [--severity warn|fail]`: one JSON POST to ALERT_WEBHOOK_URL (Discord `{"content"}` or ALERT_WEBHOOK_FORMAT=generic), text redacted and cut to 1500, de-duplicated for ALERT_DEDUP_MINUTES (state RB_STATE_DIR/alerts.json); no webhook = one stderr line, exit 0; `deliver()` for check_host.py; the URL is never printed; stdlib only, injectable sender
│   ├── backup.py            # F12-d: `run` (default): database dump through db_backup.py as riftbound_daily_<UTC ts>.dump, with --files/--weekly a tar.gz of AVATAR_DIR / CARD_IMAGES_DIR / PRODUCT_IMAGES_DIR, optional age encryption (BACKUP_ENCRYPTION_RECIPIENT), off-site copy of the encrypted files only (BACKUP_REMOTE, rsync or rclone, never --delete), heartbeat, manifest line in backup.log; `prune [--dry-run]`: 7 daily / 4 weekly / 6 monthly (files 4 / 3), never riftbound_nightly_* / riftbound_pre_* / riftbound_env_*; stdlib only, the deploy.py runner
│   ├── check_host.py        # F12-e: host checks, one OK/WARN/FAIL line each: disk (80/90 %), newest backup (26 h), last successful daily_prices of `flask jobs list` (26 h), jobs queued/running 2 h, --cert-host certificate (14/3 days), `systemctl is-active`, --url health 200; --alert sends each WARN/FAIL once through alert.deliver; exit 0/1 FAIL/2 usage/3 alert not delivered or crash; stdlib only, the deploy.py runner
│   ├── db_backup.py         # Nightly pg_dump of schema riftbound into ~/backups/rbapp (riftbound-backup.timer); never prints DATABASE_URL
│   ├── deploy.py            # F12-c: deploy origin/main into the deployed checkout; dry run by default, --apply runs preflight, config check, backup (migrations), pull, pip, db upgrade/check, frontend build, restart only when needed, smoke checks; stdlib only, one injectable runner; prints the rollback, never runs it
│   ├── licenses.py          # F12-h: rebuilds the dependency licence tables of docs/licensing.md from the installed metadata (importlib.metadata of the venv, frontend/node_modules/*/package.json; never the network): print (default), --write, --check (exit 1 when stale; 2 without node_modules); a licence off the permissive list = `Owner review`; stdlib only
│   └── restore_check.py     # F12-d: restore drill: newest riftbound_daily_* (age -d with RB_BACKUP_IDENTITY) → pg_restore --clean --if-exists --no-owner into --database (name must contain restore_check, never DATABASE_URL's; RB_RESTORE_DATABASE_URL, --create optional), checks rbusers / rbcards / rbset / rbcm_price / rbcm_product_card_map non-empty, lists the newest files archive (tar -tzf); never drops the database
├── wsgi.py                  # WSGI entry point
├── pytest.ini
├── requirements.txt
├── .env.example
└── README.md
```

## Configuration

Settings come only from environment variables (`config.py`). A git-ignored `.env` is read **only** when `RB_ENV=development`.

| Variable | Meaning |
|----------|---------|
| `RB_ENV` | `development`, `testing` or `production` (unset = production) |
| `SECRET_KEY` | 32+ random characters; the app refuses weak or default keys outside development |
| `DATABASE_URL` | `postgresql+psycopg://user:password@host:5432/riftbound` |
| `AVATAR_DIR` | Absolute path of the avatars directory (`<user id>-<version>-256.webp` / `-64.webp`); unset = `<project>/data/avatars` (git-ignored); a relative path stops the app with `ConfigError`; created on the first upload. Served only to signed-in users by `GET /riftbound/api/v1/users/<id>/avatar` (F9-c) |
| `TOTP_ENCRYPTION_KEY` | Fernet key (URL-safe base64 of 32 bytes) that encrypts the TOTP secrets (F9-d). Required in production (missing or invalid stops the app with `ConfigError` naming the variable only); in development optional (unset = two-factor authentication unavailable, the 2FA routes answer 503), an invalid one stops the app; the tests set one per session. Generate and back up as `docs/knowledge/ops-runbook.md` → "Two-factor key (F9-d)" says; losing it means every user's 2FA must be reset |
| `PRODUCT_IMAGES_DIR` | Absolute path of the product images directory; unset = `<project>/data/product-images` (git-ignored); a relative path stops the app with `ConfigError`. Served at `/riftbound/media/products/<file>` (F14-d) |
| `CARD_IMAGES_DIR` | Absolute path of the card images data directory (`ogn/`, `ogs/`, ...); unset = `<project>/data/card-images` (git-ignored); a relative path stops the app with `ConfigError`. Card images live in `CARD_IMAGES_DIR`, never in git (M-d) |
| `RB_BIND` | Gunicorn bind, read only by `gunicorn.conf.py` (F12-a): `HOST:PORT` or `unix:/absolute/path`; unset = `127.0.0.1:8000`. The dev host's Nginx is on another machine: it needs `0.0.0.0:8000` (firewalled to the proxy) |
| `RB_WORKERS` | Gunicorn workers, read only by `gunicorn.conf.py` (F12-a): 1..64; unset = 2 x CPU + 1 capped by half the RAM at 150 MB per worker (D-F12-17) |
| `RB_THREADS` | Gunicorn threads per worker, read only by `gunicorn.conf.py` (F12-c): 1..32; unset or 1 = sync worker (F12-a behaviour); 2..32 = `worker_class gthread`. The live unit is `RB_WORKERS=1 RB_THREADS=4 RB_BIND=0.0.0.0:5000` |
| `RB_TIMEOUT` | Gunicorn timeout in seconds, read only by `gunicorn.conf.py` (F12-c): 30..600; unset = 60 (the live unit keeps 300; with gthread it only detects a hung worker) |
| `RB_BACKUP_DIR` | Backups folder of `scripts/backup.py` and `scripts/restore_check.py` (F12-d; `--dir` wins); unset = `~/backups/rbapp` of the user running it |
| `BACKUP_ENCRYPTION_RECIPIENT` | `age` public key (`age1...`, F12-d): every backup artefact is encrypted and the plain file removed; set without `age` installed = the backup stops before the dump; unset = plain backups and a `WARN: backups are NOT encrypted` line. The identity (private key) never lives on the server |
| `BACKUP_REMOTE` | Off-site target of the backups (F12-d): `<user>@<target>:<folder>/` (rsync) or `<remote>:<folder>` (rclone); only the new encrypted artefacts, never `--delete`; refused while `BACKUP_ENCRYPTION_RECIPIENT` is unset |
| `BACKUP_REMOTE_TOOL` | `rsync` (default) or `rclone` (F12-d); anything else is a usage error |
| `BACKUP_HEARTBEAT_URL` | GET (10 s) after a successful backup run (F12-d; `--heartbeat-url` wins); never logged; a failed ping only warns |
| `RB_RESTORE_DATABASE_URL` | Connection of the restore drill (F12-d, `scripts/restore_check.py`): its database is replaced by `--database`; never the live `DATABASE_URL` (refused); password only in the child's `PGPASSWORD`; never printed |
| `RB_BACKUP_IDENTITY` | `age` identity file for the restore drill of `.age` backups (F12-d; `--identity` wins); bring it only for the drill; never printed |
| `ALERT_WEBHOOK_URL` | Alert webhook of `scripts/alert.py`, `check_host.py --alert` and `riftbound-alert@.service` (F12-e); unset = alerts only as one stderr line in the journal; a secret, never printed or logged |
| `ALERT_WEBHOOK_FORMAT` | `discord` (default, `{"content"}` with mentions off) or `generic` (`{title, message, severity, host}`) (F12-e); anything else warns and uses discord |
| `ALERT_DEDUP_MINUTES` | Minutes before an identical alert goes out again (F12-e); default 60, 0 = always, max 10080 |
| `RB_STATE_DIR` | De-duplication state folder of `scripts/alert.py` (`alerts.json`, F12-e); unset = `~/.local/state/rbapp`; the units set `/var/lib/rbapp` (`StateDirectory=rbapp`) |
| `HEARTBEAT_URL_<KIND>` | Job heartbeat (F12-e, read by the job runner): one GET (5 s) after each successful job of that kind, kind upper-cased (`HEARTBEAT_URL_DAILY_PRICES`, `_RIOT_SYNC`, `_VALUE_SNAPSHOT`, `_PRODUCTS_REFRESH`, `_PRICE_ALERTS`, `_SESSIONS_PURGE`, `_HEARTBEAT`); http/https only; never logged |

The rest (cookies, kill switches, lockout, captcha, proxy hops) is documented in `.env.example`. Never commit real values and never write a credential, IP address or hostname into code or docs.

## Conventions

### Database Naming
- Tables: `rbusers`, `rbset`, `rbcards`, `rbcollection`, `rbdeckheads`, `rbdeckversions`, `rbcardmarket`, `rbproducts`, `rbcaptcha_used`, `rbuserprefs`, `rbjobs`, `rbcardbans`, `rbadminaudit`, `rbcardchanges`, `rbkeepplayset`, `rbvaluesnaps`, `rbimportpreviews`, `rbuserproducts`, `rblocations`, `rbcollection_locations`, `rbwishlists`, `rbwishlistlines`, `rbwishlistalerts`, `rbsessions`, `rbuserprofile`, `rbusermfa`, `rbrecoverycodes`, `rbapikeys`, and the Cardmarket loader tables `rbcm_categories`, `rbcm_expansions`, `rbcm_ignored`, `rbcm_load_history`, `rbcm_price`, `rbcm_product_card_map`, `rbcm_products`
- Schema: `riftbound`
- Model classes use the `Rb` prefix (the user model is `User`, table `rbusers`)
- `rbproducts` (F14-a): keyed by `rbpdt_id_product` (`rbpdt_id_set` nullable), with `rbpdt_category`, `rbpdt_kind` (CHECK `rbproducts_kind_chk`: `PRODUCT_KINDS` = `booster`, `booster_box`, `champion_deck`, `sealed_box_set`, `accessory`, `other` since migration `0033_product_kinds`; `card` and `unused` are virtual, never stored), `rbpdt_kind_locked`, `rbpdt_set_locked`, `rbpdt_hidden`, `rbpdt_listed`, `rbpdt_updated_at`; only `rbpdt_type = 'nonsingle'` rows are products; `products_refresh` never deletes (a product that leaves the file gets `rbpdt_listed = false`)
- `rbcollection` (F3-a): `rbcol_sell_qty` (0..quantity) is the number of copies for sale and `rbcol_purchase_price` the optional unit purchase price; `rbcol_selling` is only `Y` or `N` (the legacy `rbcol_playset` was dropped in F11-f, migration `0028_legacy_schema_cleanup`). Playset size per user is `rbuserprefs.rbprf_playset_size` (NULL = 3) and the "keep a playset" marks are `rbkeepplayset` (one row per user and `name_key`)
- `rbwishlists` / `rbwishlistlines` / `rbwishlistalerts` (F3-f-1, migration `0026_wishlists`): wishlists of a user (`rbwls_user_id` → `rbusers.id`, name unique per user ignoring case, position, one default per user through a partial unique index), their wanted cards (`name_key` + optional printing, foil `any`/`N`/`S`, qty 1..99, optional max price; one line per target and list through an expression unique index over `coalesce(set, '*')`, `coalesce(card, '*')`) and the daily price alerts (one per user, target and price date; kept when a list is deleted). Design: `docs/requirements/F3/F3-f-wishlists-design.md`
- `rbdeckheads` / `rbdeckversions` (F5-c, migration `0025_decks_v2`): decks v2. A head (`rbdkh_user_id` → `rbusers.id`, name unique per user, mode, visibility, share slug, current version) has versions (`rbdkv_seq` unique per deck, `rbdkv_content` = content v2 validated by `app/schemas/deck_content.py`). The legacy table `rbdecks`, the provenance columns `rbdkh_legacy_name` / `rbdkv_legacy_id` and `flask decks migrate` were removed in F11-f (migration `0028_legacy_schema_cleanup`, D-F11-9; see `docs/knowledge/ops-runbook.md` → "Legacy schema cleanup")

### Column Naming
- snake_case with the table prefix: `rbcar_name`, `rbcol_quantity`, `rbdck_snapshot`
- `rbusers` is the exception: `username`, `email`, `is_admin`, `is_blocked`, ...; since F9-b (migration `0030_user_profile`) `email` is nullable (NULL = no e-mail; unique when present, compared ignoring case by the services) and so is `password_hash` (NULL = no password, an OAuth-only account: password login answers like a wrong password and counts nothing); `password_changed_at` NULL = unknown
- `rbcol_quantity` is an integer (1..9999); never store numbers as text.

### URL Routes
- Every route uses the `/riftbound` prefix (Nginx reverse proxy); `/` only redirects to the app (the F8 landing page will live there).
- The API v1 uses the envelope below.

### Blueprints
`media_bp`, `legacy_redirects`, `spa_bp`, `api_v1` (JSON API) and `api_admin` (admin JSON API). The Jinja web (landing, dashboard, auth forms, sets, cards, collection, decks, price tools, profile, templates, static assets) was retired in PR 3/3 of its retirement.

### Old URLs (`legacy_redirects`)
`app/routes/redirects.py`, public, GET/HEAD only (POST is a 405), never touches the session. 302 (not 301: the landing returns at `/` in F8): `/`, `/riftbound`, `/riftbound/` and `/riftbound/set` → `/riftbound/app/`; `/riftbound/login` → `/riftbound/app/login` (keeps `next` when it is a safe `/riftbound/` path, same checks as `auth/safeNext.ts`); `/riftbound/register` → `/riftbound/app/register`; `/riftbound/card` → `/riftbound/app/cards`; `/riftbound/collection` → `/riftbound/app/collection`; `/riftbound/deck` and `/riftbound/deck/view/<any>` → `/riftbound/app/decks`; `/riftbound/profile` → `/riftbound/app/account/profile`; `/riftbound/price` → `/riftbound/app/admin/cardmarket`. Registered before `spa_bp`.

### SPA hosting (`spa_bp`)
`app/routes/spa.py` serves the frontend build (`FRONTEND_DIST`, default `frontend/dist`, read per request) at `/riftbound/app/`. Public, never touches the session, so no `Set-Cookie`. `assets/*` are immutable; everything else is `no-cache`. A path without a file extension gets `index.html`; a missing file with an extension is a real 404; no build is a 503 (JSON for JSON clients, a minimal inline page otherwise). The app's one policy (`app/security.py::APP_CSP_POLICY`, the F1-g text) is put on responses only by `apply_document_csp`, per `SPA_CSP` (F12-b): `report-only` (the default) sends it as `Content-Security-Policy-Report-Only` on the `index.html` responses only; `enforce` sends it as `Content-Security-Policy` on the `index.html` responses and on the inline error pages (`html_error_page` and the SPA's own 404/503 page), with no report-only header; `off` sends neither; any other value stops the app with `ConfigError` ("SPA_CSP must be report-only, enforce or off"). Every HTML response without that enforcing policy (redirects, and every page in `report-only` / `off`) gets `Content-Security-Policy: frame-ancestors 'self'` from `apply_security_headers` (F12-a, F12-R22), which never adds a second one next to the full policy (it contains `frame-ancestors 'self'`); JSON, assets and media get no CSP. No CSP report endpoint (D-F12-14). Flip and rollback: `docs/knowledge/ops-runbook.md` → "Content Security Policy enforcing (F12-b)". It is registered after `legacy_redirects`; Tests get a temporary dist from the `spa_dist` / `spa_app` fixtures, no Node needed. See `docs/frontend.md`.

### Card images (`media_bp`)
Card images live in `CARD_IMAGES_DIR`, never in git (`/data/` is git-ignored; `app/static/images/cards/` keeps only `.gitkeep`). `app/services/card_images.py` is the only module that knows the directory: `images_root()`, `card_image_path(image, set_id=None)` (every write: admin upload, Riot scraper) and `card_image_url(image, set_id=None)`, which `RbCard.image_src` returns: `/riftbound/media/cards/<folder>/<image>`. `app/routes/media.py` serves it (endpoint `media.card_image`, public): the folder must be letters and digits and the file a plain name, otherwise 404, as are missing files, folders and symlinks resolving outside the root; `Cache-Control: public, max-age=604800`; it never touches the session (no `Set-Cookie`; its 404 is a minimal answer of its own). The app has no static route: `/riftbound/static/...` is a 404. `flask images import-legacy [--source PATH]` copies `<folder>/<file>` images (default source `app/static/images/cards`) into `CARD_IMAGES_DIR`, never overwriting (`docs/knowledge/ops-runbook.md` → "Card images"). Tests use the `card_images_dir` fixture (a temporary `CARD_IMAGES_DIR`) and never touch the real images.

## Roles and Authorization

Every URL rule is **public (P)**, **authenticated (U)** or **admin (A)**. `tests/test_authz_matrix.py` lists them all and fails, naming the rule, when a new route is not classified: add it there.

- Admin routes live in the `api_admin` blueprint, guarded as a whole by `before_request(require_admin)` (`app/security.py`). Anonymous callers get a JSON 401, plain users 403.
- `is_admin` and `is_blocked` are changed only by the CLI (`flask users promote|demote|block|unblock <username>`, and `flask users create <username> --admin`), never by request input. `flask users create USERNAME [--email EMAIL] [--admin]` (RESET-a) makes an account from the server shell through `register_user` (same username, e-mail and duplicate rules; e-mail optional); the password comes from `RB_NEW_PASSWORD` when set and not empty, else a hidden prompt asked twice, never from an argument, and is never printed (nor is the e-mail). A blocked user is rejected exactly like a wrong password, and `block` ends every session of the user.
- Card bans (`rbcardbans`) are changed only by the CLI (`flask bans add|remove`) until the F10 admin UI; signed-in users read them with `GET /bans`. A ban applies from its `since` date (`--since YYYY-MM-DD`): in effect when `since <=` today's **UTC** date (`app/services/bans.py::today`), upcoming before that (shown, never applied; see `GET /bans`).
- Admin writes record one `rbadminaudit` row in the same transaction (`app/services/audit.py`); admins read the catalog counters with `GET /admin/overview`.
- Personal API keys (F9-h, `app/services/api_keys.py`, `docs/api.md` → "Personal API key (F9-h)"): a request under `/riftbound/api/v1/` with `Authorization: Bearer <key>` is authenticated only by the key (its cookies are removed before the app reads them; a bad key is a 401 `api_key_invalid`, never a fallback to a cookie session) and is **read only**: any method but GET/HEAD and the deny list (`/auth/`, `/admin/`, `/me/account`, `/me/reauth`, `/me/sessions`, `/me/2fa`, `/me/api-key`, `/me/avatar`, `/me/connections`, exactly `/me`) are a 403 `api_key_read_only`. A key never grants admin rights (`require_admin` refuses any key request), never creates a session or sets a cookie, ignores 2FA, survives password changes and session revocation, and dies with `flask users block` (back with `unblock`). `tests/test_authz_matrix.py::TestApiKeys` proves every unsafe rule and every deny-list GET refuse a valid key.
- Never trust ids from the client: deck and collection queries are scoped to the logged-in user.
- Re-authentication (F9-b, `app/security.py`): a sensitive route carries `@reauth_required` (under `login_required`, and under `validate_json` when it uses `when=`); it passes when the **current session**'s `reauth_at` (set at sign-in and by `POST /me/reauth`) is within `REAUTH_WINDOW` (10 minutes), else 403 `reauth_required` with `params.methods` (`password` when the account has one, `totp` when 2FA is on (F9-d), then `discord`, `google` once F9-f adds them) and nothing applied. Sensitive (`docs/api.md` → "Profile and re-authentication (F9-b)"): a first password on an account without one (F9-b), the 2FA setup/enable/disable/recovery codes (F9-d), creating the API key (F9-h), unlinking an OAuth provider and the OAuth link intent (F9-f). Not sensitive: profile, avatar, e-mail change or removal, password change with the current password, revoking sessions or the API key, logout.
- Public (P) API endpoints: `GET /health`, `/meta/config`, `/meta/game`, `/auth/session`, `/auth/captcha`, `POST /auth/login`, `/auth/mfa` (F9-e: the second sign-in step; works only with a pending step in the caller's Flask session), `/auth/register` and `GET /public/decks/<slug>` (F5-g: the read-only deck behind a share link; never touches the session, `Cache-Control: no-store`, 60/minute per IP, owner username only when the deck is public, no workbench). Everything else under `/riftbound/api/v1` is U or A.

## CSRF, Sessions and Login Protection

- Every `POST`/`PUT`/`PATCH`/`DELETE` needs a valid token in the `X-CSRFToken` header or the `csrf_token` form field. There are no exemptions, API included. `GET /riftbound/api/v1/auth/session` returns a token for API clients. Bearer API keys (F9-h) do not change this: a key authenticates GET/HEAD only, and its checks run in the first `before_request` hook, before the CSRF check, so an unsafe request with a key is refused (403 `api_key_read_only`, or 401 `api_key_invalid`) and never reaches a view.
- Logout is `POST /auth/logout` only.
- Session cookies are HttpOnly, SameSite=Lax and Secure in production.
- Server-side sessions (F9-a, `rbsessions`, `app/services/sessions.py`): every sign-in goes through `sessions.sign_in` and creates one row; the session and remember cookies hold `s:<token>` and only `sha256(token)` is stored (`User.get_id()` is `None` without a session). The user loader is `sessions.load_identity`: one SELECT (session joined with its user); anything without the `s:` prefix (a pre-F9 cookie with a plain user id), an unknown, revoked or expired session, or a blocked user is anonymous. A session not remembered ends after 12 hours without use (or when the browser closes); a remembered one 30 days after sign-in (absolute). `last_seen_at` is written at most every 5 minutes. Revocation: logout and `DELETE /me/sessions/<id>` (the current one also signs out), `DELETE /me/sessions` (all others), a password change through `PATCH /me/account` (all others, same transaction), `flask users set-password` and `flask users block` (all). `flask sessions purge` and the daily `sessions_purge` job delete the ended rows. The deploy of F9-a makes every user sign in again once.
- Login: 5th consecutive failure locks the account 15 minutes, doubling up to 24 hours; a locked login answers 429 with `Retry-After`. Unlock with `flask users unlock <username>`. Login is limited to 10/minute and 50/hour per IP, register to 5/hour.
- Two-factor sign-in (F9-e, `docs/api.md` → "Two-factor sign-in (F9-e)"): every session is created by `sessions.sign_in(user, *, remember, auth_method, mfa_passed)`, the only caller of `login_user` in `app/` (a test greps for it); it raises `SecondFactorRequired` and creates nothing for a user with 2FA on unless `mfa_passed`. For such a user the right password answers `{mfa_required: true, methods: ["totp", "recovery"]}` with no session, no remember cookie and no change to the failure count; the Flask session holds the pending step `mfa_pending = {uid, remember, method, started_at, attempts}` (5 minutes, 5 wrong codes; removed on success, expiry, the 5th wrong code, logout and any new login; a signed-in client is signed out first). `POST /auth/mfa {code | recovery_code}` (`10/minute;50/hour` per IP, scope `mfa`) completes it. Lockout coupling: a wrong code is one more failure of the same `failed_login_count` as a wrong password (same lock lengths; 429 `locked` when it locks), and only a right code resets the count, the lock and `last_login_at`. A 2FA user with neither phone nor recovery codes needs `flask users reset-2fa <username>` (`docs/knowledge/ops-runbook.md` → "Two-factor sign-in (F9-e)").
- Registration uses an ALTCHA proof of work (`CAPTCHA_PROVIDER`); solved challenges are stored in `rbcaptcha_used` so they cannot be replayed.
- Kill switches (rollback only): `WTF_CSRF_ENABLED`, `RATELIMIT_ENABLED`, `CAPTCHA_PROVIDER=none`, `SPA_CSP=off`. `SPA_CSP=enforce` is not a kill switch: removing it returns to the `report-only` default (F12-b).

## JSON vs HTML

`wants_json()` in `app/errors.py` decides: JSON when the path is under `/riftbound/api/`, or the body is JSON, or `Accept` prefers `application/json` over `text/html` (a bare `*/*` counts as JSON). A request with no `Accept` header is HTML. Errors, 401 (Flask-Login) and CSRF failures follow it. Since the Jinja web was retired the only HTML the backend writes is the redirects and one inline error page (`html_error_page`: status, message, a "Back to the app" link; escaped, no assets, no script, no session cookie; the 429 keeps `Retry-After`). An anonymous HTML request to a protected non-API page is redirected to `/riftbound/app/login?next=<path and query>`.

## API v1

Prefix `/riftbound/api/v1`: `GET /health`, `GET /meta/config`, `GET /auth/session`, `GET /auth/captcha`, `POST /auth/login`, `POST /auth/mfa` (F9-e), `POST /auth/logout`, `POST /auth/register`, `GET /me/prefs`, `PATCH /me/prefs`, `PATCH /me/account`, `GET /bans`, `GET /meta/game`, `GET /cards`, `GET /collection`, `POST /collection`, `PATCH`/`DELETE /collection/<id>`, `POST /collection/<id>/split`, `POST /collection/bulk`, `POST /collection/keep-playset`, `GET /products`, `GET /products/<id>`, `GET /products/<id>/prices`, `GET`/`POST /me/products`, `PATCH`/`DELETE /me/products/<id>`, `GET /collection/export`, `POST /collection/import/preview`, `POST /collection/import/commit`. Decks (F5-d): `GET`/`POST /decks`, `GET`/`PATCH`/`DELETE /decks/<id>`, `PUT /decks/<id>/content`, `GET`/`POST /decks/<id>/versions`, `GET /decks/<id>/versions/<seq>`, `POST /decks/<id>/versions/<seq>/restore`, `GET /decks/<id>/diff?a=&b=`, `POST /decks/<id>/duplicate` (copy of the current content into a new private deck, `(copy)` name); text import/export (F5-e): `POST /decks/import/preview`, `POST /decks/import`, `GET /decks/<id>/export?format=text`; sharing (F5-g): `POST`/`DELETE /decks/<id>/share` (U), `GET /public/decks/<slug>` (P); deck vs collection (F5-f): `GET /decks/<id>/vs-collection`, `POST /decks/<id>/missing-to-wishlist` (U). Locations (F16-b): `GET`/`POST /locations`, `GET /locations/next-code`, `PATCH`/`DELETE /locations/<id>`, `PUT /locations/order`, `GET`/`PUT /collection/<id>/locations`, `POST /collection/<id>/locations/move`. Wishlists (F3-f-2): `GET`/`POST /wishlists`, `PATCH`/`DELETE /wishlists/<id>`, `PUT /wishlists/order`, `GET`/`POST /wishlists/<id>/lines`, `PATCH`/`DELETE /wishlists/<id>/lines/<line_id>`, `POST /wishlists/<id>/lines/move`. Wishlist alerts (F4-g-2): `GET /wishlist-alerts` (`unread`, `page`, `per_page` 25/50/100; `meta.unread_count`), `GET /wishlist-alerts/<id>/lists`, `POST /wishlist-alerts/read`. Sessions (F9-a): `GET /me/sessions`, `DELETE /me/sessions/<id>`, `DELETE /me/sessions` (U). Profile and re-authentication (F9-b): `GET`/`PATCH /me`, `POST /me/reauth` (U). Avatar (F9-c): `POST`/`DELETE /me/avatar`, `GET /users/<id>/avatar` (U). Two-factor (F9-d): `POST /me/2fa/setup`, `POST /me/2fa/enable`, `POST /me/2fa/disable`, `POST /me/2fa/recovery-codes` (U, re-auth). Personal API key (F9-h): `GET`/`POST`/`DELETE /me/api-key` (U; POST with re-auth). Admin prefix `/riftbound/api/v1/admin` (A): `GET /admin/overview`, `GET/POST /admin/sets`, `PATCH/DELETE /admin/sets/<id>`, `GET/POST /admin/cards`, `PATCH/DELETE /admin/cards/<set>/<id>` and `POST .../image`, `POST /admin/riot/sync`, `GET /admin/jobs`, `GET /admin/jobs/<id>`, `GET /admin/products`, `PATCH /admin/products/<id>`, `POST /admin/products/<id>/image` (both image uploads since F13-h: resized WebP `<set>_<id>.webp` / `<id>.webp`, answer + `{width, height, bytes, previous}`), `GET /admin/images/summary`, `POST /admin/images/undo`, `POST /admin/images/finalize` (F13-h), `GET /admin/riot/changes`, `POST .../changes/<id>/approve|reject`, `POST .../changes/bulk`, `GET /admin/riot/checks` (F13-i G2: the card sanity findings of the stored catalog, `rule`, `page`, `per_page` 50/100/200; `GET /admin/overview` adds `card_checks {total, by_rule}`), and the Cardmarket load log (CM-a): `GET /admin/cardmarket/loads`, `GET /admin/cardmarket/loads/<date>`, `GET /admin/cardmarket/status`, `POST /admin/cardmarket/load` (queues `daily_prices`; 409 `job_running`), and the Cardmarket matching workbench (CM-b): `GET /admin/cardmarket/unmatched`, `GET /admin/cardmarket/unmatched/<id>/candidates`, `GET`/`POST /admin/cardmarket/links`, `PUT`/`DELETE /admin/cardmarket/links/<id>` (relink in one transaction / unlink; 409 `already_exists` when linked or the slot is taken; products are linked by Cardmarket id), `GET`/`POST /admin/cardmarket/ignored`, `DELETE /admin/cardmarket/ignored/<id>`, `POST /admin/cardmarket/auto-match/preview|apply`, `GET /admin/cardmarket/review`, and the Cardmarket expansions (CM-d): `GET /admin/cardmarket/expansions` (`?unmapped=true`), `PUT /admin/cardmarket/expansions/<id>` (`{set_id}` or `{set_id, create_set}`: creates the set as `POST /admin/sets` does, in the same transaction; returns `previous`), `DELETE /admin/cardmarket/expansions/<id>/mapping`, `GET /admin/cardmarket/expansions/<id>/products` (CM-f: `q`, `type` all|single|sealed, `kind` all|card|a product kind|unused (CM-g, taxonomy 2026-11-20; AND with `type`), `sort` price|name|added, `page`, `per_page` 50/100/200; every product of the latest load with its `kind`, prices, `linked` card and `catalog` product; `meta` adds the whole-expansion `singles`, `sealed`, `kinds` [{kind, count}], `price_range`, `first_seen`; 404 for an unknown expansion; read-only), the missing promo cards (CM-h): `GET /admin/cardmarket/promo-cards` (`?set=` a promo set or PLAT: its plan; 400 for a set that is not a promo set with a base set and a mapped expansion, PLAT excepted (CM-k: plated cards, origin card by name, reason `ambiguous_base` with `candidates`)) and `POST /admin/cardmarket/promo-cards` `{set_id, product_ids}` (copies of the base cards, never overwrites, one `cardmarket.promo_cards.create` audit row), the missing printings (CM-m): `GET /admin/cardmarket/missing-printings` (per set the card groups with more Cardmarket products than catalog cards, the proposed signed card `<id>s`) and `POST /admin/cardmarket/missing-printings` `{items: [{set_id, card_id}]}` (1-200; 400 `validation_error` for a card not proposed; one `cardmarket.missing_printings.create` audit row), and the audit log (CM-e): `GET /admin/audit` (`actor`, `action`, `target_type`, `target_id`, `from`, `to`, `page`, `per_page` 50/100/200; newest first) and `GET /admin/audit/facets`; `GET /admin/overview` also carries `cardmarket {last_load, loaded_today, job_status, unmatched, unmapped_expansions}` (see `docs/api.md`).

- `GET /auth/session` returns `{authenticated, csrf_token}` for anonymous callers (plus `mfa_pending: true` while a live two-factor sign-in step exists, F9-e) and `{authenticated, user, prefs, csrf_token}` when signed in. `user` is `UserPayload` `{id, username, email|null, is_admin, display_name|null, avatar_url|null}` (F9-b S6: the same on `/auth/login`, `/auth/mfa`, `PATCH /me/account`, `GET /me`; `avatar_url` = `/riftbound/api/v1/users/<id>/avatar?v=<n>` or null, F9-c). `prefs` always has the five keys `density`, `accent`, `bg_intensity`, `collection_view`, `playset_size` (F3-c; `null` = 3 copies); `null` means Auto (a user without a row gets five `null`s and no row is created). There is no `lang` (English-only app, S21; `rbprf_lang` dropped in F11-f): a `lang` sent to `PATCH /me/prefs` by an old client is ignored like any unknown key, never a 400.
- `POST /auth/login` takes `{username, password, remember?}`. `remember` is a strict boolean (default `false`); `true` also issues a 30-day `remember_token` cookie (`REMEMBER_COOKIE_DURATION`, absolute expiry). Logout expires it, and a blocked user stays anonymous. A user with 2FA on gets `{mfa_required: true, methods}` instead of `{user}` and no session or cookie until `POST /auth/mfa` (F9-e); the `remember` flag then reaches the session created by the code.
- `POST /auth/mfa` (`app/api/v1/auth.py`, P, F9-e, `docs/api.md` → "Two-factor sign-in (F9-e)"): body `MfaSignIn` = exactly one of `code` (TOTP) or `recovery_code` (else 400 `validation_error`, nothing counted); 401 `mfa_expired` "The sign-in step expired" without a live pending step or when its user is gone, blocked or no longer has 2FA; 429 `locked` (with `Retry-After`) while the account is locked; 503 "Two-factor authentication is not available" for a TOTP code without a usable key (nothing counted; a recovery code still works); 401 `mfa_invalid` "The code is not valid" for a wrong, replayed or malformed code (attempts + 1 and one login failure; 429 `locked` instead when that failure locks; the 5th wrong code ends the step); a right code → `{user, recovery_code_used, recovery_codes_left}` and the session (`rbses_mfa = true`), with the count, the lock and the used code in one transaction. The SPA's `AUTH_ANSWER_PATHS` include `/auth/mfa`, so its 401s never sign the app out. `POST /auth/logout` also ends a pending step (`{}` when only a step existed).
- `GET`/`PATCH /me/prefs` (`app/api/v1/me.py`): a key that is absent stays unchanged, `null` resets it to Auto, an invalid value is a 400 and nothing is stored (all-or-nothing), unknown keys are ignored. Domains live in `app/schemas/prefs_domain.py` (shared by the schema and the model CHECKs). Logic is in `app/services/prefs.py`.
- `PATCH /me/account` (`app/api/v1/me.py`, U, logic `app/services/account.py`, `docs/api.md` → "PATCH /me/account"): `{email?, password?, current_password?}` (the `email` key sent or a password given); `email` `null` or blank removes it (F9-b); a new password needs `current_password` on an account with a password (400 `current_password_incorrect` when wrong, nothing written) and a recent re-authentication (403 `reauth_required`) on an account without one; an email-only change or removal needs neither; 409 `email_taken` (ignoring case); 10 calls/hour per IP (429 `rate_limited`); returns `{user}` and keeps the session; a password change ends every other session of the user (F9-a). The React profile page `/account/profile` uses it (nav `profile` is `spa`).
- Profile and re-authentication (F9-b, `app/api/v1/me.py`, U, logic `app/services/profile.py` and `app/services/account.py`, `docs/api.md` → "Profile and re-authentication (F9-b)"): `GET /me` → `{user, profile {display_name, bio, country, city, avatar_url, updated_at}, security {has_password, password_changed_at, member_since, mfa, sessions_active, api_key, connections, reauth_until}}` (never creates a profile row, at most 5 SQL statements); `PATCH /me` (`ProfilePatch`): absent = unchanged, `null`/blank = cleared, display name ≤ 40, bio ≤ 240 (line breaks allowed), city ≤ 80, no control characters, `country` one of `COUNTRY_CODES` (stored upper case); all-or-nothing, unknown keys ignored, returns the `GET /me` body; `POST /me/reauth` (`ReauthRequest`: exactly one of `password` or `code`) → `{reauth_until}` and marks only the current session (wrong password 400 `current_password_incorrect`, never counted as a login failure; a TOTP `code` works when 2FA is on (F9-d S13: wrong or replayed 400 `mfa_invalid`, recovery codes refused; without 2FA a `code` is a 400 `validation_error`); 20/hour per IP). `POST /auth/register` accepts `email` absent, `null` or blank (stored NULL). `GET /meta/config` gains `countries` (the 249 codes, sorted). `flask users list` prints `-` for a missing e-mail.
- Avatar (F9-c, `app/api/v1/avatars.py`, U, logic `app/services/avatars.py`, `docs/api.md` → "Avatar (F9-c)"): `POST /me/avatar` (multipart field `file`; body over 5 MB + 64 KB refused before it is read, file over 5 MB → 413 `file_too_large` `params {max_mb: 5}`; no part → 400 `validation_error`; 20/hour per IP, scope `avatar`) decodes with Pillow only (JPEG, PNG, WebP, GIF first frame; other formats, damaged files, over 25 megapixels or under 64 px → 400 `image_invalid`, nothing written), applies the EXIF orientation, crops a centred square and stores 256/64 WebP files without metadata as `<user id>-<n>` (`n` = version + 1; temp file + `os.replace`, then the row, then the old files are deleted) → `{avatar_url}`; `DELETE /me/avatar` → `{avatar_url: null}` (clears, bumps the version, deletes; idempotent); `GET /users/<int:id>/avatar?size=256|64&v=<n>` (endpoint `api_v1.user_avatar`): any signed-in user, anonymous 401, other size 400, no avatar 404; `image/webp`, `nosniff`, `private, max-age=31536000, immutable` when `v` is current, else `private, no-cache`, never `public`.
- Two-factor (F9-d, `app/api/v1/mfa.py`, U, logic `app/services/mfa.py`, `docs/api.md` → "Two-factor authentication (F9-d)"): every route needs a recent re-authentication (403 `reauth_required`), shares `20/hour` per IP (scope `mfa_manage`) and answers 503 `Service Unavailable` "Two-factor authentication is not available" (no `code`) without a usable `TOTP_ENCRYPTION_KEY` or when a stored secret cannot be decrypted. `POST /me/2fa/setup` (no body) → `{secret (grouped by 4), otpauth_uri, qr (SVG data URI)}`, `no-store`, a new pending secret each time, 409 `already_exists` when 2FA is on; `POST /me/2fa/enable {code}` → `{recovery_codes (10, shown once), revoked_sessions}`, `no-store` (404 without a pending setup, 409 when on, 400 `mfa_invalid` wrong or replayed code; on success the current session gets `rbses_mfa = true` and every other session is revoked, one transaction); `POST /me/2fa/disable {code}` (TOTP or recovery code) → `{revoked_sessions}` (404 when not on; deletes the secret and every recovery code, revokes the other sessions); `POST /me/2fa/recovery-codes` (no body) → `{recovery_codes, revoked_sessions}`, `no-store` (404 when not on). TOTP: SHA-1, 6 digits, 30 s, one step either side, a step is never accepted twice (`rbmfa_last_step`). `GET /me` `security.mfa` = `{available, enabled, pending, recovery_codes_left}`. Sign-in asks for the code since F9-e (see `POST /auth/mfa`). `flask users reset-2fa USERNAME` removes a user's 2FA and ends all their sessions.
- Personal API key (F9-h, `app/api/v1/api_key.py`, U, logic `app/services/api_keys.py`, `docs/api.md` → "Personal API key (F9-h)"): `GET /me/api-key` → `{api_key: {prefix, created_at, last_used_at} | null}`; `POST /me/api-key` (re-auth, no body) → 201 `{key, api_key}`, `no-store`, creates or **replaces** the key in one transaction (the old key stops at once; the key `rb_live_` + 40 hex appears only here; only sha256 and the first 14 characters are stored); `DELETE /me/api-key` → `{api_key: null}` (no re-auth, idempotent). `GET /me` `security.api_key` = the same info or null (still at most 5 statements). Bearer use: GET/HEAD under `/riftbound/api/v1/` only, 60 requests/minute per key (429 `rate_limited`, per worker), `last_used_at` written at most once a minute, one SELECT per key load, no session, no cookie, no admin (see "Roles and Authorization").
- `GET /bans` (`app/api/v1/bans.py`, U) returns `{items: [{name, mode, since, reason, active, printings: [{set_id, card_id}]}]}` ordered by mode, then name; optional `?mode=1v1|2v2` and `?status=active|upcoming|all` (default `all`; any other value of either is a 400 `validation_error`). Effective date (2026-11-19): a ban is in effect when `since <= today`, today = the UTC date of `app.utils.clock.utcnow()` (Riot gives a calendar date without a time zone); a later `since` is upcoming (`active: false`). `ban_map()` returns only the bans in effect, so deck legality, the `banned_in` filter of `GET /cards` and every `CardSummary.bans` flag ignore upcoming bans; `ban_map(include_upcoming=True)` reads them all; the card detail `ban_info` items `{mode, since, reason, active}` list upcoming bans too (the UI shows "Banned in 1v1 from 23 Nov 2026"). `flask bans list` marks them `(from YYYY-MM-DD, not yet in effect)` and `flask bans add` with a future `--since` prints `... from YYYY-MM-DD, not yet in effect.` A ban covers every printing of a card name (`name_key` in `app/services/bans.py`); modes come from `app/schemas/game_domain.py`. Bans are managed with `flask bans list [--mode M]`, `flask bans add NAME --mode 1v1|2v2|all [--since YYYY-MM-DD] [--reason TEXT] [--force]` and `flask bans remove NAME --mode 1v1|2v2|all`. The legacy `rbcar_banned` column was dropped in F11-f (migration 0028).
- `GET /cards/<set_id>/<card_id>` (`api_v1.get_card`, U) returns `CardDetail` (summary + ability, set, price_detail, printings/related `CardMini`, ban_info, my_lines, in_decks, in_wishlists `[{id, name, is_default, qty}]` = the caller's lists holding that printing or any printing of the name, in list order (F3-j follow-ups)); `GET …/prices` (`api_v1.get_card_prices`, U) returns `{range, currency: EUR, foilable, product_id, points}` (`docs/api.md` → "GET /cards/<set>/<id>"). At most 11/4 SQL statements; detail p95 123 ms on dev (6 printings).
- `GET /cards` (`app/api/v1/cards.py`, U) returns `{data: {items: [CardSummary]}, meta: {page, per_page, total, pages, facets, price_as_of}}` (`docs/api.md` → "GET /cards"): free-text `q`/`text`, 7 repeated facet params, numeric/price ranges, `owned`, `banned_in`, `base_only`, 9 sort keys with nulls-last and natural tiebreak; disjunctive facets in canonical order; at most 12 SQL statements; prices for all matches only with price sort/bounds, else the page only. Query validation via `@validate_query` (`CardListQuery`); same 400 body as `validate_json` with message "Invalid query parameters".
- Collection import (F3-e, `docs/api.md` → "Collection import"): `POST /collection/import/preview` parses an RBAPP CSV (2 MB, 10 000 rows) into rows with `status`, `reason_codes` and a suggestion (`similar_id`, `similar_name`) and stores them 30 minutes; `POST /collection/import/commit` loads only the `ok` rows (add, or replace the printings of the loaded rows), all of them or none, and answers the result CSV (`result_file`: every row with `charged` S/N, suggestion, reason); a `charged` `S` cell is skipped on re-upload (`already_charged`, owner request 2026-12-03). New codes `import_expired` (410) and `import_format_unknown` (400).
- Decks v2 (F5-d, `app/api/v1/decks.py`, U, `docs/api.md` → "Decks (F5-d)"): only the owner sees a deck (another user's id or an unknown id/seq is a 404 on every route). `GET /decks` lists `{legend, champion, domains, counts, value, legal, issues}` per deck (value excludes the workbench; 9 SQL statements whatever the number of decks); `PUT /decks/<id>/content` autosaves the current version, refuses hard limits with 400 `deck_limit_exceeded` `params {rule, max, name?}` and unknown cards with `validation_error`; soft rules come back as `legality` (both modes, bans read on every request). `POST …/versions` and `…/restore` always add a new current version; `diff` compares two versions per zone and printing.
- Deck sharing (F5-g, `app/services/deck_share.py`, `docs/api.md` → "Deck sharing (F5-g)"): `POST /decks/<id>/share` (U) → `{slug, url}` (22 url-safe random chars, unique, idempotent; `url` from the request host + `/riftbound/app/d/<slug>`), `DELETE …/share` (U) → `{share: null}`, the old URL 404s at once and re-sharing draws a new slug; every `DeckHead` carries `share: {slug, url} | null`. `GET /public/decks/<slug>` (`api_v1.public_deck`, **P**, `@limiter.limit('60 per minute')`, `Cache-Control: no-store`, no `Set-Cookie`): `{name, mode, visibility, owner: {username} | null (only when public), updated_at, content, cards, unknown_cards, domains, counts, value, value_unpriced, legality}` without the workbench, `owned_total` null, never ids, email, versions, notes or slugs; unknown, revoked and malformed slugs give the same 404; 7 SQL statements.
- Deck vs collection (F5-f, `app/services/deck_vs_collection.py`, U, `docs/api.md` → "Deck vs collection (F5-f)"): owner only (404 otherwise). `GET /decks/<id>/vs-collection` → `{missing: [{card: CardMini, zone, need, have, missing}], complete, names, cost_eur, owned_value, unpriced}` for the current version, per card name across printings (DECK-1), workbench excluded; `have` = every copy of the name (foil and for-sale copies included); `card` = the deck's first printing of the name, whose market price gives `cost_eur` (missing x price) and `owned_value` (min(need, have) x price); 8 SQL statements. `POST /decks/<id>/missing-to-wishlist {wishlist_id?}` (default list when absent, created lazily) → `{wishlist {id, name}, added, merged, unchanged, skipped [{card, missing, reason list_full|qty_cap}], total_missing_names}`: one by-printing line (foil `any`) per missing name, an existing line **raised** to the missing count (never summed, so re-clicking is harmless), new lines only while the list has room (100), qty capped at 99; one transaction, 200 always.
- Deck text import/export (F5-e, `app/services/deck_text.py`, U, `docs/api.md` → "Deck import/export (F5-e)"): one format, the common text every deck site exports (`Legend:`, `Champion:`, `MainDeck:`, `Battlefields:`, `Rune Pool:`, `Sideboard:`, `N Name` lines); `format` `auto|text`, else 400 `import_format_unknown`; text ≤ 64 KB and 2000 lines. The import always loads: unknown or ambiguous names are left out with a warning, wrong-block cards stay in their block (`wrong_zone`), hard limits are stored as is (`hard_limit` warnings; `PUT …/content` refuses them until fixed). The preview writes nothing; the export keeps the content order and excludes the workbench.
- Wishlists (F3-f-2, `app/api/v1/wishlists.py`, U, logic `app/services/wishlists.py`, `docs/api.md` → "Wishlists (F3-f-2)"): another user's list or line is a 404 on every route. The first `GET /wishlists` creates the default list `Wishlist`; at most 20 lists (409 `wishlist_limit` `params {scope: lists, max: 20}`) and 100 lines per list (`scope: lines`); names unique per user ignoring case (409 `already_exists`); `is_default: true` moves the star, unstarring the default is a 400, deleting it a 409 `wishlist_default`. A line targets a printing (`set_id` + `card_id`) or a name (any printing) with foil `any`/`N`/`S` (`foil_not_allowed`); the same target merges (qty capped at 99, 200 instead of 201); DELETE returns the line (or the list and its lines) for Undo; `lines/move` moves or copies atomically, merging collisions. `WishlistLine` (contract) carries `card`, `market` (by-name: cheapest printing), `reached` and `owned {this_version, other_versions {total, alt_art, foil}}`; `GET .../lines` is 7 SQL statements whatever the number of lines.
- Wishlist alerts (F4-g-2, `app/api/v1/wishlist_alerts.py`, U, logic `app/services/wishlist_alerts.py`, `docs/api.md` → "Wishlist alerts (F4-g-2)"): the `price_alerts` job raises one alert per user, target (`name_key`, set, card; by-name and printing targets apart) and price date (the latest `rbcm_price` date) when any line of that target with a max price is at or below it (price as `WishlistLine.market`); the alert stores the lowest max price that was met; idempotent per price date; alerts survive deleted lists. `GET /wishlist-alerts` newest first with `meta {page, per_page, total, pages, unread_count}` (the SPA badge reads `?unread=true&per_page=25`); `GET .../<id>/lists` = the caller's lists holding the card now; `POST .../read {ids?}` (absent/empty = all; foreign or unknown ids ignored) → `{marked}`; another user's alert is a 404.
- Products admin (F14-d, `app/api/admin/products.py`, A, `docs/api.md` → "Products (F14-d)"): `PATCH` of `kind` (one of `PRODUCT_KINDS`) or `set_id` locks the value so `products_refresh` leaves it alone (`kind: null` / `set_id: "auto"` unlock and recompute; a not used category recomputes `other`); `hidden` removes the product from users (owners still see it); `POST .../image` (2 MB, magic bytes) stores `<id>.<ext>` in `PRODUCT_IMAGES_DIR`, served by the public `media.product_image` route. Every write is audited (`product.update`, `product.image`).
- Owned products (F14-c, `app/api/v1/me_products.py`, U, `docs/api.md` → "Owned products"): `GET /me/products` returns the caller's product lines with a `total {value, lines, qty, unpriced}`; POST merges the same product and purchase price in SQL; PATCH/DELETE of an id that is not the caller's is a 404. **The products total is never part of the collection value**: no collection endpoint or F3 field changed, and `rbvaluesnaps.rbvsn_products_value` is a separate column (users who own only products get a snapshot row with the cards at 0).
- Products (F14-b, `app/api/v1/products.py`, U, `docs/api.md` → "GET /products"): `GET /products` lists `ProductSummary` (`{id, name, kind, category, set_id, image_src, listed, price {value, source, change_7d_pct, change_30d_pct, as_of} | null, owned_qty}`; contract, additive only) with `q`, `kind[]`, `set[]`, `listed`, 4 sorts (nulls last), disjunctive facets `{kind, set}`, `per_page` 24-96; `GET /products/<id>` adds `description`, latest price `columns` and `lines`; `GET /products/<id>/prices?range=` gives the history. The price is the first non-zero of `avg7`, `trend`, `low` (never foil). Only non-single, non-hidden products; `owned_qty` is 0 until F14-c.
- `GET /collection/export` (`app/api/v1/collection.py`, U, F3-d, `docs/api.md` → "GET /collection/export"): CSV download, `format=rbapp|cardmarket` (default rbapp) plus the list filters and `only_selling`; UTF-8 BOM, streamed, `X-Rows-Exported`; the Cardmarket file is byte-identical to the old Jinja export (golden bytes frozen in `tests/fixtures/collection_export_cardmarket_golden.csv`), text cells starting with `=+-@` get a leading `'`.
- Collection writes (F3-c, `app/api/v1/collection.py`, U, `docs/api.md` → "Collection writes"): `POST /collection` merges identical lines, `PATCH /collection/<id>` guards with `if_updated_at` (409 `stale_line`), `DELETE` returns the line so it can be posted back, `split`, `bulk` (all or nothing) and `keep-playset`; quantities that add up change in SQL; ids that are not the user's are a 404. New codes `foil_not_allowed`, `insufficient_quantity`, `stale_line`. Bulk `set.location_id` (F16-x): absent keeps every line's locations, an id puts all the copies of each line there, `null` unassigns them; a locked location that would change is a 409 `location_locked` with `params.codes` and nothing changes.
- `GET /collection` (`app/api/v1/collection.py`, U, F3-b) returns `{data: {items: [CollectionGroup]}, meta: {page, per_page, total_groups, pages, totals, facets, price_as_of, playset_size}}` (`docs/api.md` → "GET /collection"): groups per printing and foil with their lines, market value and profit/loss, the playset flag, 9 sort keys, line and card filters, disjunctive facets; at most 10 SQL statements. `CollectionLine` and `CollectionGroup` are contracts (additive changes only).
- `GET /meta/game` (`app/api/v1/meta.py`, P) returns a `GameMeta` (`docs/api.md` → "Data shapes"): modes, domains/types/supertypes/rarities (S1 tuples plus unknown data values), every set with `card_count`, price freshness (`updated_on` from `rbcm_price`, null when empty), `rules: {deck: DECK_RULES}` (F5-a; other keys reserved for F15). Anonymous 200, `Cache-Control: no-cache`. Card objects use `CardSummary` from `app/services/catalog.py::card_summary` (batched prices via `price_summaries`, at most two SQL statements).

```json
{"success": true, "data": {}, "meta": {}}
{"success": false, "error": "Validation Error", "message": "Invalid request data", "details": [{"field": "password", "message": "...", "type": "..."}]}
```

Errors may also carry a machine-readable `code` and `params` (`{"code": "locked", "params": {"retry_after": 30}}`); `message` is always the fallback and codeless errors keep the F0 shape. The codes are the `ErrorCode` values of `app/api/error_codes.py`: `invalid_credentials`, `locked`, `rate_limited`, `username_taken`, `email_taken`, `current_password_incorrect`, `wishlist_limit` (409, `params {scope, max}`), `wishlist_default` (409), `reauth_required` (403, `params {methods}`, F9-b), `image_invalid` (400, F9-c), `file_too_large` (413, `params {max_mb}` when the request has a limit, F9-c), `mfa_invalid` (400 on the signed-in 2FA and re-auth routes, F9-d; 401 on `POST /auth/mfa`, F9-e), `mfa_expired` (401, the two-factor sign-in step is missing, expired or used up, F9-e), `api_key_invalid` (401, a bearer API key that is malformed, unknown or of a blocked user, F9-h), `api_key_read_only` (403, an API key on an unsafe method or a deny-list path, F9-h), `captcha_failed`, `csrf_invalid`, `unauthenticated`, `validation_error`, `bad_request` (unreadable body on a `@validate_json` endpoint), `internal_error` (unexpected failure; no endpoint has used it since the Jinja web was retired). Each item of `details` keeps `field`, `message`, `type` and adds `code` (`required`, `too_short`, `too_long`, `invalid_format`, `invalid_value`, `out_of_range`, `too_small` (an image under the minimum short side, `params.min`, F13-h)) and, when it applies, `params` (`{"min": 8}`). The codes are additive and also appear on the CSRF and 429 handlers and the 401 handler. A new code needs the enum value, the English frontend catalog and the catalog test (`tests/test_error_catalogs.py`). Unreadable `@validate_json` bodies go through `unexpected_failure()` (`app/errors.py`): a clear `message` and `code`, the traceback in the server log, and the exception text only under `detail` for a signed-in admin.

Use `ok()` / `fail()` from `app/api/responses.py`. Error names: `Validation Error`, `Unauthorized`, `Forbidden`, `Not Found`, `Method Not Allowed`, `Conflict`, `Captcha Error`, `CSRF Error`, `Payload Too Large` (413, `app/errors.py`, F9-c), `Too Many Requests`, `Service Unavailable`, `Internal Server Error`. 500 responses never include exception text.

## Development Guidelines

### Before Writing Code
1. Read the existing patterns in `app/api/` and `app/services/`
2. Check the schemas in `app/schemas/validators.py`
3. Check the models in `app/models/` for the data structure
4. Check `openspec/` for the spec of the change you are working on

### Code Style
- PEP 8, type hints where useful
- Keep routes thin: put logic in `app/services/`
- Use `db.session.commit()` after database operations
- Preserve each file's line endings (some files are CRLF)

### Request Validation
Every endpoint that receives JSON uses `@validate_json`:
```python
from app.schemas.validators import LocationCreate
from app.schemas.validation import validate_json

@api_v1.post('/locations')
@login_required
@validate_json(LocationCreate)
def create_location():
    data = request.validated_data  # Validated Pydantic model
    ...
```

### Database Changes (Alembic)
The database is built only by migrations (`db.create_all()` is used by the tests alone).
```bash
flask db migrate -m "describe the change"   # autogenerate, then READ the file
flask db upgrade                             # apply
flask db check                               # must report no drift
flask db downgrade -1                        # every revision must be reversible
```
Revisions live in `migrations/versions/`. Change the model and the revision together; the unit adds a round-trip and drift test for its revision (see Testing). Back up before upgrading a real database; see `docs/migrations.md`.

### Testing
**Test policy (since 2026-10-22, unit M-a).** The pre-existing suites were removed. Only
`tests/test_authz_matrix.py` (every URL rule classified P/U/A) and the startup smoke tests
(`tests/test_smoke.py`, `frontend/src/app/smoke.test.tsx`) remain. Strict TDD still applies: every
unit writes the tests for the behaviour it adds or changes. When a unit touches an area whose old
guard was removed, it re-creates that guard in its smallest form: a migration → a round-trip and
model/schema drift test for that revision (`tests/migration_helpers.py`); new UI strings → the English
catalog test (`frontend/src/i18n/catalogCheck.test.ts`); a new error code → the backend/frontend catalog test; a new pinned
version → the pin check. The SPA never links to a Jinja page (`frontend/src/test/no-legacy-links.test.ts`). The last
commit with the old suites is `902047c6579e5ee670e1fb4b103a941159b85c00`; recover any file with `git show 902047c6579e5ee670e1fb4b103a941159b85c00:<path>`.

Strict TDD: write the failing test first, then the code.
```bash
pip install -r requirements.txt
pytest                                    # SQLite, no setup
pytest --cov=app --cov-report=term
TEST_POSTGRES_URL=postgresql+psycopg://user:password@localhost:5432/riftbound_test pytest -m postgres
```
- `tests/conftest.py` sets `RB_ENV=testing`; the default `app` has CSRF, rate limits and captcha **off**. It has a valid `TOTP_ENCRYPTION_KEY` generated once per test session (`tests/conftest.py::TEST_TOTP_KEY`, F9-d), so 2FA is available; set `app.config['TOTP_ENCRYPTION_KEY'] = None` to test the unavailable case.
- Fixtures: `make_user`, `login_as`, `authenticated_client`, `admin_client`, `other_user_client`, `csrf_app`, `limited_app`, `altcha_app`, `frozen_clock`, `migration_app`, `pg_url`, `spa_dist`, `spa_app`, `card_images_dir`, `avatar_dir` (a temporary `AVATAR_DIR`, F9-c).
- `login_as` and the logged-in client fixtures sign in through `POST /auth/login` with the token of `GET /auth/session`, so they work with `csrf_app` in any order.
- The login protections (lockout, blocked user, rate limits, remember cookie, captcha replay, CSRF on every unsafe rule) are guarded through the JSON API by `tests/test_api_auth_guards.py`; the old URLs by `tests/test_legacy_redirects.py`.
- PostgreSQL-marked tests (`tests/test_reset_pg.py`, RESET-b: foreign keys enforced, sequences, rollback) need a database whose name contains `test` (`TEST_POSTGRES_URL`, else they skip); the `migrations-pg` CI job runs them with `pytest -m postgres` (PostgreSQL 18).
- Nothing in the tests may reach the internet.

### Security
- Passwords are hashed with Werkzeug's `generate_password_hash`; minimum 8 characters.
- All routes except the old-URL redirects, the SPA shell, the media files and the public API endpoints require login.
- Secrets only through environment variables.
- Logs (F12-a, `app/logging_setup.py`): never a password, cookie, CSRF token, `Authorization` value, API key, TOTP or recovery code, e-mail address or query string (`tests/test_hardening_logging.py::TestNothingSecretIsLogged`); a new log call must not add one. Start-up checks live in `config.py::check_settings` (FAIL stops the app, WARN only in `flask config check`); messages name the variable, never its value.
- File uploads and image paths go through `app/services/card_images.py`: `card_image_path(image, set_id)` (rooted at `CARD_IMAGES_DIR`), never the static folder or the working directory. Card and product image uploads go through `app/services/image_upload.py` only (F13-h): the type comes from the magic bytes and Pillow, size, pixel count and short side are checked before anything is written, the output is re-encoded from bare pixels (WebP, no metadata), a file is never overwritten, and a file is deleted only when it is a regular file inside its root that no row names. Avatars go through `app/services/avatars.py` only (F9-c): the upload is untrusted, so its format comes from Pillow (never the file name or content type), the size, pixel count (decompression-bomb guard) and minimum side are checked before anything is written, the output is re-encoded from bare pixels (no EXIF/GPS, XMP or ICC), and file paths are built only from the stored stem `<user id>-<version>` and a known size under `AVATAR_DIR` (`avatar_path`), never from client text. Avatars are served to signed-in users only, with a private cache.
- Two-factor secrets (F9-d) go through `app/services/mfa.py` only: stored only as Fernet ciphertext (`TOTP_ENCRYPTION_KEY`, never in git or logs), the clear secret appears once in the setup answer (`Cache-Control: no-store`) and is never logged; recovery codes are shown once and stored only as sha256; codes are compared in constant time and a TOTP step is never accepted twice; setup, enable, disable and new recovery codes need a recent re-authentication, and enable, disable and new codes end every other session of the user. At sign-in (F9-e) no path skips the second factor: `sessions.sign_in` refuses a 2FA user without it, the pending step holds no identity, and wrong codes count towards the account lock.
- Personal API keys (F9-h) go through `app/services/api_keys.py` only: 160 random bits, shown once (`Cache-Control: no-store`), stored only as sha256 plus a 14-character prefix, never logged; found by their hash (no character-by-character compare); read only (GET/HEAD), refused on account, session, 2FA, key, avatar and admin routes; creating one needs a recent re-authentication.
- Cardmarket URLs must be on the allow-list (`CARDMARKET_ALLOWED_HOSTS`).

## Database Operations

```python
# Query with filters
cards = RbCard.query.filter(RbCard.rbcar_name.ilike(f'%{search}%')).all()

# Pagination
pagination = query.paginate(page=page, per_page=per_page, error_out=False)

# Join query
query = db.session.query(RbCollection, RbCard).join(
    RbCard,
    (RbCollection.rbcol_rbset_id == RbCard.rbcar_rbset_id) &
    (RbCollection.rbcol_rbcar_id == RbCard.rbcar_id)
)
```

## Running

```bash
python run.py                    # http://127.0.0.1:5000/riftbound (loopback, debug off)
```

Production (systemd unit in `docs/riftbound.service`, Nginx template in `docs/nginx_config`; go-live steps in `docs/production.md`):
```bash
flask config check                 # before every restart: exit 1 = the app would not start (F12-a)
gunicorn -c gunicorn.conf.py       # settings in gunicorn.conf.py; bind RB_BIND, workers RB_WORKERS, threads RB_THREADS, timeout RB_TIMEOUT
```
Deploy a merge with `venv/bin/python scripts/deploy.py --url <URL> --sudo --allow-modified .atl/skill-registry.md` (dry run: the plan), then the same with `--apply` (F12-c, `docs/knowledge/ops-runbook.md` → "Deploy script (F12-c)"). The switch of the live unit to `RB_ENV=production` with an environment file is the owner's runbook "Go-live switch to RB_ENV=production".
Backups (F12-d, `docs/knowledge/ops-runbook.md` → "Backups (F12-d)"): `venv/bin/python scripts/backup.py run [--files|--weekly] [--env-file PATH]`, `venv/bin/python scripts/backup.py prune [--dry-run]`, restore drill `venv/bin/python scripts/restore_check.py --database rb_restore_check [--create] [--identity FILE]`; templates `docs/systemd/riftbound-backup-{daily,weekly,prune}.{service,timer}` (03:30 daily, Sunday 04:00 weekly, 04:30 prune), installed only by the owner (the live `riftbound-backup.timer` keeps running `db_backup.py` until the switch).
Licences (F12-h, `docs/licensing.md`): after any dependency change run `venv/bin/python scripts/licenses.py --write` (after `npm ci` in `frontend/`); `tests/test_licensing.py` fails when a direct dependency of `requirements.txt` or `frontend/package.json` is missing from the doc or has another version.
Monitoring (F12-e, `docs/knowledge/ops-runbook.md` → "Monitoring and alerts (F12-e)"): `venv/bin/python scripts/alert.py send --title T --message M [--severity warn|fail]`, `venv/bin/python scripts/check_host.py [--backup-dir D] [--data-dir D]... [--url URL] [--cert-host HOST[:PORT]] [--service NAME] [--alert]`; templates `docs/systemd/riftbound-alert@.service`, `riftbound-check-host.{service,timer}` (hourly at :10); every piece is silent until the owner sets `ALERT_WEBHOOK_URL` / `HEARTBEAT_URL_<KIND>` and installs the units.
With `RB_BIND=0.0.0.0:8000` (Nginx on another host) firewall port 8000 so only the Nginx host reaches it. Logs (F12-a): one access line per request on stdout and the app's lines on stderr, both `<UTC time> <LEVEL> request_id=<id> ...`; every response carries `X-Request-ID`. ProxyFix trusts exactly one proxy hop (`PROXY_FIX_X_*=1`); the proxy must send `Host`, `X-Forwarded-For` and `X-Forwarded-Proto`, and must not strip `Referer` (the CSRF check needs it over HTTPS).

Background jobs (table `rbjobs`): `riftbound-jobs.timer` starts `flask jobs run-pending` every minute under `flock -n`; kinds: `heartbeat` (diagnostic), `daily_prices` (daily Cardmarket load at 06:30 Europe/Madrid, retried at 08:00 with `--unless-succeeded-today` when it did not succeed), `value_snapshot` (daily collection value per user in `rbvaluesnaps`) and `products_refresh` (product catalog in `rbproducts`; both queued by `daily_prices` as its last steps on success) and `price_alerts` (daily wishlist price alerts, F4-g-2: allowed by migration `0027_jobs_price_alerts`, no timer: queued by `daily_prices` after `products_refresh`; `flask jobs enqueue price_alerts` by hand) and `riot_sync` (gallery sync: `riftbound-riot-sync-am.timer` at 08:00 and `-pm.timer` at 14:00 Europe/Madrid queue `trigger=schedule` + `slot`; exit 1 when a sync is active is the normal skip via `SuccessExitStatus=1`) and `sessions_purge` (deletes ended server-side sessions, F9-a: `riftbound-sessions-purge.timer` at 04:15 Europe/Madrid queues it with `--unless-succeeded-today`) (templates in `docs/systemd/`, install and rollback in `docs/knowledge/ops-runbook.md` → "Scheduled jobs").
```bash
flask jobs enqueue <kind> [--param key=value]...   # one queued or running job per kind
flask jobs enqueue <kind> --unless-succeeded-today  # skip (exit 0) when a <kind> job succeeded today (UTC)
flask jobs run-pending                             # expire stale jobs, run the queued ones (exit 0)
flask jobs list [--limit N]                        # newest first, default 20
flask sessions purge [--dry-run]                   # delete (or count) the ended server-side sessions (F9-a)
flask users reset-2fa <username>                   # remove a user's two-factor authentication and end all their sessions (F9-d)
flask images prune-orphans [--dry-run]             # list (or delete) the card / product image files no row names (F13-h; by hand only)
flask users create <username> [--email E] [--admin] # new account (RESET-a); password from RB_NEW_PASSWORD or a hidden prompt (twice)
flask config check                                 # F12-a: OK / WARN / FAIL per setting, names only; exit 1 on FAIL; no server, no database
flask reset production-data --keep-user U... --database D --env E [--backup F] [--allow-test-db] [--execute --confirm "RESET D"]  # RESET-b: dry run by default; DESTRUCTIVE with --execute (runbook first)
```

## Error Handling

HTTP errors are handled in `app/errors.py`: 400, 401, 403, 404, 405, 429, 500 and CSRF failures. Browsers get an HTML page, JSON clients get:
```json
{
  "success": false,
  "error": "Error Type",
  "message": "Description"
}
```

## Common Tasks

### Adding a New Model
1. Create a file in `app/models/` with `__tablename__` and `{"schema": "riftbound"}`
2. Import it in `app/models/__init__.py`
3. `flask db migrate`, review, `flask db upgrade`, `flask db check`
4. Classify it in `app/services/data_reset.py::TABLE_POLICY` (`keep`, `wipe` or `special`; `tests/test_data_reset_classification.py` names a forgotten table, and `tests/reset_helpers.py::seed_world` needs a row in it)
5. Add a route or service and its tests

### Adding a New Route
1. Add it to the domain file in `app/api/v1/` (or `app/api/admin/` when it is admin-only); logic goes in `app/services/`
2. Use `@login_required` (the admin blueprint is guarded as a whole) and `@validate_json(schema)`
3. Classify it in `tests/test_authz_matrix.py`
4. Document it in `docs/api.md`; screens live in the React app (`frontend/`)

### Adding Request Validation
1. Define the schema in `app/schemas/validators.py`
2. Use `@validate_json(SchemaClass)`
3. Read `request.validated_data`

### Adding a Job Kind
1. A module in `app/jobs/` with `handler(params: dict) -> dict` that calls `register(JobKind(name, handler, timeout_seconds))`; import it in `app/jobs/__init__.py`; raise `JobFailed(message)` for an expected failure (the message is stored without the class name)
2. A migration that extends the `ck_rbjobs_kind` CHECK, and `JOB_KINDS` in `app/models/job.py`
3. Tests through `app.services.jobs` (`run_pending()`) and the runbook entry in `docs/knowledge/ops-runbook.md` → "Scheduled jobs"

## Troubleshooting

- **App does not start**: the error names the missing or weak variable (`SECRET_KEY`, `DATABASE_URL`); check `.env.example`.
- **`flask db check` reports drift**: the model and the migrations disagree; fix one of them.
- **POST returns 400 "CSRF"**: the request has no token, or Nginx strips `Referer` / does not send `X-Forwarded-Proto`.
- **Locked out**: `flask users unlock <username>`.

## Frontend

The React app lives in `frontend/` (Node 24, see `.nvmrc`). Work there with `npm`:

| Command | What it does |
|---------|--------------|
| `npm ci` | Install the exact versions of `package-lock.json` |
| `npm run dev` | Vite dev server; proxies `/riftbound/api` to Flask |
| `npm run lint` / `typecheck` | ESLint (folder boundaries, a11y) plus Prettier check / `tsc -b` |
| `npx vitest run` | Unit and component tests (strict TDD: test first) |
| `npm run build` then `npm run check:dist` | Production build in `frontend/dist` and its checks (manifest, icons, service worker, altcha chunking) |
| `npm run icons` | Regenerate the committed icons in `frontend/public/` from the brand mark |

Conventions: dependencies are pinned without `^` or `~` (`frontend/.npmrc`); CSS is layered (`@layer reset, tokens, base, layout, components, utilities`) and every `*.module.css` wraps its rules in `@layer components`; `@media` widths come only from `src/lib/breakpoints.ts`; the background never brightens the map and body text keeps at least 4.5:1 contrast over it (`src/lib/background.ts`).

App shell and preferences (unit e): signed-in pages render inside `frontend/src/shell/AppShell.tsx`; `shell/navRegistry.ts` is the single list behind the topbar, the bottom navigation, the "More" sheet and the home hub (each entry is `spa` or `planned`; nothing in the app links to a Jinja page, guarded by `src/test/no-legacy-links.test.ts`). Interface preferences live in `frontend/src/prefs/` (`rb_prefs_v1` mirror applied before the first render, Auto resolved below 860 px, optimistic PATCH with revert) and are edited at `/riftbound/app/account/interface`. Admin screens live in `frontend/src/admin/` (`AdminLayout` + nav registry, one folder per screen, `admin` i18n namespace). See `docs/frontend.md`.

PWA (unit f): the app installs as "Rift Manager" (`pwa-options.ts`, vite-plugin-pwa `generateSW`, prompt mode). The worker is `/riftbound/app/sw.js` with scope `/riftbound/app/`; it precaches the app shell only and never touches `/riftbound/api/*`, `/riftbound/static/*` or Jinja pages. `frontend/src/pwa/` holds the "New version available." update toast (`useUpdatePrompt`), the install item (`installPrompt.ts` is started in `app/bootstrap.tsx`; iOS Safari gets `IosInstallDialog`) and the offline behaviour lives in `auth/offline.ts` plus `components/ui/OfflineBanner.tsx` (the shell opens offline when a signed-in hint exists; settings and logout are read-only offline). A plain revert is not a rollback of the PWA: build with `VITE_PWA_SELF_DESTROY=true` first (see `docs/frontend.md`, "Rolling back the PWA"). Icons are committed; `npm run icons` regenerates them and `npm run check:dist` verifies them.

Authentication and API access (unit d): `frontend/src/api/client.ts` is the only code that calls `fetch`. It unwraps `{success, data}`, throws `ApiError` (`kind` http, network, timeout or parse; `code` normalised from `body.code` or derived from the F0 body), keeps the CSRF token in memory only (`api/csrf.ts`, never in web storage), sends `X-CSRFToken` on POST, PATCH, PUT and DELETE, retries once after `csrf_invalid`, and calls the registered unauthorized handler on a 401 from any path except `/auth/login` and `/auth/logout`. The session is the TanStack Query entry `['session']` (`auth/session.ts`); route loaders `requireAuth`, `requireAnon` and `requireAdmin` (`auth/guards.ts`) run before anything renders. `next` is always an absolute `/riftbound/...` path and `auth/safeNext.ts` decides between a router navigation and a full page load. `altcha` is imported only by `auth/AltchaWidget.tsx` (lazy register route) and must keep the version pinned in `requirements.txt`. The app is English-only (owner feedback S21): text lives in `src/i18n/locales/en/*.json`, the only and typed catalog; there is no Spanish catalog, no language toggle, no language preference or detection, and `<html lang>` is `en`. Numbers, money and dates use one English locale in `src/lib/format.ts` (`1,061.52 €`, `5 Oct 2026`, `+10.0%`). There is no `lang` preference (dropped in F11-f). A unit that adds strings keeps `src/i18n/catalogCheck.test.ts` green (no empty strings, English plural forms only, no Spanish characters) and writes its tests in English. A backend error code needs `code.<value>` in `locales/en/errors.json`; the unit that adds a code adds a test for it. See `docs/frontend.md`.
