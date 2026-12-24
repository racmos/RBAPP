"""Deck to collection (owner request 2026-12-24, odd/tasks/deck-to-collection.md S1-S5):
`app/services/deck_to_collection.py`.

`preview` lists the deck's current version per zone (legend, champion, main, battlefields,
runes, sideboard; never the workbench) with every printing of each card name and whether it
can be foil. `add_to_collection` adds the chosen copies to the user's collection, NM / English
when no condition or language is given, into one unlocked location of the user, all or nothing
in one commit; only card names of the deck, at most the deck's copies of each name.

Catalog: tests/deck_api_helpers.py (Shurima Guard has two printings, OGN/U1 and SFD/U1, both
Common; the legend and champion are Rare; the runes are Common runes).
"""
from datetime import datetime

import pytest

from app import db
from app.models import RbCollection, RbCollectionLocation, RbLocation, User
from app.services import deck_to_collection, locations
from app.services.collection_write import FoilNotAllowed
from app.services.decks import DeckNotFound
from tests.deck_api_helpers import AZIR, content, line, make_deck, seed_catalog

ZONES = ['legend', 'champion', 'main', 'battlefields', 'runes', 'sideboard']


@pytest.fixture
def user(app, make_user):
    make_user('otheruser')
    seed_catalog()
    return make_user('testuser')


@pytest.fixture
def other(user):
    return User.query.filter_by(username='otheruser').one()


@pytest.fixture
def box(user):
    return locations.create_location(user, 'BOX')


def copy(set_id, card_id, qty=1, foil=False):
    return {'set': set_id, 'id': card_id, 'foil': foil, 'qty': qty}


def lines_of(username='testuser'):
    db.session.expire_all()
    return sorted((r.rbcol_rbset_id, r.rbcol_rbcar_id, r.rbcol_foil, r.rbcol_quantity,
                   r.rbcol_condition, r.rbcol_language)
                  for r in RbCollection.query.filter_by(rbcol_user=username))


def held_in(location_id):
    db.session.expire_all()
    rows = db.session.query(RbCollection.rbcol_rbset_id, RbCollection.rbcol_rbcar_id,
                            RbCollection.rbcol_foil, RbCollectionLocation.rbcll_qty).join(
        RbCollectionLocation, RbCollectionLocation.rbcll_line_id == RbCollection.rbcol_id).filter(
        RbCollectionLocation.rbcll_location_id == location_id).all()
    return sorted(rows)


# --- preview -----------------------------------------------------------------------------

class TestPreview:
    def test_zones_in_dialog_order_with_their_copies_and_no_workbench(self, user):
        result = deck_to_collection.preview(user, make_deck('Azir', AZIR))
        assert list(result) == ['zones', 'defaults']
        assert [zone['zone'] for zone in result['zones']] == ZONES
        copies = {zone['zone']: zone['copies'] for zone in result['zones']}
        assert copies == {'legend': 1, 'champion': 1, 'main': 6, 'battlefields': 2,
                          'runes': 12, 'sideboard': 2}
        keys = [line['card']['key'] for zone in result['zones'] for line in zone['lines']]
        assert keys == ['OGN-L1', 'OGN-C1', 'OGN-U1', 'SFD-U1', 'OGN-S1', 'OGN-B1', 'OGN-B2',
                        'OGN-R1', 'OGN-R2', 'OGN-U2']
        assert 'OGN-F1' not in keys and 'OGN-T1' not in keys   # workbench only
        assert result['defaults'] == {'condition': 'NM', 'language': 'English'}

    def test_a_line_carries_its_quantity_and_every_printing_of_the_name(self, user):
        result = deck_to_collection.preview(user, make_deck('Azir', AZIR))
        main = result['zones'][2]
        guard = main['lines'][0]
        assert list(guard) == ['card', 'qty', 'printings']
        assert guard['qty'] == 2 and guard['card']['name'] == 'Shurima Guard'
        assert guard['printings'] == [
            {'set_id': 'OGN', 'card_id': 'U1', 'image_src': None, 'rarity': 'Common',
             'is_base': True, 'foilable': True},
            {'set_id': 'SFD', 'card_id': 'U1', 'image_src': None, 'rarity': 'Common',
             'is_base': False, 'foilable': True}]
        legend = result['zones'][0]['lines'][0]
        assert legend['qty'] == 1
        assert [p['foilable'] for p in legend['printings']] == [False]       # Rare
        rune = result['zones'][4]['lines'][0]
        assert rune['qty'] == 6 and rune['printings'][0]['foilable'] is False  # rune

    def test_an_empty_deck_has_every_zone_empty(self, user):
        result = deck_to_collection.preview(user, make_deck('Empty'))
        assert [(zone['zone'], zone['copies'], zone['lines']) for zone in result['zones']] == [
            (zone, 0, []) for zone in ZONES]

    def test_cards_missing_from_the_catalog_are_left_out(self, user):
        body = content(main=[line('OGN', 'U2', 2), line('OGN', 'GONE', 3)])
        main = deck_to_collection.preview(user, make_deck('Gone', body))['zones'][2]
        assert main['copies'] == 2 and [l['card']['key'] for l in main['lines']] == ['OGN-U2']

    def test_another_users_deck_is_not_found(self, user, other):
        deck_id = make_deck('Theirs', AZIR, user='otheruser')
        with pytest.raises(DeckNotFound):
            deck_to_collection.preview(user, deck_id)


