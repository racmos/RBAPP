"""Deploy origin/main into the deployed checkout (F12-c). Dry run unless --apply.

    venv/bin/python scripts/deploy.py --url <URL> [--sudo] [--allow-modified PATH]...   # the plan
    venv/bin/python scripts/deploy.py --url <URL> [--sudo] [...] --apply                # deploy

The checkout is this script's repository. Without --apply the script runs `git fetch origin` and
read-only git commands only, prints what would change and exits 0. With --apply it runs, in order,
stopping at the first failure: preflight (clean tree, on main, fast-forward, no queued or running
job, not root), `flask config check`, a backup when migrations changed (or --backup), `git pull
--ff-only`, `pip install` when requirements.txt changed, `flask db upgrade` + `flask db check` when
migrations changed, the frontend build when frontend/ changed (`npm ci` only when the lock file
changed), a restart only when the backend changed (or --restart), and the smoke checks; then it
prints a summary and the rollback commands. It never runs a rollback, never downgrades the
database, never commits, pushes, resets or stashes, never reads `.env` and never prints a secret.

Standard library only. Every external command goes through one runner (`SubprocessRunner`), so the
tests drive it with a fake. Docs: docs/knowledge/ops-runbook.md -> "Deploy script (F12-c)".
Exit codes: 0 done (or dry run), 1 a step failed, 2 bad usage.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, NamedTuple, Optional

REMOTE, BRANCH = 'origin', 'main'
TARGET = f'{REMOTE}/{BRANCH}'
DEFAULT_SERVICE = 'rbapp.service'
SMOKE_ATTEMPTS, SMOKE_PAUSE = 20, 3          # health polling after a restart: 20 x 3 s
OUTPUT_TAIL = 30                             # lines of a failing command shown (redacted)

MIGRATIONS = 'migrations/versions/'
REQUIREMENTS = 'requirements.txt'
FRONTEND = 'frontend/'
LOCKFILE = 'frontend/package-lock.json'
# Paths the running server loads: a change needs a restart.
BACKEND_PREFIXES = ('app/', 'migrations/')
BACKEND_FILES = ('requirements.txt', 'config.py', 'wsgi.py', 'run.py', 'gunicorn.conf.py')
REQUIRED_HEADERS = ('X-Request-ID', 'X-Content-Type-Options', 'Referrer-Policy')
FORBIDDEN_GIT = frozenset({'commit', 'push', 'reset', 'stash', 'clean', 'checkout', 'restore',
                           'rebase', 'merge', 'tag'})

MSG_ROOT = ('Do not run the deploy as root: run it as the user that owns the checkout '
            '(use --sudo for systemctl).')
WARN_SKIP_CONFIG = ('WARNING: --skip-config-check: flask config check is NOT run; a FAIL in the '
                    'environment would stop the app at the restart.')
WARN_NO_SMOKE = ('WARNING: --no-smoke: the smoke checks are NOT run; check the service by hand '
                 '(ops-runbook "Deploy after a merge", step 7).')
NOTHING_CHANGED = 'Nothing was changed on the checkout.'
ROLLBACK_TITLE = 'Rollback (printed only, never run by this script):'


class Result(NamedTuple):
    returncode: int
    stdout: str
    stderr: str


class SubprocessRunner:
    """The real runner: no shell, output captured as text."""

    def __call__(self, argv, *, cwd=None, env=None) -> Result:
        try:
            done = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True,
                                  check=False)
        except FileNotFoundError:
            return Result(127, '', f'{argv[0]}: command not found')
        return Result(done.returncode, done.stdout, done.stderr)


class StepFailed(Exception):
    """A deploy step failed; the message is printed after `FAILED: `."""


class UsageError(Exception):
    """Bad options; printed as `Error: <message>`, exit 2."""


# --- pure helpers --------------------------------------------------------------------------------

_URL_CREDENTIALS = re.compile(r'([A-Za-z][A-Za-z0-9+.-]*://[^:/@\s]+:)[^@\s]+@')
_REVISION_LINE = re.compile(r'^(down_revision|revision)\b[^=]*=(.*)$')
_QUOTED = re.compile(r"'([^']+)'|\"([^\"]+)\"")


def read_env_file(path: str) -> dict[str, str]:
    """`KEY=VALUE` lines of a systemd-style environment file: blank lines and `#` comments
    skipped, one pair of matching quotes removed. Raises OSError when it cannot be read."""
    values = {}
    for raw in Path(path).read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def redact(text: str, secrets: tuple[str, ...] = ()) -> str:
    """Hide URL passwords and every known secret value (8+ characters)."""
    for value in sorted(secrets, key=len, reverse=True):
        if len(value) >= 8:
            text = text.replace(value, '[redacted]')
    return _URL_CREDENTIALS.sub(r'\1***@', text)


def migration_heads(grep_output: str) -> list[str]:
    """Revisions no file names as `down_revision`, from `revision = ...` lines."""
    revisions, parents = [], set()
    for line in grep_output.splitlines():
        match = _REVISION_LINE.match(line.strip())
        if not match:
            continue
        names = [a or b for a, b in _QUOTED.findall(match.group(2))]
        if match.group(1) == 'revision':
            revisions.extend(names)
        else:
            parents.update(names)
    return sorted(r for r in dict.fromkeys(revisions) if r not in parents)


def modified_paths(porcelain: str) -> list[str]:
    """Paths of `git status --porcelain` lines (the new path of a rename)."""
    paths = []
    for line in porcelain.splitlines():
        if len(line) < 4:
            continue
        path = line[3:]
        if ' -> ' in path:
            path = path.split(' -> ', 1)[1]
        paths.append(path.strip('"'))
    return paths


def active_job(jobs_output: str) -> Optional[tuple[str, str, str]]:
    """(id, kind, status) of the first queued or running job of `flask jobs list`."""
    for line in jobs_output.splitlines()[1:]:
        fields = line.split('  ')
        if len(fields) >= 3 and fields[2].strip() in ('queued', 'running'):
            return fields[0].strip(), fields[1].strip(), fields[2].strip()
    return None


def parse_curl(stdout: str) -> tuple[str, dict[str, str]]:
    """(status code, headers lower-cased) of `curl -D - -w '%{http_code}'`."""
    lines = stdout.replace('\r', '').split('\n')
    code = lines[-1].strip() or '000'
    headers = {}
    for line in lines[:-1]:
        name, sep, value = line.partition(':')
        if sep and ' ' not in name.strip():
            headers[name.strip().lower()] = value.strip()
    return (code if code.isdigit() else '000'), headers


def is_docs(path: str) -> bool:
    return path.startswith(('docs/', 'openspec/')) or path.endswith('.md')


def is_backend(path: str) -> bool:
    return path.startswith(BACKEND_PREFIXES) or path in BACKEND_FILES


# --- the deploy ----------------------------------------------------------------------------------

class Deploy:
    def __init__(self, opts, *, runner, root: Path, environ, out, now, sleep, geteuid, python,
                 env_values: dict[str, str]):
        self.opts, self.run_cmd, self.root = opts, runner, root
        self.environ, self.out, self.now, self.sleep = environ, out, now, sleep
        self.geteuid, self.python = geteuid, python
        self.env_values = env_values
        self.secrets = tuple(env_values.values())
        self.sudo = ['sudo'] if opts.sudo else []
        self.pulled = False
        self.backup_path: Optional[Path] = None
        self.restarted = False
        self.since = ''

    # output and commands
    def say(self, line: str = '') -> None:
        print(redact(line, self.secrets), file=self.out)

    def git(self, *args: str) -> Result:
        if args[0] in FORBIDDEN_GIT:                   # the script never rewrites history
            raise RuntimeError(f'git {args[0]} is never run by the deploy script')
        return self.run_cmd(['git', *args], cwd=self.root, env=None)

    def py_env(self) -> dict[str, str]:
        env = dict(self.environ)
        if self.opts.env_file:
            env.update(self.env_values)
            env['FLASK_SKIP_DOTENV'] = '1'
        return env

    def python_cmd(self, *args: str) -> Result:
        return self.run_cmd([self.python, *args], cwd=self.root, env=self.py_env())

    def flask(self, *args: str) -> Result:
        return self.python_cmd('-m', 'flask', '--app', 'wsgi', *args)

    def tail(self, result: Result) -> None:
        text = redact((result.stdout or '') + (result.stderr or ''), self.secrets)
        for line in text.splitlines()[-OUTPUT_TAIL:]:
            self.say(f'  | {line}')

    def must(self, result: Result, message: str) -> Result:
        if result.returncode != 0:
            self.tail(result)
            raise StepFailed(message.format(rc=result.returncode))
        return result

    # facts
    def gather(self) -> None:
        fetch = self.git('fetch', REMOTE)
        if fetch.returncode != 0:
            self.tail(fetch)
            raise StepFailed(f'git fetch {REMOTE} failed (exit {fetch.returncode}).')
        self.current = self.git('rev-parse', 'HEAD').stdout.strip()
        self.target = self.git('rev-parse', TARGET).stdout.strip()
        self.branch = self.git('rev-parse', '--abbrev-ref', 'HEAD').stdout.strip()
        self.commits = [line for line in self.git(
            'log', '--oneline', '--no-decorate', f'HEAD..{TARGET}').stdout.splitlines() if line]
        self.paths = [line for line in self.git(
            'diff', '--name-only', 'HEAD', TARGET).stdout.splitlines() if line]
        self.fast_forward = self.git('merge-base', '--is-ancestor', 'HEAD', TARGET).returncode == 0
        self.dirty = modified_paths(self.git('status', '--porcelain',
                                             '--untracked-files=no').stdout)
        pattern = r'^(down_revision|revision)\b'
        self.heads = tuple(migration_heads(self.git(
            'grep', '-h', '-E', pattern, rev, '--', 'migrations/versions').stdout)
            for rev in ('HEAD', TARGET))

        paths = self.paths
        self.ch_migrations = any(p.startswith(MIGRATIONS) for p in paths)
        self.ch_requirements = REQUIREMENTS in paths
        self.ch_frontend = any(p.startswith(FRONTEND) for p in paths)
        self.ch_lockfile = LOCKFILE in paths
        self.ch_backend = any(is_backend(p) for p in paths)
        self.up_to_date = self.current == self.target
        self.want_backup = self.ch_migrations or self.opts.backup
        reasons = []
        if any(is_backend(p) and not p.startswith(MIGRATIONS) and p != REQUIREMENTS
               for p in paths):
            reasons.append('backend changed')
        if self.ch_migrations:
            reasons.append('migrations changed')
        if self.ch_requirements:
            reasons.append('requirements.txt changed')
        if self.opts.restart:
            reasons.append('--restart')
        self.restart_reasons = reasons

    def blockers(self) -> list[str]:
        """What stops the preflight before any job or config check (git and user only)."""
        problems = []
        if self.geteuid() == 0:
            problems.append(MSG_ROOT)
        if self.branch != BRANCH:
            problems.append(f"The checkout is on '{self.branch}', not {BRANCH}.")
        allowed = set(self.opts.allow_modified)
        dirty = [p for p in self.dirty if p not in allowed]
        if dirty:
            problems.append(f"Tracked files are modified: {', '.join(dirty)} (commit or stash "
                            'them, or pass --allow-modified PATH for a file the deploy may leave '
                            'alone).')
        for path in self.opts.allow_modified:
            if path in self.dirty and path in self.paths:
                problems.append(f'--allow-modified {path}: the incoming commits change it, the '
                                'pull would fail.')
        if not self.fast_forward:
            problems.append(f'{TARGET} is not a fast-forward of HEAD: the checkout has local '
                            'commits.')
        return problems

    def no_restart_line(self) -> str:
        if self.ch_frontend:
            return ('Restart: not needed (frontend-only deploy: the new build is served on the '
                    'next request).')
        if self.paths and all(is_docs(p) for p in self.paths):
            return 'Restart: not needed (docs-only deploy).'
        return 'Restart: not needed (no backend, migration or requirements change).'

    # the plan
    def print_facts(self, title: str) -> None:
        say = self.say
        say(title)
        say(f'Checkout:  {self.root}')
        say(f'Service:   {self.opts.service}')
        say(f'URL:       {self.opts.url or "(not set: --url or RB_URL)"}')
        say(f'Current:   {self.current[:7]} on {self.branch}')
        say(f'Target:    {self.target[:7]} ({TARGET})')
        say(f'Commits:   {len(self.commits)}')
        for line in self.commits:
            say(f'  {line}')
        say(f'Changed paths: {len(self.paths)}')
        for path in self.paths:
            say(f'  {path}')
        yes = {True: 'yes', False: 'no'}
        say(f'migrations/versions changed: {yes[self.ch_migrations]}')
        say(f'requirements.txt changed: {yes[self.ch_requirements]}')
        say(f'frontend/ changed: {yes[self.ch_frontend]} (package-lock.json: '
            f'{yes[self.ch_lockfile]})')
        say(f"Migration head: {', '.join(self.heads[0]) or '-'} -> "
            f"{', '.join(self.heads[1]) or '-'}")
        say(f"Allowed modified paths: {', '.join(self.opts.allow_modified) or 'none'}")
        if self.up_to_date:
            say(f'Already at {TARGET} ({self.current[:7]}): nothing to deploy.')

    def print_steps(self) -> None:
        say, opts = self.say, self.opts
        say('Steps with --apply:')
        say('  1. preflight: clean tree, on main, fast-forward, no queued or running job, not root')
        say('  2. flask config check: SKIPPED (--skip-config-check)' if opts.skip_config_check
            else '  2. flask config check')
        if self.ch_migrations:
            say('  3. backup: yes (migrations changed)')
        elif opts.backup:
            say('  3. backup: yes (--backup)')
        else:
            say('  3. backup: skipped (no migration; --backup forces one)')
        say(f'  4. git pull --ff-only {REMOTE} {BRANCH}')
        say('  5. pip install -r requirements.txt' if self.ch_requirements
            else '  5. pip install: skipped (requirements.txt unchanged)')
        say('  6. flask db upgrade + flask db check' if self.ch_migrations
            else '  6. flask db upgrade + flask db check: skipped (no migration)')
        if not self.ch_frontend:
            say('  7. frontend: skipped (frontend/ unchanged)')
        elif self.ch_lockfile:
            say('  7. frontend: npm ci; npm run build; npm run check:dist')
        else:
            say('  7. frontend: npm ci skipped (package-lock.json unchanged); npm run build; '
                'npm run check:dist')
        if self.restart_reasons:
            say(f"  8. restart {opts.service} ({', '.join(self.restart_reasons)})")
        else:
            say(f'  8. {self.no_restart_line()}')
        say('  9. smoke checks: SKIPPED (--no-smoke)' if opts.no_smoke else
            '  9. smoke checks: health 200, /riftbound/app/ 200, anonymous admin API 401, '
            'headers, journal')

    def dry_run(self) -> int:
        self.print_facts('Deploy plan (dry run: nothing changes; add --apply to deploy)')
        for problem in self.blockers():
            self.say(f'Would stop: {problem}')
        self.print_steps()
        return 0

    # --apply
    def apply(self) -> int:
        self.print_facts('Deploy (--apply)')
        if self.up_to_date and not (self.opts.restart or self.opts.backup):
            return 0
        self.since = self.now().strftime('%Y-%m-%d %H:%M:%S')
        self.preflight()
        self.config_check()
        if self.want_backup:
            self.backup()
        self.pull()
        if self.ch_requirements:
            self.say('==> pip install -r requirements.txt')
            self.must(self.python_cmd('-m', 'pip', 'install', '-r', REQUIREMENTS),
                      'pip install failed (exit {rc}).')
        if self.ch_migrations:
            self.say('==> flask db upgrade')
            self.must(self.flask('db', 'upgrade'), 'flask db upgrade failed (exit {rc}).')
            self.say('==> flask db check')
            self.must(self.flask('db', 'check'),
                      'flask db check failed (exit {rc}): the models and the migrations disagree.')
        if self.ch_frontend:
            self.frontend()
        if self.restart_reasons:
            if self.pulled:
                self.config_check()                 # the new code decides what stops the app
            self.restart()
        else:
            self.say(self.no_restart_line())
        if not self.opts.no_smoke:
            self.smoke()
        self.summary()
        return 0

    def preflight(self) -> None:
        self.say('==> Preflight')
        problems = self.blockers()
        if problems:
            raise StepFailed(problems[0])
        jobs = self.flask('jobs', 'list', '--limit', '50')
        if jobs.returncode != 0:
            self.tail(jobs)
            raise StepFailed(f'Could not list the jobs (flask jobs list exited {jobs.returncode}).')
        job = active_job(jobs.stdout)
        if job:
            raise StepFailed(f'A job is queued or running (job {job[0]} {job[1]} {job[2]}): '
                             'wait until it ends, then deploy.')
        self.say('ok: clean tree, on main, fast-forward, no queued or running job')

    def config_check(self) -> None:
        if self.opts.skip_config_check:
            return
        self.say('==> flask config check')
        result = self.flask('config', 'check')
        for line in result.stdout.splitlines():
            self.say(f'    {line}')
        if result.returncode != 0:
            raise StepFailed(f'flask config check found a FAIL (exit {result.returncode}): fix the '
                             'service environment, then deploy again.')

    def backup(self) -> None:
        self.say('==> Backup')
        folder = Path(self.opts.backup_dir).expanduser()
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        stamp = self.now().strftime('%Y%m%d_%H%M%S')
        final = folder / f'riftbound_pre_{self.target[:7]}_{stamp}.dump'
        work = Path(tempfile.mkdtemp(prefix='.deploy-backup-', dir=folder))
        result = self.python_cmd(str(self.root / 'scripts' / 'db_backup.py'), '--dir', str(work),
                                 '--keep-days', '0')
        if result.returncode != 0:
            self.tail(result)
            self._remove_if_empty(work)
            raise StepFailed(f'Backup failed (scripts/db_backup.py exited {result.returncode}).')
        dumps = sorted(work.glob('*.dump'))
        if len(dumps) == 1:
            os.replace(dumps[0], final)
        self._remove_if_empty(work)
        if not final.is_file() or final.stat().st_size == 0:
            raise StepFailed(f'Backup file missing or empty: {final}.')
        self.backup_path = final
        self.say(f'Backup: {final} ({final.stat().st_size} bytes)')

    @staticmethod
    def _remove_if_empty(folder: Path) -> None:
        try:
            folder.rmdir()                  # only an empty folder: a backup is never deleted
        except OSError:
            pass

    def pull(self) -> None:
        if self.up_to_date:
            return
        self.say(f'==> git pull --ff-only {REMOTE} {BRANCH}')
        self.pulled = True
        self.must(self.git('pull', '--ff-only', REMOTE, BRANCH),
                  'git pull --ff-only failed (exit {rc}).')
        self.new = self.git('rev-parse', 'HEAD').stdout.strip()

    def frontend(self) -> None:
        commands = (['npm', 'ci'],) if self.ch_lockfile else ()
        for argv in (*commands, ['npm', 'run', 'build'], ['npm', 'run', 'check:dist']):
            name = ' '.join(argv)
            self.say(f'==> {name}')
            self.must(self.run_cmd(argv, cwd=self.root / 'frontend', env=None),
                      name + ' failed (exit {rc}).')

    def restart(self) -> None:
        service = self.opts.service
        self.say(f"Restart: {service} ({', '.join(self.restart_reasons)})")
        self.since = self.now().strftime('%Y-%m-%d %H:%M:%S')
        self.must(self.run_cmd([*self.sudo, 'systemctl', 'restart', service], cwd=self.root,
                               env=None),
                  f'systemctl restart {service} failed (exit {{rc}}).')
        self.restarted = True

    def get(self, path: str) -> tuple[str, dict[str, str]]:
        result = self.run_cmd(['curl', '-sS', '-o', '/dev/null', '-D', '-', '--max-time', '15',
                               '-w', '%{http_code}', self.opts.url + path], cwd=self.root, env=None)
        return parse_curl(result.stdout)

    def expect(self, path: str, wanted: str, attempts: int = 1) -> dict[str, str]:
        for attempt in range(attempts):
            code, headers = self.get(path)
            if code == wanted:
                return headers
            if attempt + 1 < attempts:
                self.sleep(SMOKE_PAUSE)
        raise StepFailed(f'Smoke check failed: GET {path} answered {code}, expected {wanted}.')

    def smoke(self) -> None:
        self.say('==> Smoke checks')
        service = self.opts.service
        self.expect('/riftbound/api/v1/health', '200',
                    SMOKE_ATTEMPTS if self.restarted else 1)
        headers = self.expect('/riftbound/app/', '200')
        for name in REQUIRED_HEADERS:
            if name.lower() not in headers:
                raise StepFailed(f'Smoke check failed: header {name} missing on /riftbound/app/.')
        self.expect('/riftbound/api/v1/admin/overview', '401')
        journal = self.run_cmd([*self.sudo, 'journalctl', '-u', service, '--since', self.since,
                                '--no-pager', '-o', 'cat'], cwd=self.root, env=None)
        text = journal.stdout + journal.stderr
        if (journal.returncode != 0 or 'No journal files were opened' in text
                or 'not seeing messages from other users' in text):
            raise StepFailed(f'Smoke check failed: could not read the journal of {service} '
                             f'(journalctl exited {journal.returncode}; try --sudo).')
        if 'Traceback' in journal.stdout:
            raise StepFailed(f'Smoke check failed: Traceback in the journal of {service} since '
                             f'{self.since}.')
        self.say('ok: health 200, /riftbound/app/ 200 with the headers, admin API 401, '
                 'no Traceback in the journal')

    # endings
    def rollback(self) -> None:
        say = self.say
        say(ROLLBACK_TITLE)
        if self.ch_migrations:
            # the revision files leave with the reset: a downgrade can only come first
            say("  Only with the owner's go-ahead, BEFORE the reset: "
                f"{self.python} -m flask --app wsgi db downgrade {', '.join(self.heads[0]) or '-'}")
        say(f'  git -C {self.root} reset --hard {self.current}')
        if self.ch_requirements:
            say(f'  {self.python} -m pip install -r requirements.txt')
        if self.ch_frontend:
            say(f"  cd {self.root / 'frontend'} && npm ci && npm run build && npm run check:dist")
        if self.restart_reasons:
            say(f"  {'sudo ' if self.opts.sudo else ''}systemctl restart {self.opts.service}")
        backup = self.backup_path or 'a backup'
        say('  The database is never downgraded automatically: `flask db downgrade` or restoring '
            f"{backup} only with the owner's go-ahead.")

    def summary(self) -> None:
        say = self.say
        say('Summary')
        say(f'  Previous commit: {self.current}')
        say(f"  New commit:      {getattr(self, 'new', self.current)}")
        say(f'  Backup:          {self.backup_path or "none"}')
        say(f"  Restart:         {'done' if self.restarted else 'not needed'}")
        say('  Smoke checks:    ' + ('SKIPPED (--no-smoke)' if self.opts.no_smoke else 'passed'))
        self.rollback()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='deploy.py',
        description='Deploy origin/main into this checkout (F12-c). Dry run unless --apply.')
    parser.add_argument('--apply', action='store_true', help='Deploy (default: print the plan).')
    parser.add_argument('--service', help='systemd service (RB_SERVICE, default rbapp.service).')
    parser.add_argument('--url', help='Base URL of the smoke checks, e.g. https://<host> (RB_URL).')
    parser.add_argument('--sudo', action='store_true',
                        help='Prefix systemctl and journalctl with sudo.')
    parser.add_argument('--backup', action='store_true',
                        help='Take a backup even when no migration changed.')
    parser.add_argument('--backup-dir', help='Backups folder (RB_BACKUP_DIR, default ~/backups/rbapp).')
    parser.add_argument('--restart', action='store_true',
                        help='Restart even when no backend file changed.')
    parser.add_argument('--env-file', help='Service environment file for the Python commands '
                                           '(RB_ENV_FILE); never printed.')
    parser.add_argument('--allow-modified', action='append', default=[], metavar='PATH',
                        help='A tracked file that may stay modified (exact path; repeatable).')
    parser.add_argument('--no-smoke', action='store_true',
                        help='Skip the smoke checks (prints a warning).')
    parser.add_argument('--skip-config-check', action='store_true',
                        help='Skip flask config check (prints a warning).')
    return parser


def _options(argv, environ, default_backup_dir):
    opts = build_parser().parse_args(argv)
    opts.service = opts.service or environ.get('RB_SERVICE') or DEFAULT_SERVICE
    url = (opts.url or environ.get('RB_URL') or '').strip()
    if url and not re.match(r'^https?://[^\s/]+', url):
        raise UsageError('--url must start with http:// or https://')
    opts.url = url.rstrip('/')
    opts.backup_dir = opts.backup_dir or environ.get('RB_BACKUP_DIR') or str(default_backup_dir)
    opts.env_file = opts.env_file or environ.get('RB_ENV_FILE') or None
    if opts.apply and not opts.url and not opts.no_smoke:
        raise UsageError('--url or RB_URL is required for the smoke checks (or pass --no-smoke).')
    return opts


def main(argv=None, *, runner: Optional[Callable] = None, root: Optional[Path] = None,
         environ=None, out=None, err=None, now=datetime.now, sleep=time.sleep,
         geteuid=os.geteuid, python: str = sys.executable,
         default_backup_dir: Optional[Path] = None) -> int:
    out = out or sys.stdout
    err = err or sys.stderr
    environ = os.environ if environ is None else environ
    root = Path(root) if root is not None else Path(__file__).resolve().parent.parent
    if default_backup_dir is None:
        default_backup_dir = Path.home() / 'backups' / 'rbapp'
    try:
        opts = _options(sys.argv[1:] if argv is None else argv, environ, default_backup_dir)
        env_values = {}
        if opts.env_file:
            try:
                env_values = read_env_file(opts.env_file)
            except (OSError, UnicodeDecodeError):
                raise UsageError('cannot read --env-file.') from None
    except UsageError as exc:
        print(f'Error: {exc}', file=err)
        return 2

    deploy = Deploy(opts, runner=runner or SubprocessRunner(), root=root, environ=environ,
                    out=out, now=now, sleep=sleep, geteuid=geteuid, python=python,
                    env_values=env_values)
    if opts.skip_config_check:
        deploy.say(WARN_SKIP_CONFIG)
    if opts.no_smoke:
        deploy.say(WARN_NO_SMOKE)
    try:
        deploy.gather()
        return deploy.apply() if opts.apply else deploy.dry_run()
    except StepFailed as exc:
        deploy.say(f'FAILED: {exc}')
        if deploy.pulled:
            deploy.rollback()
        else:
            deploy.say(NOTHING_CHANGED)
        return 1


if __name__ == '__main__':
    sys.exit(main())
