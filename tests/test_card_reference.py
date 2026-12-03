"""F13-i G3: reference snapshots of two independent sources (dotgg and Piltover Archive).

S1 parsers and the record vocabulary, S2 polite fetchers (robots.txt, one request per second,
429/503 abort, page limit), S3 snapshot files (atomic write, corrupt files tolerated).
Offline: the sources come from `tests/fixtures/reference/` (a handful of trimmed records saved
on 2026-12-03) and a fake session (`tests/reference_helpers.py`).
"""
import email.message
import json
import os
import urllib.request
from collections import Counter
from datetime import datetime

import pytest
import requests

from app.services import card_reference as ref
from app.services import card_reference_sources as src
from tests.reference_helpers import (
    DOTGG_ROBOTS, DOTGG_URL, PILTOVER_ROBOTS, FakeResponse, FakeSession, dotgg_routes,
    fixture_text, piltover_routes, piltover_url,
)


def record(set_id, card_id, name, card_type, domain, energy, power, might, rarity):
    return {'set': set_id, 'id': card_id, 'name': name, 'type': card_type, 'domain': domain,
            'energy': energy, 'power': power, 'might': might, 'rarity': rarity}


DOTGG_CARDS = [
    record('OGN', '1', 'Blazing Scorcher', 'Unit', 'Fury', 5, 0, 5, 'Common'),
    record('OGN', '7', 'Fury Rune', 'Basic Rune', 'Fury', None, None, None, 'Common'),
    record('OGN', '66a', 'Ahri, Alluring', 'Champion Unit', 'Calm', 5, 1, 4, 'Showcase'),
    record('OGN', '251', 'Loose Cannon', 'Legend', 'Fury Chaos', None, None, None, 'Rare'),
    record('OGN', '255', 'Nine-Tailed Fox', 'Legend', 'Calm Mind', None, None, None, 'Rare'),
    record('OGN', '271', 'Recruit // Buff', 'Token Unit', 'Colorless', 0, 0, 1, 'Common'),
    record('OGN', '275', 'Altar to Unity', 'Battlefield', None, None, None, None, 'Uncommon'),
    record('SFD', '34', 'Feral Strength', 'Spell', 'Calm', 2, 0, None, 'Common'),
    record('SFD', '227', 'Ahri, Inquisitive', 'Champion Unit', 'Mind', 3, 1, 3, 'Showcase'),
    record('SFD', '227s', 'Ahri, Inquisitive', 'Champion Unit', 'Mind', 3, 1, 3, 'Showcase'),
    record('UNL', '53', 'Scuttle Crab', 'Unit', 'Calm', 2, 0, 0, 'Rare'),
    record('VEN', '21a', 'Akali, Deadly Weapon', 'Champion Unit', 'Fury', 3, 0, 3, 'Showcase'),
    record('VEN', '58', 'Patched Porobot', 'Unit Gear', 'Mind', 2, 0, 2, 'Uncommon'),
    record('RAD', '106', 'The Good Stuff', 'Gear', 'Chaos', 3, 1, None, 'Uncommon'),
    record('RAD', 'r04', 'Body Rune', 'Basic Rune', 'Body', None, None, None, 'Common'),
    record('RAD', 'r04a', 'Body Rune', 'Basic Rune', 'Body', None, None, None, 'Showcase'),
    record('RAD', 'sp1', 'Ahri, Confident', 'Champion Unit', 'Calm', 4, 1, 4, 'Showcase'),
    record('RAD', 't02', 'Bomb', 'Token Gear', 'Colorless', None, None, None, 'Common'),
    record('VEN', '155', 'Heart of the Tempest', 'Legend', 'Chaos Order', None, None, None,
           'Rare'),
    record('SFD', '161', 'B.F. Sword', 'Gear', 'Order', 4, 0, 3, 'Uncommon'),
]

