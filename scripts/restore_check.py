"""Restore drill (F12-d): restore a backup into a scratch database and check it.

    venv/bin/python scripts/restore_check.py --database <name with restore_check> [--create]
        [--dump FILE] [--files FILE] [--dir DIR] [--identity FILE]

Takes the newest `riftbound_daily_*.dump[.age]` of the backups folder (or --dump), decrypts an
`.age` file with the identity of --identity / RB_BACKUP_IDENTITY into a scratch folder that is
removed at the end, and runs `pg_restore --clean --if-exists --no-owner` into the database NAME of
the server of RB_RESTORE_DATABASE_URL (a separate variable, never the live DATABASE_URL; its
password goes only into PGPASSWORD of the child). NAME must contain `restore_check` and must not be
the database of DATABASE_URL; the database is created only with --create. Then it checks that the
main tables exist and are not empty, and lists the newest files archive (or --files) to check that
it holds a file of every image folder that has files on this host. It never drops the database.

Standard library only (plus scripts/backup.py and scripts/deploy.py). Every age, psql, pg_restore
and tar call goes through one runner. Docs: docs/knowledge/ops-runbook.md -> "Backups (F12-d)".
Exit codes: 0 passed, 1 a check failed, 2 bad usage.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import parse_qs, unquote, urlsplit

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from backup import DAILY_RE, FILES_RE, FOLDERS, backups_dir, folder_path, newest  # noqa: E402
from deploy import OUTPUT_TAIL, Result, SubprocessRunner, redact  # noqa: E402,F401

TABLES = ('rbusers', 'rbcards', 'rbset', 'rbcm_price', 'rbcm_product_card_map')
NAME_RE = re.compile(r'^[A-Za-z0-9_]+$')
MARKER = 'restore_check'


class UsageError(Exception):
    """Bad options; printed as `Error: <message>`, exit 2."""


class Failed(Exception):
    """A step that stops the database part; printed after `FAILED: `."""


def _database_of(url: str) -> str:
    return unquote(urlsplit(url).path.lstrip('/'))


def _connection(url: str) -> tuple[list[str], dict[str, str], str]:
    """(-h -p -U arguments, extra child environment, maintenance database) of a postgresql URL."""
    parts = urlsplit(url)
    args = []
    if parts.hostname:
        args += ['-h', parts.hostname]
    if parts.port:
        args += ['-p', str(parts.port)]
    if parts.username:
        args += ['-U', unquote(parts.username)]
    env = {}
    if parts.password:
        env['PGPASSWORD'] = unquote(parts.password)
    sslmode = parse_qs(parts.query).get('sslmode')
    if sslmode:
        env['PGSSLMODE'] = sslmode[0]
    return args, env, _database_of(url) or 'postgres'


def _has_file(folder: Path) -> bool:
    for _root, _dirs, files in os.walk(folder):
        if files:
            return True
    return False


class Check:
    def __init__(self, opts, *, runner, environ, out, restore_url: str):
        self.opts, self.run_cmd, self.environ, self.out = opts, runner, environ, out
        self.args, self.pg_env, self.maintenance = _connection(restore_url)
        self.secrets = tuple(v for v in (restore_url, environ.get('DATABASE_URL') or '',
                                         self.pg_env.get('PGPASSWORD', '')) if v)
        self.psql_bin = environ.get('PSQL') or 'psql'
        self.restore_bin = environ.get('PG_RESTORE') or 'pg_restore'
        self.age = environ.get('AGE') or 'age'
        self.problems = 0
        self.restored = False

    def say(self, line: str = '') -> None:
        print(redact(line, self.secrets), file=self.out)

    def tail(self, result: Result) -> None:
        text = redact((result.stdout or '') + (result.stderr or ''), self.secrets)
        for line in text.splitlines()[-OUTPUT_TAIL:]:
            self.say(f'  | {line}')

    def child_env(self) -> dict[str, str]:
        return dict(self.environ, **self.pg_env)

    def psql(self, database: str, sql: str) -> Result:
        return self.run_cmd([self.psql_bin, '-X', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *self.args,
                             '-d', database, '-c', sql], cwd=None, env=self.child_env())

    def decrypt(self, path: Path, scratch: Path) -> Path:
        if not path.name.endswith('.age'):
            return path
        target = scratch / path.name[:-len('.age')]
        result = self.run_cmd([self.age, '-d', '-i', self.opts.identity, '-o', str(target),
                               str(path)], cwd=None, env=None)
        if result.returncode != 0 or not target.is_file():
            self.tail(result)
            raise Failed(f'age -d exited {result.returncode} ({path.name}).')
        return target

    def fail(self, message: str) -> None:
        self.problems += 1
        self.say(message)

    def run(self) -> int:
        opts = self.opts
        self.say('Restore check')
        label = ' (encrypted)' if opts.dump.name.endswith('.age') else ''
        self.say(f'Dump:      {opts.dump.name}{label}')
        self.say(f'Database:  {opts.database}')
        scratch = Path(tempfile.mkdtemp(prefix='.restore-check-', dir=opts.dump.parent))
        try:
            try:
                self.database(self.decrypt(opts.dump, scratch))
            except Failed as exc:
                self.fail(f'FAILED: {exc}')
            if opts.files:
                try:
                    self.files(self.decrypt(opts.files, scratch))
                except Failed as exc:
                    self.fail(f'FAILED: {exc}')
            else:
                self.say(f'WARN: no riftbound_files_* archive in {opts.dir}: files not checked.')
        finally:
            shutil.rmtree(scratch, ignore_errors=True)     # only our decrypted copies
        if self.problems:
            self.say(f'Result: FAILED ({self.problems} problem(s))')
        else:
            self.say('Result: passed')
        if self.restored:
            self.say(f'Note: {opts.database} now holds a copy of the production data (personal '
                     'data included): drop it when the drill is done.')
        return 1 if self.problems else 0

    def database(self, dump: Path) -> None:
        name = self.opts.database
        if self.opts.create:
            self.say('==> psql: CREATE DATABASE')
            result = self.psql(self.maintenance, f'CREATE DATABASE "{name}"')
            if result.returncode != 0:
                self.tail(result)
                raise Failed(f'could not create database {name} (psql exited {result.returncode}): '
                             'the role may not be allowed to create databases; ask the database '
                             'administrator, then run without --create.')
        else:
            self.say('==> psql: connect')
            result = self.psql(name, 'SELECT 1')
            if result.returncode != 0:
                self.tail(result)
                raise Failed(f'cannot connect to database {name} (psql exited '
                             f'{result.returncode}): create it first or pass --create.')
        self.say('==> pg_restore --clean --if-exists --no-owner')
        self.restored = True
        result = self.run_cmd([self.restore_bin, '--clean', '--if-exists', '--no-owner', *self.args,
                               '-d', name, str(dump)], cwd=None, env=self.child_env())
        if result.returncode != 0:
            self.tail(result)
            raise Failed(f'pg_restore exited {result.returncode}.')
        for table in TABLES:
            sql = f'SELECT count(*) FROM riftbound.{table}'  # nosec B608 - TABLES constants only
            result = self.psql(name, sql)
            text = result.stdout.strip()
            if result.returncode != 0 or not text.isdigit():
                self.fail(f'FAIL {table}: missing or unreadable (psql exited {result.returncode})')
            elif int(text) == 0:
                self.fail(f'FAIL {table}: empty')
            else:
                self.say(f'OK   {table} {int(text)} rows')

    def files(self, archive: Path) -> None:
        label = ' (encrypted)' if self.opts.files.name.endswith('.age') else ''
        self.say(f'Files:     {self.opts.files.name}{label}')
        result = self.run_cmd(['tar', '-tzf', str(archive)], cwd=None, env=None)
        if result.returncode != 0:
            self.tail(result)
            self.fail(f'FAIL files archive: tar exited {result.returncode}')
            return
        names = [line.strip().removeprefix('./') for line in result.stdout.splitlines()]
        for folder in FOLDERS:
            path, _problem = folder_path(folder, self.environ)
            if path is None or not path.is_dir() or not _has_file(path):
                self.say(f'SKIP {folder.top}: no files on this host')
                continue
            count = sum(1 for n in names if n.startswith(folder.top + '/') and not n.endswith('/'))
            if count:
                self.say(f'OK   {folder.top} {count} files')
            else:
                self.fail(f'FAIL {folder.top}: no file in the archive')


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='restore_check.py',
        description='Restore a backup into a scratch database and check it (F12-d).')
    parser.add_argument('--database', required=True,
                        help="Scratch database; the name must contain 'restore_check'.")
    parser.add_argument('--create', action='store_true', help='CREATE DATABASE first.')
    parser.add_argument('--dump', help='Dump to restore (default: the newest riftbound_daily_*).')
    parser.add_argument('--files', help='Files archive to list (default: the newest '
                                        'riftbound_files_*).')
    parser.add_argument('--dir', help='Backups folder (RB_BACKUP_DIR, default ~/backups/rbapp).')
    parser.add_argument('--identity', help='age identity file (RB_BACKUP_IDENTITY); never printed.')
    return parser


def _options(argv, environ, default_dir: Path):
    opts = build_parser().parse_args(argv)
    name = opts.database
    if MARKER not in name.lower():
        raise UsageError(f"refusing --database {name}: the name must contain '{MARKER}'.")
    if not NAME_RE.match(name):
        raise UsageError(f'refusing --database {name}: use letters, digits and underscores only.')
    live = environ.get('DATABASE_URL') or ''
    if live and _database_of(live).lower() == name.lower():
        raise UsageError(f'refusing --database {name}: it is the database of DATABASE_URL.')
    restore_url = (environ.get('RB_RESTORE_DATABASE_URL') or '').strip()
    if not restore_url:
        raise UsageError('RB_RESTORE_DATABASE_URL is not set (the connection for the restore '
                         'check; never the live DATABASE_URL).')
    if live and restore_url == live.strip():
        raise UsageError('RB_RESTORE_DATABASE_URL must not be the live DATABASE_URL.')
    if not re.match(r'^postgres(?:ql)?(?:\+\w+)?://', restore_url):
        raise UsageError('RB_RESTORE_DATABASE_URL must be a postgresql:// URL.')

    opts.dir = backups_dir(opts.dir, environ, default_dir)
    if opts.dump:
        opts.dump = Path(opts.dump).expanduser()
        if not opts.dump.is_file():
            raise UsageError('--dump: file not found.')
    else:
        opts.dump = newest(opts.dir, DAILY_RE)
        if opts.dump is None:
            raise UsageError(f'no riftbound_daily_* dump in {opts.dir}.')
    if opts.files:
        opts.files = Path(opts.files).expanduser()
        if not opts.files.is_file():
            raise UsageError('--files: file not found.')
    else:
        opts.files = newest(opts.dir, FILES_RE)
    opts.identity = opts.identity or environ.get('RB_BACKUP_IDENTITY') or None
    encrypted = [p for p in (opts.dump, opts.files) if p and p.name.endswith('.age')]
    if encrypted and not opts.identity:
        raise UsageError(f'{encrypted[0].name} is encrypted: --identity or RB_BACKUP_IDENTITY is '
                         'required.')
    if encrypted and not Path(opts.identity).expanduser().is_file():
        raise UsageError('the identity file does not exist.')
    if opts.identity:
        opts.identity = str(Path(opts.identity).expanduser())
    return opts, restore_url


def main(argv=None, *, runner: Optional[Callable] = None, environ=None, out=None, err=None,
         default_dir: Optional[Path] = None) -> int:
    out = out or sys.stdout
    err = err or sys.stderr
    environ = os.environ if environ is None else environ
    default_dir = default_dir or Path.home() / 'backups' / 'rbapp'
    try:
        opts, restore_url = _options(sys.argv[1:] if argv is None else argv, environ, default_dir)
    except UsageError as exc:
        print(f'Error: {exc}', file=err)
        return 2
    return Check(opts, runner=runner or SubprocessRunner(), environ=environ, out=out,
                 restore_url=restore_url).run()


if __name__ == '__main__':
    sys.exit(main())
