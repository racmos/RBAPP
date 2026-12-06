"""Catalog admin reads and writes (F13-b): sets, cards, image upload, use checks.

Pure queries and row mutations; the views commit once, together with the
audit row (`app/services/audit.py`), so a rolled-back change leaves no trace.
"""
import re

from sqlalchemy import func, or_, select, tuple_

from app import db
from app.models.card import RbCard
from app.models.collection import RbCollection
from app.models.deck_v2 import RbDeckHead, RbDeckVersion
from app.models.set import RbSet
from app.models.card import card_image_folder
from app.services.card_images import card_has_file, card_image_url, existing_files
from app.services.decks import _refs, normal_content


_DIGIT_RUNS = re.compile(r'(\d+)')


def _nat(value: str):
    """Natural sort key: digit runs compare as numbers (`2` < `10` < `10a`).

    `re.split` with a capturing group alternates text, digits, text, ...
    (starting with text, maybe empty), so position i holds a `str` in every
    key when i is even and an `int` when odd: an int never meets a str.
    """
    parts = _DIGIT_RUNS.split(value or '')
    return tuple(int(part) if index % 2 else part.lower()
                 for index, part in enumerate(parts))


def set_item(rs: RbSet, card_count: int = 0, today=None) -> dict:
    """The S2 set payload, with the sync window and next run (F13-d S6)."""
    from app.services import riot_sync
    from app.utils import clock
    now_local = riot_sync.now_madrid(clock.utcnow())
    today = today or now_local.date()
    window = riot_sync.window_for(rs.rbset_outdat, today)
    nxt = riot_sync.next_run(rs.rbset_outdat, now_local)
    return {'id': rs.rbset_id, 'name': rs.rbset_name,
            'release_date': rs.rbset_outdat.isoformat() if rs.rbset_outdat else None,
            'card_count': card_count, 'declared_count': rs.rbset_ncard,
            'window': window, 'next_run_at': nxt.isoformat() if nxt else None}


def list_sets() -> list[dict]:
    """Every set with its card count, one query (S2): no date first, then date desc, then id."""
    rows = (db.session.query(RbSet, func.count(RbCard.rbcar_id))
            .outerjoin(RbCard, RbCard.rbcar_rbset_id == RbSet.rbset_id)
            .group_by(RbSet.rbset_id).all())
    # `sorted` is stable: pre-sort by id, so ties keep id order.
    dated = [r for r in rows if r[0].rbset_outdat is not None]
    dated = sorted(sorted(dated, key=lambda row: row[0].rbset_id),
                   key=lambda row: row[0].rbset_outdat, reverse=True)
    undated = sorted([r for r in rows if r[0].rbset_outdat is None],
                     key=lambda row: row[0].rbset_id)
    return [set_item(rs, count) for rs, count in undated + dated]


def set_card_count(set_id: str) -> int:
    """How many cards the set has (S4, S5)."""
    return RbCard.query.filter_by(rbcar_rbset_id=set_id).count()


def apply_set_patch(rs: RbSet, data) -> dict:
    """Apply name/date/count from an `AdminSetPatch`; return `{field: [old, new]}`."""
    changes = {}
    if data.name is not None and data.name != rs.rbset_name:
        changes['name'] = [rs.rbset_name, data.name]
        rs.rbset_name = data.name
    old_date = rs.rbset_outdat.isoformat() if rs.rbset_outdat else None
    if data.release_date is not None:
        new_date = data.release_date.isoformat()
        if new_date != old_date:
            changes['release_date'] = [old_date, new_date]
            rs.rbset_outdat = data.release_date
    if data.declared_count is not None and data.declared_count != rs.rbset_ncard:
        changes['declared_count'] = [rs.rbset_ncard, data.declared_count]
        rs.rbset_ncard = data.declared_count
    return changes


# The card attributes the admin writes (`AdminCardCreate` / `AdminCardPatch` field names).
CARD_FIELDS = ('name', 'domain', 'type', 'tags', 'energy', 'power', 'might',
               'ability', 'rarity', 'artist', 'image', 'image_url')

_CARD_COLUMNS = {'name': 'rbcar_name', 'domain': 'rbcar_domain', 'type': 'rbcar_type',
                 'tags': 'rbcar_tags', 'energy': 'rbcar_energy', 'power': 'rbcar_power',
                 'might': 'rbcar_might', 'ability': 'rbcar_ability',
                 'rarity': 'rbcar_rarity', 'artist': 'rbcar_artist'}