PILTOVER_CARDS = [
    record('OGN', '1', 'Blazing Scorcher', 'Unit', 'Fury', 5, 0, 5, 'Common'),
    record('OGN', '7', 'Fury Rune', 'Basic Rune', 'Fury', None, None, None, 'Common'),
    record('OGN', '7a', 'Fury Rune', 'Basic Rune', 'Fury', None, None, None, 'Showcase'),
    record('OGN', '17', 'Iron Ballista', 'Gear', 'Fury', 3, 0, None, 'Uncommon'),
    record('OGN', '27', 'Darius, Trifarian', 'Champion Unit', 'Fury', 5, 1, 5, 'Rare'),
    record('OGN', '27a', 'Darius, Trifarian', 'Champion Unit', 'Fury', 5, 1, 5, 'Showcase'),
    record('OGN', '250', 'Stormbringer', 'Signature Spell', 'Fury Body', 6, 2, None, 'Epic'),
    record('OGN', '251', 'Loose Cannon', 'Legend', 'Fury Chaos', None, None, None, 'Rare'),
    record('OGN', '255', 'Nine-Tailed Fox', 'Legend', 'Calm Mind', None, None, None, 'Rare'),
    record('OGN', '265', 'Herald of the Arcane', 'Legend', 'Mind Order', None, None, None,
           'Rare'),
    record('OGN', '271', 'Recruit v2', 'Token Unit', None, 0, 0, 1, 'Common'),
    record('OGN', '275', 'Altar to Unity', 'Battlefield', None, None, None, None, 'Uncommon'),
]


def piltover_variant(number, name, types, *, super_=None, colors=(), energy=0, power=0,
                     might=0, bonus=0, rarity='Common', variant='Standard'):
    """A Piltover Archive card in the site's shape (for the cases the fixture page lacks)."""
    return {'variantNumber': number, 'rarity': rarity, 'variantType': variant,
            'variantTypes': [variant], 'set': {'name': 'x', 'prefix': number.split('-')[0]},
            'card': {'name': name, 'types': list(types), 'type': types[0] if types else None,
                     'super': super_, 'energy': energy, 'might': might, 'power': power,
                     'mightBonus': bonus, 'colors': [{'name': c} for c in colors]}}


def dotgg_entry(card_id, name='X', types=('Unit',), *, supertype='', color=('Fury',),
                cost='1', power='0', might='1', bonus=None, rarity='Common', promo='0'):
    return {'id': card_id, 'name': name, 'supertype': supertype, 'type': list(types),
            'color': list(color), 'cost': cost, 'power': power, 'might': might,
            'mightBonus': bonus, 'rarity': rarity, 'set_name': 'x', 'promo': promo}


# --- S1: ids and sets ----------------------------------------------------------------------

class TestCardIds:
    @pytest.mark.parametrize('raw, expected', [
        ('RAD-106', ('RAD', '106')),
        ('VEN-058', ('VEN', '58')),           # our ids carry no zero padding
        ('OGN-001', ('OGN', '1')),
        ('OGN-066a', ('OGN', '66a')),          # alternate art
        ('VEN-021A', ('VEN', '21a')),          # dotgg writes some letters in upper case
        ('SFD-227-STAR', ('SFD', '227s')),     # signed / star printing, like Riot's -star-
        ('RAD-R04', ('RAD', 'r04')),           # runes keep their two digits, like Riot's r01
        ('RAD-R04A', ('RAD', 'r04a')),
        ('RAD-T02', ('RAD', 't02')),           # tokens, like Riot's t03
        ('RAD-SP1', ('RAD', 'sp1')),           # special prints, like Riot's sp1
        ('ogn-007', ('OGN', '7')),
    ])
    def test_ids_follow_our_convention(self, raw, expected):
        assert src.map_card_id(raw) == expected

    @pytest.mark.parametrize('raw', [
        'OGN-255-P', 'RAD-038-P2', 'OGN-279/298', 'OGN-263-a', 'UNL-T01g', 'OGN-263-Worlds',
        'OGN-P', 'OGN', '', None, 'OGN-12ab', '-001', 'OGN-NN-007',
    ])
    def test_other_ids_cannot_be_mapped(self, raw):
        assert src.map_card_id(raw) is None


