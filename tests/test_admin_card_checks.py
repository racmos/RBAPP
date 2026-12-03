"""F13-i G2 S3: the card sanity findings of the stored catalog, read by the admin.

`GET /admin/overview` gains `card_checks {total, by_rule}`, computed on read with one
SELECT; `GET /admin/riot/checks?rule=&page=&per_page=` lists the findings (paged
50/100/200 like the audit log). Read only: nothing is written.
"""
import pytest
from sqlalchemy import event

from app import db
from app.models.card import RbCard
from app.models.set import RbSet
from app.services import card_sanity

OVERVIEW = '/riftbound/api/v1/admin/overview'
CHECKS = '/riftbound/api/v1/admin/riot/checks'
JSON = {'Accept': 'application/json'}


def add_card(set_id, card_id, name, type='Unit', domain='Fury', might=2, rarity='Common'):
    db.session.add(RbCard(rbcar_rbset_id=set_id, rbcar_id=card_id, rbcar_name=name,
                          rbcar_type=type, rbcar_domain=domain, rbcar_might=might,
                          rbcar_rarity=rarity, image=f'{set_id.lower()}_{card_id}.png'))


@pytest.fixture
def radiance(app):
    """RDN with Riot's kind of errors, a clean OGN card and a promo copy."""
    db.session.add_all([RbSet(rbset_id='RDN', rbset_name='Radiance-like'),
                        RbSet(rbset_id='RDNX', rbset_name='Promos'),
                        RbSet(rbset_id='OGN', rbset_name='Origins')])
    add_card('RDN', '1', 'Amateur Demolitionist')
    add_card('RDN', '2', 'Bilgewater Tracker')
    add_card('RDN', '3', 'Brawl', type='Spell', might=None)
    add_card('RDN', '4', 'Runeblade Anvil', domain='Chaos', might=None, rarity='Uncommon')
    add_card('RDN', '5', 'Coalesced Energy', type='Spell', might=3, rarity='Uncommon')
    add_card('RDN', '6', 'Detonation Amplifier', type='Gear', might=None, rarity='Uncommon')
    add_card('RDN', '7', 'Whirling Twirligig', type='', domain='', might=None)
    add_card('RDNX', '7', 'Whirling Twirligig', type='', domain='', might=None)
    add_card('RDNX', '4', 'Runeblade Anvil', domain='Chaos', might=None)
    add_card('OGN', '1', 'Clean Unit')
    db.session.commit()
    return app


EXPECTED = [  # (card, rule) in the order of the list
    ('RDN-4', 'unit_without_might'), ('RDN-4', 'domain_out_of_block'),
    ('RDN-5', 'spell_with_might'), ('RDN-7', 'empty_type'), ('RDN-7', 'empty_domain'),
    ('RDNX-7', 'empty_type'), ('RDNX-7', 'empty_domain')]


def zero_rules(**counts):
    return {name: counts.get(name, 0) for name in card_sanity.RULE_NAMES}


class TestOverviewCounter:
    def test_card_checks_counts_by_rule(self, admin_client, radiance, frozen_clock):
        body = admin_client.get(OVERVIEW).get_json()['data']
        assert body['card_checks'] == {
            'total': 7,
            'by_rule': zero_rules(empty_type=2, empty_domain=2, unit_without_might=1,
                                  spell_with_might=1, domain_out_of_block=1)}
        assert body['catalog']['cards'] == 10
        assert body['catalog']['cards_without_image'] == 0

    def test_an_empty_catalog_has_no_findings(self, admin_client):
        body = admin_client.get(OVERVIEW).get_json()['data']
        assert body['card_checks'] == {'total': 0, 'by_rule': zero_rules()}

    def test_the_checks_cost_one_statement(self, admin_client, radiance):
        """The cards are read once for the counters and the checks."""
        statements = []

        def before(conn, cursor, statement, parameters, context, executemany):
            if 'rbcards' in statement and 'rbusers' not in statement:
                statements.append(statement)

        event.listen(db.engine, 'before_cursor_execute', before)
        try:
            assert admin_client.get(OVERVIEW).status_code == 200
        finally:
            event.remove(db.engine, 'before_cursor_execute', before)
        assert len(statements) == 1, statements

    def test_a_broken_rule_does_not_break_the_overview(self, admin_client, radiance,
                                                       monkeypatch):
        def broken(cards):
            raise RuntimeError('bug')
        monkeypatch.setattr(card_sanity, 'RULES', (('empty_type', card_sanity.rule_empty_type),
                                                   ('spell_with_might', broken)))
        resp = admin_client.get(OVERVIEW)
        assert resp.status_code == 200
        assert resp.get_json()['data']['card_checks']['total'] == 2


