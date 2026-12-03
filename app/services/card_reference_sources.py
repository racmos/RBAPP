"""Parsers of the two card reference sources (F13-i G3 S1): pure functions, no network, no Flask.

Each source's raw card becomes the same record, in the catalog's vocabulary:

    {set, id, name, type, domain, energy, power, might, rarity}

- `set` / `id`: our ids (`map_card_id`): the source id `RAD-106` is set `RAD`, card `106`
  (no zero padding: `VEN-058` -> `58`), alternate arts keep a lower-case letter (`OGN-066a`,
  `VEN-021A` -> `66a`, `21a`), signed printings `SFD-227-STAR` -> `227s`, runes `RAD-R04A` ->
  `r04a`, tokens `RAD-T02` -> `t02`, special prints `RAD-SP1` -> `sp1`, as the Riot scraper
  (`riot_scraper.card_key`) stores them. Any other id (promos `-P`, oversized `/298`, token
  variants `T01g`, `-Worlds`) cannot be mapped and is dropped.
- `name`: the printed name as we store it: "Name, Subtitle" ("Ahri - Alluring" -> "Ahri,
  Alluring"); a Legend keeps only its title ("Ahri - Nine-Tailed Fox" -> "Nine-Tailed Fox").
- `type`: the supertypes, then the base types in `CARD_TYPES` order, joined with a space
  ("Champion Unit", "Unit Gear", "Basic Rune", "Token Gear"); every Legend is "Legend"
  (`riot_scraper.normalise_type`).
- `domain`: the domains in `DOMAINS` order joined with a space ("Fury Chaos", "Calm Mind");
  a Battlefield has none (the catalog stores none); no domain is None.
- `energy` / `power` / `might`: ints or None. A stat the card type does not have (Legend,
  Rune, Battlefield: none; Spell: no might) is None when the source gives 0 or nothing; a
  non-zero value is kept (it shows a source error). A Gear's might is its equip bonus.
- `rarity`: one of `RARITIES`; Piltover's own "Unknown" is None.

A card with a type word, domain or rarity outside our vocabulary is dropped (`unknown_value`),
as are promos (`promo`), unmappable ids (`unknown_id`), records that are not cards
(`malformed`) and repeats of a card already read (`duplicate`).
"""
from __future__ import annotations

import json
import re
from collections import Counter
from typing import Callable, NamedTuple, Optional

from app.schemas.game_domain import CARD_TYPES, DOMAINS, RARITIES, SUPERTYPES

FIELDS = ('set', 'id', 'name', 'type', 'domain', 'energy', 'power', 'might', 'rarity')

# Source set code -> our set code, for codes that differ (none known on 2026-12-03: both
# sources use our codes for the base sets). A code not listed is used as it is.
SET_ALIASES: dict[str, str] = {}

# Stats each base type has (a token without a base type keeps every stat as given).
_STATS = {
    'Unit': {'energy', 'power', 'might'},
    'Spell': {'energy', 'power'},
    'Gear': {'energy', 'power', 'might'},
    'Legend': set(),
    'Rune': set(),
    'Battlefield': set(),
}

_SET = r'(?P<set>[A-Za-z][A-Za-z0-9]*)'
_ID_RULES = (
    (re.compile(_SET + r'-(?P<n>\d+)(?P<x>[A-Za-z]?)'),
     lambda m: str(int(m['n'])) + m['x'].lower()),
    (re.compile(_SET + r'-(?P<n>\d+)-STAR', re.IGNORECASE), lambda m: f"{int(m['n'])}s"),
    (re.compile(_SET + r'-R(?P<n>\d+)(?P<x>[A-Za-z]?)', re.IGNORECASE),
     lambda m: f"r{m['n']}{m['x'].lower()}"),
    (re.compile(_SET + r'-T(?P<n>\d+)', re.IGNORECASE), lambda m: f"t{m['n']}"),
    (re.compile(_SET + r'-SP(?P<n>\d+)', re.IGNORECASE), lambda m: f"sp{m['n']}"),
)

_NEXT_PUSH = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')
_VARIANTS = re.compile(r'"variants":\[')
_HAS_NEXT = re.compile(r'"totalPages":\d+,"hasNext":(true|false)')


class SourceFormatError(ValueError):
    """The source answered something that is not in its known format."""


class Parsed(NamedTuple):
    """Records of one source: `read` raw cards, `dropped` by reason."""
    cards: list[dict]
    read: int
    dropped: Counter


class PiltoverPage(NamedTuple):
    variants: list[dict]
    has_next: Optional[bool]          # None when the page has no pagination data


def map_card_id(raw) -> Optional[tuple[str, str]]:
    """`(set, card id)` of a source id in our convention, or None when it cannot be mapped."""
    if not isinstance(raw, str):
        return None
    for pattern, card_id in _ID_RULES:
        match = pattern.fullmatch(raw.strip())
        if match:
            code = match['set'].upper()
            return SET_ALIASES.get(code, code), card_id(match)
    return None


def collect(raw_cards, normalise: Callable[[object], tuple]) -> Parsed:
    """Normalise every raw card; the first record of a `(set, id)` wins."""
    cards, seen, dropped, read = [], set(), Counter(), 0
    for raw in raw_cards:
        read += 1
        card, reason = normalise(raw)
        if card is not None and (card['set'], card['id']) in seen:
            card, reason = None, 'duplicate'
        if card is None:
            dropped[reason] += 1
            continue
        seen.add((card['set'], card['id']))
        cards.append(card)
    return Parsed(cards, read, dropped)


# --- dotgg / riftbound.gg bulk API -------------------------------------------------------

