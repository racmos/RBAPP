"""F13-i G1 (owner decision 2026-12-02): a rejected Riot value is a lock in every sync window.

The lock is a `rejected` row of `rbcardchanges` (no new table): a field whose gallery value
equals the `new_value` of a rejected row of that card and field, newer than the latest
`approved` row of that card and field, is neither applied nor proposed and is counted as
`locked`. An admin edit of a synced field (`PATCH /admin/cards/<set>/<id>`) writes that rejected
row (the replaced value) plus a `card.override` audit row. No network: the gallery and the
images come from fixtures.
"""
import copy
from datetime import datetime

import pytest

from app import db
from app.models.audit import RbAdminAudit
from app.models.card import RbCard
from app.models.card_change import RbCardChange
from app.models.user import User
from app.services import riot_scraper, riot_sync
from tests.test_riot_sync import (ACTIVE_DAY, ACTIVE_RELEASE, GALLERY, MONTHLY_RELEASE,
                                  FakePageSession, FakeSession, make_set, seed_gallery_card)

CARDS_URL = '/riftbound/api/v1/admin/cards'
CHANGES_URL = '/riftbound/api/v1/admin/riot/changes'


@pytest.fixture(autouse=True)
def _images_root(card_images_dir):
    """Every sync here writes images under a temporary root, never the repo."""
    return card_images_dir


