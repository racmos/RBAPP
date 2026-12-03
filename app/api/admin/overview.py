"""GET /admin/overview: the first counters of the admin area (F13-R25, S3, F13-e S7).

Two set COUNTs and one SELECT of the cards (F13-i G2: it gives the two card counters
and `card_checks`, the sanity findings of `card_sanity` over the whole catalog, computed
on read), plus one `rbcardchanges` COUNT, the sets list and the latest `riot_sync` job,
then the Cardmarket health of `cardmarket_log.health` (CM-e, five statements): eleven
statements. F13-i G3: `reference`, the two reference snapshots read from REFERENCE_DIR
(`card_reference.overview`: files only, no SQL, no network). Clients ignore unknown keys.
"""
from sqlalchemy import func

from app import db
from app.api.admin import api_admin
from app.api.responses import ok
from app.models.card import RbCard
from app.models.card_change import RbCardChange
from app.models.job import RbJob
from app.models.set import RbSet
from app.services import card_reference, card_sanity, cardmarket_log, riot_sync
from app.utils import clock


@api_admin.get('/overview')
def overview():
    sets = db.session.scalar(db.select(func.count()).select_from(RbSet))
    sets_without_date = db.session.scalar(
        db.select(func.count()).select_from(RbSet).where(RbSet.rbset_outdat.is_(None)))
    card_rows = db.session.query(*riot_sync.CHECK_COLUMNS, RbCard.image).all()
    cards = len(card_rows)
    cards_without_image = sum(1 for row in card_rows if not row.image)
    findings, _ = card_sanity.run_checks(card_sanity.views_from_rows(card_rows))
    pending = db.session.scalar(
        db.select(func.count()).select_from(RbCardChange)
        .where(RbCardChange.rbchg_status == 'pending'))
    rows = db.session.query(RbSet.rbset_id, RbSet.rbset_name,
                            RbSet.rbset_outdat).all()
    today = riot_sync.today_madrid(clock.utcnow())
    now_local = riot_sync.now_madrid(clock.utcnow())
    active, placeholders = [], []
    for set_id, name, release_date in rows:
        window = riot_sync.window_for(release_date, today)
        if window in riot_sync.ACTIVE_WINDOWS:
            nxt = riot_sync.next_run(release_date, now_local)
            active.append({'id': set_id, 'name': name, 'window': window,
                           'next_run_at': nxt.isoformat() if nxt else None})
        if name == set_id and release_date is None:
            placeholders.append(set_id)
    last = (db.session.query(RbJob)
            .filter_by(rbjob_kind='riot_sync').order_by(RbJob.rbjob_id.desc()).first())
    if last is None:
        last_sync = None
    else:
        params = dict(last.rbjob_params or {})
        last_sync = {'job_id': last.rbjob_id, 'status': last.rbjob_status,
                     'finished_at': last.rbjob_finished_at.isoformat()
                     if last.rbjob_finished_at else None,
                     'trigger': params.get('trigger', 'manual')}
    return ok({'catalog': {
        'sets': sets,
        'sets_without_release_date': sets_without_date,
        'cards': cards,
        'cards_without_image': cards_without_image,
    }, 'riot': {
        'pending_changes': pending,
        'active_sets': active,
        'last_sync': last_sync,
        'placeholder_sets': sorted(placeholders),
    }, 'cardmarket': _cardmarket(),
        'card_checks': {'total': len(findings), 'by_rule': card_sanity.by_rule(findings)},
        'reference': card_reference.overview()})


def _cardmarket() -> dict:
    """The Cardmarket counters of the overview: `cardmarket_log.health`, trimmed."""
    health = cardmarket_log.health()
    last = health['last_load']
    return {
        'last_load': {'date': last['date'], 'status': last['status']} if last else None,
        'loaded_today': health['loaded_today'],
        'job_status': health['job']['status'] if health['job'] else None,
        'unmatched': health['unmatched'],
        'unmapped_expansions': health['unmapped_expansions'],
    }
