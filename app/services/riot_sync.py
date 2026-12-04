"""Riot sync engine (F13-c): diff, auto-apply vs approval, `riot_sync` job.

One run keeps the catalog in line with the official Riot gallery: it always
inserts new cards, and for stored cards it applies differences by itself
around a release (pre-release and the 14 days after) while differences found
in the `monthly` (or `none`) window wait in `rbcardchanges` for the admin
(F13-g). One DB transaction per set: a set that fails rolls back only itself.

After each set, the sanity checks of `card_sanity` (F13-i G2) run over the set's
stored cards and add `warnings` to its summary: they only report, never change a
card and never fail a sync (`_attach_warnings`).

A rejected value is a lock (F13-i G1, owner decision 2026-12-02): a field whose
gallery value an admin rejected (in the review, or by editing the card, which
rejects the replaced value) is neither applied nor proposed in any window; see
`_locked_fields`.

The gallery is cross-checked against two reference snapshots (F13-i G4, owner decisions
2026-12-02/04; `card_reference_check`), read from their files only (never the sites), and
only when both load and neither is stale: a gallery value that contradicts the value both
references agree on is held (neither applied nor proposed, in any window), and a stored value
that differs from it gets one pending change with the reference value (never applied here),
also right after a card is inserted. See `_reference_lookup`, `_held_fields`,
`_propose_reference`. The check never fails a sync.

Bans are never written here (D-F2-2, D-F13-10): they live in `rbcardbans`
(`flask bans`); the legacy `rbcar_banned` column was dropped in F11-f.
"""
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select

from app import db
from app.jobs.registry import JobFailed
from app.models.audit import RbAdminAudit  # noqa: F401  (re-exported for tests)
from app.models.card import RbCard
from app.models.card_change import RbCardChange, SYNCED_FIELDS
from app.models.set import RbSet
from app.services import audit as audit_service
from app.services import card_reference, card_reference_check, card_sanity
from app.services.card_images import card_image_path
from app.services.riot_scraper import (
    _download_image,
    _fetch_gallery_json,
    _get_session,
    _parse_card,
    GALLERY_URL,
    normalise_type,
)
from app.utils import clock

logger = logging.getLogger(__name__)

MADRID = ZoneInfo('Europe/Madrid')

ACTIVE_WINDOWS = ('pre_release', 'post_release')


class GalleryError(Exception):
    """The gallery page could not be fetched or parsed (message has no URL)."""


UNPARSED_IDS_MAX = 10


def fetch_gallery() -> dict:
    """One GET of the `en-us` gallery; parsed cards, set codes, skipped items (S1).

    An item is skipped only when it has no recognisable set (`riot_scraper.card_key`)
    or names a card an earlier item already gave; it is counted in `unparsed` and its
    gallery id (when it has one) listed in `unparsed_ids`, at most `UNPARSED_IDS_MAX`.
    """
    session = _get_session()
    try:
        items = _fetch_gallery_json(session)
    except Exception as error:
        raise GalleryError(f'gallery fetch failed: {error}') from None
    cards, unparsed, unparsed_ids, codes, seen = [], 0, [], [], set()
    for raw in items:
        parsed = _parse_card(raw)
        key = None if parsed is None else (parsed['rbcar_rbset_id'], parsed['rbcar_id'])
        if key is None or key in seen:
            if key is not None:
                logger.warning('Duplicate gallery card %s-%s: %r', *key, raw.get('id'))
            unparsed += 1
            raw_id = raw.get('id')
            if raw_id and isinstance(raw_id, str) and len(unparsed_ids) < UNPARSED_IDS_MAX:
                unparsed_ids.append(raw_id)
            continue
        seen.add(key)
        cards.append(parsed)
        if parsed['rbcar_rbset_id'] not in codes:
            codes.append(parsed['rbcar_rbset_id'])
    return {'cards': cards, 'set_codes': sorted(codes), 'unparsed': unparsed,
            'unparsed_ids': unparsed_ids}


def today_madrid(now: datetime) -> date:
    """The Europe/Madrid local date of `now` (naive datetimes read as UTC)."""
    return now_madrid(now).date()


def now_madrid(now: datetime | None = None) -> datetime:
    """`now` (default: current UTC) as an aware Europe/Madrid datetime."""
    if now is None:
        now = clock.utcnow()
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(MADRID)


