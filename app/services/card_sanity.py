"""Sanity checks of the card catalog (F13-i G2): pure rules, no DB, no network, no Flask.

The rules come from the card audit of 2026-12-02 (`docs/knowledge/card-audit-2026-12-02.md`,
"Internal sanity checks"): Riot's gallery data can be wrong (Radiance: Gears typed Spell
with might, Units without might, empty types), and these checks find most of it from the
catalog alone. They only report: nothing here changes a card.

`check_cards(cards)` runs every rule over any iterable of cards (`RbCard` rows, `Row`s or
dicts with the `rbcar_*` column names or the short names `set_id`, `card_id`, `name`,
`type`, `domain`, `energy`, `power`, `might`, `rarity`, `tags`) and returns the findings
sorted by set, card number and rule. Each `rule_*` function is one rule, callable alone.
`run_checks` is the defensive wrapper the sync and the admin endpoints use: a rule that
raises is logged and counted, never raised.

Copies (a set id ending in `X`: the promo sets; and `PLAT`) are checked only by
`empty_type` and `empty_domain`: their other values are their base card's.
"""
import logging
import re
from collections import Counter, defaultdict
from functools import lru_cache
from typing import Iterable, NamedTuple

from app.schemas.game_domain import DOMAINS
from app.services import catalog
from app.services.bans import name_key

logger = logging.getLogger(__name__)


class Finding(NamedTuple):
    set_id: str
    card_id: str
    rule: str
    message: str


class CardView(NamedTuple):
    """The fields the rules read, whatever the input shape."""
    set_id: str
    card_id: str
    name: str
    type: str | None
    domain: str | None
    energy: int | None
    power: int | None
    might: int | None
    rarity: str | None
    tags: str | None


_FIELDS = (('set_id', 'rbcar_rbset_id'), ('card_id', 'rbcar_id'), ('name', 'rbcar_name'),
           ('type', 'rbcar_type'), ('domain', 'rbcar_domain'), ('energy', 'rbcar_energy'),
           ('power', 'rbcar_power'), ('might', 'rbcar_might'), ('rarity', 'rbcar_rarity'),
           ('tags', 'rbcar_tags'))

# The six colours: `Colorless` is not a domain block of a set.
COLOURS = tuple(domain for domain in DOMAINS if domain != 'Colorless')
# Rarities of the numbered cards of a domain block, lowest first (Showcase is apart).
RARITY_RANK = {'Common': 0, 'Uncommon': 1, 'Rare': 2, 'Epic': 3}
# Main-deck types: the cards a set numbers in domain blocks.
DECK_TYPES = ('Unit', 'Spell', 'Gear')
# Types that have no domain of their own: a Battlefield stores `Colorless` today, so an
# empty one is not reported (the owner's spec of G2).
NO_DOMAIN_TYPES = ('Battlefield',)

_PLAIN_NUMBER = re.compile(r'\d+')
# Signed and special printings (`189s`, `s12`, `sp1`, `12as`, `fnd196`): not siblings.
_SPECIAL_PRINTING = re.compile(r's|fnd', re.IGNORECASE)

_MISSING = object()


class _Views(list):
    """A list of `CardView`s: the rules do not convert it again."""


def _view(card) -> CardView:
    if type(card) is CardView:
        return card
    if isinstance(card, dict):
        values = [card[column] if column in card else card.get(short)
                  for short, column in _FIELDS]
    else:
        values = []
        for short, column in _FIELDS:
            value = getattr(card, column, _MISSING)
            values.append(getattr(card, short, None) if value is _MISSING else value)
    set_id, card_id, name = values[0], values[1], values[2]
    values[0] = str(set_id or '')
    values[1] = str(card_id or '')
    values[2] = name or ''
    return CardView(*values)


def views_from_rows(rows) -> list[CardView]:
    """The fast path for database rows whose first ten values are the `CardView` fields in
    order (a SELECT of `riot_sync.CHECK_COLUMNS`): no attribute lookups."""
    return _Views(CardView(str(row[0] or ''), str(row[1] or ''), row[2] or '', *row[3:10])
                  for row in rows)


def _views(cards: Iterable) -> list[CardView]:
    if isinstance(cards, _Views):
        return cards
    return _Views(_view(card) for card in cards)


def card_label(set_id: str, card_id: str) -> str:
    """`RAD-12`: the code the admin card list searches (`q`)."""
    return f'{set_id}-{card_id}'


