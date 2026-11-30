"""Missing promo cards (CM-h) and plated cards (CM-k). No Flask request objects; the views
audit and commit.

Riot's gallery does not publish the promo sets (OGNX, SFDX, UNLX, ...), so after the
production reset they have no cards and their Cardmarket products cannot be matched. Owner
rule (2026-11-23): a promo card has the SAME card id as its base card, in the set whose id is
the base set id followed by `X` (OGN/035 Vayne, Hunter -> OGNX/035). Other sets (PROK, ...)
have another convention and are refused until the owner gives it.

Plated cards (CM-k, owner decision 2026-11-24): set `PLAT` (Cardmarket 'Plated Legends - Metal
Cards') holds metal copies of cards of other sets, coded `PLAT-<origin set>-<number>` and stored
as set PLAT with the card id `<origin set><number>` in lower case (SFD/189 -> PLAT/sfd189; card
ids are letters and digits only). Its product names do not carry the origin set, so each
unmatched PLAT single looks for its ORIGIN cards by name (the matcher's name index, legends by
their tags too) among the plain printings (all-digit ids, no rune) of every set but PLAT and the
promo sets. CM-k2 (owner decision A, 2026-11-24): Cardmarket has one PLAT product per printing
of a legend (the normal one and the Showcase), so when the origins of a name are all in ONE set
each origin printing is a plated card and the products of that name, by price ascending
(unpriced last, CM-m S5: an unpriced product is the highest rarity), are paired with them by
the rank of the plated card (`matcher.card_rank_key` of `_clone_shape`, as CM-h): the
cheapest product gets the lowest rarity (SFD-189 Rare -> `sfd189`, the dearer SFD-244 Showcase
-> `sfd244`); one product per plated card, the products left over are `no_slot`, the
printings left over stay unused. Origins in several sets (a reprint) leave the products to
the admin (`ambiguous_base` with the `candidates`) unless one PLAT card of the name has an id
of the `<set><number>` form; no origin is `no_base_card`. A PLAT card with the proposed id is
in the catalog already. A PLAT card of the name with an id of another form (the old
`PLAT/189`, made by hand) never counts: every PLAT item of that name lists it in
`stray_cards` so the admin deletes it first. A PLAT plan has no base set (`base` null).

For a promo set with a mapped Cardmarket expansion, `plan` lists the unmatched singles of the
latest load of its expansions (not linked, not ignored) and pairs them with the base cards of
the same name as the matcher pairs products with cards (`app/services/cardmarket_matcher.py`):
products by price ascending, the cards by `card_rank_key` of the promo card they become, a
common or uncommon card absorbing two products (its N and S slots) and every other card,
runes included, one; an unpriced product sorts after the priced ones of its group, so it
takes the highest-rank card (CM-m S5, owner decision 2026-11-24). `create` makes the promo
cards as copies of their base cards (every card field but the image) through
`catalog_admin.create_cards`, the same creation and checks as `POST /admin/cards`; a card that
exists is skipped, never overwritten. Auto-match links the products afterwards
(`daily_prices.classify_unmapped`).

Companion promo sets (CM-o, owner request 2026-11-29): Cardmarket has ONE promo expansion,
"Origins Promos" (mapped to OGNX), holding the promos of Origins (OGN -> OGNX) and of Proving
Grounds (OGS -> OGSX). `cardmarket_matcher.COMPANION_SETS` is the single source: the companions
of a promo set P are the sets C of `COMPANION_SETS[P]` that exist with their base set. Each card
group of P's expansions picks ONE target set by its base cards: only in P's base -> P (as above);
only in the base of one companion C -> C (`C/<id of the base card>`, a copy of it); in several
of those bases -> every product is `ambiguous_base` with the base cards as `candidates`; none ->
the first set (P, then the companions) with a promo card of the name, else `no_base_card`.
Inside the target set the pairing is the one above. A companion set has no plan of its own
(its products are in P's expansion); one `create` call creates the cards of P and of its
companions, one audit row with `sets` (cards created per set).
"""
import re
from collections import defaultdict
from types import SimpleNamespace

