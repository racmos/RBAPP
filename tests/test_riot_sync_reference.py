"""F13-i G4 S2: the Riot sync cross-checks the gallery against the two reference snapshots.

Owner decisions 2026-12-02/04: a gallery value that contradicts both references is held (never
applied, in any window); a stored value that differs from both references gets a pending change
with the reference value (never applied by the sync); only when both snapshots carry the card and
agree; no snapshot or a stale one = no check. No network: the gallery, the images and the
snapshots are fixtures.
"""
from datetime import datetime, timedelta

import pytest

from app import db
from app.models.card import RbCard
from app.models.card_change import RbCardChange
from app.services import card_reference_check, riot_sync
from tests.reference_helpers import ref_card, write_reference
from tests.test_riot_sync import (
    ACTIVE_DAY, ACTIVE_RELEASE, GALLERY, MONTHLY_RELEASE, FakeSession, make_set,
    seed_gallery_card,
)

FRESH = ACTIVE_DAY - timedelta(days=1)
STALE = ACTIVE_DAY - timedelta(days=31)

# Both references as the gallery has the three cards, unless a test changes one.
BASE = [
    ref_card('OGN', '1', type='Unit', domain='Fury', energy=2, power=3, might=4,
             rarity='Common'),
    ref_card('OGN', '2', type='Spell', domain='Calm', energy=1, power=0, might=None,
             rarity='Common'),
    ref_card('OGS', '5', type='Legend', domain='Mind', energy=None, power=None, might=None,
             rarity='Rare'),
]

COUNTERS = ('held_by_reference', 'reference_proposed', 'reference_checked',
            'reference_skipped', 'reference_error')


@pytest.fixture(autouse=True)
def _images_root(card_images_dir):
    return card_images_dir


@pytest.fixture
def network(monkeypatch):
    session = FakeSession()
    monkeypatch.setattr(riot_sync, '_get_session', lambda: session)
    return session


@pytest.fixture
def gallery(monkeypatch):
    """The test gallery; `gallery(changes)` edits a card: {(set, id): {field: value}}."""
    import copy
    edits = {}

    def _fake():
        data = copy.deepcopy(GALLERY)
        for card in data['cards']:
            card.update(edits.get((card['rbcar_rbset_id'], card['rbcar_id']), {}))
        return data
    monkeypatch.setattr(riot_sync, 'fetch_gallery', _fake)
    return edits


@pytest.fixture
def reference_dir(app, tmp_path):
    root = tmp_path / 'reference'
    app.config['REFERENCE_DIR'] = str(root)
    return root


def references(root, dotgg_edits=None, piltover_edits=None, *, when=FRESH, only=None):
    """Write both snapshots from BASE; `*_edits` {(set, id): {field: value} | None (absent)}."""
    for name, edits in (('dotgg', dotgg_edits or {}), ('piltover', piltover_edits or {})):
        if only and name not in only:
            continue
        cards = []
        for card in BASE:
            key = (card['set'], card['id'])
            if key in edits and edits[key] is None:
                continue
            cards.append({**card, **edits.get(key, {})})
        write_reference(root, name, cards, when)


def both(set_id, card_id, **values):
    edit = {(set_id, card_id): values}
    return edit, edit


def run(**kwargs):
    kwargs.setdefault('trigger', 'manual')
    kwargs.setdefault('now', ACTIVE_DAY)
    return riot_sync.sync(**kwargs)


def summary(result, set_id='OGN'):
    return next(s for s in result['sets'] if s['set_id'] == set_id)


def card(set_id='OGN', card_id='1'):
    db.session.expire_all()
    return RbCard.query.filter_by(rbcar_rbset_id=set_id, rbcar_id=card_id).one()


def changes():
    return [(c.rbchg_rbset_id, c.rbchg_rbcar_id, c.rbchg_field, c.rbchg_old_value,
             c.rbchg_new_value, c.rbchg_status)
            for c in RbCardChange.query.order_by(RbCardChange.rbchg_id).all()]