# --- S1: dotgg -----------------------------------------------------------------------------

class TestDotgg:
    def test_the_fixture_normalises_to_our_records(self):
        parsed = src.parse_dotgg(fixture_text('dotgg_getcards.json'))
        assert parsed.cards == DOTGG_CARDS
        assert parsed.read == 25
        assert parsed.dropped == Counter({'promo': 4, 'unknown_id': 1})
        assert sum(parsed.dropped.values()) + len(parsed.cards) == parsed.read

    def test_two_types_join_in_our_order(self):
        card, reason = src.normalise_dotgg(dotgg_entry('VEN-058', types=['Gear', 'Unit']))
        assert reason is None
        assert card['type'] == 'Unit Gear'

    def test_two_domains_join_in_our_order(self):
        card, _ = src.normalise_dotgg(dotgg_entry('OGN-251', 'Jinx - Loose Cannon', ['Legend'],
                                                  color=['Chaos', 'Fury']))
        assert (card['name'], card['type'], card['domain']) == ('Loose Cannon', 'Legend',
                                                                'Fury Chaos')

    def test_a_champion_legend_is_a_legend(self):
        card, _ = src.normalise_dotgg(dotgg_entry('OGS-017', 'Annie - Dark Child', ['Legend'],
                                                  supertype='Champion'))
        assert (card['name'], card['type']) == ('Dark Child', 'Legend')

    def test_an_unknown_value_drops_the_card(self):
        for entry in (dotgg_entry('OGN-001', color=['Void']),
                      dotgg_entry('OGN-001', types=['Planeswalker']),
                      dotgg_entry('OGN-001', rarity='Mythic')):
            assert src.normalise_dotgg(entry) == (None, 'unknown_value')

    def test_promos_and_odd_ids_are_dropped(self):
        assert src.normalise_dotgg(dotgg_entry('ARC-001', promo='1')) == (None, 'promo')
        assert src.normalise_dotgg(dotgg_entry('OGN-279/298')) == (None, 'unknown_id')
        assert src.normalise_dotgg('not a card') == (None, 'malformed')

    def test_a_repeated_card_is_kept_once(self):
        text = json.dumps([dotgg_entry('OGN-001', 'A'), dotgg_entry('OGN-1', 'B')])
        parsed = src.parse_dotgg(text)
        assert [c['name'] for c in parsed.cards] == ['A']
        assert parsed.dropped == Counter({'duplicate': 1})

    @pytest.mark.parametrize('text', ['<html>', '{"cards": []}', '"x"'])
    def test_an_answer_that_is_not_a_list_is_a_format_error(self, text):
        with pytest.raises(src.SourceFormatError):
            src.parse_dotgg(text)


# --- S1: Piltover Archive ------------------------------------------------------------------

