"""F5-n S1: the example CSV of the collection import wizard is accepted by the importer.

`tests/fixtures/collection_import_example.csv` is byte-identical to the file the wizard saves
(`frontend/src/collection/importExample.ts`, checked by `ImportWizard.test.tsx`).
"""
from pathlib import Path

import pytest

from app import db
from app.models import RbCard, RbSet
from app.services.collection_export import BOM, RBAPP_HEADER
from tests.import_helpers import PREVIEW

EXAMPLE = Path(__file__).parent / 'fixtures' / 'collection_import_example.csv'

# The live OGN cards the example names (owner's read-only check 2026-12-02).
_CARDS = [
    ('66', 'Ahri, Alluring', 'Champion Unit', 'Rare'),
    ('35', 'Vayne, Hunter', 'Champion Unit', 'Rare'),
    ('30', 'Jinx, Demolitionist', 'Champion Unit', 'Rare'),
    ('251', 'Loose Cannon', 'Legend', 'Rare'),
    ('4', 'Cleave', 'Spell', 'Common'),
    ('7', 'Fury Rune', 'Basic Rune', 'Common'),
]


def example_text():
    return EXAMPLE.read_bytes().decode('utf-8')


@pytest.fixture
def api(app, authenticated_client, frozen_clock):
    with app.app_context():
        db.session.add(RbSet(rbset_id='OGN', rbset_name='Origins'))
        db.session.add_all([
            RbCard(rbcar_rbset_id='OGN', rbcar_id=card_id, rbcar_name=name, rbcar_type=type_,
                   rbcar_domain='Fury', rbcar_rarity=rarity)
            for card_id, name, type_, rarity in _CARDS])
        db.session.commit()
    return authenticated_client


def test_the_file_starts_like_the_export():
    text = example_text()
    assert text.startswith(BOM)
    lines = text[len(BOM):].split('\n')
    assert lines[0] == ','.join(RBAPP_HEADER)
    assert lines[-1] == '' and len(lines) == 8  # header, 6 rows, final newline
    assert '\r' not in text


def test_every_row_is_ok_in_the_preview(api):
    response = api.post(PREVIEW, json={'text': example_text()})
    assert response.status_code == 200, response.get_data(as_text=True)
    data = response.get_json()['data']
    assert data['format'] == 'rbapp'
    assert data['summary'] == {'total': 6, 'ok': 6, 'warning': 0, 'error': 0, 'printings': 6}
    rows = {(r['card_id']): r for r in data['rows']}
    assert [r['reason_codes'] for r in data['rows']] == [[]] * 6
    assert rows['66']['purchase_price'] == 12.5
    assert rows['30']['selling'] is True and rows['30']['sell_qty'] == 1
    assert rows['30']['sell_price'] == 8.0 and rows['30']['language'] == 'Spanish'
    assert rows['4']['foil'] is True and rows['4']['qty'] == 3
    assert rows['7']['qty'] == 12 and rows['7']['condition'] is None