class TestHold:
    def test_a_gallery_value_against_both_references_is_held_in_an_active_window(
            self, app, network, gallery, reference_dir):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_domain='Chaos', rbcar_energy=5)
        references(reference_dir, *both('OGN', '1', domain='Chaos'))
        result = run(set_codes=['OGN'])
        ogn = summary(result)
        stored = card()
        assert stored.rbcar_domain == 'Chaos'          # held: the gallery 'fury' is not applied
        assert stored.rbcar_energy == 2                # the gallery agrees with the references
        assert ogn['held_by_reference'] == 1 and ogn['applied'] == 1
        assert ogn['reference_proposed'] == 0
        assert changes() == []
        assert result['reference'] == 'ok' and result['held_by_reference'] == 1

    def test_a_held_value_is_not_proposed_in_the_monthly_window(self, app, network, gallery,
                                                                reference_dir):
        make_set('OGN', MONTHLY_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_domain='Chaos')
        seed_gallery_card('OGN', '2')
        references(reference_dir, *both('OGN', '1', domain='Chaos'))
        result = run(set_codes=['OGN'])
        assert summary(result)['held_by_reference'] == 1
        assert summary(result)['proposed'] == 0 and summary(result)['unchanged'] == 2
        assert changes() == []

    def test_a_gallery_value_that_agrees_with_the_references_is_applied(
            self, app, network, gallery, reference_dir):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_domain='Chaos')
        references(reference_dir)                      # both say Fury, as the gallery
        result = run(set_codes=['OGN'])
        assert card().rbcar_domain == 'fury'
        assert summary(result)['held_by_reference'] == 0 and summary(result)['applied'] == 1
        assert changes() == []

    def test_spelling_differences_are_not_held(self, app, network, gallery, reference_dir):
        make_set('OGN', ACTIVE_RELEASE)
        gallery[('OGN', '1')] = {'rbcar_domain': 'Order Chaos', 'rbcar_power': None}
        seed_gallery_card('OGN', '1', rbcar_domain='Fury', rbcar_power=3)
        references(reference_dir, *both('OGN', '1', domain='Chaos Order', power=0))
        result = run(set_codes=['OGN'])
        assert card().rbcar_domain == 'Order Chaos' and card().rbcar_power is None
        assert summary(result)['held_by_reference'] == 0
        assert changes() == []


