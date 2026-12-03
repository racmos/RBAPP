"""F13-i G2 S1: the pure sanity rules of `app/services/card_sanity.py`.

The cases come from the card audit of 2026-12-02 ("Internal sanity checks"): the
Radiance type/domain errors, the Vendetta rarity errors and the three false positives
of the plain rarity rule (VEN-054, VEN-101, OGS-008), which must NOT be reported.
No database, no network: every card here is a dict or a plain object.
"""
from types import SimpleNamespace

import pytest

from app.services import card_sanity as cs
from app.services.card_sanity import Finding


def card(set_id, card_id, name='Card', type='Unit', domain='Fury', might=None,
         rarity='Common', tags=None, energy=1, power=None):
    """A card in the short-name dict shape; `might` defaults to 2 for a Unit."""
    if might is None and type and 'Unit' in type.split():
        might = 2
    return {'set_id': set_id, 'card_id': card_id, 'name': name, 'type': type,
            'domain': domain, 'energy': energy, 'power': power, 'might': might,
            'rarity': rarity, 'tags': tags}


def labels(findings, rule=None):
    return [f'{f.set_id}-{f.card_id}' for f in findings if rule is None or f.rule == rule]


class TestInputShapes:
    def test_dict_with_column_names(self):
        row = {'rbcar_rbset_id': 'RAD', 'rbcar_id': '6', 'rbcar_name': 'Scorched Earth',
               'rbcar_type': '', 'rbcar_domain': 'Fury', 'rbcar_energy': 1,
               'rbcar_power': None, 'rbcar_might': None, 'rbcar_rarity': 'Common',
               'rbcar_tags': None}
        assert cs.check_cards([row]) == [
            Finding('RAD', '6', 'empty_type', 'The type is empty.')]

    def test_object_with_column_attributes(self):
        row = SimpleNamespace(rbcar_rbset_id='RAD', rbcar_id='6', rbcar_name='Scorched Earth',
                              rbcar_type=None, rbcar_domain='Fury', rbcar_energy=1,
                              rbcar_power=None, rbcar_might=None, rbcar_rarity='Common',
                              rbcar_tags=None)
        assert labels(cs.check_cards([row])) == ['RAD-6']

    def test_rows_in_check_column_order(self):
        """`views_from_rows`: the database fast path (`riot_sync.CHECK_COLUMNS` order)."""
        rows = [('RAD', '6', 'Scorched Earth', '', 'Fury', 1, None, None, 'Common', None,
                 'extra column ignored')]
        views = cs.views_from_rows(rows)
        assert views[0].name == 'Scorched Earth' and views[0].tags is None
        assert cs.check_cards(views) == [
            Finding('RAD', '6', 'empty_type', 'The type is empty.')]

    def test_finding_is_a_tuple(self):
        finding = cs.rule_empty_type([card('RAD', '6', type=None)])[0]
        set_id, card_id, rule, message = finding
        assert (set_id, card_id, rule, message) == ('RAD', '6', 'empty_type',
                                                     'The type is empty.')


class TestEmptyType:
    def test_empty_and_blank_types_are_reported(self):
        cards = [card('RAD', '6', type=''), card('RAD', '9', type='  '),
                 card('RAD', '22', type=None), card('RAD', '23', type='Gear')]
        assert labels(cs.rule_empty_type(cards)) == ['RAD-6', 'RAD-9', 'RAD-22']

    def test_copies_and_tokens_are_reported(self):
        cards = [card('RADX', '41', type=''), card('PLAT', 'sfd189', type=''),
                 card('SFD', 't01', type=''), card('UNLX', 'r02b', type='', domain='')]
        assert labels(cs.rule_empty_type(cards)) == ['RADX-41', 'PLAT-sfd189', 'SFD-t01',
                                                    'UNLX-r02b']

    def test_a_bare_token_type_is_a_type(self):
        assert cs.rule_empty_type([card('RAD', 't04', type='Token', domain='Colorless')]) == []