@lru_cache(maxsize=1024)
def is_copy(set_id: str) -> bool:
    """A promo set (`OGNX`, `RADX`, ...) or `PLAT`: copies of base cards."""
    return set_id == 'PLAT' or (len(set_id) > 1 and set_id.endswith('X'))


@lru_cache(maxsize=8192)
def _number(card_id: str) -> int | None:
    """The number of a plain numbered card (`12`, `012`); None for `12a`, `r01`, `t02`."""
    return int(card_id) if _PLAIN_NUMBER.fullmatch(card_id) else None


def _sort_key(card_id: str):
    return [int(part) if part.isdigit() else part
            for part in re.split(r'(\d+)', card_id.lower())]


# The catalog parsers, cached: a catalog has a few hundred distinct type and domain texts.
@lru_cache(maxsize=4096)
def parse_type(text):
    return catalog.parse_type(text)


@lru_cache(maxsize=4096)
def all_types(text):
    return tuple(catalog.all_types(text))


@lru_cache(maxsize=4096)
def parse_domains(text):
    return tuple(catalog.parse_domains(text))


def _primary_type(card: CardView) -> str | None:
    return parse_type(card.type)[0]


def _blank(text) -> bool:
    return text is None or not str(text).strip()


# The ban / name grouping key (`bans.name_key`: apostrophes, case and spaces), cached.
_name_key = lru_cache(maxsize=8192)(name_key)


def _single_colour(card: CardView) -> str | None:
    return _colour(card.domain)


@lru_cache(maxsize=1024)
def _colour(text) -> str | None:
    """The one colour of a domain text (`Fury`), None for two domains, Colorless or none."""
    domains = parse_domains(text)
    return domains[0] if len(domains) == 1 and domains[0] in COLOURS else None


# ---------------------------------------------------------------------------------------
# Rules. Each takes any iterable of cards and returns its findings.
# ---------------------------------------------------------------------------------------

def rule_empty_type(cards) -> list[Finding]:
    """`empty_type`: a card without a type. Copies and tokens included."""
    return [Finding(c.set_id, c.card_id, 'empty_type', 'The type is empty.')
            for c in _views(cards) if _blank(c.type)]


def rule_empty_domain(cards) -> list[Finding]:
    """`empty_domain`: a card without a domain, Battlefields apart. Copies and tokens included."""
    return [Finding(c.set_id, c.card_id, 'empty_domain', 'The domain is empty.')
            for c in _views(cards)
            if _blank(c.domain) and _primary_type(c) not in NO_DOMAIN_TYPES]


def rule_unit_without_might(cards) -> list[Finding]:
    """`unit_without_might`: a Unit (primary type, so "Unit Gear" too) with no might."""
    return [Finding(c.set_id, c.card_id, 'unit_without_might', 'A Unit without might.')
            for c in _views(cards)
            if not is_copy(c.set_id) and _primary_type(c) == 'Unit' and c.might is None]


def rule_spell_with_might(cards) -> list[Finding]:
    """`spell_with_might`: a Spell (primary type) with a might other than 0."""
    return [Finding(c.set_id, c.card_id, 'spell_with_might', f'A Spell with might {c.might}.')
            for c in _views(cards)
            if not is_copy(c.set_id) and _primary_type(c) == 'Spell'
            and c.might not in (None, 0)]


def _numbered_deck_cards(cards: list[CardView]) -> dict[str, list[CardView]]:
    """Per base set, its numbered main-deck cards of one colour in number order.

    The cards a set numbers in domain blocks: a plain number (no alt art, rune, token or
    signed printing), one colour (no Legend pair, no Colorless), type Unit / Spell / Gear,
    not Showcase (the overnumbered cards after the blocks).
    """
    by_set: dict[str, list[CardView]] = defaultdict(list)
    for card in cards:
        if is_copy(card.set_id) or _number(card.card_id) is None:
            continue
        if _single_colour(card) is None or _primary_type(card) not in DECK_TYPES:
            continue
        if (card.rarity or '').strip() == 'Showcase':
            continue
        by_set[card.set_id].append(card)
    for members in by_set.values():
        members.sort(key=lambda card: _number(card.card_id))
    return by_set