import sqlalchemy as sa
from pydantic import ValidationError

from app import db
from app.models.card import RbCard
from app.models.cardmarket import RbcmExpansion, RbcmIgnored, RbcmProduct, RbcmProductCardMap
from app.models.set import RbSet
from app.schemas.admin import AdminCardCreate
from app.services import cardmarket_matcher as matcher
from app.services import catalog_admin
from app.services.cardmarket_log import iso

PROMO_SUFFIX = 'X'
# The card fields a promo card copies from its base card: everything but the image (the
# owner uploads the promo images later).
CLONE_FIELDS = ('name', 'domain', 'type', 'tags', 'energy', 'power', 'might', 'ability',
                'rarity', 'artist')

CREATE, EXISTS, MANUAL = 'create', 'exists', 'manual'
# Why an item has its status: the promo card is a copy of its base card (`clone`) or is in the
# catalog (`in_catalog`); a manual product has no base card of its name (`no_base_card`), comes
# after the last slot of its cards (`no_slot`), has no Cardmarket card group (`no_metacard`,
# the matcher skips it) or its base card does not pass the card checks (`invalid_base`).
# A PLAT product (CM-k) can also have several origin cards of its name (`ambiguous_base`).
CLONE, IN_CATALOG = 'clone', 'in_catalog'
NO_BASE_CARD, NO_SLOT, NO_METACARD, INVALID_BASE, AMBIGUOUS_BASE = (
    'no_base_card', 'no_slot', 'no_metacard', 'invalid_base', 'ambiguous_base')
# The set of the plated cards (CM-k, owner decision 2026-11-24).
PLATED_SET = 'PLAT'
_PLAIN_ID = re.compile(r'^\d+$')
# The id of a plated card: the origin set and number, a variant letter allowed (`sfd189`,
# `ogn066a`); `189` is the old format (CM-k2: a stray card).
_PLATED_ID = re.compile(r'^[a-z]+\d+[a-z]*$', re.IGNORECASE)

_MANUAL_TEXT = {
    NO_SLOT: 'no card slot left: link it by hand',
    NO_BASE_CARD: 'no card of this name in {base}',
    NO_METACARD: 'Cardmarket gives it no card group',
    INVALID_BASE: 'its base card cannot be copied',
    AMBIGUOUS_BASE: 'a base card of this name in several sets: {candidates}',
}
_PLATED_TEXT = {
    NO_SLOT: 'no card slot left: link it by hand',
    NO_BASE_CARD: 'no card of this name in any set',
    AMBIGUOUS_BASE: 'several cards of this name: {candidates}',
    INVALID_BASE: 'its origin card cannot be copied',
}