class TestEmptyDomain:
    def test_empty_domain_is_reported(self):
        cards = [card('RAD', '6', domain=''), card('RAD', '7', domain=None),
                 card('RAD', '8', domain='Fury')]
        assert labels(cs.rule_empty_domain(cards)) == ['RAD-6', 'RAD-7']
        assert cs.rule_empty_domain(cards)[0].message == 'The domain is empty.'

    def test_a_battlefield_without_domain_is_not_reported(self):
        cards = [card('OGN', '275', type='Battlefield', domain=''),
                 card('OGN', '276', type='Token Battlefield', domain=None)]
        assert cs.rule_empty_domain(cards) == []

    def test_tokens_copies_and_untyped_cards_are_reported(self):
        cards = [card('VEN', 't06', type='', domain=''),
                 card('VENX', 'r05b', type='', domain=''),
                 card('PLAT', 'ogn12', type='Unit', domain='')]
        assert labels(cs.rule_empty_domain(cards)) == ['VEN-t06', 'VENX-r05b', 'PLAT-ogn12']


class TestUnitWithoutMight:
    def test_units_without_might_are_reported(self):
        cards = [{**card('RAD', '12', type='Unit'), 'might': None},
                 {**card('RAD', '13', type='Champion Unit'), 'might': None},
                 {**card('VEN', '58', type='Unit Gear'), 'might': None}]
        found = cs.rule_unit_without_might(cards)
        assert labels(found) == ['RAD-12', 'RAD-13', 'VEN-58']
        assert found[0].message == 'A Unit without might.'

    def test_might_zero_and_other_types_are_fine(self):
        cards = [{**card('UNL', 't06', type='Token Unit'), 'might': 0},
                 card('RAD', '20', type='Gear', might=None),
                 card('RAD', '21', type='Spell', might=None),
                 card('RAD', '22', type='Unit', might=3)]
        assert cs.rule_unit_without_might(cards) == []

    def test_a_gear_unit_two_type_card_is_a_unit(self):
        """`Gear Unit` written in either order: the primary type is Unit (2026-12-02)."""
        cards = [{**card('VEN', '58', type='Gear Unit'), 'might': None}]
        assert labels(cs.rule_unit_without_might(cards)) == ['VEN-58']

    def test_copies_are_skipped(self):
        cards = [{**card('RADX', '87', type='Unit'), 'might': None},
                 {**card('PLAT', 'rad87', type='Unit'), 'might': None}]
        assert cs.rule_unit_without_might(cards) == []


class TestSpellWithMight:
    def test_spells_with_might_are_reported(self):
        cards = [card('RAD', '16', type='Spell', might=3),
                 card('OGS', '20', type='Signature Spell', might=1)]
        found = cs.rule_spell_with_might(cards)
        assert labels(found) == ['RAD-16', 'OGS-20']
        assert found[0].message == 'A Spell with might 3.'

    def test_zero_or_no_might_is_fine(self):
        cards = [card('RAD', '1', type='Spell', might=None),
                 card('RAD', '2', type='Spell', might=0),
                 card('RAD', '3', type='Gear', might=2)]
        assert cs.rule_spell_with_might(cards) == []

    def test_a_unit_spell_two_type_card_is_a_unit(self):
        assert cs.rule_spell_with_might([card('RAD', '4', type='Spell Unit', might=2)]) == []

    def test_copies_are_skipped(self):
        assert cs.rule_spell_with_might([card('RADX', '130', type='Spell', might=3)]) == []


def block(set_id, start, domains, **extra):
    """Numbered Units, one per domain in `domains`, from number `start`."""
    return [card(set_id, str(start + i), name=f'Card {start + i:03d}', domain=domain, **extra)
            for i, domain in enumerate(domains)]


class TestDomainOutOfBlock:
    def test_a_card_between_two_cards_of_another_domain(self):
        cards = block('RAD', 10, ['Fury', 'Fury', 'Chaos', 'Fury', 'Fury'])
        found = cs.rule_domain_out_of_block(cards)
        assert found == [Finding('RAD', '12', 'domain_out_of_block',
                                 'Domain Chaos inside a block of Fury cards '
                                 '(RAD-11 and RAD-13).')]

    def test_the_edge_of_a_block_is_not_reported(self):
        cards = block('RAD', 1, ['Fury', 'Fury', 'Calm', 'Calm'])
        assert cs.rule_domain_out_of_block(cards) == []

    def test_a_card_next_to_an_empty_domain_card(self):
        """RAD-124: its neighbour RAD-123 has no domain, so RAD-122 and RAD-125 decide."""
        cards = [card('RAD', '122', domain='Order'), card('RAD', '123', domain='', type=''),
                 card('RAD', '124', domain='Body', type='Gear'),
                 card('RAD', '125', domain='Order')]
        assert labels(cs.rule_domain_out_of_block(cards)) == ['RAD-124']

    def test_legends_showcase_alt_arts_and_colorless_are_not_in_blocks(self):
        cards = [card('UNL', '220', domain='Fury', rarity='Showcase'),
                 card('UNL', '221', domain='Calm', rarity='Showcase'),
                 card('UNL', '222', domain='Fury', rarity='Showcase'),
                 card('OGN', '1', domain='Fury'),
                 card('OGN', '2', type='Legend', domain='Calm Mind'),
                 card('OGN', '2a', domain='Calm'),
                 card('OGN', '3', type='Battlefield', domain='Colorless'),
                 card('OGN', '4', domain='Fury')]
        assert cs.rule_domain_out_of_block(cards) == []

    def test_numbers_sort_as_numbers(self):
        cards = [card('RAD', '9', domain='Fury'), card('RAD', '11', domain='Fury'),
                 card('RAD', '10', domain='Calm')]
        assert labels(cs.rule_domain_out_of_block(cards)) == ['RAD-10']

    def test_copies_are_skipped(self):
        assert cs.rule_domain_out_of_block(block('RADX', 1, ['Fury', 'Chaos', 'Fury'])) == []


