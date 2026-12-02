"""Two-type cards (owner decision 2026-12-02): a stored type may hold two base types.

VEN-058 "Patched Porobot" is stored as "Unit Gear". Between Unit and Gear the card is a Unit
(the primary type, `catalog.parse_type`); it takes one deck slot. `CardSummary.types` lists
every base type as written; the `GET /cards` type filter and facets list the card under each
of its types (`catalog.filter_types`, the one place that choice lives).
"""
from datetime import date

import pytest

from app import db
from app.models import RbCard, RbSet
from app.services import catalog
from tests.deck_api_helpers import BASE as DECKS
from tests.deck_api_helpers import content, data, error, line, make_deck, ref, seed_catalog

CARDS = '/riftbound/api/v1/cards'
META = '/riftbound/api/v1/meta/game'


# --- S1: parsing --------------------------------------------------------------------------

class TestSingleTypesAreUnchanged:
    """Every single-type string parses as before the change."""

    def test_parse_type(self):
        assert catalog.parse_type('Unit') == ('Unit', None)
        assert catalog.parse_type('Champion Unit') == ('Unit', 'Champion')
        assert catalog.parse_type('Signature Gear') == ('Gear', 'Signature')
        assert catalog.parse_type('Token Gear') == ('Gear', 'Token')
        assert catalog.parse_type('Basic Rune') == ('Rune', 'Basic')
        assert catalog.parse_type('Legend') == ('Legend', None)
        assert catalog.parse_type('Creature') == ('Creature', None)
        assert catalog.parse_type('Token') == ('Token', None)
        assert catalog.parse_type('Weird Unit') == ('Unit', 'Weird')
        assert catalog.parse_type('Unit Unit') == ('Unit', 'Unit')
        assert catalog.parse_type('') == (None, None)
        assert catalog.parse_type('   ') == (None, None)
        assert catalog.parse_type(None) == (None, None)

    def test_type_facets(self):
        assert catalog.type_facets('Unit') == ('Unit', [])
        assert catalog.type_facets('Champion Unit') == ('Unit', ['Champion'])
        assert catalog.type_facets('Signature Gear') == ('Gear', ['Signature'])
        assert catalog.type_facets('Token Gear') == ('Gear', ['Token'])
        assert catalog.type_facets('Basic Rune') == ('Rune', ['Basic'])
        assert catalog.type_facets('Legend') == ('Legend', [])
        assert catalog.type_facets('Creature') == ('Creature', [])
        assert catalog.type_facets('Token') == (None, ['Token'])
        assert catalog.type_facets('Unit Unit') == ('Unit', ['Unit'])
        assert catalog.type_facets('') == (None, [])
        assert catalog.type_facets(None) == (None, [])


class TestTwoTypes:
    def test_unit_wins_over_gear(self):
        assert catalog.parse_type('Unit Gear') == ('Unit', None)
        assert catalog.parse_type('unit gear') == ('Unit', None)
        assert catalog.parse_type('Gear Unit') == ('Unit', None)

    def test_other_pairs_take_the_first_of_card_types(self):
        assert catalog.parse_type('Gear Spell') == ('Spell', None)
        assert catalog.parse_type('Battlefield Legend') == ('Legend', None)

    def test_supertypes_may_precede_the_two_types(self):
        assert catalog.parse_type('Champion Unit Gear') == ('Unit', 'Champion')
        assert catalog.parse_type('token unit gear') == ('Unit', 'Token')

    def test_type_facets_have_no_phantom_supertype(self):
        assert catalog.type_facets('Unit Gear') == ('Unit', [])
        assert catalog.type_facets('Champion Unit Gear') == ('Unit', ['Champion'])

    def test_all_types_lists_every_base_type_as_written(self):
        assert catalog.all_types('Unit Gear') == ['Unit', 'Gear']
        assert catalog.all_types('gear unit') == ['Gear', 'Unit']
        assert catalog.all_types('Champion Unit Gear') == ['Unit', 'Gear']

    def test_all_types_of_one_type_is_the_parsed_type(self):
        assert catalog.all_types('Unit') == ['Unit']
        assert catalog.all_types('Signature Gear') == ['Gear']
        assert catalog.all_types('Basic Rune') == ['Rune']
        assert catalog.all_types('Token') == ['Token']
        assert catalog.all_types('Creature') == ['Creature']
        assert catalog.all_types('Unit Unit') == ['Unit']
        assert catalog.all_types('') == []
        assert catalog.all_types(None) == []

    def test_filter_types_lists_the_card_under_each_type(self):
        assert catalog.filter_types('Unit Gear') == ['Unit', 'Gear']
        assert catalog.filter_types('Champion Unit Gear') == ['Unit', 'Gear']
        assert catalog.filter_types('Champion Unit') == ['Unit']
        assert catalog.filter_types('Creature') == ['Creature']
        assert catalog.filter_types('Token') == []
        assert catalog.filter_types('') == []
        assert catalog.filter_types(None) == []

    def test_rules_card_uses_the_primary_type(self):
        card = RbCard(rbcar_rbset_id='VEN', rbcar_id='58', rbcar_name='Patched Porobot',
                      rbcar_type='Unit Gear', rbcar_domain='Colorless')
        assert catalog.rules_card(card) == {'name': 'Patched Porobot', 'type': 'Unit',
                                            'supertype': None, 'domains': ['Colorless'],
                                            'tags': []}

    def test_card_summary_types(self, app):
        card = RbCard(rbcar_rbset_id='VEN', rbcar_id='58', rbcar_name='Patched Porobot',
                      rbcar_type='Unit Gear', rbcar_rarity='Common')
        summary = catalog.card_summary(card, set_rank={}, base_keys=set())
        assert (summary['type'], summary['supertype'], summary['type_raw'],
                summary['types']) == ('Unit', None, 'Unit Gear', ['Unit', 'Gear'])
        assert summary['foilable'] is True
        one = RbCard(rbcar_rbset_id='OGN', rbcar_id='1', rbcar_name='Guard',
                     rbcar_type='Champion Unit')
        assert catalog.card_summary(one, set_rank={}, base_keys=set())['types'] == ['Unit']
        bare = RbCard(rbcar_rbset_id='OGN', rbcar_id='2', rbcar_name='Bare', rbcar_type=None)
        assert catalog.card_summary(bare, set_rank={}, base_keys=set())['types'] == []


