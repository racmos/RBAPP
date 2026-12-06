"""F13-i G5 (owner request, confirmed 2026-12-04): after fixing a base card, offer the same fix to
its copies.

A copy of a base card `SET/<id>` is the promo card `SETX/<id>` (owner rule 2026-11-23, CM-h: same
card id; zero padding ignored) and the plated card `PLAT/<set lower case><id>` (CM-k: SFD/189 ->
PLAT/sfd189). `GET /admin/cards/<set>/<id>/copies` lists them; `POST .../copies/apply` writes the
admin's change onto the copies that still hold the old value, through the admin PATCH's write
path (field update, `card.update` audit, `rejected` row + `card.override` audit, F13-i G1), in one
transaction. No network.
"""
import copy
from datetime import date

import pytest
from sqlalchemy import event

from app import db
from app.models.audit import RbAdminAudit
from app.models.card import RbCard
from app.models.card_change import RbCardChange
from app.models.set import RbSet
from app.models.user import User
from app.services import card_copies, riot_sync
from tests.test_riot_sync import ACTIVE_DAY, ACTIVE_RELEASE, FakeSession

URL = '/riftbound/api/v1/admin/cards'


def _card(set_id, card_id, name, **values):
    values.setdefault('rbcar_type', 'Spell')
    values.setdefault('rbcar_domain', 'Chaos')
    values.setdefault('rbcar_rarity', 'Common')
    return RbCard(rbcar_rbset_id=set_id, rbcar_id=card_id, rbcar_name=name, **values)


@pytest.fixture
def catalog(app):
    db.session.add_all([RbSet(rbset_id=set_id, rbset_name=set_id, rbset_outdat=date(2026, 1, 1))
                        for set_id in ('RAD', 'RADX', 'SFD', 'SFDX', 'PLAT', 'OGN', 'UNL')])
    db.session.add_all([
        _card('RAD', '41', 'Glimmer', rbcar_energy=2, image='rad_41.png'),
        _card('RADX', '41', 'Glimmer', rbcar_energy=2, image='rad_41x.png'),
        _card('RAD', '87', 'Spark', rbcar_energy=1, rbcar_might=None),
        _card('RADX', '087', 'Spark', rbcar_energy=1, rbcar_might=None),
        _card('RAD', '5', 'Lonely', rbcar_energy=3),
        _card('SFD', '189', 'Legend Sfd', rbcar_type='Legend', rbcar_rarity='Rare'),
        _card('SFD', '244', 'Legend Sfd', rbcar_type='Legend', rbcar_rarity='Showcase'),
        _card('SFD', '18', 'Other', rbcar_energy=4),
        _card('SFDX', '189', 'Legend Sfd', rbcar_type='Legend', rbcar_rarity='Rare'),
        _card('PLAT', 'sfd189', 'Legend Sfd', rbcar_type='Legend', rbcar_rarity='Rare'),
        _card('PLAT', 'sfd244', 'Legend Sfd', rbcar_type='Legend', rbcar_rarity='Showcase'),
        _card('PLAT', '189', 'Legend Sfd', rbcar_type='Legend', rbcar_rarity='Rare'),
        _card('PLAT', 'unl189', 'Legend Unl', rbcar_type='Legend', rbcar_rarity='Rare'),
        _card('UNL', '189', 'Legend Unl', rbcar_type='Legend', rbcar_rarity='Rare'),
        _card('OGN', '1', 'Alpha', rbcar_energy=2),
    ])
    db.session.commit()
    return app


def keys(cards):
    return [(card.rbcar_rbset_id, card.rbcar_id) for card in cards]


def stored(set_id, card_id):
    db.session.expire_all()
    return RbCard.query.filter_by(rbcar_rbset_id=set_id, rbcar_id=card_id).one()


