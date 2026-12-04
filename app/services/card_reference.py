"""Reference snapshots of the card guard (F13-i G3, owner decision 2026-12-03).

Two community databases, independent of Riot's gallery, are fetched by a weekly timer
(`flask cards reference refresh`, `docs/systemd/riftbound-reference-refresh.*`) into two files
under REFERENCE_DIR: `dotgg.json` (the dotgg / riftbound.gg bulk API, one request) and
`piltover.json` (Piltover Archive's `/cards?page=N` pages). The Riot sync never calls these
sites: it only reads the files (`load_snapshot`), so a site that is down, slow or changed can
never block a sync. Records and the id mapping: `app/services/card_reference_sources.py`.

Politeness: an identifying User-Agent (REFERENCE_USER_AGENT), robots.txt of each host read
before anything else (a disallowed path is never fetched), one request per second, a timeout,
no redirect followed, no cookie kept or sent, no credential, at most PILTOVER_MAX_PAGES pages,
and a 429 / 503 (or any other non-200 answer) stops that source at once: no retry. A failing
source keeps its previous snapshot untouched; snapshots are written atomically.
"""
from __future__ import annotations

import http.cookiejar
import json
import os
import tempfile
import time
import urllib.robotparser
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlsplit

import requests
from flask import current_app

from app.services import card_reference_sources as sources
from app.utils import clock

SOURCES = ('dotgg', 'piltover')
DOTGG_URL = 'https://api.dotgg.gg/cgfw/getcards?game=riftbound'
PILTOVER_URL = 'https://piltoverarchive.com/cards?page={page}'
REQUEST_INTERVAL = 1.0            # seconds between two requests of a run
TIMEOUT = 30                      # seconds per request
PILTOVER_MAX_PAGES = 60
STALE_AFTER = timedelta(days=30)


class SourceFailed(Exception):
    """A source could not be refreshed; the message is safe to print."""


@dataclass
class Fetched:
    """The records of one source and how they were fetched."""
    cards: list
    read: int
    dropped: object               # collections.Counter of drop reasons
    pages: int = 1
    note: Optional[str] = None


def new_session(user_agent: str) -> requests.Session:
    """A session that identifies itself and never keeps a cookie (so never sends one), and
    ignores the environment (no .netrc credentials)."""
    session = requests.Session()
    session.trust_env = False
    session.headers.update({'User-Agent': user_agent,
                            'Accept': 'application/json, text/html;q=0.9'})
    session.cookies.set_policy(http.cookiejar.DefaultCookiePolicy(allowed_domains=[]))
    return session


def _pause(seconds: float) -> None:
    time.sleep(seconds)


class _Polite:
    """One request per REQUEST_INTERVAL; robots.txt of the host is read first."""

    def __init__(self, session, sleep: Callable[[float], None]):
        self.session, self.sleep, self.sent = session, sleep, 0
        self.robots: dict[str, urllib.robotparser.RobotFileParser] = {}

    def _get(self, url: str):
        if self.sent:
            self.sleep(REQUEST_INTERVAL)
        self.sent += 1
        host = urlsplit(url).hostname
        try:
            return self.session.get(url, timeout=TIMEOUT, allow_redirects=False)
        except requests.RequestException as err:
            raise SourceFailed(f'{host} could not be reached ({type(err).__name__})') from None

    def _robots(self, url: str) -> urllib.robotparser.RobotFileParser:
        parts = urlsplit(url)
        if parts.hostname not in self.robots:
            answer = self._get(f'{parts.scheme}://{parts.netloc}/robots.txt')
            rules = urllib.robotparser.RobotFileParser()
            status = answer.status_code
            if status == 200:
                rules.parse(answer.text.splitlines())
            elif 400 <= status < 500 and status not in (401, 403, 429):
                rules.parse([])                     # 404 and the like: no rules
            else:                                   # 401 / 403 / 429 / 5xx / a redirect
                raise SourceFailed(f'robots.txt of {parts.hostname} answered {status}: '
                                   'not fetched')
            self.robots[parts.hostname] = rules
        return self.robots[parts.hostname]

    def get(self, url: str):
        """The 200 answer of `url`, or SourceFailed (robots.txt refusal, any other status)."""
        parts = urlsplit(url)
        agent = self.session.headers.get('User-Agent', '')
        if not self._robots(url).can_fetch(agent, url):
            path = parts.path + (f'?{parts.query}' if parts.query else '')
            raise SourceFailed(f'robots.txt of {parts.hostname} disallows {path}: not fetched')
        answer = self._get(url)
        if answer.status_code in (429, 503):
            raise SourceFailed(f'{parts.hostname} answered {answer.status_code}: '
                               'stopped without retrying')
        if answer.status_code != 200:
            raise SourceFailed(f'{parts.hostname} answered {answer.status_code}')
        return answer