class TestPropose:
    def test_stored_and_gallery_agree_but_both_references_differ(self, app, network, gallery,
                                                                 reference_dir):
        """The RAD-106 case: Riot and the catalog say the same wrong value."""
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1')
        references(reference_dir, *both('OGN', '1', domain='Chaos Order', might=5))
        result = run(set_codes=['OGN'], job_id=None)
        assert changes() == [('OGN', '1', 'rbcar_domain', 'fury', 'Chaos Order', 'pending'),
                             ('OGN', '1', 'rbcar_might', '4', '5', 'pending')]
        assert card().rbcar_domain == 'fury' and card().rbcar_might == 4   # never applied
        ogn = summary(result)
        assert ogn['reference_proposed'] == 2 and ogn['unchanged'] == 1
        assert result['reference_proposed'] == 2

    def test_a_second_run_does_not_add_or_recount(self, app, network, gallery, reference_dir):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1')
        references(reference_dir, *both('OGN', '1', domain='Chaos'))
        run(set_codes=['OGN'])
        again = run(set_codes=['OGN'], now=ACTIVE_DAY + timedelta(hours=6))
        assert changes() == [('OGN', '1', 'rbcar_domain', 'fury', 'Chaos', 'pending')]
        assert summary(again)['reference_proposed'] == 0

    def test_held_and_proposed_together(self, app, network, gallery, reference_dir):
        make_set('OGN', ACTIVE_RELEASE)
        gallery[('OGN', '1')] = {'rbcar_rarity': 'Epic'}
        seed_gallery_card('OGN', '1', rbcar_rarity='Uncommon')
        references(reference_dir, *both('OGN', '1', rarity='Rare'))
        result = run(set_codes=['OGN'])
        assert card().rbcar_rarity == 'Uncommon'
        assert changes() == [('OGN', '1', 'rbcar_rarity', 'Uncommon', 'Rare', 'pending')]
        assert summary(result)['held_by_reference'] == 1
        assert summary(result)['reference_proposed'] == 1

    def test_a_pending_riot_value_becomes_the_reference_value(self, app, network, gallery,
                                                              reference_dir):
        make_set('OGN', MONTHLY_RELEASE)
        seed_gallery_card('OGN', '1')
        db.session.add(RbCardChange(rbchg_rbset_id='OGN', rbchg_rbcar_id='1',
                                    rbchg_field='rbcar_domain', rbchg_old_value='fury',
                                    rbchg_new_value='Mind', rbchg_status='pending',
                                    rbchg_detected_at=datetime(2026, 9, 1)))
        db.session.commit()
        references(reference_dir, *both('OGN', '1', domain='Chaos'))
        result = run(set_codes=['OGN'])
        assert changes() == [('OGN', '1', 'rbcar_domain', 'fury', 'Chaos', 'pending')]
        assert summary(result)['reference_proposed'] == 1

    def test_a_riot_proposal_equal_to_the_references_is_not_doubled(
            self, app, network, gallery, reference_dir):
        make_set('OGN', MONTHLY_RELEASE)
        gallery[('OGN', '1')] = {'rbcar_domain': 'Order Chaos'}
        seed_gallery_card('OGN', '1')
        references(reference_dir, *both('OGN', '1', domain='Chaos Order'))
        result = run(set_codes=['OGN'])
        assert changes() == [('OGN', '1', 'rbcar_domain', 'fury', 'Order Chaos', 'pending')]
        assert summary(result)['proposed'] == 1
        assert summary(result)['reference_proposed'] == 0

    def test_new_cards_are_inserted_as_riot_says_then_proposed(self, app, network, gallery,
                                                               reference_dir):
        make_set('OGN', ACTIVE_RELEASE)
        references(reference_dir, *both('OGN', '2', type='Unit', might=2))
        result = run(set_codes=['OGN'])
        stored = card('OGN', '2')
        assert stored.rbcar_type == 'Spell' and stored.rbcar_might is None
        assert changes() == [('OGN', '2', 'rbcar_type', 'Spell', 'Unit', 'pending'),
                             ('OGN', '2', 'rbcar_might', None, '2', 'pending')]
        ogn = summary(result)
        assert ogn['inserted'] == 2 and ogn['reference_proposed'] == 2
        assert ogn['reference_checked'] == 2 and ogn['held_by_reference'] == 0

    def test_a_rejected_reference_value_is_not_proposed_again(self, app, network, gallery,
                                                               reference_dir):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1')
        db.session.add(RbCardChange(rbchg_rbset_id='OGN', rbchg_rbcar_id='1',
                                    rbchg_field='rbcar_domain', rbchg_old_value='fury',
                                    rbchg_new_value='Chaos', rbchg_status='rejected',
                                    rbchg_detected_at=datetime(2026, 9, 1),
                                    rbchg_decided_at=datetime(2026, 9, 2)))
        db.session.commit()
        references(reference_dir, *both('OGN', '1', domain='Chaos'))
        result = run(set_codes=['OGN'])
        assert [c[-1] for c in changes()] == ['rejected']
        assert summary(result)['reference_proposed'] == 0

    def test_a_newer_approval_ends_that_lock(self, app, network, gallery, reference_dir):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1')
        for status, value in (('rejected', 'Chaos'), ('approved', 'fury')):
            db.session.add(RbCardChange(rbchg_rbset_id='OGN', rbchg_rbcar_id='1',
                                        rbchg_field='rbcar_domain', rbchg_old_value='x',
                                        rbchg_new_value=value, rbchg_status=status,
                                        rbchg_detected_at=datetime(2026, 9, 1),
                                        rbchg_decided_at=datetime(2026, 9, 2)))
        db.session.commit()
        references(reference_dir, *both('OGN', '1', domain='Chaos'))
        assert summary(run(set_codes=['OGN']))['reference_proposed'] == 1


class TestOnlyWhenBothAgree:
    def test_one_source_disagreeing_is_only_a_counter(self, app, network, gallery,
                                                      reference_dir):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_domain='Chaos')
        references(reference_dir, {('OGN', '1'): {'domain': 'Chaos'}},
                   {('OGN', '1'): {'domain': 'Body'}})
        result = run(set_codes=['OGN'])
        assert card().rbcar_domain == 'fury'           # applied as without references
        ogn = summary(result)
        assert ogn['held_by_reference'] == 0 and ogn['reference_proposed'] == 0
        assert ogn['reference_checked'] == 2 and ogn['reference_skipped'] == 1
        assert changes() == []

    def test_a_card_missing_from_one_snapshot_is_skipped(self, app, network, gallery,
                                                         reference_dir):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_domain='Chaos')
        references(reference_dir, {('OGN', '1'): {'domain': 'Chaos'}},
                   {('OGN', '1'): None})
        result = run(set_codes=['OGN'])
        assert card().rbcar_domain == 'fury'
        ogn = summary(result)
        assert (ogn['reference_checked'], ogn['reference_skipped']) == (1, 1)
        assert changes() == []

    def test_copies_are_never_compared(self, app, network, monkeypatch, reference_dir):
        make_set('OGNX', ACTIVE_RELEASE)
        monkeypatch.setattr(riot_sync, 'fetch_gallery', lambda: {
            'cards': [{**GALLERY['cards'][0], 'rbcar_rbset_id': 'OGNX'}],
            'set_codes': ['OGNX'], 'unparsed': 0})
        base_x = [{**c, 'set': 'OGNX', 'domain': 'Chaos'} for c in BASE[:1]]
        write_reference(reference_dir, 'dotgg', base_x, FRESH)
        write_reference(reference_dir, 'piltover', base_x, FRESH)
        result = run(set_codes=['OGNX'])
        ogn = summary(result, 'OGNX')
        assert ogn['inserted'] == 1
        assert all(ogn[key] == 0 for key in COUNTERS)
        assert changes() == []