# --- add ---------------------------------------------------------------------------------

class TestAdd:
    def test_adds_the_copies_with_nm_english_into_the_location(self, user, box):
        deck_id = make_deck('Azir', AZIR)
        result = deck_to_collection.add_to_collection(
            user, deck_id, [copy('OGN', 'L1'), copy('OGN', 'U1', 2), copy('OGN', 'R1', 6)],
            location_id=box.rbloc_id)
        assert result == {'added': {'copies': 9, 'lines': 3, 'merged': 0},
                          'location': {'id': box.rbloc_id, 'code': 'BOX'}}
        assert lines_of() == [('OGN', 'L1', 'N', 1, 'NM', 'English'),
                              ('OGN', 'R1', 'N', 6, 'NM', 'English'),
                              ('OGN', 'U1', 'N', 2, 'NM', 'English')]
        assert held_in(box.rbloc_id) == [('OGN', 'L1', 'N', 1), ('OGN', 'R1', 'N', 6),
                                         ('OGN', 'U1', 'N', 2)]

    def test_given_condition_and_language_are_used(self, user, box):
        deck_id = make_deck('Azir', AZIR)
        deck_to_collection.add_to_collection(user, deck_id, [copy('OGN', 'U2', 2)],
                                             location_id=box.rbloc_id, condition='EX',
                                             language='Spanish')
        assert lines_of() == [('OGN', 'U2', 'N', 2, 'EX', 'Spanish')]

    def test_identical_copies_are_grouped_and_other_printings_or_foil_are_apart(self, user, box):
        deck_id = make_deck('Guards', content(main=[line('OGN', 'U1', 4)]))
        result = deck_to_collection.add_to_collection(
            user, deck_id, [copy('OGN', 'U1'), copy('OGN', 'U1'), copy('SFD', 'U1', foil=True),
                            copy('SFD', 'U1')], location_id=box.rbloc_id)
        assert result['added'] == {'copies': 4, 'lines': 3, 'merged': 0}
        assert lines_of() == [('OGN', 'U1', 'N', 2, 'NM', 'English'),
                              ('SFD', 'U1', 'N', 1, 'NM', 'English'),
                              ('SFD', 'U1', 'S', 1, 'NM', 'English')]

    def test_copies_merge_into_an_identical_line_and_keep_its_locations(self, user, box):
        shelf = locations.create_location(user, 'SHELF')
        db.session.add(RbCollection(rbcol_rbset_id='OGN', rbcol_rbcar_id='U1', rbcol_foil='N',
                                    rbcol_user='testuser', rbcol_quantity=3,
                                    rbcol_condition='NM', rbcol_language='English',
                                    rbcol_selling='N', rbcol_sell_qty=0,
                                    rbcol_chadat=datetime(2026, 10, 1, 9, 0)))
        db.session.commit()
        existing = RbCollection.query.one().rbcol_id
        locations.assign_copies(user, existing, shelf.rbloc_id, 2)
        result = deck_to_collection.add_to_collection(
            user, make_deck('Azir', AZIR), [copy('OGN', 'U1', 2)], location_id=box.rbloc_id)
        assert result['added'] == {'copies': 2, 'lines': 1, 'merged': 1}
        assert lines_of() == [('OGN', 'U1', 'N', 5, 'NM', 'English')]
        assert held_in(shelf.rbloc_id) == [('OGN', 'U1', 'N', 2)]
        assert held_in(box.rbloc_id) == [('OGN', 'U1', 'N', 2)]

    def test_another_printing_of_a_deck_name_is_accepted(self, user, box):
        deck_id = make_deck('Guards', content(main=[line('OGN', 'U1', 3)]))
        deck_to_collection.add_to_collection(user, deck_id, [copy('SFD', 'U1', 3)],
                                             location_id=box.rbloc_id)
        assert lines_of() == [('SFD', 'U1', 'N', 3, 'NM', 'English')]

    def test_one_commit(self, user, box, monkeypatch):
        deck_id = make_deck('Azir', AZIR)
        commits = []
        real = db.session.commit
        monkeypatch.setattr(db.session, 'commit', lambda: (commits.append(1), real())[1])
        deck_to_collection.add_to_collection(
            user, deck_id, [copy('OGN', 'L1'), copy('OGN', 'U1', 2)], location_id=box.rbloc_id)
        assert commits == [1]