def _slot_due(window: str, day: date, slot: str) -> bool:
    """Whether S1 runs a set in `window` at `slot` on `day`."""
    if slot == 'am':
        return window in ACTIVE_WINDOWS or (window == 'monthly' and day.day == 1)
    return window == 'pre_release'


def due_sets(sets: list, slot: str, today: date) -> list:
    """`[(set_id, window)]` due at `slot` on `today` (S1, D-F13-5)."""
    return [(set_id, window_for(release_date, today))
            for set_id, release_date in sets
            for window in [window_for(release_date, today)]
            if _slot_due(window, today, slot)]


def next_run(release_date: date | None, now_local: datetime) -> datetime | None:
    """The next 08:00/14:00 Europe/Madrid run covering the set (S2)."""
    if now_local.tzinfo is None:
        now_local = now_local.replace(tzinfo=MADRID)
    day = now_local.date()
    for offset in range(0, 400):
        current = day + timedelta(days=offset)
        for hour, slot in ((8, 'am'), (14, 'pm')):
            candidate = datetime(current.year, current.month, current.day,
                                 hour, 0, tzinfo=MADRID)
            if candidate <= now_local:
                continue
            if _slot_due(window_for(release_date, current), current, slot):
                return candidate
    return None


def window_for(release_date: date | None, today: date) -> str:
    """Which sync window a set with `release_date` is in on `today` (S2, D-F13-19)."""
    if release_date is None:
        return 'monthly'
    before = (release_date - today).days
    if before > 21:
        return 'none'
    if before >= 1:
        return 'pre_release'
    if before >= -13:
        return 'post_release'
    return 'monthly'


def _as_text(value):
    if value is None:
        return None
    return value if isinstance(value, str) else str(value)


def _same(stored, gallery):
    """Stored vs gallery equality: numbers as ints, NULL and empty text as equal."""
    if stored is None or gallery is None:
        return (stored or '') == (gallery or '')
    return stored == gallery


def card_number(card_id: str | None) -> int | None:
    """The leading digits of a card id: '69a' -> 69, '189s' -> 189, 't04' -> None.

    Runes ('r01') and special prints ('sp1') have no number either, so the S15
    Showcase rule of `gallery_value` never touches them: they keep the gallery rarity.
    """
    match = re.match(r'(\d+)', card_id or '')
    return int(match.group(1)) if match else None


def is_legend(card_type: str | None) -> bool:
    """Whether a stored or gallery type names a Legend card."""
    return normalise_type(card_type) == 'Legend'


def _url_key(url: str) -> tuple:
    """An image URL without its query string and fragment (S16)."""
    parts = urlsplit(url)
    return parts.scheme, parts.netloc, parts.path


def gallery_value(field: str, stored, gallery, *, card_id: str, ncard: int | None,
                  legend: bool):
    """The gallery value the sync compares with (and writes over) `stored`.

    Owner feedback 2026-10-29; returning `stored` itself means "no change":
    - S12 name: only Legends have the name split from its tag, so a non-Legend
      stored "Ahri, Alluring" and a gallery "Ahri" are the same card name.
    - S13 type: "Champion Legend" is "Legend".
    - S15 rarity (only when the set has a card count `ncard`): a card numbered
      above it is Showcase; at or below it a gallery "Showcase" never replaces
      the stored rarity (a card with no stored rarity keeps the gallery's).
    - S16 image URL: the query string and the fragment are not a change.
    `riot_recheck` re-runs the same function over the pending proposals.
    """
    if field == 'rbcar_type':
        return normalise_type(gallery)
    if field == 'rbcar_name' and not legend and stored and gallery \
            and stored.startswith(f'{gallery}, '):
        return stored
    if field == 'rbcar_rarity' and ncard is not None:
        number = card_number(card_id)
        if number is not None and number > ncard:
            return 'Showcase'
        if number is not None and gallery == 'Showcase' and stored:
            return stored
    if field == 'image_url' and stored and gallery and _url_key(stored) == _url_key(gallery):
        return stored
    return gallery


def _error_message(error: BaseException) -> str:
    """`<ExceptionClass>: <first line>` (F13-R3, same shape as M-c)."""
    return f'{type(error).__name__}: {str(error).splitlines()[0] if str(error) else ""}'


