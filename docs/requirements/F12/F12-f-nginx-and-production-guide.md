# F12-f: Production Nginx template and go-live guide

| Field | Value |
|---|---|
| Phase / unit | F12 / f |
| Branch | `feat/f12f-nginx-production-doc` (from `main` 0b2bce9) |
| Depends on | F12-a..e merged (#181, #183-#186) |
| Size forecast | ~1000 authored lines (template ~330, guide ~330, test ~470; docs) |
| Risk | `Risk: item 5 (proxy config consumed by the owner)` + item 6 (nothing here runs Nginx: the template is checked as text) |
| TDD | ON (strict). Runner: `venv/bin/pytest` (backend). No frontend change. |
| Save as | `docs/requirements/F12/F12-f-nginx-and-production-guide.md` |

## Objective

The owner can put Rift Manager in production on the current server (D-F12-6 option A) by following one
ordered guide, and install a production Nginx site from a template whose every limit matches what the app
accepts, without a real host name, address or secret in the repository.

## Read first

- `AGENTS.md`, `docs/knowledge/conventions.md`
- `docs/requirements/F12/README.md` (deferral notes: OAuth out, no VAPID/push, option A), R1-R6, R22-R23,
  R31-R32, D-F12-1/2/3, the F12-f row
- `docs/nginx_config` (the dev template it replaces), `docs/knowledge/ops-runbook.md` (F12 sections and
  "Never")
- `F12-a-app-hardening.md` (headers set by the app, ProxyFix one hop, request id), `F12-b-csp-enforce.md`,
  `F12-c-deploy-script.md` (finding: requests over 60 s), `F12-d-backups.md`, `F12-e-monitoring.md`
- `app/__init__.py` (ProxyFix), `app/security.py`, `app/routes/media.py`, `app/routes/spa.py`,
  `app/api/v1/avatars.py`, `app/api/admin/cards.py`, `app/api/admin/products.py`, `config.py`

## Live facts (2026-12-01)

- Nginx with TLS runs on **another host**, changed only by the owner.
- The app listens on `0.0.0.0:5000` (Gunicorn 1 worker x 4 threads, timeout 300); the go-live unit
  (`RB_BIND`, `RB_WORKERS`, `RB_THREADS`, `RB_TIMEOUT`) keeps that.
- The app sets `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`, `X-Frame-Options` (HTML)
  and the CSP (report-only by default, `SPA_CSP=enforce` later).
- Public paths under `/riftbound/...`; `/` redirects to `/riftbound/app/`; media served by the app.
- HSTS is a one-way door.

## Scope

In:
- `docs/nginx_config` rewritten as the production template (placeholders only).
- `docs/production.md` (new): the owner's go-live guide, steps 0-10.
- `tests/test_nginx_template.py` (new): the guard M-a removed.
- Docs: `state.md`, `AGENTS.md`, F12 `README.md` (one dated note), `ops-runbook.md` (pointer only),
  `conventions.md` / `architecture.md` (the `proxy_pass` rule, owner answer below).

Out:
- App code, migrations, routes, pins, frontend; Nginx, systemd, firewall or anything on a host; `.env` and
  `.env.example`; commits, pushes, deploys.
- OAuth zones and log masking (F9-f/g deferred), the ICS feed (F8), VAPID / push.
- `openspec/specs/` (the superseded clause below is a follow-up).

## Specs

S1. `docs/nginx_config` is the production template, CRLF, placeholders only: `<PUBLIC_HOST>`,
`<APP_HOST>` (`:5000`), `<CERT_DIR>`, `<NGINX_LOG_DIR>`.
  - HTTP server: `return 301 https://<PUBLIC_HOST>$request_uri;`.
  - One TLS server: `ssl_protocols TLSv1.2 TLSv1.3`, ECDHE AEAD ciphers, `ssl_session_cache shared:...`,
    tickets off; the two certbot-managed lines marked; `certbot certonly` advised (the installer would add
    duplicate `ssl_*` lines). OCSP stapling lines are present **commented**: Let's Encrypt certificates no
    longer carry an OCSP URL (Let's Encrypt ended OCSP in 2025), so Nginx would ignore them and warn at every
    reload; uncomment for another CA.
  - `upstream riftbound_app { server <APP_HOST>:5000; keepalive 8; keepalive_timeout 1s; }` (below
    Gunicorn's 2 s idle close), `proxy_http_version 1.1`, `Connection ""`.
  - Server-level `proxy_set_header` `Host $host`, `X-Real-IP`, `X-Forwarded-For
    $proxy_add_x_forwarded_for`, `X-Forwarded-Proto $scheme`, plus `X-Forwarded-Host $host` (ProxyFix
    `x_host=1` trusts it: overwriting it stops a client choosing the host the app sees) and `X-Request-ID
    $request_id` (shared id in both logs). No location declares its own (it would drop these). Referer never
    stripped or rewritten; no `Referrer-Policy` from Nginx.
  - Every `proxy_pass` goes to `http://riftbound_app`; no `root`, `alias`, `try_files`, `expires`,
    `add_header`; `proxy_cache off` at server level and in `= /riftbound/app/sw.js`; `/riftbound/media/`
    proxied with the app's `Cache-Control` untouched.
  - `proxy_read_timeout 60s` at server level; 300 s in exactly one regex location for the F12-c finding:
    `POST /admin/riot/changes/bulk` (sequential image downloads, 30 s each, up to 500 ids),
    `POST /admin/cardmarket/auto-match/preview|apply` and `GET /admin/cardmarket/review`
    (`daily_prices.classify_unmapped` over the whole price history). The single approve
    (`/riot/changes/<id>/approve`, one image, at most 30 s) stays at 60 s.
  - `client_max_body_size 1m` at server level, per location from the code:

    | Location | Size | Source |
    |---|---|---|
    | `= /riftbound/api/v1/me/avatar` | `6m` | `avatars.MAX_BODY_BYTES` = 5 MB + 64 KB (refused before reading) |
    | `~ ^/riftbound/api/v1/admin/(cards/[^/]+/[^/]+\|products/[0-9]+)/image$` | `11m` | `image_upload.MAX_FILE_MB` = 10 (F13-h) + 1 MB multipart |
    | `= /riftbound/api/v1/collection/import/preview` | `3m` | `collection_import.MAX_BYTES` = 2 MB x 1.5 (JSON string escapes) |
    | `~ ^/riftbound/api/v1/decks/import(/preview)?$` | `128k` | `DECK_TEXT_MAX_BYTES` = 64 KB x 2 (JSON string) |

    The README's blanket `client_max_body_size 3m` (F12-R5) is stale since F13-h (10 MB images).
  - gzip on for `text/plain text/css text/javascript application/javascript application/json
    application/manifest+json image/svg+xml` (no raster image types), `gzip_vary`, `gzip_min_length 1024`.
  - Rate-limit zones keyed by `map "$request_method:$uri"` (client IP only for the matching requests), used
    at server level only with `nodelay`, `limit_req_status 429`. Each burst covers the app's own shortest
    window (a normal client meets the app's message first), each rate caps the total over all workers:

    | Zone | Requests | App limit | Nginx |
    |---|---|---|---|
    | `rb_auth` | `POST /auth/*` | login 10/minute;50/hour, register 5/hour | 20r/m burst 10 (existing) |
    | `rb_mfa` | `POST /auth/mfa` | 10/minute;50/hour | 10r/m burst 10 |
    | `rb_2fa` | `POST /me/2fa/*` | 20/hour shared | 1r/m burst 20 |
    | `rb_reauth` | `POST /me/reauth` | 20/hour | 1r/m burst 20 |
    | `rb_apikey` | `POST`/`DELETE /me/api-key` | none (re-auth) | 1r/m burst 10 |
    | `rb_public` | `GET`/`HEAD /public/decks/<slug>` | 60 per minute | 60r/m burst 60 |

  - `server_tokens off` in both servers.
  - `log_format rb_noquery`: `$remote_addr [$time_iso8601] "$request_method $rb_log_uri $server_protocol"
    $status $body_bytes_sent $request_time "$http_user_agent" request_id=$request_id`; `$rb_log_uri` = `$uri`
    with the share slug of `/riftbound/app/d/` and `/riftbound/api/v1/public/decks/` masked as `:slug` (as
    the app does); never `$request_uri`, `$request`, `$args`, Referer, Cookie or Authorization. Logrotate
    snippet as a comment (daily, `rotate 14`, compress).
  - No `X-Frame-Options`, `X-Content-Type-Options`, `Permissions-Policy` or CSP lines. HSTS
    (`max-age=31536000`, no `includeSubDomains`, no preload) only as a comment with the one-way-door warning.
  - No IPv4 / IPv6 literal (the `[::]` of a commented `listen` aside), no real host name.

S2. `docs/production.md`, in English, for the owner, sections `## 0.` to `## 10.`: 0 prerequisites and open
decisions (domain/DNS, OAuth deferred, manual password recovery, threads/timeout, off-site target + `age`
key, alert webhook, legal texts F12-h, `SPA_CSP=enforce`, HSTS, database roles, the `proxy_pass` rule pending
owner confirmation, `SECRET_KEY` keep or new); 1 DNS + certificate (`certbot certonly --nginx`); 2 firewall
(port 5000 only from the Nginx host, `ufw` example with placeholders); 3 environment file and
`RB_ENV=production` (runbook link); 4 Nginx install, `nginx -t`, reload, checks, rollback; 5 backups and the
restore drill (runbook links); 6 monitoring (runbook links); 7 CSP headless scan (Playwright:
`securitypolicyviolation` events + console `Refused to` lines, the runbook's route list) and the flip,
rollback by unsetting; 8 final checklist (R32 minus OAuth and push); 9 rollback map; 10 first week. Runbook
sections are linked as `` `docs/knowledge/ops-runbook.md` → "<heading>" `` and never copied.

S3. `tests/test_nginx_template.py` checks S1 and S2 (map below); body sizes and bursts are derived from the
code constants and every location path is checked against the Flask URL map.

S4. Docs: `state.md` row, `AGENTS.md` docs tree, F12 `README.md` dated note, runbook pointer,
`conventions.md` and `architecture.md` `proxy_pass` rule.

## Owner answer (2026-12-01, through the planner)

`openspec/specs/spa-hosting/spec.md` and `conventions.md` required "exactly two `proxy_pass` lines". Per
location limits need one `proxy_pass` per location (Nginx does not inherit a handler into another location
and neither `client_max_body_size` nor `proxy_read_timeout` takes a variable). Answer **A**: several
`proxy_pass` lines, all to the one upstream `riftbound_app`, no other target, no static or disk location, no
`proxy_cache`; the test asserts it. The openspec clause is superseded by F12-R5's per-location limits and is
a follow-up for the owner / planner to confirm (openspec not edited); `docs/production.md` lists it as
pending owner confirmation.

## API / data contract

none

## UI

none

## Acceptance criteria

- [x] AC1 S1 template directives, sizes, zones, logs, headers, placeholders: `tests/test_nginx_template.py`
  (`test_http_redirects_to_https_with_301`, `test_tls_settings`, `test_server_tokens_off_in_both_servers`,
  `test_proxy_headers_once_at_server_level`, `test_one_upstream_on_port_5000_with_keepalive`,
  `test_every_proxy_pass_goes_to_the_one_upstream`, `test_service_worker_and_media_locations`,
  `test_default_body_size_is_one_megabyte`, `test_body_size_per_location_matches_the_code`,
  `test_upload_limits_the_template_was_written_for`, `test_default_read_timeout_is_60_seconds`,
  `test_long_admin_routes_get_300_seconds`, `test_only_one_location_raises_the_timeout`, `test_zone_set`,
  `test_zone_rate_burst_and_key`, `test_limit_req_only_at_server_level`, `test_gzip_for_text_types_only`,
  `test_the_app_sets_the_security_headers_not_nginx`, `test_hsts_is_only_a_comment`,
  `test_access_log_has_no_query_string`, `test_share_slugs_are_masked_in_the_access_log`,
  `test_logrotate_snippet_daily_14_days`, `test_no_address_or_real_host_in_the_template`,
  `test_template_keeps_crlf_line_endings`)
- [x] AC2 S2 guide: `test_guide_links_runbook_sections_that_exist`, `test_guide_steps_in_order`,
  `test_guide_has_no_address_or_real_host`; S4 pointer: `test_runbook_points_to_the_guide`
- [x] AC3 Full backend lane green (`venv/bin/pytest`); no frontend change
- [x] AC4 `state.md`, `AGENTS.md`, F12 `README.md`, `ops-runbook.md`, `conventions.md`, `architecture.md`

## Delivery

- One commit; docs + a test. Push and PR only when the owner says so. PR title:
  `docs(ops): production Nginx template and go-live guide (F12 unit f)`.
- Never merge. The owner merges.

## After merge

- Nothing to deploy on the app host (docs + a test; the deploy script reports a docs-only change, no
  restart).
- The owner applies the template on the Nginx host when going live: `docs/production.md`, step 4.

## Follow-ups

- Owner / planner: confirm the superseded "exactly two `proxy_pass`" clause of
  `openspec/specs/spa-hosting/spec.md` and amend it.
- No Nginx was available to run `nginx -t` on the template in this unit; the owner's step 4 runs it.

## Open questions

none
