"""Card catalog helpers (F2-b S2-S4, S7): the single place that turns a raw
`rbcards` row into the clean `CardSummary` every screen uses.

Parsing follows the data as stored (IMG-2, D-F2-12): domains as written,
`rbcar_type` as "<supertype…> <Type>" (or two base types, "Unit Gear": the primary
one by `TYPE_PRECEDENCE`, every one in `all_types`), tags comma-separated, ids with numeric
prefixes (`ogn_257` lives in folder `ogn/`). Base printings group all
printings of a name (F2-a `name_key`); prices and bans come from the caller.
"""
import re

from app.schemas.game_domain import CARD_TYPES, DOMAINS, RARITIES, SUPERTYPES
from app.services.bans import card_bans, name_key, upcoming_bans

_LEADING_DIGITS = re.compile(r'\d+')
_DIGIT_RUNS = re.compile(r'(\d+)')
_SPLIT_WORDS = re.compile(r'[\s,]+')
_REMINDER = re.compile(r'\([^()]*\)')
_BRACKET = re.compile(r'\[([^\[\]]*)\]')
_KEYWORD = re.compile(r"([A-Za-z][A-Za-z' -]*[A-Za-z])(?:\s+\+?\d+)?")

_COMMON_ORDER = ('common', 'uncommon')


def parse_domains(text):
    """Domains as a list, canonical casing, order kept, no duplicates."""
    if not text:
        return []
    seen = []
    for token in _SPLIT_WORDS.split(text):
        token = token.strip()
        if not token or token in seen:
            continue
        for domain in DOMAINS:
            if token.lower() == domain.lower():
                token = domain
                break
        if token not in seen:
            seen.append(token)
    return seen


# Primary type of a card with two base types (owner decision 2026-12-02): the first of
# `CARD_TYPES` among them, so Unit wins over Gear ("Unit Gear" is a Unit).
TYPE_PRECEDENCE = CARD_TYPES


def _two_types(text):
    """`(types as written, leading words)` when `text` ends with two or more distinct base
    types ("Unit Gear", "Champion Unit Gear"), else None: one-type strings keep their
    parsing unchanged."""
    if not text:
        return None
    words = text.split()
    start = len(words)
    while start > 0 and _canonical(words[start - 1], CARD_TYPES) in CARD_TYPES:
        start -= 1
    types = list(dict.fromkeys(_canonical(word, CARD_TYPES) for word in words[start:]))
    if len(types) < 2:
        return None
    return types, words[:start]


def _primary(types):
    return min(types, key=TYPE_PRECEDENCE.index)


def parse_type(text):
    """`(type, supertype)` from `rbcar_type`; unknown last word stays whole. A string with
    two base types gives the primary one (`TYPE_PRECEDENCE`)."""
    if not text or not text.strip():
        return None, None
    two = _two_types(text)
    if two:
        types, head = two
        head = [_canonical(word, SUPERTYPES) for word in head]
        return _primary(types), (' '.join(head) if head else None)
    words = text.split()
    last = words[-1]
    for known in CARD_TYPES:
        if last.lower() == known.lower():
            head = []
            for word in words[:-1]:
                for supertype in SUPERTYPES:
                    if word.lower() == supertype.lower():
                        word = supertype
                        break
                head.append(word)
            return known, (' '.join(head) if head else None)
    return text.strip(), None


def type_facets(text):
    """`(type, [supertypes])` of `rbcar_type` for facets and filters (owner feedback S18).

    Like `parse_type`, but the supertypes come one per word and a type made only of
    supertypes (a bare "Token") has no base type. Unknown words stay as written.
    """
    if not text or not text.strip():
        return None, []
    two = _two_types(text)
    if two:
        types, head = two
        return _primary(types), list(dict.fromkeys(_canonical(w, SUPERTYPES) for w in head))
    words = [_canonical(word, SUPERTYPES) for word in text.split()]
    known_type = _canonical(words[-1], CARD_TYPES)
    if known_type in CARD_TYPES:
        return known_type, list(dict.fromkeys(words[:-1]))
    if all(word in SUPERTYPES for word in words):
        return None, list(dict.fromkeys(words))
    return text.strip(), []