class TestCopiesOf:
    def test_promo_copy_in_the_x_set_with_the_same_id(self, catalog):
        assert keys(card_copies.copies_of('RAD', '41')) == [('RADX', '41')]

    def test_zero_padding_is_ignored(self, catalog):
        assert keys(card_copies.copies_of('RAD', '87')) == [('RADX', '087')]

    def test_promo_and_plated_copies_promo_first(self, catalog):
        assert keys(card_copies.copies_of('SFD', '189')) == [('SFDX', '189'), ('PLAT', 'sfd189')]

    def test_plated_copy_of_the_showcase_printing(self, catalog):
        assert keys(card_copies.copies_of('SFD', '244')) == [('PLAT', 'sfd244')]

    def test_old_format_and_other_sets_plated_cards_are_not_copies(self, catalog):
        assert ('PLAT', '189') not in keys(card_copies.copies_of('SFD', '189'))
        assert keys(card_copies.copies_of('UNL', '189')) == [('PLAT', 'unl189')]

    def test_a_shorter_number_does_not_match_a_longer_plated_id(self, catalog):
        assert card_copies.copies_of('SFD', '18') == []

    def test_a_base_card_without_copies(self, catalog):
        assert card_copies.copies_of('RAD', '5') == []

    @pytest.mark.parametrize('set_id, card_id', [('RADX', '41'), ('PLAT', 'sfd189')])
    def test_a_copy_asked_as_base_has_none(self, catalog, set_id, card_id):
        assert card_copies.copies_of(set_id, card_id) == []

    def test_an_unknown_card_has_none(self, catalog):
        assert card_copies.copies_of('RAD', '999') == []
        assert card_copies.copies_of('NOPE', '1') == []

    def test_two_statements(self, catalog):
        statements = []

        def before(conn, cursor, statement, *args):
            statements.append(statement)
        engine = db.engine
        event.listen(engine, 'before_cursor_execute', before)
        try:
            card_copies.copies_of('SFD', '189')
        finally:
            event.remove(engine, 'before_cursor_execute', before)
        assert len(statements) <= 2


class TestCopiesEndpoint:
    def test_shape(self, admin_client, catalog):
        resp = admin_client.get(f'{URL}/RAD/41/copies')
        assert resp.status_code == 200
        items = resp.get_json()['data']['items']
        assert items == [{
            'set_id': 'RADX', 'card_id': '41', 'name': 'Glimmer', 'type': 'Spell',
            'domain': 'Chaos', 'tags': None, 'energy': 2, 'power': None, 'might': None,
            'ability': None, 'rarity': 'Common', 'artist': None,
            'image_src': '/riftbound/media/cards/rad/rad_41x.png'}]

    def test_plated_and_promo(self, admin_client, catalog):
        items = admin_client.get(f'{URL}/SFD/189/copies').get_json()['data']['items']
        assert [(i['set_id'], i['card_id']) for i in items] == [('SFDX', '189'),
                                                                 ('PLAT', 'sfd189')]

    def test_none_is_an_empty_list(self, admin_client, catalog):
        assert admin_client.get(f'{URL}/RAD/5/copies').get_json()['data'] == {'items': []}
        assert admin_client.get(f'{URL}/RADX/41/copies').get_json()['data'] == {'items': []}

    def test_unknown_card_is_404(self, admin_client, catalog):
        resp = admin_client.get(f'{URL}/RAD/999/copies')
        assert resp.status_code == 404
        assert resp.get_json()['error'] == 'Not Found'

    def test_anonymous_401_and_user_403(self, app, authenticated_client, catalog):
        anonymous = app.test_client()
        assert anonymous.get(f'{URL}/RAD/41/copies').status_code == 401
        assert authenticated_client.get(f'{URL}/RAD/41/copies').status_code == 403
        assert anonymous.post(f'{URL}/RAD/41/copies/apply', json={}).status_code == 401
        assert authenticated_client.post(f'{URL}/RAD/41/copies/apply',
                                         json={}).status_code == 403


def apply(client, base, changes, copies):
    return client.post(f'{URL}/{base}/copies/apply',
                       json={'changes': changes,
                             'copies': [{'set_id': s, 'card_id': c} for s, c in copies]})


def counts():
    return (RbCardChange.query.count(),
            RbAdminAudit.query.filter_by(rbaud_action='card.update').count(),
            RbAdminAudit.query.filter_by(rbaud_action='card.override').count())


