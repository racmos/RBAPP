# Frontend (new app) - build, hosting and deploy

The new app is a React single-page app built from `frontend/` (Vite). Flask serves the
build itself at `/riftbound/app/` (blueprint `spa_bp`, `app/routes/spa.py`). The old Jinja web
was retired (PR 3/3 of its retirement): `/`, `/riftbound/` and the old page URLs answer a 302 to the
app (`app/routes/redirects.py`, see AGENTS.md → "Old URLs").

## Build

Node 24 (see `.nvmrc`) and npm are needed on the machine that builds, never to run the
Python tests.

```bash
cd frontend
npm ci
npm run build        # writes frontend/dist/
```

## FRONTEND_DIST

`FRONTEND_DIST` is the directory Flask serves (default `<project>/frontend/dist`; blank
counts as unset). It is read on every request, so a new build is picked up without a
restart. Set it in the environment file only when the build lives elsewhere, for example
`FRONTEND_DIST=/srv/riftbound/frontend-dist`.

## What Flask does with it

| Request                                                        | Answer                                           |
| -------------------------------------------------------------- | ------------------------------------------------ |
| `/riftbound/app`                                               | redirect to `/riftbound/app/`                    |
| `/riftbound/app/`                                              | `index.html`, `Cache-Control: no-cache`          |
| `/riftbound/app/assets/<hashed file>`                          | the file, `public, max-age=31536000, immutable`  |
| `/riftbound/app/sw.js`, `workbox-*.js`, `manifest.webmanifest` | the file, `no-cache`, ETag (304 on revalidation) |
| `/riftbound/app/account/interface` (no file extension)         | `index.html` (a client-side route)               |
| `/riftbound/app/assets/missing.js` (extension, no such file)   | 404, never `index.html`                          |
| any path when `FRONTEND_DIST` has no `index.html`              | 503 with the build command                       |

Every response carries `X-Content-Type-Options: nosniff` and
`Referrer-Policy: strict-origin-when-cross-origin` (the CSRF Referer check needs that
policy). No response sets a cookie: the CSRF token comes from
`GET /riftbound/api/v1/auth/session`, never from the HTML. `manifest.webmanifest` is sent
as `application/manifest+json`.

Errors under `/riftbound/app/` (404 for a missing file, 503 without a build) are JSON for
clients that ask for it (`Accept: application/json` or `*/*`, which is what `fetch`
sends) and a minimal inline HTML page otherwise.

## Content Security Policy

One policy (`app/security.py::APP_CSP_POLICY`, written in F1-g and unchanged by F12-b), byte for byte:

```
default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; worker-src 'self' blob: data:; connect-src 'self'; frame-ancestors 'self'; base-uri 'self'
```

It allows nothing external (no other host, no CDN, no third-party font or script, no `'unsafe-eval'`).
Inline styles are allowed (the `<style>` of `index.html`, the ALTCHA widget's injected `<style>`, React
`style` attributes, the inline error pages); `data:` / `blob:` images (inlined Vite assets, the 2FA QR
code, upload previews) and the ALTCHA worker (`blob:`, `data:` fallback) are allowed. `SPA_CSP` decides
where it goes (`app/security.py::apply_document_csp` is the one place that sets it):

| `SPA_CSP` | App document (`/riftbound/app/`, `index.html`, every client route) | Inline error pages (404, 429, 503 without a build, ...) |
|---|---|---|
| `report-only` (default, unset) | `Content-Security-Policy-Report-Only: <policy>` | no policy |
| `enforce` (F12-b) | `Content-Security-Policy: <policy>` | `Content-Security-Policy: <policy>` |
| `off` | no policy | no policy |

Every HTML response that does not carry the enforcing policy (redirects, and every page in `report-only` /
`off`) still gets `Content-Security-Policy: frame-ancestors 'self'` from the F12-a security headers; the
enforcing policy already contains `frame-ancestors 'self'`, so a response never carries two
`Content-Security-Policy` headers. Nothing else gets a CSP: not `assets/*`, `sw.js`, `workbox-*.js`,
`manifest.webmanifest`, the icons, the media files or the API. Any other `SPA_CSP` value stops the app at
start with `ConfigError` ("SPA_CSP must be report-only, enforce or off"), in every environment.

- **Report-only (the default).** The browser evaluates the policy and reports what it would block, but
  blocks nothing. Each violation is a console line that starts with `[Report Only]` and names the
  directive and the blocked URL.
- **Enforcing.** The browser blocks what the policy does not allow; each block is a console error
  "Refused to load / execute / apply ... because it violates the following Content Security Policy
  directive". Switch, check and roll back: `docs/knowledge/ops-runbook.md` → "Content Security Policy
  enforcing (F12-b)".
- **No report endpoint** (D-F12-14): no `report-uri` / `report-to`; violations are read in the browser
  console or by a headless scan of the routes listed in the runbook.
- **Turning it off.** `SPA_CSP=off` and restart: only the `frame-ancestors 'self'` header remains.
- **Rules for frontend code** (they keep the app working under `enforce`): no inline `<script>` and no
  inline event handler (`onclick=`...) in `index.html` (guarded by `tests/test_csp_enforce.py`), the
  service worker registered from a module (`injectRegister: false`), no `eval` / `new Function`, no asset,
  font, image or API call from another origin, no `<base>`. A new third-party script, font or image host
  would be blocked under `enforce`: it needs a policy change in `app/security.py` with its test and a line
  in the F12-b requirement, never a silent loosening. The F12-b review of what the app loads is the
  findings table of `docs/requirements/F12/F12-b-csp-enforce.md` (S5).

## Deploy

Pick one:

1. **Build on the server** (Node 24 installed there): update the working tree, then
   `cd frontend && npm ci && npm run build`.
2. **Unpack the CI artifact**: the `frontend` job of GitHub Actions uploads the build as
   `frontend-dist` (kept 7 days). Download it and unpack it into `FRONTEND_DIST`.

No service restart is needed for the frontend alone. Restart is still needed when
Python code or migrations changed (see [migrations.md](migrations.md)).

The build empties its output directory first, so `/riftbound/app/` answers 503 for the
few seconds a rebuild takes. To avoid that, build into a temporary directory and swap it
in with a `mv` (atomic rename). This is optional in F1 and becomes the standard
procedure in the deploy-tooling phase (F12).

## Nginx

Nginx needs no change in F1: `/riftbound/` already proxies to Flask, so
`/riftbound/app/` is covered. Optional hardening notes live in [nginx_config](nginx_config).

## Rollout order and smoke checklist

1. Merge the PR and update the working tree.
2. `cd frontend && npm ci && npm run build` (once the frontend toolchain unit is merged).
3. Restart the service (needed for the Python change that registers `spa_bp`).
4. Smoke test over HTTPS:
   - `/riftbound/app/` loads;
   - a deep link such as `/riftbound/app/account/interface` reloads correctly;
   - `/riftbound/app` redirects to `/riftbound/app/`;
   - `/riftbound/app/assets/missing.js` is a 404, not the app shell;
   - `/` and `/riftbound/` redirect to `/riftbound/app/` and `/riftbound/api/v1/health` works;
   - the pending manual checks of the foundation phase (F0) pass.

## Sign-in, sessions and CSRF (what the app does)

The app signs in through the JSON API; the session cookie is the only session (the Jinja pages that
shared it are gone). An old bookmark of `/riftbound/login?next=...` lands on the app's login screen with
the same safe `next`.

- **Boot.** The app calls `GET /riftbound/api/v1/auth/session` before rendering any
  guarded route and shows a loading state meanwhile, so a signed-in user never sees the
  login form. The answer (`authenticated`, `user`, `prefs`) is the TanStack Query entry
  `['session']`; it is refetched whenever the window regains focus, so a logout done in
  another tab is noticed.
- **CSRF token.** It comes from `/auth/session`, is held in a module variable only and is
  never written to `localStorage`, `sessionStorage` or a cookie. Every POST, PATCH, PUT
  and DELETE sends it as `X-CSRFToken`. If the server answers `400` with
  `code: "csrf_invalid"`, the client refetches the session and repeats the request once;
  a second failure is shown as an error.
- **Login.** `POST /auth/login` with `{username, password, remember}` ("Remember me" is
  checked by default; the server then sets a 30-day `remember_token`). On success the app
  refetches the session and goes to `next` or home. `next` is an absolute path such as
  `/riftbound/app/account/interface`; `safeNext` accepts only paths under `/riftbound/`
  (paths under `/riftbound/app/` stay in the router, others are a full page load) and sends
  anything else home. An account with two-factor authentication on answers
  `{mfa_required: true, methods}` instead and no session exists until `POST /auth/mfa`
  (`completeMfa`) gets a code (F9-e): the login page then goes (`replace`) to `/login/2fa`
  with the same `next` and does not read the session.
- **Two-step verification (F9-j).** `/login/2fa` (`src/auth/MfaPage.tsx`, lazy, inside
  `AuthLayout` under `requireAnon`) reads `GET /auth/session` once on arrival (`fetchSession`
  keeps `mfa_pending: true` only when the server sends it); without a pending step it goes back
  to `/login` with the same `next`. The "Code" field is `inputmode="numeric"`,
  `autocomplete="one-time-code"`, focused; "Use a recovery code" switches to "Recovery code"
  (`autocomplete="off"`) and back. "Verify" posts `POST /auth/mfa` (`{code}` or
  `{recovery_code}`): a success refetches the session and goes to `next` by the `safeNext` rule
  (a used recovery code toasts how many are left, `auth:mfa.codesLeft_one/_other`);
  `mfa_invalid` stays on the field (focused); `mfa_expired` goes back to `/login` with the
  translated reason in the navigation state (the login page shows it as its `FormAlert`); 429
  (`locked`, `rate_limited`) runs the login countdown with the button disabled; offline the
  button is disabled with "You are offline. Connect to verify the code."
- **Expired session.** A `401` from any call other than login, logout or `/auth/mfa`
  (`AUTH_ANSWER_PATHS` in `api/client.ts`) clears the query
  cache, the "was signed in" hint and the CSRF token, and goes to
  `/login?next=<where you were>`.
- **Rate limits.** A `429` shows a countdown taken from `Retry-After` (or
  `params.retry_after`), keeps the submit button disabled until it ends and announces the
  start and the end politely.
- **Register.** The page loads `/meta/config` and `/auth/captcha`. With provider `none`, or a
  null challenge, there is no widget and no `altcha` field. Otherwise the ALTCHA widget
  (npm `altcha` 2.3.0, the same version as the Python pin in `requirements.txt`; a pytest
  contract checks it) is loaded only on this route and the solved payload is sent as
  `altcha`. A payload is single use and is consumed before the duplicate check, so after
  any failed attempt the page fetches a new challenge and remounts the widget.
- **Logout.** `POST /auth/logout`. A `200` and a `401` (already signed out) both clear the
  cache and the hint and go to `/login`; any other
  failure keeps the user signed in and shows an error toast.

## Language, formats and error codes

**English only** (owner feedback S21, 2026-10-30). The app has one catalog,
`frontend/src/i18n/locales/en/<namespace>.json`, bundled (no translation requests at run time)
and typed: a missing key fails `npm run typecheck`. There is no Spanish catalog, no ES/EN toggle
(login screen, topbar, "More" sheet), no language setting in `/account/interface`, no language
detection (`navigator.languages`, `rb_lang`) and no language in the `rb_prefs_v1` mirror;
`createI18n()` always starts in `en` and `<html lang>` is always `en`. The backend has no `lang`
preference since F11-f (`rbprf_lang` dropped, see `docs/api.md`); the app never sends it and a
stray `lang` from an older server changes nothing.

What was removed: `locales/es/*`, `LanguageToggle`, `AccountLanguageToggle`,
`i18n/resolveLang.ts` (`resolveLang`, `storeLang`, `initialLang`...), the `Lang` type and every
`lang` prop, the `lang` field of the front-end `Prefs` and `setLanguage` of `usePrefs`, and the
ES/EN parity test (`i18n/parity.ts`).

**Catalog test.** `src/i18n/catalogCheck.test.ts` (`checkCatalog` in `catalogCheck.ts`) checks
that English is the only bundled language with every namespace, that no string is empty, that
every plural group has the forms English needs (`_one`, `_other`) and none it never uses (a
`_many` is a Spanish leftover), and that no string has Spanish-only characters (`á é í ó ú ñ ¿
¡`). `src/i18n/englishOnly.test.tsx` checks the screens: no language control anywhere, an
stray `lang: 'es'` in the session still gives English, `PATCH /me/prefs` never carries `lang`.
Tests are written in English and query the English texts.

**Formats.** `src/lib/format.ts` is the only formatter and uses one locale, `LOCALE = 'en-GB'`:
money is English numbers with the euro after the value (`1,061.52 €`), numbers group with a
comma (`1,234,567`), dates are medium English dates in UTC (`5 Oct 2026`), date and time
`5 Oct 2026, 08:00`, percentages one decimal with the sign (`+10.0%`, `-3.1%`, `0.0%`). The
price chart axis uses the same locale. None of them takes a language argument.

Server errors are translated by `code` (`translateError` in `src/i18n/translateError.ts`):
`errors:code.<code>` with the `params` interpolated, then the API `message`, then
`errors:status.<http status>`, then `errors:unknown`. Field errors in `details[]` use
`errors:validation.<field>.<code>`, then `errors:validation.<code>`, then the detail
`message`.

### How to add an error code

1. Add the value to `ErrorCode` in `app/api/error_codes.py` (a field-level code goes to
   `DetailCode`) and return it from the endpoint (`fail(..., code=ErrorCode.X)`).
2. Add `code.<value>` to `frontend/src/i18n/locales/en/errors.json` (for a field-level code,
   `validation.<value>`).
3. Add a test that the catalog has the entry (`tests/test_error_catalogs.py` covers every
   `ErrorCode`).

An older server may answer without codes: `deriveCode` in `src/api/errors.ts` maps the
F0 bodies (401 login, 409 duplicates, 429) so the screens still work.

## App shell, navigation and preferences (unit e)

**Shell anatomy.** Signed-in routes render inside `src/shell/AppShell.tsx`: a skip link
(first tab stop), the sticky `Topbar` (64 px, 56 px below `sm`), one `main`
(content capped at `--maxw`, `--maxw-wide` from `2xl`) and, below 860 px, the `BottomNav`
(Home, Cards, Collection, Decks and "More", which opens a native `<dialog>` sheet).
The top or the bottom navigation is *mounted* by `useMediaQuery(up('md'))`, not hidden, and
`main` carries `data-botnav` (bottom padding) only while the bottom navigation exists.
Pages sit under a pathless route with `ShellError` as its `errorElement`, so a page that
throws keeps the topbar; its retry resets the failed queries and renders the page again.
Unknown paths render `NotFound` inside the shell.

**Content width.** `main` caps the content at `--maxw` (1280 px) and at `--maxw-wide` from `2xl`.
A page whose table needs the room marks its root `data-width="wide"` and gets `--maxw-wide` from
`xl` (1240 px) through `.content:has([data-width='wide'])`; the topbar bar follows it so the edges
line up. The collection desktop page and the card table view do (owner feedback S22, S24 q).

**Topbar widths.** From `md` the topbar navigation shows icons only, each link keeping its text
as its accessible name (visually hidden) and as a `title` tooltip; the texts appear from `2xl`.
Logout and the install entry are icons with a name and a tooltip at every width; the username
appears from `xl`, next to the global card search. The navigation and the account area never
shrink (`flex: none`), only the search does, so nothing overlaps or wraps at 1240, 1440 or
1920 px (owner feedback S18 f).

**Navigation registry.** `src/shell/navRegistry.ts` is the one list behind the topbar, the
bottom navigation, the sheet and the home hub. Every entry has a `status`:
`spa` (a router link, `to` is a path under the basename) or `planned` (never rendered).
`placements` says where it appears (`top`, `bottom`, `hub`, `more`); `adminOnly` hides it from
non-admins (UX only, the server still enforces). A new module adds its route in
`src/app/routes.tsx`, its entry here and its label in `nav.json`.

| Placement | Entries (in order) |
|-----------|--------------------|
| `top` | Home, Cards, Decks, Collection, Products, Locations, Admin (admins only) |
| `bottom` | Home, Cards, Decks, Collection (plus the "More" button) |
| `hub` | Cards, Decks, Collection, Products, Locations, Profile, Admin (admins only) |
| `more` | Interface; Cards, Decks, Collection, Products, Locations, Profile; Admin (admins only) |

The order of the seven main entries is the owner's (2026-12-02): Home, Cards, Decks, Collection,
Products, Locations, Admin. `shell/navRegistry.test.tsx` pins every placement and
`shell/navOrder.test.tsx` the rendered topbar, bottom navigation and "More" sheet for an admin and a
user.

`events`, `sales` and `stats` are `planned`. The Cardmarket tools live in the admin area
(`/admin/cardmarket`), not in the main navigation.

**No links to the old web** (PR 2/3 of the Jinja retirement). Nothing in the app links to a
Jinja page: there is no `legacy` nav status, no `legacyHref` and no "Classic version" link.
`src/test/no-legacy-links.test.ts` scans every non-test `.ts`, `.tsx` and `.json` file of
`src/` and fails on `/riftbound/set`, `/riftbound/card`, `/riftbound/collection`,
`/riftbound/deck`, `/riftbound/profile`, `/riftbound/price`, `legacyHref` or a quoted bare
`/riftbound/` (allowed only in `auth/safeNext.ts`, which validates `next`). The app names only
`/riftbound/api`, `/riftbound/app`, `/riftbound/media` and `/riftbound/static`. `safeNext`
still sends a `next` outside `/riftbound/app` to a full page load (`lib/navigateDocument.ts`); since
PR 3/3 such a page is one of the 302 redirects back into the app. Flask no longer serves
`/riftbound/static/` at all (the PWA keeps it in its navigation denylist, harmless).

