# F12-d: Backups with images, retention, optional encryption and off-site copy, restore check

| Field | Value |
|---|---|
| Phase / unit | F12 / d |
| Branch | `feat/f12d-backups` (stacked on `feat/f12c-deploy-script`, PR #184; rebased by the owner) |
| Depends on | F12-a (deployed, #181), F12-c (#184: `scripts/deploy.py`, its runner and `redact`) |
| Size forecast | ~1300 authored lines (scripts ~650, tests ~500, docs) |
| Risk | `Risk: item 1 + item 6` (data safety of the only copies of the database and the images; `age`, `rsync`/`rclone`, `pg_restore` and the heartbeat are only reachable live, the tests use a fake runner) |
| TDD | ON (strict). Runner: `venv/bin/pytest` (backend). No frontend change |
| Save as | `docs/requirements/F12/F12-d-backups.md` |

Scope note (owner, 2026-11-30/12-01): D-F12-6 option A, the dev server **is** promoted to production: no new
host, nothing exported or imported. OAuth is out (F9-f/g deferred); no push/VAPID code exists. PostgreSQL is a
**shared remote server** (other apps' databases live there; the role may not be allowed to create databases).
The off-site target and the encryption key are the owner's: both are optional switches until the owner gives
them. F12-R16/R17 are adapted: Python scripts (`scripts/backup.py`, `scripts/restore_check.py`) instead of
`backup.sh` / `restore-check.sh`; the restore check does not drop the scratch database and does not compare
counts with production (it checks that the main tables are there and not empty); `OnFailure=` and the alert unit
are F12-e.

## Objective

The owner gets one backup command for everything the server holds that git does not: the database, the card
and product images and the avatars, optionally encrypted with `age` and optionally copied to a second place the
owner controls, kept by a 7 daily / 4 weekly / 6 monthly retention, recorded in a manifest with checksums, and a
restore drill that proves a dump can actually be restored. Nothing changes on the server until the owner
installs the new timers; the live nightly `db_backup.py` keeps running untouched.

## Read first

- `AGENTS.md` (Configuration, Security, Running)
- `docs/requirements/F12/README.md` (F12-R16, R17, R19; D-F12-4, D-F12-6, D-F12-16)
- `docs/requirements/F12/F12-c-deploy-script.md` (runner pattern, redaction, exit codes)
- `scripts/db_backup.py` (LIVE, called by `riftbound-backup.timer`), `scripts/deploy.py`
- `docs/systemd/riftbound-backup.service|timer`, `docs/riftbound.service`
- `docs/knowledge/ops-runbook.md` ("Nightly backup", "Card images", "Image manager", "Avatars", "Two-factor key")
- `config.py` (`DEFAULT_AVATAR_DIR`, `DEFAULT_CARD_IMAGES_DIR`, `DEFAULT_PRODUCT_IMAGES_DIR`,
  `_images_dir_setting`)

## Live facts (owner, 2026-12-01)

- `scripts/db_backup.py` runs nightly at 03:30 Europe/Madrid (`riftbound-backup.timer`): `pg_dump -Fc -n riftbound`
  into `~/backups/rbapp/riftbound_nightly_<YYYYmmdd_HHMM>.dump`, keeps 14 days, never touches the manual
  `riftbound_pre_*.dump`. It must keep working unchanged (same name, options, output).
- The nightly backup does **not** copy `AVATAR_DIR`, `CARD_IMAGES_DIR` (~1 GB, legacy PNG + new WebP) or
  `PRODUCT_IMAGES_DIR`.
- `TOTP_ENCRYPTION_KEY` and the other secrets live in the checkout's `.env` (`RB_ENV=development` until the
  go-live switch); never printed, never read by an agent.
- `pg_dump` / `pg_restore` / `psql` live in `/home/linuxbrew/.linuxbrew/opt/libpq/bin/` (`PG_DUMP`, `PG_RESTORE`,
  `PSQL` point at them; the scripts default to the names on `PATH`, `db_backup.py` keeps its own default).

## Scope

In:
- `scripts/backup.py` (S1, S3), `scripts/restore_check.py` (S2): Python standard library only (plus the repo's
  stdlib-only `config.py` for the image folder rules and `scripts/deploy.py` for the runner and `redact`).
- systemd templates (S4): `riftbound-backup-daily.service|timer`, `riftbound-backup-weekly.service|timer`,
  `riftbound-backup-prune.service|timer`.
- Docs (S4, S5): runbook "Backups (F12-d)", `state.md`, `AGENTS.md`, F12 README dated line,
  `docs/knowledge/env-additions-f12d.txt`.

Out (do not do):
- Changing, renaming or replacing `scripts/db_backup.py` or the live `riftbound-backup.*` templates.
- Running anything against the real database, the backups folder, `age`, `rsync`, `rclone` or the network;
  installing timers; reading or editing `.env` / `.env.example`; commits, pushes, deploys.
- `OnFailure=`, the alert unit, `check-host.sh`, backup-age alerts (F12-e).
- Dropping the scratch database after the drill; comparing counts with production; `flask db check` against the
  restored copy (owner can run it by hand, runbook).
- Pruning the off-site copy (append-only from our side) or the `riftbound_env_*` secrets copies.
- Migrations, routes, error codes, pins, frontend.

## Specs

### S1. `scripts/backup.py`

S1.1 Usage: `venv/bin/python scripts/backup.py [run] [--dir DIR] [--files] [--weekly] [--env-file PATH]
[--heartbeat-url URL]` and `venv/bin/python scripts/backup.py prune [--dir DIR] [--dry-run]`. `run` is the
default subcommand (no argument, or a first argument that starts with `-`). Backups folder = `--dir`, else
`RB_BACKUP_DIR`, else `~/backups/rbapp` (created with mode 700). Every external command goes through one
injectable runner (`scripts/deploy.py::SubprocessRunner`, no shell); child output is printed only on failure
(last 30 lines) through `deploy.redact` plus the remote and heartbeat values. Exit codes: 0 done, 1 a step
failed, 2 bad usage (`Error: <message>`, nothing run). Timestamps are UTC, `<ts>` = `YYYYmmddTHHMMSSZ`
(`20261201T023000Z`).

S1.2 Settings come from the process environment only (the unit's `EnvironmentFile=`): `BACKUP_ENCRYPTION_RECIPIENT`,
`BACKUP_REMOTE`, `BACKUP_REMOTE_TOOL` (`rsync` default or `rclone`; anything else: `Error: BACKUP_REMOTE_TOOL must
be rsync or rclone.`), `BACKUP_HEARTBEAT_URL`, `RB_BACKUP_DIR`, `AVATAR_DIR`, `CARD_IMAGES_DIR`,
`PRODUCT_IMAGES_DIR`, `AGE` (the `age` executable, default `age`). The script never reads `.env` itself; the
database dump is `db_backup.py`'s, which keeps reading `DATABASE_URL` as it does today.

S1.3 `run` (a) database: `<python> scripts/db_backup.py --dir <fresh temp folder inside the backups folder>
--keep-days 0` (the existing script: the `DATABASE_URL` handling is not duplicated and the URL is never printed);
the single dump is renamed to `<dir>/riftbound_daily_<ts>.dump` (mode 600) and the temp folder removed when
empty. Failures: `FAILED: Database dump failed (scripts/db_backup.py exited <rc>).`,
`FAILED: Database dump missing or empty.` (nothing else runs; exit 1).

S1.4 `run` (b) files, only with `--files` or `--weekly`: one `tar.gz` of the three folders, each stored under a
fixed top name (`AVATAR_DIR` → `avatars/`, `CARD_IMAGES_DIR` → `card-images/`, `PRODUCT_IMAGES_DIR` →
`product-images/`); the folders are read with the app's rules (`config._images_dir_setting`, defaults
`config.DEFAULT_*`). A relative path: `WARN: <VAR> is not an absolute path: skipped.`; a missing folder:
`WARN: <VAR> folder not found (<path>): skipped.`; none left: `WARN: no image folder found: no files archive.`
Written as `<dir>/.riftbound_files_<ts>.tar.gz.tmp`, then `os.replace` to `riftbound_files_<ts>.tar.gz` (mode
600). An error while writing removes the temp file and gives `FAILED: Files archive failed (<error class>): the
database dump is kept.` at the end (exit 1); the database part is never failed by the files.

S1.5 `run` (c) encryption: with `BACKUP_ENCRYPTION_RECIPIENT` set, `age --version` is run first; non-zero:
`FAILED: BACKUP_ENCRYPTION_RECIPIENT is set but age is not available (age --version exited <rc>): nothing was
backed up.` (exit 1, nothing written: never plain files silently). Each artefact: `age -r <recipient> -o
<file>.age <file>`; the plain file is removed only when `<file>.age` exists and is non-empty (mode 600); otherwise
the `.age` output is removed, the plain file kept and `FAILED: Encryption of <name> failed (age exited <rc>): the
plain file is kept.` (exit 1). Without the variable: the line `WARN: backups are NOT encrypted
(BACKUP_ENCRYPTION_RECIPIENT is not set).` once per run, artefacts stay plain.

S1.6 `run` (d) off-site, only with `BACKUP_REMOTE`: never with plain artefacts
(`FAILED: BACKUP_REMOTE is set but BACKUP_ENCRYPTION_RECIPIENT is not: plain backups are never copied off the
host.`; `FAILED: Off-site copy skipped: an artefact is not encrypted.`); `rsync -a --partial <new files>
<remote>` or, per file, `rclone copyto <file> <remote>/<name>`; never `--delete`, never an older file. A failure:
`FAILED: Off-site copy failed (<tool> exited <rc>).` Success: `Off-site: copied <n> file(s) with <tool>.` The
remote is never printed. Every failure of S1.4-S1.6 is followed by `The local backup is kept in <dir>: <names>.`

S1.7 `run` (e) heartbeat: `--heartbeat-url`, else `BACKUP_HEARTBEAT_URL`; only `http://` / `https://`
(`Error: --heartbeat-url must start with http:// or https://.`); one GET (stdlib `urllib`, 10 s timeout) only
when the whole run succeeded: `Heartbeat: sent.`; a failed ping: `WARN: heartbeat ping failed (<error
class>).` (exit stays 0: the missing ping is the alert). The URL is never printed.

S1.8 `run` (f) manifest: one line per run with at least one artefact, appended to `<dir>/backup.log` (mode 600):
`<YYYY-mm-ddTHH:MM:SSZ> run encrypted=<yes|no> offsite=<yes|no> <name> bytes=<n> sha256=<hex>[; <name> bytes=<n>
sha256=<hex>]...` (`encrypted=yes` when every artefact is `.age`; `offsite=yes` only after a successful copy).
Each artefact is also printed `Artefact: <name> (<n> bytes, sha256 <hex>)`. No secret, no secret file path.

S1.9 `prune`: only `riftbound_daily_<ts>.dump[.age]` and `riftbound_files_<ts>.tar.gz[.age]` are candidates
(regular files; the `<ts>` of the name decides); never `riftbound_nightly_*` (db_backup.py's 14 days),
`riftbound_pre_*`, `riftbound_env_*`, `backup.log`, temp names or anything else. Kept dumps = the newest of each of
the 7 most recent UTC days, + the newest of each of the 4 most recent Monday-Sunday weeks (the Sunday run for a
complete week), + the oldest of each of the 6 most recent months (the run of the 1st); kept files archives = 4
weeks + 3 months by the same rules. A `.dump` and a `.dump.age` of the same `<ts>` go together. Prints
`Prune <dir>` (`Prune <dir> (dry run: nothing is deleted)`), `Daily dumps: <n> found, <k> kept, <d> to delete`,
`Files archives: ...`, then `Deleted: <name>` / `Would delete: <name>` per file; without `--dry-run` it appends
`<time> prune deleted=<d>` to `backup.log`. A delete error: `FAILED: could not delete <name> (<error class>).`
exit 1.

### S2. `scripts/restore_check.py`

S2.1 Usage: `venv/bin/python scripts/restore_check.py --database NAME [--dump FILE] [--files FILE] [--dir DIR]
[--identity FILE] [--create]`. Exit 0 passed, 1 a check failed, 2 bad usage. Every `age`, `pg_restore`, `psql`,
`tar` call goes through the injectable runner; `PG_RESTORE` / `PSQL` / `AGE` name the executables (default
`pg_restore`, `psql`, `age`).

S2.2 Refusals (exit 2, nothing run): a name without `restore_check` (any case):
`Error: refusing --database <NAME>: the name must contain 'restore_check'.`; anything but letters, digits and
`_`: `Error: refusing --database <NAME>: use letters, digits and underscores only.`; the database of
`DATABASE_URL` (when set, any case): `Error: refusing --database <NAME>: it is the database of DATABASE_URL.`;
`RB_RESTORE_DATABASE_URL` missing: `Error: RB_RESTORE_DATABASE_URL is not set (the connection for the restore
check; never the live DATABASE_URL).`; equal to `DATABASE_URL`: `Error: RB_RESTORE_DATABASE_URL must not be the
live DATABASE_URL.`; not `postgresql://` / `postgres://` (`+driver` allowed): `Error: RB_RESTORE_DATABASE_URL
must be a postgresql:// URL.`

S2.3 Dump: `--dump`, else the newest `riftbound_daily_<ts>.dump[.age]` of the backups folder (S1.1 rules):
`Error: --dump: file not found.`, `Error: no riftbound_daily_* dump in <dir>.`. A `.age` file needs `--identity`
or `RB_BACKUP_IDENTITY` (`Error: <name> is encrypted: --identity or RB_BACKUP_IDENTITY is required.`; missing file:
`Error: the identity file does not exist.`; the path is never printed) and is decrypted with `age -d -i <identity>
-o <scratch>/<name without .age> <file>` into a fresh scratch folder next to the dump, removed at the end.

S2.4 Database: the connection is `RB_RESTORE_DATABASE_URL` with its database replaced by `NAME`; host, port and
user go into `-h -p -U`, the password only into `PGPASSWORD` of the child (never argv, never printed), `sslmode`
into `PGSSLMODE`. Without `--create` it first runs `psql ... -d NAME -c 'SELECT 1'`: failure `FAILED: cannot
connect to database <NAME> (psql exited <rc>): create it first or pass --create.`; with `--create`: `psql ... -d
<database of RB_RESTORE_DATABASE_URL, or postgres> -c 'CREATE DATABASE "<NAME>"'`: failure `FAILED: could not
create database <NAME> (psql exited <rc>): the role may not be allowed to create databases; ask the database
administrator, then run without --create.`. Then `pg_restore --clean --if-exists --no-owner -h .. -p .. -U .. -d
NAME <dump>`: failure `FAILED: pg_restore exited <rc>.`

S2.5 Tables: for `rbusers`, `rbcards`, `rbset`, `rbcm_price`, `rbcm_product_card_map`: `psql -X -A -t -v
ON_ERROR_STOP=1 ... -c 'SELECT count(*) FROM riftbound.<table>'` → `OK   <table> <n> rows`,
`FAIL <table>: empty`, `FAIL <table>: missing or unreadable (psql exited <rc>)`.

S2.6 Files: `--files`, else the newest `riftbound_files_<ts>.tar.gz[.age]` (none and not given: `WARN: no
riftbound_files_* archive in <dir>: files not checked.`; `--files` missing: `Error: --files: file not found.`);
decrypted like S2.3, listed with `tar -tzf`; for each folder of S1.4 that holds at least one file on this host:
`OK   <top> <n> files` or `FAIL <top>: no file in the archive`; else `SKIP <top>: no files on this host`. A failing
`tar`: `FAIL files archive: tar exited <rc>`.

S2.7 Output ends with `Result: passed` or `Result: FAILED (<n> problem(s))`, and the note `Note: <NAME> now holds
a copy of the production data (personal data included): drop it when the drill is done.` once a restore ran.

### S3. Secrets copy (optional)

`backup.py run --env-file PATH` adds `riftbound_env_<ts>.age` = `age -r <recipient> -o
<dir>/.riftbound_env_<ts>.age.tmp PATH` renamed when non-empty (no plain copy is ever written; the content is never
printed; the path is never logged). Without `BACKUP_ENCRYPTION_RECIPIENT`: `Error: --env-file needs
BACKUP_ENCRYPTION_RECIPIENT: the secrets file is never stored in plain text.` exit 2; unreadable: `Error: cannot
read --env-file.` exit 2. It is copied off-site with the others; `prune` never deletes it. The runbook explains that
losing `TOTP_ENCRYPTION_KEY` breaks every user's 2FA and that this is the only supported way to back it up off the
server (owner decides).

### S4. systemd templates and runbook

Under `docs/systemd/`, same placeholders as `docs/riftbound.service` (`User`, `Group`, `WorkingDirectory`,
`EnvironmentFile`), `Type=oneshot`, a comment that `OnFailure=` comes with F12-e:
`riftbound-backup-daily.service` (`<checkout>/venv/bin/python <checkout>/scripts/backup.py run`) + `.timer`
(`*-*-* 03:30:00 Europe/Madrid`, `Persistent=true`); `riftbound-backup-weekly.service` (`... run --weekly`) +
`.timer` (`Sun *-*-* 04:00:00 Europe/Madrid`); `riftbound-backup-prune.service` (`... prune`) + `.timer`
(`*-*-* 04:30:00 Europe/Madrid`). The live `riftbound-backup.*` templates are unchanged. Runbook section
"Backups (F12-d)": what each script does, the variables, `age-keygen` and where the identity lives (not on the
server), the restore drill, the switch from the nightly timer to the new ones (owner steps), rollback.

### S5. Docs

`state.md` row "F12-d backups" (implemented, not deployed; deploy = pull only: nothing is active until the owner
installs the timers), `AGENTS.md` (structure: the two scripts; configuration: the new variables), F12 README
dated line, `docs/knowledge/env-additions-f12d.txt` (commented lines, empty values).

## API / data contract

none (no route, no migration, no error code).

## UI

none.

## Acceptance criteria

- [ ] AC1 `run`: dump through `db_backup.py`, files, encryption, off-site, heartbeat, manifest (S1.1-S1.8, S3) —
  `tests/test_backup_script.py::TestRun*`, `TestEncryption`, `TestOffsite`, `TestHeartbeat`, `TestEnvFile`
- [ ] AC2 `prune` retention and never-touch list (S1.9) — `tests/test_backup_script.py::TestPrune*`
- [ ] AC3 Restore drill refusals, restore, table and files checks (S2) — `tests/test_restore_check.py`
- [ ] AC4 Templates and runbook (S4) — `tests/test_jobs_systemd.py` (F12-d tests)
- [ ] AC5 Docs (S5) — `tests/test_backup_script.py::TestDocs`
- [ ] AC6 Full backend lane green; bandit clean at `-ll` over `app/ scripts/ gunicorn.conf.py`

## Delivery

- Conventional Commits, one commit for the unit. Push and PR only when the owner says so.
  PR title: `feat(ops): backups with images, encryption, off-site copy and restore check (F12 unit d)`.

## After merge

- Deploy = pull only (scripts and docs; no restart needed: `scripts/` is not backend for `deploy.py`).
- Owner: `age-keygen` on a trusted machine (identity off the server), the off-site target, the environment
  lines, a manual `backup.py run --files`, the restore drill once, then switch the timers (runbook).

## Open questions

none (decisions taken in this unit, owner may revisit: `age` missing with a recipient set stops before the dump;
a heartbeat failure only warns; the daily retention keeps the newest dump per day, so the 03:30 dump of a Sunday
is replaced by the 04:00 weekly one; the scratch database is not dropped by the script).
