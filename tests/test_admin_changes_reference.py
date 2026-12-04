"""F13-i G4 S3: which changes both reference snapshots back, computed on read.

`GET /admin/riot/changes` flags `reference: true` on a row whose `new_value` both snapshots
agree with (normalised, as the sync compares), and `?reference=true` lists only those, so the
page's bulk approve applies a whole reference batch. No column stores it: no migration.
"""
from datetime import date, datetime, timedelta

import pytest

from app import db
from app.models.card import RbCard
from app.models.card_change import RbCardChange
from app.models.set import RbSet
from tests.reference_helpers import ref_card, write_reference

URL = '/riftbound/api/v1/admin/riot/changes'
NOW = datetime(2030, 1, 1, 12, 0)          # frozen_clock

DOTGG = [
    ref_card('OGN', '1', domain='Chaos Order', might=5, rarity='Common'),
    ref_card('OGN', '2', type='Spell', domain='Calm', energy=1, power=0, might=None),
    ref_card('OGN', '3', domain='Body'),
]
PILTOVER = [
    ref_card('OGN', '1', domain='Order Chaos', might=5, rarity='Common'),
    ref_card('OGN', '2', type='Spell', domain='Calm', energy=1, power=None, might=None),
    ref_card('OGN', '3', domain='Mind'),
]


def change(card_id, field, old, new, status='pending', day=1):
    return RbCardChange(rbchg_rbset_id='OGN', rbchg_rbcar_id=card_id, rbchg_field=field,
                        rbchg_old_value=old, rbchg_new_value=new, rbchg_status=status,
                        rbchg_detected_at=datetime(2026, 5, day, 12, 0))


@pytest.fixture
def reference_dir(app, tmp_path):
    root = tmp_path / 'reference'
    app.config['REFERENCE_DIR'] = str(root)
    return root


@pytest.fixture
def data(app, card_images_dir, frozen_clock, reference_dir):
    db.session.add(RbSet(rbset_id='OGN', rbset_name='Origins', rbset_ncard=3,
                         rbset_outdat=date(2025, 1, 1)))
    db.session.add_all([
        RbCard(rbcar_rbset_id='OGN', rbcar_id='1', rbcar_name='Alpha Unit',
               rbcar_domain='fury', rbcar_type='Unit', rbcar_might=4, rbcar_rarity='Common'),
        RbCard(rbcar_rbset_id='OGN', rbcar_id='2', rbcar_name='Beta Spell',
               rbcar_domain='Calm', rbcar_type='Spell', rbcar_energy=1),
        RbCard(rbcar_rbset_id='OGN', rbcar_id='3', rbcar_name='Gamma Unit',
               rbcar_domain='Fury', rbcar_type='Unit'),
    ])
    db.session.add_all([
        change('1', 'rbcar_domain', 'fury', 'Chaos Order', day=1),           # 1 reference
        change('1', 'rbcar_might', '4', '5', day=2),                         # 2 reference
        change('2', 'rbcar_name', 'Beta Spell', 'Beta Spell!', day=3),       # 3 not compared
        change('2', 'rbcar_energy', '1', '3', day=4),                        # 4 against them
        change('1', 'rbcar_rarity', None, 'Common', 'approved', day=5),      # 5 reference
        change('3', 'rbcar_domain', 'Fury', 'Body', day=6),                  # 6 they disagree
    ])
    db.session.commit()
    write_reference(reference_dir, 'dotgg', DOTGG, NOW - timedelta(days=2))
    write_reference(reference_dir, 'piltover', PILTOVER, NOW - timedelta(days=2))
    return app


def get(client, query=''):
    resp = client.get(f'{URL}{query}')
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()['data']


def flags(body):
    return {item['id']: item['reference'] for item in body['items']}


