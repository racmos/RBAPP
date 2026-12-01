# F12-c: Deploy script and go-live environment preparation

| Field | Value |
|---|---|
| Phase / unit | F12 / c |
| Branch | `feat/f12c-deploy-script` (stacked on `feat/f12b-csp-enforce`, PR #183; rebased by the owner) |
| Depends on | F12-a (deployed, #181), F12-b (#183) |
| Size forecast | ~900 authored lines (script ~450, tests ~350, docs) |
| Risk | `Risk: item 5 + item 6` (delivery pipeline of the live app; the real service, database and journal are only reachable live, the tests use a fake runner) |
| TDD | ON (strict). Runner: `venv/bin/pytest` (backend). No frontend change |
| Save as | `docs/requirements/F12/F12-c-deploy-script.md` |

Scope note (owner, 2026-11-30): D-F12-6 option A, the dev server **is** promoted to production. There is no
new host, nothing is exported or imported, no release artifact is uploaded and the frontend keeps being built
on the server. So F12-R24 (release artifact), F12-R25 (`deploy.sh <version>` with an artifact, atomic swap,
`--rollback <tag>`) and F12-R26 (dev as staging) are **adapted**: the deploy script deploys `origin/main` into
the deployed checkout, which is the live app. OAuth is out (F9-f/g deferred); no push/VAPID code exists.
`release.yml` is unchanged.

## Objective

The owner deploys a merge with one command that first shows what would change, then (with `--apply`) runs
exactly the steps the change needs in the safe order of the runbook (preflight, configuration check, backup
before a migration, pull, dependencies, migrations, frontend build, restart only when needed, smoke checks)
and stops at the first failure with a rollback hint. Gunicorn gets the two settings the live unit needs
(`RB_THREADS`, `RB_TIMEOUT`), and the switch of the live unit to `RB_ENV=production` with an environment
file is written down step by step for the owner (template + runbook, nothing applied).

## Read first

- `AGENTS.md` (Configuration, Running, Security)
- `docs/requirements/F12/README.md` (F12-R7, R24-R26; D-F12-6, D-F12-11, D-F12-15, D-F12-17)
- `docs/requirements/F12/F12-a-app-hardening.md` (S1-S3, S13)
- `docs/knowledge/ops-runbook.md` ("Deploy after a merge", "Configuration check (F12-a)", "Gunicorn
  configuration file (F12-a)" with the "Live host today" block)
- `gunicorn.conf.py`, `config.py` (`server_settings`, `check_environment`), `app/cli/config.py`,
  `app/cli/jobs.py`, `scripts/db_backup.py`, `docs/riftbound.service`, `docs/systemd/*`

## Live facts (read from the server by the owner, 2026-11-30)

- Service `rbapp.service` + drop-in `rbapp.service.d/gunicorn.conf`:
  `gunicorn --workers 1 --threads 4 --timeout 300 --bind 0.0.0.0:5000 --access-logfile - --error-logfile - run:app`.
- No `EnvironmentFile=`: the settings come from the checkout's `.env` with `RB_ENV=development` (in
  production the app does not read `.env`).
- The deployed checkout is the git repo itself: `git pull --ff-only`, then
  `cd frontend && npm run build && npm run check:dist`; restart with `sudo systemctl restart`.
- Manual backups: `scripts/db_backup.py --dir <tmp> --keep-days 0`, the dump moved to
  `~/backups/rbapp/riftbound_pre_<unit>_<ts>.dump`.
- The checkout has the tracked file `.atl/skill-registry.md` modified by tooling (left alone).
- Verification: health 200, SPA 200, anonymous API 401, headers, no `Traceback` in
  `journalctl -u rbapp.service --since '-2 min'`.

## Scope

In:
- `scripts/deploy.py` (S1-S3), Python standard library only.
- `RB_THREADS` and `RB_TIMEOUT` in `config.server_settings`, `gunicorn.conf.py` and `flask config check` (S4).
- Go-live templates and runbook (S5): `docs/systemd/rbapp.service.d/production.conf.example`, runbook section
  "Go-live switch to RB_ENV=production".
- Docs (S6): ops runbook, `state.md`, `AGENTS.md`, `docs/requirements/F12/README.md`; the `.env.example`
  lines in `docs/knowledge/env-additions-f12c.txt` (agents cannot edit `.env.example`).

Out (do not do):
- Release artifacts, checksum, atomic `dist` swap, `RB_VERSION` set by the deploy, `--rollback <tag>` (adapted
  R24/R25, option A).
- Running the script against the real service, database or journal; any change in `/etc` or systemd; editing
  or reading `.env`; commits, pushes, deploys.
- Moving long request work to jobs (finding below; a follow-up if the owner wants it).
- Migrations, routes, error codes, pins, frontend.

## Specs

### S1. Dry run (default)

S1.1 `venv/bin/python scripts/deploy.py [options]`. The checkout is the script's repository root
(`Path(__file__).resolve().parent.parent`); every command runs with that directory (or its `frontend/`) as
working directory. Nothing host-specific is hard-coded: service = `--service` or `RB_SERVICE`, default
`rbapp.service`; base URL = `--url` or `RB_URL` (`http://` or `https://`, trailing `/` removed; anything else:
`Error: --url must start with http:// or https://`, exit 2); backups folder = `--backup-dir` or
`RB_BACKUP_DIR`, default `~/backups/rbapp` (the `db_backup.py` default); `--sudo` prefixes `systemctl` and
`journalctl` with `sudo`; `--env-file PATH` (or `RB_ENV_FILE`) gives the Python commands the service
environment (S3.6).

S1.2 Every external command goes through one injectable runner `runner(argv, *, cwd, env) -> (returncode,
stdout, stderr)`; the real one is `subprocess.run(..., capture_output=True, text=True)` (no shell).

S1.3 Without `--apply` the script runs only `git fetch origin` and read-only git commands, prints the plan
and exits 0:

```
Deploy plan (dry run: nothing changes; add --apply to deploy)
Checkout:  <root>
Service:   rbapp.service
URL:       https://<host>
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

  - `URL:` is `(not set: --url or RB_URL)` when missing. The changed-path flags: `migrations/versions changed`
    = a path under `migrations/versions/`; `requirements.txt changed`; `frontend/ changed` = a path under
    `frontend/`, `package-lock.json` = `frontend/package-lock.json`.
  - Migration head = the revision of `migrations/versions/*.py` (read with `git grep` at `HEAD` and at
    `origin/main`) that no file names as `down_revision`; several are joined with `, `; none = `-`.
  - What the dry run can already see that would stop `--apply` is listed before the steps as
    `Would stop: <failure message of S2>` lines (dirty tree, branch, not fast-forward, root user).
  - Up to date: `Commits:   0` and the line `Already at origin/main (<short>): nothing to deploy.`
  - Step 3 alternatives: `backup: yes (migrations changed)`, `backup: yes (--backup)`; step 5 `pip install -r
    requirements.txt`; step 6 `flask db upgrade + flask db check`; step 7 `frontend: npm ci; npm run build;
    npm run check:dist` / `frontend: skipped (frontend/ unchanged)`; step 8 per S2.8; step 9
    `smoke checks: SKIPPED (--no-smoke)` with `--no-smoke`; step 2 `flask config check: SKIPPED
    (--skip-config-check)` with that flag.
  - A failing `git fetch origin` prints `FAILED: git fetch origin failed (exit <rc>).` and exits 1.

### S2. `--apply`

The output starts with the warnings of S3.4, then the facts of S1.3 under the title `Deploy (--apply)` (no
`Steps with --apply:` block). Steps in this order; each prints `==> <step>`; the first failure prints `FAILED: <message>` and the rollback
hint (S2.10) and exits 1. With no new commit and neither `--restart` nor `--backup`, `--apply` prints
`Already at origin/main (<short>): nothing to deploy.` and exits 0 without any other step.

S2.1 Preflight (after `git fetch origin`):
  - root (`os.geteuid() == 0`): `Do not run the deploy as root: run it as the user that owns the checkout (use --sudo for systemctl).`
  - branch other than `main`: `The checkout is on '<branch>', not main.`
  - modified or staged tracked files (`git status --porcelain --untracked-files=no`; untracked files never
    block) other than the exact `--allow-modified PATH` paths (repeatable): `Tracked files are modified:
    <p1>, <p2> (commit or stash them, or pass --allow-modified PATH for a file the deploy may leave alone).`
  - an allowed modified path that the incoming commits change: `--allow-modified <path>: the incoming
    commits change it, the pull would fail.`
  - not a fast-forward (`git merge-base --is-ancestor HEAD origin/main` fails): `origin/main is not a
    fast-forward of HEAD: the checkout has local commits.`
  - a job `queued` or `running` in `flask jobs list --limit 50`: `A job is queued or running (job <id>
    <kind> <status>): wait until it ends, then deploy.`; the command failing: `Could not list the jobs
    (flask jobs list exited <rc>).`
S2.2 `flask config check` (`python -m flask --app wsgi config check`) must exit 0; its output (names only) is
printed indented; else `flask config check found a FAIL (exit <rc>): fix the service environment, then
deploy again.` It runs again after the pull, before the restart, when a restart is due (the new code's
checks decide the restart).
S2.3 Backup only when `migrations/versions` changed or `--backup`: `scripts/db_backup.py --dir <tmp>
--keep-days 0` into a fresh temporary folder inside the backups folder, the single dump moved to
`<backups folder>/riftbound_pre_<target short sha>_<YYYYmmdd_HHMMSS>.dump`; it must exist and be non-empty:
`Backup failed (scripts/db_backup.py exited <rc>).` / `Backup file missing or empty: <path>.` (an empty file is
kept, never deleted). Prints `Backup: <path> (<n> bytes)`.
S2.4 `git pull --ff-only origin main`: `git pull --ff-only failed (exit <rc>).` Skipped when already at
`origin/main`.
S2.5 `python -m pip install -r requirements.txt` only when `requirements.txt` changed: `pip install failed
(exit <rc>).`
S2.6 `flask db upgrade` then `flask db check` only when `migrations/versions` changed: `flask db upgrade
failed (exit <rc>).` / `flask db check failed (exit <rc>): the models and the migrations disagree.`
S2.7 Frontend (working directory `frontend/`): `npm ci` only when `frontend/package-lock.json` changed;
`npm run build` and `npm run check:dist` only when `frontend/` changed: `<command> failed (exit <rc>).`
S2.8 Restart (`[sudo] systemctl restart <service>`) only when a backend path changed (`app/`, `migrations/`,
`requirements.txt`, `config.py`, `wsgi.py`, `run.py`, `gunicorn.conf.py`) or `--restart`; prints
`Restart: <service> (<reasons>)` with the reasons `backend changed`, `migrations changed`,
`requirements.txt changed`, `--restart`. Otherwise one of:
  - `Restart: not needed (frontend-only deploy: the new build is served on the next request).`
  - `Restart: not needed (docs-only deploy).` (every changed path under `docs/` or `openspec/`, or a `.md`)
  - `Restart: not needed (no backend, migration or requirements change).`
  A failing restart: `systemctl restart <service> failed (exit <rc>).`
S2.9 Smoke checks against the base URL (`curl -sS -o /dev/null -D - --max-time 15 -w '%{http_code}'`):
  `GET /riftbound/api/v1/health` 200 (after a restart polled up to 20 times, 3 s apart, while the service
  starts); `GET /riftbound/app/` 200 with the headers `X-Request-ID`, `X-Content-Type-Options`,
  `Referrer-Policy`; anonymous `GET /riftbound/api/v1/admin/overview` 401; `[sudo] journalctl -u <service>
  --since '<start>' --no-pager -o cat` without `Traceback` (`<start>` = the restart time, else the deploy
  start). Failures: `Smoke check failed: GET <path> answered <code>, expected <code>.`, `Smoke check failed:
  header <name> missing on /riftbound/app/.`, `Smoke check failed: Traceback in the journal of <service>
  since <start>.`, `Smoke check failed: could not read the journal of <service> (journalctl exited <rc>; try
  --sudo).` (also when the output says the journal files could not be opened). A missing `--url` with
  `--apply` and without `--no-smoke`: `Error: --url or RB_URL is required for the smoke checks (or pass
  --no-smoke).`, exit 2, nothing run.
S2.10 Summary on success:

```
Summary
  Previous commit: <full sha>
  New commit:      <full sha>
  Backup:          <path> | none
  Restart:         done | not needed
  Smoke checks:    passed | SKIPPED (--no-smoke)
Rollback (printed only, never run by this script):
  Only with the owner's go-ahead, BEFORE the reset: <python> -m flask --app wsgi db downgrade <previous head>   (only when migrations changed)
  git -C <root> reset --hard <previous full sha>
  <python> -m pip install -r requirements.txt            (only when requirements.txt changed)
  cd <root>/frontend && npm ci && npm run build && npm run check:dist   (only when frontend/ changed)
  [sudo ]systemctl restart <service>
  The database is never downgraded automatically: `flask db downgrade` or restoring <backup> only with the owner's go-ahead.
```

  A failure before the pull prints `Nothing was changed on the checkout.` instead of the rollback; a failure
  after it prints the `Rollback (printed only, never run by this script):` block. The downgrade line comes
  first because the revision files leave the checkout with the reset.
  `restart` is listed only when the deploy needed one; `<backup>` is `a backup` when none was taken.

### S3. Safety

S3.1 Never commits, pushes, resets, stashes or cleans (no `git commit|push|reset|stash|clean|checkout` in
any argv; a test asserts it over every run).
S3.2 Never reads, writes or prints `.env`; never prints `DATABASE_URL` or a value of the `--env-file`; child
output (printed only on failure, last 30 lines) is redacted: `scheme://user:password@` → `scheme://user:***@`
and every env-file value of 8+ characters → `[redacted]`.
S3.3 Never deletes a backup (the temporary folder is removed only when empty).
S3.4 `--skip-config-check` prints `WARNING: --skip-config-check: flask config check is NOT run; a FAIL in
the environment would stop the app at the restart.`; `--no-smoke` prints `WARNING: --no-smoke: the smoke
checks are NOT run; check the service by hand (ops-runbook "Deploy after a merge", step 7).` Both are printed
in the dry run too.
S3.5 Exit codes: 0 done (or dry run), 1 a step failed, 2 bad usage.
S3.6 `--env-file PATH`: `KEY=VALUE` lines (blank lines and `#` comments skipped, matching quotes removed),
added to the environment of the Python commands only (`flask ...`, `db_backup.py`, `pip`), with
`FLASK_SKIP_DOTENV=1`, so they see what the service sees after the go-live. A missing or unreadable file:
`Error: cannot read --env-file.` exit 2.

### S4. Gunicorn threads and timeout

S4.1 `config.server_settings(environ)` also returns `threads` and `timeout`:
  - `RB_THREADS`: blank = `None` (today's F12-a behaviour: sync worker, one thread); an integer 1-32; else
    `ConfigError('RB_THREADS must be an integer from 1 to 32')`.
  - `RB_TIMEOUT`: blank = 60; an integer 30-600; else `ConfigError('RB_TIMEOUT must be an integer from 30 to 600')`.
S4.2 `gunicorn.conf.py`: `timeout = RB_TIMEOUT or 60`; when `threads > 1`: `worker_class = 'gthread'` and
`threads = N`; otherwise `worker_class = 'sync'`, `threads = 1` (Gunicorn's defaults, unchanged behaviour).
It reads only `RB_BIND`, `RB_WORKERS`, `RB_THREADS`, `RB_TIMEOUT`.
S4.3 `flask config check` prints `OK   RB_THREADS` / `OK   RB_TIMEOUT` or the `FAIL` message above (name only).
S4.4 The live unit maps to `RB_BIND=0.0.0.0:5000 RB_WORKERS=1 RB_THREADS=4` (+ `RB_TIMEOUT=300` to reproduce it
exactly); documented in the runbook.

#### Finding: request-time work over 60 s (grep of `app/api`, `app/routes`, `app/services`, 2026-11-30)

- The Riot sync and the Cardmarket load are **not** in a request any more: `POST /admin/riot/sync` and
  `POST /admin/cardmarket/load` only enqueue jobs (`app/api/admin/riot.py`, `app/api/admin/cardmarket.py`);
  `requests` is used only by `riot_scraper.py`, `cardmarket_loader.py` (jobs) and `change_review.py`.
- **Network inside a request**: approving a Riot `image_url` change downloads the image synchronously when the
  file is missing (`change_review.apply_change` → `_download_image`, `requests` timeout 30 s per call):
  `POST /admin/riot/changes/<id>/approve` (one image) and `POST /admin/riot/changes/bulk` with
  `action: approve` (up to 500 ids, one download per `image_url` change, sequential). Only the bulk call can
  exceed 60 s, and only with many image changes and a slow Riot CDN.
- **CPU/DB inside a request**: `POST /admin/cardmarket/auto-match/preview`, `.../apply` and
  `GET /admin/cardmarket/review` run `daily_prices.classify_unmapped` (the `auto_match` dry run that reads
  every `rbcm_price` row, `state.md` "Known issues") synchronously. Its duration on the live data was not
  measured by this unit (no access to the real database by design); it grows with the price history.
- Bounded and local: collection import preview (2 MB, 10 000 rows), image and avatar uploads (size and pixel
  limits).
- Gunicorn semantics: `timeout` cuts a long request only with **sync** workers. With `gthread`
  (`RB_THREADS > 1`, the live unit) the main thread keeps notifying the arbiter, so `timeout` only detects a
  hung worker process and does not limit a request's length.
- Conclusion: `timeout` stays 60 in the file. The live mapping keeps `RB_TIMEOUT=300` (exact reproduction of
  today's unit; harmless with `gthread`) until the owner measures the auto-match/review endpoints in the
  access log (`journalctl -u <service> | grep 'path=/riftbound/api/v1/admin/cardmarket/review' ` → the
  `duration_ms=` field, F12-a). A sync-worker setup (no `RB_THREADS`) with 60 s could cut a large bulk
  approve; follow-up candidate: move the image downloads of a bulk approve to a job.

### S5. Go-live switch (docs and templates only)

S5.1 `docs/systemd/rbapp.service.d/production.conf.example`: a drop-in with placeholders only:
`[Service]`, `WorkingDirectory=<deployed checkout>`, `EnvironmentFile=<service environment file>`,
`ExecStart=` (reset) and `ExecStart=<deployed checkout>/venv/bin/gunicorn -c gunicorn.conf.py`.
S5.2 Runbook section "Go-live switch to RB_ENV=production": ordered owner steps (environment file from the
names `flask config check` lists, values copied by the owner from the current `.env`; `RB_ENV=production`;
`systemd-run ... flask config check` against the file with 0 FAIL; `--print-config`; install the drop-in with
the old one moved aside; `daemon-reload`; restart; verify; rollback = old drop-in back). Nothing applied by an
agent.

### S6. Docs

Ops runbook "Deploy script (F12-c)" (usage, dry-run sample, flags, skips, how it replaces the manual
procedure), `state.md` row "F12-c deploy script" (implemented, not deployed; used from the next deploy),
`AGENTS.md` (structure: `scripts/`; configuration: `RB_THREADS`, `RB_TIMEOUT`), the F12 README dated line,
`docs/knowledge/env-additions-f12c.txt`.

## API / data contract

none (no route, no migration, no error code).

## UI

none.

## Acceptance criteria

- [ ] AC1 Dry run prints the plan, runs only `git fetch` + read-only git, exits 0 (S1) — `tests/test_deploy_script.py::TestDryRun`
- [ ] AC2 `--apply` order, conditional steps, restart rules and messages (S2) — `TestApply*`, `TestPreflight`, `TestSmoke`
- [ ] AC3 Safety: no git write, no secret printed, warnings, env file (S3) — `TestSafety`
- [ ] AC4 `RB_THREADS` / `RB_TIMEOUT` (S4) — `tests/test_hardening_gunicorn.py`, `tests/test_hardening_config_check.py`
- [ ] AC5 Template and runbook (S5, S6) — `TestGoLiveTemplate`
- [ ] AC6 Full backend lane green; bandit clean at `-ll`
- [ ] AC7 `state.md`, `AGENTS.md`, runbook, F12 README updated

## Delivery

- Conventional Commits, one commit for the unit. Push and PR only when the owner says so.
  PR title: `feat(ops): deploy script and go-live environment preparation (F12 unit c)`.

## After merge

- First use: `venv/bin/python scripts/deploy.py --url <URL> --sudo --allow-modified .atl/skill-registry.md`
  (dry run), read the plan, then the same with `--apply`. The deploy of F12-c itself changes only
  `scripts/`, `config.py`, `gunicorn.conf.py`, `app/cli/` and docs: `config.py` is backend, so the script
  restarts.
- Go-live switch: owner, runbook "Go-live switch to RB_ENV=production".

## Open questions

none (Q1 answered by the owner 2026-11-30: strict clean tree plus repeatable `--allow-modified PATH`, listed
in the dry-run plan; an allowed path the incoming commits change still blocks; untracked files never block).
