"""Copies of a base card (F13-i G5, owner request confirmed 2026-12-04).

A base card's errors are inherited by its copies (audit 2026-12-02: RADX-041, RADX-087,
RADX-127, RADX-130, VENX-058), so after the admin fixes a base card the card editor offers the
same fix to them. The copy rules are those of `promo_cards` (no new rule):

- promo copy (CM-h, owner rule 2026-11-23): the card with the SAME card id in the set whose id
  is the base set id followed by `X` (RAD/41 -> RADX/41; companion sets too: OGS/5 -> OGSX/5).
  Zero padding of the number is ignored (RAD/87 -> RADX/087);
- plated copy (CM-k): the PLAT card whose id is the origin set in lower case followed by the
  origin card id (SFD/189 -> PLAT/sfd189, SFD/244 -> PLAT/sfd244). The old `PLAT/189` format
  is not a copy (CM-k2: a stray card).

A card of a promo set or of PLAT (`card_sanity.is_copy`) has no copies. No Flask request
objects; `apply_changes` writes through `catalog_admin.edit_card` (the admin PATCH's write
path) and never commits.
"""
import re

import sqlalchemy as sa

from app import db
from app.models.card import RbCard
from app.schemas.validators import CARD_COPY_FIELDS
from app.services import catalog_admin, change_review
from app.services.card_sanity import is_copy
from app.services.promo_cards import PLATED_SET, PROMO_SUFFIX

# The admin fields a copy can receive (`app/schemas/validators.py`): the synced fields the card
# editor changes, never the image (`image`, `image_url`).
COPY_FIELDS = CARD_COPY_FIELDS

_DIGITS = re.compile(r'\d+')


def _canon(card_id: str) -> str:
    """The id in lower case with every number unpadded (`087` -> `87`, `ogn066a` -> `ogn66a`)."""
    return _DIGITS.sub(lambda match: str(int(match.group())), (card_id or '').lower())


def _sort_key(card: RbCard):
    return (card.rbcar_rbset_id == PLATED_SET, card.rbcar_rbset_id, _canon(card.rbcar_id))


def find_copies(base: RbCard) -> list[RbCard]:
    """The copies of the stored card `base`, promo copies first; one statement."""
    set_id, card_id = base.rbcar_rbset_id, base.rbcar_id
    if is_copy(set_id):
        return []
    promo = f'{set_id}{PROMO_SUFFIX}'
    prefix = set_id.lower()
    rows = db.session.execute(sa.select(RbCard).where(sa.or_(
        RbCard.rbcar_rbset_id == promo,
        (RbCard.rbcar_rbset_id == PLATED_SET)
        & (sa.func.substr(sa.func.lower(RbCard.rbcar_id), 1, len(prefix)) == prefix),
    ))).scalars().all()
    wanted = _canon(card_id)
    found = []
    for card in rows:
        own = card.rbcar_id.lower()
        if card.rbcar_rbset_id == promo:
            if _canon(own) == wanted:
                found.append(card)
        elif own.startswith(prefix) and _canon(own[len(prefix):]) == wanted:
            found.append(card)
    return sorted(found, key=_sort_key)


def copies_of(set_id: str, card_id: str) -> list[RbCard]:
    """The copies of the card `set_id/card_id`; [] for a copy, a card without copies or an
    unknown card. Two statements at most."""
    if is_copy(set_id):
        return []
    base = RbCard.query.filter_by(rbcar_rbset_id=set_id, rbcar_id=card_id).one_or_none()
    return find_copies(base) if base is not None else []


def copy_item(card: RbCard) -> dict:
    """One item of `GET /admin/cards/<set>/<id>/copies`."""
    return {'set_id': card.rbcar_rbset_id, 'card_id': card.rbcar_id, 'name': card.rbcar_name,
            'type': card.rbcar_type, 'domain': card.rbcar_domain, 'tags': card.rbcar_tags,
            'energy': card.rbcar_energy, 'power': card.rbcar_power, 'might': card.rbcar_might,
            'ability': card.rbcar_ability, 'rarity': card.rbcar_rarity,
            'artist': card.rbcar_artist, 'image_src': card.image_src}


def _text(value):
    if value is None:
        return None
    return value if isinstance(value, str) else str(value)


def apply_changes(copies: list[RbCard], changes) -> dict:
    """Write each change `{field, old, new}` onto every copy whose current value still equals
    `old` (the review's comparison, `change_review.matches`: numbers as numbers, NULL = empty)
    through `catalog_admin.edit_card`; any other copy value is skipped (`changed`), never
    overwritten. Returns `{applied, skipped}`; the caller commits."""
    applied, skipped = [], []
    for card in copies:
        values = {}
        for change in changes:
            column = catalog_admin.card_column(change.field)
            if change_review.matches(getattr(card, column), _text(change.old), column):
                values[change.field] = change.new
            else:
                skipped.append({'set_id': card.rbcar_rbset_id, 'card_id': card.rbcar_id,
                                'field': change.field, 'reason': 'changed'})
        written = catalog_admin.edit_card(card, values)
        applied.extend({'set_id': card.rbcar_rbset_id, 'card_id': card.rbcar_id,
                        'field': change.field}
                       for change in changes if change.field in written)
    return {'applied': applied, 'skipped': skipped}
