"""F13-i G4 S1: the pure cross-check of card values against the two reference snapshots.

No DB, no network: the snapshots are lists of records in our vocabulary.
"""
import pytest

from app.services import card_reference_check as check
from tests.reference_helpers import ref_card


class TestNormalise:
    @pytest.mark.parametrize('field', ['energy', 'power', 'might'])
    @pytest.mark.parametrize('a, b', [(None, ''), (None, 0), (None, '0'), ('', 0), ('', '0'),
                                      (0, '0')])
    def test_empty_and_zero_stats_are_the_same(self, field, a, b):
        assert check.normalise(field, a) == check.normalise(field, b) == 0

    @pytest.mark.parametrize('field', ['energy', 'power', 'might'])
    def test_a_non_zero_stat_compares_as_a_number(self, field):
        assert check.normalise(field, '3') == check.normalise(field, 3) == 3
        assert check.normalise(field, ' 3 ') == 3
        assert check.normalise(field, 3) != check.normalise(field, 0)
        assert check.normalise(field, 3) != check.normalise(field, 4)
        assert check.normalise(field, None) != check.normalise(field, 1)

    def test_domain_word_order_is_ignored(self):
        assert check.normalise('domain', 'Order Chaos') == check.normalise('domain', 'Chaos Order')

    @pytest.mark.parametrize('empty', [None, '', 'Colorless'])
    def test_colorless_and_empty_domain_are_the_same(self, empty):
        assert check.normalise('domain', empty) == frozenset()
        assert check.same('domain', 'Colorless', empty)

    def test_real_domain_differences_stay(self):
        assert not check.same('domain', 'Fury', 'Chaos')
        assert not check.same('domain', 'Fury Chaos', 'Fury')
        assert not check.same('domain', 'Fury', None)

    def test_type_is_a_set_of_words(self):
        assert check.same('type', 'Unit Gear', 'Gear Unit')
        assert check.same('type', 'Champion Unit', 'Unit Champion')
        assert not check.same('type', 'Champion Unit', 'Unit')
        assert not check.same('type', 'Spell', 'Unit')
        assert not check.same('type', 'Unit', None)
        assert check.same('type', None, '')

    def test_rarity_is_exact_and_empty_is_none(self):
        assert check.normalise('rarity', '') is None
        assert check.normalise('rarity', None) is None
        assert check.same('rarity', 'Rare', 'Rare')
        assert not check.same('rarity', 'Rare', 'Epic')
        assert not check.same('rarity', 'Rare', None)

    def test_unknown_field_is_refused(self):
        with pytest.raises(ValueError):
            check.normalise('name', 'Ahri')


def refs(first, second):
    return check.References(first, second)


class TestReferenceValue:
    def test_both_agree(self):
        lookup = check.reference_value('RAD', '106', refs(
            [ref_card('RAD', '106', domain='Chaos Order', power=None)],
            [ref_card('RAD', '106', domain='Order Chaos', power=0)]))
        assert lookup.status == 'both'
        # the first snapshot (dotgg) gives the value, as it is stored in the snapshot
        assert lookup.values == {'type': 'Unit', 'domain': 'Chaos Order', 'energy': 2,
                                 'power': None, 'might': 3, 'rarity': 'Common'}
        assert lookup.disagree == ()

    def test_a_field_they_disagree_on_is_absent(self):
        lookup = check.reference_value('RAD', '1', refs(
            [ref_card('RAD', '1', rarity='Rare', might=3)],
            [ref_card('RAD', '1', rarity='Epic', might=4)]))
        assert lookup.status == 'both'
        assert 'rarity' not in lookup.values and 'might' not in lookup.values
        assert lookup.values['domain'] == 'Fury'
        assert lookup.disagree == ('might', 'rarity')

    def test_single(self):
        lookup = check.reference_value('RAD', '1', refs([ref_card('RAD', '1')], []))
        assert (lookup.status, lookup.values) == ('single', None)
        lookup = check.reference_value('RAD', '1', refs([], [ref_card('RAD', '1')]))
        assert (lookup.status, lookup.values) == ('single', None)

    def test_none(self):
        lookup = check.reference_value('RAD', '1', refs([ref_card('RAD', '2')],
                                                        [ref_card('RAD', '2')]))
        assert (lookup.status, lookup.values) == ('none', None)

    def test_accepts_snapshot_objects(self):
        class Snap:
            def __init__(self, cards):
                self.cards = cards
        lookup = check.reference_value('RAD', '1', (Snap([ref_card('RAD', '1')]),
                                                    Snap([ref_card('RAD', '1')])))
        assert lookup.status == 'both'