class TestApply:
    def test_applies_with_the_patch_side_effects(self, admin_client, catalog, frozen_clock):
        resp = apply(admin_client, 'RAD/41', [{'field': 'type', 'old': 'Spell', 'new': 'Unit'}],
                     [('RADX', '41')])
        assert resp.status_code == 200
        assert resp.get_json()['data'] == {
            'applied': [{'set_id': 'RADX', 'card_id': '41', 'field': 'type'}], 'skipped': []}
        assert stored('RADX', '41').rbcar_type == 'Unit'
        assert stored('RAD', '41').rbcar_type == 'Spell'      # the base card is never touched

        admin = User.query.filter_by(username='admin').one()
        row = RbCardChange.query.one()
        assert (row.rbchg_rbset_id, row.rbchg_rbcar_id, row.rbchg_field, row.rbchg_old_value,
                row.rbchg_new_value, row.rbchg_status, row.rbchg_decided_by) == (
            'RADX', '41', 'rbcar_type', 'Unit', 'Spell', 'rejected', admin.id)
        update = RbAdminAudit.query.filter_by(rbaud_action='card.update').one()
        assert (update.rbaud_target_id, update.rbaud_details) == ('RADX-41',
                                                                 {'type': ['Spell', 'Unit']})
        override = RbAdminAudit.query.filter_by(rbaud_action='card.override').one()
        assert (override.rbaud_target_id, override.rbaud_actor_username) == ('RADX-41', 'admin')
        assert override.rbaud_details == {'set': 'RADX', 'card': '41', 'field': 'rbcar_type',
                                          'old': 'Spell', 'new': 'Unit'}

    def test_two_fields_one_update_row_two_overrides(self, admin_client, catalog):
        resp = apply(admin_client, 'RAD/41', [
            {'field': 'type', 'old': 'Spell', 'new': 'Unit'},
            {'field': 'domain', 'old': 'Chaos', 'new': 'Fury'}], [('RADX', '41')])
        assert [i['field'] for i in resp.get_json()['data']['applied']] == ['type', 'domain']
        copy_card = stored('RADX', '41')
        assert (copy_card.rbcar_type, copy_card.rbcar_domain) == ('Unit', 'Fury')
        assert counts() == (2, 1, 2)
        update = RbAdminAudit.query.filter_by(rbaud_action='card.update').one()
        assert update.rbaud_details == {'domain': ['Chaos', 'Fury'], 'type': ['Spell', 'Unit']}

    def test_skips_a_copy_whose_value_changed(self, admin_client, catalog):
        copy_card = stored('PLAT', 'sfd189')
        copy_card.rbcar_rarity = 'Epic'
        db.session.commit()
        resp = apply(admin_client, 'SFD/189', [{'field': 'rarity', 'old': 'Rare', 'new': 'Epic2'}],
                     [('SFDX', '189'), ('PLAT', 'sfd189')])
        assert resp.status_code == 200
        assert resp.get_json()['data'] == {
            'applied': [{'set_id': 'SFDX', 'card_id': '189', 'field': 'rarity'}],
            'skipped': [{'set_id': 'PLAT', 'card_id': 'sfd189', 'field': 'rarity',
                         'reason': 'changed'}]}
        assert stored('PLAT', 'sfd189').rbcar_rarity == 'Epic'   # never overwritten
        assert stored('SFDX', '189').rbcar_rarity == 'Epic2'
        assert counts() == (1, 1, 1)

    def test_a_card_that_is_not_a_copy_is_400_and_nothing_is_applied(self, admin_client,
                                                                     catalog):
        resp = apply(admin_client, 'RAD/41', [{'field': 'type', 'old': 'Spell', 'new': 'Unit'}],
                     [('RADX', '41'), ('OGN', '1')])
        assert resp.status_code == 400
        body = resp.get_json()
        assert body['code'] == 'validation_error'
        assert body['details'][0]['field'] == 'copies.1'
        assert body['details'][0]['code'] == 'invalid_value'
        assert stored('RADX', '41').rbcar_type == 'Spell'
        assert counts() == (0, 0, 0)

    def test_the_base_itself_is_not_a_copy(self, admin_client, catalog):
        resp = apply(admin_client, 'RAD/41', [{'field': 'type', 'old': 'Spell', 'new': 'Unit'}],
                     [('RAD', '41')])
        assert resp.status_code == 400
        assert stored('RAD', '41').rbcar_type == 'Spell'

    def test_a_copy_asked_as_base_has_no_copies(self, admin_client, catalog):
        resp = apply(admin_client, 'RADX/41', [{'field': 'type', 'old': 'Spell', 'new': 'Unit'}],
                     [('RAD', '41')])
        assert resp.status_code == 400
        assert counts() == (0, 0, 0)

    def test_unknown_base_is_404(self, admin_client, catalog):
        resp = apply(admin_client, 'RAD/999', [{'field': 'type', 'old': 'Spell', 'new': 'Unit'}],
                     [('RADX', '41')])
        assert resp.status_code == 404

    def test_idempotent(self, admin_client, catalog):
        body = [{'field': 'type', 'old': 'Spell', 'new': 'Unit'}]
        apply(admin_client, 'RAD/41', body, [('RADX', '41')])
        before = counts()
        resp = apply(admin_client, 'RAD/41', body, [('RADX', '41')])
        assert resp.status_code == 200
        assert resp.get_json()['data'] == {
            'applied': [],
            'skipped': [{'set_id': 'RADX', 'card_id': '41', 'field': 'type',
                         'reason': 'changed'}]}
        assert counts() == before
        assert stored('RADX', '41').rbcar_type == 'Unit'

    @pytest.mark.parametrize('old', [2, '2', '02'])
    def test_numbers_compare_as_numbers(self, admin_client, catalog, old):
        resp = apply(admin_client, 'RAD/41', [{'field': 'energy', 'old': old, 'new': 3}],
                     [('RADX', '41')])
        assert len(resp.get_json()['data']['applied']) == 1
        assert stored('RADX', '41').rbcar_energy == 3
        row = RbCardChange.query.one()
        assert (row.rbchg_field, row.rbchg_old_value, row.rbchg_new_value) == (
            'rbcar_energy', '3', '2')

    def test_a_different_number_is_skipped(self, admin_client, catalog):
        resp = apply(admin_client, 'RAD/41', [{'field': 'energy', 'old': 5, 'new': 3}],
                     [('RADX', '41')])
        assert resp.get_json()['data']['applied'] == []
        assert stored('RADX', '41').rbcar_energy == 2

    @pytest.mark.parametrize('old', [None, ''])
    def test_null_equals_empty(self, admin_client, catalog, old):
        resp = apply(admin_client, 'RAD/87', [{'field': 'might', 'old': old, 'new': 4},
                                              {'field': 'tags', 'old': old, 'new': 'Mech'}],
                     [('RADX', '087')])
        assert [i['field'] for i in resp.get_json()['data']['applied']] == ['might', 'tags']
        copy_card = stored('RADX', '087')
        assert (copy_card.rbcar_might, copy_card.rbcar_tags) == (4, 'Mech')

    def test_a_null_old_does_not_match_a_value(self, admin_client, catalog):
        resp = apply(admin_client, 'RAD/41', [{'field': 'energy', 'old': None, 'new': 3}],
                     [('RADX', '41')])
        assert resp.get_json()['data']['skipped'][0]['reason'] == 'changed'
        assert stored('RADX', '41').rbcar_energy == 2

    @pytest.mark.parametrize('body', [
        {'changes': [{'field': 'image', 'old': 'a', 'new': 'b'}], 'copies': [['RADX', '41']]},
        {'changes': [{'field': 'image_url', 'old': 'a', 'new': 'b'}],
         'copies': [['RADX', '41']]},
        {'changes': [{'field': 'set_id', 'old': 'a', 'new': 'b'}], 'copies': [['RADX', '41']]},
        {'changes': [{'field': 'type', 'old': 'Spell', 'new': ' '}],
         'copies': [['RADX', '41']]},
        {'changes': [{'field': 'energy', 'old': 2, 'new': 100}], 'copies': [['RADX', '41']]},
        {'changes': [{'field': 'type', 'old': 'Spell', 'new': 'Spell'}],
         'copies': [['RADX', '41']]},
        {'changes': [{'field': 'type', 'old': 'Spell', 'new': 'Unit'},
                     {'field': 'type', 'old': 'Spell', 'new': 'Gear'}],
         'copies': [['RADX', '41']]},
        {'changes': [], 'copies': [['RADX', '41']]},
        {'changes': [{'field': 'type', 'old': 'Spell', 'new': 'Unit'}], 'copies': []},
        {'changes': [{'field': 'type', 'old': 'Spell', 'new': 'Unit', 'x': 1}],
         'copies': [['RADX', '41']]},
    ])
    def test_bad_bodies_are_400(self, admin_client, catalog, body):
        body = copy.deepcopy(body)
        body['copies'] = [{'set_id': s, 'card_id': c} for s, c in body['copies']]
        resp = admin_client.post(f'{URL}/RAD/41/copies/apply', json=body)
        assert resp.status_code == 400
        assert resp.get_json()['code'] == 'validation_error'
        assert stored('RADX', '41').rbcar_type == 'Spell'
        assert counts() == (0, 0, 0)

    def test_a_copy_listed_twice_is_applied_once(self, admin_client, catalog):
        resp = apply(admin_client, 'RAD/41', [{'field': 'type', 'old': 'Spell', 'new': 'Unit'}],
                     [('RADX', '41'), ('RADX', '41')])
        assert resp.get_json()['data']['applied'] == [
            {'set_id': 'RADX', 'card_id': '41', 'field': 'type'}]
        assert counts() == (1, 1, 1)