**Preferences.** The app uses four interface values (`density`, `accent`, `bg_intensity`,
`collection_view`; `null` is Auto) plus `playset_size`, the five keys of the server prefs (no
`lang`: English only, see "Language, formats and error codes"). `src/prefs/`:

- `bootstrap.ts` runs before React renders: it reads the `rb_prefs_v1` mirror (corrupt or
  out-of-domain values are dropped), resolves Auto for the viewport and writes
  `data-accent`, `data-density` (absent for regular), `lang="en"` and the background variables
  to `<html>`. Auto means compact density and grid view below 860 px, regular and table above;
  accent orange; background 100.
- `PrefsProvider` keeps `<html>` in step with the session query, re-resolves Auto when the
  viewport crosses 860 px and copies the server prefs into the mirror (without `lang`).
- `sync.ts` saves optimistically: the change is written to the session cache at once, one
  PATCH is in flight at a time, each request carries only the changed fields (`null` for
  Auto), the slider waits 400 ms (and flushes on pointerup, blur and pagehide), and a failure
  restores the previous value with an error toast and a "Retry" action.

**Account area (F9-i).** `/account/*` is one lazy route, `src/account/AccountLayout.tsx`, inside
the signed-in shell: `/account` redirects (loader) to `/account/profile`, the sections are its
children and an unknown `/account/<x>` falls through to the shell's NotFound. The topbar account
link (avatar and name) points to `/account`. The sections are one list, `src/account/sections.ts`
(`profile`, `security`, `api`, `interface`; F9-j S1). Below 1240 px each
section's `AccountHeader` (`src/account/AccountNav.tsx`) renders its `h1` and, right under it, a
horizontally scrollable row of tabs; from 1240 px the layout mounts a sticky 264 px sidebar
(`AccountSidebar`: avatar 42 px, display name or username, `@username`, the section links). Both
are `nav` landmarks named "Account sections" with `aria-current="page"`; only one exists at a
time (mounted by viewport). Strings of the area live in the `account` namespace
(`locales/en/account.json`); the older `prefs:profile.*` strings stay where they are. The nav
registry keeps its `profile` and `interface` entries.

`/account/interface` (`src/account/InterfacePage.tsx`) edits the four interface values and the
playset size; at 1240 px and above a
live preview sits beside the controls.