class TestPiltover:
    def test_the_fixture_page_normalises_to_our_records(self):
        page = src.parse_piltover_page(fixture_text('piltover_page.html'))
        assert page.has_next is True
        assert len(page.variants) == 14          # the facet list "variants" is not a card list
        parsed = src.collect(page.variants, src.normalise_piltover)
        assert parsed.cards == PILTOVER_CARDS
        assert parsed.dropped == Counter({'promo': 2})

    def test_the_empty_page(self):
        page = src.parse_piltover_page(fixture_text('piltover_empty_page.html'))
        assert (page.variants, page.has_next) == ([], False)

    def test_a_page_without_the_site_data_is_a_format_error(self):
        with pytest.raises(src.SourceFormatError):
            src.parse_piltover_page('<html><body>Maintenance</body></html>')

    def test_two_types_and_two_domains(self):
        card, reason = src.normalise_piltover(piltover_variant(
            'VEN-058', 'Patched Porobot', ['Gear', 'Unit'], colors=['Mind'], energy=2,
            might=2, rarity='Uncommon'))
        assert reason is None
        assert card == record('VEN', '58', 'Patched Porobot', 'Unit Gear', 'Mind', 2, 0, 2,
                              'Uncommon')
        legend, _ = src.normalise_piltover(piltover_variant(
            'OGN-269', 'Sett, The Boss', ['Legend'], colors=['Order', 'Body'], rarity='Rare'))
        assert (legend['name'], legend['domain']) == ('The Boss', 'Body Order')

    def test_a_gear_might_is_its_equip_bonus(self):
        card, _ = src.normalise_piltover(piltover_variant(
            'SFD-161', 'B.F. Sword', ['Gear'], colors=['Order'], energy=4, bonus=3))
        assert card['might'] == 3

    def test_unknown_rarity_is_no_value(self):
        """Piltover's own rarity scale starts with "Unknown": no reference value."""
        card, _ = src.normalise_piltover(piltover_variant('OGN-001', 'A', ['Unit'],
                                                          colors=['Fury'], rarity='Unknown'))
        assert card['rarity'] is None

    def test_unknown_values_and_promos_are_dropped(self):
        assert src.normalise_piltover(piltover_variant(
            'OGN-001', 'A', ['Unit'], colors=['Void'])) == (None, 'unknown_value')
        assert src.normalise_piltover(piltover_variant(
            'OGN-001', 'A', ['Unit'], rarity='Mythic')) == (None, 'unknown_value')
        assert src.normalise_piltover(piltover_variant(
            'OGN-007b', 'A', ['Rune'], variant='Promo')) == (None, 'promo')
        assert src.normalise_piltover({'variantNumber': 'OGN-001'}) == (None, 'malformed')

    def test_both_sources_give_the_same_record_for_the_same_card(self):
        dotgg = {(c['set'], c['id']): c for c in DOTGG_CARDS}
        for card in PILTOVER_CARDS:
            key = (card['set'], card['id'])
            if key in {('OGN', '1'), ('OGN', '251'), ('OGN', '255'), ('OGN', '275')}:
                assert dotgg[key] == card


# --- S2: fetchers --------------------------------------------------------------------------

class TestSession:
    def test_identifying_user_agent_and_no_cookies(self):
        session = ref.new_session('RiftManager-reference-refresh/1.0')
        assert session.headers['User-Agent'] == 'RiftManager-reference-refresh/1.0'
        assert session.trust_env is False          # no .netrc credentials, no proxy secrets
        answer = email.message.Message()
        answer['Set-Cookie'] = 'sid=abc; Path=/'

        class Response:
            def info(self):
                return answer

        session.cookies.extract_cookies(
            Response(), urllib.request.Request(piltover_url(1)))
        assert len(session.cookies) == 0           # a cookie is never kept, so never sent
        session.close()