def rarity_block(set_id, start, items, domain='Mind'):
    """`items` = [(name, rarity)] numbered from `start` in one domain."""
    return [card(set_id, str(start + i), name=name, rarity=rarity, domain=domain)
            for i, (name, rarity) in enumerate(items)]


VEN_MIND = [  # VEN-047..060 as stored on 2026-12-02 (053 and 058 are wrong)
    ('Apprentice Mage', 'Common'), ('Cloud Drake', 'Common'), ('Dredge Up', 'Common'),
    ('Grumpy Rockbear', 'Common'), ('Iterative Design', 'Common'), ('Mesmerize', 'Common'),
    ('Otterpus', 'Uncommon'), ('Questionable Tome', 'Common'),
    ('Applied Researchers', 'Uncommon'), ('Clairvoyance', 'Uncommon'),
    ('Covert Informant', 'Uncommon'), ('Patched Porobot', 'Common'),
    ('Shock Blast', 'Uncommon'), ('Sky Cruiser', 'Uncommon'), ('Decree of Insight', 'Rare')]
VEN_CHAOS = [  # VEN-093..107 (094 and 102 are wrong)
    ('Kinkou Lifeblade', 'Common'), ('Mask Mother', 'Uncommon'),
    ('Shadow Order Disciple', 'Common'), ('Shadowblade Lurker', 'Common'),
    ('Spiderling', 'Common'), ('Stargazer', 'Common'), ('Tornado Warrior', 'Common'),
    ('Up from the Deep', 'Common'), ('Gust Monk', 'Uncommon'),
    ('Ravenbloom Prefect', 'Common'), ('Shadows of the Past', 'Uncommon'),
    ('Tail-Cloaked Matriarch', 'Uncommon'), ('Twilight Step', 'Uncommon'),
    ('Wind and Ghosts', 'Uncommon'), ('Decree of Discord', 'Rare')]
OGS_BODY_AND_MORE = [  # OGS-001..016: a starter set, no rarity order
    ('Annie, Fiery', 'Epic', 'Fury'), ('Firestorm', 'Uncommon', 'Fury'),
    ('Incinerate', 'Common', 'Fury'), ('Master Yi, Meditative', 'Rare', 'Calm'),
    ('Zephyr Sage', 'Uncommon', 'Calm'), ('Lux, Illuminated', 'Rare', 'Mind'),
    ('Garen, Rugged', 'Rare', 'Body'), ("Gentlemen's Duel", 'Common', 'Body'),
    ('Master Yi, Honed', 'Epic', 'Body'), ('Annie, Stubborn', 'Rare', 'Chaos'),
    ('Flash', 'Common', 'Chaos'), ('Blast of Power', 'Common', 'Order'),
    ('Garen, Commander', 'Epic', 'Order'), ('Lux, Crownguard', 'Epic', 'Order'),
    ('Recruit the Vanguard', 'Uncommon', 'Order'), ('Vanguard Attendant', 'Common', 'Order')]


