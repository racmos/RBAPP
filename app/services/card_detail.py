"""Card detail and price history (F2-d S1-S9).

Reads only: the catalog (`rbcards`/`rbset`), the Cardmarket tables filled by
the daily load (F4-b), the user's collection rows, decks v2 (the current
version of each `rbdeckheads` row) and wishlists (F3-j follow-ups), and the ban table (F2-a). One batched query per data need; filtering and ordering run in Python
(no PostgreSQL-only SQL), like `card_list`.
"""
import datetime as _datetime

from sqlalchemy import tuple_

from app import db
from app.models import (RbCard, RbCollection, RbDeckHead, RbDeckVersion, RbSet, RbWishlist,
                        RbWishlistLine, RbcmPrice, RbcmProductCardMap, User)
from app.services import bans as bans_service
from app.services import catalog
from app.services.pricing import price_summaries, resolve_price_with_source

_DETAIL_COLUMNS = (
    ('low', 'rbprc_low'),
    ('avg1', 'rbprc_avg1'),
    ('avg7', 'rbprc_avg7'),
    ('avg30', 'rbprc_avg30'),
    ('trend', 'rbprc_trend'),
    ('low_foil', 'rbprc_low_foil'),
    ('avg1_foil', 'rbprc_avg1_foil'),
    ('avg7_foil', 'rbprc_avg7_foil'),
    ('avg30_foil', 'rbprc_avg30_foil'),
    ('trend_foil', 'rbprc_trend_foil'),
    ('low_ex', 'rbprc_low_ex'),
)

_RANGE_DAYS = {'30d': 30, '90d': 90, '1y': 365}


def _float(value):
    return float(value) if value is not None else None


def _iso_day(text):
    """'YYYYMMDD' to 'YYYY-MM-DD'."""
    return f'{text[0:4]}-{text[4:6]}-{text[6:8]}' if text else None


def _iso_utc(moment):
    """Naive UTC datetime to 'YYYY-MM-DDTHH:MM:SSZ'."""
    return moment.strftime('%Y-%m-%dT%H:%M:%SZ') if moment is not None else None


def _canonical(products, foil_slot):
    """Lowest product id for one foil slot: exact, else unclassified, else any."""
    exact = unclassified = any_match = None
    for foil, product in products:
        if product is None:
            continue
        if foil == foil_slot and (exact is None or product < exact):
            exact = product
        if foil is None and (unclassified is None or product < unclassified):
            unclassified = product
        if any_match is None or product < any_match:
            any_match = product
    if exact is not None:
        return exact
    return unclassified if unclassified is not None else any_match


def _detail_columns(row):
    return {name: _float(getattr(row, column)) for name, column in _DETAIL_COLUMNS}


def _card_mini(card, *, market, owned_total, is_base):
    parsed_type, supertype = catalog.parse_type(card.rbcar_type)
    return {
        'set_id': card.rbcar_rbset_id,
        'card_id': card.rbcar_id,
        'key': f'{card.rbcar_rbset_id}-{card.rbcar_id}',
        'name': card.rbcar_name,
        'domains': catalog.parse_domains(card.rbcar_domain),
        'type': parsed_type,
        'supertype': supertype,
        'rarity': card.rbcar_rarity,
        'image_src': card.image_src,
        'image_thumb_src': None,
        'is_base': is_base,
        'market': market,
        'owned_total': owned_total,
    }


def _owned_aggregates(rows):
    totals = {}
    for row in rows:
        key = (row.rbcol_rbset_id, row.rbcol_rbcar_id)
        entry = totals.setdefault(key, {'total': 0, 'foil': 0})
        entry['total'] += row.rbcol_quantity or 0
        if row.rbcol_foil == 'S':
            entry['foil'] += row.rbcol_quantity or 0
    return totals


