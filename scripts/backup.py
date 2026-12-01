"""Backups (F12-d): database dump, image folders, optional encryption and off-site copy, retention.

    venv/bin/python scripts/backup.py [run] [--dir DIR] [--files] [--weekly] [--env-file PATH]
                                      [--heartbeat-url URL]
    venv/bin/python scripts/backup.py prune [--dir DIR] [--dry-run]

`run` (the default) takes the database dump through scripts/db_backup.py (which reads DATABASE_URL
and never prints it) as `riftbound_daily_<UTC ts>.dump`; with --files or --weekly also a tar.gz of
AVATAR_DIR, CARD_IMAGES_DIR and PRODUCT_IMAGES_DIR (`riftbound_files_<UTC ts>.tar.gz`); with
--env-file an age-encrypted copy of that file (`riftbound_env_<UTC ts>.age`). With
BACKUP_ENCRYPTION_RECIPIENT set every artefact is encrypted with `age` and the plain file removed;
with BACKUP_REMOTE set the new encrypted artefacts are copied with rsync or rclone
(BACKUP_REMOTE_TOOL), never with --delete; with BACKUP_HEARTBEAT_URL (or --heartbeat-url) one GET
follows a successful run. Each run appends a manifest line (names, sizes, sha256) to
`<dir>/backup.log`.

`prune` keeps the newest dump of each of the last 7 days, of each of the last 4 weeks and the
oldest of each of the last 6 months (files archives: 4 weeks, 3 months) and deletes the other
`riftbound_daily_*` / `riftbound_files_*` files of this script; never `riftbound_nightly_*`
(db_backup.py), `riftbound_pre_*`, `riftbound_env_*` or any other name.

Standard library only (plus the repo's stdlib-only config.py and scripts/deploy.py). Every external
command goes through one runner, so the tests drive it with a fake. Settings come from the process
environment only. Docs: docs/knowledge/ops-runbook.md -> "Backups (F12-d)".
Exit codes: 0 done, 1 a step failed, 2 bad usage.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
import tarfile
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, NamedTuple, Optional

_SCRIPTS = Path(__file__).resolve().parent
for _path in (str(_SCRIPTS), str(_SCRIPTS.parent)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import config  # noqa: E402  (the app's image folder rules; standard library only)
from deploy import OUTPUT_TAIL, Result, SubprocessRunner, redact  # noqa: E402

DAILY, FILES, ENV = 'riftbound_daily_', 'riftbound_files_', 'riftbound_env_'
TS_FORMAT = '%Y%m%dT%H%M%SZ'
MANIFEST = 'backup.log'
REMOTE_TOOLS = ('rsync', 'rclone')
HEARTBEAT_TIMEOUT = 10
DAILY_RE = re.compile(r'^riftbound_daily_(\d{8}T\d{6}Z)\.dump(\.age)?$')
FILES_RE = re.compile(r'^riftbound_files_(\d{8}T\d{6}Z)\.tar\.gz(\.age)?$')
RETENTION = {'dumps': (7, 4, 6), 'files': (0, 4, 3)}         # (days, weeks, months)

WARN_PLAIN = 'WARN: backups are NOT encrypted (BACKUP_ENCRYPTION_RECIPIENT is not set).'


class Folder(NamedTuple):
    var: str
    top: str           # the name of the folder inside the archive
    default: str


FOLDERS = (Folder('AVATAR_DIR', 'avatars', config.DEFAULT_AVATAR_DIR),
           Folder('CARD_IMAGES_DIR', 'card-images', config.DEFAULT_CARD_IMAGES_DIR),
           Folder('PRODUCT_IMAGES_DIR', 'product-images', config.DEFAULT_PRODUCT_IMAGES_DIR))


class StepFailed(Exception):
    """A step that stops the run; printed after `FAILED: `."""


class UsageError(Exception):
    """Bad options; printed as `Error: <message>`, exit 2."""


# --- shared helpers (restore_check.py uses them too) -------------------------------------------------

def folder_path(folder: Folder, environ) -> tuple[Optional[Path], str]:
    """(path, '') with the app's rules for the folder setting, or (None, problem)."""
    try:
        return Path(config._images_dir_setting(environ, folder.var, folder.default)), ''
    except config.ConfigError:
        return None, f'{folder.var} is not an absolute path'