class TestFetchDotgg:
    def test_robots_first_then_one_request_a_second_later(self):
        session, pauses = FakeSession(dotgg_routes()), []
        parsed = ref.fetch_dotgg(session, sleep=pauses.append)
        assert session.urls == [DOTGG_ROBOTS, DOTGG_URL]
        assert pauses == [1.0]
        assert parsed.cards == DOTGG_CARDS
        for _, kwargs in session.calls:
            assert kwargs['timeout'] == ref.TIMEOUT
            assert kwargs['allow_redirects'] is False

    def test_a_disallowed_path_is_never_fetched(self):
        session = FakeSession(dotgg_routes(robots='User-agent: *\nDisallow: /cgfw/\n'))
        with pytest.raises(ref.SourceFailed) as err:
            ref.fetch_dotgg(session, sleep=lambda s: None)
        assert str(err.value) == ('robots.txt of api.dotgg.gg disallows /cgfw/getcards?game=riftbound: '
                                  'not fetched')
        assert session.urls == [DOTGG_ROBOTS]

    def test_robots_rules_are_read_for_our_user_agent(self):
        ours = 'User-agent: RiftManager-reference-refresh\nDisallow: /\n'
        with pytest.raises(ref.SourceFailed, match='disallows'):
            ref.fetch_dotgg(FakeSession(dotgg_routes(robots=ours)), sleep=lambda s: None)
        other = 'User-agent: OtherBot\nDisallow: /\n'
        parsed = ref.fetch_dotgg(FakeSession(dotgg_routes(robots=other)), sleep=lambda s: None)
        assert parsed.cards == DOTGG_CARDS

    @pytest.mark.parametrize('status', [401, 403])
    def test_a_forbidden_robots_txt_refuses(self, status):
        routes = dotgg_routes()
        routes[DOTGG_ROBOTS] = FakeResponse(status)
        session = FakeSession(routes)
        with pytest.raises(ref.SourceFailed, match=f'robots.txt of api.dotgg.gg answered {status}'):
            ref.fetch_dotgg(session, sleep=lambda s: None)
        assert session.urls == [DOTGG_ROBOTS]

    def test_a_missing_robots_txt_allows(self):
        routes = dotgg_routes()
        routes[DOTGG_ROBOTS] = FakeResponse(404)
        assert ref.fetch_dotgg(FakeSession(routes), sleep=lambda s: None).cards == DOTGG_CARDS

    @pytest.mark.parametrize('status', [429, 503])
    def test_429_and_503_abort_without_retry(self, status):
        session = FakeSession(dotgg_routes(status=status, text='busy'))
        with pytest.raises(ref.SourceFailed) as err:
            ref.fetch_dotgg(session, sleep=lambda s: None)
        assert str(err.value) == (f'api.dotgg.gg answered {status}: stopped without retrying')
        assert session.urls == [DOTGG_ROBOTS, DOTGG_URL]

    def test_a_redirect_is_not_followed(self):
        session = FakeSession(dotgg_routes(status=301))
        with pytest.raises(ref.SourceFailed, match='answered 301'):
            ref.fetch_dotgg(session, sleep=lambda s: None)

    def test_a_network_error_names_its_class_only(self):
        routes = dotgg_routes()
        routes[DOTGG_URL] = requests.ConnectionError('secret detail')
        with pytest.raises(ref.SourceFailed) as err:
            ref.fetch_dotgg(FakeSession(routes), sleep=lambda s: None)
        assert str(err.value) == 'api.dotgg.gg could not be reached (ConnectionError)'

    def test_an_answer_without_cards_fails(self):
        with pytest.raises(ref.SourceFailed, match='no card could be read'):
            ref.fetch_dotgg(FakeSession(dotgg_routes(text='[]')), sleep=lambda s: None)
        with pytest.raises(ref.SourceFailed, match='not in the expected format'):
            ref.fetch_dotgg(FakeSession(dotgg_routes(text='<html>')), sleep=lambda s: None)


