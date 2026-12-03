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
    assert data['summary'] == {'total': 6, 'ok': 6, 'warning': 0, 'error': 0, 'skipped': 0,
                               'will_load': 6, 'printings': 6}
    rows = {(r['card_id']): r for r in data['rows']}
    assert [r['reason_codes'] for r in data['rows']] == [[]] * 6
    assert rows['66']['purchase_price'] == 12.5
    assert rows['30']['selling'] is True and rows['30']['sell_qty'] == 1
    assert rows['30']['sell_price'] == 8.0 and rows['30']['language'] == 'Spanish'
    assert rows['4']['foil'] is True and rows['4']['qty'] == 3
    assert rows['7']['qty'] == 12 and rows['7']['condition'] is None


# Owner feedback 2026-12-02: the example with only `Ahri` changed to `Ari` showed three rows
# wrong (Ahri, Vayne, Jinx: the rows whose name has a comma). The file had gone through a
# spreadsheet. Each case below is the example with that one edit, saved back the way a tool does.

def _edited_lines():
    """The example's lines (header first) with only the first name changed."""
    text = example_text()[len(BOM):]
    assert text.count('"Ahri, Alluring"') == 1
    return text.replace('"Ahri, Alluring"', '"Ari, Alluring"').rstrip('\n').split('\n')


def _one_column_sheet(lines):
    """Excel with `;` as the list separator (Spanish regional settings) opens the comma file as
    one column: every line is one text cell. Saving writes each cell back and quotes the ones
    that hold a `"` (doubling it); the other lines are written unchanged."""
    return ['"' + line.replace('"', '""') + '"' if '"' in line else line for line in lines]


_EDITED = {
    # A text editor: only the name changes.
    'editor': lambda: '\n'.join(_edited_lines()) + '\n',
    'editor_crlf_no_bom': lambda: '\r\n'.join(_edited_lines()) + '\r\n',
    'editor_trailing_spaces': lambda: '\n'.join(line + '  ' for line in _edited_lines()) + '\n',
    # Excel with `,` as the list separator: columns split, minimal quoting, CRLF, numbers as
    # Excel shows them (12.50 -> 12.5, 8.00 -> 8, 4.00 -> 4).
    'excel_comma_utf8_bom': lambda: BOM + '\r\n'.join(
        line.replace('12.50', '12.5').replace('8.00', '8').replace('4.00', '4')
        for line in _edited_lines()) + '\r\n',
    # Excel with `;` as the list separator, saved as "CSV UTF-8" (BOM) or plain CSV (no BOM).
    'excel_one_column_utf8_bom': lambda: BOM + '\r\n'.join(
        _one_column_sheet(_edited_lines())) + '\r\n',
    'excel_one_column_no_bom': lambda: '\r\n'.join(_one_column_sheet(_edited_lines())) + '\r\n',
}


@pytest.mark.parametrize('shape', sorted(_EDITED))
def test_a_changed_name_warns_on_its_row_only(api, shape):
    response = api.post(PREVIEW, json={'text': _EDITED[shape]()})
    assert response.status_code == 200, response.get_data(as_text=True)
    data = response.get_json()['data']
    per_row = [(r['line'], r['card_id'], r['status'], r['reason_codes']) for r in data['rows']]
    assert per_row == [
        (2, '66', 'warning', ['name_mismatch']),
        (3, '35', 'ok', []),
        (4, '30', 'ok', []),
        (5, '251', 'ok', []),
        (6, '4', 'ok', []),
        (7, '7', 'ok', []),
    ]
    assert data['summary'] == {'total': 6, 'ok': 5, 'warning': 1, 'error': 0, 'skipped': 0,
                               'will_load': 5, 'printings': 5}
    rows = {r['card_id']: r for r in data['rows']}
    assert rows['66']['purchase_price'] == 12.5 and rows['66']['qty'] == 1
    assert rows['30']['selling'] is True and rows['30']['sell_price'] == 8.0
    assert rows['30']['language'] == 'Spanish' and rows['30']['condition'] == 'EX'


def test_the_unedited_example_saved_as_one_column_is_all_ok(api):
    """Without any edit the one-column spreadsheet copy failed on the three comma names too."""
    lines = example_text()[len(BOM):].rstrip('\n').split('\n')
    text = BOM + '\r\n'.join(_one_column_sheet(lines)) + '\r\n'
    data = api.post(PREVIEW, json={'text': text}).get_json()['data']
    assert data['summary'] == {'total': 6, 'ok': 6, 'warning': 0, 'error': 0, 'skipped': 0,
                               'will_load': 6, 'printings': 6}


def test_a_single_cell_row_that_is_not_a_line_stays_an_error(api):
    lines = example_text()[len(BOM):].rstrip('\n').split('\n')
    text = '\n'.join([lines[0], 'OGN', '"OGN 66 Ahri"', *lines[2:]]) + '\n'
    data = api.post(PREVIEW, json={'text': text}).get_json()['data']
    assert [(r['line'], r['status']) for r in data['rows']][:2] == [(2, 'error'), (3, 'error')]
    assert data['summary']['ok'] == 5
