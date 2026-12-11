"""Banned stamp data (owner request 2026-12-10): every card shape the app draws an image from
carries the bans IN EFFECT (`bans`, unchanged) and the UPCOMING ones (`upcoming_bans`: mode ->
ISO date, `{}` when none), read from the one ban query each endpoint already runs.

`CardSummary` (GET /cards, the card detail, GET /collection) gains `upcoming_bans`; `DeckCard`
(decks, the public deck) gains `bans` and `upcoming_bans`. No endpoint runs one SQL statement
more than before (the statement counts below were measured before the change)."""
from datetime import date, datetime

import pytest

from app import db
from app.models import RbCard, RbCardBan
from app.services import catalog
from app.services.bans import BanEntry, name_key
from tests import collection_read_helpers as col
from tests import deck_api_helpers as decks
from tests.product_helpers import count_statements

JINX = 'Jinx, Loose Cannon'
CARDS_URL = '/riftbound/api/v1/cards'
RADIANCE = date(2026, 11, 23)


@pytest.fixture
def at(frozen_clock):
    """Move the frozen clock to a UTC moment: `at(2026, 11, 22, 23, 59, 59)`."""
    def move(*parts):
        frozen_clock.now = datetime(*parts)
        return frozen_clock
    move(2026, 11, 19, 12, 0, 0)
    return move


def _ban(name, mode, since):
    db.session.add(RbCardBan(rbban_name_key=name_key(name), rbban_name=name, rbban_mode=mode,
                             rbban_since=since))
    db.session.commit()


# --- card_summary ---------------------------------------------------------------------

def _summary(ban_entries):
    card = RbCard(rbcar_rbset_id='OGN', rbcar_id='79', rbcar_name=JINX, rbcar_type='Unit')
    return catalog.card_summary(card, set_rank={'OGN': 0}, base_keys=set(),
                                bans={name_key(JINX): ban_entries})


def test_card_summary_splits_bans_in_effect_and_upcoming(app, at):
    summary = _summary({'1v1': BanEntry(JINX, '1v1', date(2026, 9, 1), None),
                        '2v2': BanEntry(JINX, '2v2', RADIANCE, None)})
    assert summary['bans'] == {'1v1': True, '2v2': False}
    assert summary['upcoming_bans'] == {'2v2': '2026-11-23'}
    keys = list(summary)
    assert keys[keys.index('bans') + 1] == 'upcoming_bans'


def test_card_summary_upcoming_bans_is_empty_without_upcoming_bans(app, at):
    assert _summary({})['upcoming_bans'] == {}
    only_active = _summary({'2v2': BanEntry(JINX, '2v2', date(2026, 9, 1), None)})
    assert only_active['upcoming_bans'] == {}
    assert catalog.card_summary(
        _card(), set_rank={'OGN': 0}, base_keys=set())['upcoming_bans'] == {}


def _card():
    return RbCard(rbcar_rbset_id='OGN', rbcar_id='1', rbcar_name='Nobody Bans Me')


def test_card_summary_ban_dated_today_is_in_effect_not_upcoming(app, at):
    at(2026, 11, 23, 0, 0, 0)
    summary = _summary({'1v1': BanEntry(JINX, '1v1', RADIANCE, None)})
    assert (summary['bans'], summary['upcoming_bans']) == ({'1v1': True, '2v2': False}, {})


# --- GET /cards, card detail, GET /collection ----------------------------------------

@pytest.fixture
def seeded(app, authenticated_client, at):
    col.seed_catalog()
    db.session.add(col.line('79', 2))
    db.session.commit()
    _ban(JINX, '1v1', date(2026, 9, 1))     # in effect
    _ban(JINX, '2v2', RADIANCE)             # upcoming
    _ban('Beta Calm', '2v2', RADIANCE)      # upcoming only
    return authenticated_client


def test_cards_list_items_carry_upcoming_bans(seeded, at):
    def page():
        items = seeded.get(CARDS_URL).get_json()['data']['items']
        return {i['key']: (i['bans'], i['upcoming_bans']) for i in items}

    got = page()
    assert got['OGN-79'] == ({'1v1': True, '2v2': False}, {'2v2': '2026-11-23'})
    assert got['SFD-257'] == got['OGN-79']
    assert got['OGN-2'] == ({'1v1': False, '2v2': False}, {'2v2': '2026-11-23'})
    assert got['OGN-1'] == ({'1v1': False, '2v2': False}, {})
    at(2026, 11, 23, 0, 0, 0)
    got = page()
    assert got['OGN-79'] == ({'1v1': True, '2v2': True}, {})
    assert got['OGN-2'] == ({'1v1': False, '2v2': True}, {})