def sync(set_codes: list[str] | None = None, trigger: str = 'manual',
         now: datetime | None = None, job_id: int | None = None) -> dict:
    """Run one sync over the gallery (S3-S7). Raises `JobFailed` on gallery failure."""
    moment = now or clock.utcnow()
    today = today_madrid(moment)
    try:
        gallery = fetch_gallery()
    except GalleryError as error:
        raise JobFailed(str(error)) from None

    known = {row[0] for row in db.session.query(RbSet.rbset_id).all()}
    wanted = list(set_codes) if set_codes is not None else list(gallery['set_codes'])
    unknown = [code for code in wanted
               if code not in known and code not in gallery['set_codes']]
    if unknown:
        raise JobFailed(f'riot_sync: unknown set(s): {", ".join(sorted(unknown))}')

    by_set: dict[str, list[dict]] = {}
    for card in gallery['cards']:
        by_set.setdefault(card['rbcar_rbset_id'], []).append(card)

    reference, refs, reference_error = _load_references(moment)
    session = _get_session()
    result = {'trigger': trigger, 'today': today.isoformat(),
              'gallery': {'cards': len(gallery['cards']),
                          'unparsed': gallery['unparsed'],
                          'unparsed_ids': gallery.get('unparsed_ids', []),
                          'set_codes': gallery['set_codes']},
              'placeholder_sets': [], 'sets': [], 'locked': 0}
    for set_id in wanted:
        summary, created = _sync_set(set_id, by_set.get(set_id, []), today, session,
                                     trigger, job_id, moment, refs)
        if created:
            result['placeholder_sets'].append(set_id)
        result['sets'].append(summary)
    result['locked'] = sum(summary['locked'] for summary in result['sets'])
    result['warnings_total'] = sum(summary['warnings_total'] for summary in result['sets'])
    result['warnings_error'] = sum(summary['warnings_error'] for summary in result['sets'])
    result['reference'] = reference
    for key in REFERENCE_COUNTERS:
        result[key] = sum(summary[key] for summary in result['sets'])
    result['reference_error'] += reference_error
    db.session.commit()
    return result


# Counters of the reference cross-check (F13-i G4), per set and in total:
# held_by_reference: gallery fields held; reference_proposed: pending rows created or set to
# the reference value; reference_checked: cards both snapshots carry; reference_skipped: cards
# missing from one or both, plus cards whose snapshots disagree on a field (that field is not
# checked); reference_error: checks that failed (the card is synced as without references).
REFERENCE_COUNTERS = ('held_by_reference', 'reference_proposed', 'reference_checked',
                      'reference_skipped', 'reference_error')


def _empty_summary(set_id: str, window: str) -> dict:
    return {'set_id': set_id, 'window': window, 'inserted': 0, 'applied': 0,
            'proposed': 0, 'unchanged': 0, 'locked': 0, 'missing_from_gallery': 0,
            'images': {'downloaded': 0, 'existing': 0, 'failed': 0}, 'error': None,
            'warnings': [], 'warnings_total': 0, 'warnings_error': 0,
            **{key: 0 for key in REFERENCE_COUNTERS}}


def _load_references(moment: datetime):
    """`(status, References | None, errors)`: the snapshots the run checks against (F13-i G4).
    `ok` only when both load and neither is stale at `moment`; never raises."""
    try:
        status, refs = card_reference.load_references(now=moment)
    except Exception:  # noqa: BLE001  (the references must never fail the sync)
        logger.exception('Reference snapshots could not be read')
        return 'none', None, 1
    return status, refs, 0


def _sync_set(set_id: str, cards: list[dict], today: date, session,
              trigger: str, job_id: int | None, moment: datetime,
              refs=None) -> tuple[dict, bool]:
    """Sync one set inside a savepoint; a failure rolls back only this set."""
    summary = _empty_summary(set_id, 'monthly')
    try:
        with db.session.begin_nested():
            created = _process_set(set_id, cards, today, session, summary,
                                   job_id, moment, refs)
    except Exception as error:  # noqa: BLE001  (one set must not kill the run)
        logger.exception('Riot sync failed for set %s', set_id)
        summary['error'] = _error_message(error)
        db.session.rollback()
        return summary, False
    _attach_warnings(set_id, summary)
    return summary, created


# At most this many findings of a set are listed in its summary (all are counted).
WARNINGS_MAX = 20