def get_card_detail(set_id, card_id, username):
    """The `CardDetail` of one printing, or None when the card is missing."""
    all_sets = db.session.query(RbSet).all()
    set_rank = catalog.set_order(all_sets)
    sets_by_id = {s.rbset_id: s for s in all_sets}
    all_cards = db.session.query(RbCard).all()
    card = next((c for c in all_cards
                 if c.rbcar_rbset_id == set_id and c.rbcar_id == card_id), None)
    if card is None:
        return None
    base_keys = catalog.base_printing_keys(all_cards, set_rank)
    # Every ban, upcoming ones too: `ban_info` lists them (with `active`), while the
    # `bans` flags of the summary (`card_bans`) only count the bans in effect today.
    bans = bans_service.ban_map(include_upcoming=True)

    key = (set_id, card_id)
    wanted = catalog.name_key(card.rbcar_name)
    printings = sorted(
        (c for c in all_cards if catalog.name_key(c.rbcar_name) == wanted),
        key=lambda c: catalog.natural_key(set_rank.get(c.rbcar_rbset_id), c.rbcar_id),
    )
    summaries = price_summaries([
        (c.rbcar_rbset_id, c.rbcar_id, c.rbcar_rarity, _foilable(c))
        for c in printings
    ])

    mappings = db.session.query(
        RbcmProductCardMap.rbpcm_foil,
        RbcmProductCardMap.rbpcm_id_product,
    ).filter(
        RbcmProductCardMap.rbpcm_rbset_id == set_id,
        RbcmProductCardMap.rbpcm_rbcar_id == card_id,
    ).all()
    products = [(foil, product) for foil, product in mappings]
    product_n = _canonical(products, 'N')
    foilable = _foilable(card)
    product_s = _canonical(products, 'S') if foilable else None
    if product_s == product_n:
        product_s = None

    price_detail = None
    if product_n is not None:
        wanted_products = [product_n] + ([product_s] if product_s is not None else [])
        rows = db.session.query(RbcmPrice).filter(
            RbcmPrice.rbprc_id_product.in_(wanted_products),
        ).order_by(RbcmPrice.rbprc_date.desc()).all()
        latest = {}
        for row in rows:
            latest.setdefault(row.rbprc_id_product, row)
        row_n = latest.get(product_n)
        price_detail = {
            'date': _iso_day(row_n.rbprc_date),
            'product_id': product_n,
            'columns': _detail_columns(row_n),
            'foil_product_id': product_s,
            'foil_columns': (_detail_columns(latest[product_s])
                             if product_s is not None and product_s in latest
                             else None),
        }

    printing_keys = [(c.rbcar_rbset_id, c.rbcar_id) for c in printings]
    lines = db.session.query(RbCollection).filter(
        RbCollection.rbcol_user == username,
        tuple_(RbCollection.rbcol_rbset_id,
               RbCollection.rbcol_rbcar_id).in_(printing_keys),
    ).all() if username and printing_keys else []
    totals = _owned_aggregates(lines)

    my_lines = sorted(
        (row for row in lines
         if (row.rbcol_rbset_id, row.rbcol_rbcar_id) == key),
        key=lambda row: (row.rbcol_foil or '',
                         row.rbcol_condition or '',
                         row.rbcol_language or '',
                         row.rbcol_id or 0),
    )

    name_by_card = {(c.rbcar_rbset_id, c.rbcar_id): catalog.name_key(c.rbcar_name)
                    for c in all_cards}
    deck_rows = _deck_rows(username)
    in_decks = _in_decks(deck_rows, wanted, name_by_card)
    in_wishlists = _in_wishlists(username, wanted, key)

    cards_by_key = {(c.rbcar_rbset_id, c.rbcar_id): c for c in all_cards}
    related_source = 'decks'
    related = _related_from_decks(deck_rows, wanted, name_by_card, cards_by_key)
    if not related:
        related_source = 'tags'
        related = _related_from_tags(card, wanted, all_cards, base_keys)

    summary = catalog.card_summary(
        card, set_rank=set_rank, base_keys=base_keys,
        price=summaries.get(key), bans=bans,
        owned=totals.get(key, {'total': 0, 'foil': 0}),
    )
    the_set = sets_by_id.get(set_id)
    summary.update({
        'ability': card.rbcar_ability,
        'set': {
            'id': set_id,
            'name': the_set.rbset_name if the_set is not None else set_id,
            'released_on': (the_set.rbset_outdat.isoformat()
                            if the_set is not None and the_set.rbset_outdat else None),
        },
        'price_detail': price_detail,
        'printings': [
            _card_mini(c,
                       market=(summaries.get((c.rbcar_rbset_id, c.rbcar_id)) or {}).get('market'),
                       owned_total=totals.get(
                           (c.rbcar_rbset_id, c.rbcar_id),
                           {'total': 0})['total'],
                       is_base=(c.rbcar_rbset_id, c.rbcar_id) in base_keys)
            for c in printings
        ],
        'related': [
            _card_mini(c,
                       market=(summaries.get((c.rbcar_rbset_id, c.rbcar_id)) or {}).get('market'),
                       owned_total=totals.get(
                           (c.rbcar_rbset_id, c.rbcar_id),
                           {'total': 0})['total'],
                       is_base=(c.rbcar_rbset_id, c.rbcar_id) in base_keys)
            for c in related
        ],
        'related_source': related_source,
        'ban_info': bans_service.ban_info(card.rbcar_name, bans),
        'my_lines': [{
            'id': row.rbcol_id,
            'foil': row.rbcol_foil == 'S',
            'qty': row.rbcol_quantity,
            'condition': row.rbcol_condition,
            'language': row.rbcol_language,
            'selling': (row.rbcol_selling or 'N') in ('Y', 'S'),
            'sell_price': _float(row.rbcol_sell_price),
            'purchase_price': _float(row.rbcol_purchase_price),
            'sell_qty': row.rbcol_sell_qty,
            'updated_at': _iso_utc(row.rbcol_chadat),
        } for row in my_lines],
        'in_decks': in_decks,
        'in_wishlists': in_wishlists,
    })
    return summary