class TestAddRefused:
    def _refused(self, user, deck_id, copies, location_id, error):
        with pytest.raises(error) as exc:
            deck_to_collection.add_to_collection(user, deck_id, copies, location_id=location_id)
        assert lines_of() == [] and RbCollectionLocation.query.count() == 0
        return exc.value

    def test_another_users_deck_is_not_found(self, user, other, box):
        deck_id = make_deck('Theirs', AZIR, user='otheruser')
        self._refused(user, deck_id, [copy('OGN', 'U1')], box.rbloc_id, DeckNotFound)

    def test_a_card_of_another_name_is_refused(self, user, box):
        deck_id = make_deck('Azir', AZIR)
        exc = self._refused(user, deck_id, [copy('OGN', 'U1'), copy('OGN', 'F1')],
                            box.rbloc_id, deck_to_collection.InvalidCopies)
        # Fury Bolt is only on the workbench: not part of the deck.
        assert exc.details == [{'field': 'copies.1', 'message': 'OGN-F1 is not in the deck'}]

    def test_an_unknown_card_is_refused(self, user, box):
        exc = self._refused(user, make_deck('Azir', AZIR), [copy('OGN', 'NOPE')],
                            box.rbloc_id, deck_to_collection.InvalidCopies)
        assert exc.details == [{'field': 'copies.0', 'message': 'unknown card OGN-NOPE'}]

    def test_more_copies_of_a_name_than_the_deck_has_are_refused(self, user, box):
        # Shurima Guard: 2 OGN + 1 SFD in the main deck = 3 copies of the name.
        exc = self._refused(user, make_deck('Azir', AZIR),
                            [copy('OGN', 'U1', 2), copy('SFD', 'U1', 2)], box.rbloc_id,
                            deck_to_collection.InvalidCopies)
        assert exc.details == [{'field': 'copies',
                                'message': 'more copies of Shurima Guard than the deck has (3)'}]

    @pytest.mark.parametrize('card_id', ['L1', 'R1'])   # a rare legend, a common rune
    def test_foil_is_refused_where_the_printing_has_no_foil(self, user, box, card_id):
        self._refused(user, make_deck('Azir', AZIR), [copy('OGN', card_id, foil=True)],
                      box.rbloc_id, FoilNotAllowed)

    def test_a_locked_location_is_refused(self, user, box):
        locations.set_locked(user, box.rbloc_id, True)
        self._refused(user, make_deck('Azir', AZIR), [copy('OGN', 'U1')], box.rbloc_id,
                      locations.LocationLocked)

    def test_another_users_or_an_unknown_location_is_not_found(self, user, other):
        theirs = locations.create_location(other, 'BOX')
        deck_id = make_deck('Azir', AZIR)
        self._refused(user, deck_id, [copy('OGN', 'U1')], theirs.rbloc_id,
                      locations.LocationNotFound)
        self._refused(user, deck_id, [copy('OGN', 'U1')], 999999, locations.LocationNotFound)

    def test_a_failing_second_copy_leaves_nothing(self, user, box):
        self._refused(user, make_deck('Azir', AZIR),
                      [copy('OGN', 'U1', 2), copy('OGN', 'C1', foil=True)], box.rbloc_id,
                      FoilNotAllowed)

    def test_a_failure_after_the_lines_are_written_rolls_everything_back(self, user, box,
                                                                       monkeypatch):
        def broken(*args, **kwargs):
            raise RuntimeError('boom')

        monkeypatch.setattr(locations, 'assign_many', broken)
        self._refused(user, make_deck('Azir', AZIR), [copy('OGN', 'U1', 2)], box.rbloc_id,
                      RuntimeError)
        assert RbLocation.query.count() == 1