def test_cards_banned_in_filter_still_ignores_upcoming_bans(seeded):
    items = seeded.get(CARDS_URL, query_string={'banned_in': '2v2'}).get_json()['data']['items']
    assert items == []
    items = seeded.get(CARDS_URL, query_string={'banned_in': 'any'}).get_json()['data']['items']
    assert [i['key'] for i in items] == ['OGN-79', 'SFD-257']


def test_card_detail_carries_upcoming_bans(seeded):
    detail = seeded.get(f'{CARDS_URL}/OGN/79').get_json()['data']
    assert detail['bans'] == {'1v1': True, '2v2': False}
    assert detail['upcoming_bans'] == {'2v2': '2026-11-23'}


def test_collection_cards_carry_upcoming_bans(seeded):
    groups = seeded.get(col.URL).get_json()['data']['items']
    card = next(g['card'] for g in groups if g['card']['key'] == 'OGN-79')
    assert (card['bans'], card['upcoming_bans']) == ({'1v1': True, '2v2': False},
                                                     {'2v2': '2026-11-23'})


# Statement counts measured on the code before `upcoming_bans` (same seed): unchanged.
@pytest.mark.parametrize('url, expected', [
    (CARDS_URL, 8),
    (f'{CARDS_URL}/OGN/79', 11),
    (col.URL, 11),
])
def test_no_new_sql_statement(seeded, app, url, expected):
    resp, count = count_statements(app, lambda: seeded.get(url))
    assert resp.status_code == 200
    assert count == expected


# --- decks: DeckCard ------------------------------------------------------------------

@pytest.fixture
def deck_api(app, authenticated_client, at):
    decks.seed_catalog()
    _ban('Azir, Emperor', '1v1', date(2026, 9, 1))
    _ban('Azir, Emperor', '2v2', RADIANCE)
    return authenticated_client


def test_deck_cards_carry_bans_and_upcoming_bans(deck_api, at):
    deck_id = decks.make_deck('Azir', decks.AZIR)
    share = decks.data(deck_api.post(f'{decks.BASE}/{deck_id}/share'))
    detail = decks.data(deck_api.get(f'{decks.BASE}/{deck_id}'))
    legend = detail['cards']['OGN-L1']
    assert (legend['bans'], legend['upcoming_bans']) == ({'1v1': True, '2v2': False},
                                                         {'2v2': '2026-11-23'})
    scout = detail['cards']['OGN-U2']
    assert scout['bans'] == {'1v1': False, '2v2': False} and scout['upcoming_bans'] == {}
    listed = decks.data(deck_api.get(decks.BASE))['items'][0]['legend']
    assert (listed['bans'], listed['upcoming_bans']) == (legend['bans'], legend['upcoming_bans'])
    public = decks.data(deck_api.get(f"/riftbound/api/v1/public/decks/{share['slug']}"))
    assert public['cards']['OGN-L1']['upcoming_bans'] == {'2v2': '2026-11-23'}
    # the deck rules still read the bans in effect only
    assert [i['code'] for i in detail['legality']['2v2']['issues']] == [
        'main_size', 'battlefields_count', 'sideboard_size']
    assert 'banned' in [i['code'] for i in detail['legality']['1v1']['issues']]
    at(2026, 11, 23, 0, 0, 0)
    legend = decks.data(deck_api.get(f'{decks.BASE}/{deck_id}'))['cards']['OGN-L1']
    assert (legend['bans'], legend['upcoming_bans']) == ({'1v1': True, '2v2': True}, {})


@pytest.mark.parametrize('path, expected', [('', 9), ('/{id}', 9), ('public', 7)])
def test_decks_no_new_sql_statement(deck_api, app, path, expected):
    deck_id = decks.make_deck('Azir', decks.AZIR)
    if path == 'public':
        slug = decks.data(deck_api.post(f'{decks.BASE}/{deck_id}/share'))['slug']
        url = f'/riftbound/api/v1/public/decks/{slug}'
    else:
        url = decks.BASE + path.format(id=deck_id)
    resp, count = count_statements(app, lambda: deck_api.get(url))
    assert resp.status_code == 200
    assert count == expected