@pytest.fixture
def network(monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(riot_sync, '_get_session', lambda: session)
    return session


@pytest.fixture
def ogn1_only(monkeypatch):
    """The gallery serves only OGN-1 (energy 2, power 3, might 4, type Unit)."""
    subset = copy.deepcopy(GALLERY)
    subset['cards'] = [c for c in subset['cards']
                       if c['rbcar_rbset_id'] == 'OGN' and c['rbcar_id'] == '1']
    subset['set_codes'] = ['OGN']

    def _serve(**overrides):
        served = copy.deepcopy(subset)
        served['cards'][0].update(overrides)
        monkeypatch.setattr(riot_sync, 'fetch_gallery', lambda: copy.deepcopy(served))
    _serve()
    return _serve


def change(field, new_value, status, old_value='x', card_id='1'):
    row = RbCardChange(rbchg_rbset_id='OGN', rbchg_rbcar_id=card_id, rbchg_field=field,
                       rbchg_old_value=old_value, rbchg_new_value=new_value,
                       rbchg_status=status, rbchg_detected_at=datetime(2026, 1, 1))
    db.session.add(row)
    db.session.commit()
    return row


def run(now=ACTIVE_DAY):
    return riot_sync.sync(['OGN'], 'manual', now)


def ogn(result):
    return next(s for s in result['sets'] if s['set_id'] == 'OGN')


def card():
    db.session.expire_all()
    return RbCard.query.filter_by(rbcar_rbset_id='OGN', rbcar_id='1').one()


class TestLockInTheSync:
    def test_active_window_keeps_a_locked_value(self, app, network, ogn1_only):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_energy=9)
        change('rbcar_energy', '2', 'rejected', old_value='9')

        result = run()

        assert card().rbcar_energy == 9
        summary = ogn(result)
        assert (summary['locked'], summary['applied'], summary['proposed'],
                summary['unchanged']) == (1, 0, 0, 1)
        assert result['locked'] == 1
        assert RbAdminAudit.query.filter_by(rbaud_action='riot.apply').count() == 0
        assert RbCardChange.query.filter_by(rbchg_status='pending').count() == 0

    def test_monthly_window_does_not_propose_a_locked_value(self, app, network, ogn1_only):
        make_set('OGN', MONTHLY_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_energy=9)
        change('rbcar_energy', '2', 'rejected', old_value='9')

        result = run()

        assert RbCardChange.query.filter_by(rbchg_status='pending').count() == 0
        assert (ogn(result)['locked'], ogn(result)['proposed']) == (1, 0)
        assert card().rbcar_energy == 9

    def test_a_third_value_is_applied_in_an_active_window(self, app, network, ogn1_only):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_energy=9)
        change('rbcar_energy', '5', 'rejected', old_value='9')

        result = run()

        assert card().rbcar_energy == 2
        assert (ogn(result)['locked'], ogn(result)['applied']) == (0, 1)

    def test_a_third_value_is_proposed_in_the_monthly_window(self, app, network, ogn1_only):
        make_set('OGN', MONTHLY_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_energy=9)
        change('rbcar_energy', '5', 'rejected', old_value='9')

        result = run()

        pending = RbCardChange.query.filter_by(rbchg_status='pending').one()
        assert (pending.rbchg_field, pending.rbchg_old_value, pending.rbchg_new_value) == (
            'rbcar_energy', '9', '2')
        assert (ogn(result)['locked'], ogn(result)['proposed']) == (0, 1)

    def test_a_later_approval_ends_the_lock_in_an_active_window(self, app, network, ogn1_only):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_energy=9)
        change('rbcar_energy', '2', 'rejected', old_value='9')
        change('rbcar_energy', '9', 'approved', old_value='2')

        result = run()

        assert card().rbcar_energy == 2
        assert (ogn(result)['locked'], ogn(result)['applied']) == (0, 1)

    def test_monthly_still_skips_a_rejected_value_after_an_approval(self, app, network,
                                                                    ogn1_only):
        """Pinned: the old `_propose` rule (latest rejected value is never proposed again)
        is unchanged in the monthly window, even when an approval ended the lock."""
        make_set('OGN', MONTHLY_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_energy=9)
        change('rbcar_energy', '2', 'rejected', old_value='9')
        change('rbcar_energy', '9', 'approved', old_value='2')

        result = run()

        assert RbCardChange.query.filter_by(rbchg_status='pending').count() == 0
        assert (ogn(result)['locked'], ogn(result)['proposed']) == (0, 0)
        assert card().rbcar_energy == 9

    def test_a_rejection_after_the_approval_locks_again(self, app, network, ogn1_only):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_energy=9)
        change('rbcar_energy', '9', 'approved', old_value='2')
        change('rbcar_energy', '2', 'rejected', old_value='9')

        result = run()

        assert card().rbcar_energy == 9
        assert ogn(result)['locked'] == 1

    def test_any_rejected_value_since_the_last_approval_locks(self, app, network, ogn1_only):
        """Owner answer 2026-12-02 (rule B): not only the latest rejected row."""
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_energy=9)
        change('rbcar_energy', '2', 'rejected', old_value='5')
        change('rbcar_energy', '5', 'rejected', old_value='9')

        result = run()

        assert card().rbcar_energy == 9
        assert ogn(result)['locked'] == 1

    @pytest.mark.parametrize('status', ['pending', 'obsolete', 'approved'])
    def test_only_rejected_rows_lock(self, app, network, ogn1_only, status):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_energy=9)
        change('rbcar_energy', '2', status, old_value='9')

        result = run()

        assert card().rbcar_energy == 2
        assert (ogn(result)['locked'], ogn(result)['applied']) == (0, 1)

    def test_numbers_compare_as_numbers(self, app, network, ogn1_only):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_energy=9)
        change('rbcar_energy', '02', 'rejected', old_value='9')

        result = run()

        assert card().rbcar_energy == 9
        assert ogn(result)['locked'] == 1

    def test_a_rejected_row_of_another_card_or_field_does_not_lock(self, app, network,
                                                                   ogn1_only):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_energy=9)
        seed_gallery_card('OGN', '2')
        change('rbcar_energy', '2', 'rejected', old_value='9', card_id='2')
        change('rbcar_power', '2', 'rejected', old_value='9')

        result = run()

        assert card().rbcar_energy == 2
        assert ogn(result)['locked'] == 0

    def test_an_unlocked_field_of_the_same_card_is_still_applied(self, app, network,
                                                                 ogn1_only):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_energy=9, rbcar_power=8)
        change('rbcar_energy', '2', 'rejected', old_value='9')

        result = run()

        stored = card()
        assert (stored.rbcar_energy, stored.rbcar_power) == (9, 3)
        summary = ogn(result)
        assert (summary['locked'], summary['applied'], summary['unchanged']) == (1, 1, 0)
        audit = RbAdminAudit.query.filter_by(rbaud_action='riot.apply').one()
        assert audit.rbaud_details == {'fields': {'rbcar_power': [8, 3]}}

    def test_an_unlocked_field_of_the_same_card_is_still_proposed(self, app, network,
                                                                  ogn1_only):
        make_set('OGN', MONTHLY_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_energy=9, rbcar_power=8)
        change('rbcar_energy', '2', 'rejected', old_value='9')

        result = run()

        pending = RbCardChange.query.filter_by(rbchg_status='pending').one()
        assert (pending.rbchg_field, pending.rbchg_new_value) == ('rbcar_power', '3')
        assert (ogn(result)['locked'], ogn(result)['proposed']) == (1, 1)

    def test_text_fields_lock_too(self, app, network, ogn1_only):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_domain='chaos')
        change('rbcar_domain', 'fury', 'rejected', old_value='chaos')

        result = run()

        assert card().rbcar_domain == 'chaos'
        assert ogn(result)['locked'] == 1

    def test_total_locked_adds_the_sets(self, app, network, monkeypatch):
        make_set('OGN', ACTIVE_RELEASE)
        make_set('OGS', MONTHLY_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_energy=9, rbcar_might=1)
        seed_gallery_card('OGN', '2')
        seed_gallery_card('OGS', '5', rbcar_rarity='Epic')
        change('rbcar_energy', '2', 'rejected')
        change('rbcar_might', '4', 'rejected')
        db.session.add(RbCardChange(rbchg_rbset_id='OGS', rbchg_rbcar_id='5',
                                    rbchg_field='rbcar_rarity', rbchg_new_value='Rare',
                                    rbchg_status='rejected',
                                    rbchg_detected_at=datetime(2026, 1, 1)))
        db.session.commit()
        monkeypatch.setattr(riot_sync, 'fetch_gallery', lambda: copy.deepcopy(GALLERY))

        result = riot_sync.sync(None, 'manual', ACTIVE_DAY)

        assert [(s['set_id'], s['locked']) for s in result['sets']] == [('OGN', 2), ('OGS', 1)]
        assert result['locked'] == 3

    def test_no_difference_counts_nothing_locked(self, app, network, ogn1_only):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1')
        change('rbcar_energy', '2', 'rejected')

        result = run()

        assert (ogn(result)['locked'], ogn(result)['unchanged']) == (0, 1)
        assert result['locked'] == 0


