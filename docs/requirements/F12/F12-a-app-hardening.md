# F12-a: Application hardening for production

| Field | Value |
|---|---|
| Phase / unit | F12 / a |
| Branch | `feat/f12a-app-hardening` (from up-to-date `main`, `cd52eb7`) |
| Depends on | F11 (Jinja retired), F9-a..e/h-j, RESET (all merged) |
| Size forecast | ~700 authored lines (tests and docs included) |
| Risk | `Risk: item 5 + item 2` (runtime and server configuration of the live app; log redaction and response headers) |
| TDD | ON (strict). Runner: `venv/bin/pytest` (backend). No frontend change |
| Save as | `docs/requirements/F12/F12-a-app-hardening.md` |

Scope note (owner, 2026-11-30): OAuth (F9-f/F9-g) is out of the go-live and no push/VAPID code exists, so
every VAPID, push and `OAUTH_*` item of F12-R10/R11/R28 is out of this unit. Only the checks for features
that exist today are written.

## Objective

The app that already runs (dev server promoted to production, D-F12-6 option A) gets the application side
of the production hardening: a Gunicorn configuration file in the repo, one redacted log line per event with
a request id, the security headers that belong to the app, stricter start-up checks of the secrets it uses,
and a `flask config check` command that tells the owner, **before** a restart, whether the stricter checks
would stop the app. Nothing on the host is changed by this unit: the owner switches the live unit with the
runbook steps.

## Read first

- `AGENTS.md` (Configuration, CSRF/Sessions, SPA hosting, Running)
- `docs/requirements/F12/README.md` (F12-R7, R8, R11, R12, R22; D-F12-3, D-F12-12, D-F12-17)
- `config.py`, `app/__init__.py`, `app/errors.py`, `wsgi.py`, `run.py`, `docs/riftbound.service`
- `docs/knowledge/ops-runbook.md` ("Deploy after a merge", "Service operations")

## Scope

In:
- R7: `gunicorn.conf.py` (bind and workers from the environment, timeouts, `max_requests` with jitter,
  `preload_app` off, Gunicorn access log off, error log to stderr), used by `docs/riftbound.service`.
- R8: request id, one access line per request on stdout, every other app log line on stderr in the same
  format, redaction.
- R22: the security headers the app sets (Nginx stops setting them in F12-f).
- R11: `check_settings` findings (OK / WARN / FAIL) behind `validate_settings`, limited to what exists today.
- `flask config check` (owner safety: run before every restart).
- R12: the `.env.example` lines for the new variables (`RB_BIND`, `RB_WORKERS`), given to the owner in
  `docs/knowledge/env-additions-f12a.txt` (agents cannot edit `.env.example`).
- Docs: `AGENTS.md`, `docs/api.md`, `docs/knowledge/ops-runbook.md`, `docs/knowledge/state.md`.

Out (do not do):
- VAPID, push, `OAUTH_*` checks (no code exists); `SPA_CSP=enforce` (F12-b); Nginx template (F12-f);
  `docs/production.md` (F12-f); deploy script, backups, alerts (F12-c/d/e).
- Any change on the host (systemd, Nginx, env file): the owner applies the runbook steps.
- Rate-limit storage change (D-F12-3: `memory://` + Nginx zones stays).
- Migrations, frontend, new routes, new error codes, new pins.

## Specs

### Gunicorn (F12-R7, D-F12-17)

S1. `gunicorn.conf.py` at the repo root sets: `wsgi_app = 'wsgi:application'`, `bind`, `workers`,
`timeout = 60`, `graceful_timeout = 30`, `max_requests = 1000`, `max_requests_jitter = 100`,
`preload_app = False`, `accesslog = None`, `errorlog = '-'`, `loglevel = 'info'`,
`proc_name = 'riftbound'`. It holds no secret and reads only `RB_BIND` and `RB_WORKERS`.
  - `preload_app = False` (decision): `create_app` builds the SQLAlchemy engine and the in-memory rate
    limiter at import; with preload they would be created once in the master and shared by forked workers
    (connections must not cross a fork), and a `HUP` reload would not load new code. The memory saved with
    3-5 workers is small.
  - Gunicorn's own access log is off: the app writes the access line itself (S4), with the request id and
    the redaction Gunicorn's format cannot do; Nginx keeps its own access log.

