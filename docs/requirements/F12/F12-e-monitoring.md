# F12-e: Monitoring and alerting (alert script, host checks, job heartbeats, OnFailure units)

| Field | Value |
|---|---|
| Phase / unit | F12 / e |
| Branch | `feat/f12e-monitoring` (stacked on `feat/f12d-backups`, PR #185; rebased by the owner) |
| Depends on | F12-a (deployed, #181), F12-c (#184: `scripts/deploy.py` runner and `redact`), F12-d (#185: `scripts/backup.py`, the backup units) |
| Size forecast | ~1200 authored lines (scripts ~450, tests ~550, docs) |
| Risk | `Risk: item 6` (alert delivery, the TLS check, `systemctl` and the external uptime / heartbeat services are only reachable live; the tests use a fake sender, runner, opener and clock) |
| TDD | ON (strict). Runner: `venv/bin/pytest` (backend). No frontend change |
| Save as | `docs/requirements/F12/F12-e-monitoring.md` |

Scope note (owner, 2026-11-30/12-01): D-F12-6 option A, the dev server **is** promoted to production: one host,
Nginx (TLS) on **another** host, the app is `rbapp.service` (Gunicorn on port 5000). OAuth is out (F9-f/g
deferred); no push/VAPID code exists. The owner has **not** chosen the monitoring tool or the alert channel yet
(D-F12-5 default: a free external uptime + heartbeat service, alerts to a private Discord webhook), so every
piece is **optional and silent-safe**: with the variables empty nothing is sent, nothing fails, and the app
behaves exactly as before.

## Objective

When something breaks on the server the owner hears about it: a systemd unit that fails posts an alert to a
private webhook, an hourly host check warns about a full disk, a stale backup, a missing Cardmarket load, a stuck
job, an expiring certificate, a stopped service or a health endpoint that does not answer, and each successful
scheduled job pings its own heartbeat URL so an external service notices when a job stops running. Repeated alerts
are de-duplicated, secrets never reach the alert, the log or the output, and nothing changes on the server until
the owner sets the variables and installs the units.

## Read first

- `AGENTS.md` (Configuration, Security, Running, Background jobs)
- `docs/requirements/F12/README.md` (F12-R18, R19, R20; D-F12-5, D-F12-6, D-F12-16)
- `docs/requirements/F12/F12-c-deploy-script.md`, `docs/requirements/F12/F12-d-backups.md` (runner pattern,
  redaction, exit codes, systemd template conventions)
- `scripts/deploy.py` (`SubprocessRunner`, `redact`), `scripts/backup.py` (`backups_dir`, heartbeat)
- `app/services/jobs.py` (`run_pending`, `_run`), `app/cli/jobs.py` (`flask jobs list` table), `app/jobs/*.py`
- `config.py` (`check_environment`), `app/cli/config.py`
- `docs/systemd/*`, `tests/test_jobs_systemd.py`
- `docs/knowledge/ops-runbook.md` ("Scheduled jobs", "Backups (F12-d)")

## Live facts (owner, 2026-12-01)

- Single host; Nginx with TLS on another host (changed only by the owner); `rbapp.service` = Gunicorn on port 5000.
- Timers: `riftbound-jobs` (every minute, `flask jobs run-pending` under `flock -n`), `riftbound-daily` (06:30
  Europe/Madrid, `daily_prices`), `riftbound-daily-retry` (08:00, `--unless-succeeded-today`),
  `riftbound-riot-sync-am|pm`, `riftbound-sessions-purge`, `riftbound-backup` (03:30, `db_backup.py`).
- Job kinds: `daily_prices`, `riot_sync`, `value_snapshot`, `products_refresh`, `price_alerts`,
  `sessions_purge`, `heartbeat`.

## Scope

In:
- `scripts/alert.py` (S1) and `scripts/check_host.py` (S2): Python standard library only (plus the repo's
  `scripts/deploy.py` for the runner and `redact`, `scripts/backup.py` for the backups folder rule).
- Job heartbeats in `app/services/jobs.py` (S3) and an info section of `flask config check` (S3.4).
- systemd templates (S4): `riftbound-alert@.service`, `riftbound-check-host.service|timer`, `OnFailure=` on the
  job and backup service templates.
- Docs (S5): runbook "Monitoring and alerts (F12-e)", `state.md`, `AGENTS.md`, F12 README dated line,
  `docs/knowledge/env-additions-f12e.txt`.

Out (do not do):
- Choosing or creating the uptime / heartbeat service, the Discord server or webhook (owner, D-F12-5).
- Running anything against the real service, database, systemd, webhook, certificate or network; installing units;
  reading or editing `.env` / `.env.example`; commits, pushes, deploys.
- A heartbeat for the job runner itself or for `restore_check.py` (the runner is watched through the jobs it runs
  and `OnFailure=`; the drill is manual).
- Migrations, routes, error codes, pins, frontend.

## Specs

### S1. `scripts/alert.py`

S1.1 Usage: `venv/bin/python scripts/alert.py send --title TITLE --message MESSAGE [--severity warn|fail]`
(default `fail`). Settings come from the process environment only: `ALERT_WEBHOOK_URL`, `ALERT_WEBHOOK_FORMAT`
(`discord` default, or `generic`), `ALERT_DEDUP_MINUTES` (default 60, 0 = no de-duplication, 0..10080),
`RB_STATE_DIR` (default `~/.local/state/rbapp`). The same logic is the function
`deliver(title, message, severity='fail', *, key=None, environ, sender, now, host, err) -> Delivery(status, error)`
(`status` one of `sent`, `duplicate`, `off`, `failed`) that `check_host.py` calls (no subprocess). The HTTP POST
goes through one injectable sender `sender(url, body: bytes, timeout) -> status` (default: `urllib`, `http://` /
`https://` only, `Content-Type: application/json`, `User-Agent: rift-manager-alert`, timeout 10 s).

S1.2 Text: the title and the message are redacted, then cut: message at most 1500 characters
(`text[:1497] + '...'`), title at most 200, title whitespace collapsed to single spaces. Redaction: URL passwords
(`scheme://user:***@`, `deploy.redact`), the webhook URL itself, `rb_live_<...>` → `rb_live_[redacted]`,
`Bearer <token>` (any case) → `Bearer [redacted]`, e-mail addresses → `[email]`.

S1.3 Body: `discord` → `{"content": "**[FAIL] <title>**\n<message>\n<host> - <YYYY-mm-dd HH:MM:SS> UTC",
"allowed_mentions": {"parse": []}}` (`[WARN]` for warn; no `@everyone` ping is ever possible); `generic` →
`{"title": <title>, "message": <message>, "severity": "warn"|"fail", "host": <host>}`. `host` = the short host name
(`socket.gethostname()` up to the first dot).

S1.4 Without `ALERT_WEBHOOK_URL`: one line on stderr (the journal),
`ALERT [FAIL] <title>: <message on one line> (ALERT_WEBHOOK_URL is not set: not sent)`, nothing else, exit 0
(`off`); no state is read or written.

S1.5 De-duplication: key = sha256 of `key` (when given) or of `<severity>\n<title>\n<message>` after S1.2. The
state is `<RB_STATE_DIR>/alerts.json` (`{"<sha256>": <epoch seconds>}`, folder mode 700, file mode 600, written to
`alerts.json.tmp` then `os.replace`; entries older than 7 days dropped). An alert whose key was **sent** less than
`ALERT_DEDUP_MINUTES` ago is not sent: stdout `Alert skipped: the same alert was sent less than <n> min ago.`,
exit 0 (`duplicate`). Only a successful delivery is recorded. A missing, unreadable or broken state file counts as
empty; a state that cannot be saved prints `WARN: could not save the alert state (<error class>): the next identical
alert is not suppressed.` on stderr and keeps the result.

S1.6 Results: delivered (2xx) → stdout `Alert sent.`, exit 0 (`sent`); any error or a non-2xx answer → stderr
`FAILED: alert delivery failed (<error class>).`, exit 1 (`failed`); `ALERT_WEBHOOK_URL` not `http(s)://` → stderr
`FAILED: alert not sent: ALERT_WEBHOOK_URL must start with https:// or http://.`, exit 1 (nothing posted). An
invalid `ALERT_WEBHOOK_FORMAT` → stderr `WARN: ALERT_WEBHOOK_FORMAT must be discord or generic: discord used.`; an
invalid `ALERT_DEDUP_MINUTES` → stderr `WARN: ALERT_DEDUP_MINUTES must be a whole number from 0 to 10080: 60 used.`;
the alert still goes out. The webhook URL is never printed or logged. Bad options: argparse, exit 2.

### S2. `scripts/check_host.py`

S2.1 Usage: `venv/bin/python scripts/check_host.py [--backup-dir DIR] [--data-dir DIR]... [--url URL]
[--cert-host HOST[:PORT]] [--service NAME] [--alert]`. One line per check `OK|WARN|FAIL <name>: <detail>` (level
padded to 4), then `Result: <n> FAIL, <m> WARN`. Exit 0 no FAIL, 1 at least one FAIL, 2 bad usage (`Error: <message>`,
nothing checked), 3 an alert could not be delivered (`--alert`) or the script itself crashed
(`FAILED: check_host crashed (<error class>).`). Every external command goes through one injectable runner
(`deploy.SubprocessRunner`); the clock, the certificate reader, the health fetch and the alert sender are injectable.
Never prints a secret (no URL, no environment value, no job message).

S2.2 Disk (`disk <path>`): for the checkout folder, the backups folder and each `--data-dir`, one line per
filesystem (`os.stat(...).st_dev`, the first path wins): `shutil.disk_usage`, percent = used / (used + free),
floored: `OK   disk <path>: 42% used, 18.3 GB free`; `WARN` at >= 80 %, `FAIL` at >= 90 %; a missing folder:
`WARN disk <path>: folder not found`.

S2.3 Backup (`backup`): folder = `--backup-dir`, else `RB_BACKUP_DIR`, else `~/backups/rbapp`. The newest (by
modification time) regular file named `riftbound_daily_<YYYYmmddTHHMMSSZ>.dump[.age]` or
`riftbound_nightly_<YYYYmmdd_HHMM>.dump[.age]`: `OK   backup: newest <name>, <h> h old`;
`FAIL backup: folder not found (<dir>)`; `FAIL backup: no riftbound_daily_* or riftbound_nightly_* dump in <dir>`;
`FAIL backup: newest <name> is empty`; `FAIL backup: newest <name> is <h> h old (limit 26 h)` (older than 26 h);
`WARN backup: newest <name> is not encrypted but BACKUP_ENCRYPTION_RECIPIENT is set`.

S2.4 Jobs: `<python> -m flask --app wsgi jobs list --limit 50` (checkout as working directory). The table
`ID  KIND  STATUS  REQUESTED (UTC)  FINISHED (UTC)  MESSAGE` (fields separated by two spaces) or `No jobs.`
(`daily_prices`): `OK   daily_prices: last success <YYYY-mm-dd HH:MM:SS> UTC (<h> h ago)`;
`FAIL daily_prices: last success <...> UTC (<h> h ago, limit 26 h)`;
`FAIL daily_prices: no successful run in the last 50 jobs`;
`WARN daily_prices: could not read the jobs (flask jobs list exited <rc>)`;
`WARN daily_prices: could not parse flask jobs list` (never a crash; the output is never printed). Stuck jobs, only
when the table was read: one `WARN job <id>: <kind> <queued|running> since <requested> UTC (<h> h)` per job queued
or running for 2 h or more since it was requested, else `OK   jobs: none queued or running for 2 h or more`.

S2.5 Certificate (`tls <host>`, `tls <host>:<port>` when the port is not 443), only with `--cert-host`: TLS
connection (`ssl.create_default_context`, 5 s), the `notAfter` of the verified certificate:
`OK   tls <host>: expires <YYYY-mm-dd> (<d> days)`, `WARN` under 14 days, `FAIL` under 3 days;
`FAIL tls <host>: could not check the certificate (<error class>)` (an expired or invalid certificate fails the
verification). A bad value: `Error: --cert-host must be HOST or HOST:PORT.`

S2.6 Service (`service <name>`): `--service`, else `RB_SERVICE`, else `rbapp.service` (letters, digits, `@._:-`
only, else `Error: --service is not a valid unit name.`): `systemctl is-active <name>`:
`OK   service <name>: active`; `FAIL service <name>: <state> (systemctl is-active exited <rc>)`;
`WARN service <name>: systemctl is not available` (exit 127 / not found).

S2.7 Health (`health`), only with `--url` (`http://` / `https://`, trailing `/` removed, else
`Error: --url must start with http:// or https://`): `GET <url>/riftbound/api/v1/health`, 5 s:
`OK   health: GET /riftbound/api/v1/health answered 200`; `FAIL health: GET /riftbound/api/v1/health answered <code>`;
`FAIL health: no answer (<error class>)`. The URL is never printed.

S2.8 `--alert`: after the checks, each WARN/FAIL line is sent once through `alert.deliver` (title
`check_host: <LEVEL> <name>`, message = the line, severity `warn`/`fail`, de-duplication key
`check_host <LEVEL> <name>` so a changing number does not defeat S1.5) and reported as
`Alert <name>: sent` / `Alert <name>: skipped (sent less than <n> min ago)` /
`Alert <name>: not sent (ALERT_WEBHOOK_URL is not set)` / `Alert <name>: FAILED (<error class>)`, before the
`Result:` line. Nothing is sent when every line is OK. A crash of one check is that check's
`FAIL <name>: check crashed (<error class>)`; the other checks still run.

### S3. Job heartbeats (F12-R19) and `flask config check`

S3.1 After a job of a **registered** kind is recorded `success` by `run_pending` (after the commit), when
`HEARTBEAT_URL_<KIND>` (kind upper-cased: `HEARTBEAT_URL_DAILY_PRICES`, `HEARTBEAT_URL_RIOT_SYNC`,
`HEARTBEAT_URL_VALUE_SNAPSHOT`, `HEARTBEAT_URL_PRODUCTS_REFRESH`, `HEARTBEAT_URL_PRICE_ALERTS`,
`HEARTBEAT_URL_SESSIONS_PURGE`, `HEARTBEAT_URL_HEARTBEAT`) is set and not blank, one GET with a 5 s timeout
(`urllib`, through the module's opener so tests use a fake). No ping for an `error` job or an unset variable.

S3.2 Only `http://` / `https://` (any case): anything else is not opened and logs
`heartbeat ignored kind=<kind> reason=not_http`. A failure (exception, non-2xx) is swallowed and logged as one
WARNING line `heartbeat failed kind=<kind> error=<error class>`. The URL is never logged. The heartbeat can never
change the job's status, result or message, never raises, and the runner goes on with the next job.

S3.3 Read at call time from the process environment (the runner's `EnvironmentFile=`; in development the `.env`
the app loads).

S3.4 `flask config check` lists the monitoring variables as information, never FAIL, names only:
`OK   ALERT_WEBHOOK_URL (not set: alerts only in the journal)` / `OK   ALERT_WEBHOOK_URL (set)` /
`WARN ALERT_WEBHOOK_URL must start with https:// or http://`; `OK   ALERT_WEBHOOK_FORMAT` /
`WARN ALERT_WEBHOOK_FORMAT must be discord or generic`; `OK   ALERT_DEDUP_MINUTES` /
`WARN ALERT_DEDUP_MINUTES must be a whole number from 0 to 10080`;
`OK   HEARTBEAT_URL_<KIND> (none set)` / `OK   HEARTBEAT_URL_<KIND> (set: DAILY_PRICES, RIOT_SYNC)` plus
`WARN HEARTBEAT_URL_<KIND> must start with https:// or http://` for each set one that is not.

### S4. systemd templates

Same placeholders as `docs/riftbound.service` (`User`, `Group`, `WorkingDirectory`, `EnvironmentFile`),
`Type=oneshot`; nothing is installed by the unit.
- `riftbound-alert@.service`: `StateDirectory=rbapp`, `Environment="RB_STATE_DIR=/var/lib/rbapp"`,
  `ExecStart=<checkout>/venv/bin/python <checkout>/scripts/alert.py send --severity fail --title "%i failed"
  --message "The systemd unit %i failed. Check: journalctl -u %i -n 50 --no-pager"`; no `OnFailure=` (no loop).
- `riftbound-check-host.service`: the same state folder, `ExecStart=<checkout>/venv/bin/python
  <checkout>/scripts/check_host.py --alert --data-dir <checkout> --url <APP_URL> --cert-host <PUBLIC_HOST>`,
  `SuccessExitStatus=1` (a FAIL result is already alerted by the script) and `OnFailure=` for exit 2/3;
  `riftbound-check-host.timer`: `OnCalendar=*-*-* *:10:00` (hourly), `Persistent=false`.
- `OnFailure=riftbound-alert@%n.service` in `[Unit]` of every job and backup service template
  (`riftbound-jobs`, `-daily`, `-daily-retry`, `-riot-sync-am|pm`, `-sessions-purge`, `-backup`, `-backup-daily`,
  `-backup-weekly`, `-backup-prune`, `-check-host`). The installed units change only when the owner reinstalls them.

### S5. Docs

Runbook "Monitoring and alerts (F12-e)": what each piece does, the variables, a Discord webhook (placeholders only),
the external uptime check of `/riftbound/api/v1/health` every 5 minutes (F12-R18, owner side), the heartbeat
checks, a test alert (`alert.py send --title test --message test`), installing the units, rollback. `state.md` row
"F12-e monitoring" (implemented, not deployed; deploy = pull + restart because `app/services/jobs.py` and
`config.py` changed; nothing alerts until the owner sets the variables and installs the units), `AGENTS.md`, F12
README dated line, `docs/knowledge/env-additions-f12e.txt` (commented lines, empty values).

## API / data contract

none (no route, no migration, no error code, no new pin).

## UI

none.

## Acceptance criteria

- [ ] AC1 alert.py (S1) — `tests/test_alert_script.py`
- [ ] AC2 check_host.py (S2) — `tests/test_check_host.py`
- [ ] AC3 job heartbeats and the config check section (S3) — `tests/test_jobs_heartbeat.py`,
  `tests/test_hardening_config_check.py::TestMonitoring`
- [ ] AC4 templates (S4) — `tests/test_jobs_systemd.py` (F12-e tests)
- [ ] AC5 docs (S5) — `tests/test_check_host.py::TestDocs`
- [ ] AC6 Full backend lane green; bandit clean at `-ll` over `app/ scripts/ gunicorn.conf.py`

## Delivery

- Conventional Commits, one commit for the unit. Push and PR only when the owner says so.
  PR title: `feat(ops): monitoring and alerting: alert script, host checks, job heartbeats (F12 unit e)`.

## After merge

- Deploy = pull + restart (`app/services/jobs.py` and `config.py` changed; `scripts/deploy.py` restarts by itself).
  Nothing alerts until the owner sets the variables and installs the units.
- Owner: the Discord webhook, `ALERT_WEBHOOK_URL` in the units' environment file, a test alert, the external uptime
  check and the heartbeat checks, then the units (runbook).

## Open questions

none (decisions taken in this unit, owner may revisit: the default severity of `send` is `fail`; the de-duplication
key of the host checks is the check name and level, so a changing number is not a new alert; check_host exits 3,
not 1, when an alert could not be delivered; the check-host unit treats exit 1 as success because the script already
alerted; the host name in the alert is the short host name).
