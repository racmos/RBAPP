"""Deck to collection (owner request 2026-12-24, odd/tasks/deck-to-collection.md S1-S5): put
the cards of one of the user's decks in the user's collection.

`preview` reads the deck's current version per zone in the dialog's order (legend, champion,
main, battlefields, runes, sideboard; the workbench is not part of the deck) with, for every
line, all the printings of that card name (alt arts) and whether each one can be foil
(`catalog.is_foilable`: commons and uncommons, never runes). Cards missing from the catalog are
left out. Statements are fixed whatever the deck size: user, head, version, cards, sets, prices
(two), the user's copies.

`add_to_collection` adds the chosen copies: any printing of a card name the deck holds, at most
the deck's copies of that name (over its zones, the workbench apart), foil only where the
printing can be foil. Condition and language default to NM / English (S4). Identical copies
(printing, foil) are one collection line, merged into the user's identical line as the
collection add does (`collection_write.add_row`), and the added copies go to one unlocked
location of the user (`locations.assign_many`). Everything is checked before anything is
written, and the whole add is one transaction: one commit, a rollback on any error.

No Flask objects here: `decks.DeckNotFound` and `locations.LocationNotFound` mean a 404,
`InvalidCopies` a 400 `validation_error`, `collection_write.FoilNotAllowed` a 400
`foil_not_allowed` and `locations.LocationLocked` a 409 `location_locked`.
"""
import sqlalchemy as sa
from sqlalchemy import tuple_

from app import db
from app.models import RbCard, RbCollection, RbSet
from app.services import catalog, collection_write, locations
from app.services.bans import name_key
from app.services.card_detail import _card_mini
from app.services.decks import _current, _foilable, _head, _key, _refs, normal_content
from app.services.pricing import price_summaries
from app.utils import clock

# The dialog's zones, in its order (S3); every zone of the deck value, never the workbench.
ZONES = ('legend', 'champion', 'main', 'battlefields', 'runes', 'sideboard')
DEFAULT_CONDITION = 'NM'
DEFAULT_LANGUAGE = 'English'


class InvalidCopies(Exception):
    """Copies that cannot be added: unknown cards, names that are not in the deck, more copies
    of a name than the deck has. `details` is `[{field, message}]`."""

    def __init__(self, details):
        super().__init__(details)
        self.details = details


def _deck_lines(user, deck_id):
    """`[(zone, key, qty)]` of the current version in the dialog's zones, content order."""
    version = _current(_head(user, deck_id))
    content = normal_content(version.rbdkv_content if version else None)
    return [(zone, _key(ref), qty) for zone, _field, ref, qty in _refs(content)
            if zone in ZONES]


def _printing(card, base_keys):
    key = (card.rbcar_rbset_id, card.rbcar_id)
    return {'set_id': card.rbcar_rbset_id, 'card_id': card.rbcar_id,
            'image_src': card.image_src, 'rarity': card.rbcar_rarity,
            'is_base': key in base_keys, 'foilable': _foilable(card)}


def preview(user, deck_id):
    """`{zones: [{zone, copies, lines: [{card: CardMini, qty, printings}]}], defaults:
    {condition, language}}` of the deck's current version; every zone is listed, empty ones
    too. `printings` are all the printings of the line's name in set and number order."""
    deck = _deck_lines(user, deck_id)
    rows = db.session.execute(sa.select(RbCard)).scalars().all()
    cards = {(c.rbcar_rbset_id, c.rbcar_id): c for c in rows}
    set_rank = catalog.set_order(db.session.query(RbSet).all())
    base_keys = catalog.base_printing_keys(rows, set_rank)
    by_name = {}
    for card in sorted(rows, key=lambda c: catalog.natural_key(set_rank.get(c.rbcar_rbset_id),
                                                               c.rbcar_id)):
        by_name.setdefault(name_key(card.rbcar_name), []).append(card)

    known = [(zone, key, qty) for zone, key, qty in deck if key in cards]
    shown = sorted({key for _zone, key, _qty in known})
    prices = price_summaries((s, i, cards[(s, i)].rbcar_rarity, _foilable(cards[(s, i)]))
                             for s, i in shown) if shown else {}
    owned = {}
    if shown:
        for set_id, card_id, qty in db.session.execute(
                sa.select(RbCollection.rbcol_rbset_id, RbCollection.rbcol_rbcar_id,
                          sa.func.sum(RbCollection.rbcol_quantity))
                .where(RbCollection.rbcol_user == user.username,
                       tuple_(RbCollection.rbcol_rbset_id, RbCollection.rbcol_rbcar_id)
                       .in_(shown))
                .group_by(RbCollection.rbcol_rbset_id, RbCollection.rbcol_rbcar_id)).all():
            owned[(set_id, card_id)] = int(qty or 0)

    zones = []
    for zone in ZONES:
        lines = {}
        for _zone, key, qty in (entry for entry in known if entry[0] == zone):
            if key in lines:
                lines[key]['qty'] += qty
                continue
            card = cards[key]
            lines[key] = {
                'card': _card_mini(card, market=(prices.get(key) or {}).get('market'),
                                   owned_total=owned.get(key, 0), is_base=key in base_keys),
                'qty': qty,
                'printings': [_printing(c, base_keys)
                              for c in by_name[name_key(card.rbcar_name)]],
            }
        zones.append({'zone': zone, 'copies': sum(l['qty'] for l in lines.values()),
                      'lines': list(lines.values())})
    return {'zones': zones,
            'defaults': {'condition': DEFAULT_CONDITION, 'language': DEFAULT_LANGUAGE}}