S2. `bind` = `RB_BIND` stripped, else `127.0.0.1:8000`. Accepted: `HOST:PORT` (port 1-65535; host a name,
IPv4 or `[IPv6]`) or `unix:/absolute/path`. Anything else raises `ConfigError('RB_BIND must be HOST:PORT
or unix:/absolute/path')` (the value is never in the message).
  - The live dev host has Nginx on another machine: it needs `RB_BIND=0.0.0.0:5000` (today's bind; corrected 2026-11-30: the live drop-in binds port 5000, not 8000) in the
    service environment file before the switch (runbook).

S3. `workers` = `RB_WORKERS` (integer 1-64; else `ConfigError('RB_WORKERS must be an integer from 1 to
64')`), else `min(2 x CPU + 1, max(1, (MemTotal / 2) // 150 MiB))`: CPUs usable by the process
(`sched_getaffinity`, else `os.cpu_count()`, else 1); half of the RAM is the app's budget (the rest is
PostgreSQL, the jobs and the OS), 150 MiB per worker; RAM unknown = no cap.
  - Example: 2 CPUs, 8 GiB → 5; 2 CPUs, 512 MiB → 1; 4 CPUs, 1 GiB → 3; `RB_WORKERS=3` → 3.

### Logging (F12-R8, D-F12-12)

S4. Request id: an incoming `X-Request-ID` matching `^[A-Za-z0-9._:-]{1,64}$` is kept; otherwise a new
`uuid4().hex` (32 hex characters). Every response carries `X-Request-ID: <id>` (API, SPA, media,
redirects, error pages, 401/403 of the API key gate, 500).