# --- S3: GET /cards, GET /cards/<set>/<id>, GET /meta/game ---------------------------------

def _seed(rows):
    db.session.add_all([
        RbSet(rbset_id='OGN', rbset_name='Origins', rbset_outdat=date(2025, 10, 31)),
        RbSet(rbset_id='VEN', rbset_name='Vendetta', rbset_outdat=date(2026, 11, 30)),
    ])
    db.session.add_all([
        RbCard(rbcar_rbset_id=set_id, rbcar_id=card_id, rbcar_name=name, rbcar_type=card_type,
               rbcar_domain='Colorless', rbcar_rarity='Common', rbcar_tags='Bot')
        for set_id, card_id, name, card_type in rows])
    db.session.commit()


ROWS = [('OGN', '1', 'Plain Unit', 'Unit'),
        ('OGN', '2', 'Plain Gear', 'Gear'),
        ('OGN', '3', 'Signed Gear', 'Signature Gear'),
        ('OGN', '4', 'Hero', 'Champion Unit'),
        ('OGN', '5', 'Fireball', 'Spell'),
        ('VEN', '58', 'Patched Porobot', 'Unit Gear')]


@pytest.fixture
def cards(app, authenticated_client):
    _seed(ROWS)
    return authenticated_client


def _list(client, **params):
    response = client.get(CARDS, query_string=params)
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()


def _keys(body):
    return [item['key'] for item in body['data']['items']]


class TestCardsList:
    def test_the_card_counts_once_per_type_and_once_in_the_total(self, cards):
        body = _list(cards)
        assert body['meta']['total'] == 6
        assert body['meta']['facets']['type'] == {'Unit': 3, 'Spell': 1, 'Gear': 3}
        assert body['meta']['facets']['supertype'] == {'Champion': 1, 'Signature': 1}

    def test_the_type_filter_finds_it_under_both_types(self, cards):
        assert _keys(_list(cards, type='Unit')) == ['OGN-1', 'OGN-4', 'VEN-58']
        assert _keys(_list(cards, type='gear')) == ['OGN-2', 'OGN-3', 'VEN-58']
        both = _list(cards, type=['Unit', 'Gear'])
        assert _keys(both) == ['OGN-1', 'OGN-2', 'OGN-3', 'OGN-4', 'VEN-58']
        assert both['meta']['total'] == 5
        assert _keys(_list(cards, type='Spell')) == ['OGN-5']

    def test_facets_stay_disjunctive(self, cards):
        facets = _list(cards, type='Gear')['meta']['facets']
        assert facets['type'] == {'Unit': 3, 'Spell': 1, 'Gear': 3}
        assert facets['supertype'] == {'Signature': 1}

    def test_the_summary_carries_both_types(self, cards):
        item = _list(cards, q='VEN-58')['data']['items'][0]
        assert (item['type'], item['supertype'], item['type_raw'], item['types']) == (
            'Unit', None, 'Unit Gear', ['Unit', 'Gear'])
        plain = _list(cards, q='OGN-3')['data']['items'][0]
        assert (plain['type'], plain['supertype'], plain['types']) == (
            'Gear', 'Signature', ['Gear'])