def rule_domain_out_of_block(cards) -> list[Finding]:
    """`domain_out_of_block`: a set numbers its cards in domain blocks, so a card whose two
    neighbours (by number, among `_numbered_deck_cards`) share a domain other than its own
    is out of its block. It misses errors at the edge of a block or next to another error."""
    out = []
    for set_id, members in _numbered_deck_cards(_views(cards)).items():
        for before, card, after in zip(members, members[1:], members[2:]):
            block = _single_colour(before)
            if block == _single_colour(after) and _single_colour(card) != block:
                out.append(Finding(
                    set_id, card.card_id, 'domain_out_of_block',
                    f'Domain {_single_colour(card)} inside a block of {block} cards '
                    f'({card_label(set_id, before.card_id)} and '
                    f'{card_label(set_id, after.card_id)}).'))
    return out


def _blocks(members: list[CardView]) -> list[list[CardView]]:
    blocks: list[list[CardView]] = []
    for card in members:
        if blocks and _single_colour(blocks[-1][-1]) == _single_colour(card):
            blocks[-1].append(card)
        else:
            blocks.append([card])
    return blocks


def _rank(card: CardView) -> int:
    return RARITY_RANK[(card.rarity or '').strip()]


def rarity_ordered(blocks: list[list[CardView]]) -> bool:
    """Whether a set orders each domain block by rarity (commons, uncommons, rares, epics):
    its rarity goes up more often than down from one card to the next. A starter set (OGS)
    does not (it goes down 7 times and up twice), so the rarity rule skips it."""
    up = down = 0
    for block in blocks:
        for before, after in zip(block, block[1:]):
            if _rank(after) > _rank(before):
                up += 1
            elif _rank(after) < _rank(before):
                down += 1
    return up > down


def rule_rarity_out_of_order(cards) -> list[Finding]:
    """`rarity_out_of_order`: inside a domain block (`_numbered_deck_cards` with a rarity
    Common..Epic, split where the domain changes), a card whose two neighbours are in order
    but whose rarity is not between theirs.

    Exceptions (audit of 2026-12-02, three false positives of the plain rule):
    - a set whose blocks are not ordered by rarity (`rarity_ordered`, OGS-008) is skipped;
    - a wrong rarity also makes its neighbour look wrong (VEN-053 makes VEN-054 look wrong,
      VEN-102 makes VEN-101 look wrong). When two adjacent cards are both out of order, the
      names decide: a set lists each rarity of a block in alphabetical order, so only the
      card whose name continues the alphabetical run of the rarity it would take is
      reported (VEN-053 continues the commons after VEN-052, VEN-102 the uncommons before
      VEN-103). When the names do not tell (both or neither), both are reported.
    """
    out = []
    by_set = _numbered_deck_cards(_views(cards))
    for set_id, members in by_set.items():
        members = [card for card in members if (card.rarity or '').strip() in RARITY_RANK]
        blocks = _blocks(members)
        if not rarity_ordered(blocks):
            continue
        for block in blocks:
            flagged = set()
            for index in range(1, len(block) - 1):
                low, high = _rank(block[index - 1]), _rank(block[index + 1])
                if low <= high and not low <= _rank(block[index]) <= high:
                    flagged.add(index)
            report = set(flagged)
            for index in sorted(flagged):
                if index + 1 not in flagged:
                    continue
                first_fits = _name_key(block[index - 1].name) <= _name_key(block[index].name)
                second_fits = (index + 2 < len(block) and _name_key(block[index + 1].name)
                               <= _name_key(block[index + 2].name))
                if first_fits and not second_fits:
                    report.discard(index + 1)
                elif second_fits and not first_fits:
                    report.discard(index)
            for index in sorted(report):
                before, card, after = block[index - 1], block[index], block[index + 1]
                out.append(Finding(
                    set_id, card.card_id, 'rarity_out_of_order',
                    f'{card.rarity} between {before.rarity} '
                    f'{card_label(set_id, before.card_id)} and {after.rarity} '
                    f'{card_label(set_id, after.card_id)} in the {_single_colour(card)} '
                    f'block.'))
    return out


def _tags(text) -> list[str]:
    return [tag.strip().casefold() for tag in (text or '').split(',') if tag.strip()]


def _champion(name: str) -> str:
    """The champion of a Champion Unit: its name before the comma (`Ahri, Alluring`)."""
    return _name_key(name.split(',')[0])