def _canonical(word, known):
    for value in known:
        if word.lower() == value.lower():
            return value
    return word


def all_types(text):
    """Every base type of `rbcar_type` in the order written (`CardSummary.types`):
    `['Unit', 'Gear']` for "Unit Gear"; a one-type string gives `[parse_type(text)[0]]`
    ("Token" -> `['Token']`), an empty one `[]`. The primary type is always listed."""
    two = _two_types(text)
    if two:
        return two[0]
    card_type, _ = parse_type(text)
    return [card_type] if card_type else []


def filter_types(text):
    """The types a card is listed under by the `GET /cards` type filter and facets and the
    `GET /collection` (and export) type filter (2026-12-04).

    The one place of this choice (2026-12-02, not decided by the owner): a card with two
    base types is listed under EACH of them ("Unit Gear" under Unit and under Gear). To
    list it only under its primary type, return `[type_facets(text)[0]]` for every card.
    A one-type string gives its `type_facets` type (a bare "Token" gives none).
    """
    two = _two_types(text)
    if two:
        return two[0]
    card_type, _ = type_facets(text)
    return [card_type] if card_type else []


def parse_tags(text):
    """Comma-separated tags, stripped, no empties, order kept."""
    if not text:
        return []
    seen = []
    for tag in text.split(','):
        tag = tag.strip()
        if tag and tag not in seen:
            seen.append(tag)
    return seen


def rules_card(card):
    """The fields the deck rules engine reads (`deck_rules.py`), parsed like `CardSummary`."""
    card_type, supertype = parse_type(card.rbcar_type)
    return {'name': card.rbcar_name, 'type': card_type, 'supertype': supertype,
            'domains': parse_domains(card.rbcar_domain), 'tags': parse_tags(card.rbcar_tags)}


def keywords_of(ability):
    """Game keywords of an ability text (F5-i), approximate: no column stores them.

    A keyword is a `[Name]` marker (`[Tank]`, `[Show Off]`), a trailing number dropped
    (`[Assault 2]` -> `Assault`). Reminder text in parentheses is skipped, and so are markers
    that are not two or more letters (`[2]`, `[>]`, `[A]`) and the `:rb_*:` symbols. Each
    word gets a capital first letter; distinct, in order of first appearance.
    """
    if not ability:
        return []
    text, previous = ability, None
    while text != previous:
        previous, text = text, _REMINDER.sub(' ', text)
    seen = []
    for inner in _BRACKET.findall(text):
        match = _KEYWORD.fullmatch(' '.join(inner.split()))
        if not match:
            continue
        keyword = ' '.join(word[:1].upper() + word[1:].lower()
                           for word in match.group(1).split())
        if keyword not in seen:
            seen.append(keyword)
    return seen


def card_number(card_id):
    """The leading digits of a card id as `int`, else `None`."""
    if not card_id:
        return None
    match = _LEADING_DIGITS.match(card_id)
    return int(match.group(0)) if match else None


def is_foilable(card_type, rarity):
    """Whether the card can exist as foil: never `Rune`, else common/uncommon."""
    if isinstance(card_type, str) and card_type.strip().lower() == 'rune':
        return False
    return isinstance(rarity, str) and rarity.strip().lower() in _COMMON_ORDER


def set_order(sets):
    """`{set_id: rank}` by release date ascending (NULL last), then set id."""
    ordered = sorted(sets, key=lambda s: (s.rbset_id or ''))
    ordered = sorted(ordered, key=lambda s: (s.rbset_outdat is None, s.rbset_outdat))
    return {s.rbset_id: rank for rank, s in enumerate(ordered)}


