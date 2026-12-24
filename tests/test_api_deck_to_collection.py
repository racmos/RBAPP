"""Deck to collection API (owner request 2026-12-24, odd/tasks/deck-to-collection.md S1-S5):
GET /decks/<id>/to-collection (the preview) and POST /decks/<id>/to-collection (add the chosen
copies in one transaction). Catalog: tests/deck_api_helpers.py."""
from datetime import datetime

import pytest

from app import db
from app.models import RbCard, RbCollection, RbCollectionLocation, User
from app.services import locations
from tests.deck_api_helpers import (AZIR, BASE, NOT_FOUND, content, data, error, line,
                                    make_deck, seed_catalog)
from tests.product_helpers import count_statements


@pytest.fixture
def api(app, authenticated_client, make_user):
    make_user('otheruser')
    seed_catalog()
    return authenticated_client


def me(name='testuser'):
    return User.query.filter_by(username=name).one()


@pytest.fixture
def box(api):
    return locations.create_location(me(), 'BOX').rbloc_id


def copy(set_id, card_id, qty=1, foil=False):
    return {'set': set_id, 'id': card_id, 'foil': foil, 'qty': qty}


def url(deck_id):
    return f'{BASE}/{deck_id}/to-collection'


def lines_of(username='testuser'):
    db.session.expire_all()
    return sorted((r.rbcol_rbset_id, r.rbcol_rbcar_id, r.rbcol_foil, r.rbcol_quantity,
                   r.rbcol_condition, r.rbcol_language)
                  for r in RbCollection.query.filter_by(rbcol_user=username))


def nothing_written():
    assert lines_of() == [] and RbCollectionLocation.query.count() == 0


def fillers(count, start=100):
    ids = [f'X{n}' for n in range(start, start + count)]
    db.session.add_all([RbCard(rbcar_rbset_id='OGN', rbcar_id=card_id,
                               rbcar_name=f'Filler {card_id}', rbcar_type='Unit',
                               rbcar_domain='Calm', rbcar_rarity='Common') for card_id in ids])
    db.session.commit()
    return ids


# --- GET -----------------------------------------------------------------------------------

class TestPreview:
    def test_the_zones_lines_and_printings_of_the_current_version(self, api):
        result = data(api.get(url(make_deck('Azir', AZIR))))
        assert list(result) == ['zones', 'defaults']
        assert [(z['zone'], z['copies']) for z in result['zones']] == [
            ('legend', 1), ('champion', 1), ('main', 6), ('battlefields', 2), ('runes', 12),
            ('sideboard', 2)]
        guard = result['zones'][2]['lines'][0]
        assert guard['card']['key'] == 'OGN-U1' and guard['qty'] == 2
        assert [(p['set_id'], p['card_id'], p['foilable']) for p in guard['printings']] == [
            ('OGN', 'U1', True), ('SFD', 'U1', True)]
        assert result['defaults'] == {'condition': 'NM', 'language': 'English'}

    def test_another_users_deck_or_an_unknown_id_is_404(self, api):
        theirs = make_deck('Theirs', AZIR, user='otheruser')
        for deck_id in (theirs, 999999):
            resp = api.get(url(deck_id))
            assert resp.status_code == 404 and resp.get_json() == NOT_FOUND

    def test_anonymous_is_401(self, app, api):
        resp = app.test_client().get(url(make_deck('Azir', AZIR)))
        assert resp.status_code == 401 and resp.get_json()['code'] == 'unauthenticated'

    def test_the_statements_do_not_grow_with_the_deck(self, app, api):
        ids = fillers(33)
        small = make_deck('Small', content(main=[line('OGN', 'U2', 1)]))
        big = make_deck('Big', content(main=[line('OGN', card_id, 1) for card_id in ids],
                                       runes=[line('OGN', 'R1', 12)],
                                       sideboard=[line('OGN', 'U1', 2)]))
        _, one = count_statements(app, lambda: api.get(url(small)))
        resp, many = count_statements(app, lambda: api.get(url(big)))
        assert len(resp.get_json()['data']['zones'][2]['lines']) == 33
        # user, head, version, cards, sets, prices (2), owned copies
        assert many == one == 8


# --- POST ----------------------------------------------------------------------------------