def parse_dotgg(text: str) -> Parsed:
    """The JSON answer of `getcards?game=riftbound` (a list of cards) as records."""
    try:
        data = json.loads(text)
    except ValueError as err:
        raise SourceFormatError('not JSON') from err
    if not isinstance(data, list):
        raise SourceFormatError('not a list of cards')
    return collect(data, normalise_dotgg)


def normalise_dotgg(entry) -> tuple[Optional[dict], Optional[str]]:
    """`(record, None)` or `(None, drop reason)` for one dotgg card."""
    if not isinstance(entry, dict) or not isinstance(entry.get('id'), str):
        return None, 'malformed'
    if str(entry.get('promo') or '0') != '0':
        return None, 'promo'
    key = map_card_id(entry['id'])
    if key is None:
        return None, 'unknown_id'
    types = entry.get('type') or []
    colors = entry.get('color') or []
    if not isinstance(types, list) or not isinstance(colors, list):
        return None, 'malformed'
    return _record(key, entry.get('name'), _words(entry.get('supertype')), types, colors,
                   energy=entry.get('cost'), power=entry.get('power'),
                   might=entry.get('might'), bonus=entry.get('mightBonus'),
                   rarity=entry.get('rarity'))


# --- Piltover Archive card pages -------------------------------------------------------------

def parse_piltover_page(html: str) -> PiltoverPage:
    """The cards of one `/cards?page=N` page: the Next.js flight data the page carries in
    `self.__next_f.push([1, "..."])` scripts, joined, then every `"variants":[...]` array whose
    items are printings (they have a `variantNumber`; the facet list of the same name is not)."""
    chunks = _NEXT_PUSH.findall(html or '')
    if not chunks:
        raise SourceFormatError('no page data')
    try:
        flight = ''.join(json.loads(chunk) for chunk in chunks)
    except ValueError as err:
        raise SourceFormatError('unreadable page data') from err
    decoder, variants = json.JSONDecoder(), []
    for match in _VARIANTS.finditer(flight):
        try:
            items, _ = decoder.raw_decode(flight, match.end() - 1)
        except ValueError:
            continue
        variants += [item for item in items
                     if isinstance(item, dict) and 'variantNumber' in item]
    has_next = _HAS_NEXT.search(flight)
    return PiltoverPage(variants, None if has_next is None else has_next.group(1) == 'true')


def normalise_piltover(variant) -> tuple[Optional[dict], Optional[str]]:
    """`(record, None)` or `(None, drop reason)` for one Piltover Archive printing."""
    card = variant.get('card') if isinstance(variant, dict) else None
    if not isinstance(card, dict):
        return None, 'malformed'
    kinds = variant.get('variantTypes') or [variant.get('variantType')]
    if 'Promo' in kinds:
        return None, 'promo'
    key = map_card_id(variant.get('variantNumber'))
    if key is None:
        return None, 'unknown_id'
    types = card.get('types') or ([card['type']] if card.get('type') else [])
    colors = card.get('colors') or []
    if not isinstance(types, list) or not isinstance(colors, list):
        return None, 'malformed'
    names = [c.get('name') if isinstance(c, dict) else c for c in colors]
    rarity = variant.get('rarity')
    return _record(key, card.get('name'), _words(card.get('super')), types, names,
                   energy=card.get('energy'), power=card.get('power'), might=card.get('might'),
                   bonus=card.get('mightBonus'), rarity=None if rarity == 'Unknown' else rarity)


# --- the shared record ------------------------------------------------------------------

def _record(key, name, supertypes, types, domains, *, energy, power, might, bonus, rarity):
    base = _vocabulary(types, CARD_TYPES)
    supers = _vocabulary(supertypes, SUPERTYPES)
    found_domains = _vocabulary(domains, DOMAINS)
    if None in (base, supers, found_domains) or (rarity and rarity not in RARITIES):
        return None, 'unknown_value'
    base = sorted(set(base), key=CARD_TYPES.index)
    if 'Legend' in base:
        card_type = 'Legend'
    else:
        card_type = ' '.join(list(dict.fromkeys(supers)) + base) or None
    domain = ' '.join(sorted(set(found_domains), key=DOMAINS.index)) or None
    if 'Battlefield' in base:
        domain = None
    stats = set().union(*(_STATS[t] for t in base)) if base else {'energy', 'power', 'might'}
    might_value = _int(might)
    if 'Unit' not in base and 'Gear' in base:
        might_value = _int(bonus) or _int(might) or None
    return {
        'set': key[0], 'id': key[1],
        'name': _name(name, 'Legend' in base),
        'type': card_type, 'domain': domain,
        'energy': _stat(_int(energy), 'energy' in stats),
        'power': _stat(_int(power), 'power' in stats),
        'might': _stat(might_value, 'might' in stats),
        'rarity': rarity or None,
    }, None


def _vocabulary(values, known) -> Optional[list[str]]:
    """`values` in the canonical spelling of `known`, or None when one is not known."""
    out = []
    for value in values or []:
        if not isinstance(value, str):
            return None
        word = value.strip()
        if not word:
            continue
        match = next((k for k in known if k.lower() == word.lower()), None)
        if match is None:
            return None
        out.append(match)
    return out


def _words(text) -> list[str]:
    return [w for w in re.split(r'[\s,]+', text) if w] if isinstance(text, str) else []


def _name(raw, legend: bool) -> Optional[str]:
    if not isinstance(raw, str) or not raw.strip():
        return None
    name = ' '.join(raw.split())
    for separator in (' - ', ', '):
        if separator in name:
            head, rest = name.split(separator, 1)
            if legend:
                return rest
            return f'{head}, {rest}' if separator == ' - ' else name
    return name


def _int(value) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip('-').isdigit():
        return int(value.strip())
    return None


def _stat(value: Optional[int], has_stat: bool) -> Optional[int]:
    if has_stat:
        return value
    return value or None