def card_column(field: str) -> str:
    """Admin field name to the `RbCard` column (`image` and `image_url` keep their name)."""
    return _CARD_COLUMNS.get(field, field)


def edit_card(card: RbCard, values: dict) -> dict:
    """The admin write of a card's fields (`PATCH /admin/cards/<set>/<id>`, F13-b S8; the copies
    of F13-i G5): every `values` field (admin names) that is not None and differs is set, with
    one `card.update` audit row `{field: [old, new]}` and, for the synced ones, the replaced
    values rejected (`change_review.record_overrides`, F13-i G1: a `rejected` row and a
    `card.override` audit row each). Returns the changes; the caller commits."""
    from app.services import audit as audit_service
    from app.services import change_review
    changes = {}
    for field in CARD_FIELDS:
        new = values.get(field)
        if new is not None and new != getattr(card, card_column(field)):
            changes[field] = [getattr(card, card_column(field)), new]
            setattr(card, card_column(field), new)
    if changes:
        audit_service.record('card.update', 'card', f'{card.rbcar_rbset_id}-{card.rbcar_id}',
                             changes)
        change_review.record_overrides(
            card, {card_column(field): pair for field, pair in changes.items()})
    return changes


class UnknownSet(Exception):
    """The set of a card to create does not exist (the message is the set id)."""


class CardExists(Exception):
    """The card to create is already in the catalog, or twice in one call (`SET-ID`)."""


def create_cards(items) -> list[RbCard]:
    """Add the cards of the validated `AdminCardCreate` bodies `items` to the session and
    flush; the caller audits and commits (`POST /admin/cards`, CM-h promo cards).

    Every set must exist (UnknownSet) and no card may exist already or come twice
    (CardExists): a card is never overwritten. Nothing is added when one is refused. Two
    statements whatever the number of cards, plus the insert.
    """
    if not items:
        return []
    known = set(db.session.execute(
        select(RbSet.rbset_id).where(RbSet.rbset_id.in_({item.set_id for item in items})))
        .scalars())
    for item in items:
        if item.set_id not in known:
            raise UnknownSet(item.set_id)
    keys = [(item.set_id, item.card_id) for item in items]
    seen = set()
    for key in keys:
        if key in seen:
            raise CardExists(f'{key[0]}-{key[1]}')
        seen.add(key)
    taken = db.session.execute(
        select(RbCard.rbcar_rbset_id, RbCard.rbcar_id)
        .where(tuple_(RbCard.rbcar_rbset_id, RbCard.rbcar_id).in_(keys)).limit(1)).first()
    if taken is not None:
        raise CardExists(f'{taken[0]}-{taken[1]}')
    cards = []
    for item in items:
        card = RbCard(rbcar_rbset_id=item.set_id, rbcar_id=item.card_id)
        for field in CARD_FIELDS:
            setattr(card, card_column(field), getattr(item, field))
        cards.append(card)
    db.session.add_all(cards)
    db.session.flush()
    return cards


def card_item(card: RbCard, has_image=None) -> dict:
    """The S6 `AdminCard` payload: raw column values, key, M-d image URLs, and `has_image`
    (F13-h S2: the file exists; checked here when the caller did not batch it)."""
    if has_image is None:
        has_image = card_has_file(card.image, card.rbcar_rbset_id,
                                  existing_files([card_image_folder(card.image,
                                                                    card.rbcar_rbset_id)]))
    return {'set_id': card.rbcar_rbset_id, 'card_id': card.rbcar_id,
            'key': f'{card.rbcar_rbset_id}-{card.rbcar_id}',
            'name': card.rbcar_name, 'domain': card.rbcar_domain,
            'type': card.rbcar_type, 'tags': card.rbcar_tags,
            'energy': card.rbcar_energy, 'power': card.rbcar_power,
            'might': card.rbcar_might, 'ability': card.rbcar_ability,
            'rarity': card.rbcar_rarity, 'artist': card.rbcar_artist,
            'image': card.image,
            'image_url': card_image_url(card.image, card.rbcar_rbset_id),
            'image_src': card.image_src, 'has_image': has_image}


