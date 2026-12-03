"""Owner request 2026-12-02: the collection import detects whether the separator is `,` or `;`.

Excel with Spanish regional settings saves a CSV with `;` between the cells and a decimal comma
(`12,50`). The delimiter is chosen from the header line; every data row uses the same one. Every
file below is built from the wizard's example (`tests/fixtures/collection_import_example.csv`).
"""
import csv
import io
from decimal import Decimal

import pytest

from app import db
from app.models import RbCard, RbCollection, RbImportPreview, RbSet
from app.services.collection_export import BOM
from tests.import_helpers import COMMIT, PREVIEW
from tests.test_collection_import_example import _CARDS, example_text

# A catalog card whose name holds both separators, to prove quoted cells are kept whole.
ODD = ('99', 'Odd; Name, Here', 'Spell', 'Common')


@pytest.fixture
def api(app, authenticated_client, frozen_clock):
    with app.app_context():
        db.session.add(RbSet(rbset_id='OGN', rbset_name='Origins'))
        db.session.add_all([
            RbCard(rbcar_rbset_id='OGN', rbcar_id=card_id, rbcar_name=name, rbcar_type=type_,
                   rbcar_domain='Fury', rbcar_rarity=rarity)
            for card_id, name, type_, rarity in [*_CARDS, ODD]])
        db.session.commit()
    return authenticated_client


def example_rows():
    """The example's rows as cells, header first (BOM removed)."""
    return list(csv.reader(io.StringIO(example_text()[len(BOM):], newline='')))


def decimal_comma(rows):
    """The prices written the Spanish way: `12.50` -> `12,50`."""
    return [[cell.replace('.', ',') if cell[:1].isdigit() else cell for cell in cells]
            for cells in rows]


def write(rows, delimiter=';', terminator='\r\n', bom=False, quoting=csv.QUOTE_MINIMAL):
    """What a spreadsheet saves: `;` quotes only the cells holding `;`, `"` or a line break."""
    buffer = io.StringIO()
    csv.writer(buffer, delimiter=delimiter, lineterminator=terminator,
               quoting=quoting).writerows(rows)
    return (BOM if bom else '') + buffer.getvalue()


def preview(api, text):
    response = api.post(PREVIEW, json={'text': text})
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()['data']


def statuses(data):
    return [(r['line'], r['card_id'], r['status'], r['reason_codes']) for r in data['rows']]


ALL_OK = [(2, '66', 'ok', []), (3, '35', 'ok', []), (4, '30', 'ok', []), (5, '251', 'ok', []),
          (6, '4', 'ok', []), (7, '7', 'ok', [])]