def backups_dir(option: Optional[str], environ, default: Path) -> Path:
    # absolute: the children run with the checkout as working directory
    return Path(option or environ.get('RB_BACKUP_DIR') or default).expanduser().absolute()


def newest(folder: Path, pattern: re.Pattern) -> Optional[Path]:
    """The file of `folder` whose name matches `pattern` with the latest timestamp."""
    if not folder.is_dir():
        return None
    found = [(m.group(1), p.name, p) for p in folder.iterdir()
             if (m := pattern.match(p.name)) and p.is_file()]
    return max(found)[2] if found else None


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def http_get(url: str, timeout: float) -> int:
    """One GET (the heartbeat). Only http(s): urllib would also open file:// and others."""
    if not url.startswith(('http://', 'https://')):
        raise ValueError('only http:// and https:// URLs')
    request = urllib.request.Request(url, method='GET',
                                     headers={'User-Agent': 'rift-manager-backup'})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # nosec B310 - http(s) only, checked above
        return response.status


def keep_stamps(stamps, *, daily: int, weekly: int, monthly: int) -> set:
    """Grandfather-father-son retention over timestamps: the newest of each of the `daily` most
    recent days, the newest of each of the `weekly` most recent Monday-Sunday weeks, the oldest of
    each of the `monthly` most recent months."""
    def pick(key, count, choose):
        groups = {}
        for stamp in stamps:
            groups.setdefault(key(stamp), []).append(stamp)
        return {choose(groups[k]) for k in sorted(groups, reverse=True)[:count]}

    return (pick(lambda s: s.date(), daily, max)
            | pick(lambda s: tuple(s.isocalendar())[:2], weekly, max)
            | pick(lambda s: (s.year, s.month), monthly, min))


def _stamp(text: str) -> datetime:
    return datetime.strptime(text, TS_FORMAT).replace(tzinfo=timezone.utc)


# --- run ------------------------------------------------------------------------------------------