class TestAdd:
    def test_adds_with_the_defaults_into_the_location(self, api, box):
        resp = api.post(url(make_deck('Azir', AZIR)), json={
            'copies': [copy('OGN', 'U1', 2), copy('SFD', 'U1', foil=True)],
            'location_id': box})
        assert data(resp) == {'added': {'copies': 3, 'lines': 2, 'merged': 0},
                              'location': {'id': box, 'code': 'BOX'}}
        assert lines_of() == [('OGN', 'U1', 'N', 2, 'NM', 'English'),
                              ('SFD', 'U1', 'S', 1, 'NM', 'English')]
        assert sorted(r.rbcll_qty for r in RbCollectionLocation.query) == [1, 2]

    def test_null_condition_and_language_are_the_defaults(self, api, box):
        data(api.post(url(make_deck('Azir', AZIR)), json={
            'copies': [copy('OGN', 'U2')], 'condition': None, 'language': None,
            'location_id': box}))
        assert lines_of() == [('OGN', 'U2', 'N', 1, 'NM', 'English')]

    def test_condition_and_language_are_kept(self, api, box):
        data(api.post(url(make_deck('Azir', AZIR)), json={
            'copies': [copy('OGN', 'U2')], 'condition': 'LP', 'language': 'French',
            'location_id': box}))
        assert lines_of() == [('OGN', 'U2', 'N', 1, 'LP', 'French')]

    def test_merges_into_an_identical_line(self, api, box):
        db.session.add(RbCollection(rbcol_rbset_id='OGN', rbcol_rbcar_id='U2', rbcol_foil='N',
                                    rbcol_user='testuser', rbcol_quantity=1,
                                    rbcol_condition='NM', rbcol_language='English',
                                    rbcol_selling='N', rbcol_sell_qty=0,
                                    rbcol_chadat=datetime(2026, 10, 1, 9, 0)))
        db.session.commit()
        result = data(api.post(url(make_deck('Azir', AZIR)), json={
            'copies': [copy('OGN', 'U2', 2)], 'location_id': box}))
        assert result['added'] == {'copies': 2, 'lines': 1, 'merged': 1}
        assert lines_of() == [('OGN', 'U2', 'N', 3, 'NM', 'English')]

    def test_the_statements_of_an_add(self, app, api, box):
        deck_id = make_deck('Azir', AZIR)
        resp, count = count_statements(app, lambda: api.post(url(deck_id), json={
            'copies': [copy('OGN', 'U1', 2), copy('OGN', 'U2', 2)], 'location_id': box}))
        assert resp.status_code == 200
        # session, head, version, cards, then per line its identical-line SELECT and INSERT,
        # the location, the lines, their assignments, the assignment INSERT (one batch)
        assert count == 4 + 2 * 2 + 4

    def test_the_statements_grow_only_by_two_per_distinct_line(self, app, api, box):
        deck_id = make_deck('Azir', AZIR)
        _, two = count_statements(app, lambda: api.post(url(deck_id), json={
            'copies': [copy('OGN', 'U1', 2), copy('OGN', 'U2', 2)], 'location_id': box}))
        db.session.query(RbCollectionLocation).delete()
        db.session.query(RbCollection).delete()
        db.session.commit()
        _, four = count_statements(app, lambda: api.post(url(deck_id), json={
            'copies': [copy('OGN', 'U1', 2), copy('OGN', 'U2', 2), copy('OGN', 'R1', 6),
                       copy('OGN', 'S1', 3)], 'location_id': box}))
        assert four == two + 2 * 2


