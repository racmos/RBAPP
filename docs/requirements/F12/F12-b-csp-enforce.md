# F12-b: Content Security Policy enforcing

| Field | Value |
|---|---|
| Phase / unit | F12 / b |
| Branch | `feat/f12b-csp-enforce` (from up-to-date `main`, `e5ad536`) |
| Depends on | F1-g (report-only policy), F12-a (security headers, `flask config check`; deployed 2026-11-30) |
| Size forecast | ~350 authored lines (tests and docs included) |
| Risk | `Risk: item 2` (security headers: a wrong policy breaks the app; mitigated: `report-only` stays the default and nothing changes on the live app until the owner sets `SPA_CSP=enforce`) |
| TDD | ON (strict). Runner: `venv/bin/pytest` (backend). No frontend source change (S5 found no violation) |
| Save as | `docs/requirements/F12/F12-b-csp-enforce.md` |

Scope note (owner, 2026-11-30): OAuth (F9-f/F9-g) is out of the go-live and no push/VAPID code exists;
nothing here prepares for them. D-F12-14: **no CSP report endpoint** (no `report-uri`, no `report-to`);
violations are read in the browser console or by a headless scan.

## Objective

The owner can switch the app's Content Security Policy from report-only to enforcing with one setting
(`SPA_CSP=enforce`) and switch it back by removing it. Enforcing sends the exact policy the app has carried
in report-only mode since F1-g, on the app document and on the inline error pages, so a script, style,
image, font, worker or connection the policy does not allow is blocked by the browser. Until the owner sets
the variable nothing changes.

## Read first

- `AGENTS.md` (SPA hosting, CSRF/Sessions, Security)
- `docs/requirements/F12/README.md` (F12-R21, F12-R22; D-F12-14)
- `docs/requirements/F12/F12-a-app-hardening.md` (S9, S10, S12, S13)
- `app/routes/spa.py`, `app/security.py`, `app/errors.py`, `config.py`, `app/cli/config.py`
- `docs/frontend.md` → "Content Security Policy", `frontend/index.html`, `frontend/pwa-options.ts`

## Scope

In:
- `SPA_CSP=enforce` (F12-R21), the one policy text, the headers per mode on the app document and the
  inline error pages, the `flask config check` finding, a static review of what the app loads (S5), docs.

Out (do not do):
- A CSP report endpoint, `report-uri` or `report-to` (D-F12-14).
- A stricter policy than F1-g's (nonces, hashes, dropping `'unsafe-inline'` styles): a later unit if wanted.
- Changing the default (`report-only` stays the default until the owner flips it on the host).
- Any host change (service environment, Nginx): the owner applies the runbook steps.
- Migrations, new routes, new error codes, new pins, `.env.example` (no new variable: `SPA_CSP` exists).

## Specs

### Policy text

S0. The policy text is the F1-g report-only text, unchanged, byte for byte, defined once
(`app/security.py::APP_CSP_POLICY`):

```
default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; worker-src 'self' blob: data:; connect-src 'self'; frame-ancestors 'self'; base-uri 'self'
```

  - It allows nothing external (no host, no scheme but `data:` / `blob:` where listed, no `*`, no
    `'unsafe-eval'`) and keeps `worker-src 'self' blob: data:` for the ALTCHA worker (F12-R21).

### Setting (F12-R21)

S1. `SPA_CSP` accepts `report-only` (the default when unset or blank), `enforce` and `off`, case and
surrounding spaces ignored as today. Any other value stops the app with
`ConfigError('SPA_CSP must be report-only, enforce or off')` in every environment (the value is never in
the message). The default stays `report-only`: deploying this unit changes no header on the live app.

### Headers per mode

S2. The app document (`/riftbound/app/`, `/riftbound/app/index.html` and every client route that falls back
to `index.html`):

