"""F5-n S2: the example deck of the "Import a deck" placeholder reads without a warning.

`tests/fixtures/deck_import_example.txt` is byte-identical to the placeholder
(`frontend/src/decks/importExample.ts`, checked by `DecksPage.test.tsx`).
"""
from pathlib import Path

from app.services.deck_text import Resolver, build_content, parse_text

EXAMPLE = Path(__file__).parent / 'fixtures' / 'deck_import_example.txt'


def card(name, type_, domains=(), tags=(), supertype=None):
    return {'name': name, 'type': type_, 'supertype': supertype, 'domains': list(domains),
            'tags': list(tags)}


# The live OGN cards the example names (owner's read-only check 2026-12-02).
CARDS = {
    ('OGN', '251'): card('Loose Cannon', 'Legend', ['Fury', 'Chaos'], ['Jinx'], 'Champion'),
    ('OGN', '30'): card('Jinx, Demolitionist', 'Unit', ['Fury'], ['Jinx'], 'Champion'),
    ('OGN', '4'): card('Cleave', 'Spell', ['Fury']),
    ('OGN', '9'): card('Hextech Ray', 'Spell', ['Fury']),
    ('OGN', '169'): card('Gust', 'Spell', ['Chaos']),
    ('OGN', '172'): card('Rebuke', 'Spell', ['Chaos']),
    ('OGN', '40'): card('Seal of Rage', 'Gear', ['Fury']),
    ('OGN', '275'): card('Altar to Unity', 'Battlefield'),
    ('OGN', '276'): card("Aspirant's Climb", 'Battlefield'),
    ('OGN', '277'): card('Back-Alley Bar', 'Battlefield'),
    ('OGN', '7'): card('Fury Rune', 'Rune', ['Fury'], supertype='Basic'),
    ('OGN', '166'): card('Chaos Rune', 'Rune', ['Chaos'], supertype='Basic'),
}


def example_text():
    return EXAMPLE.read_bytes().decode('utf-8')


def test_it_parses_every_block_without_a_warning():
    parsed = parse_text(example_text())
    assert parsed['warnings'] == []
    assert parsed['blocks'] == ['legend', 'champion', 'main', 'battlefields', 'runes',
                                'sideboard']
    assert [(item['zone'], item['qty'], item['name']) for item in parsed['lines']] == [
        ('legend', 1, 'Loose Cannon'),
        ('champion', 1, 'Jinx, Demolitionist'),
        ('main', 3, 'Cleave'),
        ('main', 3, 'Hextech Ray'),
        ('main', 3, 'Gust'),
        ('main', 3, 'Rebuke'),
        ('battlefields', 1, 'Altar to Unity'),
        ('battlefields', 1, "Aspirant's Climb"),
        ('battlefields', 1, 'Back-Alley Bar'),
        ('runes', 6, 'Fury Rune'),
        ('runes', 6, 'Chaos Rune'),
        ('sideboard', 1, 'Seal of Rage'),
    ]


def test_every_name_resolves_and_places_without_a_warning():
    content, warnings, counts = build_content(parse_text(example_text()),
                                              Resolver(CARDS, set(CARDS)), CARDS)
    assert warnings == []
    assert counts == {'lines': 12, 'copies': 30, 'unresolved': 0}
    assert content['legend'] == {'set': 'OGN', 'id': '251'}
    assert content['champion'] == {'set': 'OGN', 'id': '30'}
    assert sum(item['qty'] for item in content['runes']) == 12
    assert len(content['battlefields']) == 3


def test_the_text_is_short_and_has_no_trailing_newline():
    text = example_text()
    assert '\r' not in text and not text.endswith('\n')
    assert 16 <= len([line for line in text.split('\n') if line.strip()]) <= 20