# The `rbcards` columns the sanity checks read (`card_sanity`).
CHECK_COLUMNS = (RbCard.rbcar_rbset_id, RbCard.rbcar_id, RbCard.rbcar_name,
                 RbCard.rbcar_type, RbCard.rbcar_domain, RbCard.rbcar_energy,
                 RbCard.rbcar_power, RbCard.rbcar_might, RbCard.rbcar_rarity,
                 RbCard.rbcar_tags)


def _cards_to_check(set_id: str) -> list:
    """The stored cards of `set_id` and every printing of their names in other sets (the
    sibling rule compares them), in one SELECT of `CHECK_COLUMNS`."""
    names = select(func.lower(RbCard.rbcar_name)).where(RbCard.rbcar_rbset_id == set_id)
    return (db.session.query(*CHECK_COLUMNS)
            .filter(or_(RbCard.rbcar_rbset_id == set_id,
                        func.lower(RbCard.rbcar_name).in_(names)))
            .all())


def catalog_findings() -> tuple[list, int, dict]:
    """The sanity findings of the whole stored catalog (F13-i G2, admin screens), read
    with one SELECT of `CHECK_COLUMNS`: `(findings, rules that failed, {(set, id): name})`."""
    rows = db.session.query(*CHECK_COLUMNS).all()
    findings, failed = card_sanity.run_checks(card_sanity.views_from_rows(rows))
    names = {(row.rbcar_rbset_id, row.rbcar_id): row.rbcar_name for row in rows}
    return findings, failed, names


def _attach_warnings(set_id: str, summary: dict) -> None:
    """The sanity findings of `set_id` (F13-i G2, after its inserts and applies) as
    `warnings` (at most `WARNINGS_MAX` `{card, rule, message}`) and `warnings_total`.

    Read only, and never raises: a rule that fails, or a failure reading the cards
    (inside its own savepoint), is logged and counted in `warnings_error`.
    """
    try:
        with db.session.begin_nested():
            rows = _cards_to_check(set_id)
        findings, failed = card_sanity.run_checks(card_sanity.views_from_rows(rows))
    except Exception:  # noqa: BLE001  (a check must never fail the sync)
        logger.exception('Card checks failed for set %s', set_id)
        summary['warnings_error'] += 1
        return
    mine = [finding for finding in findings if finding.set_id == set_id]
    summary['warnings'] = [{'card': card_sanity.card_label(f.set_id, f.card_id),
                            'rule': f.rule, 'message': f.message}
                           for f in mine[:WARNINGS_MAX]]
    summary['warnings_total'] = len(mine)
    summary['warnings_error'] += failed


def _process_set(set_id, cards, today, session, summary, job_id, moment,
                 refs=None) -> bool:
    """Process one set; returns True when a placeholder set was created.

    `refs` (F13-i G4): the reference snapshots, or None for no cross-check."""
    created = False
    rs = RbSet.query.get(set_id)
    # The S15 rarity rule uses the card count the owner set; a count this run
    # fills in (placeholder or NULL) is not one.
    ncard = rs.rbset_ncard if rs is not None else None
    if rs is None:
        rs = RbSet(rbset_id=set_id, rbset_name=set_id,
                   rbset_ncard=len(cards), rbset_outdat=None)
        db.session.add(rs)
        db.session.flush()
        created = True
        audit_service.record('set.create', 'set', set_id,
                             {'name': set_id, 'release_date': None},
                             actor=audit_service.SYSTEM)
    elif rs.rbset_ncard is None:
        rs.rbset_ncard = len(cards)
    window = window_for(rs.rbset_outdat, today)
    summary['window'] = window

    stored = {c.rbcar_id: c for c in
              RbCard.query.filter_by(rbcar_rbset_id=set_id).all()}
    seen = set()
    inserted_ids = []
    for parsed in cards:
        card_id = parsed['rbcar_id']
        seen.add(card_id)
        card = stored.get(card_id)
        if card is None:
            card = RbCard(rbcar_rbset_id=set_id, rbcar_id=card_id)
            legend = is_legend(parsed['rbcar_type'])
            for field in SYNCED_FIELDS:
                setattr(card, _column(field),
                        gallery_value(field, None, parsed[field], card_id=card_id,
                                      ncard=ncard, legend=legend))
            db.session.add(card)
            db.session.flush()
            _fetch_image(session, card.image, card.image_url, set_id, summary)
            summary['inserted'] += 1
            inserted_ids.append(card_id)
            lookup = _reference_lookup(set_id, card_id, refs, summary)
            if lookup is not None:
                _propose_reference(card, lookup, summary, job_id, moment)
            continue
        diff = _diff(card, parsed, ncard)
        locked = _locked_fields(card, diff)
        if locked:
            summary['locked'] += len(locked)
            diff = {field: pair for field, pair in diff.items() if field not in locked}
        lookup = _reference_lookup(set_id, card_id, refs, summary)
        if lookup is not None:
            held = _held_fields(diff, lookup, summary)
            if held:
                summary['held_by_reference'] += len(held)
                diff = {field: pair for field, pair in diff.items() if field not in held}
        if not diff:
            summary['unchanged'] += 1
        elif window in ACTIVE_WINDOWS:
            _apply(card, diff)
            summary['applied'] += 1
        else:
            summary['proposed'] += _propose(card, diff, job_id, moment)
        if lookup is not None:
            _propose_reference(card, lookup, summary, job_id, moment)
        # Pending changes keep the stored values; the gallery fills only what
        # the card lacks, so a proposed card still gets a file on disk.
        _fetch_image(session, card.image or parsed.get('image'),
                     card.image_url or parsed.get('image_url'), set_id, summary)
    for card_id in sorted(set(stored) - seen):
        card = stored[card_id]
        _fetch_image(session, card.image, card.image_url, set_id, summary)
    summary['missing_from_gallery'] = len(set(stored) - seen)
    if inserted_ids:
        audit_service.record('riot.insert', 'set', set_id, {'cards': inserted_ids},
                             actor=audit_service.SYSTEM)
    return created