def fetch_dotgg(session, sleep: Callable[[float], None] = time.sleep) -> Fetched:
    """The dotgg bulk API: robots.txt, then one request."""
    answer = _Polite(session, sleep).get(DOTGG_URL)
    try:
        parsed = sources.parse_dotgg(answer.text)
    except sources.SourceFormatError:
        raise SourceFailed('the answer of api.dotgg.gg is not in the expected format') from None
    if not parsed.cards:
        raise SourceFailed('no card could be read from api.dotgg.gg')
    return Fetched(parsed.cards, parsed.read, parsed.dropped)


def fetch_piltover(session, sleep: Callable[[float], None] = time.sleep,
                   max_pages: Optional[int] = None) -> Fetched:
    """Piltover Archive: robots.txt, then `/cards?page=1..N` until a page without cards, the
    last page (`hasNext` false) or `max_pages` (PILTOVER_MAX_PAGES)."""
    max_pages = max_pages or PILTOVER_MAX_PAGES
    polite, variants, pages, note = _Polite(session, sleep), [], 0, None
    for page in range(1, max_pages + 1):
        answer = polite.get(PILTOVER_URL.format(page=page))
        try:
            found = sources.parse_piltover_page(answer.text)
        except sources.SourceFormatError:
            raise SourceFailed(f'page {page} of piltoverarchive.com is not in the expected '
                               'format') from None
        if not found.variants:
            break
        variants += found.variants
        pages = page
        if found.has_next is False:
            break
    else:
        note = f'stopped at the page limit ({max_pages} pages)'
    parsed = sources.collect(variants, sources.normalise_piltover)
    if not parsed.cards:
        raise SourceFailed('no card could be read from piltoverarchive.com')
    return Fetched(parsed.cards, parsed.read, parsed.dropped, pages, note)


FETCHERS = {'dotgg': fetch_dotgg, 'piltover': fetch_piltover}


# --- snapshot files ---------------------------------------------------------------------

@dataclass
class Snapshot:
    source: str
    fetched_at: datetime          # naive UTC, like clock.utcnow()
    count: int
    dropped: int
    cards: list = field(repr=False)
    now: Optional[datetime] = field(default=None, repr=False)

    def _age(self) -> timedelta:
        return max((self.now or clock.utcnow()) - self.fetched_at, timedelta(0))

    @property
    def age_days(self) -> int:
        return self._age().days

    @property
    def stale(self) -> bool:
        return self._age() > STALE_AFTER

    @property
    def fetched_at_iso(self) -> str:
        return _iso(self.fetched_at)

    def info(self) -> dict:
        """The overview's view of a snapshot."""
        return {'fetched_at': self.fetched_at_iso, 'count': self.count,
                'age_days': self.age_days, 'stale': self.stale}


def _iso(moment: datetime) -> str:
    return moment.replace(tzinfo=timezone.utc).isoformat(timespec='seconds')


def reference_root() -> Path:
    return Path(current_app.config['REFERENCE_DIR'])


def snapshot_path(name: str, root=None) -> Path:
    if name not in SOURCES:
        raise ValueError(f'unknown reference source: {name!r}')
    return Path(root if root is not None else reference_root()) / f'{name}.json'