class TestCardDetail:
    def test_the_detail_carries_both_types_and_the_printings_the_primary(self, app,
                                                                       authenticated_client):
        _seed(ROWS + [('OGN', '58', 'Patched Porobot', 'Unit Gear')])
        body = authenticated_client.get(f'{CARDS}/VEN/58').get_json()['data']
        assert (body['type'], body['supertype'], body['type_raw'], body['types']) == (
            'Unit', None, 'Unit Gear', ['Unit', 'Gear'])
        printings = {item['key']: item for item in body['printings']}
        assert (printings['OGN-58']['type'], printings['OGN-58']['supertype']) == ('Unit', None)


class TestMetaGame:
    def test_two_types_add_no_value_and_no_phantom_supertype(self, app, client):
        _seed([('VEN', '58', 'Patched Porobot', 'Unit Gear')])
        body = client.get(META).get_json()['data']
        assert 'Unit Gear' not in body['types']
        assert 'Unit' not in body['supertypes']
        assert {'Unit', 'Gear'} <= set(body['types'])


# --- S2: deck legality through the API -----------------------------------------------------

def _extras():
    return [RbCard(rbcar_rbset_id='OGN', rbcar_id=f'X{n:02}', rbcar_name=f'Unit {n:02}',
                   rbcar_type='Unit', rbcar_domain='Calm') for n in range(1, 15)]


@pytest.fixture
def api(app, authenticated_client):
    seed_catalog()
    db.session.add_all(_extras() + [
        RbCard(rbcar_rbset_id='OGN', rbcar_id='V58', rbcar_name='Patched Porobot',
               rbcar_type='Unit Gear', rbcar_domain='Colorless', rbcar_rarity='Common'),
        RbCard(rbcar_rbset_id='OGN', rbcar_id='C2', rbcar_name='Azir, Patchwork',
               rbcar_type='Champion Unit Gear', rbcar_domain='Calm', rbcar_tags='Azir',
               rbcar_rarity='Rare'),
    ])
    db.session.commit()
    return authenticated_client


def _deck(champion=ref('OGN', 'C1'), porobots=3):
    main = [line('OGN', f'X{n:02}', 3) for n in range(1, 13)]
    if porobots < 3:
        main.append(line('OGN', 'X13', 3 - porobots))
    if porobots:
        main.append(line('OGN', 'V58', porobots))
    return content(legend=ref('OGN', 'L1'), champion=champion, main=main,
                   runes=[line('OGN', 'R1', 6), line('OGN', 'R2', 6)],
                   battlefields=[ref('OGN', 'B1'), ref('OGN', 'B2'), ref('OGN', 'B3')],
                   sideboard=[line('OGN', 'U1', 2), line('SFD', 'U1', 1), line('OGN', 'U2', 3),
                              line('OGN', 'S1', 3), line('OGN', 'X14', 1)])


class TestDeckLegality:
    def test_a_unit_gear_card_in_the_main_deck_is_legal_and_counts_once(self, api):
        deck_id = make_deck('Porobots')
        deck = data(api.put(f'{DECKS}/{deck_id}/content', json={'content': _deck()}))
        assert deck['counts']['main'] == 39
        assert {mode: result['legal'] for mode, result in deck['legality'].items()} == {
            '1v1': True, '2v2': True}
        assert deck['legality']['1v1']['completeness']['main'] == {
            'have': 39, 'need': 39, 'missing': 0}
        card = deck['cards']['OGN-V58']
        assert (card['type'], card['supertype']) == ('Unit', None)

    def test_a_fourth_copy_is_one_copy_over(self, api):
        deck_id = make_deck('Porobots')
        body = error(api.put(f'{DECKS}/{deck_id}/content', json={'content': _deck(porobots=4)}),
                     400, 'deck_limit_exceeded')
        assert body['params'] == {'rule': 'copies', 'max': 3, 'name': 'Patched Porobot'}

    def test_a_champion_unit_gear_is_a_champion(self, api):
        deck_id = make_deck('Porobots')
        deck = data(api.put(f'{DECKS}/{deck_id}/content',
                            json={'content': _deck(champion=ref('OGN', 'C2'))}))
        assert deck['legality']['1v1']['issues'] == []
        assert (deck['cards']['OGN-C2']['type'], deck['cards']['OGN-C2']['supertype']) == (
            'Unit', 'Champion')