class TestFlag:
    def test_every_item_says_whether_both_references_agree(self, admin_client, data):
        body = get(admin_client, '?status=all')
        assert flags(body) == {6: False, 5: True, 4: False, 3: False, 2: True, 1: True}

    def test_without_both_snapshots_nothing_is_flagged(self, admin_client, data,
                                                       reference_dir):
        (reference_dir / 'piltover.json').unlink()
        assert set(flags(get(admin_client, '?status=all')).values()) == {False}

    def test_a_stale_snapshot_flags_nothing(self, admin_client, data, reference_dir):
        write_reference(reference_dir, 'piltover', PILTOVER, NOW - timedelta(days=31))
        assert set(flags(get(admin_client, '?status=all')).values()) == {False}

    def test_a_decision_answers_the_flag_too(self, admin_client, data):
        body = admin_client.post(f'{URL}/2/approve').get_json()
        assert body['data']['reference'] is True
        body = admin_client.post(f'{URL}/4/reject').get_json()
        assert body['data']['reference'] is False


class TestFilter:
    def test_only_the_reference_rows(self, admin_client, data):
        body = get(admin_client, '?reference=true')
        assert [item['id'] for item in body['items']] == [2, 1]
        assert body['meta']['total'] == 2 and body['meta']['pages'] == 1
        # the status counts stay global
        assert body['meta']['counts']['pending'] == 5

    def test_with_the_other_filters(self, admin_client, data):
        assert [i['id'] for i in get(admin_client, '?status=all&reference=true')['items']] \
            == [5, 2, 1]
        assert [i['id'] for i in get(admin_client, '?reference=true&field=rbcar_might')
                ['items']] == [2]
        assert get(admin_client, '?reference=true&q=beta')['items'] == []

    def test_reference_false_lists_the_others(self, admin_client, data):
        assert [i['id'] for i in get(admin_client, '?reference=false')['items']] == [6, 4, 3]

    def test_pages(self, admin_client, data):
        for day in range(7, 60):
            db.session.add(change('1', 'rbcar_type', 'Unit', 'Unit', 'obsolete', day=day % 28 + 1))
        db.session.commit()
        body = get(admin_client, '?status=all&reference=true&per_page=50&page=2')
        assert body['meta']['total'] == 56 and body['meta']['pages'] == 2
        assert len(body['items']) == 6

    def test_no_snapshot_lists_nothing(self, admin_client, data, reference_dir):
        (reference_dir / 'dotgg.json').unlink()
        body = get(admin_client, '?reference=true')
        assert body['items'] == [] and body['meta']['total'] == 0

    def test_a_bad_value_is_400(self, admin_client, data):
        resp = admin_client.get(f'{URL}?reference=maybe')
        assert resp.status_code == 400
        assert resp.get_json()['code'] == 'validation_error'

    def test_bounded_statements(self, admin_client, data):
        from sqlalchemy import event
        counted = []

        def before(conn, cursor, statement, params, context, executemany):
            if statement.lstrip().upper().startswith('SELECT') and 'rbusers' not in statement:
                counted.append(statement)

        event.listen(db.engine, 'before_cursor_execute', before)
        try:
            assert admin_client.get(f'{URL}?reference=true').status_code == 200
        finally:
            event.remove(db.engine, 'before_cursor_execute', before)
        assert len(counted) <= 3, counted


class TestBulkOfTheBatch:
    def test_bulk_approve_of_the_filtered_list_applies_only_the_reference_rows(
            self, admin_client, data):
        ids = [item['id'] for item in get(admin_client, '?reference=true&per_page=200')['items']]
        resp = admin_client.post(f'{URL}/bulk', json={'ids': ids, 'action': 'approve'})
        assert resp.get_json()['data']['counts']['approved'] == 2
        db.session.expire_all()
        card = RbCard.query.filter_by(rbcar_rbset_id='OGN', rbcar_id='1').one()
        assert (card.rbcar_domain, card.rbcar_might) == ('Chaos Order', 5)
        pending = sorted(c.rbchg_id for c in RbCardChange.query.filter_by(rbchg_status='pending'))
        assert pending == [3, 4, 6]
        assert get(admin_client, '?reference=true')['items'] == []