def _fetch_image(session, image, image_url, set_id: str, summary: dict) -> bool:
    """Download `image_url` to the card's file when it is missing on disk (S4).

    Every card of a synced set with an URL comes through here once: inserted,
    unchanged, applied, proposed and missing from the gallery. Counts the
    outcome in `summary['images']`; a card without an URL counts nothing.
    """
    if not image_url:
        return False
    try:
        dest = card_image_path(image, set_id)
    except ValueError:
        summary['images']['failed'] += 1
        return False
    if os.path.exists(dest):
        summary['images']['existing'] += 1
        return True
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if _download_image(session, image_url, dest):
        summary['images']['downloaded'] += 1
        return True
    summary['images']['failed'] += 1
    return False


def _diff(card: RbCard, parsed: dict, ncard: int | None = None) -> dict:
    """`{field: [old, new]}` for every synced field that differs (S5, `gallery_value`)."""
    out = {}
    legend = is_legend(card.rbcar_type) or is_legend(parsed['rbcar_type'])
    for field in SYNCED_FIELDS:
        old = getattr(card, _column(field))
        new = gallery_value(field, old, parsed[field], card_id=card.rbcar_id,
                            ncard=ncard, legend=legend)
        if _same(old, new):
            continue
        out[field] = [old, new]
    return out


def _locked_fields(card: RbCard, diff: dict, same=None) -> set:
    """The fields of `diff` whose gallery value is locked (F13-i G1).

    A field is locked when a `rejected` row of this card and field, newer than its
    latest `approved` row (a newer approval ends the older locks), has the gallery
    value as `new_value`. Only `rejected` rows lock: `pending` and `obsolete` never
    do. Compared like `_propose` (text; numbers as numbers, so '3' is 3; NULL and
    empty text equal), or with `same(field, text, value)` when given (the reference
    proposals compare normalised, F13-i G4). One query, only for a card with differences.
    """
    if not diff:
        return set()
    rows = (db.session.query(RbCardChange.rbchg_field, RbCardChange.rbchg_status,
                             RbCardChange.rbchg_new_value)
            .filter(RbCardChange.rbchg_rbset_id == card.rbcar_rbset_id,
                    RbCardChange.rbchg_rbcar_id == card.rbcar_id,
                    RbCardChange.rbchg_field.in_(list(diff)),
                    RbCardChange.rbchg_status.in_(('approved', 'rejected')))
            .order_by(RbCardChange.rbchg_id).all())
    rejected: dict[str, list] = {}
    for field, status, value in rows:  # oldest first: an approval clears the older ones
        if status == 'approved':
            rejected[field] = []
        else:
            rejected.setdefault(field, []).append(value)
    same = same or _same_value
    return {field for field, values in rejected.items()
            if any(same(field, text, diff[field][1]) for text in values)}