RELATED_MAX = 12
# The rune pool is in every deck of its domains: it says nothing about this card.
_RELATED_ZONES = ('legend', 'champion', 'main', 'battlefields', 'sideboard')


def _deck_rows(username):
    """`[(deck_id, name, content)]` of the user's decks v2 (the current version of each, in
    the contract key order), ordered by name then id; one statement. `in_decks` and the
    related cards share it."""
    # Imported here: `decks` imports `_card_mini` from this module.
    from app.services.decks import normal_content
    if not username:
        return []
    rows = db.session.query(
        RbDeckHead.rbdkh_id, RbDeckHead.rbdkh_name, RbDeckVersion.rbdkv_content,
    ).join(
        User, User.id == RbDeckHead.rbdkh_user_id,
    ).join(
        RbDeckVersion, RbDeckVersion.rbdkv_id == RbDeckHead.rbdkh_current_version_id,
    ).filter(
        User.username == username,
        RbDeckVersion.rbdkv_deck_id == RbDeckHead.rbdkh_id,
    ).all()
    return [(deck_id, name, normal_content(stored))
            for deck_id, name, stored in sorted(rows, key=lambda row: (row[1], row[0]))]


def _in_decks(deck_rows, wanted, name_by_card):
    """`[{deck_id, name, qty}]` of the user's decks whose current version holds copies of
    the name `wanted` (every printing), ordered by name. Copies count in every zone except
    the workbench, which is not part of the deck (product.md); cards missing from the catalog
    are skipped."""
    from app.services.decks import VALUE_ZONES, _refs
    in_decks = []
    for deck_id, name, content in deck_rows:
        total = sum(qty for zone, _field, ref, qty in _refs(content)
                    if zone in VALUE_ZONES
                    and name_by_card.get((ref['set'], ref['id'])) == wanted)
        if total > 0:
            in_decks.append({'deck_id': deck_id, 'name': name, 'qty': total})
    return in_decks


def _related_from_decks(deck_rows, wanted, name_by_card, cards_by_key):
    """The cards that go with the name `wanted` in the user's decks (owner decision
    2026-12-10, S8): every other card name of the decks that hold `wanted` (legend,
    champion, main, battlefields, sideboard; never the rune pool or the workbench), one
    printing per name (the first one met, decks in name order), most decks first, then name;
    at most `RELATED_MAX`. Cards missing from the catalog are skipped."""
    from app.services.decks import VALUE_ZONES, _refs
    decks_with = {}
    printing = {}
    for _deck_id, _name, content in deck_rows:
        refs = [(zone, (ref['set'], ref['id'])) for zone, _field, ref, _qty in _refs(content)
                if zone in VALUE_ZONES and (ref['set'], ref['id']) in name_by_card]
        if not any(name_by_card[ref] == wanted for _zone, ref in refs):
            continue
        names = set()
        for zone, ref in refs:
            name = name_by_card[ref]
            if zone not in _RELATED_ZONES or name == wanted:
                continue
            printing.setdefault(name, ref)
            names.add(name)
        for name in names:
            decks_with[name] = decks_with.get(name, 0) + 1
    cards = [cards_by_key[printing[name]] for name in decks_with]
    cards.sort(key=lambda c: (-decks_with[catalog.name_key(c.rbcar_name)],
                              c.rbcar_name.casefold()))
    return cards[:RELATED_MAX]


def _related_from_tags(card, wanted, all_cards, base_keys):
    """The fallback when no deck of the user pairs the card with another: base printings of
    other names sharing at least one tag, most shared tags first, then name; at most
    `RELATED_MAX`."""
    tags = {t.casefold() for t in catalog.parse_tags(card.rbcar_tags)}
    if not tags:
        return []
    candidates = []
    for other in all_cards:
        other_key = (other.rbcar_rbset_id, other.rbcar_id)
        if (catalog.name_key(other.rbcar_name) == wanted
                or other_key not in base_keys):
            continue
        shared = tags & {t.casefold() for t in catalog.parse_tags(other.rbcar_tags)}
        if shared:
            candidates.append((len(shared), other.rbcar_name.casefold(), other))
    candidates.sort(key=lambda item: (-item[0], item[1]))
    return [other for _, _, other in candidates[:RELATED_MAX]]