class TestFetchPiltover:
    def test_pages_until_the_last_one_one_second_apart(self):
        session, pauses = FakeSession(piltover_routes(pages=3)), []
        parsed = ref.fetch_piltover(session, sleep=pauses.append)
        assert session.urls == [PILTOVER_ROBOTS, piltover_url(1), piltover_url(2), piltover_url(3)]
        assert pauses == [1.0, 1.0, 1.0]
        assert parsed.cards == PILTOVER_CARDS
        assert parsed.dropped == Counter({'promo': 6, 'duplicate': 24})
        assert parsed.pages == 3
        assert parsed.note is None

    def test_stops_at_the_first_empty_page(self):
        routes = piltover_routes(pages=2)
        routes[piltover_url(2)] = FakeResponse(200, fixture_text('piltover_empty_page.html')
                                               .replace('hasNext\\":false', 'hasNext\\":true'))
        session = FakeSession(routes)
        parsed = ref.fetch_piltover(session, sleep=lambda s: None)
        assert session.urls == [PILTOVER_ROBOTS, piltover_url(1), piltover_url(2)]
        assert parsed.pages == 1

    def test_at_most_the_page_limit(self):
        routes = piltover_routes(pages=70)
        for page in range(1, 71):
            routes[piltover_url(page)] = FakeResponse(200, fixture_text('piltover_page.html'))
        session = FakeSession(routes)
        parsed = ref.fetch_piltover(session, sleep=lambda s: None)
        assert ref.PILTOVER_MAX_PAGES == 60
        assert session.urls[-1] == piltover_url(60)
        assert len(session.urls) == 61
        assert parsed.note == 'stopped at the page limit (60 pages)'

    def test_a_disallowed_page_is_never_fetched(self):
        session = FakeSession(piltover_routes(robots='User-agent: *\nDisallow: /cards\n'))
        with pytest.raises(ref.SourceFailed) as err:
            ref.fetch_piltover(session, sleep=lambda s: None)
        assert str(err.value) == ('robots.txt of piltoverarchive.com disallows /cards?page=1: '
                                  'not fetched')
        assert session.urls == [PILTOVER_ROBOTS]

    @pytest.mark.parametrize('status', [429, 503])
    def test_429_or_503_on_any_page_aborts_the_source(self, status):
        routes = piltover_routes(pages=3)
        routes[piltover_url(2)] = FakeResponse(status, 'slow down', {'Retry-After': '60'})
        session = FakeSession(routes)
        with pytest.raises(ref.SourceFailed) as err:
            ref.fetch_piltover(session, sleep=lambda s: None)
        assert str(err.value) == f'piltoverarchive.com answered {status}: stopped without retrying'
        assert session.urls == [PILTOVER_ROBOTS, piltover_url(1), piltover_url(2)]

    def test_a_changed_page_fails_with_a_clear_message(self):
        routes = piltover_routes(pages=1)
        routes[piltover_url(1)] = FakeResponse(200, '<html>new design</html>')
        with pytest.raises(ref.SourceFailed) as err:
            ref.fetch_piltover(FakeSession(routes), sleep=lambda s: None)
        assert str(err.value) == ('page 1 of piltoverarchive.com is not in the expected format')

    def test_an_empty_first_page_fails(self):
        routes = piltover_routes(pages=1)
        routes[piltover_url(1)] = FakeResponse(200, fixture_text('piltover_empty_page.html'))
        with pytest.raises(ref.SourceFailed, match='no card could be read'):
            ref.fetch_piltover(FakeSession(routes), sleep=lambda s: None)


# --- S3: snapshot files --------------------------------------------------------------------