class TestLockedFieldsHelper:
    def test_returns_the_locked_fields_of_the_diff(self, app):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_energy=9, rbcar_power=8)
        change('rbcar_energy', ' 2', 'rejected')
        stored = card()
        diff = {'rbcar_energy': [9, 2], 'rbcar_power': [8, 3]}
        assert riot_sync._locked_fields(stored, diff) == {'rbcar_energy'}
        assert riot_sync._locked_fields(stored, {}) == set()

    def test_a_null_gallery_value_matches_a_rejected_null(self, app):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_might=4)
        change('rbcar_might', None, 'rejected')
        change('rbcar_artist', None, 'rejected')
        stored = card()
        diff = {'rbcar_might': [4, None], 'rbcar_artist': ['An Artist', '']}
        assert riot_sync._locked_fields(stored, diff) == {'rbcar_might', 'rbcar_artist'}


class TestAdminOverride:
    """S2: an admin edit of a synced field rejects the replaced value in the same transaction."""

    @pytest.fixture
    def stored(self, app):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1')
        return app

    def test_edit_writes_a_rejected_row_and_an_override_audit(self, admin_client, stored,
                                                              frozen_clock):
        resp = admin_client.patch(f'{CARDS_URL}/OGN/1', json={'type': 'Spell'})
        assert resp.status_code == 200
        assert resp.get_json()['data']['type'] == 'Spell'

        admin = User.query.filter_by(username='admin').one()
        row = RbCardChange.query.one()
        assert (row.rbchg_rbset_id, row.rbchg_rbcar_id, row.rbchg_field, row.rbchg_old_value,
                row.rbchg_new_value, row.rbchg_status) == (
            'OGN', '1', 'rbcar_type', 'Spell', 'Unit', 'rejected')
        assert row.rbchg_decided_by == admin.id
        assert row.rbchg_decided_at == datetime(2030, 1, 1, 12, 0)
        assert row.rbchg_detected_at == datetime(2030, 1, 1, 12, 0)
        assert row.rbchg_job_id is None

        override = RbAdminAudit.query.filter_by(rbaud_action='card.override').one()
        assert (override.rbaud_target_type, override.rbaud_target_id) == ('card', 'OGN-1')
        assert override.rbaud_actor_username == 'admin'
        assert override.rbaud_details == {'set': 'OGN', 'card': '1', 'field': 'rbcar_type',
                                          'old': 'Unit', 'new': 'Spell'}
        update = RbAdminAudit.query.filter_by(rbaud_action='card.update').one()
        assert update.rbaud_details == {'type': ['Unit', 'Spell']}

    def test_numbers_are_stored_as_text(self, admin_client, stored):
        admin_client.patch(f'{CARDS_URL}/OGN/1', json={'might': 5})
        row = RbCardChange.query.one()
        assert (row.rbchg_field, row.rbchg_old_value, row.rbchg_new_value) == (
            'rbcar_might', '5', '4')
        override = RbAdminAudit.query.filter_by(rbaud_action='card.override').one()
        assert override.rbaud_details == {'set': 'OGN', 'card': '1', 'field': 'rbcar_might',
                                          'old': 4, 'new': 5}

    def test_one_row_and_one_audit_per_changed_field(self, admin_client, stored):
        admin_client.patch(f'{CARDS_URL}/OGN/1',
                           json={'domain': 'chaos', 'energy': 2, 'rarity': 'Rare'})
        rows = RbCardChange.query.order_by(RbCardChange.rbchg_field).all()
        assert [(r.rbchg_field, r.rbchg_old_value, r.rbchg_new_value) for r in rows] == [
            ('rbcar_domain', 'chaos', 'fury'), ('rbcar_rarity', 'Rare', 'Common')]
        assert RbAdminAudit.query.filter_by(rbaud_action='card.override').count() == 2

    def test_an_unchanged_value_writes_nothing(self, admin_client, stored):
        resp = admin_client.patch(f'{CARDS_URL}/OGN/1', json={'type': 'Unit', 'energy': 2})
        assert resp.status_code == 200
        assert RbCardChange.query.count() == 0
        assert RbAdminAudit.query.count() == 0

    def test_a_pending_change_of_the_field_is_left_alone(self, admin_client, stored):
        pending = change('rbcar_type', 'Gear', 'pending', old_value='Unit')
        admin_client.patch(f'{CARDS_URL}/OGN/1', json={'type': 'Spell'})
        db.session.expire_all()
        assert db.session.get(RbCardChange, pending.rbchg_id).rbchg_status == 'pending'
        assert RbCardChange.query.filter_by(rbchg_status='rejected').count() == 1

    def test_a_field_outside_the_synced_list_writes_no_row(self, app, admin_client, stored):
        from app.services import change_review
        with app.test_request_context():
            assert change_review.record_overrides(
                card(), {'rbcar_not_synced': ['a', 'b']}, actor=User.query.first()) == 0
        db.session.commit()
        assert RbCardChange.query.count() == 0
        assert RbAdminAudit.query.filter_by(rbaud_action='card.override').count() == 0

    def test_the_sync_keeps_the_admin_value_in_an_active_window(self, admin_client, stored,
                                                                network, ogn1_only):
        admin_client.patch(f'{CARDS_URL}/OGN/1', json={'type': 'Spell', 'might': 5})

        result = run()

        stored_card = card()
        assert (stored_card.rbcar_type, stored_card.rbcar_might) == ('Spell', 5)
        assert (ogn(result)['locked'], ogn(result)['applied']) == (2, 0)

    def test_two_admin_edits_keep_the_riot_value_locked(self, admin_client, stored,
                                                        network, ogn1_only):
        admin_client.patch(f'{CARDS_URL}/OGN/1', json={'type': 'Spell'})
        admin_client.patch(f'{CARDS_URL}/OGN/1', json={'type': 'Gear'})

        result = run()

        assert card().rbcar_type == 'Gear'
        assert ogn(result)['locked'] == 1

    def test_the_monthly_sync_proposes_nothing_after_an_admin_edit(self, admin_client, app,
                                                                    network, ogn1_only):
        make_set('OGN', MONTHLY_RELEASE)
        seed_gallery_card('OGN', '1')
        admin_client.patch(f'{CARDS_URL}/OGN/1', json={'domain': 'chaos'})

        result = run()

        assert RbCardChange.query.filter_by(rbchg_status='pending').count() == 0
        assert ogn(result)['locked'] == 1

    def test_a_change_rejected_in_review_locks_the_active_window(self, admin_client, app,
                                                                 network, ogn1_only):
        """Rejecting through the review screen (unchanged) is a lock too."""
        make_set('OGN', MONTHLY_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_energy=9)
        proposal = change('rbcar_energy', '2', 'pending', old_value='9')
        assert admin_client.post(f'{CHANGES_URL}/{proposal.rbchg_id}/reject').status_code == 200
        assert RbAdminAudit.query.filter_by(rbaud_action='card.override').count() == 0
        assert RbCardChange.query.count() == 1

        from app.models.set import RbSet
        db.session.get(RbSet, 'OGN').rbset_outdat = ACTIVE_RELEASE
        db.session.commit()
        result = run()

        assert card().rbcar_energy == 9
        assert ogn(result)['locked'] == 1


class TestGalleryUrl:
    """S3: the gallery moved to playriftbound.com (the old host answers 301)."""

    def test_the_gallery_url_is_on_the_new_host(self):
        assert riot_scraper.GALLERY_URL == 'https://playriftbound.com/en-us/card-gallery/'

    def test_the_fetch_requests_the_new_url(self, monkeypatch):
        with open('tests/fixtures/riot/gallery.html') as handle:
            session = FakePageSession(handle.read())
        monkeypatch.setattr(riot_sync, '_get_session', lambda: session)
        riot_sync.fetch_gallery()
        assert session.urls == ['https://playriftbound.com/en-us/card-gallery/']