class TestRarityOutOfOrder:
    def test_a_single_wrong_rarity(self):
        cards = rarity_block('VEN', 116, [('A', 'Common'), ('B', 'Common'),
                                          ('C', 'Uncommon'), ('D', 'Uncommon'),
                                          ('E', 'Common'), ('F', 'Uncommon')])
        assert cs.rule_rarity_out_of_order(cards) == [Finding(
            'VEN', '120', 'rarity_out_of_order',
            'Common between Uncommon VEN-119 and Uncommon VEN-121 in the Mind block.')]

    def test_in_order_block_is_fine(self):
        cards = rarity_block('VEN', 1, [('A', 'Common'), ('B', 'Uncommon'), ('C', 'Rare'),
                                        ('D', 'Epic')])
        assert cs.rule_rarity_out_of_order(cards) == []

    def test_the_vendetta_mind_block_reports_053_and_058_not_054(self):
        """False positive VEN-054: Otterpus (053) is the wrong one, and its name continues
        the commons after Mesmerize; Questionable Tome would break the uncommons."""
        found = cs.rule_rarity_out_of_order(rarity_block('VEN', 47, VEN_MIND))
        assert labels(found) == ['VEN-53', 'VEN-58']

    def test_the_vendetta_chaos_block_reports_094_and_102_not_101(self):
        """False positive VEN-101: Ravenbloom Prefect (102) is the wrong one; Gust Monk
        does not continue the commons after Up from the Deep."""
        found = cs.rule_rarity_out_of_order(rarity_block('VEN', 93, VEN_CHAOS, domain='Chaos'))
        assert labels(found) == ['VEN-94', 'VEN-102']

    def test_a_starter_set_without_rarity_order_is_skipped(self):
        """False positive OGS-008: OGS goes down in rarity more often than up."""
        cards = [card('OGS', str(i + 1), name=name, rarity=rarity, domain=domain)
                 for i, (name, rarity, domain) in enumerate(OGS_BODY_AND_MORE)]
        assert cs.rule_rarity_out_of_order(cards) == []

    def test_a_swapped_pair_the_names_cannot_decide_reports_both(self):
        cards = rarity_block('VEN', 1, [('A', 'Common'), ('B', 'Common'), ('D', 'Uncommon'),
                                        ('C', 'Common'), ('E', 'Uncommon'),
                                        ('F', 'Uncommon'), ('G', 'Rare')])
        assert labels(cs.rule_rarity_out_of_order(cards)) == ['VEN-3', 'VEN-4']

    def test_the_edge_of_a_block_is_not_reported(self):
        """VEN-116 (an Uncommon first in its Order block) is missed: known limit."""
        cards = (rarity_block('VEN', 113, [('A', 'Epic'), ('B', 'Epic'), ('C', 'Epic')],
                              domain='Chaos')
                 + rarity_block('VEN', 116, [('Dragon Form', 'Uncommon'), ('E', 'Common'),
                                             ('F', 'Common'), ('G', 'Uncommon'),
                                             ('H', 'Rare'), ('I', 'Epic')],
                                domain='Order'))
        assert cs.rule_rarity_out_of_order(cards) == []

    def test_showcase_and_copies_are_skipped(self):
        cards = rarity_block('VEN', 1, [('A', 'Common'), ('B', 'Showcase'), ('C', 'Common'),
                                        ('D', 'Uncommon')])
        copies = rarity_block('VENX', 1, [('A', 'Common'), ('B', 'Uncommon'),
                                          ('C', 'Common'), ('D', 'Uncommon')])
        assert cs.rule_rarity_out_of_order(cards + copies) == []