class TestSnapshots:
    def test_write_then_load(self, tmp_path):
        parsed = src.parse_dotgg(fixture_text('dotgg_getcards.json'))
        path = ref.write_snapshot('dotgg', parsed, root=tmp_path,
                                  now=datetime(2026, 12, 3, 4, 30, 5))
        assert path == tmp_path / 'dotgg.json'
        data = json.loads(path.read_text(encoding='utf-8'))
        assert data == {'source': 'dotgg', 'fetched_at': '2026-12-03T04:30:05+00:00',
                        'count': 20, 'dropped': 5, 'cards': DOTGG_CARDS}
        assert sorted(os.listdir(tmp_path)) == ['dotgg.json']      # no temp file left
        snap = ref.load_snapshot('dotgg', root=tmp_path, now=datetime(2026, 12, 10, 4, 30, 4))
        assert (snap.source, snap.count, snap.dropped, snap.cards) == ('dotgg', 20, 5, DOTGG_CARDS)
        assert snap.fetched_at == datetime(2026, 12, 3, 4, 30, 5)
        assert (snap.age_days, snap.stale) == (6, False)

    def test_the_folder_is_created(self, tmp_path):
        parsed = src.parse_dotgg(fixture_text('dotgg_getcards.json'))
        path = ref.write_snapshot('piltover', parsed, root=tmp_path / 'a' / 'reference')
        assert path.is_file()
        assert oct(path.stat().st_mode & 0o777) == oct(0o644)

    def test_stale_after_thirty_days(self, tmp_path):
        parsed = src.parse_dotgg(fixture_text('dotgg_getcards.json'))
        ref.write_snapshot('dotgg', parsed, root=tmp_path, now=datetime(2026, 11, 1, 0, 0))
        fresh = ref.load_snapshot('dotgg', root=tmp_path, now=datetime(2026, 12, 1, 0, 0))
        old = ref.load_snapshot('dotgg', root=tmp_path, now=datetime(2026, 12, 1, 0, 1))
        assert (fresh.age_days, fresh.stale) == (30, False)
        assert (old.age_days, old.stale) == (30, True)

    def test_a_failed_write_keeps_the_previous_file(self, tmp_path, monkeypatch):
        parsed = src.parse_dotgg(fixture_text('dotgg_getcards.json'))
        ref.write_snapshot('dotgg', parsed, root=tmp_path, now=datetime(2026, 11, 1))
        before = (tmp_path / 'dotgg.json').read_bytes()

        def boom(*args, **kwargs):
            raise OSError('disk full')

        monkeypatch.setattr(ref.os, 'replace', boom)
        with pytest.raises(OSError):
            ref.write_snapshot('dotgg', parsed, root=tmp_path, now=datetime(2026, 12, 1))
        assert (tmp_path / 'dotgg.json').read_bytes() == before
        assert sorted(os.listdir(tmp_path)) == ['dotgg.json']

    def test_missing_is_none(self, tmp_path):
        assert ref.load_snapshot('dotgg', root=tmp_path) is None
        assert ref.load_snapshot('piltover', root=tmp_path / 'nowhere') is None

    @pytest.mark.parametrize('content', [
        b'', b'{', b'\xff\xfe', b'[]', b'{"source": "dotgg"}',
        b'{"source": "piltover", "fetched_at": "2026-12-01T00:00:00+00:00", "count": 0,'
        b' "dropped": 0, "cards": []}',
        b'{"source": "dotgg", "fetched_at": "yesterday", "count": 0, "dropped": 0, "cards": []}',
        b'{"source": "dotgg", "fetched_at": "2026-12-01T00:00:00+00:00", "count": 2,'
        b' "dropped": 0, "cards": []}',
        b'{"source": "dotgg", "fetched_at": "2026-12-01T00:00:00+00:00", "count": 1,'
        b' "dropped": 0, "cards": ["x"]}',
        b'{"source": "dotgg", "fetched_at": "2026-12-01T00:00:00+00:00", "count": 0,'
        b' "dropped": "0", "cards": []}',
    ])
    def test_a_corrupt_file_is_none(self, tmp_path, content):
        (tmp_path / 'dotgg.json').write_bytes(content)
        assert ref.load_snapshot('dotgg', root=tmp_path) is None

    def test_an_unreadable_path_is_none(self, tmp_path):
        (tmp_path / 'dotgg.json').mkdir()
        assert ref.load_snapshot('dotgg', root=tmp_path) is None

    def test_unknown_names_are_refused(self, tmp_path):
        with pytest.raises(ValueError):
            ref.load_snapshot('../etc', root=tmp_path)

    def test_the_root_comes_from_the_config(self, app, tmp_path):
        app.config['REFERENCE_DIR'] = str(tmp_path / 'ref')
        parsed = src.parse_dotgg(fixture_text('dotgg_getcards.json'))
        assert ref.write_snapshot('dotgg', parsed) == tmp_path / 'ref' / 'dotgg.json'
        assert ref.load_snapshot('dotgg').count == 20