**Profile.** `/account/profile` (`src/account/ProfilePage.tsx`; F9-i) shows three cards (the
Password card moved to Security in F9-j): below 860 px one column (Identity, Details, Email),
from 860 px two columns (Identity + Details | Email), from 1600 px three (Identity | Details |
Email; the first column's wrapper turns `display: contents`). The Identity and Details cards read `GET /me`
(`meQuery`, key `['me']`, `src/account/queries.ts`): while it loads they are `Skeleton` cards, a
failure is an `ErrorState` with Retry (the section navigation and the email/password cards
stay). A saved change goes through `applyUserChange`, which writes the session user and the
cached `GET /me`, so the topbar, the home hub and the sidebar follow at once.

- **Identity**: avatar 80 px (photo or initials of the display name or username), name,
  `@username`, "Member since" (`formatDate`), "Change photo" and, with a photo, "Remove photo"
  (`src/account/AvatarUpload.tsx`). The file picker accepts JPEG, PNG, WebP and GIF; a file over
  5 MB is refused in the browser with the `file_too_large` text and nothing is sent. Otherwise a
  `Modal` "New profile photo" previews it from an object URL in a 160 px circle (`object-fit:
  cover`, the server's centre crop); "Use this photo" posts it (`uploadAvatar`, multipart through
  `request()`), toasts and closes; `image_invalid`, `file_too_large` and 429 show inside the modal,
  which stays open. The object URL is revoked whenever the modal closes and focus returns to
  "Change photo". "Remove photo" asks with a `ConfirmDialog`, then `deleteAvatar`.
- **Details** (`src/account/DetailsForm.tsx`): display name, bio (textarea with a "{{count}} of
  240 characters" hint tied by `aria-describedby`), country (`Select`, "Not set" plus the
  `/meta/config` `countries` labelled by `Intl.DisplayNames(['en'], {type: 'region'})`, sorted by
  label, the code when there is no name; query `metaConfigQuery`) and city. "Save details" is
  enabled only when a trimmed value differs and sends only those fields to `PATCH /me` (`""`
  clears one). Client checks mirror the server limits (40, 240, 80 characters, counted as code
  points) with the `errors:validation.*` texts; server `details` land on their fields; focus goes
  to the first invalid field.
- **Email** (`PATCH /me/account`, `prefs:profile.email.*`): sends only `{email}` and stays
  disabled while the value is unchanged; emptied with an e-mail on file, the button becomes
  "Remove email", which asks with a `ConfirmDialog` and sends `{email: null}`; without an e-mail
  on file the card says "No email on file." above the field (which is optional).
A success writes the returned user into the `['session']` cache and toasts. `email_taken` lands
on the email field (focused), server `details` on their fields, a 429 starts the shared retry
countdown of the login screen (every save button disabled), anything else is a `FormAlert`. Offline (`useOffline`) `GET /me` is not requested: the
cards show the session identity and the cached details (empty when there is none), every input
and button disabled.

**Re-authentication (F9-j S2, S3).** `AccountLayout` wraps the sections in
`src/account/reauth/ReauthProvider.tsx`; `useReauth()` returns `withReauth(action)`
(`reauth/withReauth.ts`): it runs the action and, when it answers 403 `reauth_required`, opens
`ReauthDialog` ("Confirm it's you") with the `params.methods` it can offer (`password` first, then
`totp`; a link switches between them; OAuth comes with F9-g). After `POST /me/reauth` succeeds the
action runs **once more** and its result is returned; Cancel rejects with `ReauthCancelled`, which
callers ignore (no toast); a second `reauth_required` is an error toast (no loop). In the dialog
`current_password_incorrect` / `mfa_invalid` stay on the field and a 429 runs the countdown.
Every 2FA, set-password and API key write goes through it.

**Security.** `/account/security` (`src/account/SecurityPage.tsx`, `SecurityPage.module.css`):
below 860 px one column (Password, Two-factor, Devices); from 860 px Password | Two-factor with
Devices full width below; from 1240 px Password and Two-factor stacked | Devices; from 1600 px
three columns (CSS grid areas). Password and Two-factor read `GET /me` (skeleton, `ErrorState`
with Retry); Devices read `GET /me/sessions` (`sessionsQuery`, key `['me', 'sessions']`, so
invalidating `['me']` refreshes both).

- **Password** (`PasswordCard.tsx`, the F9-i form moved here with its `prefs:profile.password.*`
  strings): with `has_password` current + new + confirm and the note "Changing your password
  signs out your other devices."; without one "Set a password" (new + confirm) sends
  `{password}` through `withReauth`, toasts "Password set.". Both refetch `GET /me` and the
  devices.
- **Two-factor** (`MfaCard.tsx`): "not available on this server" without a key; Off badge +
  "Turn on"; On badge + "Recovery codes left: N" (gold at 3 or fewer) + "New recovery codes" +
  "Turn off". "Turn on" calls `withReauth(setupMfa)` and opens `MfaWizard.tsx` (`Modal`, "Step N
  of 3", focus on each step's heading): 1. the QR `<img>` (220 px, alt "QR code for your
  authenticator app", `aria-describedby` the key grouped by 4, "Copy key"); 2. the code
  (`CodeInput.tsx`: numeric, one-time-code, 6) → `withReauth(enableMfa)`, `mfa_invalid` on the
  field, "Back"; 3. `RecoveryCodes.tsx`: the ten codes, "Copy codes", "Download"
  (`rift-manager-recovery-codes.txt`, one per line, a Blob URL revoked right after) and "I saved
  these codes somewhere safe", which alone enables "Done"; until it is checked the dialog cannot
  be dismissed (`Modal dismissible={false}`: Escape, backdrop, cancel and the close button do
  nothing). Done toasts, refetches `GET /me` and the devices and drops the codes. "Turn off" asks
  for a code (TOTP or recovery) and sends `withReauth(disableMfa)`; "New recovery codes" asks
  with a `ConfirmDialog`, then shows the codes in their own locked `Modal`.
- **Devices** (`SessionsCard.tsx`): cards below 860 px, a `TableScroll` table from 860 px
  (hidden caption "Signed-in devices"; Device, Method, Network, Last active, Signed in,
  Actions). "This device" and "2FA" badges, "Network <prefix>", "Last active" relative under 7
  days (`formatRelative` in `lib/format.ts`), "Stays signed in until" for remembered sessions.
  "Sign out" on another device asks, then `DELETE /me/sessions/<id>` (a 404 refreshes silently);
  on this device it is the logout flow (`useLogout`). "Sign out all other devices" (only with
  others) asks, then `DELETE /me/sessions` and toasts the count (`_one` / `_other`).

**API.** `/account/api` (`src/account/ApiPage.tsx`): the "API key" card (`apiKeyQuery`, key
`['me', 'api-key']`) shows "You have no API key." + "Create key", or "Key <prefix>…", the dates
and "Replace key" / "Revoke key" (both behind a `ConfirmDialog`). Create and replace go through
`withReauth(createApiKey)`; the new key appears once in "Your new API key" (read-only monospace
field, "Copy key", the warning) and leaves the component state when it closes. Revoke toasts "API
key revoked.". The "Example" card shows `curl -H "Authorization: Bearer rb_live_<your key>"
<window.location.origin>/riftbound/api/v1/collection` with "Copy" (a placeholder, never the
key); it sits under the key card and beside it from 1600 px.

Copy buttons go through `account/copy.ts` (`navigator.clipboard`, then "Copied." through
`announce()`; a refusal is an error toast). Offline (S16) Security and API keep the cached data,
show "You need a connection to make changes." and disable every server action (copying the
example stays possible). Keys, secrets and recovery codes are never put in web storage or the
query cache.

**Avatar primitive.** `components/ui/Avatar.tsx` takes an optional `src` (`avatar_url`) and asks
for the 64 px file (`&size=64`) up to 64 px and the 256 px file above; the `<img>` has the `label`
as `alt` (or `""`, wrapper hidden, when it is decoration) and the initials come back when the image
fails to load. The topbar, the home hub, the account sidebar and the identity card pass
`avatar_url`.

**Register.** The e-mail is optional (D-F9-1): "Email (optional)" with a hint, an empty value
passes the client check and is left out of the body; a non-empty one keeps the checks.

**How to add a catalog namespace.** Create `locales/en/<ns>.json`, import it in
`src/i18n/resources.ts`, add the name to `NAMESPACES` and to the `en` resources, and call
`useTranslation('<ns>')`. English types the keys; the catalog test covers the new namespace.

**Development.** `/riftbound/app/_kitchen` shows every primitive; the route exists only in
`npm run dev` (the production table has no `/_kitchen`).

**How to add an admin page.** Add its entry to `src/admin/adminNav.ts` (`{id, to, labelKey}`),
create the page next to `AdminLayout.tsx`, add the child route under `/admin` in
`src/app/routes.tsx` (inside the shell, guarded by `requireAdmin`), and put its strings in the
`admin` namespace. The nav (`NavLink` at ≥ 1240 px, `Select` below) and the mobile hint come
from `AdminLayout`; the page only renders its `PageHeader` and content. The desktop nav is a
`SidePanel` (`admin-nav`, "Hide menu"); the persistent editor or detail panels of sets, products
and Riot changes at ≥ 1600 px are `SidePanel`s too (`admin-sets-editor`, `admin-products-editor`,
`admin-changes-detail`), in a grid column sized `auto`. The Riot changes status filter shows its
label ("Status") and the set and field selects are labelled "Set" and "Field" (S24).

**Products admin (F14-d).** `/admin/products` (`src/admin/ProductsAdminPage.tsx`, nav entry
`products`) lists `GET /admin/products` with its filters in the URL (`q`, repeated `kind`,
`hidden` and `listed` = `yes` | `no`, `no_set`, `no_image`, `per_page`, `page`); the previous
page stays on screen while the next one loads. ≥ 860 px a table (40 px image or the `gift`
placeholder, name, kind, set, price, listed, hidden, updated) with a side drawer editor, a
persistent panel at ≥ 1600 px; below 860 px cards and a bottom sheet. `ProductEditor` sends
only what changed to `PATCH /admin/products/<id>`: the "automatic" kind is `kind: null`, the
"automatic" set is `set_id: "auto"`, "no set" is `set_id: null`; a locked kind or set shows
the "Set by hand" badge. The image goes to `POST .../image` as multipart `file`. Kind labels
live in the `products` namespace (`products:kind.<kind>`, F14-e adds the rest).

**Images admin (F13-h).** `/admin/images` (`src/admin/images/`, nav entry `images` after
Products) lists the cards (`GET /admin/cards`) or products (`GET /admin/products`) without a usable
image, tabs `Cards | Products` in the URL (`?tab=products`; the tabs show the `missing` counters of
`GET /admin/images/summary`). Filters in the URL: `q`, `set` (cards) or `kind` (products),
`per_page` 50/100/200, `page`, and `files=off` for the switch "Include files missing on disk" off
(the request sends `image=empty`; on, the default, `image=missing`). ≥ 860 px a table (48 px
thumbnail or placeholder with a "No image" / "File missing" badge, name, code or kind, set, "Choose
file"); below 860 px a list of cards. Each row takes a dropped image too. `UploadDialog` previews the
picked file (object URL, name, size, the limits) and refuses a non-image or a file over 10 MB before
sending; Upload sends it once through `uploadImage.ts::sendImage`, the row shows the new thumbnail at
once (the list query is marked stale, the row leaves at the next refetch) and the toast
`Image saved for <name>: <file>, <w> × <h> px, <size>.` (10 s) offers Undo (`POST
/admin/images/undo`); when it goes away without Undo its `onExpire` (`toastStore`, new) calls
`POST /admin/images/finalize` with the replaced file. "Upload several images" (`BulkUploadDialog`)
takes up to 50 files, matches each by its name stem (`matchFiles.ts`, pure: `ogn_66`, `OGN-66`,
`plat_sfd189`, case-insensitive, `-` = `_`; products by id) after looking the keys up on the API,
shows `file → target` with Ready / No match / Several matches / Too large / Not an image, lets a
file be assigned by hand from a search, and on confirm sends the ready files two at a time
(`runBatch.ts`) with a progress bar and a summary; a failure never stops the others (no Undo in a
batch: the replaced files go at the next upload or with `flask images prune-orphans`). The Cards
and Products edit forms keep their upload control, show the new limits and `Saved as <file>, <w> ×
<h> px, <size>.` after an upload, and finalize the replaced file when their toast goes. Strings:
`admin:images.*`, `admin:cards.image.*`, `admin:products.imageHint`, `errors:validation.too_small`
and `errors:validation.file.*`.

**Sets admin.** `/admin/sets` (`src/admin/SetsPage.tsx`) filters and sorts the
`GET /admin/sets` list in the browser, with the state in the URL: `q` (code or name
substring), `sort` = `id|name|releaseDate|cards` (default `id`) and `dir` = `asc|desc`
(default `asc`). The filters section holds the search, the sort `Select` and the direction
`Select`; the table headers are plain text with `aria-sort` on the sorted column. "New set"
opens the editor in the side drawer (bottom sheet below 960 px) and in the persistent panel at
≥ 1600 px.

**Cards admin.** `/admin/cards` (`src/admin/CardsAdminPage.tsx`): "New card" and the row
"Edit" open `CardEditor` in the side drawer below 1600 px (bottom sheet below 960 px) and in
the `aside` panel next to the table at ≥ 1600 px (the table and its pagination are one column).
"Delete" asks with a `ConfirmDialog`; the question closes on the answer and a toast says the
outcome (`card_in_use` 409 translated, otherwise the API message). Row actions in the sets and
cards tables are icon-only `Button`s (`ghost` edit, `danger` delete) with the action and the
name as accessible name.

**Copies offer (F13-i G5).** After a successful edit of a **base** card (not a promo set `…X`
nor PLAT: `copyOffers.ts::isCopySet`) that changed at least one synced field the editor changes
(`COPY_FIELDS`: name, domain, type, tags, energy, power, might, ability, rarity, artist; never the
image), the page asks `GET /admin/cards/<set>/<id>/copies` and keeps, per copy, the changes whose
copy value still equals the OLD value (`copyOffers`: the server comparison, numbers as numbers,
null = empty). When at least one copy matches, `CopiesDialog` (a `Modal`, not closed by the
backdrop) asks "Apply the same change to N copies?" with one pre-checked `Checkbox` per copy
(`SET-ID name`) and its lines `Field: old → new`; "Apply to selected" (disabled with none
checked) posts `POST /admin/cards/<set>/<id>/copies/apply` with the changes and the checked
copies, then a toast "Updated N copies." (+ "M skipped, they changed meanwhile." for offered
values the server skipped, `copiesOutcome`) and a refresh; a failure keeps the dialog open with
the error (`FormAlert`); "Not now" or Escape closes it without writing. No dialog when no copy
matches; a failed lookup is an error toast. Types `AdminCardCopy`, `AdminCardCopyChange`,
`AdminCardCopiesResult` and `listAdminCardCopies` / `applyAdminCardCopies` in `src/api/endpoints.ts`;
strings under `cards.copies` of the `admin` namespace.

**Set order.** Every set dropdown and set button group lists sets newest first by release date,
undated last (owner feedback S19). `GET /meta/game` sends `sets` in that order; every screen
still passes its list through `sortSetsNewestFirst` / `sortSetIdsNewestFirst` (`src/lib/sets.ts`),
which is what orders the lists fed by other endpoints (`GET /admin/sets`, product facet keys).
The `/admin/sets` table keeps its own sort.

**Riot changes.** `/admin/riot/changes` (`src/admin/ChangesPage.tsx`) wraps long values (URLs,
abilities) so the columns fit; the table sits in a labelled region, `TableScroll fit`, so the page
is the only scroll (no box inside the page) and the header sticks below the topbar. With rows
selected the bulk bar sticks to the bottom of the viewport (opaque, above the header). "Per
page" picks 50 / 100 / 200 rows (`per_page` in the URL, 50 is not written; a change goes back
to page 1).
Reference proposals (F13-i G4): a row whose `reference` is true (both reference snapshots agree
with its new value, `docs/api.md` → `GET /admin/riot/changes`) shows a success badge "Both
references agree" under its change (table row, phone card and the detail panel). A "From
references" chip (`FilterChip`, `aria-pressed`) after the toolbar fields writes `reference=true`
in the URL and the request (a change goes back to page 1; pressed again it removes it), so
"Select the pending ones on this page" + "Approve selected" approves that batch (with 200 per
page). With the chip on, an empty list says "No changes match these filters.". The job detail on
`/admin/riot` (`JobStatus`) adds "Reference check: N held, M proposed" (", K failed checks" when
`reference_error` > 0) with "Review the reference changes" (`/admin/riot/changes?reference=true`)
when something was proposed, or "Reference check skipped: a reference snapshot is older than 30
days." / "... is missing or unreadable." (`result.reference` `stale` / `none`); a result without
`reference` (older runs) shows nothing. Tests `src/admin/ChangesReference.test.tsx`,
`src/admin/RiotPage.test.tsx`.

**Riot card checks (F13-i G2).** `/admin/riot` (`src/admin/RiotPage.tsx`) ends with a "Card
checks" section (`src/admin/RiotChecks.tsx::CardChecks`) over `GET /admin/riot/checks`: a "Rule"
select ("All rules (N)" then each rule with its count from `meta.by_rule`; a change goes back to
page 1), one row per finding (the rule as a warning badge, the card code linking to
`/admin/cards?q=SET-ID` like the audit log, the card name, the message), `Pagination` when there
is more than one page of 50, "No findings" / "Every check passed." when empty, and an alert when
`meta.errors` > 0. Filter and page are local state (not in the URL). The job detail
(`JobStatus`) adds "N locked fields were kept" (`result.locked`, F13-i G1) and, per set with
findings, "SET: N card check warnings", the listed warnings ("RAD-12 · Unit without might: …")
and "and N more" beyond the 20 listed; a result without these keys (older runs) shows neither.
The rule labels live in `admin.json` → `riot.rules` (an unknown rule shows its name). The
overview's Riot band adds a "Card check findings" tile (`card_checks.total`, linking to
`/admin/riot`); an API without `card_checks` shows no tile.

**Cardmarket (CM-a).** `/admin/cardmarket` (`src/admin/cardmarket/`, nav entry `cardmarket`
between Products and Riot) is the log of the daily Cardmarket price load (`docs/api.md` →
"Cardmarket load log (CM-a)"). The status header (`GET /admin/cardmarket/status`) shows the last
load and its status, "Loaded today" or the "No load today yet" warning, prices as of, the latest
`daily_prices` job (times, error message) and the unmatched products / unmapped expansions counts
(the unmatched count links to the matching workbench, `?type=single`; a "Matching workbench" link sits in the page header). "Load now" asks first, then
`POST /admin/cardmarket/load` ("Load queued."; 409 `job_running` → "A Cardmarket load is already
queued or running."); it is disabled offline and while a job is queued or running, and the
status is polled every 3 s meanwhile; when the job ends the days, the open day and the recent
jobs are refetched. The load days (`GET /admin/cardmarket/loads`, 30 then "Show more" to 120) are
a table from 860 px and cards below (date, status, the three files with rows and status,
products, new products highlighted when > 0, unmatched on the newest day, duration, "Details").
"Details" opens the day (`GET /admin/cardmarket/loads/<date>`) in a side drawer (bottom sheet on
phones): every file run, the new products ("N more" when truncated), the job and the known
numbers of its result (`format.ts::resultRows`, defensive) plus the raw result in a collapsed
`<details>`. "Recent jobs" lists the last 10 `daily_prices` jobs (`GET /admin/jobs?kind=daily_prices&limit=10`)
so a failed load, which leaves no history row, is visible with its message. API timestamps are
naive UTC and are read as UTC (`format.ts::asUtc`).

**Cardmarket matching workbench (CM-b).** `/admin/cardmarket/matching`
(`src/admin/cardmarket/matching/`, lazy, under the admin guard; no nav entry of its own: the admin
navigation marks Cardmarket, `adminNav.ts::navEntryFor`) is the screen over `docs/api.md` →
"Cardmarket matching (CM-b)". The header repeats the status counters; four tabs in the order of
the work after a reset (CM-l, owner feedback 2026-11-24): **Prepare | Auto-match | To link |
Linked** (`role="tablist"`, arrows, Home, End; ids `matching-tab-<name>` / `matching-panel-<name>`,
names `prepare`, `auto`, `link`, `linked`; To link is the default). The tabs stay on one row
(`flex-wrap: nowrap`, they fit at 360 px; a narrower screen scrolls inside the bar only). Three
tabs merge two lists behind a segmented control (`components/ui/SegmentedControl.tsx`, a
`radiogroup` of native radios with an optional `count` per option, `tone: 'warning'`; the count is
part of the option's name, "Conflicts 2") at the left of the panel, `view` in the URL:
**Prepare** `Expansions | Missing cards` (`?tab=prepare&view=expansions|missing`, default
expansions; `set=` and `printings=` keep working), **To link** `To link | Ignored`
(`?view=ignored`, the label carries the ignored count from `GET …/ignored`), **Linked**
`All links | Conflicts` (`?tab=linked&view=conflicts`, the label carries `conflict_slots` of
`GET …/links?conflicts=true&per_page=50`, the same query as the Conflicts view, in warning tone
above zero; no badge on the tab). The panels are unchanged. A tab change drops every filter; a
view change keeps `q`, `set` and `category` and drops the page and the other filters
(`format.ts::viewSearch`); `format.ts::apiQuery` sends only the keys each endpoint takes and
`per_page=50`. Old URLs (`format.ts::canonicalSearch`, rewritten with a `replace`, every other
parameter kept): `?tab=conflicts` → `?tab=linked&view=conflicts`, `?tab=ignored` →
`?view=ignored`, `?tab=expansions` → `?tab=prepare&view=expansions`, `?tab=missing` →
`?tab=prepare&view=missing`, an unknown tab → To link; `?tab=auto` and `?tab=linked` are
unchanged. `format.ts::matchingTabUrl(tab, {view?, ...filters})` builds every link into the
workbench (header and Cardmarket page counters, overview tiles, audit targets, the Auto-match
review link); the default views of To link and Linked are never written.
**To link** (`GET …/unmatched`: search, type all / singles / sealed) lists each product (id, type,
category, expansion or "—", low price, first seen) with up to three "Link to SET-NUM name (score)"
buttons (the first free slot; disabled when none is free), "Choose a card…" and "Ignore"; sealed
products with their product get "Linked by identity" and no actions. The link dialog
(`LinkDialog.tsx`, also Relink) searches `…/candidates` with the product name (≥ 2 characters;
empty = the suggested cards; debounced), shows each card's image, `SET-NUM`, rarity and type, the
products already linked to it, and a slot select (None / N / S, default as the matcher builds
slots: commons and uncommons N then S, every other card and runes None; the help text explains
them). A 409 `already_exists` names who holds the slot ("Open the link of #N" goes to Linked
filtered by that id; it never relinks the other product) or, when the product is linked already,
offers "Relink here instead" (`PUT`). **Linked** (`GET …/links`: search, set, slot, match type)
is a table with Relink and Unlink (confirm); **Conflicts** (`conflicts=true`) groups the links by
card slot. **Ignored** lists the ignore list with Restore. **Auto-match** previews (counts and the
proposed links) and applies the clear cases (confirm; disabled until a preview has clear cases),
and lists the review (`GET …/review`, reason select with counts, each item opens the link dialog).
Every write toasts with Undo (link → unlink, unlink → link again, relink → previous target,
ignore ↔ restore) and invalidates every `['admin', 'cardmarket']` query, so the lists and the
counters refresh. Writes are disabled offline. The `Link` shape has no image, so only the dialog
shows card images.

**Create a card from a Cardmarket item (CM-c).** When no card of the catalog matches a single,
"Create card" (on its To link row, on each review item with reason "No candidates" and in the
link dialog, except when relinking) switches the dialog to `CreateCardForm.tsx`: the fields of
the cards admin (`CardEditor.tsx::CardFields`, the same body through `cardInput`) prefilled from
the item: the name (`format.ts::cardNameFrom` drops only a trailing set and number such as
`(OGN-066)`), the set from the mapped expansion, else a select of `GET /admin/sets` newest first
with a hint, the type only when the category names one (`typeFromCategory`; "Riftbound Single"
names none); number, rarity and the rest stay empty. The facts come from the list, or from
`…/candidates` for a review item. A slot select (None / N / S) follows `defaultFoil` of the typed
rarity and type until chosen. "Create and link" posts `POST /admin/cards`, then
`POST /admin/cardmarket/links` with the created card (its id as the API stored it, lower-cased)
and toasts "Card created and linked." with an Undo that deletes the link only (the card stays).
A 400 marks the fields; a 409 `already_exists` marks the number and offers "Use the existing card
instead" (back to the search with `SET-NUM`); a created card whose link fails keeps the dialog on
"Card created, link failed: …" with "Link again" (never a second create). Success invalidates
`['admin', 'cards']`, `['admin', 'sets']` and every Cardmarket query. Sealed products need no
creation: `products_refresh` adds every Cardmarket non-single to `rbproducts` with the same id
(the "Linked by identity" hint says so and links to Products).

**To link: expansion context and copy from a card (CM-i).** Owner feedback 2026-11-24: many
products with no candidate are runes or promos of an expansion Cardmarket gives no name, and the
form was filled by hand. *Expansion context:* every place that shows a product to link (the To
link row's facts line, the link dialog and the create form, both through `parts.tsx::ProductFacts`)
names its expansion with `useExpansionLabel`: the name, or `Expansion #<id>` without one, then the
mapped set (`Expansion #6567 (UNLX)`, `Origins (OGN)`) or `(not mapped)`; a product without an
expansion keeps `—` and has no button. Next to it **Expansion products** (in the rows
"Expansion products for <name>"; disabled offline, as the list cannot load) opens
`ExpansionProductsDialog.tsx`: the CM-f `ExpansionProducts` dialog (figures, search, Kind filter,
sort, prices, table from 860 px / cards below, full screen below 860 px) in its own `Modal` on top
of the open dialog, read-only (`renderMap` is optional: without it there is no map form; mapping
stays in the Expansions tab). The expansion row comes from the cached `GET
/admin/cardmarket/expansions` (`useExpansions(false)`, the same query as "Show all" of the
Expansions tab), else it is built from the product's `{id, name, set_id}`; no new endpoint. The
dialog is rendered outside the create `<form>`, so the form keeps what was typed; closing it gives
focus back to the button. "Choose a card…" now passes the row's facts to the dialog too.
*Copy from an existing card:* the create form starts with a section of that name (above the
fields): **Card to copy** (a `DebouncedInput`, prefilled with the product's card name so a rune
finds its siblings at once; a name or a code such as `OGN-007`; Enter searches and never submits
the form), **Filter by set** (the admin sets, newest first) and **Filter by type** (`types` of
`GET /meta/game`), over the existing `GET /admin/cards?q=&set=&type=&per_page=50` (no new
parameter); nothing is asked with an empty search and no filter. The first 8 cards are listed
(image thumbnail, name, `SET-ID`, rarity · type, "Use this card" named "Use this card: <SET-ID>
<name>"; "Showing 8 of N cards: refine the search." beyond). **Use this card** copies name, type,
domain, tags, energy, power, might, ability, rarity and artist (never the set, the number or the
image: the set stays the expansion's mapped set, the number what was typed); each filled field
gets the hint "Copied from <SET-ID>." while it still holds the copied value; a status line says
"Copied from <SET-ID> <name>: edit any field before creating."; a card of the same set as the new
one turns the number hint into "<SET-ID> is in this set: give the new card its own number.".
**Clear copied data** puts the copied fields back to what they held before the first copy. The
rarity copied drives the default slot as typed rarity does. The section is disabled offline,
while creating and after the card is created. `CardEditor.tsx::CardFields` `hints` now takes a
hint per field (before a field's own hint; the cards admin passes none). Tests
`ExpansionContext.test.tsx`, `CopyFromCard.test.tsx`.

**Cardmarket expansions (CM-d).** The **Expansions** view of the workbench's Prepare tab (`?tab=prepare&view=expansions`, CM-l;
`ExpansionsPanel.tsx`), is the screen over `docs/api.md` → "Cardmarket expansions (CM-d)". The
"Unmapped expansions: N" counters of the Cardmarket page and of the workbench header link to it.
A help line says the mapping lets the matcher prefer cards of that set and does not change
prices. "Not mapped only" (a checkbox, on by default; off writes `show=all`) sends
`unmapped=true`. The table lists each expansion (name, Cardmarket id, products, singles and sealed
of the latest load, the mapped set as `Name (ID)`, `ID (not a set)` for a soft FK to no set, or a
"Not mapped" badge) with "Map to a set" when unmapped, "Change" and "Unmap" when mapped. Map and
Change open a dialog with a select of the `sets` of the list (newest first) plus
"Create a new set…", which shows the sets admin form (`SetEditor`: code, name, release date,
announced cards) and sends it as `create_set` with the code as `set_id`; its field errors come back
on those fields (`set_id` → code, `create_set.<field>`), a 409 `already_exists` marks the code.
Toasts with Undo: a mapping goes back to the previous set or is unmapped (a created set stays), an
unmap maps back. Every write invalidates every `['admin', 'cardmarket']` query and
`['admin', 'sets']`. Writes are disabled offline.
Cardmarket names few expansions (the name falls back to "Expansion #id"), so the expansion cell
also shows the context of the item (CM-d samples): the first three sample product names
(`+N` when there are more, all of them in the tooltip), the price range of its singles
(`0.02 € - 34.00 €`), "First seen <date>" and, when its linked cards point to a set other than
the mapped one, a "Looks like <Name (ID)> — N of M linked products" button that opens the map
dialog with that set already chosen (the user still presses Map). The map dialog lists every
sample product with its low price ("no price", sealed ones marked "(sealed)").
**Expansion products (CM-f).** Every row of the Expansions tab starts its actions with **View
products** (`View the products of <name>`); the map dialog adds "View all N products" under its
samples, which closes it and opens the products. `ExpansionProducts.tsx` is that dialog, an `xl`
`Modal` full screen below 860 px (`fullScreenBelow="md"`, a `Modal` option added for it), over
`GET /admin/cardmarket/expansions/<id>/products` (`docs/api.md`): on top the figures of the whole
expansion (CM-g: "N products", "N cards", "Cards <min> - <max>" (the price range of its singles),
first seen, latest load), its
set ("Now mapped to …" or "Not mapped yet.") and a read-only hint pointing to Create card in the
To link tab (no link: the To link filters have no expansion); then a debounced search, the
**Kind** filter (CM-g, it replaced the All / Singles / Sealed type control) and the sort (Price,
dearest first / Name / Newest first), kept in the dialog state (not the URL), and "Showing N of
M products". The Kind filter is a `SegmentedControl` (a radiogroup of native radios: arrow keys,
one checked) whose options are "All (N)" and each kind the expansion has with its count, from
`meta.kinds` (counts of the whole expansion, whatever the search): "Cards (N)" first, then the
product kinds in the catalog order with the products labels (`products:kind.*`, the owner's
taxonomy of 2026-11-20: Booster, Booster boxes, Champion decks, Sealed box sets, Accessories,
Other), then "Not used" (`unused`: Cardmarket Sets and Sealed Products, never in the catalog) in
muted italics; kinds with no product are not shown. Choosing "Not used" shows the hint "Not used:
Cardmarket Sets and Sealed Products never enter the product catalog."; its rows carry a muted
`Badge` (`tone="muted"`: dashed outline, no fill). The Catalog column / line shows the catalog kind
by its label. It starts on Cards when the expansion has cards (its row's `singles_count`), else on All;
before the first answer it shows All and Cards from the row. The group wraps onto more lines on
narrow screens (`.group` has `flex-wrap: wrap`). Every row carries its kind as a `Badge` ("Card"
for a single, else the kind label) before `#id · category` (table) or the facts line (cards). An
empty list says "No products on the latest load" when `meta.kinds` is empty, else "No products
match" ("Try another search or kind."). The list is a region that scrolls
inside the dialog (`.productsScroll`: `overflow: auto`, at most 55 % of the viewport height,
focusable for the keyboard, sticky table header): a table from 860 px (product with its kind badge
and `#id · category`, type, added, price with its source, low, trend, 7-day and 30-day averages, average,
foil low and trend, linked card `SET-ID, slot N|S|None`, catalog `kind · set`; `—` when absent),
cards below. "Show more" appends the next 50 (`useInfiniteQuery`, a failed page keeps the shown
ones with a retry). States: skeleton while loading (an offline note when the first page cannot
load), error with retry, "No products on the latest load", "No products match". At the bottom
"Map to a set…" (or "Change the set…" when mapped) and "Create a new set…" open the row's own map
form (`MapForm` of `ExpansionsPanel.tsx`, without the samples; "Create a new set…" starts on the
`SetEditor` fields) under the list, so the list stays on screen; Cancel folds it back, a mapping
closes the dialog with the usual Undo toast. Both buttons are disabled offline. No card or product
is created here (CM-c's Create card lives in To link).

**Missing promo cards (CM-h).** The **Missing cards** view of the workbench's Prepare tab (`?tab=prepare&view=missing`, CM-l;
`MissingCardsPanel.tsx`), is the screen over `docs/api.md` → "Missing promo cards (CM-h)". Two
help lines explain the owner rule (a promo card has the id of its base card in the set whose id
ends with X: OGN-035 becomes OGNX-035) and that the normal and foil products of a common card
share one card that Auto-match leaves to link by hand. A **Promo set** select (`Field` + `Select`)
lists `GET …/promo-cards` (only usable promo sets: "Origins Promos (OGNX), 2 cards to create" or
"…, nothing to create"); the choice goes to the URL (`set=`, dropped with the other filters on a
tab change); no set chosen asks for one; no usable set shows "No promo set to fill" with how to map
one in the Expansions tab. With a set, `GET …/promo-cards?set=` gives the plan: "N cards to
create", "N products already have their card. N products to link by hand.", the **Create N
cards** button (disabled with 0, while sending and offline) and the list: a table from 860 px
(caption "Missing promo cards"; Create checkbox, Cardmarket product with `#id` (a card that absorbs
two products lists both with `#id · price · slot N|S`), price, base card `SET-ID` with its name
and rarity, promo card `SET-ID` or `—`, status badge To create / In the catalog / By hand with
the reason), one card a product below 860 px (`OGN-035 → OGNX-035`). The checkbox of every
`create` row starts checked; `exists` and `manual` rows have a disabled, unchecked one (its
label "Create the promo card of <name> (#id)"). Create opens a `ConfirmDialog` ("Create N promo
cards in OGNX?": copies without the image, nothing linked yet), then `POST …/promo-cards` with
every product id of the checked cards; success toasts "N cards created. Run Auto-match to link
their products." and invalidates every `['admin', 'cardmarket']` query (counters, plan, sets)
plus `['admin', 'sets']` and `['admin', 'cards']`; a refused call toasts the server's message.
States: skeleton (an offline note when nothing loaded), "Nothing is missing in OGNX", a 400 plan
(a set of the URL that is not a usable promo set) shows the server's reason, any other error a
retry. The audit screen labels `cardmarket.promo_cards.create` "Create missing promo cards" and
links its target to `?tab=prepare&view=missing&set=<id>` (CM-l).

**Plated cards (CM-k).** The select also lists **PLAT** ("Plated Legends (PLAT), N cards to
create"; it has no base set, `base: null`) and the help line explains the plated code (SFD-189
becomes PLAT-SFD-189, number sfd189). For PLAT the table headers read **Origin card** and
**Plated card** (`PLAT-sfd189`), the reasons say "No card of this name in any set." and "Its origin
card cannot be copied: create the card by hand." (`admin:matching.missing.platedReasons`), an
`ambiguous_base` row lists its origin candidates ("Several origin cards: OGN-058, SFD-020.", from
the item's `candidates`), and the confirm text says each card copies its origin card
(`confirmBodyPlated`). Types: `CardmarketPromoSet.base` / `base_name` and the plan's `set.base`
are `string | null`, `CardmarketPromoItem.candidates?` (`CardmarketPromoCard[]`), reason
`ambiguous_base`. MSW: `PLATED_ITEMS` / `platedPlan()` in `src/test/fixtures/cardmarketMatching.ts`
(`?set=PLAT`; PLAT is the second of `PROMO_SETS`).

**Companion promo sets (CM-o).** A set with `companions` (OGNX: the Origins Promos expansion also
holds the Proving Grounds promos, whose cards go to OGSX) is listed once: "Origins Promos (OGNX), 3
cards to create + OGSX" (`setOptionCompanions`); with it chosen a muted line under the select says
"The OGNX expansion also holds the promos of OGS: their cards go to OGSX." (`companionsNote`). Its
rows show the proposed card with its own set (`OGS-011` base, `OGSX-011` promo card; phone
`OGS-011 → OGSX-011`) and a row whose card goes to a companion is tagged "In Proving Grounds
Promos" (`inCompanion`) under the card. Promo-set reasons (`matching.missing.promoReasons`):
`ambiguous_base` "A base card of this name in several sets: OGN-120, OGS-019. Link it by hand.";
`no_base_card` with companions "No card of this name in OGN or OGS.". The confirm names every set
of the checked cards ("Create 3 promo cards in OGNX and OGSX?", `setsJoin`). Types
`CardmarketPromoCompanion`, `companions?` on `CardmarketPromoSet` and the plan's `set`; MSW
`COMPANION_PROMO_SETS`, `COMPANION_ITEMS`, `companionPlan()` (the POST handler answers with the
items of the `promo` plan and their `proposed.set_id`), tests in `MissingCards.test.tsx`.

**Extra printings (CM-m).** Under the promo list, the Missing cards tab renders
`ExtraPrintings.tsx` (a `section` "Extra printings" with an `h3`), the screen over `docs/api.md` →
"Missing printings (CM-m)": the card groups with more Cardmarket products than catalog cards (the
Radiance legends: Cardmarket's third printing is the signed card, `<id>s`, owner answer
2026-11-24). An **Extra printings set** select (`printings=` in the URL; "All sets", "Radiance
(RAD), 2 to create" or "…, nothing to create") narrows the list and the request; the summary says
"N signed printings to create", "N groups already have their card. N groups to handle by hand.",
then **Create N printings** (disabled with 0, while sending and offline). From 860 px a table
(caption "Extra printings": Create, Set, Cardmarket products (the group name, then `#id · price`,
"no price", "· linked to RAD-141"), Cards here (`RAD-141 · Rare`), New card (`RAD-169s
(Showcase)` or `—`), Status badge (the `matching.missing.status` labels) with the reason
(`matching.printings.reasons.*`)); below 860 px one card a group with "Cards here: …" and "Will
create RAD-169s (Showcase)". `create` groups start checked (label "Create the signed printing of
<name> (RAD-169s)"); `exists` / `manual` ones are disabled. Create opens a `ConfirmDialog`
("Create N signed printings?"), then `POST …/missing-printings {items}` with the checked shown
groups; success toasts "N printings created. Run Auto-match to link their products." and
invalidates every `['admin', 'cardmarket']` query plus `['admin', 'sets']` / `['admin',
'cards']`; a 400 toasts the server's message. States: skeleton (an offline note), error with
retry, "No card has more printings on Cardmarket than in the catalog." Query
`useMissingPrintings` (`matchingKeys.missingPrintings`), endpoints
`listCardmarketMissingPrintings` / `createCardmarketMissingPrintings`, types
`CardmarketMissingPrintings`, `CardmarketPrintingGroup`; MSW `missingPrintings()`,
`ZIGGS_GROUP`, … in `src/test/fixtures/cardmarketMatching.ts`.

The Auto-match review (`AutoMatchPanel.tsx`) shows, under an `ambiguous` row whose item has
`reason_detail: "more_printings_than_cards"` (CM-m S1), "3 printings on Cardmarket, 2 cards here:"
and the link "create the missing printing" to `matchingTabUrl('missing', {printings: set_id})`.
Under a `no_candidates` row with `reason_detail: "other_set_only"` (CM-n S1) it shows
`admin:matching.review.otherSetOnly` "Only found in another set (OGN-001, SFD-030): create the card
in PROK or link it by hand." (the `detail.candidates` as `SET-ID`, then `detail.suggested_set`
when present (CM-o S4: "create the card in OGSX" for a Proving Grounds promo), else the mapped set
`detail.set_id`; fixture `OGSX_REVIEW_ITEM`);
the row keeps its Choose / Create card buttons. `CardmarketReviewItem` is a union on
`reason_detail`; MSW fixture `OTHER_SET_REVIEW_ITEM`, test `Lists.test.tsx`.
`matching/format.ts::matchingTabUrl(tab, params)` is the one helper that builds a workbench tab
URL (since CM-l: `matchingTabUrl('prepare', {view: 'missing', printings})`). The audit screen
labels `cardmarket.missing_printings.create` "Create missing signed printings" and links it to
`?tab=prepare&view=missing`.

**Card number of a new card (CM-j, CM-k).** `src/admin/cardCode.ts::readCardCode(value, setIds,
selectedSetId?)` reads a full code typed in Number (`OGNX-197`, `OGNX 197`, `OGNX197`) when its
letters are an existing set, and a plated code `PLAT-SFD-189` (`PLAT SFD 189`, `PLAT-sfd189`) as
set `PLAT`, number `sfd189` when PLAT and the origin set exist (else nothing is read and the
number rule shows). With PLAT as the chosen set a card number such as `sfd189` is the plated
number itself, never re-read as set SFD; every other code reads as before. Used by
`CardEditor.tsx::useCardNumber` (on blur, paste and submit) in the cards admin and the
Cardmarket create form.

**Overview Cardmarket band (CM-e).** `OverviewPage.tsx` adds a "Cardmarket" section under Riot
from `GET /admin/overview` → `cardmarket`: last load (date and the day status badge, or "No load
yet."), "Loaded today" / "No load today yet" (warning), the latest load job status badge (or "No
load job yet."), "Unmatched products: N" (→ `/admin/cardmarket/matching?type=single`),
"Unmapped expansions: N" (→ `?tab=prepare&view=expansions`) and "Open Cardmarket" (→ `/admin/cardmarket`).
An API without the key shows no band.

**Audit (CM-e).** `/admin/audit` (`frontend/src/admin/audit/`, nav entry "Audit" after Changes,
lazy route under `/admin` behind `requireAdmin`) lists `GET /admin/audit`, read-only. Filters in
the URL (the API names): Action (select from `GET /admin/audit/facets` with counts; an action of
the URL that the facets do not list stays selectable), Actor (debounced text), Target type
(select), From / To (date inputs), Rows per page 50/100/200; `target_id` and `page` are read from
the URL too; any filter change returns to page 1. The table (cards below 860 px, with the
"Easier on a computer." hint of the admin layout) shows the time, the actor or "System", the
action as a readable label with the raw code in its `title` (an unknown action shows its code),
the target type and id, and a "Details" disclosure with the stored JSON pretty-printed (none
when the row has no details). `format.ts::targetLink` links a target only where a route can show
it: a Cardmarket product to the workbench tab that holds it after the action (`?tab=linked&q=`
for link/relink, `?view=ignored` for ignore, `?q=` otherwise), an expansion to
`?tab=prepare&view=expansions&show=all` (CM-l: every link through `matchingTabUrl`), a card to `/admin/cards?q=SET-ID`, a product to `/admin/products?q=`,
a set to `/admin/sets`, the auto-match to `/admin/cardmarket`; jobs and the rest are plain text.
The list keeps the previous page on screen while the next one loads; loading, empty ("Nothing
recorded") and error (Retry) states as the other admin screens.

## Products (F14-e)

`frontend/src/products/` is the products section (nav entry `products`, `spa`, icon `gift`, after
`collection`; top, hub and "More"). The mobile layout is the target; F14-f adds the desktop one.

- `params.ts` — URL ⇄ `GET /products` params (`q`, repeated `kind` and `set`, `sort` =
  `name|price|change_7d|change_30d`, `dir`, `page`, `per_page` 24-96, default 48; defaults are never
  written, invalid values are dropped, any change but `page` returns to page 1) plus `tab=mine|catalog`,
  always written first. `queries.ts` — `useProductList` (`['products', 'list', <query>]`), `useProduct`,
  `useProductPrices(id, range)`, `useMyProducts` (`['me-products']`) and `useAddProduct`,
  `usePatchProduct`, `useDeleteProduct`, which refresh `['me-products']` and `['products']`.
- `ProductsPage` (`/products`) — a `role="tablist"` with "My products" and "Catalog" (arrow keys,
  Home/End). Without `?tab=` it opens on the user's products when `GET /me/products` has lines, else on
  the catalog. "My products" (`MineTab`): the total band (value, lines, unpriced count) with the hint
  that it is not part of the collection value, and one row per owned line (image or placeholder, name,
  kind, unit price, line value, quantity stepper → `PATCH /me/products/<id>`); the row opens
  `ProductLineSheet` (quantity, purchase price, note, delete behind a `ConfirmDialog` with "Undo"
  for 8 s, which posts the deleted line back). "Catalog" (`CatalogTab`): search, kind chips with the
  facet counts, set and sort `Select`s, direction, `ProductTile`s (price with the 7-day change, `×N`
  owned badge) and `Pagination`.
- `ProductDetail` (`/products/:id`, a page) — image, kind, set, price and 7/30-day changes, the price
  history (`PriceChart` with 30 d / 90 d / 1 year / All; `asChartPoints` maps `{date, value}` to the
  card chart's `market` series), the owned lines and the "Add" form (`POST /me/products`; the toast
  says whether it merged). An unknown id renders the shell's `NotFound`.
- `ProductThumb` — the image, or the `gift` icon with the kind label (`data-slot="product-placeholder"`).
- States: skeletons, empty mine (button to the catalog tab), empty catalog (clear filters), unpriced
  text, error with retry, offline (cached data stays, edits are disabled with
  `common:offline.editDisabled`). The quantity stepper and the price field are the collection's
  `Stepper` and `MoneyField`. A `ConfirmDialog` is rendered next to the sheet, not inside it: the close
  event of a nested `<dialog>` would close the sheet as well.
- ESLint: `products` may import everything below `app`, like `collection`.

Desktop (F14-f). `ProductsPage` picks `ProductsMobile` (the F14-e layout above) below 1240 px
(`up('xl')`) and `ProductsDesktop` from there; both read `useProductsScreen` (tab, URL params,
`setParams`, owned lines) and render `ProductTabs`. `params.ts` also carries `owned=owned` ("only
mine", counted as a filter and cleared with the others). `ProductsDesktop`: a sticky 240 px rail
(`ProductsRail` in a `SidePanel` `products-filters`, "Filters": search, kind checkboxes with facet counts, `SetSelect`, the
`Switch` "Only mine"; any rail change shows the catalog tab) and, under the tabs, `CatalogTable`
(caption "Cardmarket products"; image, name, kind, set, price, 7 d and 30 d signed in the text,
`×N` owned, "No longer listed" badge when `listed` is false; name, price, 7 d and 30 d headers sort with
`aria-sort`, a new column starts descending except the name; "Per page" 48/96) or `MineTable`
(caption "Your products"; `MineSummary` band, quantity `Stepper`, purchase price and note inline,
labelled `<column>: <product>` and saved with `useProductLineSaver`; the name opens
`ProductLineSheet`). From 1600 px (`up('2xl')`) a row click selects the product for the sticky 380 px
`ProductPanel` (`SidePanel` `products-detail`, "Product details": image, price facts, 90-day `ProductHistory`,
`ProductLines`, `AddProductForm`, shared with `ProductDetail` through `ProductSections.tsx`); below it a
row click opens `/products/:id`. Clicks on inline editors never reach the row.

## Locations (F16-c/d)

`frontend/src/locations/` is the storage locations screen (nav entry `locations`, `spa`, icon `pin`,
after `products`; top, hub and "More"; strings in the `locations` namespace). API: `docs/api.md` →
"Locations (F16-b)".

- `queries.ts` — `useLocations` (`['locations', 'list']`, `{items, unassigned}` from `GET /locations`
  and its `meta.unassigned_copies`), `useCreateLocation`, `usePatchLocation`, `useDeleteLocation`,
  `useSuggestedCode` (`GET /locations/next-code?bump=pack`), `useBumpCode` (the block / row / pack
  buttons, `after=<typed code>`), `useReorderLocations` (`PUT /locations/order` with every id: the list
  changes at once and goes back when saving fails), `useLineLocations` (`GET /collection/<id>/locations`,
  on demand), `useMoveLineLocations`, `usePutLineLocations`. Every write refreshes `['locations']` and
  `['collection']`. `index.ts` exports the queries and `useLocationLabel` for the collection; the router
  loads `@/locations/LocationsPage` itself, so the collection chunk does not carry the screen.
- `LocationsPage` (`/locations`) picks `LocationsMobile` below 1240 px and `LocationsDesktop` from there,
  both on `useLocationsScreen`. Mobile: the locations in the user's order (code, description or "No
  description", copies and cards, "Locked" and "Deck" badges), "Move <code> up/down" buttons, and the
  fixed "Unassigned: N copies" row after the list. A tap opens `LocationSheet` (code and description
  saved with "Save", only the changed keys are sent; "Lock this location" switch; "View cards" →
  `/collection?location=<CODE>`; "Delete location" behind a `ConfirmDialog` that says the copies go back
  to unassigned; a 409 such as `location_locked` on a deck location shows in the sheet). "New location"
  opens `NewLocationSheet`: the code starts as the server's suggestion until the user types; "Next
  block", "Next row" and "Next pack" ask for the next code after the current one ("This code has no
  block-row-pack pattern to continue." when it answers `null`). Codes are checked before sending (1-32
  letters, digits or `-`); `already_exists` shows "You already have a location with this code." on the
  field.
- Desktop: table in `TableScroll fit` (caption "Your locations in order"; Position, Code, Description,
  Copies, Cards, Lock, Actions), inline description (`DebouncedInput`, 500 ms), a lock switch per row,
  icon buttons (up, down, edit, delete). On pointer devices (`(pointer: fine)`) rows can also be
  dragged onto another row (HTML drag and drop; the drop target gets an accent line); keyboard users
  keep the arrows. From 1600 px `LocationPanel` (`SidePanel` `locations-detail`, "Location details")
  shows the selected row: code, description, badges, position, copies, cards, "View cards" and "Edit
  this location". No endpoint lists the cards of one location: "View cards" opens the collection
  filtered by its code.
- States: skeleton, empty ("No locations yet" + "New location", the unassigned copies still shown),
  error with retry, offline (cached list, every write disabled with `common:offline.editDisabled`).
- Collection side (F16-R4, R4a, R5): `params.ts` writes repeated `location` (after `language`, counted
  as a filter, cleared with the others, applied to the filtered export); `CollectionFilters` gets a
  "Location" chip group when the user has locations (codes of the URL they no longer have stay
  listed); the removable chips read "Location: <code>". `CollectionItem` has one clamped "where" line
  (`whereSummary`: first code and `+N` other locations, empty when none) so tiles and rows keep one
  height. `CollectionTable` adds a last "Where" column (72 px, one clamped line; the table still fits
  1440 px with the filters open and 1280 px with them folded); its button opens the line sheet.
  `LineSheet` lines get "Where they are" (`LineWhere`): the first 5 locations as `CODE — description ×
  qty`, "and N more" (loads the full list), "Unassigned: n" and "Change locations" (From: unassigned or
  one of the line's locations; To: unassigned or any location; locked ones listed but disabled;
  quantity up to what the source holds; `POST /collection/<id>/locations/move`; errors such as
  `location_over_quantity` shown in place). the add dialog (`AddToCollectionDialog`) has a required "Location" select (the user's locations, locked ones listed but
  disabled) that opens on the default location (`StorageLocation.is_default`; if it is locked, the first free one) and a
  "Mark as default" button (`POST /locations/<id>/default`, `useSetDefaultLocation`); a user without locations sees
  "You need a location before adding cards." with a link to create one and cannot add. After each add the added copies go from unassigned into that
  location with the same move endpoint (the line's other locations stay). If that fails the card stays
  added and unassigned and the toast says so.
- ESLint: `locations` may import everything below `app` except `collection`; the other features
  import it only through `@/locations`.

## Wishlists (F3-j)

`frontend/src/wishlists/` is the wishlist area, a tab of the collection (no top-level nav entry; strings in
the `wishlists` namespace). API: `docs/api.md` → "Wishlists (F3-f-2)"; design and owner decisions:
`docs/requirements/F3/F3-f-wishlists-design.md` (deviations in "As built (F3-j)").

- Routes (lazy, inside the shell, `requireAuth` like every signed-in page): `/collection/wishlists`
  (`WishlistsPage`) and `/collection/wishlists/alerts` (`AlertsPage`). The router imports
  `@/wishlists/WishlistsPage` and `@/wishlists/AlertsPage` itself; `@/wishlists` (index) exports only
  `AddToWishlist` and `useWishlists`, so the card detail does not carry the screens.
- Tabs: `collection/CollectionTabs.tsx` holds `TabLinks` (a `<nav>` of `NavLink`s, the current one has
  `aria-current="page"`) and `CollectionTabs` ("Collection sections": Collection | Wishlists), shown on top
  of `/collection` (mobile and desktop) and of both wishlist screens; the wishlist screens add
  `WishlistTabs` ("Wishlist sections": Lists | Price alerts; the unread badge since F4-g-2, see "Wishlist
  alerts (F4-g-2)"). The nav registry entry
  `collection` is `nested: true` (`NavItem` drops `end`), so Collection stays current on
  `/collection/wishlists*` (and `/collection/import`).
- `api/endpoints.ts` + `api/types.ts`: `listWishlists`, `createWishlist`, `patchWishlist`, `deleteWishlist`,
  `reorderWishlists`, `listWishlistLines` (`{items, meta}`), `addWishlistLine`, `patchWishlistLine`,
  `deleteWishlistLine`, `moveWishlistLines`; types `Wishlist`, `WishlistLine`, `WishlistLinesMeta`,
  `WishFoil`, `WishlistMarket`, `WishlistOwned` and the bodies.
- `queries.ts` — `useWishlists` (`['wishlists']`; the first call of a user without lists creates the
  default list), `useWishlistLines(id, q)` (`['wishlists', id, 'lines', q]`; the previous answer stays only
  while the search of the same list changes), `useReorderWishlists` (`PUT /wishlists/order`, optimistic
  with revert, like the locations), one mutation per write. Every write refreshes `['wishlists']` (lists
  and lines: the counts change); a line PATCH also puts the saved line in the cache at once.
  `useRestoreWishlist` is the Undo of a list delete: `POST /wishlists` with the old name, the deleted lines
  posted back in order (`lineBody`), then `PUT /wishlists/order` to put the list back at its position.
- `useWishlistsScreen` — `?list=<id>` (absent or unknown = the default, starred list) and `?q=` in the URL
  (`useSearchNavigation`); opening a list writes its id and clears the search. `errors.ts`
  (`useWishlistError`) words `wishlist_limit` as "That list is full: at most 100 cards." or "You already
  have 20 lists, the most you can have. Delete one first."; everything else goes through `translateError`.
- `ListsMenu` — the lists in order: the star (filled on the default list, named "Default list", disabled
  with the reason "This is the default list. Star another list to change it."; "Make default" elsewhere →
  `PATCH {is_default: true}`), the list button (name, "N cards", `aria-current` on the open one) and a
  per-list `Popover` ("Actions for <name>": Rename, Move up, Move down, Delete; Delete is disabled on the
  default list with "Star another list first"), then "New list". Below 1240 px it lives in a sheet ("Your
  wishlists") opened by the list switcher (name, star, count, "Change list"); from 1240 px in a rail
  next to the lines, where lists can also be dragged onto another (pointer devices; the up/down actions
  stay for the keyboard). `ListSheets.tsx` (`useListActions`): the new / rename sheet (1-80 characters,
  "Enter a name.", `already_exists` → "You already have a list with this name." on the field, the limit in
  the form; a new list opens at once) and the delete `ConfirmDialog` ("Its N cards go with it."), whose
  toast has Undo; a 409 `wishlist_default` is shown as its error toast.
- Lines — header strip: Cards "N of 100" (`line_count` / `max_lines`), Market value (`market_total`),
  Unpriced; a search box (`q`). Phones (`LineCards`): one card per line with the image, name, "SET · #N" or
  "Any printing", the finish select "Finish" (Any finish / Non-foil / Foil; see "Finish edit" below),
  "Market: <price>" ("—" unpriced; the
  price date as tooltip) with "Reached" / "Not reached" or the muted "No alert price", "Owned: N of this
  version (n foil)" ("of any printing" for by-name lines), "Other versions: N (a alt art, f foil)" (not for
  by-name lines; a tooltip explains it), zeros muted (`data-zero`), then the `Stepper` "Wanted" (1-99), the
  `MoneyField` "Max price" (empty = no alert, `null`), the note (≤ 200, 500 ms) and "Move or copy" /
  "Remove". From 1240 px `LinesTable` in `TableScroll fit` (Card, Wanted, Max price, Market, This version,
  Other versions, Note, Actions) with compact inline editors named after the card (the finish select
  "Finish: <name>" under the name). Edits save one after another (`useLineSaver`), a failure toasts and
  reloads.
- Finish edit (F3-j follow-ups, `lineParts.tsx::FinishSelect`): a native `Select` in place of the old
  finish badge; a change sends `PATCH /wishlists/<id>/lines/<line_id> {foil}` and shows the new finish at
  once while it saves ("Saved." toast). "Foil" is disabled when the line's card has no foil version
  (`canWantFoil`: the line's `card`, the printing or the base printing of a by-name line, is not a rune and
  is common or uncommon, the rule of `app/services/catalog.py::is_foilable`; a line already foil keeps it
  enabled); the API has the last word. A 409 `already_exists` (another line of the list has that target
  and finish) toasts "Another line of this list already has that finish." and `foil_not_allowed` toasts
  its catalog message ("This card has no foil version."); both go back to the stored finish (the list
  reloads). Disabled offline. Remove toasts "<name> removed." with Undo (the
  deleted line posted back). `MoveSheet`: "To list" (the other lists), Move | Copy, the result toast
  "Moved: n · Merged: n · Skipped: n", errors (the limit) in the sheet.
- `AddLineSheet` ("Add to <list>"): `CardCombobox`, "Any printing" switch (sends `name` instead of
  `set_id`/`card_id`), Finish Any / Non-foil / Foil (Foil disabled with "This card has no foil version."
  when the chosen printing has none), Wanted, "Max price (optional)", "Note (optional)"; it stays open for
  the next card; "Merged into an existing line." when the API merged; errors in the sheet. The header
  "Add card" button is left out while the list is empty: the empty state ("No cards in this list yet")
  offers it.
- States: skeletons, error with retry (lists and lines separately), empty search ("Clear search"), offline
  (read-only: every write disabled, `common:offline.editDisabled` under the title).
- Card detail: `AddToWishlist` (a "Wishlists" panel in `CardDetailView` after "My copies"): "Add to
  <default list name>" adds one copy of the printing, any finish, to the default list; "Choose list…"
  opens a sheet with every list. The toast ("Added to <list>." or "Added one more to <list>." when it
  merged) has "Open list" → `/collection/wishlists?list=<id>`. It reads `GET /wishlists`, which creates
  the default list of a user who has none. Above the buttons, when `CardDetail.in_wishlists` (F3-j
  follow-ups) is not empty, "In wishlists: <Name> (qty), …" names the lists holding the card now, each a
  router link to `/collection/wishlists?list=<id>` (`CardDetailView` passes `inWishlists`). Every
  wishlist write (`queries.ts::refreshAll` and the line PATCH) also invalidates the card details
  (`['cards', 'detail']`), so the list shows as soon as the card is added.
- `AlertsPage` was a shell in F3-j; F4-g-2 made it the alerts screen (next section).
- Tests: `wishlists/*.test.tsx` and `collection/CollectionTabs.test.tsx` run against an in-memory wishlists
  API (`src/test/wishlists.ts`: `installWishlists`, `recordWishlistRequests`, `findToast`, fixtures in
  `src/test/fixtures/wishlists.ts`); the default MSW handlers answer `GET /wishlists` with the default list
  so card detail tests keep working; `installWishlists` also serves `GET /cards/:set/:id` with
  `in_wishlists` computed from its state and its line PATCH answers the finish conflicts (409
  `already_exists`, `foil_not_allowed`) like the API.
- ESLint (F3-j follow-ups): `wishlists` is a folder of `eslint.config.js`. It may import everything below
  `app`, like `products` (the shared collection controls `@/collection/Stepper`, `MoneyField` and
  `CollectionTabs` included), and storage locations only through `@/locations`; `lib`, `api` and
  `components/ui` may not import it, and the other features (`shell`, `account`, `catalog`,
  `collection`, `products`, `decks`, `locations`) import it only through `@/wishlists`. Tested in
  `src/test/eslint-boundaries.test.ts`.

## Wishlist alerts (F4-g-2)

The price alerts screen and the unread badge, in `frontend/src/wishlists/` (strings under `alerts.*` of the
`wishlists` namespace). API: `docs/api.md` → "Wishlist alerts (F4-g-2)"; decisions: "As built (F4-g-2)" in
`docs/requirements/F3/F3-f-wishlists-design.md`.

- `api/endpoints.ts` + `api/types.ts`: `listWishlistAlerts({unread, page, perPage})` (`{items, meta}`),
  `listWishlistAlertLists(id)`, `readWishlistAlerts(ids?)` (no ids = every unread alert); types
  `WishlistAlert`, `WishlistAlertsMeta`, `WishlistAlerts`, `WishlistAlertList`.
- `alertQueries.ts` — every key below `['wishlist-alerts']`: `useWishlistAlerts(unread)` (infinite query
  `['wishlist-alerts', 'list', unread]`, 25 a page), `useAlertLists(id, enabled)` (`[..., id, 'lists']`),
  `useMarkAlertsRead()` (the loaded pages get `read_at` at once, so an alert read while open stays on screen
  even under "Unread only"; then the badge is read again, and "mark all" also reloads the pages),
  `useUnreadAlertCount()` (`['wishlist-alerts', 'badge']`: `GET /wishlist-alerts?unread=true&per_page=25`,
  its `meta.unread_count`, no retry) and `useAlertsBadge()` (that count, or nothing when 0, failed or
  offline), exported from `@/wishlists`.
- Badge: `collection/CollectionTabs.tsx` gives `TabLink` an optional `badge {count, label}` drawn by
  `TabBadge` (a pill after the label, `role="img"` named "N unread alerts", "99+" above 99). The "Wishlists"
  tab of `CollectionTabs` (so also on `/collection`) and the "Price alerts" tab of `WishlistTabs` carry it;
  both read the one shared query. The default MSW handlers answer `GET /wishlist-alerts` with no alerts, so
  no other test sees a badge.
- `AlertsPage` (`/collection/wishlists/alerts`): the tabs, "Price alerts" with the explanation, the
  "Unread only" switch (`?unread=true` in the URL, replace navigation) and "Mark all as read" (disabled
  offline, while saving and when nothing is unread; toast "Every alert is marked as read."). Then the list
  "Your price alerts", newest first: per alert the card image (thumb, decorative), the name (`h2`), an unread
  dot with the hidden text "Unread", "SET · #N" or "Any printing", "Reached <price> (your price <max>)" and
  "Price of <date>"; a "Lists with this card" button (`aria-expanded`, `aria-controls`) opens the lists that
  hold the card now (`GET /wishlist-alerts/<id>/lists`, read when opened): each a link to
  `/collection/wishlists?list=<id>`, the star on the default list, "Wanted: N · max <price>"; "No list holds
  this card now." when none does (a deleted list is never there); its own loading and error with Retry.
  Expanding an unread alert marks it read (online only); opening the screen marks nothing. "Show more" loads
  the next 25. States: skeleton, error with Retry, empty ("No price alerts yet" with how to get them; under
  "Unread only": "No unread alerts" with "Show all alerts"), offline read-only (`common:offline.editDisabled`,
  nothing is marked read).
- Tests: `wishlists/AlertsPage.test.tsx` (list, paging, filter in the URL, empty states, errors, expand and
  lists, marking read, badges on both tabs, offline, axe at 390 and 1280 px) against an in-memory alerts API
  (`installAlerts`, `manyAlerts` in `src/test/wishlists.ts`; fixtures `aylaAlert`, `emberAlert`, `tokenAlert`,
  `aylaAlertLists` in `src/test/fixtures/wishlists.ts`).

## Shared primitives: tables, dropdowns, checkboxes

- **Tables.** Every data table sits in `components/ui/TableScroll`: the box scrolls both ways,
  capped at the viewport below the topbar, and its `thead th` stick to the top of the box on the
  opaque `--table-head` token. A sticky header inside an `overflow` box sticks to that box, never
  to the page, so a page offset such as `top: 64px` pushed the header over the first rows.
  `src/test/primitives-guard.test.ts` fails when a `<table>` is not wrapped or a sticky `th` has a
  `top` other than `0` (the import preview and the chart fallback table keep their own box).
  `<TableScroll fit>` is for a table whose columns wrap to the width (the Riot changes): no
  vertical cap and `overflow-x: clip`, which makes no scroll container, so the page scrolls and
  the `thead` (not the `th`) sticks at `calc(64px + var(--safe-top))`, below the topbar. Anything
  wider than the box is clipped, not scrolled.
- **Dropdowns.** Use `components/ui/Select` only; the guard test fails on a raw `<select>`. It
  drops the platform look (`appearance: none`, its own arrow), uses an opaque dark field with dark
  options and 16 px text below 860 px (iOS zooms into smaller fields).
- **Side panels.** Every filter, detail, editor or preview column at a side of a page (and the
  admin nav) is a `components/ui/SidePanel` (owner feedback S23): `id` (the collapsed state is
  remembered in `localStorage` `rb_panel_<id>_v1`, `collapsed` | `expanded`), `kind`
  (`filters` | `detail` | `editor` | `menu` | `preview`, which names the toggle "Hide filters" /
  "Show filters"… from `common:sidePanel`), `label` (the region name), `side`, `as` (`aside` or
  `nav`), `className` (look and width) and `contentClassName` (layout of the content); other
  attributes reach the region. The toggle has `aria-expanded` and `aria-controls`; the content stays
  mounted and is `hidden` while collapsed. Collapsed, the panel shrinks to its toggle: give the
  panel its width in its own class and the grid column `auto`, so the main column takes the freed
  width. Phone sheets are unchanged.
- **Segmented controls.** A filter must say what it filters (S24): `SegmentedControl showLabel`
  shows `label` above the options and names the group with it (`aria-labelledby`). Without it the
  label is only the accessible name (view toggles, chart ranges).
- **Dialogs and sheets.** The `Modal` surface is opaque (`--bg-0` under the `--panel-3` tone); only
  the backdrop dims the page (S24 o).
  On a phone (below 680 px) only the big modals (`lg`, `xl`, `full`) fill the screen; the default-size `Modal`
  (confirmations, short forms) stays a centred box with a margin around it (owner feedback 2026-12-11).
  A tall `lg` or `xl` modal stays inside the phone screen (`max-height: 100dvh`) so its body scrolls and the buttons at the end
  stay reachable (found with the deck to collection dialog, 2026-12-24).
- **Checkboxes.** `components/ui/Checkbox` is a toggle button that lights up when checked (accent
  fill, dark ink, glow, check mark as the non-colour cue). It is still a native checkbox, stretched
  over the button and transparent, so `getByRole('checkbox', {name})`, Space and the focus ring
  behave as before. Same props plus `hideLabel` (the label stays the accessible name; table
  selection boxes) and `indeterminate`. The guard test fails on a raw `type="checkbox"`.

## Service worker and install

The app is an installable PWA named **Rift Manager**. Nothing about it needs a server change:
Flask already sends `sw.js`, `workbox-*.js` and `manifest.webmanifest` with `no-cache`, and the
manifest as `application/manifest+json`.

| Piece | Value |
|---|---|
| Worker | `/riftbound/app/sw.js` (Workbox `generateSW`, prompt mode), so its **scope is `/riftbound/app/`** and it never controls the API or the redirects |
| Manifest | `id` and `scope` `/riftbound/`, `start_url` `/riftbound/app/`, standalone, `#06222c`. The scope is wider than the worker on purpose: the installed window may still open a legacy page |
| Precache | The app shell only: hashed JS and CSS, `index.html`, latin fonts, the background images, the brand SVGs and the icons. **No runtime caching** of `/riftbound/api/*` or any path outside the app |
| Offline | The shell opens from the precache with an offline banner; F1 is read-only offline |
| Updates | A new worker waits. The app shows a "New version available." toast; "Update" activates it and reloads. It checks every hour and when the window becomes visible |
| Development | The worker is disabled in `npm run dev` |

`npm run check:dist` (also run by CI before the upload) fails the build when the manifest has
another name, id, scope or start URL, when an icon is missing or its PNG size differs from the
declared one, when `index.html` lacks the manifest link, `theme-color`, the title or the apple
tags, when the precache lacks `index.html` or a background image or lists an API URL, when a route
is registered for the API, when `altcha` ends up in the entry chunk, and when a font licence file is
missing (F12-h, see "Legal pages (F12-h)").

### Icons

The icons in `frontend/public/` are generated from the brand mark and **committed**; CI only
checks them. To regenerate after the mark changes:

```bash
cd frontend
npm run brand:trace -- mark-simple        # only if the favicon silhouette changed
npm run icons                             # pwa-{64,192,512}, maskable-icon-512, apple-touch-icon-180, favicon.ico, favicon.svg
```

`npm run icons` uses the presets of `frontend/pwa-assets.config.ts`: the mark on `#06222c` with 10 %
padding for the normal icons, 30 % padding for the maskable one (the mark stays inside the central
80 % circle) and 20 % for the iOS icon. The favicon comes from the simplified mark
(`src/assets/brand/mark-simple.svg`), which keeps the swirl legible at 16 to 48 px.

## Rolling back the PWA

A plain revert of the frontend is **not** a rollback of the PWA: every browser that already
installed the worker keeps serving the old shell from its cache. Use the self-destroying worker
first.

1. Build the frontend with the self-destroying option and deploy that build as usual:
   `cd frontend && VITE_PWA_SELF_DESTROY=true npm run build` (no restart: the files are
   read per request). Check it with `node scripts/check-dist.mjs --self-destroy dist`. This build
   serves a `sw.js` that unregisters itself, deletes every cache and reloads the open windows, and
   the app does not register a worker at all.
2. Wait until clients have fetched it. Browsers re-check `sw.js` on every navigation inside the
   scope, so a day is plenty for devices that are used; a device that is switched off picks it up
   the next time it opens the app.
3. Only then revert the frontend (or deploy the normal build again). Reverting earlier brings the
   old worker back to the devices that have not updated yet.

CI builds the self-destroying worker on every run (outside the uploaded artifact) and checks it, so
this procedure cannot rot unnoticed. Rehearse it on dev at least once (task 6.34).

## PWA device checklist

Run on the dev server over HTTPS (a service worker needs it; `localhost` is the only exception).

- **Installability (desktop Chrome):** DevTools, Application, Manifest shows no installability
  error. Lighthouse 12+ has no "Progressive Web App" category; see "Lighthouse baseline".
- **Android (Chrome):** the menu offers "Install app" (also the "Install app" item in "More"). The
  launched window is called "Rift Manager" and shows the swirl icon on the dark teal background.
- **iPhone (Safari):** "More" then "Install app" shows the three steps; Share, Add to Home Screen.
  Name "Rift Manager" and the mark icon, no black corners.
- **Desktop (Chrome or Edge):** the install button in the address bar and "Install app" in the
  topbar; the app opens in its own window.
- **Scope:** DevTools, Application, Service Workers shows the scope `/riftbound/app/`; an old URL
  (for example `/riftbound/deck`) is not controlled: the server answers its 302 into the app.
- **Offline:** with the installed app, airplane mode, open it: the shell opens with the offline
  banner and the preference controls and "Sign out" are disabled. Back online: the banner goes.
- **Update:** deploy a second build, reopen the installed app, wait for the "New version available." toast,
  accept it and see the new version. Dismissing it must keep a half-filled form.
- **Session:** sign in with "Remember me on this device", close the installed app completely and reopen it the next
  day: still signed in.

## Lighthouse baseline

Status: **pending (owner)**. Lighthouse is not installed on the server, so F1-g could not record it.
Run Lighthouse (Chrome DevTools or the CLI, desktop and mobile) against the dev server on
`/riftbound/app/login` and, signed out, `/riftbound/app/`, and write the performance,
accessibility and best-practices scores here with the date. Lighthouse 12+ has no PWA category;
installability is covered by the live PWA check.

| Date | Page | Form factor | Performance | Accessibility | Best practices |
| ---- | ---- | ----------- | ----------- | ------------- | -------------- |
| —    | —    | —           | —           | —             | —              |

## Card components

Reusable card UI atoms live in `frontend/src/components/card/`:

- `CardImage` — 352×492 image wrapper with thumb/tile/full source selection, lazy loading and a
  placeholder fallback on error or missing image.
- `CardArtPlaceholder` — procedural placeholder using domain colours, gloss, frame, domain glyph,
  type text, energy/might indicators and the card name.
- `DomainPips` — one pip per domain with an SVG glyph and an accessible list label.
- `RarityDot` — 9 px rarity colour dot; optionally with the translated rarity text.
- `BanBadge` — per-mode ban indicator (`full` uses `Badge tone="danger"`; `compact` uses a warning
  icon + modes). It reads the `CardSummary.bans` flags, which only count the bans in effect today:
  an upcoming ban never shows a badge.
- `PriceTag` — market/foil amount plus a 7-day or 30-day trend chip with screen-reader text.

These components may import from `@/lib`, `@/i18n`, `@/components/ui` and **type-only** from
`@/api`. They never import `auth`, `prefs`, `pwa`, `shell`, `account`, `app` or other feature
folders. The boundary is enforced by `frontend/eslint.config.js` and tested in
`src/test/eslint-boundaries.test.ts`.

## Catalog

Page-level catalog code lives in `frontend/src/catalog/` (one folder per screen, like `account/`):

- `CatalogPage` — the `/cards` layout: toolbar (search, sort, direction, view, page size from
  1240 px), filters (`CatalogFilters`: sheet below 1240, a `SidePanel` sidebar at ≥ 1240
  (`cards-filters`, folds away) with `aria-expanded` groups remembered in `rb_cards_facets`; one
  visible heading per group: in the sidebar the group's own legend or label is `sr-only`
  (`ChipGroup hideLegend`) and the "Base printing only" switch is not collapsible; the "Match"
  and, in the sheet, "Collection" tri-states show their label), active chips, grid/list results,
  pagination and states. "Clear filters" appears once, at the end of the active filters row
  (every active filter has a chip there); the sidebar has none (S24 r). The sheet keeps its footer
  "Clear". URL parameters mirror the API names (`params.ts`:
  parse/serialize/round-trip; text search debounced with `replace`, other changes push; scroll
  restored per search string). The detail opens as a modal over the catalog at ≥ 860 px and as
  a page below; `navRegistry` entry `cards` is `spa`.
- `CatalogTable` — the table view (860 px and up, optional): 13 columns below 1240 in a horizontal
  scroll box (`min-width: 920px`); 16 with tags/foil/30 d at ≥ 1240 in `TableScroll fit`, so the page
  is the only vertical scroll and the header sticks below the topbar (owner feedback S22). Fitted, the
  cells are tighter, names and types wrap between words, a price stacks over its trend chip, and the
  box is a size container: below 1100 px the tags, foil and 30 d columns are hidden (the sidebar open
  at 1240–1440 px), so nothing is clipped. In table view the page asks for the wide width
  (`data-width="wide"`). Sortable headers with `aria-sort` (price and trends start descending).
  Numbers use `tabular-nums`.
- Cards page (visual feedback 2026-12-10, Prueba A): there is no preview column any more (`CatalogPreview` was removed): every grid tile and table row is a link that opens the card detail. Views are Grid and Table only (`rb_cards_view` `grid` | `table`; a stored `list` opens the grid). Per page is 50, 100 or 200 (default 50; an old 48/96/192 falls back to 50). In grid view, from 860 px, a slider plus a number box (1 to 8, `rb_cards_cols`, default 6) set the cards per row. Every card image box is one 63:88 box (`CardImage` `shape="portrait"`, image `height: 100%` + `object-fit: cover`); Battlefields use the 88:63 `landscape` shape (`cardShape(card)`) and the grid shows the page's Battlefields in their own "Battlefields" section below the other cards. `CardHoverZoom` (`components/card`) shows the full image 320 px wide on a mouse hover (`(hover: hover)` only) over a grid tile image and a table image cell. The filter groups start collapsed when `rb_cards_facets` holds nothing.
- `CardDetailRoute` — the `/cards/:setId/:cardId` route: reads the outlet context (`page` or
  `modal` with `siblings` + `onClose`), handles loading/404/error states and the modal presentation
  (prev/next through siblings, Esc/backdrop/× close).
- `CardDetailView` — the detail content in S7 section order (image, header, bans, prices, chart
  slot, text, attributes, copies, printings, related, decks); the bans section lists the active
  bans of `ban_info` ("1v1: banned since …", or "Legal in 1v1 and 2v2" when none is active) and
  each upcoming one (`active: false`) as a separate gold notice (`role="note"`, clock icon):
  "Banned in 1v1 from 23 Nov 2026" plus its reason. Layout (owner feedback 2026-12-10): the sheet is a
  size container, so the columns follow the modal's width, not the window's: one column, two from a
  640 px sheet, three from 900 px (`@container`, every track `minmax(0, 1fr)`, so the price chart
  shrinks to its column and never covers Attributes). The card image is the top of the left column
  (landscape box for a Battlefield). The Previous (left, points left) and Next (right, points right)
  arrows sit in their own row above the sheet. Other printings show a 36 px thumbnail before the
  name (zoom on hover with `CardHoverZoom`). Related cards is a full-width banner at the bottom, a
  strip of link tiles that scrolls sideways; its caption comes from `related_source`.
- Two-type cards (owner decision 2026-12-02): a card stored as "Unit Gear" has `type` Unit (the
  primary one) and `types` `['Unit', 'Gear']` (`CardSummary.types`). `useEnumLabel().typeLabel(
  supertype, type, types)` and `typesLabel(type, types)` write every type in the stored order, so
  the card detail (header and Attributes), the catalog grid placeholder, table and
  the card search show "Unit Gear" ("Champion Unit Gear" with a supertype). `GET /cards` lists the
  card under both type filters (Unit and Gear), so the catalog filters and the deck card browser
  find it under either. `CardMini`, the deck rows and the deck stats keep the primary type: a
  `Unit Gear` card is grouped and counted once, under Unit.
- `CardCombobox` — reusable card picker (`import { CardCombobox } from '@/catalog'`). ARIA 1.2
  editable combobox with list autocomplete: it searches `GET /cards` as you type (2 or more
  characters, 250 ms debounce, `sort=name`, `per_page=20`, the previous request aborted, results
  cached by `useCardSearch`). Props: `label` (+ `hideLabel`), `onSelect(card)`, `filters` (any
  `GET /cards` param, e.g. `{ base_only: true, exclude_supertype: ['Token'] }` for F3/F5 pickers),
  `placeholder`, `autoFocus`, `clearOnSelect` (default `true`), `id`, `className`, `inputRef`.
  The search also matches ability text and tags, so the options are ranked by name: exact name,
  then names that start with the query, then names that contain it, then the rest (case and accents
  ignored, API order kept inside each group); Enter takes the first, so a text-only match never wins
  over a name match. The popup has an opaque background (`--bg-0` under the panel tone) and stacks
  above what follows it (`--z-popover`).
  Keys: ↓/↑ (wrapping), Home/End, Enter, Esc (closes, a second Esc clears), Tab. Loading, empty,
  error and offline states (no request while offline unless cached) are announced through a polite
  live region together with the result count and the active card. The popup stays inside the
  component, so it also works inside a `Modal` (`--z-popover`). The topbar uses it at ≥ 1240 px as
  the global "Search cards" box; `/` focuses it from anywhere except an editable field, and
  choosing a card navigates to `/cards/<set>/<id>` with state `{ fromCatalog: true }` (a modal
  over the catalog at ≥ 860 px). Below 860 px the popup is as wide as its field (it ran past the
  sheet's edge, S24 p); from 860 px it may grow to 420 px past a narrow field.
- `useSearchNavigation()` — `{ current, go }` for the screens whose filters live in the URL
  (catalog, collection, products). The router applies a navigation inside a React transition, so the
  rendered `useSearchParams` can lag behind it; `current()` is the search of the last `go()` until the
  rendered location changes again, and every params helper builds its next search from it, so a
  change made before the page rendered the previous one never drops it.
- `queries.ts` — `useCardDetail(setId, cardId)` (key `['cards', 'detail', …]`, 5-minute stale,
  no retry on 404); `useGameMeta()` (1-hour stale) and `useCardList(params)` (`keepPreviousData`,
  5-minute stale) for the catalog. List endpoints keep `meta` via `requestWithMeta` (the F2-c
  envelope carries `meta` next to `data`).

Device storage keys: `rb_cards_view` (`grid` | `table`), `rb_cards_cols` (cards per row, 1 to 8), `rb_cards_facets` (open filter
  groups, none open by default), `rb_collection_facets` (the same for the Collection filters), `rb_price_range` (chart range), `rb_cards_scroll` (scroll per search string),
  `rb_panel_<id>_v1` (folded side panels, see "Shared primitives") — all
  through `lib/storage.ts`, invalid values fall back to defaults.
- `context.ts` — the outlet context type (`presentation`, `siblings`, `onClose`).

`catalog` sits in the `shell`/`account` boundary group (it may import everything below, never
`app`; `locations` and `wishlists` only through their index). "Manage in the collection" is a router link to `/collection`; "In my decks" lists deck
names without links (when this was written `in_decks[].deck_id` was the old `rbdecks` id; it is
the decks v2 id since the card detail read decks v2, and `rbdecks` was dropped in F11-f). The detail data comes from `getCard` (`GET
/riftbound/api/v1/cards/<set>/<id>`, F2-d); the MSW handler serves the `cardDetail` fixture.

## Collection (F3-g)

`frontend/src/collection/` is the `/collection` screen (nav entry `collection` is `spa`). Below 1240 px it is a grid or a list, and until F3-h it is the same
layout on a desktop.

- `params.ts` — URL ⇄ `GET /collection` params (F3-b names): defaults `sort=number`, `per_page=50`
  are never written, invalid values are dropped, any change but `page` returns to page 1.
  `queries.ts` — `useCollectionList` (key `['collection', 'list', <query>]`) and one mutation hook per
  write (`useAddLine`, `usePatchLine`, `useDeleteLine`, `useSplitLine`, `useKeepPlayset`); every mutation
  refreshes `['collection']` and `['cards']` (the owned counts of the catalog).
- `CollectionPage` — header with the summary line, summary strip (copies, unique, value), search
  (`DebouncedInput`, writes `q`), toolbar (filters sheet with the count of active ones, sort, direction,
  grid/list; the start view comes from the `collection_view` preference, `table` meaning the list,
  Auto the grid), removable chips, `Pagination`, and a floating "Add card" button (sticky in a
  dock after the results, so the last rows scroll clear of it; not shown over an empty collection,
  whose empty state has its own add button). States: skeleton, empty collection, empty filters, error
  with retry, offline (the button and every edit control are disabled with
  `common:offline.editDisabled`).
- `CollectionItem` — tile or row. A group whose `playset_short` is true gets an outline **and** the text
  "Playset incomplete (kept/size)"; `kept` comes from the API (`CollectionGroup.kept`).
- `LineSheet` — the lines of a group: quantity stepper, condition and language selects, purchase price,
  selling switch, copies to sell, sale price. Each change is a `PATCH` that sends the change time the
  server last returned (`if_updated_at`, `useLineSaver`); saves of one line run one after another, typed
  numbers wait 500 ms, and a failure (`stale_line` included) shows the translated message and reloads the
  list. "Split copies" splits, "Delete" asks first and then offers "Undo" for 8 s (it posts the
  deleted line back). The "keep a playset" checkbox calls `keep-playset`.
- `AddToCollectionDialog` (owner feedback 2026-12-10 S11, replaces `AddSheet`) — a dialog that fills the window
  (`Modal size="full"`, full screen below 860 px) and looks like the Cards page: search, the Cards filter groups
  (`CatalogFilters scope="add"`, collapsed by default, local state through `useLocalCatalogParams`) and a grid of select tiles
  (`catalog/CardBrowser.tsx`, `CardGrid` with `action="select"`, 50 per page) next to the Add panel (`AddPanel`: foil,
  copies, condition and language, both required and defaulting to NM and English, purchase price, selling, location). It is
  mounted by the Collection page and by the card detail ("Add to collection" in My copies, `initialCard`). It stays open for the
  next card: after an add the selection and search are cleared and the search is focused; the choices (condition,
  language, price, selling) are kept for the browser session in `sessionStorage` `rb_quick_add_v1` (`quickAdd.ts`, never in the URL; the set and the
  location are not stored). Enter in the search chooses the best name match and moves focus to Add; Enter again adds it. 
  The rest of this bullet describes the old sheet's session list: Enter in the search adds the highlighted card with the current choices
  (`CardCombobox` `onEnterSelect`). Foil on a card without a foil version shows
  `errors:code.foil_not_allowed` and posts nothing. "Added in this session" lists the last 10
  adds (one row per line; repeated adds that merge into it sum up) with "Undo": a line the
  session created is deleted (the toast offers to put it back), copies merged into an existing line
  are taken off it with a `PATCH` of `qty` guarded by `if_updated_at`. Offline disables adding and
  undoing.
- The playset size is set in `/account/interface` (`collection:settings.*`, `PATCH /me/prefs`
  `playset_size`, empty = 3). Condition and language labels live in the `enums` namespace.
- From 1240 px (F3-h) `CollectionPage` renders `CollectionDesktop` instead of `CollectionMobile`; both use
  `useCollectionScreen` (URL params, the list, the open sheets). Desktop (`data-width="wide"`): sticky
  facet sidebar (`CollectionFilters variant="sidebar"` in a `SidePanel`, `collection-filters`; owner feedback 2026-12-10 S12: every group is a
  collapsible group like the Cards filters (`components/ui/CollapsibleGroup`, header button + chevron, a count next to the name when it is
  filtering), all collapsed until opened, the open groups remembered in `rb_collection_facets` and shared by the sidebar and the phone
  sheet; the Cards filter sheet below 1240 px uses the same collapsible groups, collapsed by default; Foil,
  En venta and Con precio de compra show their label, S24), `SummaryBand` (value, cost, profit in € and % with a written
  sign, lines, unique, on sale, % foil), toolbar (count, sort, direction, page size 25/50/100/200,
  grid/table; table is the default when the preference is Auto), and `CollectionTable`.
- `CollectionTable` — one row per card and foil with its lines folded below (expand button with
  `aria-expanded`); single-line cards are edited in their own row. It fits the content column at
  1440 px with the filters open and at 1280 px with them folded (S24 q): no fixed minimum width,
  4 px cells, 32 px thumbnails, 48/64 px number and money inputs, condition and language selects of
  68 px that show codes ("NM", "FR"; `label` attribute; the full name is the option text and the
  `title`) and "—" for no value, and abbreviated headers ("Sale", "Sale pr.", "P/L €", "P/L %",
  "Upd."; `collection:table.short`; "To sell" is short enough and shown whole) with the full name in `title` and
  `sr-only`, so the column header keeps its full accessible name. `LineCells` holds the seven editable
  cells (copies, to sell, on sale, sale price, condition, language, purchase) and saves like the line
  sheet. Sortable headers carry `aria-sort`: number, name, copies, market, profit €, 7 d, updated.
- Selection (`useSelection`, forgotten when the filters change): a box per line, per card (indeterminate
  when partial) and per page; when the page is only a part of the result, "Select all N filtered
  lines" reads the ids page by page (`fetchFilteredLineIds`, at most 1000 lines). `BulkBar` (sticky,
  while something is selected): condition, language, on sale, copies-to-sell rule (all / none / keep N),
  prices; apply and delete go through a `ConfirmDialog`, delete offers "Undo" for 8 s (it posts
  the deleted lines back). "Location" (F16-x): "Keep current locations" (default, sends no
  `location_id`), the user's locations in order (locked ones disabled) and "Unassigned" (`null`);
  when the selected lines loaded on the page are in more than one place it says "Mixed: lines keep
  their locations unless you pick one", the confirmation names the target, a bulk change also
  refreshes `['locations']` and a 409 `location_locked` shows its codes in the bar (`role="alert"`).
- From 1600 px `CollectionPanel` (380 px, a `SidePanel`, `collection-detail`) shows the clicked row's card: image, totals, 30-day `PriceChart`
  (foil series for a foil group), lines, the decks using the card (`in_decks`) and a link to the card page.
- Import and export (F3-i): "Export" (toolbar on the desktop, header on a phone; off offline) opens
  `ExportDialog`: format RBAPP or Cardmarket (Cardmarket forces "only what is on sale"), scope all / the
  current URL filters (`exportQuery` in `params.ts`, no sort or paging) / on sale. The file comes from
  `requestFile` in `api/client.ts` (same timeout, credentials and `ApiError` as `request`) and is saved
  through a Blob and a temporary link with the `Content-Disposition` name; the toast counts
  `X-Rows-Exported`. "Import" (header and empty state) opens `/collection/import`, `ImportWizard`:
  `StepIndicator` (`aria-current="step"`; not the numeric `Stepper`) over four steps. File (`.csv` read
  with `FileReader`, or pasted text; empty and over 2 MB are refused before any request; the
  `import.formatHint` line also says the columns may be separated by `,` or `;` (2026-12-02; the
  server detects the separator, the browser never parses the file); F5-n:
  "Download example file" saves `rift-manager-collection-example.csv`, a BOM + the RBAPP export
  header + 6 OGN rows built in the browser from `collection/importExample.ts` with `lib/saveBlob.ts`
  (shared with `ExportDialog`), no request, also offline; byte-identical to
  `tests/fixtures/collection_import_example.csv`, which `tests/test_collection_import_example.py`
  previews with every row OK), review
  (`POST /collection/import/preview`: summary, status filter, a table from 860 px with a sticky header
  and a list below, the summary as a side column from 1600 px; reasons from `import.reason.<code>`),
  mode (add, or replace behind a `ConfirmDialog` with the number of cards) and result
  (`POST /collection/import/commit`, then `['collection']` and `['cards']` are refreshed).
  Only OK rows load (owner request 2026-12-03): the review says "Only rows without warnings or
  errors are loaded; fix the others with the suggested id or name and upload the file again (rows
  already loaded are skipped)." whenever a row will not load, and "No row will be loaded. Continue
  to get the result file with the suggestions." when none will (Next stays enabled while the file
  has rows, so the result file can still be had). The table gains Charged (`S` for an `ok` or
  `skipped` row, else `N`, as the result file will say), Similar id and Similar name; the phone list
  shows "Suggested: #66 · Ahri, Alluring". A row whose `charged` cell is `S` is status `skipped`
  ("Already loaded", neutral badge, its own filter when there is one; the summary adds "Already
  loaded: N"). The result step says "Loaded N rows, not loaded M." (plus "K rows were already loaded
  and were skipped.") above the F3-e counters, and "Download result file" saves the CSV the server
  built (`result_file {name, text}` of the commit answer) with `lib/saveBlob.ts` from memory (no
  request; a keyboard button with its hint as description). The example download is unchanged.
  `import_expired` returns to the first step with the reason; `import_format_unknown` is shown there.
  Offline the wizard says `common:offline.editDisabled` and its actions are disabled.
- ESLint: `collection` may import everything below `app`, like `catalog`.

## Decks rules library (F5-b)

`frontend/src/decks/rules/` is the TypeScript twin of `app/services/deck_rules.py` (F5-a), for instant
feedback in the deck editor; the server stays authoritative. Import it through `@/decks/rules`.

- Functions, same semantics, issue order and params as Python: `validate` (issues + `completeness`),
  `canAdd`, `canMove`, `hardLimitViolations`, `applyLegend`, `applyChampion`, `autoRunes`
  (`Math.floor(x + 0.5)`, not `Math.round`), `deckDomains`, `sortNames` / `compareNames` / `nameKey`.
  Pure: inputs are never mutated and the operations return a new deck. An unknown card throws
  `UnknownCard` (`ref = [set, id]`); an unknown mode, zone or move throws `RangeError`.
- Rule values are never hardcoded: build a `RulesContext` (`{deck, modes, domains}`) from
  `GET /meta/game` with `rulesFromMeta(meta)` (`null` when the payload has no `rules.deck`) and pass
  it to every function that needs it. `DEFAULT_RULES` is for tests only (a test fails when a non-test
  file uses it, and another keeps it equal to the backend `DECK_RULES`, `GAME_MODES`, `DOMAINS`).
- `Cards` is a `Map` keyed by `cardKey({set, id})`; build it with `makeCards([[ref, card], ...])`. Any
  `CardSummary` works as a card; map order matters only to `autoRunes` (first rune of a colour). A
  two-type card ("Unit Gear", 2026-12-02) reaches the rules with its primary `type` (Unit), so it
  fits, counts and takes one slot as that one type (shared cases `*-unit-gear*`).
- Names: `nameKey` = Python `name_key` with `toLocaleLowerCase('en')` for `casefold()` and Python's
  whitespace set for `split()`; names compare by code point (not UTF-16 units, never `localeCompare`).
  `casefold` and `toLocaleLowerCase('en')` differ only for a few characters no card uses today (`ß`,
  ligatures such as `ﬁ`, final sigma); the server result wins if they ever disagree.
- Tests: `cases.test.ts` runs every case of `tests/fixtures/deck_rules_cases.json` (read with `fs`
  through `src/test/deckRulesCases.ts`, never bundled) and checks the file (unique ids, the Python
  runner's ops, the Python issue codes and hard rules); `rules.test.ts` covers purity, errors, values
  from the context and names. A rules change lands in Python, the cases file and here together.
- ESLint: `decks` may import everything below `app`, like `catalog`; `decks/rules` (tests apart) may
  import only its sibling modules (no `@/` alias, no package, no `node:`) and no DOM globals.

## Decks UI (F5-h)

`frontend/src/decks/` holds the decks screens (nav entry `decks` flipped to `spa` at `/decks`, icon
`decks`, top, bottom, hub and "More"; strings in the `decks` namespace). API: `docs/api.md` → "Decks
(F5-d)", "Deck import/export (F5-e)", "Deck sharing (F5-g)". Unit doc:
`docs/requirements/F5/F5-h-decks-ui-mobile.md` (stage 1 read-only, stage 2 editing). Not here:
desktop/wide layouts (F5-i), versions and diff screens (F5-j), offline cache (F5-l), public page
(F5-m).

- `queries.ts` — `useDecks` (`['decks', 'list']`), `useDeck(id)` (`['decks', 'detail', id]`, no retry on
  404), `useDeckVersions`, `useDeckVersion` (for F5-j) and `useDeckRules` (`rulesFromMeta` of
  `/meta/game`: rule values are never hardcoded).
- `DecksPage` (`/decks`): one column (max 760 px) below 860 px, a grid from there (see "Deck list
  grid" below). Each deck: name (link), mode badge,
  legend as `Tag, Name` (`labels.ts::cardLabel`, like the text export) and champion, deck domain pips,
  "Main n/39 · Runes n/12 · Battlefields n/3 · Sideboard n/10", one legality badge per mode ("1v1:
  Legal"; a not legal one is a button that shows "Why it is not legal in <mode>" with the first three
  `issueShort` texts and "And N more", since `GET /decks` sends codes only), value and "N cards without
  price", "Updated <date>". States: skeleton, error with retry, "No decks yet", offline (cached list,
  creation disabled).
- Deck list grid (`DecksPage`, `DeckListToolbar`, `DeckCardActions`, pure `deckListParams.ts`): from
  860 px (`up('md')`, `data-layout="grid"`) the decks are a grid of cards
  (`repeat(auto-fill, minmax(280px, 1fr))`, page up to 1480 px); below it the same cards in one column
  (`data-layout="column"`). Each card adds the legend art (`CardImage` tile, decorative; a placeholder
  without a legend) and "Private" / "Public" / "Shared" (`share` first). A toolbar above the cards
  filters the loaded list on the client: "Search decks" (debounced, name without case or accents),
  Mode, Legality ("Legal in its mode" / "Not legal in its mode", `legal[deck.mode]`) and Sort (updated
  newest/oldest, name, value), in the URL as `q`, `mode`, `legal`, `sort` through
  `useSearchNavigation` (the search replaces the entry, the selects push one, so back and forward
  step through them); "Clear filters", "N of M decks", and "No decks match" (with Clear filters) apart
  from "No decks yet" (no toolbar). Per card: "Open <name>" and "More actions for <name>" (a small
  `Popover`, disabled offline) with Duplicate (`POST /decks/<id>/duplicate`, #107; toast "Duplicated as
  <name>." with Open), Copy deck text (the export read as text and copied; there is no download, owner
  2026-11-06), Copy share link (creates the link when missing, then copies it and shows it), Stop sharing
  and Delete deck (the editor's confirmation; toast "Deleted <name>.", no undo). No action leaves
  the list. `Popover` gained `size="sm"`, `disabled` and a `children(close)` form.
- `DeckView` (`/decks/:id`, unknown or another user's id → the not found page): header (name, mode,
  version, date), sticky "Deck summary" bar under the topbar (main, runes, legality chips, value),
  "Legality" region with one group per mode listing every issue as a sentence, "Sections" list from
  `completeness`, a "Cards not in the catalog" region for `unknown_cards`, then `DeckSections`:
  collapsible `details` in the order Legend, Champion, Main deck, Battlefields, Runes, Sideboard and
  "Workbench (not counted)" only when it has cards; rows show thumb, name, `×qty`, type, domain pips
  and price (energy, power and might chips, alt-arts badge; Main and Sideboard grouped by type).
- `issues.ts` — `issueMessage(t, {code, params})` (`decks:issue.<code>`, i18next `context` `missing` /
  `over` for the sized codes and the `reason` of `card_off_identity`; zones as `decks:zoneIn.<zone>`),
  `issueShort(t, code)` and `hardLimitMessage(t, {rule, max, name?})` (`decks:limit.<rule>`, the
  `deck_limit_exceeded` params). `issues.test.ts` fails when an `ISSUE_CODES` code or a `HARD_RULES`
  rule has no message: a new code needs its texts in `decks.json`.
- Editing (stage 2, `useDeckEditor.ts` + pure `editor.ts`): the local content is the truth while
  editing; `editor.ts` holds the plain operations (`addCopy`, `removeCopy`, `moveCopy`,
  `knownContent`, `unknownRefs`, `contentValue`, `toDeckCard`) and never checks a rule. Every control
  asks the rules library first (`canAdd`, `canMove`, `applyLegend`, `applyChampion`, `autoRunes`,
  `hardLimitViolations`, `completeness`, with `useDeckRules` values): a refused "+" or move button is
  disabled with the reason (`issueMessage`) as `title` and `aria-describedby`, so a hard limit is never
  reachable. Rows: "−"/"+" (main, sideboard, workbench, runes), "To main / To side / To bench" moves
  (one copy), "Remove" for legend, champion and battlefields. Removing a line, a battlefield or a slot
  pushes a toast with "Undo" (the deck goes back to how it was). Cards come from the card browser
  (the desktop pane, or the mobile sheet below) with the filters of `pickFilters` (legend `type=Legend`; champion `type=Unit&supertype=Champion&tag=<legend
  tags>`; runes `type=Rune&domain=<identity>`; battlefields `type=Battlefield`; main and sideboard
  `type=Unit|Spell|Gear` without tokens); a picked card is checked first (`editor.pick` returns
  whether the deck took it) and refused with a toast. A
  new legend that purges runes or the champion says so with "Undo". "Auto runes" loads the base runes
  of the identity (`useRuneCards`) and calls `autoRunes`. The completeness, summary counts and value
  update at once; the legality shown is the server's, as of the last save ("Legality as of the last
  save." while unsaved).
- Autosave (D-F5-3): 1 s after the last change `PUT /decks/:id/content`; status line "Not saved yet." /
  "Saving…" / "All changes saved." / "Changes not saved: <reason>" + "Try again" (a
  `deck_limit_exceeded` reason comes from `decks:limit.<rule>`; the local deck is kept) / "Offline:
  editing is disabled.". Leaving the screen inside the debounce still sends the last change. A content
  over a hard limit is never sent (decision A): a banner lists the violations until they are fixed. A
  deck with cards missing from the catalog cannot be edited or saved until "Remove cards not in the
  catalog" (never removed silently).
- Actions (`DeckActions.tsx`): "Rename or change mode" (`PATCH`, only the changed keys; a taken name
  shows "You already have a deck with this name."), "Save as version" (optional note, `POST
  …/versions`; disabled until everything is saved; refreshes the versions list), "Versions" (the
  modal below), "Export" (a `Popover` menu, disabled offline; owner 2026-11-06: export goes to the
  clipboard, never a downloaded file): "Copy decklist" reads `GET …/export?format=text` and writes
  it with `navigator.clipboard.writeText` ("Decklist copied."); when the clipboard refuses, a
  "Copy decklist" modal shows the text in a read-only, labelled textarea ("Could not copy: select
  the text and copy it."); "Share deck" opens the "Share link" dialog (create / copy / stop
  sharing, `POST`/`DELETE …/share`; the public page `/d/:slug` is F5-m), "Delete deck"
  (`ConfirmDialog`, then back to `/decks`). On `/decks` (`DeckCreate.tsx`): "New deck" (name + mode, `POST /decks`, opens it) and "Import" (textarea, name,
  mode and one button, owner feedback 2026-11-05: there is no Preview button). The "Deck text" box shows an
  example deck as its native `placeholder` (F5-n: `decks/importExample.ts`, a Jinx Fury/Chaos deck of
  real OGN cards in the F5-e format, byte-identical to `tests/fixtures/deck_import_example.txt`, which
  `tests/test_deck_import_example.py` parses without a warning); it is never sent (an empty box still
  says "Paste the deck text."), the hint stays its description, `::placeholder` is `var(--muted)` at
  full opacity. "Import deck" checks
  the text first (`POST /decks/import/preview`): no warnings imports at once (`POST /decks/import`)
  and opens the new deck; any warning (hard limits included) stops there, the validation panel (to
  the right of the fields from 860 px, below them on a phone) shows the counts, the sections in the
  chosen mode (`39/39 main deck`, ...) and every warning in words (`decks:importReason.<code>`,
  hard limits with `decks:limit`), and the button becomes "Import anyway" (the import always loads).
  Editing the text turns it back into "Import deck" and the panel says the text changed.
  Offline disables every write.
- Versions modal (`DeckVersions.tsx`, F5-i step 6): `GET …/versions` newest first, each row
  "Version N" with a "Current" badge on the current one, date and note ("Restored from version
  3."). A disclosure button ("Changes in version N", `aria-expanded`) opens a region with the diff
  against the next older version (`GET …/diff?a=<older>&b=<seq>`, `useDeckDiff`, never cached as
  fresh because autosave rewrites the current version): one block per zone with changes, "+1
  Rakelstake", "−1 Hush", "Discipline 2 → 3" (names from the diff's `cards`), "No changes." when
  nothing changed and "First version." for the oldest (no request). Older rows have "Restore"
  ("Restore version N", disabled offline and with "Wait until the changes are saved." while the
  editor is not saved), a `ConfirmDialog` "Restore version N?" / "Your current deck stays in the
  history as a version.", then `POST …/versions/<seq>/restore`: the 201 `VersionDetail` plus the
  head becomes the editor's deck through `editor.reset(detail)` (content, book and server deck
  replaced, the revision marked saved, `deckKey` seeded), so the open editor shows the restored
  cards and the autosave never sends the replaced content; the modal closes with "Version N
  restored as version M.". Errors are toasts; the list has loading, error with retry and empty
  states. `Popover` gained `headingLevel` (the Export menu uses an `h2` under the page `h1`).
- Two-pane editor (F5-i step 2, `docs/requirements/F5/F5-i-editor-design.md`): from `lg` (960 px,
  `useMediaQuery(up('lg'))`) and only while editing is possible (`editor.canEdit`: rules loaded,
  online, no unknown cards) `DeckView` puts `CardBrowser` left of the workspace (`data-layout=
  "two-pane"`, page max 1500 px; the browser column is sticky under the 56 px topbar, as tall as the
  rest of the viewport, with its own scroll). The workspace keeps its place in the React tree, so the
  layout can flip without resetting it; below 960 px, offline or before the rules load everything
  stays one column (760 px) as in F5-h. In two panes `DeckSections` gets `addCards={false}`: no
  per-section `Add cards` button (Auto runes and the row controls stay). `CardBrowser`: tabs Legend,
  Champion, Main deck, Battlefields, Sideboard, Runes (arrows, Home, End; Main by default), "N cards
  for <section>", a debounced search (`DebouncedInput`, 300 ms, sent as `q`), a grid of 48 tiles per
  page from `useCardList` with `pickFilters(zone)` (exported by `browserFilters.ts`; the sideboard
  uses the main deck filters) and `sort=name`, and `Pagination`; tab or search changes go back to
  page 1. A tile is one button ("Add <name>", "Choose <name>" on Legend and Champion) with only the
  copies already in the deck (`copiesInDeck`, "×2"; no energy or might circle: the art shows them);
  a click calls `editor.pick(card, zone)`. On the other tabs a tile the rules refuse
  (`editor.addReason` with the card added to the book) is `aria-disabled` with the reason as `title`
  and description, and does nothing.
- Mobile card browser sheet (F5-i decision 4, `AddCardsSheet.tsx`): in the one-column editor, while
  `editor.canEdit`, each section (Legend, Champion, Main deck, Battlefields, Runes, Sideboard; not
  the workbench) has an "Add cards" button ("Add cards to the main deck"; none while the legend or
  champion slot is full, none offline or with unknown cards) that opens a `Sheet` "Add to <section>"
  with `CardBrowser zone=<section>`: the same browser without the zone tabs (counter, search,
  filters, chips, tiles, pagination). Adding keeps the sheet open, the tiles' copies and the section
  behind follow at once (the editor is shared); choosing a legend or champion closes it (`onChosen`).
  "Done" (sticky at the bottom), Escape and the backdrop close it and focus returns to the button
  (to the section's summary when a filled slot took the button away). In the sheet the filters are
  inline: the `Filter` button (`FilterToggle`, `aria-expanded`) shows the "Filter cards" group under
  the search (`InlineFilters`), because the `Popover` panel would be clipped by the sheet's scrolling
  body and its Escape would also close the sheet. Desktop two panes are unchanged.
- Card zoom and art switch (owner request 2026-11-06; frontend only, no API change). Every deck
  row's thumbnail is a button "View <name>" (`decks/CardZoom.tsx`) that opens a `Modal` with the
  full image (`CardImage size="full"`, the placeholder when there is none), the name as title, the
  printing code (`OGN-310`) and Close; Escape and the backdrop close it and focus returns to the
  thumb. Card browser tiles keep their click-to-add and get a magnifier "View <name>" in the bottom
  left corner, a sibling of the tile button inside its `li` (no nested buttons; the click never adds).
  A deck line is one printing, so a row whose card has alt arts (`variants > 1`) or whose name has
  another row in the section shows its printing code (`data-slot="printing"`), and rows of one name
  sit side by side (first appearance, then code). With an editor the "N alt arts" badge is a button
  "Change art of <name>" (disabled with the reason offline, before the rules load or with unknown
  cards; a plain badge without an editor) that opens "Choose art for <name> (<section>)"
  (`decks/ArtSwitch.tsx`): the printings of `GET /cards/<set>/<id>` (`useCardDetail`; each
  `CardMini` has `market` and the caller's `owned_total`) with thumb, code, rarity, price and "You
  own N". In main, runes, sideboard and workbench each other printing has a −/+ stepper: + moves one
  copy from the row's printing, − moves it back, so the section keeps its copies ("This section
  keeps 3 copies of Discipline."; + is disabled with "OGN-310 has no copies left to move."). Legend,
  champion and battlefields choose one printing with radios. Apply is one `editor.changeArt(zone,
  moves)` edit (pure `setPrinting` in `editor.ts`, no rule asked because the copies per name do not
  change; the new printings join the book via `printingCard`, so rows, legality and value read them),
  autosaved, with an "Art of <name> changed." toast and Undo; Cancel changes nothing. The copies
  limit still counts by name, so 3 copies over 3 printings are legal and a 4th is refused. A
  `Modal` over a `Modal` (a zoom inside the phone card browser sheet) closes only the top one.
- Browser filters (F5-i step 3): a `Filter` button next to the search ("Filter, N active" when
  filters are on) opens a `components/ui/Popover` (non-modal dialog under the button: focus moves in,
  Escape and the close button return it to the button, a press outside closes it) with the groups
  Card (Domain, Type, Rarity), Cost & Might (Energy 0..7+, Power 0..3+, Might 0..7+: one value per
  group, `min=max=value`, the top value is `min` only), Advanced (Set, Tags) and Status (Owned only =
  `owned=owned`), plus Clear filters. `decks/browserFilters.ts` (pure) merges the choice over
  `pickFilters(zone)`: a list only narrows the zone's list (values outside it are ignored, never
  widened; `domain_match` stays the zone's, so with a legend a domain choice means "cards of these
  domains only"). The zone limits the values: Type only when the zone takes several types, Domain =
  the legend's domains (and Colorless) or every game domain without a legend, Tags = the legend's
  on Champion, else the answer's top tags; costs and tags only on Champion, Main and Sideboard. A
  tab change keeps the filters that apply to the new zone and drops the rest; any change goes back to
  page 1. Counts come from `meta.facets` of the same answer (domain counts are hidden under the
  legend's `subset` match, where they would not match the result; costs have none). The choice shows
  as removable chips under the search ("Active filters") with Clear filters. No keyword, ability,
  legal-only or available-to-add controls until the API serves them.
- Workspace tabs (F5-i step 4): under the header, actions, save state, limit banner and sticky
  summary, a "Workspace view" tablist `List | Stats | Collection` (Collection: F5-f, below; arrows, Home, End; local state, not in the URL;
  the same on phones and in two panes). List holds Legality, Sections, Cards not in the catalog and
  `DeckSections` as before (kept mounted, so folded sections survive); Stats renders `DeckStats`
  from `editor.content` and `editor.book`, so it follows every edit. `decks/deckStats.ts` (pure)
  counts the main deck by copies, skipping printings the book lacks: tiles Main deck, Avg energy and
  Avg might (over the copies that have the value, "—" when none), Power cards (power > 0, owner
  decision); Energy curve 0..9 and 10+ stacked by Unit / Spell / Gear / Champion (Champion =
  supertype `Champion`; no energy or another type = no bucket); Power & runes by domain (cards,
  power, runes from the runes zone, each with its share of the column's sum; a multi-domain card
  counts fully in each domain, a card without a colour under Colorless); Unit might 0..11 and 12+
  (units only); Keywords by copies (`DeckCard.keywords`, from the ability text, approximate: the UI
  says so). Each chart is a `figure` named by its title, its bars `aria-hidden`, with the values in a
  visually hidden list; bar colours are tokens (`--cyan`, `--orange`, `--muted-2`, `--gold`) and the
  domain colours of `lib/domains.ts`. An empty main deck shows "Add cards to the main deck to see
  its stats.". No Full Art tab until step 5.
- Deck vs collection (F5-f): a third workspace tab, `List | Stats | Collection`
  (`decks/DeckCollection.tsx`). It reads `GET /decks/:id/vs-collection` with TanStack Query (key
  `['decks', 'vs-collection', id]`, `useDeckVsCollection`), mounted only while the tab is open. Every
  saved change of the deck (autosave, the unmount flush, a restore through `editor.reset`)
  invalidates that key, so the comparison follows the edits once they are saved: the autosave's
  1 s debounce is the debounce (a burst of edits is one save and one read), and while the editor has
  unsaved changes the tab says "Shows the deck as last saved; it updates after the next save.".
  Tiles: Cards missing (the missing copies added up), Cost to complete (`cost_eur`, with "N cards
  without price" when `unpriced` > 0), Value you own (`owned_value`). Below, the missing names
  grouped by the section that first uses them, in the API order: thumbnail, name, "Need N · Have H ·
  Missing M" and the price of the missing copies (`market x missing`, "No price"). A deck with
  nothing missing says "You own every card of this deck.". Loading is a skeleton, a failed read an
  `ErrorState` with retry; offline the last answer stays (read-only) and with none the tab says it
  needs a connection. "Add missing to wishlist" (header of the tab; disabled with its reason when
  nothing is missing, while loading or offline) opens `decks/MissingToWishlist.tsx`, a dialog with
  the user's lists from `GET /wishlists` (`useWishlists` and `WISHLISTS_KEY` from the `@/wishlists`
  index) as radios, the starred list marked and chosen first, "N cards will be added, each with only
  the copies this deck misses." and the 100-card note. Add posts `POST /decks/:id/missing-to-wishlist
  {wishlist_id}` and refreshes the wishlist queries; the toast says "Added N cards to <list>." plus
  "M already there were updated." (or "Updated M cards already in <list>." / "<list> already has
  every missing card."), then "K could not be added because the list is full." and "K cards were
  capped at 99 copies." when the answer skipped some (that toast stays until dismissed), always with
  "Open list" → `/collection/wishlists?list=<id>`. A 404 (the list was deleted meanwhile) and any
  other error are shown in the dialog, which stays open. The action is not mirrored in the
  `DeckActions` row (it needs the comparison the tab reads). The header also has "Add deck to collection" (owner request 2026-12-24,
  `decks/DeckToCollection.tsx`, a `Modal` lg over `GET`/`POST /decks/:id/to-collection`, hooks `useDeckToCollectionPreview` / `useDeckToCollection`):
  a checkbox per zone with its copy count (all marked, empty zones disabled, no workbench); from 860 px each zone is a table, below it a list of cards;
  each line starts as one row with a printing select (the deck's printing preselected; options = the printings of that name) and a foil switch only for
  printings that can be foil (commons and uncommons); "Choose per copy" splits a line with several copies; condition and language required (NM, English,
  `OptionSelect required`); the location is `collection/LocationField` (suggests the default location, "Mark as default", the no-location error with its
  link). The summary ("N copies from M zones"), Cancel and Add sit in a bar pinned at the TOP of the dialog (`.topBar`, sticky), with
  the error next to them, so they stay in view on a long deck, on desktop and on a phone (owner 2026-12-24). Success: toast with "Open collection", collection, cards, locations and this deck's comparison refreshed; errors stay in the dialog. Tests: `decks/DeckCollection.test.tsx`
  over `withVsCollection` (`src/test/decks.ts`).
- Tests: `src/test/fixtures/decks.ts` builds the decks with the rules library (legality as the server
  computes it), including the shape of the owner's migrated deck (legend, champion, 39 main, 12 runes,
  3 battlefields, 8 sideboard); `src/test/decks.ts` installs them (`withDecks`) and records requests
  (`recordDeckRequests`).

## Charts

Charts are hand-made SVG components in `frontend/src/components/charts/`. There is no chart
library dependency.

- `PriceChart` renders a card's daily Cardmarket history: measured container width via
  `ResizeObserver`, `niceTicks` grid, date axis, an area gradient under the market line,
  a dashed foil line, keyboard navigation (arrow keys, Home/End, Esc), a crosshair tooltip
  and a screen-reader summary (`cards:chart.summary`). A "Show as table" button reveals a
  table alternative with the newest rows first.
- `Sparkline` is a compact 120×34 SVG line for small spaces; it turns green when the last
  non-null value is greater than or equal to the first, red otherwise.
- `src/lib/scale.ts` provides `linearScale` (with `.invert`) and `niceTicks` for the chart
  axes.

`CardPriceHistory` wires `PriceChart` into the card detail slot (`data-slot="price-chart"`),
adds a range selector (`30d`, `90d`, `1y`, `all`) and persists the last choice in
`localStorage` (`rb_price_range`).

## Build output

The service worker precaches every URL exactly once: the Workbox glob lists the files in `dist`
and the plugin adds `manifest.webmanifest` (no `includeAssets`, `includeManifestIcons: false`).
`check:dist` fails when a precache URL appears twice (F1 unit g: 40 entries/33 unique before,
33/33 after).

The production build writes `dist/.vite/manifest.json` (`build.manifest`). It lists the
chunks and what imports what; `altcha` must appear only behind the dynamic import of
`src/auth/RegisterPage.tsx`, never in the entry chunk of `/login`.

## Legal pages (F12-h)

**Drafts.** `/riftbound/app/legal/privacy` (Privacy notice), `/legal/terms` (Terms of use) and
`/legal/about` (About Rift Manager; `/legal` opens the privacy notice) are public: the routes have no
loader, make no API call and render outside the app shell (`src/legal/LegalLayout.tsx`: a
"Back to Rift Manager" link, the wordmark, the "Legal pages" navigation, the draft note, the page), so
signed-in and anonymous readers see the same page. A 401 from any call while one is open never sends the
reader to sign in (`src/app/unauthorized.ts`). Flask needs nothing new: `spa_bp` already answers every
extension-less path under `/riftbound/app/` with `index.html`.

- English only (owner feedback S21; the README's "ES/EN" is superseded). Text: the `legal` namespace
  (`src/i18n/locales/en/legal.json`): per page `title`, `intro` and `sections` (`title`, `text`
  paragraphs, an optional `list`, `after` paragraphs), rendered in catalog order by
  `src/legal/LegalPage.tsx`. The Riot disclaimer is one key (`riotDisclaimer`, nested with
  `$t(legal:riotDisclaimer)`); the contact is interpolated as `{{contact}}`.
- One file to finalise them, `src/legal/legalConfig.ts`: `LEGAL_DRAFT` (the note "Draft: not legal advice
  and not reviewed. Replace before go-live." on every page), `LEGAL_LAST_UPDATED` (ISO date, shown as
  "Last updated: 1 Dec 2026") and `LEGAL_CONTACT` (today `[contact e-mail to be set by the owner]`).
- Links: the auth panel (sign in, two-step, sign up) and the account area (`/account/*`) end with a small
  "Legal" link row (`src/legal/LegalLinks.tsx`); the sign-up form says "By creating an account you agree
  to the Terms of use and the Privacy notice." (`auth:register.agree`, both linked).
- Fonts: the OFL 1.1 texts of Manrope and Space Grotesk are `public/licenses/OFL-Manrope.txt` and
  `OFL-SpaceGrotesk.txt` (copied unchanged from the fontsource packages; copy again when a font package
  is updated), shipped as `/riftbound/app/licenses/...` and linked from About. The service worker never
  answers them with the shell (the navigation denylist skips paths with an extension). `check:dist` fails
  with `licenses/<file> is missing (the font licence must ship with the build)` or
  `licenses/<file> is not the SIL Open Font License 1.1 text`.
- `VITE_LEGAL_FINAL=1` (read by `scripts/check-dist.mjs` from the environment, not by the app): with it,
  `npm run check:dist` fails with `<file>: still contains the legal contact placeholder
  (VITE_LEGAL_FINAL=1)` for every built HTML/CSS/JS file that still contains the placeholder. Unset (today)
  it checks nothing, so CI stays green while the pages are drafts. At go-live the owner sets it in the CI
  job and on the build host.

Before go-live (owner; also in `docs/knowledge/ops-runbook.md` → "Legal pages before go-live (F12-h)"):
replace the texts with the approved ones, set `LEGAL_CONTACT`, `LEGAL_LAST_UPDATED` and
`LEGAL_DRAFT = false`, decide the placeholders `[Minimum age and parental consent: ...]` and
`[Limitation of liability and governing law: ...]`, confirm the retention sentences, then
`VITE_LEGAL_FINAL=1 npm run build && VITE_LEGAL_FINAL=1 npm run check:dist`.
