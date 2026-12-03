"""F13-i G3 S4: `flask cards reference refresh|status`.

A fake session stands in for the network (`tests/reference_helpers.py`); the snapshots go
to a temporary REFERENCE_DIR.
"""
import json
from datetime import datetime

import pytest

from app.services import card_reference as ref
from app.services import card_reference_sources as src
from tests.reference_helpers import (
    DOTGG_URL, FakeResponse, FakeSession, dotgg_routes, fixture_text, piltover_routes,
    piltover_url,
)


@pytest.fixture
def reference_dir(app, tmp_path):
    root = tmp_path / 'reference'
    app.config['REFERENCE_DIR'] = str(root)
    return root


@pytest.fixture
def network(monkeypatch):
    """Replace the session factory and the pause; returns the state the tests inspect."""
    state = {'routes': {**dotgg_routes(), **piltover_routes(pages=1)}, 'sessions': [],
             'agents': [], 'pauses': []}

    def factory(user_agent):
        state['agents'].append(user_agent)
        session = FakeSession(state['routes'])
        state['sessions'].append(session)
        return session

    monkeypatch.setattr(ref, 'new_session', factory)
    monkeypatch.setattr(ref, '_pause', state['pauses'].append)
    return state


def run(app, *args):
    return app.test_cli_runner().invoke(args=['cards', 'reference', *args])


def old_snapshot(root, name, when):
    parsed = src.parse_dotgg(fixture_text('dotgg_getcards.json'))
    ref.write_snapshot(name, parsed, root=root, now=when)
    return (root / f'{name}.json').read_bytes()