class TestSemicolonFile:
    @pytest.mark.parametrize('bom', [True, False])
    @pytest.mark.parametrize('terminator', ['\r\n', '\n'])
    def test_the_example_saved_by_a_spanish_excel_is_all_ok(self, api, bom, terminator):
        text = write(decimal_comma(example_rows()), terminator=terminator, bom=bom)
        assert text.lstrip(BOM).startswith('set_id;card_id;name;foil;qty;')
        assert 'OGN;66;Ahri, Alluring;N;1;NM;English;12,50;N;0;' + terminator in text
        data = preview(api, text)
        assert data['format'] == 'rbapp'
        assert statuses(data) == ALL_OK
        assert data['summary'] == {'total': 6, 'ok': 6, 'warning': 0, 'error': 0, 'skipped': 0,
                                   'will_load': 6, 'printings': 6}
        rows = {r['card_id']: r for r in data['rows']}
        assert rows['66']['purchase_price'] == 12.5
        assert rows['251']['purchase_price'] == 4.0
        assert rows['30']['sell_price'] == 8.0 and rows['30']['selling'] is True
        assert rows['30']['language'] == 'Spanish' and rows['30']['condition'] == 'EX'
        assert rows['4']['foil'] is True and rows['4']['qty'] == 3
        assert rows['7']['qty'] == 12 and rows['7']['condition'] is None

    def test_every_cell_quoted_is_read_too(self, api):
        text = write(decimal_comma(example_rows()), quoting=csv.QUOTE_ALL, bom=True)
        assert text.startswith(BOM + '"set_id";"card_id";')
        assert statuses(preview(api, text)) == ALL_OK

    def test_quoted_names_holding_a_semicolon_and_a_comma_stay_one_cell(self, api):
        rows = decimal_comma(example_rows())
        rows.append(['OGN', '99', 'Odd; Name, Here', 'N', '2', 'NM', 'English', '1,5', 'Y', '1',
                     '3,25'])
        text = write(rows)
        assert 'OGN;99;"Odd; Name, Here";N;2;' in text
        data = preview(api, text)
        assert statuses(data) == [*ALL_OK, (8, '99', 'ok', [])]
        odd = data['rows'][-1]
        assert (odd['qty'], odd['purchase_price'], odd['selling'], odd['sell_qty'],
                odd['sell_price']) == (2, 1.5, True, 1, 3.25)

    def test_a_changed_name_warns_on_its_row_only(self, api):
        rows = decimal_comma(example_rows())
        assert rows[1][2] == 'Ahri, Alluring'
        rows[1][2] = 'Ari, Alluring'
        data = preview(api, write(rows, bom=True))
        assert statuses(data) == [(2, '66', 'warning', ['name_mismatch']), *ALL_OK[1:]]
        assert data['summary'] == {'total': 6, 'ok': 5, 'warning': 1, 'error': 0, 'skipped': 0,
                                   'will_load': 5, 'printings': 5}
        assert data['rows'][0]['purchase_price'] == 12.5

    def test_a_point_decimal_is_still_read(self, api):
        """A `;` file whose prices kept the point (a text editor) reads the same values."""
        data = preview(api, write(example_rows()))
        assert statuses(data) == ALL_OK
        assert data['rows'][0]['purchase_price'] == 12.5

    def test_the_commit_stores_what_the_preview_read(self, app, api):
        rows = decimal_comma(example_rows())
        rows.append(['OGN', '99', 'Odd; Name, Here', 'N', '2', 'NM', 'English', '1,5', 'Y', '1',
                     '3,25'])
        preview_id = preview(api, write(rows, bom=True))['preview_id']
        response = api.post(COMMIT, json={'preview_id': preview_id, 'mode': 'add'})
        assert response.status_code == 200, response.get_data(as_text=True)
        data = response.get_json()['data']
        assert {k: data[k] for k in ('created', 'merged', 'replaced', 'skipped')} == {
            'created': 7, 'merged': 0, 'replaced': 0, 'skipped': 0}
        with app.app_context():
            stored = {r.rbcol_rbcar_id: r for r in RbCollection.query.filter_by(
                rbcol_user='testuser')}
            assert stored['66'].rbcol_purchase_price == Decimal('12.50')
            assert stored['30'].rbcol_sell_price == Decimal('8.00')
            assert stored['30'].rbcol_selling == 'Y' and stored['30'].rbcol_sell_qty == 1
            assert (stored['99'].rbcol_quantity, stored['99'].rbcol_purchase_price,
                    stored['99'].rbcol_sell_price) == (2, Decimal('1.50'), Decimal('3.25'))
            assert stored['4'].rbcol_foil == 'S' and stored['7'].rbcol_quantity == 12


class TestDecimalComma:
    """`_price` reads `,` as the decimal point in any file (F3-e rule, unchanged); more than two
    decimals are rounded half up to cents, and a thousands separator is never guessed."""

    def _price_of(self, api, value, delimiter):
        rows = example_rows()[:2]
        rows[1][7] = value
        data = preview(api, write(rows, delimiter=delimiter))
        found = data['rows'][0]
        return found['status'], found['reason_codes'], found['purchase_price']

    @pytest.mark.parametrize('value, expected', [
        ('12,50', ('ok', [], 12.5)),
        ('12,5', ('ok', [], 12.5)),
        ('0,99', ('ok', [], 0.99)),
        ('12.50', ('ok', [], 12.5)),
        ('1,234', ('ok', [], 1.23)),
        ('1,235', ('ok', [], 1.24)),
        ('1.234,50', ('error', ['invalid_price'], None)),
        ('12,5,0', ('error', ['invalid_price'], None)),
        ('-1,00', ('error', ['invalid_price'], None)),
        ('999999,99', ('ok', [], 999999.99)),
        ('1000000,00', ('error', ['invalid_price'], None)),
    ])
    def test_semicolon_file(self, api, value, expected):
        assert self._price_of(api, value, ';') == expected

    @pytest.mark.parametrize('value, expected', [
        ('12,50', ('ok', [], 12.5)),
        ('1,234', ('ok', [], 1.23)),
        ('1.234,50', ('error', ['invalid_price'], None)),
    ])
    def test_comma_file_with_a_quoted_decimal_comma_is_unchanged(self, api, value, expected):
        text = write(example_rows()[:1] + [example_rows()[1][:7] + [value] +
                                           example_rows()[1][8:]], delimiter=',')
        assert f'"{value}"' in text
        assert self._price_of(api, value, ',') == expected