class TestAddRefused:
    def test_another_users_deck_is_404(self, api, box):
        resp = api.post(url(make_deck('Theirs', AZIR, user='otheruser')),
                        json={'copies': [copy('OGN', 'U1')], 'location_id': box})
        assert resp.status_code == 404 and resp.get_json() == NOT_FOUND
        nothing_written()

    def test_a_card_of_another_name_is_a_validation_error(self, api, box):
        body = error(api.post(url(make_deck('Azir', AZIR)), json={
            'copies': [copy('OGN', 'U1'), copy('OGN', 'F1')], 'location_id': box}),
            400, 'validation_error')
        assert body['details'] == [{'field': 'copies.1', 'message': 'OGN-F1 is not in the deck',
                                    'type': 'value_error', 'code': 'invalid_value'}]
        nothing_written()

    def test_an_unknown_card_is_a_validation_error(self, api, box):
        body = error(api.post(url(make_deck('Azir', AZIR)), json={
            'copies': [copy('OGN', 'NOPE')], 'location_id': box}), 400, 'validation_error')
        assert body['details'][0]['message'] == 'unknown card OGN-NOPE'
        nothing_written()

    def test_more_copies_than_the_deck_has_is_a_validation_error(self, api, box):
        body = error(api.post(url(make_deck('Azir', AZIR)), json={
            'copies': [copy('OGN', 'U2', 3)], 'location_id': box}), 400, 'validation_error')
        assert body['details'][0] == {
            'field': 'copies', 'message': 'more copies of Desert Scout than the deck has (2)',
            'type': 'value_error', 'code': 'out_of_range'}
        nothing_written()

    @pytest.mark.parametrize('card_id', ['L1', 'R1'])   # a rare legend, a rune
    def test_foil_where_the_printing_has_no_foil_is_refused(self, api, box, card_id):
        body = error(api.post(url(make_deck('Azir', AZIR)), json={
            'copies': [copy('OGN', 'U2'), copy('OGN', card_id, foil=True)],
            'location_id': box}), 400, 'foil_not_allowed')
        assert body['message'] == 'This card has no foil version.'
        nothing_written()

    def test_a_locked_location_is_409(self, api, box):
        locations.set_locked(me(), box, True)
        body = error(api.post(url(make_deck('Azir', AZIR)), json={
            'copies': [copy('OGN', 'U2')], 'location_id': box}), 409, 'location_locked')
        assert body['message'] == 'Locked locations cannot change: BOX. Unlock them first.'
        assert body['params'] == {'codes': 'BOX'}
        nothing_written()

    def test_a_missing_location_is_a_validation_error(self, api, box):
        body = error(api.post(url(make_deck('Azir', AZIR)), json={
            'copies': [copy('OGN', 'U2')]}), 400, 'validation_error')
        assert [d['field'] for d in body['details']] == ['location_id']
        nothing_written()

    def test_another_users_or_an_unknown_location_is_404(self, api):
        theirs = locations.create_location(me('otheruser'), 'BOX').rbloc_id
        deck_id = make_deck('Azir', AZIR)
        for location_id in (theirs, 999999):
            resp = api.post(url(deck_id), json={'copies': [copy('OGN', 'U2')],
                                                 'location_id': location_id})
            assert resp.status_code == 404 and resp.get_json() == NOT_FOUND
        nothing_written()

    @pytest.mark.parametrize('body', [
        {'copies': []},
        {'copies': [copy('OGN', 'U2', 0)]},
        {'copies': [copy('OGN', 'U2', 100)]},
        {'copies': [copy('OGN', 'U2')], 'condition': 'NEW'},
        {'copies': [{'set': 'OGN', 'id': 'U2', 'foil': 'yes', 'qty': 1}]},
    ])
    def test_a_malformed_body_is_a_validation_error(self, api, box, body):
        error(api.post(url(make_deck('Azir', AZIR)), json={**body, 'location_id': box}),
              400, 'validation_error')
        nothing_written()

    def test_a_failing_second_copy_adds_nothing(self, api, box):
        error(api.post(url(make_deck('Azir', AZIR)), json={
            'copies': [copy('OGN', 'U1', 2), copy('OGN', 'C1', foil=True)],
            'location_id': box}), 400, 'foil_not_allowed')
        nothing_written()

    def test_anonymous_is_401(self, app, api, box):
        resp = app.test_client().post(url(make_deck('Azir', AZIR)), json={
            'copies': [copy('OGN', 'U2')], 'location_id': box})
        assert resp.status_code == 401 and resp.get_json()['code'] == 'unauthenticated'
        nothing_written()

    def test_csrf_is_required(self, api, box, csrf_app):
        deck_id = make_deck('Azir', AZIR)
        body = {'copies': [copy('OGN', 'U2')], 'location_id': box}
        resp = api.post(url(deck_id), json=body)
        assert resp.status_code == 400 and resp.get_json()['code'] == 'csrf_invalid'
        nothing_written()
        token = data(api.get('/riftbound/api/v1/auth/session'))['csrf_token']
        resp = api.post(url(deck_id), json=body, headers={'X-CSRFToken': token})
        assert data(resp)['added']['copies'] == 1