def _checked(user, deck_id, copies):
    """`[((key, foil), card, qty)]` of the copies grouped by printing and foil (first seen
    order), after every check; raises before anything is written."""
    deck = _deck_lines(user, deck_id)
    keys = {key for _zone, key, _qty in deck} | {(c['set'], c['id']) for c in copies}
    cards = {(c.rbcar_rbset_id, c.rbcar_id): c for c in db.session.execute(
        sa.select(RbCard).where(tuple_(RbCard.rbcar_rbset_id, RbCard.rbcar_id).in_(
            sorted(keys)))).scalars()} if keys else {}
    in_deck = {}
    for _zone, key, qty in deck:
        if key in cards:
            name = name_key(cards[key].rbcar_name)
            in_deck[name] = in_deck.get(name, 0) + qty

    details, groups, wanted = [], {}, {}
    for index, item in enumerate(copies):
        key = (item['set'], item['id'])
        card = cards.get(key)
        if card is None:
            details.append({'field': f'copies.{index}',
                            'message': f'unknown card {key[0]}-{key[1]}'})
            continue
        name = name_key(card.rbcar_name)
        if name not in in_deck:
            details.append({'field': f'copies.{index}',
                            'message': f'{key[0]}-{key[1]} is not in the deck'})
            continue
        entry = wanted.setdefault(name, [card.rbcar_name, 0])
        entry[1] += item['qty']
        group = groups.setdefault((key, bool(item['foil'])), [card, 0])
        group[1] += item['qty']
    if details:
        raise InvalidCopies(details)
    over = [{'field': 'copies', 'message': f'more copies of {label} than the deck has '
                                           f'({in_deck[name]})'}
            for name, (label, qty) in wanted.items() if qty > in_deck[name]]
    if over:
        raise InvalidCopies(over)
    for (key, foil), (card, _qty) in groups.items():
        if foil and not _foilable(card):
            raise collection_write.FoilNotAllowed(f'{key[0]}-{key[1]}')
    return [(group, card, qty) for group, (card, qty) in groups.items()]


def add_to_collection(user, deck_id, copies, *, location_id, condition=None, language=None):
    """Add `copies` (`[{set, id, foil, qty}]`) of the deck to the user's collection in the
    location `location_id`. Returns `{added: {copies, lines, merged}, location: {id, code}}`:
    `lines` = distinct printing and foil, `merged` = those that joined an identical line."""
    condition = condition or DEFAULT_CONDITION
    language = language or DEFAULT_LANGUAGE
    try:
        groups = _checked(user, deck_id, list(copies))
        now = clock.utcnow()
        added, merged = [], 0
        for (_key, foil), card, qty in groups:
            row, joined = collection_write.add_row(user, card, foil, qty, condition, language,
                                                   None, False, 0, None, now)
            merged += joined
            added.append((row, qty))
        db.session.flush()
        quantities = {}
        for row, qty in added:
            quantities[row.rbcol_id] = quantities.get(row.rbcol_id, 0) + qty
        # Checks the location (the user's, unlocked) and places the copies; a refusal rolls
        # the new lines back with it.
        location = locations.assign_many(user, location_id, quantities)
        placed = {'id': location.rbloc_id, 'code': location.rbloc_code}
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return {'added': {'copies': sum(qty for _group, _card, qty in groups),
                      'lines': len(groups), 'merged': merged},
            'location': placed}