def rule_champion_outside_legend_domains(cards) -> list[Finding]:
    """`champion_outside_legend_domains`: a Champion Unit whose domains are not all among the
    domains of a Legend of its champion in the same set. The champion is the unit's name
    before the comma; a Legend is of that champion when one of its tags is that name (a
    tribe tag such as `Yordle` names no champion). No such Legend: nothing is reported."""
    views = _views(cards)
    legends: dict[tuple[str, str], list[CardView]] = defaultdict(list)
    for card in views:
        if not is_copy(card.set_id) and _primary_type(card) == 'Legend':
            for tag in _tags(card.tags):
                legends[(card.set_id, tag)].append(card)
    out = []
    for card in views:
        if is_copy(card.set_id) or _primary_type(card) != 'Unit':
            continue
        if 'Champion' not in (parse_type(card.type)[1] or '').split():
            continue
        domains = set(parse_domains(card.domain))
        if not domains:
            continue
        matches = legends.get((card.set_id, _champion(card.name)), [])
        if not matches or any(domains <= set(parse_domains(legend.domain))
                              for legend in matches):
            continue
        legend = matches[0]
        out.append(Finding(
            card.set_id, card.card_id, 'champion_outside_legend_domains',
            f'Domain {card.domain} is not among the domains of the legend '
            f'{card_label(legend.set_id, legend.card_id)} ({legend.domain}).'))
    return out


def _type_family(card: CardView) -> tuple:
    return _family(card.type)


@lru_cache(maxsize=1024)
def _family(text) -> tuple:
    return tuple(sorted(all_types(text)))


def rule_sibling_mismatch(cards) -> list[Finding]:
    """`sibling_mismatch`: the printings of one name and type family in the base sets
    (alt arts, runes and tokens included; copies and signed / special printings apart)
    that do not share the domain of most of them. With no majority, all are reported."""
    groups: dict[tuple, list[CardView]] = defaultdict(list)
    for card in _views(cards):
        if is_copy(card.set_id) or _SPECIAL_PRINTING.search(card.card_id):
            continue
        family = _type_family(card)
        if not family or _blank(card.domain):
            continue
        groups[(_name_key(card.name), family)].append(card)
    out = []
    for members in groups.values():
        domain_of = {id(card): frozenset(parse_domains(card.domain)) for card in members}
        counts = Counter(domain_of.values())
        if len(counts) < 2:
            continue
        (top, top_count), (_, second_count) = counts.most_common(2)
        majority = top if top_count > second_count else None
        for card in members:
            if domain_of[id(card)] == majority:
                continue
            others = [other for other in members if other is not card
                      and domain_of[id(other)] != domain_of[id(card)]]
            names = ', '.join(card_label(o.set_id, o.card_id) for o in others[:3])
            more = ', ...' if len(others) > 3 else ''
            out.append(Finding(
                card.set_id, card.card_id, 'sibling_mismatch',
                f'Domain {card.domain} differs from {others[0].domain} on other printings '
                f'of this name ({names}{more}).'))
    return out


RULES = (
    ('empty_type', rule_empty_type),
    ('empty_domain', rule_empty_domain),
    ('unit_without_might', rule_unit_without_might),
    ('spell_with_might', rule_spell_with_might),
    ('domain_out_of_block', rule_domain_out_of_block),
    ('rarity_out_of_order', rule_rarity_out_of_order),
    ('champion_outside_legend_domains', rule_champion_outside_legend_domains),
    ('sibling_mismatch', rule_sibling_mismatch),
)
RULE_NAMES = tuple(name for name, _ in RULES)


def _order(findings: list[Finding]) -> list[Finding]:
    return sorted(findings, key=lambda f: (f.set_id, _sort_key(f.card_id),
                                           RULE_NAMES.index(f.rule)))


def check_cards(cards) -> list[Finding]:
    """Every rule over `cards`; findings sorted by set, card id (natural) and rule."""
    views = _views(cards)
    findings: list[Finding] = []
    for _, rule in RULES:
        findings.extend(rule(views))
    return _order(findings)


def run_checks(cards) -> tuple[list[Finding], int]:
    """`check_cards`, but a rule that raises is logged and counted, never raised:
    `(findings of the rules that ran, number of rules that failed)`."""
    try:
        views = _views(cards)
    except Exception:  # noqa: BLE001  (a check must never break its caller)
        logger.exception('Card checks could not read the cards')
        return [], len(RULES)
    findings: list[Finding] = []
    failed = 0
    for name, rule in RULES:
        try:
            findings.extend(rule(views))
        except Exception:  # noqa: BLE001
            logger.exception('Card check %s failed', name)
            failed += 1
    return _order(findings), failed


def by_rule(findings: list[Finding]) -> dict[str, int]:
    """`{rule: count}` for every rule, in `RULES` order (zeros included)."""
    counts = Counter(finding.rule for finding in findings)
    return {name: counts.get(name, 0) for name in RULE_NAMES}