class SetRefused(Exception):
    """The set is unknown, not a promo set, without its base set or without a mapped
    Cardmarket expansion; `message` says which."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ProductsRefused(Exception):
    """Some products of a create call are not unmatched products of the set (`unknown`) or
    get no promo card (`manual`); nothing is written."""

    def __init__(self, message: str, unknown: list, manual: list):
        super().__init__(message)
        self.message, self.unknown, self.manual = message, unknown, manual


def base_of(set_id: str) -> str | None:
    """`OGN` for `OGNX`; None when the id is not a promo id (it must end with `X`)."""
    if len(set_id) > 1 and set_id.endswith(PROMO_SUFFIX):
        return set_id[:-len(PROMO_SUFFIX)]
    return None


def companions_of(set_id: str, sets: dict) -> list[tuple[RbSet, RbSet]]:
    """`[(companion set, its base set)]` of a promo set (CM-o): the sets of
    `cardmarket_matcher.COMPANION_SETS[set_id]` that exist with their base set, in order."""
    result = []
    for extra in matcher.COMPANION_SETS.get(set_id, ()):
        extra_base = base_of(extra)
        if extra in sets and extra_base in sets:
            result.append((sets[extra], sets[extra_base]))
    return result


def _holder_of(set_id: str) -> str | None:
    """The promo set whose expansion holds the products of the companion `set_id` (OGSX ->
    OGNX), or None."""
    return next((owner for owner, extras in matcher.COMPANION_SETS.items()
                 if set_id in extras), None)


def _set_header(promo: RbSet, base: RbSet | None, expansions: list, companions=()) -> dict:
    header = {'id': promo.rbset_id, 'name': promo.rbset_name,
              'base': base.rbset_id if base is not None else None,
              'base_name': base.rbset_name if base is not None else None,
              'expansions': sorted(expansions)}
    if companions:
        header['companions'] = [{'id': extra.rbset_id, 'name': extra.rbset_name,
                                 'base': extra_base.rbset_id,
                                 'base_name': extra_base.rbset_name}
                                for extra, extra_base in companions]
    return header


def _all_sets() -> dict:
    return {row.rbset_id: row for row in db.session.execute(sa.select(RbSet)).scalars()}


def _check_set(set_id: str) -> tuple[RbSet, RbSet | None, list, dict]:
    """`(promo set, base set, mapped expansion ids, every set by id)` of a usable promo set or
    of PLAT (no base set), or SetRefused. Two statements."""
    base_id = base_of(set_id)
    sets = _all_sets()
    if set_id not in sets:
        raise SetRefused(f"Set '{set_id}' does not exist.")
    if set_id != PLATED_SET:
        if base_id is None:
            raise SetRefused(f'{set_id} is not a promo set: a promo set id is its base set id '
                             f'followed by X (OGN -> OGNX).')
        if base_id not in sets:
            raise SetRefused(f'The base set {base_id} of {set_id} does not exist.')
    expansions = list(db.session.execute(
        sa.select(RbcmExpansion.rbexp_id).where(RbcmExpansion.rbexp_rbset_id == set_id))
        .scalars())
    if not expansions:
        holder = _holder_of(set_id)
        if holder is not None:
            raise SetRefused(f'{set_id} has no Cardmarket expansion of its own: its products '
                             f'are in {holder}.')
        raise SetRefused(f'No Cardmarket expansion is mapped to {set_id}: map it in the '
                         f'Expansions tab first.')
    return sets[set_id], sets.get(base_id) if set_id != PLATED_SET else None, expansions, sets


def _latest_date():
    return db.session.execute(sa.select(sa.func.max(RbcmProduct.rbprd_date))).scalar()


class _Plans:
    """The plans of several promo sets `[(promo, base, expansion ids)]` (PLAT: base None)
    from one read of the latest load: products, the cards of the base and promo sets and of
    their companions (CM-o) (every card when PLAT is one of them: its origins can be in any
    set), the taken slots of the promo sets and their companions and the prices. Six statements
    whatever the number of sets and products. `sets` = every set by id (the promo sets are
    never origins of a plated card)."""

    def __init__(self, promos, sets=None):
        self.date = _latest_date()
        self.promos = promos
        self.set_ids = set(sets or {})
        self.companions = {promo.rbset_id: companions_of(promo.rbset_id, sets or {})
                           for promo, base, _exps in promos if base is not None}
        extra_ids = {one.rbset_id for pairs in self.companions.values()
                     for extra, extra_base in pairs for one in (extra, extra_base)}
        target_ids = [promo.rbset_id for promo, _b, _e in promos] + sorted(
            extra.rbset_id for pairs in self.companions.values() for extra, _eb in pairs)
        exp_to_set = {exp: promo.rbset_id for promo, _base, exps in promos for exp in exps}
        self.products = defaultdict(list)
        if self.date is None or not exp_to_set:
            self.cards, self.index, self.taken, self.prices = [], {}, set(), {}
            return
        mapped = sa.exists().where(
            RbcmProductCardMap.rbpcm_id_product == RbcmProduct.rbprd_id_product)
        ignored = sa.exists().where(RbcmIgnored.rbig_id_product == RbcmProduct.rbprd_id_product,
                                    RbcmIgnored.rbig_name == RbcmProduct.rbprd_name)
        rows = db.session.execute(
            sa.select(RbcmProduct).where(
                RbcmProduct.rbprd_date == self.date, RbcmProduct.rbprd_type == 'single',
                RbcmProduct.rbprd_id_expansion.in_(list(exp_to_set)), ~mapped, ~ignored)
            .order_by(RbcmProduct.rbprd_id_product)).scalars().all()
        for product in rows:
            self.products[exp_to_set[product.rbprd_id_expansion]].append(product)
        cards = sa.select(RbCard)
        if all(base is not None for _p, base, _e in promos):
            cards = cards.where(RbCard.rbcar_rbset_id.in_(
                {promo.rbset_id for promo, _b, _e in promos}
                | {base.rbset_id for _p, base, _e in promos} | extra_ids))
        self.cards = db.session.execute(cards).scalars().all()
        self.index = matcher._build_card_index(self.cards)
        self.taken = set(db.session.execute(sa.select(
            RbcmProductCardMap.rbpcm_rbset_id, RbcmProductCardMap.rbpcm_rbcar_id,
            RbcmProductCardMap.rbpcm_foil).where(
                RbcmProductCardMap.rbpcm_rbset_id.in_(target_ids))).all())
        self.prices = matcher._get_latest_prices([p.rbprd_id_product for p in rows])

    def price(self, product):
        value = self.prices.get(product.rbprd_id_product)
        return float(value) if value is not None else None

    def _order(self, product):
        """Products of one card group: by price ascending, the unpriced ones last (CM-m S5:
        an unpriced product is the highest rarity), then by id."""
        return matcher.price_order(self.price(product)), product.rbprd_id_product

    def items(self, promo: RbSet, base: RbSet | None) -> list[dict]:
        """The items of one promo set: one per promo card (the products it absorbs), one per
        manual product; by product name, then price. PLAT (base None): `_plated_items`."""
        if base is None:
            return _sorted_items(self._plated_items(promo))
        p_id = promo.rbset_id
        # (target set, its base set): the promo set first, then its companions (CM-o)
        target_sets = [(p_id, base.rbset_id)] + [
            (extra.rbset_id, extra_base.rbset_id)
            for extra, extra_base in self.companions.get(p_id, [])]
        in_target = {set_id: {card.rbcar_id.lower(): card for card in self.cards
                              if card.rbcar_rbset_id == set_id} for set_id, _b in target_sets}
        groups, loose = defaultdict(list), []
        for product in self.products.get(p_id, []):
            if product.rbprd_id_metacard:
                groups[product.rbprd_id_metacard].append(product)
            else:
                loose.append(product)
        targets, manual = {}, []
        for products in groups.values():
            self._pair(products, target_sets, in_target, targets, manual)
        manual.extend((product, NO_METACARD, None, None) for product in loose)

        items = [self._target_item(target, target['set_id']) for target in targets.values()]
        for product, reason, card, candidates in manual:
            item = self._manual_item(product, reason, card)
            if candidates is not None:
                item['candidates'] = [_card_brief(one) for one in candidates]
            items.append(item)
        return _sorted_items(items)

    def _plated_items(self, plated: RbSet) -> list[dict]:
        """The items of PLAT (CM-k, CM-k2): the unmatched singles (a card group is not needed)
        grouped by name, each name paired with its plated cards (`_plated_targets`): products
        by price ascending (unpriced last, CM-m S5), targets by the rank of the plated card,
        one product per plated card (its first free slot); the products left over are
        `no_slot` (with the origin of the last printing). Every item carries `candidates` and
        `stray_cards`."""
        p_id = plated.rbset_id
        promo_ids = {set_id for set_id in self.set_ids if base_of(set_id) in self.set_ids}
        origins = matcher._build_card_index([
            card for card in self.cards
            if card.rbcar_rbset_id != p_id and card.rbcar_rbset_id not in promo_ids
            and _PLAIN_ID.match(card.rbcar_id or '') and not matcher._is_rune(card)])
        in_plated = [card for card in self.cards if card.rbcar_rbset_id == p_id]
        by_name = matcher._build_card_index(in_plated)
        by_id = {card.rbcar_id.lower(): card for card in in_plated}
        groups = defaultdict(list)
        for product in self.products.get(p_id, []):
            groups[matcher.normalize_name(product.rbprd_name)].append(product)
        items = []
        for name, products in groups.items():
            products = sorted(products, key=self._order)
            found = sorted(_unique(origins.get(name, [])) if name else [],
                           key=lambda c: (c.rbcar_rbset_id, c.rbcar_id))
            same_name = _unique(by_name.get(name, [])) if name else []
            stray = sorted(card.rbcar_id for card in same_name
                           if not _PLATED_ID.match(card.rbcar_id or ''))
            hint = {'stray_cards': stray}
            targets = _plated_targets(found, same_name, by_id)
            if targets is None:
                reason = AMBIGUOUS_BASE if found else NO_BASE_CARD
                items.extend({**self._manual_item(product, reason, None),
                              'candidates': [_card_brief(card) for card in found], **hint}
                             for product in products)
                continue
            ordered = sorted(targets, key=lambda target: matcher.card_rank_key(
                target['card'] or _clone_shape(target['base'], p_id, target['key'])))
            free = []
            for target in ordered:
                shape = target['card'] or _clone_shape(target['base'], p_id, target['key'])
                slots = matcher._expand_slots(shape, taken=self.taken)
                if slots:
                    free.append((target, slots[0][1]))
            for product, (target, foil) in zip(products, free):
                items.append({**self._target_item({**target, 'products': [(product, foil)]},
                                                  p_id), 'candidates': [], **hint})
            last_base = next((target['base'] for target in reversed(ordered)
                              if target['base'] is not None), None)
            items.extend({**self._manual_item(product, NO_SLOT, last_base), 'candidates': [],
                          **hint} for product in products[len(free):])
        return items

    def _pair(self, products, target_sets, in_target, targets, manual):
        """Pair the products of one card group with the promo cards of their name: the base
        cards copied (or the promo card already there), ranked as the promo card. The target
        set is the one of `target_sets` (`[(set, base set)]`, the promo set first, CM-o) whose
        base set has cards of the name; several -> `ambiguous_base`; none -> the first with a
        promo card of the name, else the promo set."""
        names = {matcher.normalize_name(p.rbprd_name) for p in products} - {''}
        found, seen = [], set()
        for name in sorted(names):
            for card in self.index.get(name, []):
                key = (card.rbcar_rbset_id, card.rbcar_id)
                if key not in seen:
                    seen.add(key)
                    found.append(card)
        in_sets = {card.rbcar_rbset_id for card in found}
        with_base = [pair for pair in target_sets if pair[1] in in_sets]
        if len(with_base) > 1:
            bases = {b_id for _t, b_id in with_base}
            candidates = sorted((card for card in found if card.rbcar_rbset_id in bases),
                                key=lambda card: (card.rbcar_rbset_id, card.rbcar_id))
            manual.extend((product, AMBIGUOUS_BASE, None, candidates)
                          for product in sorted(products, key=self._order))
            return
        p_id, b_id = (with_base[0] if with_base else next(
            (pair for pair in target_sets if pair[0] in in_sets), target_sets[0]))
        in_promo = in_target[p_id]
        group_targets = {}
        for card in found:
            if card.rbcar_rbset_id == p_id:
                group_targets.setdefault(card.rbcar_id.lower(), {'card': card, 'base': None})
        for base in (card for card in found if card.rbcar_rbset_id == b_id):
            key = base.rbcar_id.lower()
            if key in group_targets:
                group_targets[key]['base'] = group_targets[key]['base'] or base
            elif key in in_promo:                     # the id is taken by another promo card
                group_targets[key] = {'card': in_promo[key], 'base': base}
            else:
                group_targets[key] = {'card': None, 'base': base}
        ordered = sorted(group_targets.items(), key=lambda pair: matcher.card_rank_key(
            pair[1]['card'] or _clone_shape(pair[1]['base'], p_id, pair[0])))
        prices = sorted(products, key=self._order)
        if not ordered:
            manual.extend((product, NO_BASE_CARD, None, None) for product in prices)
            return
        slots = []
        for key, target in ordered:
            shape = target['card'] or _clone_shape(target['base'], p_id, key)
            slots.extend((key, target, foil)
                         for _card, foil in matcher._expand_slots(shape, taken=self.taken))
        for product, (key, target, foil) in zip(prices, slots):
            entry = targets.setdefault((p_id, key), {'key': key, 'set_id': p_id,
                                                     'card': target['card'],
                                                     'base': target['base'], 'products': []})
            entry['base'] = entry['base'] or target['base']
            entry['products'].append((product, foil))
        last_base = next((target['base'] for _key, target in reversed(ordered)
                          if target['base'] is not None), None)
        manual.extend((product, NO_SLOT, last_base, None) for product in prices[len(slots):])

    def _target_item(self, target, p_id) -> dict:
        products = sorted(target['products'], key=lambda pair: self._order(pair[0]))
        first = products[0][0]
        base = target['base']
        if target['card'] is not None:
            status, reason, clone = EXISTS, IN_CATALOG, None
        else:
            clone = _clone_body(base, p_id, target['key'])
            status, reason = (CREATE, CLONE) if clone is not None else (MANUAL, INVALID_BASE)
        return {
            'product_id': first.rbprd_id_product,
            'product_ids': [product.rbprd_id_product for product, _foil in products],
            'product_name': first.rbprd_name, 'price': self.price(first),
            'expansion_id': first.rbprd_id_expansion,
            'products': [{'id': product.rbprd_id_product, 'name': product.rbprd_name,
                          'price': self.price(product), 'foil': foil}
                         for product, foil in products],
            'base': _card_brief(base),
            'proposed': (None if status == MANUAL else
                         {'set_id': p_id, 'card_id': target['card'].rbcar_id
                          if target['card'] is not None else target['key']}),
            'status': status, 'reason': reason, '_clone': clone,
        }

    def _manual_item(self, product, reason, base) -> dict:
        return {
            'product_id': product.rbprd_id_product, 'product_ids': [product.rbprd_id_product],
            'product_name': product.rbprd_name, 'price': self.price(product),
            'expansion_id': product.rbprd_id_expansion,
            'products': [{'id': product.rbprd_id_product, 'name': product.rbprd_name,
                          'price': self.price(product), 'foil': None}],
            'base': _card_brief(base), 'proposed': None,
            'status': MANUAL, 'reason': reason, '_clone': None,
        }


def _sorted_items(items: list[dict]) -> list[dict]:
    """By product name, then price (unpriced last), then product id."""
    return sorted(items, key=lambda item: (item['product_name'].lower(), item['price'] is None,
                                           item['price'] or 0, item['product_id']))


def _unique(cards) -> list:
    seen, result = set(), []
    for card in cards:
        key = (card.rbcar_rbset_id, card.rbcar_id)
        if key not in seen:
            seen.add(key)
            result.append(card)
    return result


def _plated_key(origin: RbCard) -> str:
    """The card id of the plated copy of `origin`: SFD/189 -> `sfd189`."""
    return f'{origin.rbcar_rbset_id}{origin.rbcar_id}'.lower()


def _plated_targets(found: list, same_name: list, by_id: dict) -> list[dict] | None:
    """The plated cards of one name `[{key, card, base}]` (`card` = the PLAT card already in
    the catalog, else None), or None when the name has none (`ambiguous_base` when it has
    origin cards, else `no_base_card`).

    Origins all in one set (CM-k2): one target per origin printing, `<origin set><number>`.
    Origins in several sets (a reprint) or none: the one PLAT card of the name with an id of
    the `<set><number>` form settles it; a PLAT card with an id of another form (the old
    `PLAT/189`) never counts: it is a stray card the admin deletes."""
    if found and len({card.rbcar_rbset_id for card in found}) == 1:
        return [{'key': _plated_key(origin), 'card': by_id.get(_plated_key(origin)),
                 'base': origin} for origin in found]
    proper = [card for card in same_name if _PLATED_ID.match(card.rbcar_id or '')]
    if len(proper) != 1:
        return None
    key = proper[0].rbcar_id.lower()
    return [{'key': key, 'card': proper[0],
             'base': next((one for one in found if _plated_key(one) == key), None)}]


def _manual_text(item: dict, base: RbSet | None, companions=()) -> str:
    """Why a product gets no card, for the 400 of `create` (`companions`: CM-o, their base
    sets are named with the promo set's: `OGN or OGS`)."""
    candidates = ', '.join(f"{one['set_id']}-{one['card_id']}"
                           for one in item.get('candidates', []))
    if base is None:
        return _PLATED_TEXT[item['reason']].format(candidates=candidates)
    bases = ' or '.join([base.rbset_id] + [extra_base.rbset_id
                                           for _extra, extra_base in companions])
    return _MANUAL_TEXT[item['reason']].format(base=bases, candidates=candidates)


def _clone_shape(base: RbCard, p_id: str, key: str):
    """What the matcher reads of the promo card a base card becomes (rank and slots)."""
    return SimpleNamespace(rbcar_rbset_id=p_id, rbcar_id=key, rbcar_rarity=base.rbcar_rarity,
                           rbcar_type=base.rbcar_type, rbcar_name=base.rbcar_name)


def _clone_body(base: RbCard, p_id: str, key: str):
    """The `AdminCardCreate` of the copy of `base` in the promo set, or None when the base card
    does not pass the card checks."""
    try:
        return AdminCardCreate(set_id=p_id, card_id=key, **{
            field: getattr(base, catalog_admin.card_column(field)) for field in CLONE_FIELDS})
    except ValidationError:
        return None


def _card_brief(card) -> dict | None:
    if card is None:
        return None
    return {'set_id': card.rbcar_rbset_id, 'card_id': card.rbcar_id, 'name': card.rbcar_name,
            'rarity': card.rbcar_rarity, 'type': card.rbcar_type}


def _public(item: dict) -> dict:
    return {key: value for key, value in item.items() if not key.startswith('_')}


def _summary(items) -> dict:
    count = defaultdict(int)
    for item in items:
        count[item['status']] += len(item['product_ids'])
    return {'cards_to_create': sum(1 for item in items if item['status'] == CREATE),
            'products_to_create': count[CREATE], 'exists': count[EXISTS],
            'manual': count[MANUAL], 'products': sum(count.values())}


def promo_sets() -> dict:
    """The usable promo sets (an id ending with X, its base set, a mapped expansion) and PLAT
    (with a mapped expansion; base null), by id, with the products whose card is missing and
    the cards to create (those of its companion sets included, CM-o: the header lists them as
    `companions`). Eight statements whatever the number of sets and products."""
    by_set = defaultdict(list)
    for exp_id, set_id in db.session.execute(
            sa.select(RbcmExpansion.rbexp_id, RbcmExpansion.rbexp_rbset_id)
            .where(RbcmExpansion.rbexp_rbset_id.isnot(None))).all():
        by_set[set_id].append(exp_id)
    sets = _all_sets() if by_set else {}
    promos = []
    for set_id in sorted(by_set):
        if set_id not in sets:
            continue
        if set_id == PLATED_SET:
            promos.append((sets[set_id], None, by_set[set_id]))
        elif base_of(set_id) in sets:
            promos.append((sets[set_id], sets[base_of(set_id)], by_set[set_id]))
    plans = _Plans(promos, sets)
    result = []
    for promo, base, exps in promos:
        summary = _summary(plans.items(promo, base))
        result.append({**_set_header(promo, base, exps,
                                     plans.companions.get(promo.rbset_id, ())),
                       'products_missing': summary['products_to_create'],
                       'cards_to_create': summary['cards_to_create']})
    return {'date': iso(plans.date) if plans.date else None, 'sets': result}


def _plan(set_id: str):
    promo, base, exps, sets = _check_set(set_id)
    plans = _Plans([(promo, base, exps)], sets)
    return (promo, base, exps, plans.companions.get(promo.rbset_id, []), plans.date,
            plans.items(promo, base))


def plan(set_id: str) -> dict:
    """The plan of one promo set or of PLAT: `{set, date, items, summary}` (a PLAT item also
    has `candidates`: the origin cards of an `ambiguous_base` product, and `stray_cards`: the
    ids of the PLAT cards of its name with the old id format); SetRefused for a set
    that is not a usable promo set (a companion set, CM-o, names the set holding its
    products). Items of a companion set carry its id in `proposed.set_id`; an `ambiguous_base`
    item of a promo set carries `candidates` (its base cards in several base sets). Eight
    statements whatever the number of products. Writes nothing."""
    promo, base, exps, companions, date, items = _plan(set_id)
    return {'set': _set_header(promo, base, exps, companions),
            'date': iso(date) if date else None,
            'items': [_public(item) for item in items], 'summary': _summary(items)}


def create(set_id: str, product_ids) -> dict:
    """Create the promo cards of the items holding `product_ids` (any product of an item
    chooses its card) in the caller's transaction, through `catalog_admin.create_cards`; an
    item whose card exists is skipped. SetRefused, ProductsRefused (unknown or manual products,
    nothing written). Returns `{created, skipped, audit}` (`audit` = the details of the one
    audit row of the call; CM-o: `sets` = the cards created per set when the set has
    companions). Does not commit."""
    promo, base, _exps, companions, _date, items = _plan(set_id)
    by_product = {pid: item for item in items for pid in item['product_ids']}
    wanted = list(dict.fromkeys(product_ids))
    unknown = sorted(pid for pid in wanted if pid not in by_product)
    manual = sorted(pid for pid in wanted
                    if pid in by_product and by_product[pid]['status'] == MANUAL)
    if unknown or manual:
        parts = []
        noun = 'promo card' if base is not None else 'plated card'
        if manual:
            parts.append(f'These products get no {noun}: ' + ', '.join(
                f'{pid} ({_manual_text(by_product[pid], base, companions)})'
                for pid in manual) + '.')
        if unknown:
            parts.append(f'These products are not unmatched products of {promo.rbset_id}: '
                         + ', '.join(str(pid) for pid in unknown) + '.')
        raise ProductsRefused(' '.join(parts), unknown, manual)

    chosen = list({id(by_product[pid]): by_product[pid] for pid in wanted}.values())
    to_create = [item for item in chosen if item['status'] == CREATE]
    skipped = [item for item in chosen if item['status'] == EXISTS]
    cards = catalog_admin.create_cards([item['_clone'] for item in to_create])
    created = [{'set_id': card.rbcar_rbset_id, 'card_id': card.rbcar_id, 'name': card.rbcar_name,
                'base': {'set_id': item['base']['set_id'], 'card_id': item['base']['card_id']},
                'product_ids': item['product_ids']}
               for card, item in zip(cards, to_create)]
    audit = {'set_id': promo.rbset_id, 'base': base.rbset_id if base is not None else None,
             'created': len(created),
             'skipped': len(skipped), 'products': len(wanted),
             'cards': [card['card_id'] for card in created][:200]}
    if companions:
        audit['sets'] = {one: sum(1 for card in created if card['set_id'] == one)
                         for one in [promo.rbset_id] + [extra.rbset_id
                                                        for extra, _b in companions]}
    return {
        'created': created,
        'skipped': [{'set_id': item['proposed']['set_id'],
                     'card_id': item['proposed']['card_id'], 'reason': item['reason'],
                     'product_ids': item['product_ids']} for item in skipped],
        'audit': audit,
    }