class Backup:
    def __init__(self, opts, *, runner, root: Path, environ, out, now, python, fetch,
                 recipient: str, remote: str, tool: str, heartbeat: str):
        self.opts, self.run_cmd, self.root = opts, runner, root
        self.environ, self.out, self.now = environ, out, now
        self.python, self.fetch = python, fetch
        self.recipient, self.remote, self.tool, self.heartbeat = recipient, remote, tool, heartbeat
        self.age = environ.get('AGE') or 'age'
        self.secrets = tuple(v for v in (remote, heartbeat) if v)
        self.folder = Path(opts.dir)
        self.artefacts: list[Path] = []
        self.failures: list[str] = []
        self.offsite = False

    def say(self, line: str = '') -> None:
        print(redact(line, self.secrets), file=self.out)

    def tail(self, result: Result) -> None:
        text = redact((result.stdout or '') + (result.stderr or ''), self.secrets)
        for line in text.splitlines()[-OUTPUT_TAIL:]:
            self.say(f'  | {line}')

    def run(self) -> int:
        when = self.now()
        stamp = when.strftime(TS_FORMAT)
        if self.recipient:
            check = self.run_cmd([self.age, '--version'], cwd=self.root, env=None)
            if check.returncode != 0:
                self.tail(check)
                raise StepFailed('BACKUP_ENCRYPTION_RECIPIENT is set but age is not available '
                                 f'(age --version exited {check.returncode}): nothing was backed up.')
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.say(f'Backup {stamp} into {self.folder}')
        if not self.recipient:
            self.say(WARN_PLAIN)

        self.artefacts.append(self.dump(stamp))
        if self.opts.files or self.opts.weekly:
            archive = self.files(stamp)
            if archive:
                self.artefacts.append(archive)
        if self.recipient:
            self.encrypt_all()
        if self.opts.env_file:
            secrets_copy = self.env_copy(stamp)
            if secrets_copy:
                self.artefacts.append(secrets_copy)
        if self.remote:
            self.copy_offsite()

        for path in self.artefacts:
            self.say(f'Artefact: {path.name} ({path.stat().st_size} bytes, sha256 '
                     f'{sha256(path)})')
        self.manifest(when)
        if self.failures:
            for failure in self.failures:
                self.say(f'FAILED: {failure}')
            names = ', '.join(p.name for p in self.artefacts)
            self.say(f'The local backup is kept in {self.folder}: {names}.')
            return 1
        if self.heartbeat:
            try:
                self.fetch(self.heartbeat, HEARTBEAT_TIMEOUT)
                self.say('Heartbeat: sent.')
            except Exception as exc:  # noqa: BLE001 - any failure of the ping only warns
                self.say(f'WARN: heartbeat ping failed ({type(exc).__name__}).')
        self.say('Done.')
        return 0

    def dump(self, stamp: str) -> Path:
        self.say('==> Database dump (scripts/db_backup.py)')
        final = self.folder / f'{DAILY}{stamp}.dump'
        work = Path(tempfile.mkdtemp(prefix='.backup-', dir=self.folder))
        try:
            result = self.run_cmd([self.python, str(self.root / 'scripts' / 'db_backup.py'),
                                   '--dir', str(work), '--keep-days', '0'],
                                  cwd=self.root, env=dict(self.environ))
            if result.returncode != 0:
                self.tail(result)
                raise StepFailed('Database dump failed (scripts/db_backup.py exited '
                                 f'{result.returncode}).')
            dumps = sorted(work.glob('*.dump'))
            if len(dumps) != 1 or dumps[0].stat().st_size == 0:
                raise StepFailed('Database dump missing or empty.')
            os.replace(dumps[0], final)
            final.chmod(0o600)
            return final
        finally:
            for leftover in work.glob('*.dump'):
                if leftover.stat().st_size == 0:
                    leftover.unlink()        # an empty file is not a backup
            try:
                work.rmdir()                 # only when empty: a dump is never deleted
            except OSError:
                pass

    def files(self, stamp: str) -> Optional[Path]:
        found = []
        for folder in FOLDERS:
            path, problem = folder_path(folder, self.environ)
            if path is None:
                self.say(f'WARN: {problem}: skipped.')
            elif not path.is_dir():
                self.say(f'WARN: {folder.var} folder not found ({path}): skipped.')
            else:
                found.append((folder, path))
        if not found:
            self.say('WARN: no image folder found: no files archive.')
            return None
        self.say(f"==> Files archive ({', '.join(f.top for f, _p in found)})")
        final = self.folder / f'{FILES}{stamp}.tar.gz'
        temp = self.folder / f'.{FILES}{stamp}.tar.gz.tmp'
        try:
            with tarfile.open(temp, 'w:gz', compresslevel=6) as tar:
                for folder, path in found:
                    tar.add(str(path), arcname=folder.top)
            temp.chmod(0o600)
            os.replace(temp, final)
        except OSError as exc:
            temp.unlink(missing_ok=True)
            self.failures.append(f'Files archive failed ({type(exc).__name__}): the database '
                                 'dump is kept.')
            return None
        return final

    def age_encrypt(self, source: Path, target: Path) -> Optional[str]:
        """Encrypt `source` into `target`; None when done, else the failure message."""
        result = self.run_cmd([self.age, '-r', self.recipient, '-o', str(target), str(source)],
                              cwd=self.root, env=None)
        if result.returncode == 0 and target.is_file() and target.stat().st_size > 0:
            target.chmod(0o600)
            return None
        self.tail(result)
        target.unlink(missing_ok=True)       # an incomplete output, never a backup
        return f'age exited {result.returncode}'

    def encrypt_all(self) -> None:
        self.say('==> Encryption (age)')
        for index, plain in enumerate(self.artefacts):
            encrypted = plain.with_name(plain.name + '.age')
            problem = self.age_encrypt(plain, encrypted)
            if problem:
                self.failures.append(f'Encryption of {plain.name} failed ({problem}): the plain '
                                     'file is kept.')
                continue
            plain.unlink()
            self.artefacts[index] = encrypted

    def env_copy(self, stamp: str) -> Optional[Path]:
        self.say('==> Secrets copy (age)')
        final = self.folder / f'{ENV}{stamp}.age'
        temp = self.folder / f'.{ENV}{stamp}.age.tmp'
        problem = self.age_encrypt(Path(self.opts.env_file), temp)
        if problem:
            self.failures.append(f'Encryption of the secrets copy failed ({problem}).')
            return None
        os.replace(temp, final)
        return final

    def copy_offsite(self) -> None:
        if not self.recipient:
            self.failures.append('BACKUP_REMOTE is set but BACKUP_ENCRYPTION_RECIPIENT is not: '
                                 'plain backups are never copied off the host.')
            return
        if any(not p.name.endswith('.age') for p in self.artefacts):
            self.failures.append('Off-site copy skipped: an artefact is not encrypted.')
            return
        self.say(f'==> Off-site copy ({self.tool})')
        if self.tool == 'rsync':
            commands = [['rsync', '-a', '--partial', *map(str, self.artefacts), self.remote]]
        else:
            base = self.remote.rstrip('/')
            commands = [['rclone', 'copyto', str(p), f'{base}/{p.name}'] for p in self.artefacts]
        for argv in commands:
            result = self.run_cmd(argv, cwd=self.root, env=None)
            if result.returncode != 0:
                self.tail(result)
                self.failures.append(f'Off-site copy failed ({self.tool} exited '
                                     f'{result.returncode}).')
                return
        self.offsite = True
        self.say(f'Off-site: copied {len(self.artefacts)} file(s) with {self.tool}.')

    def manifest(self, when: datetime) -> None:
        if not self.artefacts:
            return
        yes = {True: 'yes', False: 'no'}
        encrypted = all(p.name.endswith('.age') for p in self.artefacts)
        items = '; '.join(f'{p.name} bytes={p.stat().st_size} sha256={sha256(p)}'
                          for p in self.artefacts)
        append_line(self.folder, f"{when.strftime('%Y-%m-%dT%H:%M:%SZ')} run "
                                 f'encrypted={yes[encrypted]} offsite={yes[self.offsite]} {items}')
        self.say(f'Manifest: {MANIFEST}')