class TestChampionOutsideLegendDomains:
    def legend(self, set_id='KDA', card_id='1', domain='Calm Mind', tags='Ahri'):
        return card(set_id, card_id, name='Nine-Tailed Fox', type='Legend', domain=domain,
                    tags=tags, rarity='Rare')

    def test_a_champion_outside_the_legend_domains(self):
        cards = [self.legend(),
                 card('KDA', '10', name='Ahri, Alluring', type='Champion Unit',
                      domain='Fury', tags='Ahri')]
        assert cs.rule_champion_outside_legend_domains(cards) == [Finding(
            'KDA', '10', 'champion_outside_legend_domains',
            'Domain Fury is not among the domains of the legend KDA-1 (Calm Mind).')]

    def test_a_champion_inside_the_legend_domains_is_fine(self):
        cards = [self.legend(),
                 card('KDA', '10', name='Ahri, Alluring', type='Champion Unit',
                      domain='Mind', tags='Ahri, Ionia')]
        assert cs.rule_champion_outside_legend_domains(cards) == []

    def test_a_tribe_tag_names_no_champion(self):
        """RAD-132 Heimerdinger (tags Yordle, ...) and the legend of Ziggs (tags Yordle)."""
        cards = [self.legend(set_id='RAD', card_id='141', domain='Fury Chaos',
                             tags='Yordle, Ziggs'),
                 card('RAD', '132', name='Heimerdinger, Academy Instructor',
                      type='Champion Unit', domain='Order', tags='Yordle, Heimerdinger')]
        assert cs.rule_champion_outside_legend_domains(cards) == []

    def test_no_legend_in_the_set_is_fine(self):
        cards = [self.legend(set_id='OGN'),
                 card('KDA', '10', name='Ahri, Alluring', type='Champion Unit',
                      domain='Fury')]
        assert cs.rule_champion_outside_legend_domains(cards) == []

    def test_any_matching_legend_is_enough(self):
        cards = [self.legend(card_id='1', domain='Calm Mind'),
                 self.legend(card_id='1a', domain='Fury Mind'),
                 card('KDA', '10', name='Ahri, Alluring', type='Champion Unit',
                      domain='Fury')]
        assert cs.rule_champion_outside_legend_domains(cards) == []

    def test_plain_units_and_copies_are_skipped(self):
        cards = [self.legend(), self.legend(set_id='KDAX'),
                 card('KDA', '11', name='Ahri, Fan', type='Unit', domain='Fury'),
                 card('KDAX', '10', name='Ahri, Alluring', type='Champion Unit',
                      domain='Fury')]
        assert cs.rule_champion_outside_legend_domains(cards) == []


class TestSiblingMismatch:
    def test_the_odd_printing_out(self):
        cards = [card('OGN', '12', name='Pouty Poro', domain='Fury'),
                 card('OGN', '12a', name='Pouty Poro', domain='Fury'),
                 card('SFD', '40', name='Pouty Poro', domain='Calm')]
        assert cs.rule_sibling_mismatch(cards) == [Finding(
            'SFD', '40', 'sibling_mismatch',
            'Domain Calm differs from Fury on other printings of this name '
            '(OGN-12, OGN-12a).')]

    def test_without_a_majority_every_printing_is_reported(self):
        cards = [card('OGN', '12', name='Pouty Poro', domain='Fury'),
                 card('SFD', '40', name='Pouty Poro', domain='Calm')]
        assert labels(cs.rule_sibling_mismatch(cards)) == ['OGN-12', 'SFD-40']

    def test_domain_order_and_name_case_do_not_matter(self):
        cards = [card('OGN', '1', name='Nine-Tailed Fox', type='Legend', domain='Calm Mind'),
                 card('KDA', '1', name='nine-tailed  fox', type='Legend', domain='Mind Calm')]
        assert cs.rule_sibling_mismatch(cards) == []

    def test_another_type_family_is_another_card(self):
        cards = [card('OGN', '12', name='Recruit', type='Unit', domain='Fury'),
                 card('OGN', '13', name='Recruit', type='Spell', domain='Calm')]
        assert cs.rule_sibling_mismatch(cards) == []

    def test_copies_signed_special_and_empty_printings_are_skipped(self):
        cards = [card('UNL', 'r02', name='Calm Rune', type='Basic Rune', domain='Calm'),
                 card('UNL', 'r02a', name='Calm Rune', type='Basic Rune', domain='Calm'),
                 card('UNLX', 'r02b', name='Calm Rune', type='Basic Rune', domain='Fury'),
                 card('PLAT', 'unl2', name='Calm Rune', type='Basic Rune', domain='Fury'),
                 card('UNL', '2s', name='Calm Rune', type='Basic Rune', domain='Fury'),
                 card('UNL', 'sp2', name='Calm Rune', type='Basic Rune', domain='Fury'),
                 card('UNL', 'r09', name='Calm Rune', type='', domain='')]
        assert cs.rule_sibling_mismatch(cards) == []


class TestCheckCards:
    def test_findings_are_sorted_by_set_number_and_rule(self):
        cards = [card('RAD', '10', type='', domain=''), card('RAD', '9', type=''),
                 card('OGN', '2', type='Spell', might=4)]
        assert [(f.set_id, f.card_id, f.rule) for f in cs.check_cards(cards)] == [
            ('OGN', '2', 'spell_with_might'),
            ('RAD', '9', 'empty_type'),
            ('RAD', '10', 'empty_type'),
            ('RAD', '10', 'empty_domain')]

    def test_rule_names(self):
        assert cs.RULE_NAMES == ('empty_type', 'empty_domain', 'unit_without_might',
                                 'spell_with_might', 'domain_out_of_block',
                                 'rarity_out_of_order', 'champion_outside_legend_domains',
                                 'sibling_mismatch')

    def test_by_rule_lists_every_rule(self):
        counts = cs.by_rule(cs.check_cards([card('RAD', '1', type='')]))
        assert counts == {name: (1 if name == 'empty_type' else 0) for name in cs.RULE_NAMES}

    def test_no_cards_no_findings(self):
        assert cs.check_cards([]) == []

    def test_check_cards_never_changes_its_input(self):
        rows = [card('RAD', '1', type='', domain='')]
        before = [dict(row) for row in rows]
        cs.check_cards(rows)
        assert rows == before


