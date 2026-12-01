"""Alerts (F12-e): post one alert to a webhook, de-duplicated, redacted.

    venv/bin/python scripts/alert.py send --title TITLE --message MESSAGE [--severity warn|fail]

The alert goes to ALERT_WEBHOOK_URL as JSON: Discord-compatible `{"content": ...}` by default,
`{"title", "message", "severity", "host"}` with ALERT_WEBHOOK_FORMAT=generic. Title and message are
redacted (URL passwords, the webhook itself, `rb_live_` keys, `Bearer` tokens, e-mail addresses) and
cut (message 1500 characters, title 200). The same alert is sent again only after
ALERT_DEDUP_MINUTES (default 60; 0 = always), remembered in `<RB_STATE_DIR>/alerts.json` (default
~/.local/state/rbapp). Without ALERT_WEBHOOK_URL the alert is one line on stderr (the journal) and
the exit code is 0, so every caller is silent-safe until the owner sets the webhook.

The webhook URL is never printed or logged. Standard library only (plus scripts/deploy.py for
`redact`); the HTTP POST goes through one injectable sender, so the tests never reach the network.
`deliver()` is the same logic for scripts/check_host.py. Docs: docs/knowledge/ops-runbook.md ->
"Monitoring and alerts (F12-e)". Exit codes: 0 sent, skipped or not configured; 1 delivery failed;
2 bad usage.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import socket
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, NamedTuple, Optional

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from deploy import redact as deploy_redact  # noqa: E402  (URL passwords and known secrets)

SEVERITIES = ('warn', 'fail')
FORMATS = ('discord', 'generic')
TIMEOUT = 10
MESSAGE_MAX, TITLE_MAX = 1500, 200
DEDUP_DEFAULT, DEDUP_MAX = 60, 10080            # minutes
STATE_KEEP_SECONDS = 7 * 24 * 3600
STATE_FILE = 'alerts.json'

_API_KEY = re.compile(r'rb_live_[A-Za-z0-9]+')
_BEARER = re.compile(r'\bbearer\s+\S+', re.IGNORECASE)
_EMAIL = re.compile(r'[A-Za-z0-9_.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+')


class Delivery(NamedTuple):
    status: str         # 'sent' | 'duplicate' | 'off' | 'failed'
    error: str          # the error class (failed) or the problem, else ''


# --- pure helpers ---------------------------------------------------------------------------------

def scrub(text: str, secrets: tuple[str, ...] = ()) -> str:
    """Hide URL passwords, the given secret values, API keys, bearer tokens and e-mail addresses."""
    text = deploy_redact(text, secrets)
    text = _API_KEY.sub('rb_live_[redacted]', text)
    text = _BEARER.sub('Bearer [redacted]', text)
    return _EMAIL.sub('[email]', text)


def cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 3] + '...'


def http_post(url: str, body: bytes, timeout: float) -> int:
    """The real sender: one JSON POST; the status code. Only http(s): urllib would also open
    file:// and others."""
    if not url.lower().startswith(('http://', 'https://')):
        raise ValueError('only http:// and https:// URLs')
    request = urllib.request.Request(url, data=body, method='POST', headers={
        'Content-Type': 'application/json', 'User-Agent': 'rift-manager-alert'})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # nosec B310 - http(s) only, checked above
        return response.status


def _dedup_minutes(environ, err) -> int:
    raw = (environ.get('ALERT_DEDUP_MINUTES') or '').strip()
    if not raw:
        return DEDUP_DEFAULT
    if raw.isdigit() and int(raw) <= DEDUP_MAX:
        return int(raw)
    print(f'WARN: ALERT_DEDUP_MINUTES must be a whole number from 0 to {DEDUP_MAX}: '
          f'{DEDUP_DEFAULT} used.', file=err)
    return DEDUP_DEFAULT


def _format(environ, err) -> str:
    raw = (environ.get('ALERT_WEBHOOK_FORMAT') or '').strip().lower()
    if not raw or raw in FORMATS:
        return raw or 'discord'
    print('WARN: ALERT_WEBHOOK_FORMAT must be discord or generic: discord used.', file=err)
    return 'discord'


def state_dir(environ) -> Path:
    raw = (environ.get('RB_STATE_DIR') or '').strip()
    return Path(raw).expanduser() if raw else Path.home() / '.local' / 'state' / 'rbapp'