class TestRefresh:
    def test_refreshes_both_sources(self, app, reference_dir, network, frozen_clock):
        result = run(app, 'refresh')
        assert result.exit_code == 0, result.output
        assert result.output.splitlines() == [
            f'dotgg: 20 cards, 5 dropped (promo 4, unknown_id 1); written to '
            f'{reference_dir / "dotgg.json"}',
            f'piltover: 12 cards, 2 dropped (promo 2); written to '
            f'{reference_dir / "piltover.json"}',
        ]
        dotgg = json.loads((reference_dir / 'dotgg.json').read_text(encoding='utf-8'))
        assert (dotgg['source'], dotgg['fetched_at'], dotgg['count'], dotgg['dropped']) == (
            'dotgg', '2030-01-01T12:00:00+00:00', 20, 5)
        assert json.loads((reference_dir / 'piltover.json').read_text())['count'] == 12
        session, = network['sessions']
        assert session.closed
        assert network['agents'] == ['RiftManager-reference-refresh/1.0']
        assert network['pauses'] == [1.0, 1.0]

    def test_one_source(self, app, reference_dir, network):
        result = run(app, 'refresh', '--source', 'dotgg')
        assert result.exit_code == 0
        assert result.output.startswith('dotgg: 20 cards')
        assert 'piltover' not in result.output
        assert all('piltoverarchive' not in url for url in network['sessions'][0].urls)
        assert sorted(p.name for p in reference_dir.iterdir()) == ['dotgg.json']

    def test_the_user_agent_setting(self, app, reference_dir, network):
        app.config['REFERENCE_USER_AGENT'] = 'RiftManager-test/2.0'
        run(app, 'refresh', '--source', 'dotgg')
        assert network['agents'] == ['RiftManager-test/2.0']

    def test_dry_run_writes_nothing(self, app, reference_dir, network):
        before = old_snapshot(reference_dir, 'dotgg', datetime(2026, 11, 1))
        result = run(app, 'refresh', '--dry-run')
        assert result.exit_code == 0
        assert result.output.splitlines() == [
            'dotgg: 20 cards, 5 dropped (promo 4, unknown_id 1); dry run, nothing written',
            'piltover: 12 cards, 2 dropped (promo 2); dry run, nothing written',
        ]
        assert (reference_dir / 'dotgg.json').read_bytes() == before
        assert sorted(p.name for p in reference_dir.iterdir()) == ['dotgg.json']

    def test_a_failing_source_keeps_its_previous_file(self, app, reference_dir, network):
        before = old_snapshot(reference_dir, 'piltover', datetime(2026, 11, 26, 5, 30))
        network['routes'][piltover_url(1)] = FakeResponse(429)
        result = run(app, 'refresh')
        assert result.exit_code == 0
        lines = result.output.splitlines()
        assert lines[0].startswith('dotgg: 20 cards')
        assert lines[1] == ('piltover: FAILED: piltoverarchive.com answered 429: stopped without '
                            'retrying. The previous snapshot is kept (fetched '
                            '2026-11-26T05:30:00+00:00).')
        assert (reference_dir / 'piltover.json').read_bytes() == before

    def test_every_source_failing_exits_1(self, app, reference_dir, network):
        network['routes'][DOTGG_URL] = FakeResponse(503)
        network['routes'][piltover_url(1)] = FakeResponse(200, '<html></html>')
        result = run(app, 'refresh')
        assert result.exit_code == 1
        assert result.output.splitlines() == [
            'dotgg: FAILED: api.dotgg.gg answered 503: stopped without retrying. '
            'No previous snapshot.',
            'piltover: FAILED: page 1 of piltoverarchive.com is not in the expected format. '
            'No previous snapshot.',
        ]
        assert not reference_dir.exists() or not any(reference_dir.iterdir())

    def test_a_snapshot_that_cannot_be_written_fails_that_source(self, app, reference_dir,
                                                                 network, monkeypatch):
        real_write = ref.write_snapshot

        def write(name, parsed, root=None, now=None):
            if name == 'dotgg':
                raise PermissionError('denied: /secret/path')
            return real_write(name, parsed, root, now)

        monkeypatch.setattr(ref, 'write_snapshot', write)
        result = run(app, 'refresh')
        assert result.exit_code == 0
        assert result.output.splitlines()[0] == (
            'dotgg: FAILED: the snapshot could not be written (PermissionError). '
            'No previous snapshot.')
        assert result.output.splitlines()[1].startswith('piltover: 12 cards')

    def test_the_page_limit_note(self, app, reference_dir, network, monkeypatch):
        monkeypatch.setattr(ref, 'PILTOVER_MAX_PAGES', 2)
        network['routes'].update(piltover_routes(pages=3))
        result = run(app, 'refresh', '--source', 'piltover')
        assert result.exit_code == 0
        assert result.output.splitlines() == [
            'piltover: 12 cards, 16 dropped (duplicate 12, promo 4); stopped at the page '
            'limit (2 pages); written to ' + str(reference_dir / 'piltover.json')]
        assert len(network['sessions'][0].urls) == 3     # robots.txt and two pages

    def test_an_unknown_source_is_a_usage_error(self, app, reference_dir, network):
        result = run(app, 'refresh', '--source', 'riftdb')
        assert result.exit_code == 2
        assert network['sessions'] == []


class TestStatus:
    def test_missing(self, app, reference_dir):
        result = run(app, 'status')
        assert result.exit_code == 0
        assert result.output.splitlines() == ['dotgg: missing', 'piltover: missing']

    def test_fresh_and_stale(self, app, reference_dir, frozen_clock):
        old_snapshot(reference_dir, 'dotgg', datetime(2029, 12, 29, 12, 0))
        old_snapshot(reference_dir, 'piltover', datetime(2029, 11, 1, 12, 0))
        result = run(app, 'status')
        assert result.exit_code == 0
        assert result.output.splitlines() == [
            'dotgg: fetched 2029-12-29T12:00:00+00:00, 20 cards, 3 days old',
            'piltover: fetched 2029-11-01T12:00:00+00:00, 20 cards, 61 days old, STALE',
        ]

    def test_a_corrupt_file_reads_as_missing(self, app, reference_dir):
        reference_dir.mkdir()
        (reference_dir / 'dotgg.json').write_text('{', encoding='utf-8')
        assert run(app, 'status').output.splitlines()[0] == 'dotgg: missing'

    def test_status_makes_no_request(self, app, reference_dir, network):
        run(app, 'status')
        assert network['sessions'] == []
