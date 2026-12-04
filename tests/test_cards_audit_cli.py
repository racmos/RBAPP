"""F13-i G4 S4: `flask cards audit`: the stored catalog against both reference snapshots.

Offline: the snapshots are written to a temporary REFERENCE_DIR; the comparison is the sync's
(`card_reference_check`), so representation artifacts are never differences.
"""
from datetime import date, timedelta

import pytest

from app import db
from app.models.card import RbCard
from app.models.set import RbSet
from tests.reference_helpers import ref_card, write_reference

FRESH_DAYS = 2


@pytest.fixture
def reference_dir(app, tmp_path):
    root = tmp_path / 'reference'
    app.config['REFERENCE_DIR'] = str(root)
    return root


def add_card(set_id, card_id, **values):
    if db.session.get(RbSet, set_id) is None:
        db.session.add(RbSet(rbset_id=set_id, rbset_name=set_id, rbset_outdat=date(2025, 1, 1)))
    defaults = {'rbcar_name': f'Card {card_id}', 'rbcar_type': 'Unit', 'rbcar_domain': 'Fury',
                'rbcar_energy': 2, 'rbcar_power': 0, 'rbcar_might': 3,
                'rbcar_rarity': 'Common'}
    defaults.update(values)
    db.session.add(RbCard(rbcar_rbset_id=set_id, rbcar_id=card_id, **defaults))
    db.session.commit()


def snapshots(root, dotgg, piltover=None, *, days=FRESH_DAYS):
    from app.utils import clock
    when = clock.utcnow() - timedelta(days=days)
    write_reference(root, 'dotgg', dotgg, when)
    write_reference(root, 'piltover', dotgg if piltover is None else piltover, when)


def audit(app, *args):
    return app.test_cli_runner(mix_stderr=False).invoke(args=['cards', 'audit', *args])


@pytest.fixture
def catalog(app, frozen_clock):
    add_card('RAD', '106', rbcar_domain='Fury')                       # wrong domain
    add_card('RAD', '7', rbcar_might=4, rbcar_rarity='Rare')          # wrong might and rarity
    add_card('RAD', '8')                                              # right
    add_card('RAD', 't01', rbcar_type='', rbcar_rarity='')            # token, empty type
    add_card('RAD', '9')                                              # in one snapshot only
    add_card('OGN', '1', rbcar_type='Spell')                          # wrong type
    add_card('OGNX', '1', rbcar_type='Gear')                          # a copy: never compared
    add_card('PLAT', 'ogn1', rbcar_type='Gear')
    return app


REFS = [
    ref_card('RAD', '106', domain='Chaos'),
    ref_card('RAD', '7', might=3, rarity='Common'),
    ref_card('RAD', '8'),
    ref_card('RAD', 't01', type='Token Unit', rarity=None),
    ref_card('OGN', '1'),
    ref_card('OGNX', '1'),
]