def _in_wishlists(username, wanted, key):
    """`[{id, name, is_default, qty}]` of the user's wishlists that hold the printing `key`
    now, in the user's list order; one statement. A line holds it when it wants the name
    `wanted` and either that printing or any printing (NULL set and number); `qty` sums those
    lines of the list (two finishes of the printing add up). Lists without one are absent."""
    if not username:
        return []
    set_id, card_id = key
    rows = db.session.query(
        RbWishlist.rbwls_id, RbWishlist.rbwls_name, RbWishlist.rbwls_is_default,
        RbWishlist.rbwls_position, RbWishlistLine.rbwsl_qty,
    ).join(
        User, User.id == RbWishlist.rbwls_user_id,
    ).join(
        RbWishlistLine, RbWishlistLine.rbwsl_list_id == RbWishlist.rbwls_id,
    ).filter(
        User.username == username,
        RbWishlistLine.rbwsl_name_key == wanted,
        db.or_(
            db.and_(RbWishlistLine.rbwsl_rbset_id == set_id,
                    RbWishlistLine.rbwsl_rbcar_id == card_id),
            db.and_(RbWishlistLine.rbwsl_rbset_id.is_(None),
                    RbWishlistLine.rbwsl_rbcar_id.is_(None)),
        ),
    ).all()
    lists = {}
    for list_id, name, is_default, position, qty in rows:
        entry = lists.setdefault(list_id, {
            'position': position,
            'item': {'id': list_id, 'name': name, 'is_default': bool(is_default), 'qty': 0},
        })
        entry['item']['qty'] += qty or 0
    return [entry['item'] for entry in sorted(
        lists.values(), key=lambda entry: (entry['position'], entry['item']['id']))]


def _foilable(card):
    parsed_type, _ = catalog.parse_type(card.rbcar_type)
    return catalog.is_foilable(parsed_type, card.rbcar_rarity)


def get_card_prices(set_id, card_id, range_):
    """The price history of one card, or None when the card is missing."""
    card = db.session.query(RbCard).filter(
        RbCard.rbcar_rbset_id == set_id,
        RbCard.rbcar_id == card_id,
    ).first()
    if card is None:
        return None
    parsed_type, _ = catalog.parse_type(card.rbcar_type)
    foilable = catalog.is_foilable(parsed_type, card.rbcar_rarity)

    mappings = db.session.query(
        RbcmProductCardMap.rbpcm_foil,
        RbcmProductCardMap.rbpcm_id_product,
    ).filter(
        RbcmProductCardMap.rbpcm_rbset_id == set_id,
        RbcmProductCardMap.rbpcm_rbcar_id == card_id,
    ).all()
    products = [(foil, product) for foil, product in mappings]
    product_n = _canonical(products, 'N')
    product_s = _canonical(products, 'S') if foilable else None
    if product_s == product_n:
        product_s = None

    points = []
    if product_n is not None:
        wanted_products = [product_n] + ([product_s] if product_s is not None else [])
        rows = db.session.query(RbcmPrice).filter(
            RbcmPrice.rbprc_id_product.in_(wanted_products),
        ).order_by(RbcmPrice.rbprc_date.asc()).all()
        n_rows = [row for row in rows if row.rbprc_id_product == product_n]
        s_by_date = {row.rbprc_date: row for row in rows
                     if product_s is not None and row.rbprc_id_product == product_s}
        days = _RANGE_DAYS.get(range_)
        cutoff = None
        if days is not None and n_rows:
            latest_day = _datetime.date(int(n_rows[-1].rbprc_date[0:4]),
                                        int(n_rows[-1].rbprc_date[4:6]),
                                        int(n_rows[-1].rbprc_date[6:8]))
            cutoff = (latest_day - _datetime.timedelta(days=days)).strftime('%Y%m%d')
        for row in n_rows:
            if cutoff is not None and (row.rbprc_date or '') < cutoff:
                continue
            market, _ = resolve_price_with_source(row, rarity=card.rbcar_rarity,
                                                 foil='N')
            s_row = s_by_date.get(row.rbprc_date)
            market_foil, _ = resolve_price_with_source(s_row, rarity=card.rbcar_rarity,
                                                      foil='S')
            points.append({
                'date': _iso_day(row.rbprc_date),
                'market': market,
                'low': _float(row.rbprc_low),
                'avg7': _float(row.rbprc_avg7),
                'avg30': _float(row.rbprc_avg30),
                'market_foil': market_foil,
            })

    return {
        'range': range_,
        'currency': 'EUR',
        'foilable': foilable,
        'product_id': product_n,
        'points': points,
    }