def _promo_gallery(**overrides):
    card = {'rbcar_rbset_id': 'RADX', 'rbcar_id': '41', 'rbcar_name': 'Glimmer',
            'rbcar_domain': 'Chaos', 'rbcar_type': 'Spell', 'rbcar_tags': None,
            'rbcar_energy': 2, 'rbcar_power': None, 'rbcar_might': None, 'rbcar_ability': None,
            'rbcar_rarity': 'Common', 'rbcar_artist': None, 'image_url': None,
            'image': 'rad_41x.png'}
    card.update(overrides)
    return {'cards': [card], 'set_codes': ['RADX'], 'unparsed': 0}


class TestTheLockKeepsTheAppliedValue:
    def test_an_active_window_sync_does_not_undo_the_copy_fix(self, admin_client, catalog,
                                                              monkeypatch, card_images_dir):
        radx = db.session.get(RbSet, 'RADX')
        radx.rbset_outdat = ACTIVE_RELEASE
        db.session.commit()
        monkeypatch.setattr(riot_sync, '_get_session', lambda: FakeSession())
        monkeypatch.setattr(riot_sync, 'fetch_gallery', lambda: _promo_gallery())
        apply(admin_client, 'RAD/41', [{'field': 'type', 'old': 'Spell', 'new': 'Unit'}],
              [('RADX', '41')])

        result = riot_sync.sync(['RADX'], 'manual', ACTIVE_DAY)

        assert stored('RADX', '41').rbcar_type == 'Unit'
        summary = next(s for s in result['sets'] if s['set_id'] == 'RADX')
        assert (summary['locked'], summary['applied']) == (1, 0)


def test_both_routes_are_classified_admin(app):
    """The authz matrix classifies them A (`api_admin.*`), so its sweeps cover them."""
    from tests.test_authz_matrix import classify
    rules = {rule.endpoint: rule for rule in app.url_map.iter_rules()}
    assert classify(rules['api_admin.list_card_copies']) == 'A'
    assert classify(rules['api_admin.apply_card_copies']) == 'A'
    assert rules['api_admin.apply_card_copies'].rule == (
        '/riftbound/api/v1/admin/cards/<set_id>/<card_id>/copies/apply')
