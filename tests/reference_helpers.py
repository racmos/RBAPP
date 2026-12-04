"""Fakes for the reference snapshots (F13-i G3): an offline `requests` session.

No test reaches the internet: every URL the code asks for must be in `routes`, otherwise
the fake fails the test.
"""
import json
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / 'fixtures' / 'reference'

DOTGG_ROBOTS = 'https://api.dotgg.gg/robots.txt'
DOTGG_URL = 'https://api.dotgg.gg/cgfw/getcards?game=riftbound'
PILTOVER_ROBOTS = 'https://piltoverarchive.com/robots.txt'

# The live robots.txt of Piltover Archive on 2026-12-03 (it allows `/cards?page=`).
PILTOVER_ROBOTS_TEXT = """User-Agent: *
Allow: /
Allow: /decks?page=
Allow: /cards?page=
Disallow: /admin/
Disallow: /api/
Disallow: /decks?
Disallow: /decks?page=*&
Disallow: /cards?
Disallow: /cards?page=*&
"""


def piltover_url(page):
    return f'https://piltoverarchive.com/cards?page={page}'


def fixture_text(name):
    return (FIXTURES / name).read_text(encoding='utf-8')


def piltover_page(page, total, has_next=True):
    """The fixture page as page `page` of `total` (only the pagination numbers change)."""
    text = fixture_text('piltover_page.html')
    return (text.replace('\\"currentPage\\":1,\\"totalPages\\":31,\\"hasNext\\":true',
                         f'\\"currentPage\\":{page},\\"totalPages\\":{total},'
                         f'\\"hasNext\\":{"true" if has_next else "false"}'))


class FakeResponse:
    def __init__(self, status_code=200, text='', headers=None):
        self.status_code = status_code
        self.text = text
        self.headers = headers or {}

    def json(self):
        return json.loads(self.text)


class FakeSession:
    """`get(url, **kwargs)` answers from `routes` {url: FakeResponse | Exception}."""

    def __init__(self, routes):
        self.routes = dict(routes)
        self.calls = []
        self.closed = False
        self.headers = {'User-Agent': 'RiftManager-reference-refresh/1.0'}

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        assert url in self.routes, f'unexpected request to {url}'
        answer = self.routes[url]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def close(self):
        self.closed = True

    @property
    def urls(self):
        return [url for url, _ in self.calls]


def dotgg_routes(robots='', status=200, text=None):
    return {DOTGG_ROBOTS: FakeResponse(200, robots),
            DOTGG_URL: FakeResponse(status, fixture_text('dotgg_getcards.json')
                                    if text is None else text)}


def piltover_routes(pages=2, robots=PILTOVER_ROBOTS_TEXT):
    """`pages` pages of cards (the fixture each time), the last one with hasNext false."""
    routes = {PILTOVER_ROBOTS: FakeResponse(200, robots)}
    for page in range(1, pages + 1):
        routes[piltover_url(page)] = FakeResponse(
            200, piltover_page(page, pages, has_next=page < pages))
    return routes


# --- reference snapshots for the cross-check (F13-i G4) ---------------------------------

def ref_card(set_id, card_id, **values):
    """One snapshot record in our vocabulary (`card_reference_sources` record shape)."""
    record = {'set': set_id, 'id': card_id, 'name': f'Card {set_id}-{card_id}', 'type': 'Unit',
              'domain': 'Fury', 'energy': 2, 'power': 0, 'might': 3, 'rarity': 'Common'}
    record.update(values)
    return record


def write_reference(root, name, cards, when):
    """Write the snapshot `name` (`dotgg` / `piltover`) with `cards`, fetched at `when`."""
    from collections import Counter

    from app.services import card_reference as ref
    from app.services import card_reference_sources as src
    cards = list(cards)
    return ref.write_snapshot(name, src.Parsed(cards, len(cards), Counter()), root=root,
                              now=when)