def _same_value(field: str, text: str | None, value) -> bool:
    """A change row's text against a gallery value (numbers as ints)."""
    try:
        return _same(_from_text(field, text), _from_text(field, _as_text(value)))
    except ValueError:
        return False


def _apply(card: RbCard, diff: dict):
    """Apply every difference at once (S5); the caller fetches a missing image."""
    for field, (_, new) in diff.items():
        setattr(card, _column(field), new)
    audit_service.record('riot.apply', 'card',
                         f'{card.rbcar_rbset_id}-{card.rbcar_id}',
                         {'fields': diff}, actor=audit_service.SYSTEM)


def _propose(card: RbCard, diff: dict, job_id: int | None, moment: datetime) -> int:
    """Create or refresh one `pending` row per field (S5, D-F13-7)."""
    count = 0
    for field, (old, new) in diff.items():
        if _propose_field(card, field, old, new, job_id, moment):
            count += 1
    return count


def _propose_field(card: RbCard, field: str, old, new, job_id: int | None,
                   moment: datetime, *, same_pending=None) -> bool:
    """Create or refresh the one `pending` row of `field`; True when a row was written.

    A pending row of the field is refreshed to `new`. No row when the latest `rejected` row of
    the field has `new` as its value. With `same_pending(text, new)` (the reference proposals,
    F13-i G4) a pending row that already holds the value is left as it is, and the rejected
    rows are not read: the caller has left out the locked values (`reference_proposals`).
    """
    existing = (RbCardChange.query
                .filter_by(rbchg_rbset_id=card.rbcar_rbset_id,
                           rbchg_rbcar_id=card.rbcar_id,
                           rbchg_field=field, rbchg_status='pending')
                .one_or_none())
    if existing is not None:
        if same_pending is not None and same_pending(existing.rbchg_new_value, new):
            return False
        existing.rbchg_new_value = _as_text(new)
        existing.rbchg_detected_at = moment
        existing.rbchg_job_id = job_id
        return True
    if same_pending is None:
        latest_rejected = (RbCardChange.query
                           .filter_by(rbchg_rbset_id=card.rbcar_rbset_id,
                                      rbchg_rbcar_id=card.rbcar_id,
                                      rbchg_field=field, rbchg_status='rejected')
                           .order_by(RbCardChange.rbchg_id.desc()).first())
        if latest_rejected is not None and latest_rejected.rbchg_new_value == _as_text(new):
            return False
    db.session.add(RbCardChange(
        rbchg_rbset_id=card.rbcar_rbset_id, rbchg_rbcar_id=card.rbcar_id,
        rbchg_field=field, rbchg_old_value=_as_text(old),
        rbchg_new_value=_as_text(new), rbchg_status='pending',
        rbchg_job_id=job_id, rbchg_detected_at=moment))
    return True


# --- reference cross-check (F13-i G4) -----------------------------------------------------

def _reference_lookup(set_id: str, card_id: str, refs, summary: dict):
    """The agreed reference values of a card (`card_reference_check.Lookup` with status
    `both`), or None: no references, a copy (never compared), a card not in both snapshots
    (counted skipped) or a failing lookup (counted as an error). Never raises."""
    if refs is None or card_reference_check.is_copy(set_id):
        return None
    try:
        lookup = refs.lookup(set_id, card_id)
    except Exception:  # noqa: BLE001  (a check must never fail the sync)
        logger.exception('Reference check failed for %s-%s', set_id, card_id)
        summary['reference_error'] += 1
        return None
    if lookup.status != 'both':
        summary['reference_skipped'] += 1
        return None
    summary['reference_checked'] += 1
    if lookup.disagree:
        summary['reference_skipped'] += 1
    return lookup


def _held_fields(diff: dict, lookup, summary: dict) -> set:
    """The fields of `diff` whose gallery value contradicts the agreed reference value. Never
    raises: a failure is logged, counted in `reference_error` and holds nothing."""
    held = set()
    try:
        for column, (_, new) in diff.items():
            name = card_reference_check.FIELD_OF_COLUMN.get(column)
            if name in lookup.values and not card_reference_check.same(
                    name, new, lookup.values[name]):
                held.add(column)
    except Exception:  # noqa: BLE001  (a check must never fail the sync)
        logger.exception('Reference hold failed')
        summary['reference_error'] += 1
        return set()
    return held