class TestSnapshotsOff:
    @pytest.mark.parametrize('setup, status', [
        ('missing', 'none'), ('one_missing', 'none'), ('corrupt', 'none'), ('stale', 'stale')])
    def test_no_check(self, app, network, gallery, reference_dir, setup, status):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_domain='Chaos')
        seed_gallery_card('OGN', '2', rbcar_might=None)
        edits = both('OGN', '1', domain='Chaos')
        if setup == 'one_missing':
            references(reference_dir, *edits, only=('dotgg',))
        elif setup == 'corrupt':
            references(reference_dir, *edits)
            (reference_dir / 'piltover.json').write_text('{"cards": [', encoding='utf-8')
        elif setup == 'stale':
            references(reference_dir, *edits)
            references(reference_dir, *edits, when=STALE, only=('piltover',))
        result = run(set_codes=['OGN'])
        assert result['reference'] == status
        assert card().rbcar_domain == 'fury'
        assert changes() == []
        assert all(summary(result)[key] == 0 for key in COUNTERS)
        assert all(result[key] == 0 for key in COUNTERS)

    def test_references_off_change_nothing(self, app, network, gallery, reference_dir):
        """The same catalog and gallery give the same cards, rows and counters with no
        snapshot as with stale ones (the sync of before G4)."""
        outcomes = []
        for stale in (False, True):
            make_set('OGN', MONTHLY_RELEASE)
            make_set('OGS', ACTIVE_RELEASE)
            gallery[('OGN', '2')] = {'rbcar_energy': 7}
            seed_gallery_card('OGN', '1', rbcar_domain='Chaos')
            seed_gallery_card('OGS', '5', rbcar_rarity='Epic')
            if stale:
                references(reference_dir, *both('OGN', '1', domain='Chaos'), when=STALE)
            result = run()
            cards = sorted((c.rbcar_rbset_id, c.rbcar_id, c.rbcar_domain, c.rbcar_energy,
                            c.rbcar_rarity) for c in RbCard.query.all())
            outcomes.append((result['reference'], cards, changes(),
                             # images: the second round finds the files of the first
                             [{k: v for k, v in s.items() if k not in COUNTERS + ('images',)}
                              for s in result['sets']],
                             {k: v for k, v in result.items()
                              if k not in COUNTERS + ('reference', 'sets')}))
            RbCardChange.query.delete()
            RbCard.query.delete()
            from app.models.set import RbSet
            RbSet.query.delete()
            db.session.commit()
        (status_a, *rest_a), (status_b, *rest_b) = outcomes
        assert (status_a, status_b) == ('none', 'stale')
        assert rest_a == rest_b
        cards, rows, sets, _ = rest_a
        assert ('OGN', '1', 'fury', 2, 'Common') not in cards       # monthly: proposed
        assert ('OGS', '5', 'mind', None, 'Rare') in cards           # active: applied
        assert ('OGN', '2', 'calm', 7, 'Common') in cards            # inserted
        assert rows == [('OGN', '1', 'rbcar_domain', 'Chaos', 'fury', 'pending')]