def sets_newest_first(sets):
    """Sets by release date descending, undated last, then set id (owner feedback S19)."""
    ordered = sorted(sets, key=lambda s: (s.rbset_id or ''))
    dated = sorted((s for s in ordered if s.rbset_outdat is not None),
                   key=lambda s: s.rbset_outdat, reverse=True)
    return dated + [s for s in ordered if s.rbset_outdat is None]


def natural_key(set_rank, card_id):
    """Sort key: set rank, then numeric card id (`2` before `10`, `7` before `7a`), then
    the ids without a leading number (runes `r01`, special prints `sp1`, tokens `t01`) in
    natural order (`sp2` before `sp10`).

    `re.split` with a capturing group alternates text and digits starting with text, so
    an `int` never meets a `str` in the natural part; the casefolded id breaks a tie.
    """
    number = card_number(card_id)
    text = (card_id or '').casefold()
    parts = _DIGIT_RUNS.split(text)
    natural = tuple(int(part) if index % 2 else part for index, part in enumerate(parts))
    return (set_rank, number is None, number or 0, natural, text)


def rarity_rank(rarity):
    """Rank in `RARITIES` (lowest first); unknown rarities sort last."""
    if isinstance(rarity, str):
        for rank, known in enumerate(RARITIES):
            if rarity.lower() == known.lower():
                return rank
    return len(RARITIES)


def base_printing_keys(cards, set_rank):
    """`{(set_id, card_id)}` with one base printing per card name (D-F2-4).

    Candidates are the printings whose `card_id` is all digits; without any,
    every printing of the name is a candidate. The first candidate ordered by
    `(set_rank, number, card_id)` wins.
    """
    groups = {}
    for card in cards:
        groups.setdefault(name_key(card.rbcar_name), []).append(card)

    def order_key(card):
        number = card_number(card.rbcar_id)
        return (set_rank.get(card.rbcar_rbset_id, len(set_rank)),
                number if number is not None else float('inf'),
                (card.rbcar_id or '').casefold())

    bases = set()
    for group in groups.values():
        digit_only = [card for card in group
                      if isinstance(card.rbcar_id, str) and card.rbcar_id.isdigit()]
        bases.add(min(digit_only or group, key=order_key))
    return {(card.rbcar_rbset_id, card.rbcar_id) for card in bases}


def card_summary(card, *, set_rank, base_keys, price=None, bans=None, owned=None):
    """The `CardSummary` of the API contract, keys in contract order.

    `bans` is the caller's `ban_map`: `bans` flags the bans in effect, `upcoming_bans` lists
    the upcoming ones (`{mode: ISO date}`) when the map was read with `include_upcoming`.
    Without a map no upcoming ban is read (never an extra query)."""
    parsed_type, supertype = parse_type(card.rbcar_type)
    return {
        'set_id': card.rbcar_rbset_id,
        'card_id': card.rbcar_id,
        'key': f'{card.rbcar_rbset_id}-{card.rbcar_id}',
        'number': card_number(card.rbcar_id),
        'name': card.rbcar_name,
        'domains': parse_domains(card.rbcar_domain),
        'type': parsed_type,
        'supertype': supertype,
        'type_raw': card.rbcar_type,
        'types': all_types(card.rbcar_type),
        'tags': parse_tags(card.rbcar_tags),
        'energy': card.rbcar_energy,
        'power': card.rbcar_power,
        'might': card.rbcar_might,
        'rarity': card.rbcar_rarity,
        'artist': card.rbcar_artist,
        'image_src': card.image_src,
        'image_thumb_src': None,
        'foilable': is_foilable(parsed_type, card.rbcar_rarity),
        'is_base': (card.rbcar_rbset_id, card.rbcar_id) in base_keys,
        'price': price,
        'bans': card_bans(card.rbcar_name, bans),
        'upcoming_bans': upcoming_bans(card.rbcar_name, {} if bans is None else bans),
        'owned': dict(owned) if owned is not None else {'total': 0, 'foil': 0},
    }
