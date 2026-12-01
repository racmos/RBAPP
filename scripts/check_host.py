"""Host checks (F12-e): disk, backups, the daily Cardmarket load, stuck jobs, the certificate,
the service and the health endpoint; optional alerts.

    venv/bin/python scripts/check_host.py [--backup-dir DIR] [--data-dir DIR]... [--url URL]
                                          [--cert-host HOST[:PORT]] [--service NAME] [--alert]

One line per check, `OK|WARN|FAIL <name>: <detail>`, then `Result: <n> FAIL, <m> WARN`:
- disk: the filesystem of the checkout, the backups folder and each --data-dir (WARN >= 80 %,
  FAIL >= 90 %);
- backup: the newest riftbound_daily_* / riftbound_nightly_* dump of the backups folder (--backup-dir,
  RB_BACKUP_DIR, ~/backups/rbapp): none or older than 26 h = FAIL; plain while
  BACKUP_ENCRYPTION_RECIPIENT is set = WARN;
- daily_prices: the last successful daily_prices job of `flask jobs list --limit 50` (older than 26 h
  or none = FAIL; unreadable = WARN); jobs queued or running for 2 h or more = WARN;
- tls (with --cert-host): the certificate expires in under 14 days = WARN, under 3 days = FAIL;
- service: `systemctl is-active` (--service, RB_SERVICE, rbapp.service);
- health (with --url): GET /riftbound/api/v1/health answers 200 within 5 s.
With --alert every WARN/FAIL line goes once through alert.deliver() (de-duplicated per check).

Never prints a secret: no URL, no environment value, no job message. Standard library only (plus
scripts/deploy.py for the runner and scripts/alert.py); every external command, the clock, the disk
usage, the certificate, the health GET and the alert POST are injectable, so the tests never touch
the host. Docs: docs/knowledge/ops-runbook.md -> "Monitoring and alerts (F12-e)".
Exit codes: 0 no FAIL, 1 at least one FAIL, 2 bad usage, 3 an alert could not be delivered or the
script crashed.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import socket
import ssl
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, NamedTuple, Optional

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import alert  # noqa: E402  (the alert sender)
from deploy import Result, SubprocessRunner  # noqa: E402  (the runner of every command)

DEFAULT_SERVICE = 'rbapp.service'
HEALTH_PATH = '/riftbound/api/v1/health'
TIMEOUT = 5
DISK_WARN, DISK_FAIL = 80, 90                      # percent
BACKUP_MAX_HOURS = 26
DAILY_MAX_HOURS = 26
STUCK_HOURS = 2
TLS_WARN_DAYS, TLS_FAIL_DAYS = 14, 3
JOBS_LIMIT = 50
JOBS_HEADER = 'ID  KIND  STATUS  REQUESTED (UTC)  FINISHED (UTC)  MESSAGE'
JOB_TIME = '%Y-%m-%d %H:%M:%S'
BACKUP_RE = re.compile(r'^riftbound_(?:daily_\d{8}T\d{6}Z|nightly_\d{8}_\d{4})\.dump(?:\.age)?$')
SERVICE_RE = re.compile(r'^[A-Za-z0-9@._:-]+$')
HOST_RE = re.compile(r'^[A-Za-z0-9.-]+$')
GB = 1024 ** 3


class Line(NamedTuple):
    level: str          # 'OK' | 'WARN' | 'FAIL'
    name: str
    detail: str

    def text(self) -> str:
        return f'{self.level:<4} {self.name}: {self.detail}'


class UsageError(Exception):
    """Bad options; printed as `Error: <message>`, exit 2."""


# --- real readers (replaced by fakes in the tests) ------------------------------------------------

def cert_expiry(host: str, port: int, timeout: float) -> datetime:
    """`notAfter` of the verified certificate of host:port."""
    context = ssl.create_default_context()
    with socket.create_connection((host, port), timeout=timeout) as raw:
        with context.wrap_socket(raw, server_hostname=host) as tls:
            not_after = tls.getpeercert()['notAfter']
    return datetime.fromtimestamp(ssl.cert_time_to_seconds(not_after), timezone.utc)


def http_status(url: str, timeout: float) -> int:
    """One GET; the status code (also for 4xx/5xx). Only http(s)."""
    if not url.lower().startswith(('http://', 'https://')):
        raise ValueError('only http:// and https:// URLs')
    request = urllib.request.Request(url, method='GET',
                                     headers={'User-Agent': 'rift-manager-check-host'})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # nosec B310 - http(s) only, checked above
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code


# --- the checks -----------------------------------------------------------------------------------

class Checks:
    def __init__(self, opts, *, runner, root: Path, environ, now, disk_usage, cert_reader,
                 fetch, python):
        self.opts, self.run_cmd, self.root, self.environ = opts, runner, root, environ
        self.now, self.disk_usage, self.cert_reader = now, disk_usage, cert_reader
        self.fetch, self.python = fetch, python

    def all(self) -> list[Line]:
        lines: list[Line] = []
        for name, check in ((None, self.disks), ('backup', self.backup), ('daily_prices', self.jobs),
                            ('tls', self.tls), ('service', self.service),
                            ('health', self.health)):
            try:
                lines += check()
            except Exception as exc:  # noqa: BLE001 - one broken check never hides the others
                lines.append(Line('FAIL', name or 'disk', f'check crashed ({type(exc).__name__})'))
        return lines

    # (a) disk
    def disks(self) -> list[Line]:
        lines, seen = [], set()
        for folder in [self.root, Path(self.opts.backup_dir), *map(Path, self.opts.data_dir)]:
            if not folder.is_dir():
                lines.append(Line('WARN', f'disk {folder}', 'folder not found'))
                continue
            device = os.stat(folder).st_dev
            if device in seen:
                continue
            seen.add(device)
            try:
                _total, used, free = self.disk_usage(str(folder))
            except Exception as exc:  # noqa: BLE001 - reported per folder
                lines.append(Line('FAIL', f'disk {folder}', f'check crashed ({type(exc).__name__})'))
                continue
            percent = used * 100 // (used + free) if used + free else 0
            level = 'FAIL' if percent >= DISK_FAIL else 'WARN' if percent >= DISK_WARN else 'OK'
            lines.append(Line(level, f'disk {folder}',
                              f'{percent}% used, {free / GB:.1f} GB free'))
        return lines

    # (b) backup
    def backup(self) -> list[Line]:
        folder = Path(self.opts.backup_dir)
        if not folder.is_dir():
            return [Line('FAIL', 'backup', f'folder not found ({folder})')]
        found = [(p.stat().st_mtime, p.name, p) for p in folder.iterdir()
                 if BACKUP_RE.match(p.name) and p.is_file()]
        if not found:
            return [Line('FAIL', 'backup',
                         f'no riftbound_daily_* or riftbound_nightly_* dump in {folder}')]
        mtime, name, path = max(found)
        seconds = self.now().timestamp() - mtime
        hours = int(seconds // 3600)
        if path.stat().st_size == 0:
            return [Line('FAIL', 'backup', f'newest {name} is empty')]
        if seconds > BACKUP_MAX_HOURS * 3600:
            return [Line('FAIL', 'backup',
                         f'newest {name} is {hours} h old (limit {BACKUP_MAX_HOURS} h)')]
        recipient = (self.environ.get('BACKUP_ENCRYPTION_RECIPIENT') or '').strip()
        if recipient and not name.endswith('.age'):
            return [Line('WARN', 'backup', f'newest {name} is not encrypted but '
                                            'BACKUP_ENCRYPTION_RECIPIENT is set')]
        return [Line('OK', 'backup', f'newest {name}, {hours} h old')]

    # (c) jobs
    def jobs(self) -> list[Line]:
        result = self.run_cmd([self.python, '-m', 'flask', '--app', 'wsgi', 'jobs', 'list',
                               '--limit', str(JOBS_LIMIT)], cwd=self.root, env=dict(self.environ))
        if result.returncode != 0:
            return [Line('WARN', 'daily_prices', 'could not read the jobs (flask jobs list '
                                                 f'exited {result.returncode})')]
        rows = parse_jobs(result.stdout)
        if rows is None:
            return [Line('WARN', 'daily_prices', 'could not parse flask jobs list')]
        now = self.now().replace(tzinfo=None)
        lines = []
        done = [r for r in rows if r.kind == 'daily_prices' and r.status == 'success']
        if not done:
            lines.append(Line('FAIL', 'daily_prices',
                              f'no successful run in the last {JOBS_LIMIT} jobs'))
        else:
            finished = max(r.finished for r in done)
            age = now - finished
            hours = int(age.total_seconds() // 3600)
            stamp = finished.strftime(JOB_TIME)
            if age > timedelta(hours=DAILY_MAX_HOURS):
                lines.append(Line('FAIL', 'daily_prices', f'last success {stamp} UTC ({hours} h '
                                                          f'ago, limit {DAILY_MAX_HOURS} h)'))
            else:
                lines.append(Line('OK', 'daily_prices',
                                  f'last success {stamp} UTC ({hours} h ago)'))
        stuck = [r for r in rows if r.status in ('queued', 'running')
                 and now - r.requested >= timedelta(hours=STUCK_HOURS)]
        for row in stuck:
            hours = int((now - row.requested).total_seconds() // 3600)
            lines.append(Line('WARN', f'job {row.id}', f'{row.kind} {row.status} since '
                                                      f'{row.requested.strftime(JOB_TIME)} UTC '
                                                      f'({hours} h)'))
        if not stuck:
            lines.append(Line('OK', 'jobs', f'none queued or running for {STUCK_HOURS} h or more'))
        return lines

    # (d) certificate
    def tls(self) -> list[Line]:
        if not self.opts.cert_host:
            return []
        host, port = self.opts.cert_host
        name = f'tls {host}' if port == 443 else f'tls {host}:{port}'
        try:
            expiry = self.cert_reader(host, port, TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - an invalid or expired certificate too
            return [Line('FAIL', name, f'could not check the certificate ({type(exc).__name__})')]
        days = int((expiry - self.now()).total_seconds() // 86400)
        level = 'FAIL' if days < TLS_FAIL_DAYS else 'WARN' if days < TLS_WARN_DAYS else 'OK'
        return [Line(level, name, f'expires {expiry:%Y-%m-%d} ({days} days)')]

    # (e) service
    def service(self) -> list[Line]:
        name = f'service {self.opts.service}'
        result = self.run_cmd(['systemctl', 'is-active', self.opts.service], cwd=self.root,
                              env=None)
        state = (result.stdout or '').strip().splitlines()
        state = state[0] if state and re.fullmatch(r'[a-z-]+', state[0]) else 'not active'
        if result.returncode == 127:
            return [Line('WARN', name, 'systemctl is not available')]
        if result.returncode == 0 and state == 'active':
            return [Line('OK', name, 'active')]
        return [Line('FAIL', name, f'{state} (systemctl is-active exited {result.returncode})')]

    # (f) health
    def health(self) -> list[Line]:
        if not self.opts.url:
            return []
        try:
            status = self.fetch(self.opts.url + HEALTH_PATH, TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - the URL is never printed
            return [Line('FAIL', 'health', f'no answer ({type(exc).__name__})')]
        level = 'OK' if status == 200 else 'FAIL'
        return [Line(level, 'health', f'GET {HEALTH_PATH} answered {status}')]


class JobRow(NamedTuple):
    id: str
    kind: str
    status: str
    requested: Optional[datetime]
    finished: Optional[datetime]


def parse_jobs(stdout: str) -> Optional[list[JobRow]]:
    """The rows of `flask jobs list` (app/cli/jobs.py), or None when the output is not that
    table. Only the fields the checks use are parsed; the message is never read."""
    text = (stdout or '').strip()
    if text == 'No jobs.':
        return []
    lines = text.splitlines()
    if not lines or lines[0].strip() != JOBS_HEADER:
        return None
    rows = []
    try:
        for line in lines[1:]:
            fields = line.split('  ')
            if len(fields) < 5:
                return None
            job_id, kind, status = (f.strip() for f in fields[:3])
            requested = finished = None
            if status in ('queued', 'running'):
                requested = datetime.strptime(fields[3].strip(), JOB_TIME)
            if status == 'success':
                finished = datetime.strptime(fields[4].strip(), JOB_TIME)
            rows.append(JobRow(job_id, kind, status, requested, finished))
    except ValueError:
        return None
    return rows


def run_checks(checks: Checks) -> list[Line]:
    return checks.all()


# --- command line ---------------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='check_host.py',
                                     description='Host checks with optional alerts (F12-e).')
    parser.add_argument('--backup-dir', help='Backups folder (RB_BACKUP_DIR, default '
                                             '~/backups/rbapp).')
    parser.add_argument('--data-dir', action='append', default=[], metavar='DIR',
                        help='Another folder whose filesystem is checked (repeatable).')
    parser.add_argument('--url', help='Base URL of the health check (never printed).')
    parser.add_argument('--cert-host', metavar='HOST[:PORT]',
                        help='Host whose TLS certificate expiry is checked (port 443 by default).')
    parser.add_argument('--service', help='systemd service (RB_SERVICE, default rbapp.service).')
    parser.add_argument('--alert', action='store_true',
                        help='Send every WARN/FAIL line through scripts/alert.py.')
    return parser


def _cert_host(value: Optional[str]) -> Optional[tuple[str, int]]:
    if value is None:
        return None
    host, sep, port = value.rpartition(':')
    if not sep:
        host, port = value, '443'
    if not HOST_RE.match(host or '') or not port.isdigit() or not 0 < int(port) < 65536:
        raise UsageError('--cert-host must be HOST or HOST:PORT.')
    return host, int(port)


def _options(argv, environ, default_backup_dir: Path):
    opts = build_parser().parse_args(argv)
    url = (opts.url or '').strip()
    if url and not re.match(r'^https?://[^\s/]+', url, re.IGNORECASE):
        raise UsageError('--url must start with http:// or https://')
    opts.url = url.rstrip('/')
    opts.cert_host = _cert_host(opts.cert_host)
    opts.service = opts.service or environ.get('RB_SERVICE') or DEFAULT_SERVICE
    if not SERVICE_RE.match(opts.service):
        raise UsageError('--service is not a valid unit name.')
    folder = opts.backup_dir or environ.get('RB_BACKUP_DIR') or str(default_backup_dir)
    opts.backup_dir = str(Path(folder).expanduser().absolute())
    return opts


def send_alerts(lines: list[Line], *, environ, sender, now, hostname, out, err) -> bool:
    """Every WARN/FAIL line once through alert.deliver(); False when one could not be delivered."""
    delivered = True
    for line in lines:
        if line.level == 'OK':
            continue
        result = alert.deliver(f'check_host: {line.level} {line.name}', line.text(),
                               line.level.lower(), key=f'check_host {line.level} {line.name}',
                               environ=environ, sender=sender, now=now, host=hostname, err=err)
        if result.status == 'sent':
            note = 'sent'
        elif result.status == 'duplicate':
            note = f'skipped (sent less than {result.error} min ago)'
        elif result.status == 'off':
            note = 'not sent (ALERT_WEBHOOK_URL is not set)'
        else:
            note = f'FAILED ({result.error})'
            delivered = False
        print(f'Alert {line.name}: {note}', file=out)
    return delivered


def main(argv=None, *, runner: Optional[Callable] = None, root: Optional[Path] = None,
         environ=None, out=None, err=None, now=None, disk_usage: Optional[Callable] = None,
         cert_reader: Optional[Callable] = None, fetch: Optional[Callable] = None,
         sender: Optional[Callable] = None, python: str = sys.executable,
         hostname: Optional[str] = None) -> int:
    out = out or sys.stdout
    err = err or sys.stderr
    environ = os.environ if environ is None else environ
    root = Path(root) if root is not None else _SCRIPTS.parent
    now = now or (lambda: datetime.now(timezone.utc))
    try:
        opts = _options(sys.argv[1:] if argv is None else argv, environ,
                        Path.home() / 'backups' / 'rbapp')
    except UsageError as exc:
        print(f'Error: {exc}', file=err)
        return 2
    try:
        checks = Checks(opts, runner=runner or SubprocessRunner(), root=root, environ=environ,
                        now=now, disk_usage=disk_usage or shutil.disk_usage,
                        cert_reader=cert_reader or cert_expiry, fetch=fetch or http_status,
                        python=python)
        lines = run_checks(checks)
        for line in lines:
            print(line.text(), file=out)
        delivered = True
        if opts.alert:
            delivered = send_alerts(lines, environ=environ, sender=sender, now=now,
                                    hostname=hostname, out=out, err=err)
        fails = sum(line.level == 'FAIL' for line in lines)
        warns = sum(line.level == 'WARN' for line in lines)
        print(f'Result: {fails} FAIL, {warns} WARN', file=out)
    except Exception as exc:  # noqa: BLE001 - exit 3, the unit's OnFailure= alerts
        print(f'FAILED: check_host crashed ({type(exc).__name__}).', file=out)
        return 3
    if not delivered:
        return 3
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