class TestAudit:
    def test_prints_each_difference_and_exits_1(self, app, catalog, reference_dir):
        snapshots(reference_dir, REFS + [ref_card('RAD', '9')], REFS)
        result = audit(app)
        assert result.exit_code == 1, result.output
        assert result.output.splitlines() == [
            'OGN-1 type Spell -> Unit',
            'RAD-7 might 4 -> 3',
            'RAD-7 rarity Rare -> Common',
            'RAD-106 domain Fury -> Chaos',
            'RAD-t01 type (empty) -> Token Unit',
            '5 differences in 4 cards (5 cards checked, 1 not in both snapshots, '
            '0 fields the snapshots disagree on, 2 copies skipped).',
        ]

    def test_no_difference_exits_0(self, app, frozen_clock, reference_dir):
        add_card('RAD', '8')
        snapshots(reference_dir, [ref_card('RAD', '8')])
        result = audit(app)
        assert result.exit_code == 0, result.output
        assert result.output.splitlines() == [
            'No differences (1 card checked, 0 not in both snapshots, '
            '0 fields the snapshots disagree on, 0 copies skipped).']

    def test_one_set(self, app, catalog, reference_dir):
        snapshots(reference_dir, REFS)
        result = audit(app, '--set', 'OGN')
        assert result.exit_code == 1
        assert result.output.splitlines()[0] == 'OGN-1 type Spell -> Unit'
        assert result.output.splitlines()[1].startswith('1 difference in 1 card (1 card checked')

    def test_some_fields(self, app, catalog, reference_dir):
        snapshots(reference_dir, REFS)
        result = audit(app, '--field', 'might', '--field', 'domain')
        assert result.output.splitlines()[:2] == ['RAD-7 might 4 -> 3',
                                                  'RAD-106 domain Fury -> Chaos']
        assert len(result.output.splitlines()) == 3

    def test_unknown_field_is_a_usage_error(self, app, catalog, reference_dir):
        snapshots(reference_dir, REFS)
        result = audit(app, '--field', 'name')
        assert result.exit_code == 2

    def test_unknown_set_exits_2(self, app, catalog, reference_dir):
        snapshots(reference_dir, REFS)
        result = audit(app, '--set', 'NOPE')
        assert result.exit_code == 2
        assert 'Unknown set: NOPE' in result.stderr

    def test_the_snapshots_disagreeing_is_not_a_difference(self, app, catalog,
                                                            reference_dir):
        other = [dict(card) for card in REFS]
        other[0]['domain'] = 'Body'                   # RAD-106: Chaos vs Body
        snapshots(reference_dir, REFS, other)
        result = audit(app, '--set', 'RAD')
        assert 'RAD-106 domain Fury -> Chaos' not in result.output
        assert '1 field the snapshots disagree on' in result.output.splitlines()[-1]

    @pytest.mark.parametrize('missing', ['dotgg', 'piltover'])
    def test_a_missing_snapshot_exits_2(self, app, catalog, reference_dir, missing):
        snapshots(reference_dir, REFS)
        (reference_dir / f'{missing}.json').unlink()
        result = audit(app)
        assert result.exit_code == 2
        assert result.output == ''
        assert result.stderr == (f'Cannot audit: the {missing} snapshot is missing or '
                                 'unreadable. Run `flask cards reference refresh` first.\n')

    def test_a_stale_snapshot_is_audited_with_a_warning(self, app, catalog, reference_dir):
        snapshots(reference_dir, REFS, days=31)
        result = audit(app)
        assert result.exit_code == 1
        assert result.stderr.splitlines() == [
            'WARNING: the dotgg snapshot is 31 days old (stale).',
            'WARNING: the piltover snapshot is 31 days old (stale).']
        assert 'RAD-106 domain Fury -> Chaos' in result.output

    def test_writes_nothing(self, app, catalog, reference_dir):
        from app.models.card_change import RbCardChange
        snapshots(reference_dir, REFS)
        before = sorted((c.rbcar_rbset_id, c.rbcar_id, c.rbcar_type, c.rbcar_domain)
                        for c in RbCard.query.all())
        audit(app)
        db.session.expire_all()
        assert sorted((c.rbcar_rbset_id, c.rbcar_id, c.rbcar_type, c.rbcar_domain)
                      for c in RbCard.query.all()) == before
        assert RbCardChange.query.count() == 0


class TestRealArtifacts:
    """The catalog and both snapshots on 2026-12-04: only representation differences, which
    the audit (as the sync) must not report."""

    def test_zero_differences(self, app, frozen_clock, reference_dir):
        add_card('OGN', '1', rbcar_power=None)                                    # '' vs 0
        add_card('OGN', '2', rbcar_type='Spell', rbcar_energy=None, rbcar_might=None)
        add_card('OGN', '275', rbcar_type='Battlefield', rbcar_domain='Colorless',
                 rbcar_energy=None, rbcar_power=None, rbcar_might=None)
        add_card('OGN', '40', rbcar_domain='Order Chaos')
        add_card('OGN', '42', rbcar_type='Unit Gear', rbcar_energy=0, rbcar_might=0)
        dotgg = [ref_card('OGN', '1', power=0),
                 ref_card('OGN', '2', type='Spell', energy=0, might=None),
                 ref_card('OGN', '275', type='Battlefield', domain=None, energy=None,
                          power=None, might=None),
                 ref_card('OGN', '40', domain='Chaos Order'),
                 ref_card('OGN', '42', type='Gear Unit', energy=None, power=None, might=None)]
        piltover = [ref_card('OGN', '1', power=None),
                    ref_card('OGN', '2', type='Spell', energy=None, power=0, might=None),
                    ref_card('OGN', '275', type='Battlefield', domain=None, energy=0,
                             power=0, might=0),
                    ref_card('OGN', '40', domain='Order Chaos'),
                    ref_card('OGN', '42', type='Unit Gear', energy=0, power=0, might=0)]
        snapshots(reference_dir, dotgg, piltover)
        result = audit(app)
        assert result.exit_code == 0, result.output
        assert result.output.startswith('No differences (5 cards checked')