def append_line(folder: Path, line: str) -> None:
    path = folder / MANIFEST
    descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(descriptor, 'a', encoding='utf-8') as handle:
        handle.write(line + '\n')
    path.chmod(0o600)


# --- prune ----------------------------------------------------------------------------------------

def prune(folder: Path, *, dry_run: bool, now, out) -> int:
    say = lambda line: print(line, file=out)  # noqa: E731
    say(f'Prune {folder}' + (' (dry run: nothing is deleted)' if dry_run else ''))
    doomed = []
    for label, kind, pattern in (('Daily dumps', 'dumps', DAILY_RE),
                                 ('Files archives', 'files', FILES_RE)):
        by_stamp: dict[datetime, list[Path]] = {}
        if folder.is_dir():
            for path in sorted(folder.iterdir()):
                match = pattern.match(path.name)
                if match and path.is_file() and not path.is_symlink():
                    by_stamp.setdefault(_stamp(match.group(1)), []).append(path)
        days, weeks, months = RETENTION[kind]
        keep = keep_stamps(list(by_stamp), daily=days, weekly=weeks, monthly=months)
        found = sum(len(paths) for paths in by_stamp.values())
        kept = sum(len(by_stamp[s]) for s in keep)
        say(f'{label}: {found} found, {kept} kept, {found - kept} to delete')
        doomed += [p for s in sorted(by_stamp) if s not in keep for p in by_stamp[s]]
    deleted = 0
    for path in doomed:
        if dry_run:
            say(f'Would delete: {path.name}')
            continue
        try:
            path.unlink()
        except OSError as exc:
            say(f'FAILED: could not delete {path.name} ({type(exc).__name__}).')
            return 1
        deleted += 1
        say(f'Deleted: {path.name}')
    if not dry_run and folder.is_dir():
        append_line(folder, f"{now().strftime('%Y-%m-%dT%H:%M:%SZ')} prune deleted={deleted}")
    say('Done.')
    return 0