class TestRunChecks:
    def test_a_failing_rule_is_counted_and_logged_not_raised(self, monkeypatch, caplog):
        def broken(cards):
            raise RuntimeError('bug')
        monkeypatch.setattr(cs, 'RULES', (('empty_type', cs.rule_empty_type),
                                          ('spell_with_might', broken)))
        findings, failed = cs.run_checks([card('RAD', '1', type='')])
        assert labels(findings) == ['RAD-1']
        assert failed == 1
        assert 'Card check spell_with_might failed' in caplog.text

    def test_without_failures_it_is_check_cards(self):
        cards = RADIANCE
        assert cs.run_checks(cards) == (cs.check_cards(cards), 0)

    def test_unreadable_cards_count_every_rule(self):
        findings, failed = cs.run_checks(None)
        assert (findings, failed) == ([], len(cs.RULES))


# A Radiance-like set (audit 2026-12-02): blocks Fury 1-6, Calm 7-10, with Riot's errors.
RADIANCE = [
    card('RDN', '1', name='Amateur Demolitionist', domain='Fury', rarity='Common'),
    card('RDN', '2', name='Bilgewater Tracker', domain='Fury', rarity='Common'),
    card('RDN', '3', name='Brawl', type='Spell', domain='Fury', rarity='Common'),
    # A Gear typed Unit (no might) in the wrong domain (RAD-012 Runeblade Anvil).
    {**card('RDN', '4', name='Runeblade Anvil', type='Unit', domain='Chaos',
            rarity='Uncommon'), 'might': None},
    # A Unit typed Spell with its might (RAD-016 Coalesced Energy).
    card('RDN', '5', name='Coalesced Energy', type='Spell', domain='Fury', might=3,
         rarity='Uncommon'),
    card('RDN', '6', name='Detonation Amplifier', type='Gear', domain='Fury',
         rarity='Uncommon'),
    # Empty type and domain (RAD-022 Whirling Twirligig).
    card('RDN', '7', name='Whirling Twirligig', type='', domain='', rarity='Common'),
    card('RDN', '8', name='Blossoming Dreamroot', domain='Calm', rarity='Common'),
    card('RDN', '9', name='Consult the Heavens', type='Spell', domain='Calm',
         rarity='Common'),
    card('RDN', '10', name='Entrenched Boar', domain='Calm', rarity='Uncommon'),
    # Tokens with nothing typed are reported; the promo copy only for its empty values.
    card('RDN', 't02', name='Bomb', type='', domain='', rarity=None),
    card('RDNX', '4', name='Runeblade Anvil', type='Unit', domain='Chaos', might=None),
    card('RDNX', '7', name='Whirling Twirligig', type='', domain=''),
]


def test_golden_radiance_like_set():
    assert [tuple(f) for f in cs.check_cards(RADIANCE)] == [
        ('RDN', '4', 'unit_without_might', 'A Unit without might.'),
        ('RDN', '4', 'domain_out_of_block',
         'Domain Chaos inside a block of Fury cards (RDN-3 and RDN-5).'),
        ('RDN', '5', 'spell_with_might', 'A Spell with might 3.'),
        ('RDN', '7', 'empty_type', 'The type is empty.'),
        ('RDN', '7', 'empty_domain', 'The domain is empty.'),
        ('RDN', 't02', 'empty_type', 'The type is empty.'),
        ('RDN', 't02', 'empty_domain', 'The domain is empty.'),
        ('RDNX', '7', 'empty_type', 'The type is empty.'),
        ('RDNX', '7', 'empty_domain', 'The domain is empty.'),
    ]


@pytest.mark.parametrize('set_id,copy', [('OGNX', True), ('PLAT', True), ('OGN', False),
                                         ('X', False), ('T1', False)])
def test_is_copy(set_id, copy):
    assert cs.is_copy(set_id) is copy
