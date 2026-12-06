# Ops runbook (dev)

Generic procedures. Host-specific values (paths, service name, URL, backup command, proxy host) live in
`ops.local.md` at the root of the **deployed checkout**. That file is git-ignored and never committed;
read it before running anything here. Never print `.env`, the database URL or any password.

There is no production yet (phase F12). Everything here is the development server.

Going to production (the owner, step by step: DNS and certificate, firewall, `RB_ENV=production`, the Nginx
template, backups, monitoring, CSP, the go-live checklist and the rollback of each step): `docs/production.md`.

## Working copies

- The **deployed checkout** stays on `main`. Gunicorn runs from it, and `spa_bp` reads `frontend/dist`
  from it on every request, so a frontend build there is live immediately. Never switch branches, build a
  feature branch or run `npm ci` for a feature there.
- Implement each unit in its own worktree:

  ```bash
  git -C <deployed checkout> fetch origin
  git -C <deployed checkout> worktree add ../RBAPP-<unit> -b feat/<branch> origin/main
  cd ../RBAPP-<unit>
  <deployed checkout>/venv/bin/python -m pytest -q          # backend, from the worktree root
  cd frontend && npm ci && npx vitest run                     # frontend
  ```

- After the PR is merged: `git worktree remove ../RBAPP-<unit>` and delete the local branch.

## Deploy after a merge

From F12-c the deploy is `scripts/deploy.py` ("Deploy script (F12-c)" below): it runs exactly these steps,
in this order, only those the change needs. The manual steps stay here as the reference and the fallback.

1. `cd <deployed checkout> && git pull --ff-only` (untracked owner files such as `.agents/`, `.claude/`,
   `skills-lock.json` or a modified `.atl/skill-registry.md` are expected: leave them alone).
2. See what changed: `git diff --stat ORIG_HEAD HEAD -- requirements.txt migrations/ frontend/ app/ config.py`.
3. `requirements.txt` changed → `venv/bin/pip install -r requirements.txt`.
4. `migrations/` changed → **backup first** (command in `ops.local.md`; dumps go to a private folder,
   mode 600), then `venv/bin/flask db upgrade` and `venv/bin/flask db check` (must report no drift).
5. `frontend/` changed → `cd frontend && npm ci && npm run build && npm run check:dist`.
6. **Before every restart**: `flask config check` with the service's environment ("Configuration check
   (F12-a)" below). Any `FAIL` line means the app would not start: fix the environment file first and run
   it again; `WARN` lines do not stop the app (read them, report them to the owner). Then restart the
   service (command in `ops.local.md`). Python changes need it; a frontend-only change does not, but a
   restart is harmless.
7. Verify:
   - `curl -s -o /dev/null -w '%{http_code}\n' <URL>/riftbound/api/v1/health` → 200
   - `<URL>/riftbound/app/` → 200 `text/html`, `Cache-Control: no-cache`
   - `<URL>/riftbound/app/sw.js` → 200; `<URL>/riftbound/app/manifest.webmanifest` → 200
     `application/manifest+json`
   - the live checks listed in the unit's requirement
8. Report to the owner: what was deployed (commit), migration head, checks run and their result, and the
   manual checks left for them.

## Deploy script (F12-c)

`scripts/deploy.py` deploys `origin/main` into the deployed checkout (the repository the script lives in).
Python standard library only; run it with the checkout's venv, as the user that owns the checkout (never
root). **Dry run by default**: without `--apply` it runs `git fetch origin` and read-only git commands, prints
the plan and exits 0. It never commits, pushes, resets or stashes, never reads or edits `.env`, never prints
`DATABASE_URL` or a secret, never deletes a backup, never downgrades the database and never runs the rollback
(it prints it).

```bash
cd <deployed checkout>
venv/bin/python scripts/deploy.py --url <URL> --sudo --allow-modified .atl/skill-registry.md           # plan
venv/bin/python scripts/deploy.py --url <URL> --sudo --allow-modified .atl/skill-registry.md --apply   # deploy
```

Dry-run output (a backend + frontend change, no migration):

```
Deploy plan (dry run: nothing changes; add --apply to deploy)
Checkout:  <deployed checkout>
Service:   rbapp.service
URL:       <URL>
Current:   1111111 on main
Target:    2222222 (origin/main)
Commits:   2
  2222222 feat(x): second
  1a1a1a1 docs: first
Changed paths: 3
  app/api/v1/meta.py
  docs/knowledge/state.md
  frontend/src/main.tsx
migrations/versions changed: no
requirements.txt changed: no
frontend/ changed: yes (package-lock.json: no)
Migration head: 0033_product_kinds -> 0033_product_kinds
Allowed modified paths: .atl/skill-registry.md
Steps with --apply:
  1. preflight: clean tree, on main, fast-forward, no queued or running job, not root
  2. flask config check
  3. backup: skipped (no migration; --backup forces one)
  4. git pull --ff-only origin main
  5. pip install: skipped (requirements.txt unchanged)
  6. flask db upgrade + flask db check: skipped (no migration)
  7. frontend: npm ci skipped (package-lock.json unchanged); npm run build; npm run check:dist
  8. restart rbapp.service (backend changed)
  9. smoke checks: health 200, /riftbound/app/ 200, anonymous admin API 401, headers, journal
```

A dry run also lists `Would stop: <reason>` lines (dirty tree, wrong branch, local commits, root) before the
steps, and `Already at origin/main (<sha>): nothing to deploy.` when there is nothing new.

Options (each also from an environment variable of the shell that runs it; none is an app setting):

| Option | Meaning |
|---|---|
| `--apply` | Deploy. Without it: the plan only. |
| `--url URL` / `RB_URL` | Base URL of the smoke checks (`http://` or `https://`). Required with `--apply` unless `--no-smoke`. |
| `--service NAME` / `RB_SERVICE` | systemd service, default `rbapp.service`. |
| `--sudo` | `sudo systemctl restart` and `sudo journalctl` (needed on the dev host). |
| `--allow-modified PATH` | A tracked file that may stay modified (exact path, repeatable). The live checkout needs `.atl/skill-registry.md` (modified by tooling). It still stops the deploy when the incoming commits change that file. Untracked files never block. |
| `--backup` | Take a backup even without a migration. |
| `--backup-dir DIR` / `RB_BACKUP_DIR` | Backups folder, default `~/backups/rbapp`. |
| `--restart` | Restart even when no backend file changed. |
| `--env-file FILE` / `RB_ENV_FILE` | After the go-live: the service environment file, given to the `flask`, `pip` and `db_backup.py` commands (with `FLASK_SKIP_DOTENV=1`), so they see what Gunicorn sees. The user running the script must be able to read it. Its values are never printed (redacted from any command output). |
| `--skip-config-check` | Skip `flask config check` (prints a `WARNING:` line). Only when the check itself is broken. |
| `--no-smoke` | Skip the smoke checks (prints a `WARNING:` line); check by hand ("Deploy after a merge", step 7). |

What `--apply` does, stopping at the first failure (`FAILED: <reason>`, exit 1):

1. **Preflight**: not root; on `main`; no modified or staged tracked file except the allowed ones;
   `origin/main` is a fast-forward of `HEAD`; no `queued` / `running` job in `flask jobs list`.
2. **`flask config check`** must exit 0 (printed, names only). It runs again after the pull, before a
   restart, so the new code's checks decide.
3. **Backup** only when `migrations/versions/` changed (or `--backup`): `scripts/db_backup.py --keep-days 0`
   into a temporary folder inside the backups folder, moved to
   `<backups folder>/riftbound_pre_<new short sha>_<YYYYmmdd_HHMMSS>.dump` (mode 600, checked non-empty).
4. **`git pull --ff-only origin main`**.
5. **`pip install -r requirements.txt`** only when it changed.
6. **`flask db upgrade` + `flask db check`** only when migrations changed.
7. **Frontend** only when `frontend/` changed: `npm ci` only when `frontend/package-lock.json` changed, then
   `npm run build` and `npm run check:dist` (the build empties `dist`: the app answers 503 for a few seconds).
8. **Restart** only when `app/`, `migrations/`, `requirements.txt`, `config.py`, `wsgi.py`, `run.py` or
   `gunicorn.conf.py` changed, or `--restart`. A **frontend-only** deploy needs no restart (Flask serves the
   new build on the next request) and a **docs-only** deploy neither; the script says so
   (`Restart: not needed (...)`).
9. **Smoke checks**: `GET /riftbound/api/v1/health` 200 (after a restart polled up to 20 x 3 s),
   `GET /riftbound/app/` 200 with `X-Request-ID`, `X-Content-Type-Options`, `Referrer-Policy`, anonymous
   `GET /riftbound/api/v1/admin/overview` 401, and no `Traceback` in `journalctl -u <service>` since the
   restart (or since the deploy started).
10. **Summary**: previous and new commit, backup, restart, smoke result, and the rollback commands (printed,
    never run): `git -C <checkout> reset --hard <previous>`, then `pip install` / the frontend build / the
    restart when the deploy needed them. When migrations ran, the downgrade (`flask db downgrade <previous
    head>`) must come **before** the reset (the revision files leave with it) and only with the owner's
    go-ahead; restoring the backup is the owner's call.

A failure before the pull prints `Nothing was changed on the checkout.`; after it, the rollback block.
Report to the owner as before ("Deploy after a merge", step 8): the summary covers commit, migration head
(dry run), checks and their result.

## Rollback

- Code: revert the PR on GitHub (new PR), merge, deploy again.
- Database: every revision is reversible: `venv/bin/flask db downgrade -1` (one step) — only with the
  owner's go-ahead. Last resort: restore the backup taken before the upgrade with `pg_restore` (owner
  decides; it overwrites data written since).
- PWA: a plain revert leaves the service worker installed on devices. Use the self-destroying build
  (`VITE_PWA_SELF_DESTROY=true npm run build && node scripts/check-dist.mjs --self-destroy dist`), deploy
  it, wait for clients, then deploy the fixed build. Details: `docs/frontend.md` → "Rolling back the PWA".

## Configuration check (F12-a)

`flask config check` runs the start-up checks of the app against an environment without starting a server
or connecting to the database, and prints one line per finding with the variable **name** only (never a
value): `OK   <NAME>`, `WARN <message>`, `FAIL <message>`, then `Result: <n> FAIL, <m> WARN (RB_ENV=<env>)`.
Exit 1 when there is any `FAIL` (exactly what would stop the app at the restart), else 0. It works even when
the app itself would refuse to start.

Run it with the **same environment as the service**. When the unit has an `EnvironmentFile=` (paths in
`ops.local.md`):

```bash
sudo systemd-run --quiet --pipe --wait --collect \
  -p User=<service user> -p WorkingDirectory=<deployed checkout> \
  -p EnvironmentFile=<service environment file> -E FLASK_SKIP_DOTENV=1 \
  <deployed checkout>/venv/bin/flask --app wsgi config check
```

(`FLASK_SKIP_DOTENV=1` stops the `flask` command from reading a `.env` in the checkout, which the service
never reads, so the check sees what Gunicorn sees.) When the service reads its settings from the
checkout's `.env` instead: `cd <deployed checkout> && venv/bin/flask config check`.

What it checks (F12-a S12-S13): FAIL = `RB_ENV` not valid, a setting that cannot be parsed, `SECRET_KEY`
missing/placeholder/short, `DATABASE_URL` missing, `FLASK_DEBUG` on in production, `TOTP_ENCRYPTION_KEY`
invalid (or missing in production), `ALTCHA_HMAC_KEY` set but a placeholder or shorter than 32 characters
(production; unset is fine), `RB_BIND` / `RB_WORKERS` / `RB_THREADS` / `RB_TIMEOUT` invalid (F12-c). WARN = `RB_ENV` not set (production
assumed), `SESSION_COOKIE_SECURE` / `REMEMBER_COOKIE_SECURE` off in production, a kill switch off
(`WTF_CSRF_ENABLED`, `RATELIMIT_ENABLED`, `CAPTCHA_PROVIDER=none`), a `PROXY_FIX_X_*` other than 1 in
production, `SPA_CSP=off` in production (`report-only`, the default, and `enforce` are `OK   SPA_CSP`,
F12-b). A typical production environment of the dev server today
(`RB_ENV` unset) prints only `WARN RB_ENV is not set: production assumed` and exits 0.

## Gunicorn configuration file (F12-a)

`gunicorn.conf.py` (repo root) holds the server settings: `wsgi:application`, `timeout 60`,
`graceful_timeout 30`, `max_requests 1000` + jitter 100, `preload_app` off, Gunicorn access log off (the
app writes one access line per request to stdout, `request_id=... method=... path=... status=...
duration_ms=...`, never a query string), error log to stderr. Four variables of the service environment:
`RB_BIND` (default `127.0.0.1:8000`), `RB_WORKERS` (default 2 x CPU + 1 capped by half the RAM at
150 MB per worker: 5 on a 2-CPU host with 8 GB), and since F12-c `RB_THREADS` (empty or 1 = the sync
worker, as in F12-a; 2-32 = `worker_class gthread` with that many threads per worker) and `RB_TIMEOUT`
(30-600 s, default 60). Template: `docs/riftbound.service`.

The live unit maps to `RB_BIND=0.0.0.0:5000 RB_WORKERS=1 RB_THREADS=4`, plus `RB_TIMEOUT=300` to reproduce
it exactly. With `gthread` the timeout only detects a hung worker process, it does not cut a long request
(it does with the sync worker). Requests that can run long today (finding of F12-c,
`docs/requirements/F12/F12-c-deploy-script.md`): the Riot bulk approve with image downloads and the
Cardmarket Auto-match preview / apply / review; measure them in the access lines (`duration_ms=`) before
lowering `RB_TIMEOUT`.

**Live host today (2026-11-30, read from the server, nothing changed by F12-a):** the unit is
`/etc/systemd/system/rbapp.service` plus the drop-in `/etc/systemd/system/rbapp.service.d/gunicorn.conf`
(dated 2026-10-19), whose `ExecStart` is
`gunicorn --workers 1 --threads 4 --timeout 300 --bind 0.0.0.0:5000 --access-logfile - --error-logfile - run:app`
(**port 5000**, not 8000; one worker with four threads; `timeout 300` from the time the Riot scraper and the
Cardmarket load ran inside the request, both are queued jobs now). The unit has no `EnvironmentFile=`: the
settings come from the checkout's `.env` with `RB_ENV=development`. Without `RB_WORKERS=1 RB_THREADS=4`,
`gunicorn.conf.py` would start five synchronous workers instead of one worker with four threads (memory use,
in-memory rate limiter diluted, D-F12-3). `RB_THREADS` exists since F12-c; the switch of this unit is done
together with `RB_ENV=production` and the `EnvironmentFile=`: follow "Go-live switch to RB_ENV=production"
below (in production the app does not read `.env`). The generic steps below describe the same target for a
unit edited in place.

Switching the live unit (owner, at go-live, not before; nothing here is applied by an agent):

1. Deploy F12-a as usual (pull, `flask config check`, restart): the old `ExecStart` still works.
2. Add to the service environment file (`sudoedit <service environment file>`):
   - `RB_BIND=0.0.0.0:5000` — Nginx runs on another host, so keep today's bind (port 5000 stays
     firewalled to the Nginx host). Without it Gunicorn would listen on `127.0.0.1` only and the proxy
     would get 502.
   - `RB_WORKERS=1` and `RB_THREADS=4` to keep today's one worker with four threads (otherwise 5 sync
     workers on this host), and `RB_TIMEOUT=300` to keep today's timeout (F12-c).
3. `flask config check` with that environment (command above): no `FAIL`, and `OK   RB_BIND`,
   `OK   RB_WORKERS`, `OK   RB_THREADS`, `OK   RB_TIMEOUT`.
