"""Two-type cards in the collection (owner request 2026-12-04).

VEN-058 "Patched Porobot" is stored as "Unit Gear". The `GET /collection` type filter (and so
`GET /collection/export`) lists it under each of its types, through the same rule as
`GET /cards` (`catalog.filter_types`). A card is still one group: the totals and every facet
count it once. `GET /collection` has no type facet. Single-type cards keep their behaviour.
"""
import csv
import io
from datetime import date

import pytest

from app import db
from app.models import RbCard, RbcmPrice, RbcmProductCardMap, RbSet
from tests.collection_read_helpers import URL, line, seed_all

EXPORT = '/riftbound/api/v1/collection/export'
BOM = b'\xef\xbb\xbf'
SINGLE_UNITS = ['OGN-1:N', 'OGN-1:S', 'OGN-79:N', 'SFD-257:N']


def _seed_porobot():
    db.session.add(RbSet(rbset_id='VEN', rbset_name='Vendetta', rbset_outdat=date(2026, 11, 30)))
    db.session.add(RbCard(rbcar_rbset_id='VEN', rbcar_id='58', rbcar_name='Patched Porobot',
                          rbcar_domain='Colorless', rbcar_type='Unit Gear',
                          rbcar_rarity='Common', rbcar_tags='Bot'))
    db.session.add_all([
        RbcmProductCardMap(rbpcm_rbset_id='VEN', rbpcm_rbcar_id='58', rbpcm_id_product=58,
                           rbpcm_foil='N'),
        RbcmPrice(rbprc_date='20261020', rbprc_id_product=58, rbprc_avg7=4),
    ])
    db.session.add(line('58', 2, set_id='VEN', language='Italian'))
    db.session.commit()


@pytest.fixture
def single(app, authenticated_client, make_user):
    """The F3-b seed only: single-type cards."""
    make_user('otheruser')
    seed_all(app)
    return authenticated_client


@pytest.fixture
def api(app, single):
    """The F3-b seed plus two copies of the Unit Gear card VEN-58 (4 EUR each)."""
    with app.app_context():
        _seed_porobot()
    return single


def get(client, **params):
    response = client.get(URL, query_string=params)
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()


def keys(body):
    return [item['key'] for item in body['data']['items']]


def exported(client, **params):
    response = client.get(EXPORT, query_string=params)
    assert response.status_code == 200, response.get_data(as_text=True)
    text = response.get_data()[len(BOM):].decode('utf-8')
    return [row[:2] for row in csv.reader(io.StringIO(text, newline=''))][1:]


class TestTypeFilter:
    def test_unit_lists_it(self, api):
        assert keys(get(api, type='Unit')) == SINGLE_UNITS + ['VEN-58:N']

    def test_gear_lists_it(self, api):
        assert keys(get(api, type='Gear')) == ['SFD-10:N', 'VEN-58:N']
        assert keys(get(api, type='gear')) == ['SFD-10:N', 'VEN-58:N']

    def test_unit_and_gear_list_it_once(self, api):
        body = get(api, type=['Unit', 'Gear'])
        assert keys(body) == ['OGN-1:N', 'OGN-1:S', 'OGN-79:N', 'SFD-10:N', 'SFD-257:N',
                              'VEN-58:N']
        assert body['meta']['total_groups'] == 6

    def test_other_types_do_not_list_it(self, api):
        assert keys(get(api, type='Spell')) == ['OGN-2:N']
        assert keys(get(api, type='Legend')) == []

    def test_the_group_still_shows_the_primary_type_and_both_types(self, api):
        card = get(api, type='Gear')['data']['items'][1]['card']
        assert (card['type'], card['types']) == ('Unit', ['Unit', 'Gear'])


class TestTotalsCountTheCardOnce:
    def test_totals_under_gear(self, api):
        totals = get(api, type='Gear')['meta']['totals']
        assert (totals['lines'], totals['qty'], totals['unique'], totals['value']) == (
            2, 4, 2, 8.0)

    def test_totals_under_unit_and_gear_equal_the_whole_collection_but_the_spell(self, api):
        both = get(api, type=['Unit', 'Gear'])['meta']['totals']
        everything = get(api)['meta']['totals']
        spell = get(api, type='Spell')['meta']['totals']
        assert both['lines'] == everything['lines'] - spell['lines'] == 7
        assert both['qty'] == everything['qty'] - spell['qty'] == 13
        assert both['unique'] == everything['unique'] - spell['unique'] == 5
        assert both['value'] == pytest.approx(everything['value'] - spell['value'])


