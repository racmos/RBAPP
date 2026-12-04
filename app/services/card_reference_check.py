"""Cross-check of card values against the two reference snapshots (F13-i G4), pure.

No DB, no network, no Flask: the snapshots are lists of records in our vocabulary
(`card_reference_sources`: `{set, id, name, type, domain, energy, power, might, rarity}`).
The Riot sync (`riot_sync`), the change review (`change_review`, the `reference` flag) and
`flask cards audit` compare through this module only, so they agree on what a difference is.

Owner decisions 2026-12-02/04: a reference value counts only when BOTH snapshots carry the
card and agree on the field (`reference_value`); one disagreeing source is only counted.
Names are never compared. Values are normalised for comparison only (`normalise`), because the
catalog and the snapshots spell the same thing differently (measured 2026-12-04): an empty stat
and 0 (`''`, None, 0, '0'), a Battlefield's 'Colorless' and no domain, the order of the domain
words ('Order Chaos' / 'Chaos Order') and of the type words ('Unit Gear' / 'Gear Unit').
"""
from __future__ import annotations

import re
from typing import Iterable, Mapping, NamedTuple, Optional

# A promo set (`OGNX`) or `PLAT` holds copies of base cards: never compared (they inherit
# from their base card, G5). The sanity checks' rule, re-exported.
from app.services.card_sanity import is_copy  # noqa: F401

# The fields the cross-check compares, and their `rbcards` columns.
FIELDS = ('type', 'domain', 'energy', 'power', 'might', 'rarity')
NUMERIC = ('energy', 'power', 'might')
COLUMNS = {name: f'rbcar_{name}' for name in FIELDS}
FIELD_OF_COLUMN = {column: name for name, column in COLUMNS.items()}

_WORDS = re.compile(r'[\s,]+')
_COLORLESS = 'colorless'


def normalise(field: str, value):
    """`value` of `field` in a form only meant for comparing two spellings of it.

    - energy / power / might: None, '', 0 and '0' are all 0; a number (int or digits) is an
      int; any other text stays as stripped text (it equals only itself).
    - domain: the set of its words, ignoring order and case; 'Colorless' is no word, so a
      'Colorless' domain equals an empty one.
    - type: the set of its words (supertypes included), ignoring order and case.
    - rarity: the exact text; empty is None.
    """
    if field in NUMERIC:
        if value is None or isinstance(value, bool):
            return 0 if value is None else str(value)
        if isinstance(value, int):
            return value
        text = str(value).strip()
        if not text:
            return 0
        if text.lstrip('-').isdigit():
            return int(text)
        return text
    if field in ('domain', 'type'):
        words = frozenset(word.casefold() for word in _WORDS.split(str(value or '')) if word)
        return words - {_COLORLESS} if field == 'domain' else words
    if field == 'rarity':
        if value is None:
            return None
        return str(value).strip() or None
    raise ValueError(f'not a compared field: {field!r}')


def same(field: str, first, second) -> bool:
    """Whether two values of `field` are the same once normalised."""
    return normalise(field, first) == normalise(field, second)


class Lookup(NamedTuple):
    """What the two snapshots say about one card.

    `status`: `both` (both carry it), `single` (only one does) or `none`. `values`: only with
    `both`, `{field: value}` of the fields both agree on (the first snapshot's spelling, as it
    is stored in it); a field they disagree on is absent and listed in `disagree`.
    """
    status: str
    values: Optional[dict]
    disagree: tuple


def _index(cards: Iterable) -> dict:
    out: dict = {}
    for card in cards or ():
        if not isinstance(card, Mapping):
            continue
        key = (str(card.get('set') or ''), str(card.get('id') or ''))
        if all(key):
            out.setdefault(key, card)          # the first record of a card wins
    return out


def _cards(snapshot) -> list:
    return getattr(snapshot, 'cards', snapshot) or []


class References:
    """The two snapshots indexed by `(set, id)`: build it once, look up every card.

    The first one (dotgg) gives the value shown and proposed when both agree."""

    def __init__(self, first: Iterable, second: Iterable):
        self._first = _index(_cards(first))
        self._second = _index(_cards(second))

    @classmethod
    def of(cls, snapshots) -> 'References':
        """`snapshots`: a `References`, or a pair of snapshots (objects with `cards`) or of
        record lists, or a mapping `{source: snapshot}` in source order."""
        if isinstance(snapshots, References):
            return snapshots
        if isinstance(snapshots, Mapping):
            snapshots = list(snapshots.values())
        first, second = snapshots
        return cls(first, second)

    def lookup(self, set_id: str, card_id: str) -> Lookup:
        key = (set_id, card_id)
        first, second = self._first.get(key), self._second.get(key)
        if first is None or second is None:
            return Lookup('single' if (first or second) else 'none', None, ())
        values, disagree = {}, []
        for name in FIELDS:
            if same(name, first.get(name), second.get(name)):
                values[name] = first.get(name)
            else:
                disagree.append(name)
        return Lookup('both', values, tuple(disagree))


def reference_value(set_id: str, card_id: str, snapshots) -> Lookup:
    """The agreed reference values of one card (see `Lookup`)."""
    return References.of(snapshots).lookup(set_id, card_id)


def disagreements(card_values: Mapping, snapshots, fields: Iterable[str] = FIELDS) -> list:
    """`[(field, stored, reference)]` for each of `fields` where the agreed reference value
    differs from `card_values` (`{set, id, type, domain, ...}`) once normalised. Values are
    returned as given (the reference one as the snapshot stores it). A card not in both
    snapshots has none."""
    lookup = reference_value(card_values['set'], card_values['id'], snapshots)
    if lookup.status != 'both':
        return []
    return [(name, card_values.get(name), lookup.values[name])
            for name in fields
            if name in lookup.values and not same(name, card_values.get(name),
                                                  lookup.values[name])]