4. Check that Gunicorn reads the file and loads the app with that environment:
   ```bash
   sudo systemd-run --quiet --pipe --wait --collect \
     -p User=<service user> -p WorkingDirectory=<deployed checkout> \
     -p EnvironmentFile=<service environment file> \
     <deployed checkout>/venv/bin/gunicorn -c gunicorn.conf.py --print-config \
     | grep -E '^(bind|workers|worker_class|threads|timeout|graceful_timeout|preload_app|accesslog|errorlog|wsgi_app) '
   ```
   Expect (names padded with spaces) `bind = ['0.0.0.0:5000']`, `workers = 1`, `worker_class = gthread`,
   `threads = 4`, `timeout = 300`,
   `graceful_timeout = 30`, `preload_app = False`, `accesslog = None`, `errorlog = -`,
   `wsgi_app = wsgi:application`, and exit 0 (`--print-config` also loads the app: a configuration
   error shows here, not at the restart).
5. `sudo systemctl edit --full <service>`: replace the `ExecStart=` line by
   `ExecStart=<deployed checkout>/venv/bin/gunicorn -c gunicorn.conf.py` (keep `WorkingDirectory=` on the
   checkout: the file is found relative to it). Save, then `sudo systemctl daemon-reload` and
   `sudo systemctl restart <service>`.
6. Verify: `systemctl status <service>` (one master + the expected workers),
   `curl -sI <URL>/riftbound/app/` → 200 with `X-Request-ID`, `Referrer-Policy`, `Permissions-Policy`,
   `Content-Security-Policy: frame-ancestors 'self'`; `curl -s <URL>/riftbound/api/v1/health` → 200;
   `journalctl -u <service> -n 20 --no-pager` shows `request_id=... method=GET path=... status=200` lines
   without query strings.
7. Rollback: `sudo systemctl edit --full <service>`, put the previous `ExecStart=` line back
   (on this host the drop-in line quoted above: `--workers 1 --threads 4 --timeout 300 --bind 0.0.0.0:5000 ...`), `daemon-reload`, restart. `RB_BIND` /
   `RB_WORKERS` can stay in the environment file (only `gunicorn.conf.py` reads them).

Proxy follow-up (owner, other host; can wait for F12-f): the app now sets `X-Content-Type-Options`,
`X-Frame-Options`, `Referrer-Policy` and `Permissions-Policy` itself (F12-R22 "set once"), so remove
the `add_header X-Frame-Options` and `add_header X-Content-Type-Options` lines from the live proxy;
until then browsers get the same value twice (harmless). Optional: `proxy_set_header X-Request-ID
$request_id;` so Nginx and app log lines share the id.

## Go-live switch to RB_ENV=production

Owner steps, in this order, on the dev host that becomes production (D-F12-6 option A). Nothing here is
applied by an agent. Today the unit `rbapp.service` runs `gunicorn ... run:app` from the drop-in
`rbapp.service.d/gunicorn.conf` and reads its settings from the checkout's `.env` (`RB_ENV=development`).
After the switch it runs `gunicorn -c gunicorn.conf.py` with `RB_ENV=production` and an environment file;
in production the app never reads `.env`. Template of the new drop-in:
`docs/systemd/rbapp.service.d/production.conf.example`.

1. **Deploy first** the commit that has F12-c (`RB_THREADS`, `RB_TIMEOUT`), with the deploy script.
2. **List the names** the environment file needs (names only, no value is printed):
   `cd <deployed checkout> && venv/bin/flask config check` prints one line per checked setting
   (`RB_ENV`, `SECRET_KEY`, `DATABASE_URL`, `TOTP_ENCRYPTION_KEY`, `ALTCHA_HMAC_KEY` when set, the cookie,
   kill-switch, proxy and `SPA_CSP` settings, `RB_BIND`, `RB_WORKERS`, `RB_THREADS`, `RB_TIMEOUT`). The
   other names in `.env` (image folders, `FRONTEND_DIST`, limits, ...): list them yourself with
   `cut -d= -f1 .env | grep -v '^#'` (names only). An agent never reads `.env`.