class TestLockStillWins:
    def test_a_locked_gallery_value_is_counted_locked_not_held(self, app, network, gallery,
                                                               reference_dir):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_domain='Chaos')
        db.session.add(RbCardChange(rbchg_rbset_id='OGN', rbchg_rbcar_id='1',
                                    rbchg_field='rbcar_domain', rbchg_old_value='Chaos',
                                    rbchg_new_value='fury', rbchg_status='rejected',
                                    rbchg_detected_at=datetime(2026, 9, 1),
                                    rbchg_decided_at=datetime(2026, 9, 1)))
        db.session.commit()
        references(reference_dir, *both('OGN', '1', domain='Chaos'))
        result = run(set_codes=['OGN'])
        assert card().rbcar_domain == 'Chaos'
        assert summary(result)['locked'] == 1 and summary(result)['held_by_reference'] == 0
        assert len(changes()) == 1

    def test_a_locked_gallery_value_still_lets_the_reference_be_proposed(
            self, app, network, gallery, reference_dir):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_domain='Body')
        db.session.add(RbCardChange(rbchg_rbset_id='OGN', rbchg_rbcar_id='1',
                                    rbchg_field='rbcar_domain', rbchg_old_value='Body',
                                    rbchg_new_value='fury', rbchg_status='rejected',
                                    rbchg_detected_at=datetime(2026, 9, 1),
                                    rbchg_decided_at=datetime(2026, 9, 1)))
        db.session.commit()
        references(reference_dir, *both('OGN', '1', domain='Chaos'))
        result = run(set_codes=['OGN'])
        assert card().rbcar_domain == 'Body'
        assert summary(result)['locked'] == 1
        assert changes()[-1] == ('OGN', '1', 'rbcar_domain', 'Body', 'Chaos', 'pending')


class TestNeverFailsTheSync:
    def test_a_failing_lookup_is_counted(self, app, network, gallery, reference_dir,
                                         monkeypatch):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_domain='Chaos')
        references(reference_dir, *both('OGN', '1', domain='Chaos'))

        def _boom(self, set_id, card_id):
            raise RuntimeError('broken')
        monkeypatch.setattr(card_reference_check.References, 'lookup', _boom)
        result = run(set_codes=['OGN'])
        ogn = summary(result)
        assert ogn['error'] is None and ogn['inserted'] == 1 and ogn['applied'] == 1
        assert card().rbcar_domain == 'fury'          # as without references
        assert ogn['reference_error'] == 2 and result['reference_error'] == 2

    def test_a_failing_hold_is_counted_and_holds_nothing(self, app, network, gallery,
                                                         reference_dir, monkeypatch):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_domain='Chaos')
        references(reference_dir, *both('OGN', '1', domain='Chaos'))

        def _boom(field, first, second):
            raise RuntimeError('broken')
        monkeypatch.setattr(card_reference_check, 'same', _boom)
        result = run(set_codes=['OGN'])
        ogn = summary(result)
        assert ogn['error'] is None and card().rbcar_domain == 'fury'
        assert ogn['held_by_reference'] == 0 and ogn['reference_error'] >= 1

    def test_a_failing_proposal_rolls_back_only_itself(self, app, network, gallery,
                                                       reference_dir, monkeypatch):
        make_set('OGN', ACTIVE_RELEASE)
        seed_gallery_card('OGN', '1', rbcar_energy=9)
        references(reference_dir, *both('OGN', '1', domain='Chaos'))
        real = riot_sync._propose_field

        def _half(card, field, old, new, job_id, moment, **kwargs):
            real(card, field, old, new, job_id, moment, **kwargs)
            raise RuntimeError('broken')
        monkeypatch.setattr(riot_sync, '_propose_field', _half)
        result = run(set_codes=['OGN'])
        ogn = summary(result)
        assert ogn['error'] is None and ogn['reference_error'] == 1
        assert card().rbcar_energy == 2               # the gallery apply stayed
        assert changes() == []                        # the half-made proposal did not

    def test_unreadable_snapshots_are_counted(self, app, network, gallery, reference_dir,
                                              monkeypatch):
        from app.services import card_reference
        make_set('OGN', ACTIVE_RELEASE)

        def _boom(*args, **kwargs):
            raise RuntimeError('broken')
        monkeypatch.setattr(card_reference, 'load_references', _boom)
        result = run(set_codes=['OGN'])
        assert result['reference'] == 'none' and result['reference_error'] == 1
        assert summary(result)['inserted'] == 2


class TestResultShape:
    def test_counters_per_set_and_in_total(self, app, network, gallery, reference_dir):
        make_set('OGN', ACTIVE_RELEASE)
        references(reference_dir)
        result = run(set_codes=['OGN'])
        assert result['reference'] == 'ok'
        assert {key: result[key] for key in COUNTERS} == {
            'held_by_reference': 0, 'reference_proposed': 0, 'reference_checked': 2,
            'reference_skipped': 0, 'reference_error': 0}
        assert {key: summary(result)[key] for key in COUNTERS} == {
            'held_by_reference': 0, 'reference_proposed': 0, 'reference_checked': 2,
            'reference_skipped': 0, 'reference_error': 0}
