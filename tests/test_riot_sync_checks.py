"""F13-i G2 S2: the sanity checks at the end of each set of a Riot sync.

The findings of `app/services/card_sanity.py` over a set's stored cards (after the
inserts and applies) go to the set summary as `warnings` (at most 20) and
`warnings_total`, plus a top-level `warnings_total`. They never change data and never
fail a sync: a broken rule is logged and counted in `warnings_error`. No network.
"""
from datetime import date, datetime

from app import db
from app.models.card import RbCard
from app.models.set import RbSet
from app.services import card_sanity, riot_sync
from tests.test_riot_sync import (  # noqa: F401  (fixtures)
    _images_root, network, make_set, ACTIVE_RELEASE, MONTHLY_RELEASE)

ACTIVE_DAY = datetime(2026, 10, 10)


def g(set_id, card_id, name, type='Unit', domain='Fury', might=2, rarity='Common',
      tags=''):
    """One parsed gallery card."""
    return {'rbcar_rbset_id': set_id, 'rbcar_id': card_id, 'rbcar_name': name,
            'rbcar_domain': domain, 'rbcar_type': type, 'rbcar_tags': tags,
            'rbcar_energy': 1, 'rbcar_power': None, 'rbcar_might': might,
            'rbcar_ability': '', 'rbcar_rarity': rarity, 'rbcar_artist': 'An Artist',
            'image_url': None, 'image': None}


RADIANCE = [
    g('RDN', '1', 'Amateur Demolitionist'),
    g('RDN', '2', 'Bilgewater Tracker'),
    g('RDN', '3', 'Brawl', type='Spell', might=None),
    g('RDN', '4', 'Runeblade Anvil', type='Unit', domain='Chaos', might=None,
      rarity='Uncommon'),
    g('RDN', '5', 'Coalesced Energy', type='Spell', might=3, rarity='Uncommon'),
    g('RDN', '6', 'Detonation Amplifier', type='Gear', might=None, rarity='Uncommon'),
    g('RDN', '7', 'Whirling Twirligig', type='', domain='', might=None),
]


def use_gallery(monkeypatch, cards):
    gallery = {'cards': cards, 'set_codes': sorted({c['rbcar_rbset_id'] for c in cards}),
               'unparsed': 0, 'unparsed_ids': []}
    monkeypatch.setattr(riot_sync, 'fetch_gallery', lambda: gallery)


def run(**kwargs):
    kwargs.setdefault('trigger', 'manual')
    kwargs.setdefault('now', ACTIVE_DAY)
    return riot_sync.sync(**kwargs)


def summary(result, set_id):
    return next(s for s in result['sets'] if s['set_id'] == set_id)


def cards_snapshot():
    return sorted((c.rbcar_rbset_id, c.rbcar_id, c.rbcar_name, c.rbcar_type, c.rbcar_domain,
                   c.rbcar_might, c.rbcar_rarity) for c in RbCard.query.all())


REFERENCE_KEYS = ('held_by_reference', 'reference_proposed', 'reference_checked',
                  'reference_skipped', 'reference_error')