class TestHeaderDetection:
    def test_the_pristine_comma_example_is_still_all_ok(self, api):
        data = preview(api, example_text())
        assert statuses(data) == ALL_OK

    @pytest.mark.parametrize('joiner', ['\t', '|', ' '])
    def test_a_header_with_neither_separator_is_unknown(self, api, joiner):
        rows = example_rows()
        text = joiner.join(rows[0]) + '\n' + write(rows[1:], delimiter=',', terminator='\n')
        response = api.post(PREVIEW, json={'text': text})
        assert response.status_code == 400
        assert response.get_json()['code'] == 'import_format_unknown'
        assert RbImportPreview.query.count() == 0

    @pytest.mark.parametrize('delimiter', [',', ';'])
    def test_a_header_missing_a_column_is_unknown(self, api, delimiter):
        rows = [cells[:-1] for cells in example_rows()]
        response = api.post(PREVIEW, json={'text': write(rows, delimiter=delimiter)})
        assert response.status_code == 400
        assert response.get_json()['code'] == 'import_format_unknown'

    def test_a_quoted_extra_column_holding_semicolons_keeps_the_comma(self, api):
        rows = [cells + ['x'] for cells in example_rows()]
        rows[0][-1] = 'note; a; b; c; d; e; f; g; h; i; j; k; l'
        text = write(rows, delimiter=',', bom=True)
        assert text.count(';') > text.splitlines()[0].count(',')
        assert statuses(preview(api, text)) == ALL_OK

    def test_a_blank_first_line_is_still_unknown(self, api):
        """Previous behaviour, kept: the header is the first line of the file."""
        response = api.post(PREVIEW, json={'text': '\n' + example_text()[len(BOM):]})
        assert response.status_code == 400
        assert response.get_json()['code'] == 'import_format_unknown'


class TestMixedFiles:
    """Every data row is read with the header's separator: a mixed file shows errors, never a
    silent misreading and never a crash."""

    def test_comma_header_semicolon_rows(self, api):
        rows = decimal_comma(example_rows())
        text = write(rows[:1], delimiter=',') + write(rows[1:], delimiter=';')
        data = preview(api, text)
        assert [r['status'] for r in data['rows']] == ['error'] * 6
        assert all('card_not_found' in r['reason_codes'] for r in data['rows'])

    def test_semicolon_header_comma_rows(self, api):
        rows = example_rows()
        text = write(rows[:1], delimiter=';') + write(rows[1:], delimiter=',')
        data = preview(api, text)
        assert [r['status'] for r in data['rows']] == ['error'] * 6
        assert all('card_not_found' in r['reason_codes'] for r in data['rows'])


class TestOneCellRescue:
    """PR #190's rescue, with the file's own separator: a data row read as one cell that is itself
    a line of that separator is split again. Only one-cell rows are touched, so a name holding the
    separator inside a normal row is never split."""

    @staticmethod
    def _as_one_cell(line):
        return '"' + line.replace('"', '""') + '"'

    def test_a_semicolon_row_saved_as_one_quoted_cell_is_split(self, api):
        rows = decimal_comma(example_rows())
        rows.append(['OGN', '99', 'Odd; Name, Here', 'N', '2', '', '', '1,5', 'N', '0', ''])
        lines = write(rows, terminator='\n').rstrip('\n').split('\n')
        assert lines[-1] == 'OGN;99;"Odd; Name, Here";N;2;;;1,5;N;0;'
        lines[-1] = self._as_one_cell(lines[-1])
        lines[1] = self._as_one_cell(lines[1])
        data = preview(api, '\r\n'.join(lines) + '\r\n')
        assert statuses(data) == [*ALL_OK, (8, '99', 'ok', [])]
        assert data['rows'][-1]['purchase_price'] == 1.5

    def test_a_one_cell_row_without_the_separator_stays_an_error(self, api):
        lines = write(decimal_comma(example_rows()), terminator='\n').rstrip('\n').split('\n')
        text = '\n'.join([lines[0], 'OGN', '"OGN 66 Ahri, Alluring"', *lines[2:]]) + '\n'
        data = preview(api, text)
        assert [(r['line'], r['status']) for r in data['rows']][:2] == [(2, 'error'), (3, 'error')]
        assert data['summary']['ok'] == 5

    def test_the_comma_rescue_still_works_in_a_comma_file(self, api):
        lines = example_text()[len(BOM):].rstrip('\n').split('\n')
        lines[1] = self._as_one_cell(lines[1])
        assert statuses(preview(api, '\n'.join(lines) + '\n')) == ALL_OK