3. **Create the environment file** (`sudoedit <service environment file>`; mode 640, owner root, group =
   the service user) and copy the values from `.env` **yourself**, never through a chat or a ticket:
   - every name of step 2, with `RB_ENV=production` instead of `development`;
   - `TOTP_ENCRYPTION_KEY` exactly as in `.env` (a new key breaks every user's two-factor authentication);
   - `SECRET_KEY`: the same value keeps everyone signed in; a new one (F12-R10) signs every user out once
     (owner's choice);
   - the Gunicorn settings of today's unit: `RB_BIND=0.0.0.0:5000`, `RB_WORKERS=1`, `RB_THREADS=4`,
     `RB_TIMEOUT=300`;
   - optionally `SPA_CSP=enforce` ("Content Security Policy enforcing (F12-b)"), or later.
   Production defaults differ from development: cookies are `Secure` (the public URL is HTTPS) and the
   start-up checks are strict (`SECRET_KEY` 32+ characters, `TOTP_ENCRYPTION_KEY` required).
4. **Check the file** with the service's user, without `.env`:
   ```bash
   sudo systemd-run --quiet --pipe --wait --collect \
     -p User=<service user> -p WorkingDirectory=<deployed checkout> \
     -p EnvironmentFile=<service environment file> -E FLASK_SKIP_DOTENV=1 \
     <deployed checkout>/venv/bin/flask --app wsgi config check
   ```
   It must end with `Result: 0 FAIL, ... (RB_ENV=production)` and exit 0. Read every `WARN` line. A `FAIL`:
   fix the file and run it again; do not go on.
5. **Check Gunicorn** with the same file: the `--print-config` command of "Gunicorn configuration file
   (F12-a)" step 4; expect `bind = ['0.0.0.0:5000']`, `workers = 1`, `worker_class = gthread`,
   `threads = 4`, `timeout = 300`, `wsgi_app = wsgi:application`, exit 0.
6. **Install the drop-in**: keep the old one **outside** the drop-in folder (systemd reads every `*.conf`
   there), then put the new one in place:
   ```bash
   sudo mv /etc/systemd/system/rbapp.service.d/gunicorn.conf <a safe folder>/rbapp-gunicorn.conf.pre-golive
   sudoedit /etc/systemd/system/rbapp.service.d/production.conf   # content of production.conf.example, placeholders replaced
   sudo systemctl daemon-reload
   systemctl cat rbapp.service                                     # one ExecStart= (empty) + the gunicorn -c line, the EnvironmentFile=
   ```
7. **Restart**: `sudo systemctl restart rbapp.service`.
8. **Verify**: `systemctl status rbapp.service` (one master, one worker); `curl -s -o /dev/null -w
   '%{http_code}\n' <URL>/riftbound/api/v1/health` → 200; `<URL>/riftbound/app/` → 200 with
   `X-Request-ID`, `Referrer-Policy`, `Permissions-Policy`; `<URL>/riftbound/api/v1/admin/overview`
   anonymous → 401; sign in (password, then the 2FA code) and open the collection;
   `journalctl -u rbapp.service --since '-5 min' --no-pager` shows `request_id=... status=200` lines and no
   `Traceback`. Or run `venv/bin/python scripts/deploy.py --url <URL> --sudo --env-file <service environment
   file> --allow-modified .atl/skill-registry.md --apply --restart` (nothing new to pull: it checks the
   configuration, restarts and runs the smoke checks).
9. **Timers and other `flask` commands**: the timer units (`riftbound-*.service`) and manual `flask`
   commands keep reading `.env` as long as it exists (`RB_ENV=development` there). Do not delete or rename
   `.env` until every timer unit has the same `EnvironmentFile=` (`systemctl cat riftbound-jobs.service`
   etc.); from now on run the deploy script with `--env-file <service environment file>`. Note:
   `scripts/db_backup.py` reads `DATABASE_URL` from `.env` first, then from the environment.
10. **Rollback**: move the new drop-in out (`sudo mv /etc/systemd/system/rbapp.service.d/production.conf
    <a safe folder>/`), put the old drop-in back
    (`sudo mv <a safe folder>/rbapp-gunicorn.conf.pre-golive /etc/systemd/system/rbapp.service.d/gunicorn.conf`),
    `sudo systemctl daemon-reload`, `sudo systemctl restart rbapp.service`, verify as in step 8. The app
    reads `.env` again (it was never changed). The environment file can stay (nothing reads it).

## Legal pages before go-live (F12-h)

Step 0 of the go-live ("legal texts"; `docs/production.md` does not exist yet: F12-f moves this there). The
app ships **drafts** of the privacy notice, the terms of use and the about page
(`/riftbound/app/legal/privacy`, `/legal/terms`, `/legal/about`, public, English only) and a licensing
inventory (`docs/licensing.md`). Nothing here is done by an agent; the drafts are not legal advice.

1. **Review the texts** in `frontend/src/i18n/locales/en/legal.json` (with legal advice if wanted) and
   replace what is wrong. They state only the facts of `docs/requirements/F12/F12-h-licensing-legal-drafts.md`
   → "Facts the texts use"; any change to logging, backups or stored data must be reflected there.
2. **Decide the placeholders** in `legal.json`: `[Minimum age and parental consent: to be decided by the
   owner.]` (privacy, Children) and `[Limitation of liability and governing law: to be decided by the
   owner.]` (terms, No warranty); the retention sentences (privacy, Logs and Backups: 30 / 14 days, and the
   nightly 14 days plus 7 daily / 4 weekly / 6 monthly: keep only what is true once the new backup timers
   replace the nightly one).
3. **Finalise** `frontend/src/legal/legalConfig.ts` (one place): `LEGAL_CONTACT` = the contact channel
   (D-F12-7), `LEGAL_LAST_UPDATED` = the date of the approved texts, `LEGAL_DRAFT = false` (the draft note
   disappears from every page). Update `src/legal/LegalPages.test.tsx` → "ships as a draft ..." to the new
   values in the same change.
4. **Enforce it**: set `VITE_LEGAL_FINAL=1` for `npm run check:dist` in CI and on the build host; a build
   that still contains `[contact e-mail to be set by the owner]` then fails with
   `<file>: still contains the legal contact placeholder (VITE_LEGAL_FINAL=1)`.
5. **Licensing**: read `docs/licensing.md` → "Needs owner review" (today `psycopg` LGPL-3.0-only, `potrace`
   GPL-2.0 dev tool) and the actions in its tables (project licence, Riot policy re-read, Cardmarket
   terms), record each decision there.
6. **Verify** after the deploy (pull + frontend build): signed out, `<URL>/riftbound/app/legal/privacy`
   shows the final text without the draft note; `<URL>/riftbound/app/licenses/OFL-Manrope.txt` answers the
   licence text.

Rollback: the pages are static text in the build; revert the change and rebuild.

## Content Security Policy enforcing (F12-b)

The app's policy (text in `docs/frontend.md` → "Content Security Policy") is sent as
`Content-Security-Policy-Report-Only` on the app document by default (`SPA_CSP` unset or `report-only`):
it blocks nothing. `SPA_CSP=enforce` sends the same policy as `Content-Security-Policy` on the app
document and on the inline error pages, and the browser blocks what it does not allow. Deploying F12-b
changes nothing on its own (the default stays `report-only`); enforcing is this separate owner step, after
a clean report-only scan. There is no CSP report endpoint (D-F12-14): violations are read in the browser.

Flip to enforcing (owner):

1. Scan in report-only first (the routes below): every page loads with **no** `[Report Only]` console line.
2. Add `SPA_CSP=enforce` to the service environment (on the dev host today the settings come from the
   deployed checkout's `.env`, see "Gunicorn configuration file (F12-a)"; with an `EnvironmentFile=` it is
   that file). Never commit it.
3. `flask config check` with that environment (command in "Configuration check (F12-a)"): no `FAIL`,
   and `OK   SPA_CSP` when `RB_ENV=production`. A typo (e.g. `enforced`) is
   `FAIL SPA_CSP must be report-only, enforce or off`: the app would not start; fix it before restarting.
4. Restart the service (command in `ops.local.md`).
5. Check the headers:
   - `curl -sI <URL>/riftbound/app/` → `Content-Security-Policy: default-src 'self'; script-src 'self'; ...
     frame-ancestors 'self'; base-uri 'self'` (exactly one `Content-Security-Policy` line) and **no**
     `Content-Security-Policy-Report-Only`.
   - `curl -sI -H 'Accept: text/html' <URL>/riftbound/nope` → 404 with the same full policy.
   - `curl -sI <URL>/riftbound/app/assets/<any asset>` and `<URL>/riftbound/api/v1/health` → no CSP header.
6. Scan the routes below with the policy enforced: no console error that starts with "Refused to"
   (`Refused to load`, `Refused to execute`, `Refused to apply`, `Refused to create a worker`, `Refused to
   connect`) and every page works (sign in, register with the captcha solving, images, fonts, the install
   prompt and the update toast of the service worker).

How to read violations:

- Browser: open DevTools → Console (preserve log on), visit each route, sign in / out. Report-only lines
  start with `[Report Only]`; enforced blocks are errors "Refused to ... because it violates the following
  Content Security Policy directive: ...". Copy the directive and the blocked URL.
- Headless (Playwright or any Chromium driver): collect the page's `console` messages of type `error` /
  `warning` containing `Content Security Policy` (and the `securitypolicyviolation` DOM events if the
  driver can add a listener before the page scripts run), per route, at a desktop (1280 px) and a phone
  (390 px) width, signed out for the public pages and signed in as an admin for the rest. Zero lines =
  clean. Never point the scan at a page outside the app's own host.

Routes to visit (base `<URL>/riftbound/app`; `:id`, `:set/:card` = any real one):

- Signed out: `/login`, `/register` (wait until the captcha says verified: it runs the ALTCHA worker),
  `/login/2fa` (reached from the sign-in of an account with 2FA), a shared deck link `/d/<slug>` when one
  exists, a missing file `/assets/missing.js` (inline error page) and `<URL>/riftbound/nope` (404 page).
- Signed in: `/` (home), `/cards`, a card detail `/cards/:set/:card`, `/products`, a product
  `/products/:id`, `/collection`, `/collection/import`, `/collection/wishlists`,
  `/collection/wishlists/alerts`, `/locations`, `/decks`, a deck `/decks/:id` (the List, Stats and
  Collection tabs, a card zoom), `/account/profile` (open the avatar picker preview), `/account/security`
  (start the two-factor set-up to show the QR code, then cancel), `/account/api`, `/account/interface`.
- Admin: `/admin`, `/admin/sets`, `/admin/cards`, `/admin/products`, `/admin/images`, `/admin/cardmarket`,
  `/admin/cardmarket/matching` (every tab), `/admin/riot`, `/admin/riot/changes`, `/admin/audit`.
- The installed app (PWA) once: open it, accept the "New version available." toast after a deploy.

Roll back (owner): remove the `SPA_CSP=enforce` line (back to the `report-only` default) and restart; no
build, no migration. `SPA_CSP=off` drops the policy entirely (only `frame-ancestors 'self'` remains) and is
the kill switch if even report-only must go. Then report the blocked directive and URL to the planner: the
fix is in the code or, with a written reason, in the policy (`app/security.py::APP_CSP_POLICY` and its
test), never a silent loosening.

## Service operations

- Status and logs: `systemctl status <service>`, `journalctl -u <service> -n 200 --no-pager`. App log
  lines (F12-a): `<UTC time> <LEVEL> request_id=<id> ...`; the access line of a request and the app lines
  written while handling it share the `request_id`, which the client also gets in `X-Request-ID`.
- Users: `venv/bin/flask users list|promote|demote|block|unblock|unlock|set-password|reset-2fa <username>`
  (`reset-2fa`: see "Two-factor key (F9-d)" and "Two-factor sign-in (F9-e)").
- Create an account (RESET-a): `venv/bin/flask users create <username> [--email <e-mail>] [--admin]`.
  The password is typed at the hidden prompts `New password` / `Repeat the password`; or set
  `RB_NEW_PASSWORD` for that one command in a shell whose history is off (`set +o history`) and
  `unset RB_NEW_PASSWORD` right after; never write it in a file, a unit or a chat. 8 to 128 characters. Prints only
  `Created '<username>'.` (or `... (admin).`); a taken username or e-mail, an invalid username or
  e-mail, or a bad password exits 1 and creates nothing. No session or profile is created; the user
  signs in, then sets 2FA, profile and e-mail in the app. The e-mail is never echoed: check it with
  `flask users list`.
- Schema snapshot (structure only): `venv/bin/flask schema snapshot`.
- Production data reset (RESET-b, **destructive**): `venv/bin/flask reset production-data` empties the
  database for production. Never run it with `--execute` on real data except on the reset day, after the
  rehearsal on a scratch database whose name contains `test`: procedure, worksheet and rollback in
  `docs/requirements/F12/RESET-production-data-reset.md` sections 10 (runbook), 11 (rehearsal) and 12
  (rollback). Without `--execute` it is a dry run that changes nothing (counts only).
- Card bans per game mode (F2-a; the only way to change them until the F10 admin UI; a ban covers every
  printing of the name):
  - `venv/bin/flask bans list [--mode 1v1|2v2]`
  - `venv/bin/flask bans add "<card name>" --mode 1v1|2v2|all [--since YYYY-MM-DD] [--reason "<text>"] [--force]`
    (the name must exist in the catalog unless `--force`; running it again changes nothing)
  - `venv/bin/flask bans remove "<card name>" --mode 1v1|2v2|all`
  - Scheduled ban (a ban list announced for a later date, e.g. a Riot update that applies on
    Monday): add it now with that date, `venv/bin/flask bans add "<card name>" --mode 1v1
    --since 2026-11-23 --reason "<update name>"`. It prints `Banned '<name>' in 1v1 from
    2026-11-23, not yet in effect.` and `flask bans list` marks the row `(from 2026-11-23, not
    yet in effect)`. The ban starts to apply by itself at 00:00 **UTC** of that date (01:00 in
    Madrid in winter): no restart, no job. Until then it is shown but not applied: `GET /bans`
    returns it with `active: false` (`?status=upcoming` lists only those), the card detail shows
    "Banned in 1v1 from 23 Nov 2026" under the bans section, while the catalog ban badge, the
    "Banned in" filter and deck legality ignore it. A wrong date: run `add` again with the right
    `--since` (it updates the row); a cancelled ban: `bans remove`.
- Nginx (public reverse proxy, TLS) runs on another host and is changed only by the owner. The template is
  `docs/nginx_config` (production template, F12-f); install it with `docs/production.md`, step 4.

## Nightly backup (dev, 2026-11-03)

`scripts/db_backup.py` writes `~/backups/rbapp/riftbound_nightly_<YYYYmmdd_HHMM>.dump` (`pg_dump -Fc -n riftbound`,
mode 600) and deletes `riftbound_nightly_*` files older than 14 days; the manual `riftbound_pre_*` dumps taken
before a migration are never touched. It reads `DATABASE_URL` from `.env` and never prints it. The timer
`riftbound-backup.timer` runs it at 03:30 Europe/Madrid (`Persistent=true`).

Install (sudo, same as the other timers) and rollback:

```bash
sudo cp docs/systemd/riftbound-backup.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now riftbound-backup.timer
sudo systemctl start riftbound-backup.service      # one run now; then: ls -l ~/backups/rbapp
systemctl list-timers riftbound-backup.timer       # next run
# rollback
sudo systemctl disable --now riftbound-backup.timer && sudo rm /etc/systemd/system/riftbound-backup.{service,timer} && sudo systemctl daemon-reload
```

This is a safety net on the development server, not the production backup (F12-d: encrypted, copied off the host,
restore drill): "Backups (F12-d)" replaces it when the owner switches the timers.

## Backups (F12-d)

Two scripts and three timers replace the nightly database-only backup when the owner switches (steps
below). **Nothing is active until the owner installs the timers**: the deploy of F12-d is a pull, and the
live `riftbound-backup.timer` keeps running `scripts/db_backup.py` until then. Requirement:
`docs/requirements/F12/F12-d-backups.md`.

- `venv/bin/python scripts/backup.py run` (the default subcommand): the database dump through
  `scripts/db_backup.py` (it reads `DATABASE_URL` as it does today and never prints it), saved as
  `riftbound_daily_<UTC ts>.dump` (`<ts>` = `20261201T023000Z`); with `--files` or `--weekly` also
  `riftbound_files_<UTC ts>.tar.gz` with the three folders `AVATAR_DIR` → `avatars/`, `CARD_IMAGES_DIR` →
  `card-images/`, `PRODUCT_IMAGES_DIR` → `product-images/` (the app's rules and defaults; a missing folder
  is a `WARN` and skipped, a files error never loses the dump); with `BACKUP_ENCRYPTION_RECIPIENT` every
  artefact becomes `<name>.age` and the plain file is removed only once the `.age` file is written; with
  `BACKUP_REMOTE` the new `.age` files are copied off the host (never plain files, never `--delete`); with
  `BACKUP_HEARTBEAT_URL` one GET after a successful run. Every run appends one line to
  `<backups folder>/backup.log`: UTC time, `encrypted=yes|no`, `offsite=yes|no`, each artefact's name,
  bytes and sha256. Exit 0 done, 1 a step failed (the local backup is kept and named), 2 bad usage.
- `venv/bin/python scripts/backup.py prune [--dry-run]`: retention of this script's files only. Dumps: the
  newest of each of the last 7 UTC days, the newest of each of the last 4 Monday-Sunday weeks (the Sunday
  run), the oldest of each of the last 6 months (the run of the 1st). Files archives: 4 weeks + 3 months.
  A day with two dumps (Sunday: 03:30 daily + 04:00 weekly) keeps only the newer one. It never touches
  `riftbound_nightly_*` (db_backup.py, 14 days), `riftbound_pre_*` (before a migration),
  `riftbound_env_*`, `backup.log` or any other name, and never the off-site copy.
- `venv/bin/python scripts/restore_check.py --database <name>`: the restore drill (below).
- Disk: a files archive is about the size of the image folders (~1 GB today; images are already
  compressed); with 4 weekly + 3 monthly archives plan ~7 GB plus the dumps.

### Settings

The scripts read the process environment only (the units' `EnvironmentFile=`); they never read `.env`
(only `db_backup.py` does, for `DATABASE_URL`, as today). Empty or unset = off.

| Variable | Used by | Meaning |
|---|---|---|
| `RB_BACKUP_DIR` | backup, restore_check | Backups folder; unset = `~/backups/rbapp` of the user running it (`--dir` wins) |
| `AVATAR_DIR`, `CARD_IMAGES_DIR`, `PRODUCT_IMAGES_DIR` | backup (`--files`, `--weekly`), restore_check | The image folders, exactly as the app has them (absolute paths; unset = `<checkout>/data/...`) |
| `BACKUP_ENCRYPTION_RECIPIENT` | backup | `age` public key (`age1...`); set = every artefact encrypted; set without `age` installed = the run stops before the dump (never plain files silently); unset = a `WARN: backups are NOT encrypted` line per run |
| `BACKUP_REMOTE` | backup | Off-site target: `<user>@<target>:<folder>/` (rsync over SSH) or `<remote>:<folder>` (rclone); refused while encryption is off |
| `BACKUP_REMOTE_TOOL` | backup | `rsync` (default) or `rclone` |
| `BACKUP_HEARTBEAT_URL` | backup | Pinged (GET, 10 s) after a successful run; never printed; a failed ping only warns (the missing ping is the alert, F12-e) |
| `RB_RESTORE_DATABASE_URL` | restore_check | Connection for the drill (`postgresql://<role>:<password>@<host>:<port>/<maintenance db>`); its database is replaced by `--database`; never the live `DATABASE_URL` (refused); never printed |
| `RB_BACKUP_IDENTITY` | restore_check | Path of the `age` identity file for `.age` backups (`--identity` wins); never printed |
| `AGE`, `PG_RESTORE`, `PSQL` | backup, restore_check | Executables; unset = `age`, `pg_restore`, `psql` on `PATH` (the libpq ones live in `/home/linuxbrew/.linuxbrew/opt/libpq/bin/`) |

Before the go-live switch the app's settings live in the checkout's `.env`, which systemd does not read:
give the backup units their own environment file (`sudoedit <backup environment file>`, mode 640, owner root,
group = the service user) with `RB_BACKUP_DIR`, the three image folders copied from `.env` by you, the
`BACKUP_*` lines and `PG_DUMP`. After the go-live switch use the service environment file and add the
`BACKUP_*` lines there. Commented lines for `.env.example`: `docs/knowledge/env-additions-f12d.txt`.

### Encryption key (age)

1. Install `age` on the server (`sudo apt install age`; check `age --version`).
2. On a trusted machine **other than the server** (the owner's computer): `age-keygen -o <identity file>`.
   It prints `Public key: age1...`; the file is the identity (the private key).
3. Keep the identity file off the server: the owner's password manager plus one offline copy. Without it no
   encrypted backup can ever be read; with it anyone holding a backup can read it.
4. Put the public key in `BACKUP_ENCRYPTION_RECIPIENT=age1...` (it is not secret).

### Off-site copy

Pick a place the owner controls on another machine or provider. rsync: a dedicated user on the target with
an SSH key of the service user that can only write into one folder (for example `rrsync -wo <folder>` in its
`authorized_keys`), `BACKUP_REMOTE=<user>@<target>:<folder>/` (trailing `/`). rclone: `rclone config` as
the service user, `BACKUP_REMOTE=<remote>:<folder>`, `BACKUP_REMOTE_TOOL=rclone`. The scripts only add files
(never `--delete`): delete old copies on the target yourself (or with the provider's lifecycle rules). A
failed copy exits 1 after the local backup is written and says so.

### Secrets copy (`--env-file`)

`TOTP_ENCRYPTION_KEY` encrypts every user's two-factor secret ("Two-factor key (F9-d)"). The database dumps
do not contain it, by design. If the server is lost together with the environment file, a restored database
is useless for 2FA: every user with 2FA needs `flask users reset-2fa` and must set it up again. The owner
decides how the key is kept off the server: in the password manager (as "Two-factor key (F9-d)" says), or
with `backup.py run --env-file <service environment file>`, which writes only the encrypted copy
`riftbound_env_<UTC ts>.age` (the file is given to `age` directly; no plain copy is written, its content and
path are never printed) and copies it off-site with the rest. This is the only supported way to back the key
up off the server; it is refused while `BACKUP_ENCRYPTION_RECIPIENT` is unset. `prune` never deletes these
copies (delete old ones yourself). Do not add `--env-file` to the timers unless you want one copy per run.

### First run by hand

```bash
sudo systemd-run --quiet --pipe --wait --collect \
  -p User=<service user> -p WorkingDirectory=<deployed checkout> -p EnvironmentFile=<backup environment file> \
  <deployed checkout>/venv/bin/python <deployed checkout>/scripts/backup.py run --files
ls -l <backups folder> && tail -n 2 <backups folder>/backup.log
```

Output (tests, no encryption, no files):

```
Backup 20261201T023000Z into <backups folder>
WARN: backups are NOT encrypted (BACKUP_ENCRYPTION_RECIPIENT is not set).
==> Database dump (scripts/db_backup.py)
Artefact: riftbound_daily_20261201T023000Z.dump (15 bytes, sha256 <64 hex>)
Manifest: backup.log
Done.
```

`venv/bin/python scripts/backup.py prune --dry-run` lists `Would delete: <name>` lines under
`Daily dumps: <n> found, <k> kept, <d> to delete` and `Files archives: ...`; run it once before the prune
timer.

### Restore drill (`restore_check`)

Run it once before switching the timers, then after any change to the backups (F12-R17 asks for a quarterly
drill). PostgreSQL is a shared server: the scratch database must be one the role may use.

1. A scratch database whose name contains `restore_check` (letters, digits, `_`), e.g. `rb_restore_check`:
   ask the database administrator to create it owned by the restore role, or let the script create it with
   `--create` if the role may create databases. Never the live database (refused, also when it is the
   database of `DATABASE_URL`).
2. In your shell (history off, `set +o history`): `export RB_RESTORE_DATABASE_URL='postgresql://...'`. For
   `.age` backups the identity is needed: bring it only for the drill, as a private temporary file (mode 600)
   that you shred right after, or run the drill on another machine that reaches the database.
3. Run:
   ```bash
   cd <deployed checkout>
   PG_RESTORE=/home/linuxbrew/.linuxbrew/opt/libpq/bin/pg_restore PSQL=/home/linuxbrew/.linuxbrew/opt/libpq/bin/psql \
     venv/bin/python scripts/restore_check.py --database rb_restore_check --identity <temporary identity file>
   ```
   It takes the newest `riftbound_daily_*` (or `--dump FILE`), decrypts it into a scratch folder that it
   removes, runs `pg_restore --clean --if-exists --no-owner`, counts `rbusers`, `rbcards`, `rbset`,
   `rbcm_price`, `rbcm_product_card_map` (each must exist and be non-empty) and lists the newest files
   archive (or `--files FILE`) with `tar -tzf`: each image folder with files on this host must have files
   in it. Output (tests):
   ```
   Restore check
   Dump:      riftbound_daily_20261201T023000Z.dump
   Database:  rb_restore_check
   ==> psql: connect
   ==> pg_restore --clean --if-exists --no-owner
   OK   rbusers 3 rows
   OK   rbcards 1204 rows
   OK   rbset 9 rows
   OK   rbcm_price 88000 rows
   OK   rbcm_product_card_map 950 rows
   Files:     riftbound_files_20261129T030000Z.tar.gz
   OK   avatars 1 files
   OK   card-images 2 files
   OK   product-images 1 files
   Result: passed
   Note: rb_restore_check now holds a copy of the production data (personal data included): drop it when the drill is done.
   ```
4. Drop the scratch database (`DROP DATABASE rb_restore_check;`, you or the database administrator): it
   holds password hashes and personal data. `unset RB_RESTORE_DATABASE_URL`, shred the identity copy.
   Record the date in `state.md`.

### Switch from the nightly timer (owner steps)

1. Deploy the F12-d commit (pull only; nothing restarts).
2. Install `age`, make the key pair, choose the off-site target, write the environment file (above).
3. Install the units, adapted like the other templates (user, paths, `EnvironmentFile=`):
   `sudo cp docs/systemd/riftbound-backup-{daily,weekly,prune}.{service,timer} /etc/systemd/system/`,
   edit them, `sudo systemctl daemon-reload`.
4. One run of each by hand: `sudo systemctl start riftbound-backup-daily.service`, then
   `sudo systemctl start riftbound-backup-weekly.service` (the image archive takes minutes);
   `journalctl -u riftbound-backup-weekly.service -n 50 --no-pager`; `ls -l` and `backup.log`; check the
   copy on the target.
5. The restore drill once (above), with the encrypted dump and files archive.
6. `venv/bin/python scripts/backup.py prune --dry-run` (with the same `RB_BACKUP_DIR`): read the list.
7. Switch: `sudo systemctl disable --now riftbound-backup.timer`, then
   `sudo systemctl enable --now riftbound-backup-daily.timer riftbound-backup-weekly.timer riftbound-backup-prune.timer`;
   `systemctl list-timers 'riftbound-backup*'`.
8. The old `riftbound_nightly_*` dumps are no longer pruned (only `db_backup.py`'s own nightly run did that):
   delete them by hand once they are older than you want to keep.
9. Alerts: the three units carry `OnFailure=riftbound-alert@%n.service` (F12-e): install the alert unit
   too ("Monitoring and alerts (F12-e)" below), and set `BACKUP_HEARTBEAT_URL` for the missing-run alert.

### Rollback

`sudo systemctl disable --now riftbound-backup-daily.timer riftbound-backup-weekly.timer riftbound-backup-prune.timer`,
`sudo systemctl enable --now riftbound-backup.timer` (the nightly database backup is back), remove the six
units from `/etc/systemd/system/` and `sudo systemctl daemon-reload`. The backups already written stay in
the folder (and on the target): keep them. Reverting the code removes only the two scripts.

## Monitoring and alerts (F12-e)

Three pieces, all **optional and silent while their variables are empty**: nothing is sent and nothing fails
until the owner sets the webhook and the heartbeat URLs and installs the units. Requirement:
`docs/requirements/F12/F12-e-monitoring.md`. The deploy of F12-e is a pull **and a restart**
(`app/services/jobs.py` and `config.py` changed; `scripts/deploy.py` restarts by itself).

- **Alerts** (`scripts/alert.py`): `venv/bin/python scripts/alert.py send --title <title> --message <text>
  [--severity warn|fail]` posts one JSON alert to `ALERT_WEBHOOK_URL` (Discord `{"content": ...}` with mentions
  off, or `{"title", "message", "severity", "host"}` with `ALERT_WEBHOOK_FORMAT=generic`; 10 s timeout). The text
  is redacted (URL passwords, the webhook, `rb_live_` keys, `Bearer` tokens, e-mail addresses) and cut to 1500
  characters. The same alert is sent again only after `ALERT_DEDUP_MINUTES` (state in `RB_STATE_DIR/alerts.json`).
  Without `ALERT_WEBHOOK_URL` it writes one `ALERT [FAIL] ...` line to stderr (the journal) and exits 0. A failed
  delivery exits 1 with `FAILED: alert delivery failed (<error class>).`; the webhook URL is never printed.
- **`OnFailure=`**: every job and backup unit template (`riftbound-jobs.service`, `riftbound-daily.service`,
  `riftbound-daily-retry.service`, `riftbound-riot-sync-am.service`, `riftbound-riot-sync-pm.service`,
  `riftbound-sessions-purge.service`, `riftbound-backup.service`, `riftbound-backup-daily.service`,
  `riftbound-backup-weekly.service`, `riftbound-backup-prune.service`, `riftbound-check-host.service`, and since
  F13-i G3 `riftbound-reference-refresh.service`) has `OnFailure=riftbound-alert@%n.service`: when the unit fails, systemd starts `riftbound-alert@.service` with the
  unit's name, which posts `<unit> failed` and "Check: journalctl -u <unit> -n 50 --no-pager" (no log excerpt,
  no personal data). A job that ends `error` does **not** fail `riftbound-jobs.service` (the runner exits 0):
  missed jobs are caught by the heartbeats and the host checks.
- **Host checks** (`scripts/check_host.py`), hourly through `riftbound-check-host.timer` (minute 10):
  `venv/bin/python scripts/check_host.py [--backup-dir DIR] [--data-dir DIR]... [--url URL]
  [--cert-host HOST[:PORT]] [--service NAME] [--alert]`. One line per check, then `Result: <n> FAIL, <m> WARN`:
  disk of the checkout, the backups folder and each `--data-dir` (WARN >= 80 %, FAIL >= 90 %); the newest
  `riftbound_daily_*` / `riftbound_nightly_*` dump (none or older than 26 h = FAIL, plain while
  `BACKUP_ENCRYPTION_RECIPIENT` is set = WARN); the last successful `daily_prices` job from
  `flask jobs list --limit 50` (older than 26 h or none = FAIL, unreadable = WARN) and jobs queued or running
  for 2 h or more (WARN); the certificate of `--cert-host` (under 14 days WARN, under 3 FAIL); `systemctl
  is-active rbapp.service`; `GET <url>/riftbound/api/v1/health` = 200 within 5 s. With `--alert` each WARN/FAIL
  line is sent once (de-duplicated per check, so a growing number is not a new alert); nothing is sent when all
  is OK. Exit 0 no FAIL, 1 a FAIL (already alerted: the unit counts it as success), 2 bad options, 3 an alert
  not delivered or a crash (the unit's `OnFailure=` alerts). Output (tests, healthy host):

  ```
  OK   disk <deployed checkout>: 42% used, 58.0 GB free
  OK   backup: newest riftbound_daily_20261201T023000Z.dump, 7 h old
  OK   daily_prices: last success 2026-12-01 05:31:02 UTC (4 h ago)
  OK   jobs: none queued or running for 2 h or more
  OK   tls <public host>: expires 2027-02-01 (62 days)
  OK   service rbapp.service: active
  OK   health: GET /riftbound/api/v1/health answered 200
  Result: 0 FAIL, 0 WARN
  ```

- **Job heartbeats** (F12-R19, in the app): after a job is recorded `success`, the runner sends one GET (5 s) to
  `HEARTBEAT_URL_<KIND>` when it is set (kind upper-cased). A failed ping is one log line
  `heartbeat failed kind=<kind> error=<error class>` (no URL) and never changes the job. The backup has its own
  `BACKUP_HEARTBEAT_URL` ("Backups (F12-d)").

### Settings

Process environment only (the units' `EnvironmentFile=`; the job runner's heartbeats also work from the
checkout's `.env` in development). Empty or unset = off. `flask config check` lists them as information (OK or
WARN, never FAIL, names only). Commented lines for `.env.example`: `docs/knowledge/env-additions-f12e.txt`.

| Variable | Used by | Meaning |
|---|---|---|
| `ALERT_WEBHOOK_URL` | alert.py, check_host.py `--alert`, the alert unit | The webhook; unset = alerts only in the journal. A secret: never printed, never in git or chats |
| `ALERT_WEBHOOK_FORMAT` | alert.py | `discord` (default) or `generic` |
| `ALERT_DEDUP_MINUTES` | alert.py | Minutes before the same alert goes out again (default 60, 0 = always, max 10080) |
| `RB_STATE_DIR` | alert.py | De-duplication state folder; unset = `~/.local/state/rbapp`; the units set `/var/lib/rbapp` (`StateDirectory=rbapp`) |
| `HEARTBEAT_URL_<KIND>` | the job runner | One per kind: `HEARTBEAT_URL_DAILY_PRICES`, `HEARTBEAT_URL_RIOT_SYNC`, `HEARTBEAT_URL_VALUE_SNAPSHOT`, `HEARTBEAT_URL_PRODUCTS_REFRESH`, `HEARTBEAT_URL_PRICE_ALERTS`, `HEARTBEAT_URL_SESSIONS_PURGE` (and `HEARTBEAT_URL_HEARTBEAT`, the diagnostic kind) |

### Discord webhook (owner)

1. In a private Discord server or channel only the owner can read: channel settings → Integrations → Webhooks →
   New Webhook, name it `Rift Manager`, Copy Webhook URL.
2. On the server: `sudoedit <service environment file>` and add `ALERT_WEBHOOK_URL=<webhook URL>` (mode 640, owner
   root, group = the service user). Before the go-live switch, use the backup units' environment file of
   "Backups (F12-d)" (the job units read the same `EnvironmentFile=`). Never paste the URL in a chat, ticket,
   commit or unit file: anyone with it can post to the channel. Leaked: delete the webhook in Discord and make a
   new one.
3. Test (as the service user, with that environment):
   ```bash
   sudo systemd-run --quiet --pipe --wait --collect \
     -p User=<service user> -p WorkingDirectory=<deployed checkout> -p EnvironmentFile=<service environment file> \
     <deployed checkout>/venv/bin/python <deployed checkout>/scripts/alert.py send --title test --message test
   ```
   `Alert sent.` and a `**[FAIL] test**` message in the channel. Running it again within the hour prints
   `Alert skipped: the same alert was sent less than 60 min ago.` Without the variable it prints
   `ALERT [FAIL] test: test (ALERT_WEBHOOK_URL is not set: not sent)` and exits 0.

### External uptime and heartbeat checks (owner, F12-R18)

1. Pick a free external monitoring service (D-F12-5) with an HTTP(S) uptime check and heartbeat (cron) checks,
   and make it alert to the same Discord channel (or e-mail).
2. Uptime: one HTTPS check of `<BASE_URL>/riftbound/api/v1/health` every 5 minutes, expecting 200 (it answers
   503 without the database). It runs from outside, so it also sees the proxy and DNS.
3. Heartbeats: one check per job, period 1 day: `daily_prices` (grace 3 h: the 06:30 load and its 08:00
   retry), `value_snapshot`, `products_refresh`, `price_alerts` (they follow `daily_prices`), `riot_sync` (twice a
   day), `sessions_purge`, and the backup (`BACKUP_HEARTBEAT_URL`). Put each ping URL in the environment file:
   `HEARTBEAT_URL_DAILY_PRICES=<ping URL>`, ... (a ping URL is a secret too).
4. `flask config check` with that environment shows `OK   ALERT_WEBHOOK_URL (set)` and
   `OK   HEARTBEAT_URL_<KIND> (set: DAILY_PRICES, ...)`; a heartbeat starts with the next successful job after
   the runner reads the file (each run is a new process: nothing to restart).

### Install the units (owner)

1. Deploy the F12-e commit (pull + restart).
2. Copy and adapt (user, paths, `EnvironmentFile=`; in `riftbound-check-host.service` replace `<APP_URL>` with
   the app's base URL from this host, scheme included, and `<PUBLIC_HOST>` with the public host name whose
   certificate the proxy serves; add a `--data-dir` per image folder on another filesystem):
   `sudo cp docs/systemd/riftbound-alert@.service docs/systemd/riftbound-check-host.{service,timer} /etc/systemd/system/`.
3. Add `OnFailure=riftbound-alert@%n.service` to the `[Unit]` section of each installed job and backup unit
   (copy the new templates over them, keeping your edits, or `sudo systemctl edit <unit>` and add it there),
   then `sudo systemctl daemon-reload`.
4. Test the alert unit: `sudo systemctl start riftbound-alert@test.service`, then
   `journalctl -u riftbound-alert@test.service -n 20 --no-pager` (`Alert sent.`, a "test failed" message).
5. One check by hand: `sudo systemctl start riftbound-check-host.service`;
   `journalctl -u riftbound-check-host.service -n 30 --no-pager`; fix or accept each WARN/FAIL.
6. `sudo systemctl enable --now riftbound-check-host.timer`; `systemctl list-timers riftbound-check-host.timer`.
7. Go-live check (F12-R32): force one failure, e.g. `sudo systemd-run --unit=rb-fail-test
   -p OnFailure=riftbound-alert@rb-fail-test.service.service /bin/false`, and see the alert arrive.

### Rollback

`sudo systemctl disable --now riftbound-check-host.timer`; remove `OnFailure=` from the installed units (or copy
the previous templates back), remove `riftbound-alert@.service` and `riftbound-check-host.*` from
`/etc/systemd/system/`, `sudo systemctl daemon-reload`. Unset `ALERT_WEBHOOK_URL` and the `HEARTBEAT_URL_*` lines
to stop every alert and ping at once (no restart needed for the scripts and the runner). Reverting the code
removes the scripts and the heartbeats (deploy with a restart); `/var/lib/rbapp` holds only the de-duplication
state and can be deleted.

## Scheduled jobs (from F4)

Jobs are Flask CLI commands run by systemd timers on the dev server. Each phase that adds a job documents
here: the command, the unit/timer names, the schedule, the logs and how to run it by hand.

### Job runner (F4-a)

Background work is a row in `riftbound.rbjobs`. Something queues it (`flask jobs enqueue <kind>`, a timer,
later an admin endpoint); `riftbound-jobs.timer` starts `flask jobs run-pending` every minute, which marks
jobs running past their timeout as `error`, then claims each queued job, runs it and records `success` or
`error` with the result or the message. Only one job per kind can be queued or running. The runner exits 0
even when a job failed (the failure is on the job). Overlapping runs are safe: the unit wraps the runner
in `flock -n /run/riftbound/jobs.lock` and each job is claimed with a conditional `UPDATE`. Kinds today:
`heartbeat` (diagnostic, 60 s timeout), `daily_prices` (daily Cardmarket load, 1800 s timeout, F4-b below) and `value_snapshot` (F4-c below).
`price_alerts` (F4-g-2, "Wishlist price alerts" below): allowed by migration `0027_jobs_price_alerts`,
registered since F4-g-2, no timer: queued by `daily_prices`. Rollback: the 0027 downgrade refuses while
`price_alerts` jobs exist (`DELETE FROM riftbound.rbjobs WHERE rbjob_kind = 'price_alerts';`).

Templates: `docs/systemd/` (`riftbound-jobs.service` + `.timer`). They use the same user, working
directory and environment file as `docs/riftbound.service`; adapt them to the values in `ops.local.md`.

Upgrade order (first deploy of F4-a):

1. Backup (command in `ops.local.md`).
2. `venv/bin/flask db upgrade`, then `venv/bin/flask db check` (no drift).
3. Restart the service.
4. Install and enable the timer:

   ```bash
   sudo cp docs/systemd/riftbound-jobs.service docs/systemd/riftbound-jobs.timer /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now riftbound-jobs.timer
   systemctl list-timers riftbound-jobs.timer
   ```

5. Check: `venv/bin/flask jobs enqueue heartbeat` (`Queued job <id> (heartbeat).`), and a minute later
   `venv/bin/flask jobs list`: the job shows `success`.

Operations:

- Logs: `journalctl -u riftbound-jobs.service -n 200 --no-pager` (one line per job, then
  `Ran <n> job(s).`; `No pending jobs.` on idle minutes).
- Run by hand (as the service user, from the deployed checkout): `venv/bin/flask jobs run-pending`. Or
  start the unit once: `sudo systemctl start riftbound-jobs.service`.
- History: `venv/bin/flask jobs list [--limit N]` (newest first, default 20).
- Queue a job: `venv/bin/flask jobs enqueue <kind> [--param key=value]...`.
- Disable (rollback): `sudo systemctl disable --now riftbound-jobs.timer`. Queued jobs stay queued until
  the timer is enabled again. Removing the table is `flask db downgrade 0006_user_prefs` (drops the job
  history; owner's go-ahead only; with F4-b deployed, first follow its rollback below).

### Daily Cardmarket load (F4-b)

`riftbound-daily.timer` (06:30 Europe/Madrid) starts `riftbound-daily.service`, which runs
`flask jobs enqueue daily_prices`; the job runner picks it up within a minute. The job loads the three
Cardmarket files (price guide, singles, non-singles) from the default allow-listed URLs, validates the load,
links the clear auto-match cases and lists the doubtful ones for review. It ends `error` (and links nothing)
when the loader fails or the validation fails (`Validation failed: no price rows for <date>`,
`Validation failed: <file> missing for <date>`). `riftbound-daily-retry.timer` (08:00 Europe/Madrid) starts
`riftbound-daily-retry.service`: `flask jobs enqueue daily_prices --unless-succeeded-today` prints
`Skipped: a 'daily_prices' job already succeeded today (job <id>).` and exits 0 when a run succeeded on the
current UTC date, and queues the job again otherwise. Both services use the same user, paths and
environment file as `riftbound-jobs.service`.

Install (after the F4-b deploy: backup, `venv/bin/flask db upgrade` to `0008_jobs_daily_prices`,
`venv/bin/flask db check`, restart; `riftbound-jobs.timer` must already be enabled):

```bash
sudo cp docs/systemd/riftbound-daily.service docs/systemd/riftbound-daily.timer \
        docs/systemd/riftbound-daily-retry.service docs/systemd/riftbound-daily-retry.timer \
        /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now riftbound-daily.timer riftbound-daily-retry.timer
systemctl list-timers 'riftbound-daily*'
```

Check: run it once by hand with `venv/bin/flask jobs enqueue daily_prices`, then a few minutes later
`venv/bin/flask jobs list`: the `daily_prices` row shows `success` (or `error` and its message). Logs:
`journalctl -u riftbound-daily.service -u riftbound-daily-retry.service -u riftbound-jobs.service -n 200 --no-pager`.

Read the result (there is no `flask jobs` command for it; this prints the latest `daily_prices` job):

```bash
venv/bin/flask shell <<< "import json; from app.models import RbJob; j = RbJob.query.filter_by(rbjob_kind='daily_prices').order_by(RbJob.rbjob_id.desc()).first(); print(j.rbjob_id, j.rbjob_status, j.rbjob_message); print(json.dumps(j.rbjob_result, indent=2, ensure_ascii=False))"
```

`rbjob_result` holds:

- `validation`: the loader date, per file the status of its last `rbcm_load_history` row of that date
  (`success`, or `skipped` when the product file was unchanged) and its rows, `price_rows`,
  `products_today` and `new_products` (products of that date never seen on an earlier date).
- `auto_match`: `linked` (written by this run: one unmapped product and one free candidate card in its
  metacard group, `match_type='auto'`, confidence 0.7), `proposed` (pairs the matcher would make) and
  `review` (how many products need a human). The loader's exact-name rule still links its own cases first.
- `review` (at most 200 items) and `review_total`: the unmapped singles of the load date that were not
  linked, each with `product_id`, `name`, `expansion_id`, candidate cards and a `reason`:
  `no_candidates` (no card with that name), `ambiguous` (several products or several candidate cards in
  the group), `conflict` (the card slot is already taken or proposed for two products) or `ignored_pair`
  (ignored in the mappings browser). Link them by hand in the admin mappings screens; the planner uses the
  list to add matching rules.

Rollback: `sudo systemctl disable --now riftbound-daily.timer riftbound-daily-retry.timer` (the job kind
stays registered and can still be queued by hand). Downgrading the migration (owner's go-ahead only)
needs the `daily_prices` rows gone first, otherwise it stops with a clear message:
`DELETE FROM riftbound.rbjobs WHERE rbjob_kind = 'daily_prices';` then
`venv/bin/flask db downgrade 0007_jobs`.

### Riot sync (F13-c)

The `riot_sync` job (timeout 1800 s) keeps the catalog in line with the official gallery: it always
inserts new cards, auto-applies differences around a release (21 days before until 13 days after) and
records anything else in `rbcardchanges` for the admin. Manual runs queue
`venv/bin/flask jobs enqueue riot_sync [--param trigger=schedule] [--param sets=OGN,OGS]` (no `sets` =
every gallery set); the F13-d timers queue the schedule. Unknown set codes fail the job
(`riot_sync: unknown set(s): …`).

Run by hand (as the service user, from the deployed checkout): the command above, then a minute later
`venv/bin/flask jobs list`. Read the result with the one-liner below (it prints the latest `riot_sync`
job): `validation`-style summary per set (`window`, `inserted`, `applied`, `proposed`, `unchanged`,
`missing_from_gallery`, `images`, `error`). `gallery.unparsed` counts the gallery items the sync
skipped and `gallery.unparsed_ids` names up to 10 of them (also shown in Admin → Riot, job detail).
Since 2026-11-18 every gallery card is imported (runes `r01`, `r01a`, special prints `sp1`, any
other `<set>-<rest>` id; the set comes from the gallery's set filter, `docs/api.md` → "Sync, jobs
and change review"), so `unparsed` should be 0; anything else names a new id shape to look at.

```bash
venv/bin/flask shell <<< "import json; from app.models import RbJob; j = RbJob.query.filter_by(rbjob_kind='riot_sync').order_by(RbJob.rbjob_id.desc()).first(); print(j.rbjob_id, j.rbjob_status, j.rbjob_message); print(json.dumps(j.rbjob_result, indent=2, ensure_ascii=False))"
```

Manual runs come from the app (Admin → Riot, `POST /riftbound/api/v1/admin/riot/sync`); the old Jinja
button went with the Jinja web (PR 3/3 of its retirement).

The `am` job runs every day at 08:00 Europe/Madrid (pre-release, post-release and, on the 1st of
the month, `monthly` sets); the `pm` job runs at 14:00 (pre-release only). A scheduled run with no
due set ends `success` with `{"message": "nothing due", "sets": []}` and fetches nothing.

Install (after the F13-c deploy: backup, `venv/bin/flask db upgrade` to `0012_jobs_riot_sync`,
`venv/bin/flask db check`, restart):

```bash
sudo cp docs/systemd/riftbound-riot-sync-am.service docs/systemd/riftbound-riot-sync-am.timer \
        docs/systemd/riftbound-riot-sync-pm.service docs/systemd/riftbound-riot-sync-pm.timer \
        /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now riftbound-riot-sync-am.timer riftbound-riot-sync-pm.timer
systemctl list-timers 'riftbound-riot-sync*' --no-pager
```

An exit 1 from a timer unit (`SuccessExitStatus=1`) means a sync was already queued or running:
the run is skipped, nothing failed.

Rollback: disable both timers (`sudo systemctl disable --now riftbound-riot-sync-am.timer
riftbound-riot-sync-pm.timer`); downgrading the migrations (owner's go-ahead only) drops the change
table and its history. The 0012 downgrade refuses while `riot_sync` jobs exist, so delete them first
(`DELETE FROM riftbound.rbjobs WHERE rbjob_kind = 'riot_sync';`), then
`venv/bin/flask db downgrade 0011_card_changes` (runs the 0012 and 0011 downgrades).

How to review Riot changes (F13-g): after a monthly-window load, open `/riftbound/app/admin/riot/changes`
as an admin. Each row shows the card, the field and the old vs new value; approve or reject it there
(single or in bulk with the checkbox selection). A change whose card no longer matches is reported as
stale and stays undecided. Approving an `image_url` change re-downloads the image over the card's file.

Comparison rules (owner feedback 2026-10-29): the gallery sends `name` and `subtitle` apart; a
non-Legend, non-Signature card stores "Name, Subtitle" ("Ahri, Alluring"), Legends keep the bare
name. The gallery's "Champion Legend" is stored as "Legend". In a set with `rbset_ncard` (the card
count the owner sets by hand in `rbset`; VEN = 166) a card numbered above it is Showcase, and at or
below it a gallery "Showcase" never replaces the stored rarity; a set without a count compares the
rarity as before. Image URLs that differ only in the query string (`?accountingTag=RB`) are the same
image: no proposal, no write.

Recheck pending proposals after a rule change (S17). Proposals made before the rules above stay
pending until rechecked; the recheck re-evaluates every pending row against the stored card with the
same rules (no network) and marks the ones that are no longer a change `obsolete` (`decided_at` =
now, `decided_by` NULL, one `riot.recheck` audit row); nothing is deleted. Needs migration
`0023_card_changes_obsolete`. **Take a `pg_dump` first** (owner's go-ahead), then look at the dry run:

```bash
pg_dump -h <host> -U <user> -d <database> -n riftbound -Fc -f ~/backups/rbapp/riftbound_pre_recheck_$(date +%Y%m%d_%H%M).dump
venv/bin/flask db upgrade                       # to 0023_card_changes_obsolete, then restart
venv/bin/flask riot recheck-pending --dry-run   # counts per set and field, changes nothing
venv/bin/flask riot recheck-pending
```

Output: `Checked N pending proposals: X obsolete, Y still pending.` then one `  SET field: n` line per
set and field made obsolete. A second run reports 0 obsolete. Obsolete rows leave the pending list and
the bulk actions (they answer `decided`), are listed with `?status=obsolete`, and never block a later
proposal of the same value (only `rejected` does). Undo for one batch: restore the dump, or
`UPDATE riftbound.rbcardchanges SET rbchg_status = 'pending', rbchg_decided_at = NULL WHERE
rbchg_status = 'obsolete' AND rbchg_decided_at = '<the run's time>'`. The `0023` downgrade refuses
while obsolete rows exist (set their status first).

#### Riot gallery values can be wrong (F13-i G1)

Riot's gallery metadata is sometimes wrong (the 2026-12-02 audit found wrong types, domains and
rarities in RAD and VEN; the printed card image decides). Fix the card in Admin > Cards
(`/riftbound/app/admin/cards`): the edit keeps the replaced Riot value as a `rejected` change
(listed in Admin > Riot > Changes with `status=rejected`) plus a `card.override` audit row, and the
sync leaves that field alone in every window: it is neither applied (also in `pre_release` /
`post_release`) nor proposed, and counted as `locked` in the job result. Rejecting a proposal in
the review locks its value the same way. The lock ends when Riot publishes a third value (it is
applied or proposed as usual) or when a later change of that field is approved. To accept Riot's
value again, edit the card back to it (the sync then finds no difference; that edit rejects your
previous value in turn). Never delete `rbcardchanges` rows without a dump. After fixing a base card,
accept the offer to fix its promo copies (F13-i G5): when a promo (`<set>X`, same number) or
plated (`PLAT/<set><number>`) copy still holds the old value, Admin > Cards asks "Apply the same
change to N copies?"; "Apply to selected" writes each checked copy the same way (its own
`rejected` row and `card.update` / `card.override` audit rows) and skips a copy whose value
changed meanwhile. Check which fields of a
card are locked:

```sql
SELECT rbchg_id, rbchg_field, rbchg_status, rbchg_old_value, rbchg_new_value, rbchg_decided_at
FROM riftbound.rbcardchanges
WHERE rbchg_rbset_id = '<SET>' AND rbchg_rbcar_id = '<id>' AND rbchg_status IN ('approved', 'rejected')
ORDER BY rbchg_field, rbchg_id;
```

The gallery is read from `https://playriftbound.com/en-us/card-gallery/` since F13-i G1 (the old
`riftbound.leagueoflegends.com` address answers 301 there).

#### Card checks (F13-i G2)

Read-only checks of the stored catalog (`app/services/card_sanity.py`). Each Riot sync lists the
findings of its sets in the job result (`sets[].warnings`, Admin > Riot > a run); the whole list
is Admin > Riot > "Card checks" (`GET /admin/riot/checks`) and the count the overview tile "Card
check findings". They never change a card and never fail a sync (`warnings_error` > 0 or the
alert "N checks could not run" means a rule raised: see the app log for `Card check ... failed`).
A finding is a card to look at, not always a wrong card: compare with the printed card image,
then fix it in Admin > Cards (the card link of the list opens it; the edit also locks the value,
G1). Promo copies (`*X`, `PLAT`) follow their base card: fix those too. What each rule means:

| Rule | Means | Usual fix |
|------|-------|-----------|
| `empty_type` | No type (also tokens and copies) | Set the type of the printed card |
| `empty_domain` | No domain (Battlefields apart) | Set the domain (`Colorless` for tokens without one) |
| `unit_without_might` | A Unit with no might | Usually a Gear or Spell typed Unit: fix the type, or add the might |
| `spell_with_might` | A Spell with a might | Usually a Unit typed Spell: fix the type |
| `domain_out_of_block` | Its two neighbours by number share another domain | Usually the domain is wrong |
| `rarity_out_of_order` | Rarity not between its neighbours' in its domain block | Check the rarity gem of the printed card |
| `champion_outside_legend_domains` | A Champion Unit outside the domains of its legend in the set | Check the domain |
| `sibling_mismatch` | Other printings of the name have another domain | Fix the odd printing |

Known limits (audit of 2026-12-02): the block rules miss a card at the edge of a block or next
to another error, and skip a set without rarity order (OGS). To list the findings of the real
catalog from the server shell (read only):

```bash
PYTHONPATH=. venv/bin/python -c "from app import create_app; from app.services import riot_sync; app = create_app()
with app.app_context():
    findings, failed, _ = riot_sync.catalog_findings()
    [print(f.set_id + '-' + f.card_id, f.rule, f.message) for f in findings]; print(len(findings), 'findings,', failed, 'rules failed')"
```

### Collection value snapshots (F4-c)

The `value_snapshot` job (timeout 900 s, no params) stores, for every user with at least one collection
line, today's collection value in `rbvaluesnaps` (value, cost, copies, distinct printings, lines without a
price), priced by the same code as `GET /collection`. When `daily_prices` succeeds, its last step queues it
and the job runner (which keeps claiming queued jobs) runs it right after the load; `daily_prices` shows
`"queued": ["value_snapshot", "products_refresh", "price_alerts"]` in its result (F14-a, F4-g-2). A snapshot that cannot be queued never
fails the price load.
A second run the same day replaces that day's rows; the history cannot be rebuilt later, so do not delete rows.

Since F14-c (migration `0022_snapshot_products_value`) each row also stores `rbvsn_products_value`: the value
of the user's sealed products (`rbuserproducts`, sum of price x quantity over the priced lines, priced like
`GET /me/products`), kept apart and never added to `rbvsn_value`. It is NULL for a user without product lines
and for every row taken before 0022. A user with product lines but no collection lines now gets a row too,
with the cards at 0 (`rbvsn_value` 0, `rbvsn_cost` NULL, qty, unique and unpriced 0); a user with neither gets
no row. The job result adds `products_value` (the sum over all users). Rollback: the 0022 downgrade drops the
column and its values, and the 0021 downgrade drops `rbuserproducts` with every user's products, so back up
first and only with the owner's go-ahead.

By hand: `venv/bin/flask jobs enqueue value_snapshot`, then `venv/bin/flask jobs list`. Read today's rows:

```bash
venv/bin/flask shell <<< "from app.models import RbValueSnapshot as S; from app.utils import clock; [print(r.rbvsn_user_id, r.rbvsn_date, r.rbvsn_value, r.rbvsn_cost, r.rbvsn_qty, r.rbvsn_unique, r.rbvsn_unpriced) for r in S.query.filter_by(rbvsn_date=clock.utcnow().date())]"
```

Install (after the F4-c deploy: backup, `venv/bin/flask db upgrade` to `0017_jobs_value_snapshot` (runs
`0016_value_snapshots` and `0017`), `venv/bin/flask db check`, restart the service). No new timer. Rollback:
the 0017 downgrade refuses while `value_snapshot` jobs exist (`DELETE FROM riftbound.rbjobs WHERE
rbjob_kind = 'value_snapshot';`), and the 0016 downgrade drops `rbvaluesnaps` with every snapshot taken, so
only with the owner's go-ahead.

### Product catalog refresh (F14-a)

The `products_refresh` job (timeout 600 s, optional param `date=YYYYMMDD`, default the latest
`rbcm_products` date) brings the product catalog `rbproducts` in step with the non-single Cardmarket
products of that date: new ids are inserted (name, category, kind, set of the mapped expansion), existing ones
get name, category and `listed = true`, and kind / set unless `rbpdt_kind_locked` / `rbpdt_set_locked`;
`nonsingle` products missing from the date get `listed = false`. Rows are never deleted. `daily_prices`
queues it after `value_snapshot` (each on its own: one active or failing does not stop the other). A date
without non-single products is an error and changes nothing; so is an unknown param or a bad date.

Product kinds: the owner's taxonomy of 2026-11-20 (migration `0033_product_kinds`), one kind per
Cardmarket category:

| Cardmarket category | Our kind (label) |
|---|---|
| Singles (`Riftbound Single`) | `card` ("Cards"): every card imported from Riot plus the promotional ones with their card code; virtual, never a catalog product |
| Booster (`Riftbound Booster`) | `booster` ("Booster") |
| Booster Boxes (`Riftbound Display`; a case such as 'Origins Case' too) | `booster_box` ("Booster boxes") |
| Champion Decks (`Riftbound Champion Decks`) | `champion_deck` ("Champion decks") |
| Box Sets (`Riftbound Riftbound Box Sets`) | `sealed_box_set` ("Sealed box sets"); **name rule:** a product whose name has `deck` (the Trial Decks) is a `champion_deck` |
| Accessories, every subcategory (sleeves, playmats, binders, deck boxes, dice, tokens...) | `accessory` ("Accessories"); the Cardmarket category name stays in `rbpdt_category` as the subcategory |
| Sets (`RB Set`: one card of each rarity of a set) | not used: never in the catalog ("Not used" in the admin's expansion products) |
| Sealed Products | not used: never in the catalog ("Not used") |
| any other category | `other` ("Other"), a technical fallback |

**Name rule to confirm (owner, CM-g 2026-11-20):** inside Box Sets the Trial Decks are champion decks
because the owner said a trial deck is a champion deck. To drop it, remove the `champion_deck` /
`box set` / `deck` rule of `_RULES` in `app/services/products.py` (and its tests); the Trial Decks then
become sealed box sets.

The rules (`app/services/products.py::kind_for(category, name)`, case-insensitive, the first that matches
wins; only the Box Sets rule reads the product name; `kind_sql` is the same rules as SQL):

| Rule (in order) | Kind |
|---|---|
| category has `sealed product` | not used (`unused`) |
| category has `accessor`, `sleeve`, `playmat`, `play mat`, `binder`, `album`, `portfolio`, `deck box`, `storage`, `dice`, `token`, `life counter` or `protector` | accessory |
| category has `case`, `booster box` or `display` | booster_box |
| category has `booster` | booster |
| category has `box set` **and** the name has `deck` | champion_deck |
| category has `box set`, `bundle` or `gift` | sealed_box_set |
| category has `starter` or `deck` | champion_deck |
| category is `set` / `sets` or ends with the word `set` / `sets` (Cardmarket Sets, `RB Set`) | not used (`unused`) |
| anything else | other |

`refresh_products` skips the products of a not used category (counted in `skipped`): no `rbproducts`
row is created; a row stored before the taxonomy is treated as missing from the file (`listed = false`,
never deleted, kind untouched). The `rbcm_products` history rows are never touched. Unlocking a kind by
hand (`PATCH /admin/products/<id>` `kind: null`) recomputes it with the same rules and the product's
name (a not used category gives `other`, the CHECK has no `unused`). A rule change reaches the stored
kinds only through a refresh, and only the **unlocked** ones (a kind the admin set by hand stays). The
admin's expansion products list computes the kind on the fly, so it shows the new kinds at once.

After the `0033_product_kinds` deploy (the migration renames the stored kinds: box and case →
booster_box, starter → champion_deck, bundle → sealed_box_set, sleeves → accessory) run
`venv/bin/flask jobs enqueue products_refresh` then `venv/bin/flask jobs run-pending` (or wait for the
next daily load) so the unlocked kinds follow the rules and the not used products are unlisted; its
`updated` and `skipped` counts say how many rows changed and how many products were not imported.

By hand: `venv/bin/flask jobs enqueue products_refresh [--param date=YYYYMMDD]`, then
`venv/bin/flask jobs list`. Read the counts (`date`, `new`, `updated`, `not_listed`, `skipped`, `total`) of the latest job:

```bash
venv/bin/flask shell <<< "from app.models import RbJob as J; j = J.query.filter_by(rbjob_kind='products_refresh').order_by(J.rbjob_id.desc()).first(); print(j.rbjob_id, j.rbjob_status, j.rbjob_result or j.rbjob_message)"
```

Install (after the F14-a deploy): backup first, `venv/bin/flask db upgrade` to `0020_jobs_products_refresh`
(runs `0019_products_catalog`, which moves the `rbproducts` key to the product id and refuses while a
product id is in more than one row, and `0020`), `venv/bin/flask db check`, restart the service, then
`venv/bin/flask jobs enqueue products_refresh` and read the counts. No new timer. Rollback: the 0020
downgrade refuses while `products_refresh` jobs exist (`DELETE FROM riftbound.rbjobs WHERE rbjob_kind =
'products_refresh';`); the 0019 downgrade refuses while a product has no set (`rbpdt_id_set IS NULL`; set it
or delete those rows) and drops the new columns (category, kind, locks, hidden, listed), so only with the
owner's go-ahead.

### Wishlist price alerts (F4-g-2)

The `price_alerts` job (timeout 900 s, no params) raises the wishlist price alerts of the latest Cardmarket
price load (`rbwishlistalerts`; rule in `docs/api.md` → "Wishlist alerts (F4-g-2)"): for every user, one
alert per card target and price date when any wishlist line of that target with a max price is at or below
it. `daily_prices` queues it last, after `value_snapshot` and `products_refresh` (each on its own: one
active or failing does not stop the others, and none can fail the price load). The price date is the newest
`rbcm_price` date, so a second run on the same load creates nothing (`alerts_created: 0`); the next load
raises the alerts again while the prices stay low. No price load at all is an error (`price_alerts: no
Cardmarket prices loaded`); any param is an error.

By hand (for example to check the job after a deploy): `venv/bin/flask jobs enqueue price_alerts`, then
`venv/bin/flask jobs list`. Read the counts of the latest job (`price_date`, `lines_checked` = lines with a max
price, `cards_checked` = user + card targets, `alerts_created`, `skipped_no_price` = targets without a price):

```bash
venv/bin/flask shell <<< "from app.models import RbJob as J; j = J.query.filter_by(rbjob_kind='price_alerts').order_by(J.rbjob_id.desc()).first(); print(j.rbjob_id, j.rbjob_status, j.rbjob_result or j.rbjob_message)"
```

Expected: `success`, `price_date` = the date of the last load, and on a second run the same day
`alerts_created: 0`. Install: no migration (`0027_jobs_price_alerts` must already be applied), restart the
service and rebuild the frontend; the first alerts come with the next `daily_prices` run. Rollback: revert the
code; the alerts already raised stay in `rbwishlistalerts` (harmless; the 0026 downgrade would drop them with
the wishlists, so only with the owner's go-ahead).

### Session purge (F9-a)

Every sign-in is a row of `rbsessions` (F9-a). Ended rows stay until they are purged: revoked ones (logout,
"sign out" of a device, a password change, `flask users block|set-password`), remembered ones past their
30 days and the others idle for 12 hours. The `sessions_purge` job (timeout 300 s, no params) deletes them
and returns `{purged: n}`; active sessions are never touched. `riftbound-sessions-purge.timer` starts
`riftbound-sessions-purge.service` every day at 04:15 Europe/Madrid (`Persistent=true`), which queues it
with `flask jobs enqueue sessions_purge --unless-succeeded-today`; the job runner (`riftbound-jobs.timer`)
runs it.

Install (sudo, after migration `0029_sessions` is applied) and check:

```bash
sudo cp docs/systemd/riftbound-sessions-purge.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now riftbound-sessions-purge.timer
systemctl list-timers riftbound-sessions-purge.timer          # next run
venv/bin/flask sessions purge --dry-run                       # "Would purge <n> session(s)", deletes nothing
venv/bin/flask jobs enqueue sessions_purge                    # one run now, then:
venv/bin/flask jobs list                                      # sessions_purge success, result {purged: n}
```

`venv/bin/flask sessions purge` runs the same purge at once without the job runner.

Rollback: `sudo systemctl disable --now riftbound-sessions-purge.timer && sudo rm
/etc/systemd/system/riftbound-sessions-purge.{service,timer} && sudo systemctl daemon-reload`. Before a
downgrade of `0029_sessions` delete the jobs of this kind
(`DELETE FROM riftbound.rbjobs WHERE rbjob_kind = 'sessions_purge'`; the downgrade refuses while they
exist), then `venv/bin/flask db downgrade 0028_legacy_schema_cleanup` and redeploy the previous commit:
the downgrade drops every session, so every user signs in again once more.

## Server-side sessions (F9-a, migration 0029)

Revision `0029_sessions` adds `rbsessions` and the `sessions_purge` job kind. The identity in the session
and remember cookies changes from a plain user id to `s:<token>`, so **every user signs in again once**
after the deploy (old cookies load as anonymous; the app shows its login screen, then stays signed in).
Announce it to the users before the deploy. Order, with the owner's go-ahead:

```bash
venv/bin/python scripts/db_backup.py          # pg_dump first; check the new file in ~/backups/rbapp
git pull --ff-only                            # the F9-a code
venv/bin/flask db upgrade                     # 0029_sessions
venv/bin/flask db check                       # "No new upgrade operations detected."
# restart the service at once (command in ops.local.md): the new code reads rbsessions
```

Then install the purge timer ("Session purge (F9-a)" above) and run the live checks of
`docs/requirements/F9/F9-a-sessions.md`. Rollback: as in "Session purge (F9-a)".

## Legacy schema cleanup (F11-f, migration 0028)

The decks v2 copy (F5-c, `flask decks migrate`) is history: the command, the `RbDeck` model and the
copy service were removed in F11-f, and revision `0028_legacy_schema_cleanup` drops `rbdecks`, the
provenance columns `rbdkh_legacy_name` / `rbdkv_legacy_id`, `rbcol_playset`, `rbcar_banned` and
`rbprf_lang` (D-F11-9). **Data loss**: those rows and values are gone (dev had 3 `rbdecks` rows, all
copied to v2; a production data reset follows); the downgrade re-creates the structure only. The
previous code reads the dropped columns, so restart right after the upgrade. Order, with the owner's
go-ahead:

```bash
venv/bin/python scripts/db_backup.py          # pg_dump first; check the new file in ~/backups/rbapp
git pull --ff-only                            # the F11-f code
venv/bin/flask db upgrade                     # 0028_legacy_schema_cleanup
venv/bin/flask db check                       # "No new upgrade operations detected."
# restart the service at once (command in ops.local.md): the old code reads the dropped columns
cd frontend && npm ci && npm run build && npm run check:dist   # the frontend changed too
```

Rollback: check out the previous code, `venv/bin/flask db downgrade 0027_jobs_price_alerts` (structure
back, empty), restart; the values come back only by restoring the dump.

## Reference snapshots (F13-i G3)

The card guard keeps two **reference snapshots**: what two community card databases, independent of Riot's
gallery, say about every base printing (`{set, id, name, type, domain, energy, power, might, rarity}` in our
vocabulary). Owner decision 2026-12-03: the server refreshes them weekly by a timer; **the Riot sync never calls
these sites**, it only reads the files (from PR 4 of the card guard), so a site that is down, slow or changed can
never block or break a sync. Design: `docs/requirements/F13/F13-i-card-data-guard-design.md` → G3.

- **Sources**: dotgg / riftbound.gg bulk API (`api.dotgg.gg`, one request) → `dotgg.json`; Piltover Archive card
  pages (`piltoverarchive.com/cards?page=1..N`, about 31 pages, at most 60) → `piltover.json`. Not used:
  riftdb.gg (its robots.txt blocks bots) and Riftcodex (it copies Riot). Both sites are community services whose
  terms we have not reviewed: running the refresh automatically is the owner's call (decided yes on 2026-12-03).
- **Politeness**: User-Agent `REFERENCE_USER_AGENT` (default `RiftManager-reference-refresh/1.0`, no host name or
  e-mail), robots.txt of each host read first (a disallowed path is never fetched and that source fails), one
  request per second, 30 s timeout, no redirect followed, no cookie kept or sent, no credential. A 429 or 503 (or
  any other answer than 200) stops that source at once, with no retry. A run is about 33 requests (2 dotgg,
  1 + 31 Piltover) and takes about 35 s.
- **Files**: `REFERENCE_DIR` (absolute path; unset = `<project>/data/reference`, git-ignored; a relative path stops
  the app). `dotgg.json` / `piltover.json` = `{"source", "fetched_at" (UTC ISO), "count", "dropped", "cards"}`,
  one card per line, written atomically (temp file + rename, mode 644). **A failing source keeps its previous
  file untouched.** Promos, oversized cards and token variants are dropped (counted in `dropped`): the sync
  compares base printings only.
- **Stale**: a snapshot older than 30 days. `GET /admin/overview` shows `reference {dotgg, piltover}` with
  `fetched_at`, `count`, `age_days`, `stale` (or null when the file is missing or unreadable).

### Settings

| Variable | Meaning |
|---|---|
| `REFERENCE_DIR` | Folder of the two snapshots; unset = `<project>/data/reference`. Must be writable by the service user (the timer's `User=`) and readable by the app |
| `REFERENCE_USER_AGENT` | User-Agent of the refresh; unset = `RiftManager-reference-refresh/1.0`; printable ASCII, at most 200 characters |

Commented lines for `.env.example`: `docs/knowledge/env-additions-f13i.txt`.

### Run by hand

As the service user, in the deployed checkout, with its environment:

```bash
venv/bin/flask cards reference refresh --dry-run      # fetch and read both sources, write nothing
venv/bin/flask cards reference refresh                # fetch and write dotgg.json and piltover.json
venv/bin/flask cards reference refresh --source dotgg # one source only (dotgg | piltover | all)
venv/bin/flask cards reference status                 # date, cards, age, STALE or missing (no network)
```

Output (one line per source; exit 0 when at least one source was read, 1 when every one failed; the dotgg
figures are those of the API on 2026-12-03):

```
dotgg: 1459 cards, 478 dropped (promo 462, unknown_id 16); written to <REFERENCE_DIR>/dotgg.json
piltover: FAILED: piltoverarchive.com answered 429: stopped without retrying. The previous snapshot is kept (fetched 2026-11-29T04:30:12+00:00).
```

`status`:

```
dotgg: fetched 2026-12-06T04:30:05+00:00, 1459 cards, 0 days old
piltover: fetched 2026-11-01T04:30:40+00:00, <n> cards, 35 days old, STALE
```

A `FAILED` line names the reason: `robots.txt of <host> disallows <path>: not fetched` (the site no longer allows
us: stop and decide whether to drop the source), `<host> answered 429/503: stopped without retrying` (try again
next week or by hand later), `page N of piltoverarchive.com is not in the expected format` / `the answer of
api.dotgg.gg is not in the expected format` (the site changed: the parser in
`app/services/card_reference_sources.py` needs an update), `<host> could not be reached (<error>)`, `the snapshot could not be written (<error>)` (check that
`REFERENCE_DIR` exists or can be created and is writable by the user running the command). A large
`dropped` count with an unknown reason after a site change is a hint too.

### Install the timer (owner)

1. Deploy the G3 commit (pull + restart: `config.py` and the overview changed).
2. Optional: set `REFERENCE_DIR` / `REFERENCE_USER_AGENT` in the service environment file; check with
   `flask config check`.
3. One run by hand as the service user (above): `--dry-run` first, then for real, then `status`.
4. `sudo cp docs/systemd/riftbound-reference-refresh.{service,timer} /etc/systemd/system/` (adapt user, paths and
   `EnvironmentFile=` like the other units), `sudo systemctl daemon-reload`,
   `sudo systemctl enable --now riftbound-reference-refresh.timer`;
   `systemctl list-timers riftbound-reference-refresh.timer` (Sunday 05:30 Europe/Madrid, `Persistent=true`).
5. Logs: `journalctl -u riftbound-reference-refresh.service -n 20 --no-pager`. When every source fails the unit
   fails and `OnFailure=` posts an alert ("Monitoring and alerts (F12-e)"); one failing source does not alert
   (its snapshot just ages and the overview shows it STALE after 30 days).

### Disable or roll back

The refresh only runs when the timer is installed: **not installing it disables it**. To stop it:
`sudo systemctl disable --now riftbound-reference-refresh.timer`, remove the two files from
`/etc/systemd/system/`, `sudo systemctl daemon-reload`. The snapshot files can be deleted (`REFERENCE_DIR`): the
overview then shows `null` and the Riot sync stops cross-checking (`reference: none`, see "Reference cross-check
(F13-i G4)"). Reverting the code removes the command and the overview field (deploy with a restart).

## Reference cross-check (F13-i G4)

From G4 the Riot sync **reads** the two reference snapshots (never the sites) and cross-checks the gallery with
them. Owner decisions 2026-12-02/04: the references win only as **proposals**, never silently. Design:
`docs/requirements/F13/F13-i-card-data-guard-design.md` → G4; API detail: `docs/api.md` → `riot_sync` result and
`GET /admin/riot/changes`.

- **When**: only when both snapshots load and neither is older than 30 days (**stale**) at the time of the run,
  and only for a card both snapshots carry and a field both agree on. Fields: type, domain, energy, power, might,
  rarity (never the name). Copies (`*X` sets, PLAT) are never checked. One source disagreeing, a card missing
  from a snapshot, a missing or stale snapshot: no check, only counters.
- **Comparison** (`app/services/card_reference_check.py`, shared by the sync, the Changes screen and
  `flask cards audit`): empty stat = 0 (`''`, NULL, `0`, `'0'`), domain and type are sets of words (order and case
  ignored), `Colorless` = no domain, rarity exact (empty = none). These are the representation differences the
  catalog had with both snapshots on 2026-12-04 (power `''` vs `0` on 571 cards, empty energy/might vs 0, 76
  Battlefields `Colorless` vs empty, 3 domain word orders): they are never differences.
- **Hold**: a gallery value that differs from the stored one **and** contradicts the value both references agree
  on is held: not applied (even before release and in the 14 days after), not proposed. The job result counts
  `held_by_reference`. A G1 lock still wins (that field counts `locked`, not held).
- **Propose**: a stored value that differs from the value both references agree on (also when Riot says the same
  wrong value, the RAD-106 case, and right after a new card is inserted as Riot says) gets **one pending change**
  with the reference value (`reference_proposed`). The sync never applies it. A pending change of that field with
  another value is set to the reference value; one that already has it is left alone; a reference value you
  rejected is never proposed again (until a later approval of that field).
- **Job result**: per set and in total `held_by_reference`, `reference_proposed`, `reference_checked`,
  `reference_skipped`, `reference_error` (a check that failed: logged, the card synced as without references,
  never a failed sync), and `reference: ok | none | stale`. Admin → Riot → the job detail says "Reference check:
  N held, M proposed" or why it was skipped.

### Approve a batch

Admin → Riot → Changes: the rows both references agree with carry "Both references agree"; the **From
references** chip lists only them (`?reference=true`, computed on read from the current snapshots: no column, no
migration). Set "Per page" to 200, tick "Select the pending ones on this page", "Approve selected", confirm; repeat
per page. Rejecting a row locks that value (it is not proposed again). The flag is computed against the snapshots
**now**: after a refresh that changes a value, the badge follows the new snapshots; while a snapshot is missing or
stale no row carries it and the chip lists nothing.

### Audit by hand: `flask cards audit`

Read only, no network: compares the stored catalog with both snapshots with the same rules, one line per
difference, then a summary.

```bash
venv/bin/flask cards audit                                   # every set and compared field
venv/bin/flask cards audit --set RAD                         # one set
venv/bin/flask cards audit --field domain --field rarity     # some fields (type, domain, energy, power, might, rarity)
```

```
RAD-106 domain Fury -> Chaos
RAD-t01 type (empty) -> Token Unit
2 differences in 2 cards (1379 cards checked, <n> not in both snapshots, <n> fields the snapshots disagree on, <n> copies skipped).
```

`(empty)` = no stored value. Exit 0 = no difference (`No differences (...)`), 1 = differences, 2 = a snapshot is
missing or unreadable (``Cannot audit: the <source> snapshot is missing or unreadable. Run `flask cards reference
refresh` first.``) or `--set` names an unknown set. A stale snapshot is still audited, with a `WARNING: the
<source> snapshot is N days old (stale).` line on stderr. A difference listed here is what the next sync proposes
(unless that value was rejected, or the same change is already pending); copies inherit from their base card.

### Deploy and roll back

Deploy: pull + frontend build + **restart** (no migration, no data change). The first sync after the deploy may
open pending reference changes: review them with the chip above. Roll back: revert the code and restart, or make
the check inactive without a deploy by moving the snapshot files out of `REFERENCE_DIR` (`reference: none`; the
pending reference rows stay and can be rejected or approved as usual).

## Missing promo cards (CM-h)

Riot's gallery does not publish the promo sets, so after the production reset OGNX, SFDX, UNLX,
VENX, RADX, ... have no cards and their Cardmarket products stay unmatched (`no_candidates`; since
CM-n the matcher never falls back to the base set's card, the review says "Only found in another
set"). Owner rule (2026-11-23): a
promo card has the same card id as its base card, in the set whose id is the base set id followed
by `X` (OGN/035 → OGNX/035). PROK and any other id that does not end in `X`, or whose base set
does not exist, are refused until the owner gives their convention; PLAT has its own rule (CM-k,
"Plated cards" below). No migration, no job, no CLI: it is an admin screen.

1. **Map the expansions.** Admin → Cardmarket → Matching → Expansions: map each promo
   expansion to its promo set (create the set with "Create a new set…" when it does not exist:
   the id is the base id + `X`). Only a promo set with a mapped expansion is offered.
2. **Create the missing cards.** Matching → **Missing cards**, choose the promo set. Each
   unmatched single of the latest load gets its base card (same name in the base set) and the
   proposed promo card (`OGNX-035`): rows **To create** start checked, **In the catalog** (the
   promo card exists already) and **By hand** (no card of that name in the base set, more
   products than card slots, no Cardmarket card group) cannot be checked. A common or uncommon
   card absorbs two products (normal N, foil S), every other card and runes one. **Create N
   cards** (confirm) copies the base cards (name, domain, type, tags, energy, power, might,
   ability, rarity, artist; never the image) in one transaction with one audit row
   `cardmarket.promo_cards.create` (Admin → Audit). An existing card is skipped, never
   overwritten.
3. **Link the products.** Matching → Auto-match → Preview, then Apply clear cases (or wait for the
   next daily load). The products of the new cards become clear cases. The normal and foil
   products of a common or uncommon promo card stay **ambiguous** (owner decision 2026-11-23:
   the daily rule never pairs a foil twin): link them by hand from the review list (the cheaper
   one is usually the normal, slot N).
4. **Images.** The promo cards have no image; upload them in Admin → Cards (filter the set,
   "Missing image").

Undo: a wrong promo card is deleted in Admin → Cards (only while no collection line or deck uses
it; unlink its Cardmarket products first). Nothing to roll back on the server side: the deploy is a
pull, a restart and a frontend build.

### Companion promo sets (CM-o)

Cardmarket's one "Origins Promos" expansion (mapped to OGNX) also holds the Proving Grounds promos,
whose cards are OGSX (`COMPANION_SETS = {'OGNX': ('OGSX',)}` in
`app/services/cardmarket_matcher.py`, the single source; OGSX and OGS must exist). Matching →
Missing cards → **OGNX** (the select reads "… (OGNX), N cards to create + OGSX"; OGSX itself is
refused: "OGSX has no Cardmarket expansion of its own: its products are in OGNX.") proposes, per
card group: an OGN name → `OGNX-<id>` as before; a name only in OGS → `OGS-<id> → OGSX-<id>`
(tagged "In Proving Grounds Promos"; a copy of the OGS card); a name that is a card of both OGN and
OGS → **By hand** "A base card of this name in several sets: OGN-…, OGS-…. Link it by hand." (no
tie-break: link it by hand, or create the card in Admin → Cards). An OGSX card made by hand is
**In the catalog**; products already linked (to OGSX or OGS cards) are not listed. **Create N
cards** creates the OGNX and OGSX cards in one transaction, one audit row with `sets {OGNX, OGSX}`.
Then Auto-match links them (a Proving Grounds promo becomes a clear case on its OGSX card). Undo as
above.

### Plated cards (CM-k)

Owner decision 2026-11-24 (option A): set **PLAT** holds the metal copies of cards of other sets
(Cardmarket expansion 6947 'Plated Legends - Metal Cards', one product per plated card, named like
the card without its origin set: a legend has two products, its normal and its Showcase
printing). A plated card is coded `PLAT-<origin set>-<number>` and stored as
set `PLAT`, number = origin set + number in lower case, without the dash: `PLAT-SFD-189` →
`PLAT` / `sfd189`, `PLAT-OGN-066a` → `PLAT` / `ogn066a` (card ids are letters and digits only).

1. **Check the mapping.** Matching → Expansions: expansion 6947 mapped to PLAT.
2. **Delete the cards with the old id first (CM-k2).** A PLAT card made by hand with the plain
   number (`PLAT-189`, `PLAT-145`) is not a plated card: Missing cards shows a red line under its
   rows, "PLAT-189 uses the old id format: delete it (and its link) in Admin > Cards and Linked,
   then create the card here." Unlink its product in Matching → Linked, delete the card in Admin →
   Cards (filter PLAT), then reload Missing cards.
3. **Preview.** Matching → **Missing cards**, choose "Plated Legends (PLAT)". The products are
   grouped by name and each name gets its **origin cards**: the plain printings (all-digit number,
   no variant `a`/`s`, no rune) of that name in any set but PLAT and the promo sets. When they are
   all in one set, **each printing is one plated card** and the products are paired by price and
   rarity: the cheaper product gets the lower rarity (`SFD-189 → PLAT-sfd189`, Rare), the dearer
   the Showcase (`SFD-244 → PLAT-sfd244`); an unpriced product is the dearest (CM-m S5, owner
   decision 2026-11-24: unpriced = highest rarity). **In the
   catalog** = a PLAT card with that number exists; **By hand**: "No card of this name in any
   set.", "Several origin cards: OGN-058, SFD-020." (origins in several sets, a reprint: decide
   which one), "Its origin card cannot be copied" (the number would be over 10 characters), or
   "No card slot left" (more products than printings).
4. **Create** the checked cards (confirm): copies of the origin cards without the image, one audit
   row `cardmarket.promo_cards.create` (set PLAT, `base` null).
5. **By-hand rows.** Admin → Cards → New card (or Matching → To link → Create card): type
   `PLAT-SFD-189` in Number (also `PLAT SFD 189`, `PLAT-sfd189`): the Set becomes PLAT and the
   Number `sfd189`, "Read PLAT-SFD-189 as set PLAT, number sfd189."; with PLAT already chosen type
   `sfd189`. An origin set that does not exist is not guessed (the number is refused). Once the
   PLAT card exists, its row in Missing cards reads In the catalog.
6. **Link.** Matching → Auto-match → Preview, then Apply clear cases (or the next daily load): a
   product with its PLAT card becomes a clear case to `PLAT/<number>` (the two products of a legend
   by price and rarity, as the plan paired them; an unpriced one is the Showcase, CM-m S5), and the
   products of the origin set keep their own cards. Upload the images in Admin → Cards (filter PLAT).

Undo as for the promo cards (delete the card in Admin → Cards while nothing uses it).

## Extra printings (CM-m)

Cardmarket lists three printings of each Radiance legend (Rare 0.02 €, Showcase 45 €, a third at
450 €) while Riot's gallery, so the catalog, has two (`RAD-141`, `RAD-169`): Auto-match leaves the
two unlinked products **ambiguous** (two products for one free card). It is not a name problem
(`Ziggs, Hexplosives Expert` finds the cards by their tag). Owner answer 2026-11-24: the third
printing is the **signed** card, `<id>s` (`RAD-169s`). No migration, no job, no CLI.

1. **See why.** Matching → Auto-match: such a review row reads "3 printings on Cardmarket, 2 cards
   here: create the missing printing"; the link opens Missing cards filtered to that set.
2. **Create.** Matching → **Missing cards** → **Extra printings** (under the promo list; the set
   select keeps `printings=RAD` in the URL). Each group shows its Cardmarket products by price
   (linked ones say to which card), the cards here and the **New card** (`RAD-169s (Showcase)`):
   a copy of the highest all-digit printing (every card field but the image), rarity Showcase.
   **To create** rows start checked; **In the catalog** (the signed card exists: Auto-match links
   it) and **By hand** rows cannot be checked: "More than one extra product" (only one extra
   printing is proposed), "OGN-066 already has a letter variant" (an `a` variant exists: decide by
   hand), "A common or uncommon card has a normal and a foil product", "No printing with a plain
   number" (runes `r01`), "RAD-120s is another card" (the id is taken), "Its copy fails the card
   checks" (an id over 10 characters). **Create N printings** (confirm) creates them in one
   transaction with one audit row `cardmarket.missing_printings.create` (Admin → Audit, target
   `cardmarket` / `missing_printings`). An existing card is skipped, never overwritten.
3. **Link.** Matching → Auto-match → Preview, then Apply clear cases (or the next daily load): the
   group's products pair by price and rank (`917370` → `RAD-169`, `917487` → `RAD-169s`), the
   linked one keeps its card (`917343` → `RAD-141`).
4. **Images.** Upload the signed images in Admin → Cards (filter the set, "Missing image").

**Unpriced = highest rarity (CM-m S5, owner decision 2026-11-24).** A product with no price in the
latest load (no price row, or every price empty) sorts after the priced products of its card
group everywhere: Auto-match (a group with exactly one unpriced product and as many single-slot
cards is now a clear case, the unpriced one on the highest-rank card), the promo plan (CM-h) and
the plated plan (CM-k2: PLAT 922511 (no price) → `rad169`, 922477 (1080 €) → `rad141`). Two or
more unpriced products in one group stay ambiguous; the foil pair of a common or uncommon stays
ambiguous (CM-h decision A); the slot owner rule (#162) is unchanged.

Undo: a wrong signed card is deleted in Admin → Cards (only while no collection line or deck uses
it; unlink its Cardmarket products first). Deploy = pull, restart, frontend build.

## No cross-set auto links (CM-n)

Rule (2026-11-29, after three incidents: promo products linked to their base cards (157, then 89),
the 49 PROK products linked to OGN cards, an OGNX product re-linked to OGN-13 foil S after an
unlink): Auto-match (Matching → Auto-match → Apply and the daily `daily_prices` job) links a
product of an expansion **mapped** to a set only to a card of **that** set. When the set has no
card of the product's name the product is not linked; the Auto-match review lists it as **No
candidates** with "Only found in another set (OGN-001): create the card in PROK or link it by
hand.". Then either create the card in the right set (Prepare → Missing cards for a promo set or
PLAT; Create card on the To link row, CM-i, for the rest) and run Auto-match, or link it by hand.
Exceptions: **tokens** (type `Token…`) may still be linked to the token card of another set
(Cardmarket repeats one token product in several expansions); a product of an **unmapped**
expansion is still matched by name in every set (map the expansion first, Prepare → Expansions).
**Companion sets:** Cardmarket has one "Origins Promos" expansion (mapped to OGNX) holding the
promos of Origins and of Proving Grounds, so its products may also link to OGSX
(`app/services/cardmarket_matcher.py::COMPANION_SETS = {'OGNX': ('OGSX',)}`; OGNX first, never OGN
/ OGS). Another such case is a code change to that constant. For an Origins Promos product named
only in OGS the review says "create the card in OGSX" (CM-o: `detail.suggested_set`), and the
OGNX Missing cards plan creates that OGSX card (below, "Companion promo sets (CM-o)").

**The loader itself no longer links by name (CM-p, 2026-11-30).** Until CM-p every Cardmarket load
(`CardmarketLoader.run`, "Load now" and the daily `daily_prices` job) also linked each unlinked
product whose name equalled exactly one card name of the whole catalog (`match_type='auto'`,
confidence 1.0, foil empty, no audit row), ignoring the ignore list, the mapped set and this rule:
that is how the 49 PROK products and one OGNX product came back on 2026-11-30 after being unlinked
and ignored. Now a load only loads; links come only from the job's Auto-match step
(`match_clear_cases`, confidence 0.7, CM-n rules), Auto-match → Apply and the admin. A guard test
(`tests/test_cm_loader_no_links.py`) fails when new code creates links elsewhere.

Links already stored are not touched: the wrong cross-set links of the incidents stay in Linked →
Conflicts until unlinked once by hand; the next daily run no longer re-creates them. Read-only
check after the deploy: Auto-match → Preview has no clear link whose card set differs from the
product's mapped set. Deploy = pull, restart, frontend build; no migration. Rollback = revert the
commit (the old fallback returns; nothing to undo in the data).

## Missing runes and promo cards by copying a sibling (CM-i)

A product left in To link with no candidate (a rune of a promo set, a card Riot does not
publish) is created from its row: **Create card**. The header names its Cardmarket expansion
(`Expansion #6567 (UNLX)` when Cardmarket gives no name, or `(not mapped)`); **Expansion products**
lists every card and product of that expansion (Kind filter, prices) to tell which set it belongs
to, and closes back onto the form. In **Copy from an existing card** the search starts with the
product name (`Fury Rune`), narrowed by set or type when needed; **Use this card** on the
sibling (for example `OGN-007`) fills name, type, domain, tags, numbers, ability, rarity and artist.
Check the set (the mapped set of the expansion; choose it when not mapped) and type the number
(never copied; a sibling of the same set needs its own number), adjust any field, then **Create
and link**. Undo removes the link only; the card stays (delete it in Admin → Cards). Images are not
copied: upload them in Admin → Cards. Nothing to deploy beyond the frontend build.

## Card images (from M-d)

Card images are not in git and not in the code tree. They live in the data directory set by
`CARD_IMAGES_DIR=<data dir>` in `.env` (absolute path, outside the checkout, owned by the service user; the
host value is in `ops.local.md`). Unset, the app uses `<project>/data/card-images` (git-ignored; dev and
tests only). Flask serves the directory at `/riftbound/media/cards/<folder>/<file>` (public, cached a
week); the admin upload and the Riot scraper write there. The app has no `/riftbound/static/` route
(Jinja retirement, PR 3/3): those URLs are 404. The Nginx template proxies every `/riftbound/` URL to
Flask, so the proxy needs no change.

- Backup: the data directory is the only copy of the scraped and uploaded images. Copy it with the
  database backup (`tar -C <data dir> -czf <backup folder>/card-images-<date>.tar.gz .`, private folder);
  F12-d's weekly run (`scripts/backup.py run --weekly`) archives it: "Backups (F12-d)".
- Copy images from elsewhere: `venv/bin/flask images import-legacy [--source PATH]` copies every
  `<folder>/<file>` of `PATH` (default `app/static/images/cards`) into the data directory. It never
  overwrites a file and never deletes the source, so it can run any number of times; it prints
  `Copied <n>, skipped <m> existing, ignored <k>.`

### Image manager (F13-h)

Admin → **Images** (`/riftbound/app/admin/images`) lists the cards and products without a usable
image (no file name, or a name whose file is not in `CARD_IMAGES_DIR` / `PRODUCT_IMAGES_DIR`; the
switch "Include files missing on disk" off shows only the empty names) and uploads one image per row
("Choose file" or a drop on the row) or many at once ("Upload several images", matched by file name).
The two edit forms (Cards, Products) use the same upload.

- **Processing.** Every upload is decoded and re-encoded on the server: PNG, JPEG or WebP (magic
  bytes, never the name), at most 10 MB and 25 megapixels, a short side of at least 200 px (cards) or
  120 px (products); turned upright, fitted inside **640 × 894** px (cards, ratio 63:88) or
  **640 × 640** px (products) without upscaling or cropping, saved as **WebP quality 85** without
  metadata, written to a temporary file and moved into place (`os.replace`).
- **Naming.** Cards: `<CARD_IMAGES_DIR>/<set lower>/<set lower>_<card id lower>.webp`
  (`ogn/ogn_66.webp`, `ognx/ognx_66.webp`, `plat/plat_sfd189.webp`; the folder is created when
  missing). Products: `<PRODUCT_IMAGES_DIR>/<id>.webp`. A file is never overwritten: a re-upload
  writes `<stem>-2.webp`, `-3`, … and the row names the new file (`image_url` is not written).
- **Previous files.** The file an upload replaced stays until its Undo toast (10 s) goes away; then
  the browser asks the server to delete it (`POST /admin/images/finalize`), which happens only when
  no row names it. The next upload to the same item also deletes its older files of the same name
  family. Undo gives the row its old name back and deletes the new file. A closed tab leaves the old
  file behind: that is what `prune-orphans` is for.
- **Orphans.** `venv/bin/flask images prune-orphans --dry-run` lists the image files (png, jpg, jpeg,
  webp; regular files only, never symlinks) of both directories that no card or product row names,
  one per line (`cards/<folder>/<file>`, `products/<file>`), then `<n> orphan files (dry run, nothing
  deleted).`; without `--dry-run` it deletes them and prints `Deleted <n> orphan files.`. Run it by
  hand, never from a timer, not while an admin is uploading (a file kept for an open Undo is an
  orphan too), and back the directories up first: a deleted file is gone.
- **Live check on one card without touching real images** (after the deploy): as an admin create a
  throwaway card in a throwaway set (Admin → Sets → New set `ZZQA`, Admin → Cards → New card
  `ZZQA-1`), open Admin → Images → Cards, search `ZZQA`, Choose file → a large PNG → Upload: the
  toast reads `Image saved for … zzqa_1.webp, … × … px, … KB.` and
  `curl -sI <URL>/riftbound/media/cards/zzqa/zzqa_1.webp` → 200 `image/webp`; upload again →
  `zzqa_1-2.webp`, wait for the toast to go → `zzqa_1.webp` is gone. Then delete the card and the
  set, and remove the throwaway folder `<CARD_IMAGES_DIR>/zzqa/` by hand (deleting a card never
  deletes its file).

### Deploy of M-d (before or together with the deploy that pulls the M-d commit)

The M-d commit removes the tracked images from git, so the next `git pull` deletes them from the
checkout. Copy first.

1. **Before pulling**: create the data directory (outside the checkout), owned by the service user, and
   copy the images: `cp -a <checkout>/app/static/images/cards/. <data dir>/`. If the pull already
   happened, the files are gone from the checkout: restore them from the previous commit with
   `git -C <checkout> archive <old sha> app/static/images/cards | tar -x -C /tmp/cards-restore` and run
   `venv/bin/flask images import-legacy --source /tmp/cards-restore/app/static/images/cards`.
2. Set `CARD_IMAGES_DIR=<data dir>` in `.env`, deploy, restart, then run `venv/bin/flask images
   import-legacy` (copies 0 if step 1 was done; it also picks up the untracked images the Riot scraper
   left in the checkout).
3. Live check: open the app's Cards page; its images load from `/riftbound/media/cards/…`;
   `curl -sI <URL>/riftbound/media/cards/ogn/ogn_1.png` → 200 with `Cache-Control: public, max-age=604800`.

Rollback: revert the PR and redeploy; the revert puts the tracked images back in the checkout and the
pages read `/riftbound/static/images/cards/...` again. Images added after the deploy exist only in the data
directory: copy them back first (`cp -a <data dir>/. <checkout>/app/static/images/cards/`). Leave the data
directory in place.

### Product images (F14-d)

Product images follow the card image rules: not in git, not in the code tree. They live in
`PRODUCT_IMAGES_DIR=<data dir>` in `.env` (absolute path, outside the checkout, owned by the service
user, a different directory from `CARD_IMAGES_DIR`; the host value is in `ops.local.md`). Unset, the app
uses `<project>/data/product-images` (git-ignored; dev and tests only); a relative path stops the app
(`PRODUCT_IMAGES_DIR must be an absolute path`). The files sit directly in the directory as
`<product id>.<png|jpg|webp>`, written only by the admin upload (`POST /admin/products/<id>/image`);
Flask serves them at `/riftbound/media/products/<file>` (public, cached a week). No proxy change.

- Install (with the F14-d deploy): create the directory, owned by the service user, set
  `PRODUCT_IMAGES_DIR` in `.env`, restart. The app creates the directory on the first upload if it is
  missing, but only with the right owner if the parent allows it, so create it first.
- Backup and copies: same rules as the card images. Copy the directory with the database backup
  (`tar -C <data dir> -czf <backup folder>/product-images-<date>.tar.gz .`); when moving it, copy
  without overwriting (`cp -an <old dir>/. <new dir>/`) and never delete the source. A file copied in by
  hand is not shown until the product's `rbpdt_image` names it: add new images through the admin upload.
- Live check: upload an image on a product in the admin; `curl -sI <URL>/riftbound/media/products/<id>.png`
  → 200 with `Cache-Control: public, max-age=604800`.

## Avatars (F9-c)

Profile photos are user data: not in git, not in the code tree, never public. They live in
`AVATAR_DIR=<data dir>` in `.env` (absolute path, outside the checkout, owned by the service user, a
different directory from `CARD_IMAGES_DIR` and `PRODUCT_IMAGES_DIR`; the host value is in
`ops.local.md`). Unset, the app uses `<project>/data/avatars` (git-ignored; dev and tests only); a
relative path stops the app (`AVATAR_DIR must be an absolute path`). Each avatar is two files
directly in the directory, `<user id>-<version>-256.webp` and `<user id>-<version>-64.webp`, written
only by `POST /riftbound/api/v1/me/avatar` (mode 600, through a temporary `.upload-*.tmp` name in the
same directory and `os.replace`) and served by Flask only to signed-in users at
`/riftbound/api/v1/users/<id>/avatar` (private cache). Nginx never serves the directory: no proxy
change, and do not add an alias for it.

- Install (with the F9-c deploy): `venv/bin/pip install -r requirements.txt` (adds Pillow) **before**
  the restart, otherwise the app does not start (`ModuleNotFoundError: PIL`). Create the directory,
  owned by the service user and writable by it, not readable by others
  (`install -d -m 700 -o <service user> -g <service group> <data dir>`), set `AVATAR_DIR` in `.env`
  (or keep the default), restart. The app creates the directory on the first upload if it is missing,
  but only with the right owner if the parent allows it, so create it first. No migration.
- Permissions: the service user needs read, write and delete in the directory (an upload replaces the
  previous version's files; a failed delete is only logged, `could not delete avatar file ...`, and
  leaves a stale file that nothing serves).
- Backup: the nightly backup (`scripts/db_backup.py`) dumps the database only; it does **not** copy
  `AVATAR_DIR`. The directory is the only copy of the photos: copy it with the database backup
  (`tar -C <data dir> -czf <backup folder>/avatars-<date>.tar.gz .`, private folder, personal data);
  F12-d's weekly run archives it with the image directories ("Backups (F12-d)"). Restoring files without the matching database rows (or
  the reverse) only shows no avatar (404) for those users; nothing breaks.
- Stray files: `.upload-*.tmp` files are left only if the process dies mid-write; they and files of
  versions no row names can be deleted at any time.
- Live check (after the deploy): `POST /riftbound/api/v1/me/avatar` with a phone photo → 200
  `{avatar_url}`; that URL answers `image/webp` 256x256 to a second signed-in account; a private window
  gets 401.
- Rollback: revert the PR, redeploy (Pillow can stay installed). Uploaded files stay in `AVATAR_DIR`,
  harmless; the profile rows keep the stem and version (the reverted code ignores them).

## Two-factor key (F9-d)

TOTP secrets (`rbusermfa.rbmfa_secret_enc`) are stored only encrypted with the Fernet key
`TOTP_ENCRYPTION_KEY`. The database alone cannot produce a code; the key alone holds no secret. Keep
them apart.

- Generate the key once, on the server, printed to the terminal only (never to a file in the checkout,
  never pasted into chat, an issue or git):

  ```bash
  venv/bin/python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  ```

  It is 44 characters of URL-safe base64 (32 bytes).
- Put it only in the service environment file (the file the systemd unit's `EnvironmentFile` names, or
  the environment file of the deployed checkout on the dev server; `ops.local.md` says which), as
  `TOTP_ENCRYPTION_KEY=<key>`, mode 600/640 owned by root or the service user, **before** the restart
  that brings the F9-d code. Every process that runs the app needs the same value (gunicorn and the
  `flask` CLI and timers use the same file).
- Startup: in production a missing key stops the app with `ConfigError` "TOTP_ENCRYPTION_KEY is
  missing", an invalid one with "TOTP_ENCRYPTION_KEY is not a valid key" (the value is never printed).
  In development a missing key only logs a warning and two-factor authentication is unavailable
  (`GET /riftbound/api/v1/me` → `security.mfa.available: false`; the `/me/2fa/*` routes answer 503); an
  invalid one stops the app too.
- Backup: copy the key to the owner's password manager (or another offline place) **apart from** the
  database dumps; a dump and the key together are enough to read every user's TOTP secret. The nightly
  backup does not copy it.
- Lost or changed key: every stored secret becomes unreadable. Signed-in users with 2FA get 503
  "Two-factor authentication is not available" on the 2FA routes and on `POST /me/reauth` with a code
  (logged as `The TOTP secret of user <id> cannot be decrypted`, never the secret). Recovery: set a new
  key, restart, then remove each affected user's 2FA with `venv/bin/flask users reset-2fa <username>`
  (it also ends all their sessions); users set 2FA up again. A user can also turn it off with one of
  their recovery codes, which does not need the key. There is no key rotation tool yet.
- Admin reset (lost phone and codes): `venv/bin/flask users reset-2fa <username>` →
  `Two-factor authentication removed for '<username>'; <n> session(s) ended` (`'<username>' has no
  two-factor authentication` when it is off; nothing changes then). Until F10 this is the only way.
- Live check (after the deploy): `GET /riftbound/api/v1/me` → `security.mfa.available: true`; with an
  authenticator app: setup → enable with a code → 10 recovery codes; disable with a recovery code.
- Rollback: revert the PR and `venv/bin/flask db downgrade -1` (drops `rbusermfa` and
  `rbrecoverycodes`: every user's 2FA is lost; owner's go-ahead). The key can stay in the environment
  (the reverted code ignores it). The packages can stay installed.

## Two-factor sign-in (F9-e)

Since F9-e a user with 2FA on signs in with the password and then a code (`POST /auth/mfa`, see
`docs/api.md` → "Two-factor sign-in (F9-e)"). No migration, no new variable: deploy = restart plus the
frontend rebuild. Until F9-j there is no code screen in the app, so only accounts that turned 2FA on
through the API are affected.

- Wrong codes count towards the same account lock as wrong passwords (the 5th consecutive failure locks
  15 minutes, then 30, 60 ... 24 h; `Retry-After` says how long). `venv/bin/flask users unlock <username>`
  clears the count and the lock, as for wrong passwords.
- A 2FA user who lost the phone signs in with the password and one of their **recovery codes** (each
  works once; the answer says how many are left). From there they can turn 2FA off or make new codes.
- Lost phone **and** recovery codes: `venv/bin/flask users reset-2fa <username>` removes their 2FA and
  ends all their sessions; they then sign in with the password alone and may set 2FA up again. Until
  F10 this is the only way.
- Lost or changed `TOTP_ENCRYPTION_KEY`: a TOTP code at sign-in answers 503 "Two-factor authentication
  is not available" (nothing counted); recovery codes still work (they do not need the key). Otherwise
  `reset-2fa` as above (see "Two-factor key (F9-d)").
- Live check (after the deploy), with a test account that has 2FA on: `POST
  /riftbound/api/v1/auth/login` → `{"mfa_required": true, "methods": ["totp", "recovery"]}`; `GET
  /riftbound/api/v1/me` with the same cookies → 401; `POST /riftbound/api/v1/auth/mfa {"code": "..."}` →
  `{user, recovery_code_used: false, recovery_codes_left: 10}`; a recovery code works once. An account
  without 2FA signs in as before.
- Rollback: revert the PR and deploy again (no data to restore; 2FA users then sign in with the password
  only, and their 2FA settings stay stored).

## Jinja retirement (PR 3/3)

The Jinja web (landing, dashboard, auth forms, sets, cards, collection, decks, price tools, profile,
templates, static assets) is removed; `/`, `/riftbound`, `/riftbound/` and the old page URLs answer a 302 to
the app (table in AGENTS.md → "Old URLs"). No migration, no data change; the legacy tables stay until F11.

- Deploy: the usual "Deploy after a merge" (`requirements.txt` changed only by dropping `beautifulsoup4`, so
  `pip install` changes nothing; no frontend rebuild is needed: only the dev proxy line of
  `frontend/vite.config.ts` changed), then restart.
- `.env`: `LANDING_CACHE_TTL` is no longer read; remove it if present (harmless otherwise).
- Nginx: **no change needed** when it proxies `/` and `/riftbound/` whole to Flask, as `docs/nginx_config`
  does. Only a proxy that serves `/riftbound/static/` from disk, or keeps a separate landing app at `/`, needs
  that block removed (check `ops.local.md`). The `limit_req` line for `POST /riftbound/(login|register)` of
  older copies of the template is now dead (those URLs answer 405) and may stay.
- Live checks:
  - `curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' <URL>/` → `302 <URL>/riftbound/app/`
  - the same for `<URL>/riftbound/` → `/riftbound/app/`, `<URL>/riftbound/collection` →
    `/riftbound/app/collection`, `<URL>/riftbound/login?next=%2Friftbound%2Fcollection` →
    `/riftbound/app/login?next=%2Friftbound%2Fcollection`
  - `<URL>/riftbound/nope` → 404 with the small "Back to the app" page; `<URL>/riftbound/static/css/style.css`
    → 404
  - sign in through the app, open a bookmark of an old page: it lands on the matching app screen.
- Rollback: revert the PR and deploy again (no data to restore).

## Never

- Commit or print `.env`, the database URL, passwords or keys. Write IPs, hostnames or domains in a
  tracked file.
- Run migrations without a backup. Edit the database by hand.
- Push to `main`, force-push, or merge PRs (the owner merges).
- Change the proxy, firewall or other hosts.