S5. One access line per request, logger `riftbound.access`, on the process **stdout** (`sys.__stdout__`:
journald under systemd; a `flask` command's own output captured by Click never gets log lines), written
when the body has been sent (or at once for a file served through the server's file wrapper):
`<UTC time> <LEVEL> request_id=<id> method=<METHOD> path=<path> status=<code> duration_ms=<int>`, e.g.
`2026-11-30T10:15:02.123Z INFO request_id=4f1c… method=GET path=/riftbound/api/v1/cards status=200 duration_ms=12`.
  - Level: `INFO` below 400, `WARNING` 400-499, `ERROR` 500 and above.
  - `path` is `SCRIPT_NAME + PATH_INFO`, **never** the query string, control characters escaped,
    at most 256 characters (longer ends with `...`); a deck share slug is masked:
    `/riftbound/app/d/<slug>` → `/riftbound/app/d/:slug`, `/riftbound/api/v1/public/decks/<slug>` →
    `/riftbound/api/v1/public/decks/:slug`.
  - No client IP, user agent, referer, header or body value is logged (IPs stay in the Nginx log only).
  - An exception that escapes the app logs `status=500` and is re-raised.

S6. Every other record of the `app` and `config` loggers goes to the process **stderr** (`sys.__stderr__`)
in the same format:
`<UTC time> <LEVEL> request_id=<id or -> <logger name>: <message>`; Flask's default handler is removed (no
double line). One line per event: a newline inside the message or the traceback is written as `\n`.
Log levels are unchanged (no new INFO output from the services).

S7. Redaction (defence in depth, every line of S5/S6): an e-mail address becomes `[email]`, an API key
`rb_live_<hex>` becomes `rb_live_[redacted]`.

S8. Never in any log output: cookies (session, remember), CSRF tokens, `Authorization` values (API keys),
TOTP and recovery codes, passwords, e-mail addresses, query strings. A test sends requests carrying all of
them (header, cookie, query string, JSON body) and asserts none reaches stdout, stderr or any log record.

### Security headers (F12-R22)

S9. Every response (unless the view already set the header): `X-Content-Type-Options: nosniff`,
`Referrer-Policy: strict-origin-when-cross-origin`,
`Permissions-Policy: camera=(), microphone=(), geolocation=()`.

S10. Every HTML response (`text/html`: the SPA shell, the inline error page, redirects) also gets
`X-Frame-Options: SAMEORIGIN` and `Content-Security-Policy: frame-ancestors 'self'`, unless it already has
an enforcing `Content-Security-Policy` (F12-b will put `frame-ancestors` in its own policy). The
`Content-Security-Policy-Report-Only` header of `index.html` (`SPA_CSP`) is unchanged. JSON, images and
other assets get no CSP.
  - Set once: the app sets them; F12-f removes `X-Frame-Options` / `X-Content-Type-Options` from the Nginx
    template, and the owner removes them from the live proxy (runbook). Until then a browser sees the value
    twice, which is harmless (same value).

### Settings checks (F12-R11)

S11. `config.check_settings(cfg, env)` returns findings `(level, name, message)`, level `OK`, `WARN` or
`FAIL`; a message names the variable and never contains its value. `validate_settings(cfg, env)` (unchanged
signature, skipped when `TESTING`) raises `ConfigError` listing the FAIL messages in the same text as
before: `Invalid configuration for RB_ENV=<env>: <msg>; <msg>. Set them in the process environment (see
.env.example).` WARN findings are not logged at start-up (no new log noise from every `flask` command);
the existing warnings (kill switches, development without a TOTP key) stay as they are.

S12. Findings (unchanged FAILs first, in this order):

| Name | FAIL | WARN | Environments |
|---|---|---|---|
| `SECRET_KEY` | missing, a placeholder, shorter than 32 | — | all but development |
| `DATABASE_URL` | missing | — | all |
| `FLASK_DEBUG` | debug on (`DEBUG must be off in production (unset FLASK_DEBUG)`) | — | production |
| `TOTP_ENCRYPTION_KEY` | invalid (any env); missing (production) | missing (development) | all |
| `ALTCHA_HMAC_KEY` (**new**) | set but a placeholder or shorter than 32 (`ALTCHA_HMAC_KEY is too short (minimum 32 characters)` / `... is a known default or placeholder`) | — | production; unset is OK (derived from `SECRET_KEY`) |
| `SESSION_COOKIE_SECURE`, `REMEMBER_COOKIE_SECURE` (new) | — | `... is off in production: cookies travel over plain HTTP` | production |
| `WTF_CSRF_ENABLED`, `RATELIMIT_ENABLED`, `CAPTCHA_PROVIDER` (new as findings) | — | `... is switched off: a kill switch for rollback, not a normal setting` | all but testing |
| `PROXY_FIX_X_FOR`, `PROXY_FIX_X_PROTO`, `PROXY_FIX_X_HOST` (new) | — | `... is not 1: one proxy hop is expected (F12-R6)` | production |
| `SPA_CSP` (new) | — | `SPA_CSP is off in production` | production |

  - The kill switches stay a WARN (they are the documented rollback: a FAIL would stop the app exactly
    when the owner needs the switch). No `ALLOW_*` override is added.
  - `ALTCHA_HMAC_KEY` is the only new FAIL: F12-R11 demands a refusal for a weak secret of a deployed
    feature. `flask config check` (S13) shows it before a restart.

S13. `flask config check` reads the environment exactly as the app does (the `.env` rule of
`create_app`), builds no database connection and starts no server, and prints one line per finding:
`OK   <NAME>`, `WARN <message>`, `FAIL <message>`, then `Result: <n> FAIL, <m> WARN (RB_ENV=<env>)`.
Exit 0 without FAIL, 1 with any FAIL. Beyond S12 it reports:
  - `RB_ENV`: WARN `RB_ENV is not set: production assumed` when unset; FAIL `RB_ENV is not valid;
    allowed values: development, testing, production`.
  - A setting that cannot be parsed (e.g. `SPA_CSP`, a relative `AVATAR_DIR`, a non-integer
    `LOGIN_MAX_FAILURES`): FAIL with the `ConfigError` text, and the other checks are not run.
  - `RB_BIND`, `RB_WORKERS` (S2, S3): OK or FAIL.
  - It works even when the app cannot start: when the process is `flask config check`, `create_app`
    returns a minimal app holding only the `config` command group (no extension, no database).
  - No value is ever printed (test: every secret value given to the command is absent from its output).

S14. `ConfigError` messages at start-up keep naming the variable only.

### `.env.example` (F12-R12)

S15. The two new variables get these lines (owner appends `docs/knowledge/env-additions-f12a.txt`):

```
# Gunicorn (gunicorn.conf.py, F12-a)
# Bind; empty = 127.0.0.1:8000.
# 0.0.0.0:8000 only if Nginx is on another
# host (firewall the port).
RB_BIND=
# Workers; empty = 2 x CPU + 1,
# capped by RAM (150 MB each).
RB_WORKERS=
```

## API / data contract

No endpoint, migration or model change. New response headers on every response: `X-Request-ID`,
`X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`; on HTML: `X-Frame-Options`,
`Content-Security-Policy: frame-ancestors 'self'` (documented in `docs/api.md` → "Response headers").

## UI

none

## Acceptance criteria

- [ ] AC1 `tests/test_hardening_gunicorn.py`: settings, bind/workers rules, Gunicorn accepts every name (S1-S3)
- [ ] AC2 `tests/test_hardening_logging.py`: request id, access line, stderr format, one line, redaction (S4-S8)
- [ ] AC3 `tests/test_hardening_headers.py`: headers on JSON, SPA, error page, redirect, media (S9-S10)
- [ ] AC4 `tests/test_hardening_settings.py`: findings table, `validate_settings` text unchanged (S11, S12, S14)
- [ ] AC5 `tests/test_hardening_config_check.py`: output, exit codes, no values, broken env through a real
  `flask config check` process (S13)
- [ ] AC6 Full backend lane green (`venv/bin/pytest`), bandit `-r app/ -ll` clean
- [ ] AC7 `docs/riftbound.service` uses `gunicorn -c gunicorn.conf.py`; runbook has the switch steps and
  "run `flask config check` before every restart"
- [ ] AC8 `docs/knowledge/state.md`, `AGENTS.md`, `docs/api.md` updated

## Delivery

- Conventional Commits; one commit for the requirement and one for the unit.
- Push and PR only when the owner says so. PR title: `feat(ops): application hardening for production (F12 unit a)`.
- Never merge. The owner merges.

## After merge (owner)

- Deploy: `git pull`, run `flask config check` with the service environment (runbook), no FAIL, restart.
  No migration, no frontend build, no new pin.
- Switching the live unit to `gunicorn -c gunicorn.conf.py` is a separate owner step (runbook →
  "Gunicorn configuration file (F12-a)"): add `RB_BIND=0.0.0.0:5000` (and `RB_WORKERS=1` to keep today's
  count) first.
- Live checks: `curl -sI <URL>/riftbound/app/` shows `X-Request-ID`, `Referrer-Policy`,
  `Permissions-Policy`, `Content-Security-Policy: frame-ancestors 'self'`; `journalctl -u <service>` shows
  `request_id=... method=GET path=... status=200` lines without query strings.

## Open questions

none

## Log

- 2026-11-30: written with the implementation (agent). README conflicts resolved: R7 says "access log off"
  and the owner's brief says "access log to stdout in the project format": Gunicorn's access log is off and
  the app writes the access line to stdout (S1, S5). R8 says the path without query string: the query
  string is never logged (stricter than "only for sensitive paths").
- 2026-11-30: the log handlers write to the process streams (`sys.__stdout__` / `sys.__stderr__`), not
  to `sys.stdout` / `sys.stderr`: the first full run showed 12 CLI tests (`test_jobs_cli`,
  `test_daily_prices_job`, `test_reset_cli`) asserting an empty command stderr, which the log lines of a
  failed job had entered through Click's runner. Under systemd both are the same stream; tests read the
  logs with `capfd`. No existing test changed.