| `SPA_CSP` | `Content-Security-Policy` | `Content-Security-Policy-Report-Only` |
|---|---|---|
| `report-only` (default) | `frame-ancestors 'self'` (F12-a fallback) | the policy (S0) |
| `enforce` | the policy (S0) | absent |
| `off` | `frame-ancestors 'self'` (F12-a fallback) | absent |

  - One header builder: `app/security.py::apply_document_csp(response, *, app_document)`. With `enforce` it sets
    `Content-Security-Policy` to the policy, which already contains `frame-ancestors 'self'`, so
    `apply_security_headers` (F12-a S10, never overwrites) adds no second `Content-Security-Policy`: every
    response carries at most one `Content-Security-Policy` header and never two conflicting policies.
  - `X-Frame-Options: SAMEORIGIN` and the F12-a headers stay on every HTML response in every mode.

S3. The inline error pages (`app/errors.py::html_error_page`: 400 CSRF, 401, 403, 404, 405, 413, 429, 500;
and the SPA's own 404 for a missing file and 503 without a build, `app/routes/spa.py::_spa_error`):
  - `enforce`: `Content-Security-Policy` = the policy (S0), no report-only header (F12-R21 "the standalone
    error pages carry the same policy").
  - `report-only` and `off`: unchanged (only the F12-a `frame-ancestors 'self'`; no report-only header).
  - The page needs nothing the policy forbids: no `<script>`, no inline event handler (`on...=`), no
    `<link>`, `<img>`, `<iframe>`, `<object>`, `<base>`, no `url(...)`, no external URL; its only styling is
    inline `style` attributes, allowed by `style-src 'self' 'unsafe-inline'`; its only link is the
    same-origin `/riftbound/app/` navigation. The 429 page keeps `Retry-After`, the 503 page
    `Cache-Control: no-store`.
  - Every other HTML response (redirects of `legacy_redirects`, Werkzeug's redirect bodies) keeps only the
    F12-a `frame-ancestors 'self'` in every mode. JSON, assets (`assets/*`, `sw.js`, `workbox-*.js`,
    `manifest.webmanifest`, icons) and media get no CSP in any mode.

### `flask config check` (F12-a S12/S13)

S4. The `SPA_CSP` finding (production only, as in F12-a): `report-only` → `OK   SPA_CSP`, `enforce` →
`OK   SPA_CSP`, `off` → `WARN SPA_CSP is off in production`; an invalid value → `FAIL SPA_CSP must be
report-only, enforce or off` and the other checks are not run.
  - Correction of the unit brief (owner answer 2026-11-30, Q1 option A): the brief said "WARN `SPA_CSP is
    report-only` stays"; no such WARN exists (F12-a S12 has only the `off` WARN) and none is added.

### What the app loads (S5 findings, static review 2026-11-30)

S5. Reviewed `frontend/index.html`, `frontend/pwa-options.ts`, `frontend/scripts/check-dist.mjs`,
`frontend/src` and the deployed build of `main` `e5ad536` (`frontend/dist`: `index.html`, 138 assets,
`sw.js`, `workbox-*.js`). No directive is violated by our code; nothing is fixed and the policy is not
loosened. Findings, each covered by the directive named:

| # | What | Directive | Verdict |
|---|---|---|---|
| F1 | `index.html` inline `<style>` (background before CSS loads; Vite rewrites it with lightningcss) | `style-src 'unsafe-inline'` | allowed (kept on purpose, D18) |
| F2 | No inline `<script>`, no `on...=` handler in `index.html`; the build has only `<script type="module" src=...>` and `modulepreload` links, all same origin | `script-src 'self'` | OK; pinned by a test on the source `index.html` |
| F3 | Service worker registered from a module (`injectRegister: false`, no inline register script); `sw.js` and its `importScripts('workbox-*.js')` are same origin; the worker's own fetches are not governed by the document policy | `worker-src 'self'` | OK; `injectRegister: false` pinned by a test |
| F4 | `<link rel="manifest">` same origin | `manifest-src` → `default-src 'self'` | OK |
| F5 | Favicons, apple-touch icon, card / product images (`/riftbound/media/...`), avatars (`/riftbound/api/v1/users/<id>/avatar`) | `img-src 'self'` | OK |
| F6 | Small Vite assets inlined as `data:` URLs; the 2FA QR code is an SVG `data:` URI; avatar and image-upload previews are `blob:` URLs | `img-src data: blob:` | OK |
| F7 | Fonts: Fontsource `woff2` files bundled under `assets/` (no third-party fonts, `check:dist` refuses Google Fonts); no `data:` font in any CSS | `font-src 'self'` | OK |
| F8 | ALTCHA widget: a Web Worker from a `blob:` URL with a `data:text/javascript` fallback | `worker-src blob: data:` | OK (F12-R21) |
| F9 | ALTCHA injects a `<style id="__altcha-css">` element and Svelte templates use `innerHTML` of its own markup; React sets `style` attributes | `style-src 'unsafe-inline'` | allowed |
| F10 | API calls through `api/client.ts` to `/riftbound/api/v1` only; no `fetch` to another origin | `connect-src 'self'` | OK |
| F11 | No `eval`, `new Function`, WebAssembly or `adoptedStyleSheets` in the build | `script-src` without `'unsafe-eval'` | OK |
| F12 | `https://` strings in the bundles are only error-message links (react.dev, svelte.dev, reactrouter.com, altcha.org footer `<a>`) and XML namespaces; never loaded | — | OK |
| F13 | CSV export and recovery-code downloads are `blob:` URLs on `<a download>` (navigation, not a fetch) | none applies | OK |
| F14 | No `<base>` element | `base-uri 'self'` | OK |

  - Residual risk: a third-party script added later (analytics, a CDN font) is blocked under `enforce`;
    `docs/frontend.md` says so. The owner's headless scan of the live report-only policy (2026-11-30, 20
    admin/user routes at 1280 and 390 px, `/login`, `/register`, a public deck) found 0 violations.

### Docs

S6. `AGENTS.md` (SPA hosting, kill switches), `docs/frontend.md` ("Content Security Policy"),
`docs/api.md` ("Response headers"), `docs/knowledge/ops-runbook.md` ("Content Security Policy enforcing
(F12-b)": flip, check, roll back, the routes to visit) and `docs/knowledge/state.md` (row "F12-b CSP
enforce": implemented, not deployed).

## API / data contract

No endpoint, migration or model change. Headers only (S2, S3). `SPA_CSP` gains the value `enforce`.

## UI

none

## Acceptance criteria

- [ ] AC1 `tests/test_csp_enforce.py`: setting values and the error text (S1), headers per mode on the
  document, assets, JSON, redirects (S0, S2), error pages under `enforce` and unchanged under
  `report-only` (S3), config check findings (S4), the `index.html` / `pwa-options.ts` guards (S5)
- [ ] AC2 `tests/test_hardening_config_check.py`: the unparsable-value line reads the new message (S1)
- [ ] AC3 Full backend lane green (`venv/bin/pytest`), bandit `-r app/ -ll` clean
- [ ] AC4 Docs of S6 updated

## Delivery

- Conventional Commits; one commit for the requirement and one for the unit.
- Push and PR only when the owner says so. PR title: `feat(security): CSP enforcing switch (F12 unit b)`.
- Never merge. The owner merges.

## After merge (owner)

- Deploy: `git pull` + `flask config check` (no FAIL) + restart. No migration, no frontend build, no new
  pin, no new variable. The default stays `report-only`: no header changes on the live app.
- Enforcing is a later, separate switch (`docs/knowledge/ops-runbook.md` → "Content Security Policy
  enforcing (F12-b)"): `SPA_CSP=enforce` in the service environment, restart, scan the routes listed there.
  Rollback: remove the line (back to `report-only`) and restart; `SPA_CSP=off` drops the policy entirely.

## Open questions

none

## Log

- 2026-11-30: written with the implementation (agent). Owner answers to two brief/code conflicts:
  Q1 option A (S4: no report-only WARN exists; none added); Q2 option A (S3: with `enforce` the app document
  and both inline error pages carry the full policy, every other HTML response keeps `frame-ancestors
  'self'`; in `report-only` / `off` the error pages are unchanged).