class TestDisagreements:
    def setup_method(self):
        self.snaps = refs([ref_card('RAD', '106', domain='Chaos', energy=3, power=None)],
                          [ref_card('RAD', '106', domain='Chaos', energy=3, power=0)])

    def test_lists_each_field_that_differs(self):
        card = {'set': 'RAD', 'id': '106', 'type': 'Unit', 'domain': 'Fury', 'energy': 3,
                'power': None, 'might': 4, 'rarity': 'Common'}
        assert check.disagreements(card, self.snaps) == [('domain', 'Fury', 'Chaos'),
                                                         ('might', 4, 3)]

    def test_artifacts_are_not_differences(self):
        card = {'set': 'RAD', 'id': '106', 'type': 'Unit', 'domain': 'Chaos', 'energy': 3,
                'power': '', 'might': 3, 'rarity': 'Common'}
        assert check.disagreements(card, self.snaps) == []

    def test_names_are_not_compared(self):
        card = {'set': 'RAD', 'id': '106', 'name': 'Another name', 'type': 'Unit',
                'domain': 'Chaos', 'energy': 3, 'power': 0, 'might': 3, 'rarity': 'Common'}
        assert check.disagreements(card, self.snaps) == []

    def test_a_card_not_in_both_has_none(self):
        assert check.disagreements({'set': 'RAD', 'id': '9', 'domain': 'Fury'},
                                   self.snaps) == []

    def test_only_the_asked_fields(self):
        card = {'set': 'RAD', 'id': '106', 'type': 'Unit', 'domain': 'Fury', 'energy': 3,
                'power': None, 'might': 4, 'rarity': 'Common'}
        assert check.disagreements(card, self.snaps, fields=('might',)) == [('might', 4, 3)]


class TestRealArtifacts:
    """The catalog and both snapshots on 2026-12-04 differed only in representation."""

    DOTGG = [
        ref_card('OGN', '1', type='Unit', domain='Fury', energy=2, power=0, might=3),
        ref_card('OGN', '2', type='Spell', domain='Calm', energy=1, power=0, might=None),
        ref_card('OGN', '275', type='Battlefield', domain=None, energy=None, power=None,
                 might=None, rarity='Uncommon'),
        ref_card('OGN', '40', type='Unit', domain='Chaos Order', energy=4, power=1, might=4),
        ref_card('OGN', '41', type='Legend', domain='Fury Chaos', energy=None, power=None,
                 might=None, rarity='Rare'),
        ref_card('OGN', '42', type='Unit Gear', domain='Mind', energy=0, power=0, might=0),
    ]
    PILTOVER = [
        ref_card('OGN', '1', type='Unit', domain='Fury', energy=2, power=None, might=3),
        ref_card('OGN', '2', type='Spell', domain='Calm', energy=1, power=0, might=None),
        ref_card('OGN', '275', type='Battlefield', domain=None, energy=None, power=None,
                 might=None, rarity='Uncommon'),
        ref_card('OGN', '40', type='Unit', domain='Order Chaos', energy=4, power=1, might=4),
        ref_card('OGN', '41', type='Legend', domain='Chaos Fury', energy=None, power=None,
                 might=None, rarity='Rare'),
        ref_card('OGN', '42', type='Gear Unit', domain='Mind', energy=None, power=None,
                 might=None),
    ]
    CATALOG = [
        {'set': 'OGN', 'id': '1', 'type': 'Unit', 'domain': 'Fury', 'energy': 2, 'power': None,
         'might': 3, 'rarity': 'Common'},
        {'set': 'OGN', 'id': '2', 'type': 'Spell', 'domain': 'Calm', 'energy': 1, 'power': '',
         'might': 0, 'rarity': 'Common'},
        {'set': 'OGN', 'id': '275', 'type': 'Battlefield', 'domain': 'Colorless',
         'energy': 0, 'power': '', 'might': None, 'rarity': 'Uncommon'},
        {'set': 'OGN', 'id': '40', 'type': 'Unit', 'domain': 'Order Chaos', 'energy': 4,
         'power': 1, 'might': 4, 'rarity': 'Common'},
        {'set': 'OGN', 'id': '41', 'type': 'Legend', 'domain': 'Fury Chaos', 'energy': None,
         'power': 0, 'might': None, 'rarity': 'Rare'},
        {'set': 'OGN', 'id': '42', 'type': 'Gear Unit', 'domain': 'Mind', 'energy': None,
         'power': '0', 'might': '', 'rarity': 'Common'},
    ]

    def test_yield_zero_differences(self):
        snaps = refs(self.DOTGG, self.PILTOVER)
        for card in self.CATALOG:
            assert check.reference_value(card['set'], card['id'], snaps).status == 'both'
            assert check.disagreements(card, snaps) == [], card


class TestCopies:
    @pytest.mark.parametrize('set_id, copy', [('OGNX', True), ('PLAT', True), ('OGN', False),
                                              ('X', False)])
    def test_is_copy(self, set_id, copy):
        assert check.is_copy(set_id) is copy