def write_snapshot(name: str, parsed, root=None, now: Optional[datetime] = None) -> Path:
    """Write `<name>.json` atomically (temp file in the same folder, then os.replace): a
    reader sees the old file or the new one, never half of one; a failure leaves the old."""
    path = snapshot_path(name, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    dropped = parsed.dropped
    body = {'source': name, 'fetched_at': _iso(now or clock.utcnow()),
            'count': len(parsed.cards),
            'dropped': sum(dropped.values()) if hasattr(dropped, 'values') else int(dropped),
            'cards': parsed.cards}
    head = json.dumps({key: body[key] for key in ('source', 'fetched_at', 'count', 'dropped')})
    text = (head[:-1] + ', "cards": [\n'          # one card per line: easy to read and grep
            + ',\n'.join(json.dumps(card, ensure_ascii=False) for card in body['cards'])
            + '\n]}\n')
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=f'.{name}.', suffix='.tmp')
    try:
        with os.fdopen(handle, 'w', encoding='utf-8') as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(temp, 0o644)
        os.replace(temp, path)
    except BaseException:
        if os.path.exists(temp):
            os.unlink(temp)
        raise
    return path


def load_snapshot(name: str, root=None, now: Optional[datetime] = None) -> Optional[Snapshot]:
    """The snapshot `name`, or None when it is missing, unreadable or not in the format
    `write_snapshot` writes. Never raises for a file problem (an unknown name is a ValueError)."""
    path = snapshot_path(name, root)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        fetched_at = datetime.fromisoformat(data['fetched_at'])
        cards, count, dropped = data['cards'], data['count'], data['dropped']
    except (OSError, ValueError, TypeError, KeyError):
        return None
    if (data.get('source') != name or fetched_at.tzinfo is None
            or not isinstance(cards, list) or not all(isinstance(c, dict) for c in cards)
            or type(count) is not int or count != len(cards) or type(dropped) is not int):
        return None
    fetched_at = fetched_at.astimezone(timezone.utc).replace(tzinfo=None)
    return Snapshot(name, fetched_at, count, dropped, cards, now)


def load_references(root=None, now: Optional[datetime] = None):
    """`(status, references)` for the cross-check (F13-i G4): `('ok', References)` when both
    snapshots load and neither is older than 30 days at `now` (default: the clock), else
    `('none', None)` (one missing or unreadable) or `('stale', None)`. Files only."""
    from app.services.card_reference_check import References
    if now is not None and now.tzinfo is not None:
        now = now.astimezone(timezone.utc).replace(tzinfo=None)
    snapshots = [load_snapshot(name, root, now) for name in SOURCES]
    if any(snap is None for snap in snapshots):
        return 'none', None
    if any(snap.stale for snap in snapshots):
        return 'stale', None
    return 'ok', References(*snapshots)


def overview(root=None) -> dict:
    """`{dotgg: info | None, piltover: info | None}` for GET /admin/overview: files only."""
    snapshots = {name: load_snapshot(name, root) for name in SOURCES}
    return {name: (snap.info() if snap else None) for name, snap in snapshots.items()}


# --- the refresh ------------------------------------------------------------------------

@dataclass
class Outcome:
    source: str
    fetched: Optional[Fetched] = None
    path: Optional[Path] = None
    error: Optional[str] = None
    previous: Optional[Snapshot] = None

    @property
    def ok(self) -> bool:
        return self.error is None


def refresh(names, *, dry_run: bool = False, root=None, user_agent: Optional[str] = None,
            sleep: Optional[Callable[[float], None]] = None) -> list[Outcome]:
    """Fetch each source in `names` and write its snapshot (not with `dry_run`). A source
    that fails keeps its previous file. One session for the run, closed at the end."""
    agent = user_agent or current_app.config['REFERENCE_USER_AGENT']
    pause = sleep or _pause
    outcomes = []
    session = new_session(agent)
    try:
        for name in names:
            outcome = Outcome(name)
            try:
                outcome.fetched = FETCHERS[name](session, sleep=pause)
            except SourceFailed as err:
                outcome.error = str(err)
                outcome.previous = load_snapshot(name, root)
            else:
                if not dry_run:
                    try:
                        outcome.path = write_snapshot(name, outcome.fetched, root)
                    except OSError as err:          # the class only: no path in the output
                        outcome.error = ('the snapshot could not be written '
                                         f'({type(err).__name__})')
                        outcome.previous = load_snapshot(name, root)
            outcomes.append(outcome)
    finally:
        session.close()
    return outcomes