class TestWarnings:
    def test_a_radiance_like_set_gets_its_warnings(self, app, network, monkeypatch):
        make_set('RDN', ACTIVE_RELEASE)
        use_gallery(monkeypatch, RADIANCE)
        result = run(set_codes=['RDN'])
        rdn = summary(result, 'RDN')
        assert rdn['inserted'] == 7
        assert rdn['warnings'] == [
            {'card': 'RDN-4', 'rule': 'unit_without_might',
             'message': 'A Unit without might.'},
            {'card': 'RDN-4', 'rule': 'domain_out_of_block',
             'message': 'Domain Chaos inside a block of Fury cards (RDN-3 and RDN-5).'},
            {'card': 'RDN-5', 'rule': 'spell_with_might', 'message': 'A Spell with might 3.'},
            {'card': 'RDN-7', 'rule': 'empty_type', 'message': 'The type is empty.'},
            {'card': 'RDN-7', 'rule': 'empty_domain', 'message': 'The domain is empty.'},
        ]
        assert rdn['warnings_total'] == 5
        assert rdn['warnings_error'] == 0
        assert result['warnings_total'] == 5
        assert result['warnings_error'] == 0

    def test_result_keys_are_additive(self, app, network, monkeypatch):
        make_set('RDN', ACTIVE_RELEASE)
        use_gallery(monkeypatch, RADIANCE[:2])
        result = run(set_codes=['RDN'])
        # the `reference*` keys (F13-i G4) are additive too: tests/test_riot_sync_reference.py
        assert set(result) == {'trigger', 'today', 'gallery', 'placeholder_sets', 'sets',
                               'locked', 'warnings_total', 'warnings_error', 'reference',
                               *REFERENCE_KEYS}
        assert set(summary(result, 'RDN')) == {
            'set_id', 'window', 'inserted', 'applied', 'proposed', 'unchanged', 'locked',
            'missing_from_gallery', 'images', 'error', 'warnings', 'warnings_total',
            'warnings_error', *REFERENCE_KEYS}
        assert summary(result, 'RDN')['warnings'] == []
        assert result['warnings_total'] == 0

    def test_at_most_twenty_warnings_per_set_but_every_one_counted(self, app, network,
                                                                   monkeypatch):
        make_set('RDN', ACTIVE_RELEASE)
        use_gallery(monkeypatch, [g('RDN', f't{n:02d}', f'Token {n}', type='', domain='',
                                    might=None) for n in range(1, 14)])
        result = run(set_codes=['RDN'])
        rdn = summary(result, 'RDN')
        assert rdn['warnings_total'] == 26
        assert len(rdn['warnings']) == 20
        assert rdn['warnings'][0] == {'card': 'RDN-t01', 'rule': 'empty_type',
                                      'message': 'The type is empty.'}
        assert result['warnings_total'] == 26

    def test_the_checks_see_the_applied_values(self, app, network, monkeypatch):
        """Active window: the stored empty type is replaced first, so no warning."""
        make_set('RDN', ACTIVE_RELEASE)
        db.session.add(RbCard(rbcar_rbset_id='RDN', rbcar_id='1', rbcar_name='Brawl',
                              rbcar_type='', rbcar_domain='Fury', rbcar_energy=1,
                              rbcar_rarity='Common', rbcar_artist='An Artist',
                              rbcar_ability='', rbcar_tags=''))
        db.session.commit()
        use_gallery(monkeypatch, [g('RDN', '1', 'Brawl', type='Spell', might=None)])
        rdn = summary(run(set_codes=['RDN']), 'RDN')
        assert rdn['applied'] == 1
        assert rdn['warnings'] == [] and rdn['warnings_total'] == 0

    def test_a_proposed_value_keeps_the_stored_warning(self, app, network, monkeypatch):
        """Monthly window: the gallery value waits for review; the stored card is checked."""
        make_set('RDN', MONTHLY_RELEASE)
        db.session.add(RbCard(rbcar_rbset_id='RDN', rbcar_id='1', rbcar_name='Brawl',
                              rbcar_type='', rbcar_domain='Fury', rbcar_energy=1,
                              rbcar_rarity='Common', rbcar_artist='An Artist',
                              rbcar_ability='', rbcar_tags=''))
        db.session.commit()
        use_gallery(monkeypatch, [g('RDN', '1', 'Brawl', type='Spell', might=None)])
        rdn = summary(run(set_codes=['RDN']), 'RDN')
        assert rdn['proposed'] == 1
        assert [w['rule'] for w in rdn['warnings']] == ['empty_type']

    def test_siblings_in_other_sets_are_compared_but_reported_only_here(
            self, app, network, monkeypatch):
        make_set('RDN', ACTIVE_RELEASE)
        make_set('OGN', MONTHLY_RELEASE)
        for card_id, domain in (('10', 'Calm'), ('11', 'Calm')):
            db.session.add(RbCard(rbcar_rbset_id='OGN', rbcar_id=card_id,
                                  rbcar_name='Pouty Poro', rbcar_type='Unit',
                                  rbcar_domain=domain, rbcar_might=2, rbcar_rarity='Common'))
        db.session.add(RbCard(rbcar_rbset_id='OGN', rbcar_id='12', rbcar_name='Other',
                              rbcar_type='', rbcar_domain=''))
        db.session.commit()
        use_gallery(monkeypatch, [g('RDN', '1', 'Pouty Poro', domain='Fury')])
        rdn = summary(run(set_codes=['RDN']), 'RDN')
        assert rdn['warnings'] == [{
            'card': 'RDN-1', 'rule': 'sibling_mismatch',
            'message': 'Domain Fury differs from Calm on other printings of this name '
                       '(OGN-10, OGN-11).'}]

    def test_the_checks_never_change_data(self, app, network, monkeypatch):
        make_set('RDN', ACTIVE_RELEASE)
        use_gallery(monkeypatch, RADIANCE)
        run(set_codes=['RDN'])
        before = cards_snapshot()
        result = run(set_codes=['RDN'])
        db.session.expire_all()
        assert cards_snapshot() == before
        assert summary(result, 'RDN')['unchanged'] == 7
        assert summary(result, 'RDN')['warnings_total'] == 5

    def test_a_failed_set_has_empty_warnings(self, app, network, monkeypatch):
        make_set('RDN', ACTIVE_RELEASE)
        broken = [dict(RADIANCE[0], rbcar_name=None)]
        use_gallery(monkeypatch, broken)
        rdn = summary(run(set_codes=['RDN']), 'RDN')
        assert rdn['error'] is not None
        assert (rdn['warnings'], rdn['warnings_total'], rdn['warnings_error']) == ([], 0, 0)


class TestNeverBlocks:
    def test_a_broken_rule_is_counted_not_raised(self, app, network, monkeypatch, caplog):
        def broken(cards):
            raise RuntimeError('bug in a rule')
        monkeypatch.setattr(card_sanity, 'RULES',
                            (('empty_type', card_sanity.rule_empty_type),
                             ('spell_with_might', broken)))
        make_set('RDN', ACTIVE_RELEASE)
        use_gallery(monkeypatch, RADIANCE)
        result = run(set_codes=['RDN'])
        rdn = summary(result, 'RDN')
        assert rdn['error'] is None and rdn['inserted'] == 7
        assert [w['rule'] for w in rdn['warnings']] == ['empty_type']
        assert rdn['warnings_error'] == 1
        assert result['warnings_error'] == 1
        assert RbCard.query.filter_by(rbcar_rbset_id='RDN').count() == 7
        assert 'Card check spell_with_might failed' in caplog.text

    def test_a_failure_reading_the_cards_is_counted_not_raised(self, app, network,
                                                               monkeypatch, caplog):
        def boom(set_id):
            raise RuntimeError('cannot read')
        monkeypatch.setattr(riot_sync, '_cards_to_check', boom)
        make_set('RDN', ACTIVE_RELEASE)
        use_gallery(monkeypatch, RADIANCE)
        result = run(set_codes=['RDN'])
        rdn = summary(result, 'RDN')
        assert rdn['error'] is None
        assert (rdn['warnings'], rdn['warnings_total'], rdn['warnings_error']) == ([], 0, 1)
        assert RbCard.query.filter_by(rbcar_rbset_id='RDN').count() == 7
        assert RbSet.query.get('RDN') is not None
        assert 'Card checks failed for set RDN' in caplog.text