def _same_reference(column: str, text, value) -> bool:
    return card_reference_check.same(card_reference_check.FIELD_OF_COLUMN[column], text, value)


def reference_proposals(card: RbCard, lookup) -> dict:
    """`{column: [stored, reference]}` of the fields where the agreed reference value differs
    from the stored one (normalised) and is not locked (a `rejected` row of that value newer
    than the field's latest approval: the owner already said no, G1). Read only."""
    wanted = {}
    for name, value in lookup.values.items():
        column = card_reference_check.COLUMNS[name]
        stored = getattr(card, column)
        if not card_reference_check.same(name, stored, value):
            wanted[column] = [stored, value]
    locked = _locked_fields(card, wanted, same=_same_reference)
    return {column: pair for column, pair in wanted.items() if column not in locked}


def _propose_reference(card: RbCard, lookup, summary: dict, job_id, moment) -> None:
    """One pending change per field with the reference value (never applied here), inside its
    own savepoint: a failure is logged, counted in `reference_error` and rolled back alone."""
    try:
        with db.session.begin_nested():
            for column, (stored, value) in reference_proposals(card, lookup).items():
                same = (lambda text, new, column=column: _same_reference(column, text, new))
                if _propose_field(card, column, stored, value, job_id, moment,
                                  same_pending=same):
                    summary['reference_proposed'] += 1
    except Exception:  # noqa: BLE001  (a check must never fail the sync)
        logger.exception('Reference proposal failed for %s-%s', card.rbcar_rbset_id,
                         card.rbcar_id)
        summary['reference_error'] += 1


NUMERIC_FIELDS = ('rbcar_energy', 'rbcar_power', 'rbcar_might')


def _from_text(field: str, text: str | None):
    """A proposal's stored text back to the value the sync compared (numbers as int)."""
    if text is None or field not in NUMERIC_FIELDS:
        return text
    return int(text) if text.strip() else None


def recheck_pending(dry_run: bool = False) -> dict:
    """Mark the pending proposals the sync rules no longer produce as `obsolete` (S17).

    No network: each pending row's `new_value` goes through `gallery_value` (the
    rules the sync applies) against the card as it is stored now, with the set's
    `rbset_ncard`; a row that is no longer a difference becomes `obsolete` with
    `decided_at` = now and `decided_by` NULL (the system decided), plus one
    `riot.recheck` audit row. `dry_run` only counts. The caller commits.
    Returns `{checked, obsolete, pending, by_set_field: {"SET field": n}}`.
    """
    rows = (db.session.query(RbCardChange, RbCard, RbSet.rbset_ncard)
            .join(RbCard, (RbCard.rbcar_rbset_id == RbCardChange.rbchg_rbset_id)
                  & (RbCard.rbcar_id == RbCardChange.rbchg_rbcar_id))
            .outerjoin(RbSet, RbSet.rbset_id == RbCardChange.rbchg_rbset_id)
            .filter(RbCardChange.rbchg_status == 'pending')
            .order_by(RbCardChange.rbchg_id).all())
    moment = clock.utcnow()
    by_set_field: dict[str, int] = {}
    for change, card, ncard in rows:
        field = change.rbchg_field
        stored = getattr(card, _column(field))
        try:
            proposed = _from_text(field, change.rbchg_new_value)
        except ValueError:
            continue  # not a number: leave it to the admin
        new = gallery_value(field, stored, proposed, card_id=card.rbcar_id, ncard=ncard,
                            legend=is_legend(card.rbcar_type))
        if not _same(stored, new):
            continue
        key = f'{change.rbchg_rbset_id} {field}'
        by_set_field[key] = by_set_field.get(key, 0) + 1
        if not dry_run:
            change.rbchg_status = 'obsolete'
            change.rbchg_decided_at = moment
            change.rbchg_decided_by = None
    obsolete = sum(by_set_field.values())
    result = {'checked': len(rows), 'obsolete': obsolete, 'pending': len(rows) - obsolete,
              'by_set_field': dict(sorted(by_set_field.items()))}
    if obsolete and not dry_run:
        audit_service.record('riot.recheck', 'card_change', None, result,
                             actor=audit_service.SYSTEM)
    return result


def _column(field: str) -> str:
    """Synced gallery key to the `RbCard` column (they share the name)."""
    return field