class TestFacetsAreUnaffected:
    def test_facets_under_gear_count_it_once(self, api):
        facets = get(api, type='Gear')['meta']['facets']
        assert facets == {
            'set': {'SFD': 1, 'VEN': 1},
            'rarity': {'Common': 1, 'Epic': 1},
            'condition': {'NM': 2},
            'language': {'German': 1, 'Italian': 1},
            'foil': {'foil': 0, 'nonfoil': 2},
        }
        assert 'type' not in facets

    def test_facets_under_unit_and_gear_count_it_once(self, api):
        facets = get(api, type=['Unit', 'Gear'])['meta']['facets']
        assert facets['set'] == {'OGN': 3, 'SFD': 2, 'VEN': 1}
        assert facets['rarity'] == {'Common': 3, 'Rare': 2, 'Epic': 1}
        assert facets['foil'] == {'foil': 1, 'nonfoil': 5}

    def test_other_filters_combine_with_the_type(self, api):
        assert keys(get(api, type='Gear', set='VEN')) == ['VEN-58:N']
        assert keys(get(api, type='Gear', rarity='Epic')) == ['SFD-10:N']
        assert keys(get(api, type='Gear', domain='Colorless')) == ['VEN-58:N']
        assert keys(get(api, type='Unit', language='Italian')) == ['VEN-58:N']


class TestPagingAndSort:
    def test_sort_by_value_lists_it_once(self, api):
        body = get(api, type=['Unit', 'Gear'], sort='value', dir='desc')
        assert keys(body) == ['OGN-1:N', 'OGN-1:S', 'OGN-79:N', 'VEN-58:N', 'SFD-10:N',
                              'SFD-257:N']

    def test_paging_counts_groups_once(self, app, api):
        with app.app_context():
            db.session.add_all([RbCard(rbcar_rbset_id='VEN', rbcar_id=str(n),
                                       rbcar_name=f'Bot {n}', rbcar_type='Unit Gear',
                                       rbcar_rarity='Common') for n in range(100, 125)])
            db.session.add_all([line(str(n), 1, set_id='VEN') for n in range(100, 125)])
            db.session.commit()
        first = get(api, type=['Unit', 'Gear'], per_page=25)
        second = get(api, type=['Unit', 'Gear'], per_page=25, page=2)
        assert (first['meta']['total_groups'], first['meta']['pages']) == (31, 2)
        both = keys(first) + keys(second)
        assert len(both) == len(set(both)) == 31
        assert get(api, type='Gear', per_page=25)['meta']['total_groups'] == 27


class TestExport:
    def test_the_export_type_filter_lists_it_under_each_type(self, api):
        assert exported(api, type='Gear') == [['SFD', '10'], ['VEN', '58']]
        assert ['VEN', '58'] in exported(api, type='Unit')
        both = exported(api, type=['Unit', 'Gear'])
        assert both.count(['VEN', '58']) == 1 and len(both) == 7
        assert ['VEN', '58'] not in exported(api, type='Spell')


class TestSingleTypesAreUnchanged:
    """Pinned before the change: the collection of single-type cards filters as before."""

    @pytest.mark.parametrize('types, expected', [
        ('Unit', SINGLE_UNITS),
        ('unit', SINGLE_UNITS),
        ('Gear', ['SFD-10:N']),
        ('Spell', ['OGN-2:N']),
        (['Unit', 'Gear'], ['OGN-1:N', 'OGN-1:S', 'OGN-79:N', 'SFD-10:N', 'SFD-257:N']),
        ('Champion', []),
        ('Legend', []),
    ])
    def test_type_filter(self, single, types, expected):
        assert keys(get(single, type=types)) == expected

    def test_a_card_without_a_base_type_is_under_no_type(self, app, single):
        with app.app_context():
            db.session.add_all([
                RbCard(rbcar_rbset_id='OGN', rbcar_id='300', rbcar_name='Bare Token',
                       rbcar_type='Token', rbcar_rarity='Common'),
                RbCard(rbcar_rbset_id='OGN', rbcar_id='301', rbcar_name='Odd One',
                       rbcar_type='Creature', rbcar_rarity='Common'),
                line('300', 1), line('301', 1)])
            db.session.commit()
        assert 'OGN-300:N' in keys(get(single))
        for types in ('Unit', 'Token', ['Unit', 'Gear', 'Spell']):
            assert 'OGN-300:N' not in keys(get(single, type=types))
        assert keys(get(single, type='Creature')) == ['OGN-301:N']

    def test_export_type_filter(self, single):
        assert exported(single, type='Gear') == [['SFD', '10']]
        assert exported(single, type='Spell') == [['OGN', '2']]