class TestChecksList:
    def test_lists_every_finding_with_the_card_name(self, admin_client, radiance):
        resp = admin_client.get(CHECKS)
        assert resp.status_code == 200
        body = resp.get_json()
        assert [(i['card'], i['rule']) for i in body['data']['items']] == EXPECTED
        assert body['data']['items'][0] == {
            'set_id': 'RDN', 'card_id': '4', 'card': 'RDN-4', 'name': 'Runeblade Anvil',
            'rule': 'unit_without_might', 'message': 'A Unit without might.'}
        assert body['data']['meta'] == {
            'page': 1, 'per_page': 50, 'total': 7, 'pages': 1, 'errors': 0,
            'rules': list(card_sanity.RULE_NAMES),
            'by_rule': zero_rules(empty_type=2, empty_domain=2, unit_without_might=1,
                                  spell_with_might=1, domain_out_of_block=1)}

    def test_filter_by_rule_keeps_the_counts_of_every_rule(self, admin_client, radiance):
        body = admin_client.get(f'{CHECKS}?rule=empty_type').get_json()['data']
        assert [i['card'] for i in body['items']] == ['RDN-7', 'RDNX-7']
        assert body['meta']['total'] == 2
        assert body['meta']['by_rule']['spell_with_might'] == 1

    def test_paging(self, admin_client, app):
        db.session.add(RbSet(rbset_id='TOK', rbset_name='Tokens'))
        for n in range(1, 61):
            add_card('TOK', f't{n:02d}', f'Token {n}', type='', domain='Colorless',
                     might=None)
        db.session.commit()
        first = admin_client.get(f'{CHECKS}?per_page=50').get_json()['data']
        assert len(first['items']) == 50
        assert (first['meta']['total'], first['meta']['pages']) == (60, 2)
        second = admin_client.get(f'{CHECKS}?page=2&per_page=50').get_json()['data']
        assert [i['card'] for i in second['items']] == [f'TOK-t{n}' for n in range(51, 61)]
        beyond = admin_client.get(f'{CHECKS}?page=9').get_json()['data']
        assert beyond['items'] == [] and beyond['meta']['page'] == 9
        hundred = admin_client.get(f'{CHECKS}?per_page=100').get_json()['data']
        assert len(hundred['items']) == 60 and hundred['meta']['pages'] == 1

    def test_an_empty_catalog(self, admin_client):
        body = admin_client.get(CHECKS).get_json()['data']
        assert body['items'] == []
        assert body['meta']['total'] == 0 and body['meta']['pages'] == 1

    @pytest.mark.parametrize('query', ['rule=nope', 'per_page=25', 'page=0', 'page=x',
                                       'other=1'])
    def test_invalid_query_is_400(self, admin_client, query):
        resp = admin_client.get(f'{CHECKS}?{query}')
        assert resp.status_code == 400
        body = resp.get_json()
        assert body['code'] == 'validation_error'
        assert body['message'] == 'Invalid query parameters'

    def test_one_statement_and_nothing_written(self, admin_client, radiance):
        statements = []

        def before(conn, cursor, statement, parameters, context, executemany):
            if 'rbusers' not in statement and 'rbsessions' not in statement:
                statements.append(statement)

        event.listen(db.engine, 'before_cursor_execute', before)
        try:
            assert admin_client.get(CHECKS).status_code == 200
        finally:
            event.remove(db.engine, 'before_cursor_execute', before)
        assert len(statements) == 1, statements
        assert statements[0].lstrip().upper().startswith('SELECT')


class TestGuard:
    def test_anonymous_is_401(self, client):
        resp = client.get(CHECKS, headers=JSON)
        assert resp.status_code == 401
        assert resp.get_json()['code'] == 'unauthenticated'

    def test_a_plain_user_is_403(self, authenticated_client):
        resp = authenticated_client.get(CHECKS, headers=JSON)
        assert resp.status_code == 403
        assert resp.get_json()['error'] == 'Forbidden'

    def test_the_rule_is_classified_admin(self, app):
        from tests.test_authz_matrix import MATRIX
        endpoints = {rule.endpoint for rule in app.url_map.iter_rules()
                     if rule.rule == CHECKS}
        assert endpoints == {'api_admin.list_card_checks'}
        assert MATRIX['api_admin.*'] == 'A'