def list_cards(params) -> tuple[list[dict], int]:
    """Filtered cards and the total (S6): two bounded queries, natural sort in Python.

    `image` (F13-h S2): `empty` filters the column in SQL; `missing` and `present` also look
    for the file, one directory scan per folder of the matching cards; every row of the page
    carries `has_image` from the same scans.
    """
    query = RbCard.query
    if params.set:
        query = query.filter(RbCard.rbcar_rbset_id.in_(params.set))
    if params.rarity:
        lowered = [value.lower() for value in params.rarity]
        query = query.filter(func.lower(RbCard.rbcar_rarity).in_(lowered))
    if params.type:
        query = query.filter(RbCard.rbcar_type.ilike(f'%{params.type}%'))
    if params.domain:
        query = query.filter(RbCard.rbcar_domain.ilike(f'%{params.domain}%'))
    image_filter = params.image_filter
    if image_filter == 'empty':
        query = query.filter(or_(RbCard.image.is_(None), RbCard.image == ''))
    elif image_filter == 'present':
        query = query.filter(RbCard.image.isnot(None), RbCard.image != '')
    if params.q:
        like = f'%{params.q}%'
        clauses = [RbCard.rbcar_name.ilike(like),
                   func.lower(RbCard.rbcar_id) == params.q.lower()]
        if '-' in params.q:
            set_part, _, card_part = params.q.rpartition('-')
            if set_part and card_part:
                clauses.append((func.lower(RbCard.rbcar_rbset_id) == set_part.lower())
                               & (func.lower(RbCard.rbcar_id) == card_part.lower()))
        query = query.filter(or_(*clauses))
    cards = query.all()
    existing = {}
    if image_filter in ('missing', 'present'):
        existing = existing_files(card_image_folder(c.image, c.rbcar_rbset_id)
                                  for c in cards if c.image)
        cards = [c for c in cards if card_has_file(c.image, c.rbcar_rbset_id, existing)
                 == (image_filter == 'present')]
    total = len(cards)
    if params.sort == 'name':
        cards.sort(key=lambda c: ((c.rbcar_name or '').lower(), c.rbcar_rbset_id,
                                  _nat(c.rbcar_id)))
    else:
        cards.sort(key=lambda c: (c.rbcar_rbset_id, _nat(c.rbcar_id)))
    if params.dir == 'desc':
        cards.reverse()
    start = (params.page - 1) * params.per_page
    page = cards[start:start + params.per_page]
    folders = {card_image_folder(c.image, c.rbcar_rbset_id) for c in page if c.image}
    existing.update(existing_files(folders - set(existing)))
    return [card_item(c, card_has_file(c.image, c.rbcar_rbset_id, existing))
            for c in page], total


def _v2_decks_using(set_id: str, card_id: str) -> set[int]:
    """Ids of the decks v2, of every user, whose CURRENT version references the card in any
    zone. One statement; the JSON is read in Python (portable over SQLite and PostgreSQL).

    The workbench counts too: it is not part of the deck for legality or value, but a
    workbench line is still a reference to the card and would dangle if it were deleted.
    Older versions are history and do not count.
    """
    rows = db.session.query(
        RbDeckHead.rbdkh_id, RbDeckVersion.rbdkv_content,
    ).join(
        RbDeckVersion, RbDeckVersion.rbdkv_id == RbDeckHead.rbdkh_current_version_id,
    ).filter(
        RbDeckVersion.rbdkv_deck_id == RbDeckHead.rbdkh_id,
    ).all()
    return {deck_id for deck_id, stored in rows
            if any(ref['set'] == set_id and ref['id'] == card_id
                   for _zone, _field, ref, _qty in _refs(normal_content(stored)))}


def card_use_count(set_id: str, card_id: str) -> tuple[int, int]:
    """`(collection lines, decks)` referencing the card (S10). Two statements.

    Decks are the decks v2 of any user: the current version of each deck, every zone
    including the workbench (`_v2_decks_using`). The legacy `rbdecks` table was dropped in
    F11-f (migration 0028).
    """
    lines = (RbCollection.query
             .filter_by(rbcol_rbset_id=set_id, rbcol_rbcar_id=card_id).count())
    return lines, len(_v2_decks_using(set_id, card_id))


def detect_image_ext(head: bytes) -> str | None:
    """`png`/`jpg`/`webp` from the magic bytes (S9), else None."""
    if head[:4] == b'\x89PNG':
        return 'png'
    if head[:3] == b'\xff\xd8\xff':
        return 'jpg'
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'webp'
    return None