# --- command line ---------------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='backup.py', description='Backups of the database and the image folders (F12-d).')
    commands = parser.add_subparsers(dest='command', required=True)
    run = commands.add_parser('run', help='Take a backup (default).')
    run.add_argument('--dir', help='Backups folder (RB_BACKUP_DIR, default ~/backups/rbapp).')
    run.add_argument('--files', action='store_true',
                     help='Also archive AVATAR_DIR, CARD_IMAGES_DIR and PRODUCT_IMAGES_DIR.')
    run.add_argument('--weekly', action='store_true',
                     help='The weekly run (set by the weekly timer): includes --files.')
    run.add_argument('--env-file', help='Also keep an age-encrypted copy of this file '
                                        '(needs BACKUP_ENCRYPTION_RECIPIENT).')
    run.add_argument('--heartbeat-url', help='GET after a successful run '
                                             '(BACKUP_HEARTBEAT_URL); never printed.')
    prune_cmd = commands.add_parser('prune', help='Apply the retention to this script\'s files.')
    prune_cmd.add_argument('--dir', help='Backups folder (RB_BACKUP_DIR, default ~/backups/rbapp).')
    prune_cmd.add_argument('--dry-run', action='store_true', help='List, delete nothing.')
    return parser


def main(argv=None, *, runner: Optional[Callable] = None, root: Optional[Path] = None,
         environ=None, out=None, err=None, now=None, python: str = sys.executable,
         fetch: Optional[Callable] = None, default_dir: Optional[Path] = None) -> int:
    out = out or sys.stdout
    err = err or sys.stderr
    environ = os.environ if environ is None else environ
    root = Path(root) if root is not None else _SCRIPTS.parent
    now = now or (lambda: datetime.now(timezone.utc))
    default_dir = default_dir or Path.home() / 'backups' / 'rbapp'
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0].startswith('-') and argv[0] not in ('-h', '--help'):
        argv.insert(0, 'run')
    opts = build_parser().parse_args(argv)
    opts.dir = str(backups_dir(opts.dir, environ, default_dir))

    if opts.command == 'prune':
        return prune(Path(opts.dir), dry_run=opts.dry_run, now=now, out=out)

    recipient = (environ.get('BACKUP_ENCRYPTION_RECIPIENT') or '').strip()
    remote = (environ.get('BACKUP_REMOTE') or '').strip()
    tool = (environ.get('BACKUP_REMOTE_TOOL') or 'rsync').strip().lower()
    heartbeat = (opts.heartbeat_url or environ.get('BACKUP_HEARTBEAT_URL') or '').strip()
    try:
        if tool not in REMOTE_TOOLS:
            raise UsageError('BACKUP_REMOTE_TOOL must be rsync or rclone.')
        if heartbeat and not heartbeat.startswith(('http://', 'https://')):
            raise UsageError('--heartbeat-url must start with http:// or https://.')
        if opts.env_file:
            if not recipient:
                raise UsageError('--env-file needs BACKUP_ENCRYPTION_RECIPIENT: the secrets file '
                                 'is never stored in plain text.')
            opts.env_file = os.path.abspath(os.path.expanduser(opts.env_file))
            try:
                with open(opts.env_file, 'rb'):
                    pass
            except OSError:
                raise UsageError('cannot read --env-file.') from None
    except UsageError as exc:
        print(f'Error: {exc}', file=err)
        return 2

    job = Backup(opts, runner=runner or SubprocessRunner(), root=root, environ=environ, out=out,
                 now=now, python=python, fetch=fetch or http_get, recipient=recipient,
                 remote=remote, tool=tool, heartbeat=heartbeat)
    try:
        return job.run()
    except StepFailed as exc:
        job.say(f'FAILED: {exc}')
        return 1


if __name__ == '__main__':
    sys.exit(main())