def _read_state(folder: Path) -> dict[str, float]:
    """The sent alerts {key: epoch}; anything missing or broken counts as empty."""
    try:
        data = json.loads((folder / STATE_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: float(v) for k, v in data.items()
            if isinstance(k, str) and isinstance(v, (int, float)) and not isinstance(v, bool)}


def _save_state(folder: Path, state: dict[str, float]) -> None:
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp = folder / (STATE_FILE + '.tmp')
    descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
        json.dump(state, handle, sort_keys=True)
    os.replace(temp, folder / STATE_FILE)


def _body(fmt: str, title: str, message: str, severity: str, host: str, when: datetime) -> dict:
    if fmt == 'generic':
        return {'title': title, 'message': message, 'severity': severity, 'host': host}
    stamp = when.strftime('%Y-%m-%d %H:%M:%S')
    return {'content': f'**[{severity.upper()}] {title}**\n{message}\n{host} - {stamp} UTC',
            'allowed_mentions': {'parse': []}}


def short_hostname() -> str:
    return socket.gethostname().split('.')[0]


# --- the alert ------------------------------------------------------------------------------------

def deliver(title: str, message: str, severity: str = 'fail', *, key: Optional[str] = None,
            environ=None, sender: Optional[Callable] = None, now=None,
            host: Optional[str] = None, err=None) -> Delivery:
    """Send one alert (S1). Prints only the stderr lines of S1 (no-webhook line, warnings and
    the delivery failure are the caller's: see `main`)."""
    environ = os.environ if environ is None else environ
    err = err or sys.stderr
    now = now or (lambda: datetime.now(timezone.utc))
    url = (environ.get('ALERT_WEBHOOK_URL') or '').strip()
    secrets = (url,) if url else ()
    title = cut(' '.join(scrub(title, secrets).split()), TITLE_MAX)
    message = cut(scrub(message, secrets), MESSAGE_MAX)
    label = severity.upper()
    if not url:
        print(f"ALERT [{label}] {title}: {' '.join(message.split())} "
              '(ALERT_WEBHOOK_URL is not set: not sent)', file=err)
        return Delivery('off', '')
    if not url.lower().startswith(('http://', 'https://')):
        return Delivery('failed', 'ALERT_WEBHOOK_URL must start with https:// or http://.')
    fmt = _format(environ, err)
    window = _dedup_minutes(environ, err)
    when = now()
    folder = state_dir(environ)
    digest = hashlib.sha256((key if key is not None else f'{severity}\n{title}\n{message}')
                            .encode('utf-8')).hexdigest()
    state = _read_state(folder)
    last = state.get(digest)
    if window and last is not None and when.timestamp() - last < window * 60:
        return Delivery('duplicate', str(window))
    body = json.dumps(_body(fmt, title, message, severity, host or short_hostname(), when))
    try:
        status = (sender or http_post)(url, body.encode('utf-8'), TIMEOUT)
        if not 200 <= int(status) < 300:
            return Delivery('failed', 'HTTPStatus')
    except Exception as exc:  # noqa: BLE001 - any failure is reported by its class only
        return Delivery('failed', type(exc).__name__)
    state = {k: v for k, v in state.items() if when.timestamp() - v < STATE_KEEP_SECONDS}
    state[digest] = when.timestamp()
    try:
        _save_state(folder, state)
    except OSError as exc:
        print(f'WARN: could not save the alert state ({type(exc).__name__}): the next identical '
              'alert is not suppressed.', file=err)
    return Delivery('sent', '')


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='alert.py', description='Send one alert (F12-e).')
    commands = parser.add_subparsers(dest='command', required=True)
    send = commands.add_parser('send', help='Post one alert to ALERT_WEBHOOK_URL.')
    send.add_argument('--title', required=True)
    send.add_argument('--message', required=True)
    send.add_argument('--severity', choices=SEVERITIES, default='fail')
    return parser


def main(argv=None, *, environ=None, sender: Optional[Callable] = None, now=None,
         host: Optional[str] = None, out=None, err=None) -> int:
    out = out or sys.stdout
    err = err or sys.stderr
    opts = build_parser().parse_args(sys.argv[1:] if argv is None else argv)
    result = deliver(opts.title, opts.message, opts.severity, environ=environ, sender=sender,
                     now=now, host=host, err=err)
    if result.status == 'sent':
        print('Alert sent.', file=out)
    elif result.status == 'duplicate':
        print(f'Alert skipped: the same alert was sent less than {result.error} min ago.',
              file=out)
    elif result.status == 'failed':
        if result.error.startswith('ALERT_WEBHOOK_URL'):
            print(f'FAILED: alert not sent: {result.error}', file=err)
        else:
            print(f'FAILED: alert delivery failed ({result.error}).', file=err)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
