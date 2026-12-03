"""Owner request 2026-12-03: only OK rows load; the result file says per row CHARGED S/N with a
suggestion (similar id, similar name), and a re-upload skips the rows already loaded.
"""
import csv
import io

import pytest
from sqlalchemy import event

from app import db
from app.models import RbCard, RbCollection, RbImportPreview, RbSet
from app.services.collection_export import BOM
from tests.import_helpers import COMMIT, HEADER, PREVIEW, make_csv, row

RESULT_HEADER = ('set_id,card_id,name,foil,qty,condition,language,purchase_price,selling,'
                 'sell_qty,sell_price,charged,similar_id,similar_name,reason')

# OGN: the live names the owner tested with, plus printings to pin the tie-breaking.
_OGN = [
    ('66', 'Ahri, Alluring', 'Champion Unit', 'Rare'),
    ('35', 'Vayne, Hunter', 'Champion Unit', 'Rare'),
    ('4', 'Cleave', 'Spell', 'Common'),
    ('300', 'Garen, Rugged', 'Unit', 'Showcase'),
    ('12a', 'Garen, Rugged', 'Unit', 'Rare'),
    ('45s', 'Garen, Rugged', 'Unit', 'Showcase'),
    ('45', 'Garen, Rugged', 'Unit', 'Rare'),
    ('20s', 'Lux, Bright', 'Unit', 'Showcase'),
    ('20a', 'Lux, Bright', 'Unit', 'Rare'),
]
_SFD = [
    ('5', 'Ahri, Alluring', 'Champion Unit', 'Rare'),
    ('10', 'Delta Gear', 'Gear', 'Epic'),
]


@pytest.fixture
def api(app, authenticated_client, frozen_clock):
    with app.app_context():
        db.session.add_all([RbSet(rbset_id='OGN', rbset_name='Origins'),
                            RbSet(rbset_id='SFD', rbset_name='Spiritforged')])
        db.session.add_all([
            RbCard(rbcar_rbset_id=set_id, rbcar_id=card_id, rbcar_name=name, rbcar_type=type_,
                   rbcar_domain='Fury', rbcar_rarity=rarity)
            for set_id, cards in (('OGN', _OGN), ('SFD', _SFD))
            for card_id, name, type_, rarity in cards])
        db.session.commit()
    return authenticated_client


def preview(api, text):
    response = api.post(PREVIEW, json={'text': text})
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()['data']


def commit(api, preview_id, mode='add'):
    response = api.post(COMMIT, json={'preview_id': preview_id, 'mode': mode})
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()['data']


def ahri(**cells):
    return row(**{'set_id': 'OGN', 'card_id': '66', 'name': 'Ahri, Alluring', **cells})


def vayne(**cells):
    return row(**{'set_id': 'OGN', 'card_id': '35', 'name': 'Vayne, Hunter', **cells})


def mine():
    db.session.expire_all()
    return sorted((r.rbcol_rbset_id, r.rbcol_rbcar_id, r.rbcol_foil, r.rbcol_quantity,
                   r.rbcol_condition)
                  for r in RbCollection.query.filter_by(rbcol_user='testuser'))


def result_rows(data):
    """The result file as `(header line, rows as dicts)`; checks the BOM and the line ends."""
    text = data['result_file']['text']
    assert text.startswith(BOM) and '\r' not in text
    lines = text[len(BOM):].split('\n')
    assert lines[-1] == ''
    rows = list(csv.DictReader(io.StringIO(text[len(BOM):], newline='')))
    return lines[0], rows


def as_csv(rows, header):
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator='\n')
    writer.writerow(header)
    writer.writerows(rows)
    return BOM + buffer.getvalue()


# A file that mixes every kind of row.
MIXED = [
    ahri(qty='2', condition='NM'),                              # line 2: ok
    row(set_id='OGN', card_id='66', name='Ari, Alluring'),      # line 3: name_mismatch
    row(set_id='OGN', card_id='999', name='Vayne, Hunter'),     # line 4: card_not_found
    row(set_id='ZZZ', card_id='1', name='Ahri, Alluring'),      # line 5: unknown set
    vayne(qty='0'),                                             # line 6: invalid_qty
    ahri(qty='2', condition='NM'),                              # line 7: duplicate_row
    vayne(condition='mint'),                                    # line 8: unknown_condition
    row(set_id='OGN', card_id='4', name='Cleave', foil='S', qty='3'),  # line 9: ok
]


class TestOnlyOkRowsLoad:
    def test_the_preview_says_what_will_load(self, api):
        data = preview(api, make_csv(MIXED))
        assert [(r['line'], r['status'], r['reason_codes']) for r in data['rows']] == [
            (2, 'ok', []), (3, 'warning', ['name_mismatch']), (4, 'error', ['card_not_found']),
            (5, 'error', ['card_not_found']), (6, 'error', ['invalid_qty']),
            (7, 'warning', ['duplicate_row']), (8, 'warning', ['unknown_condition']),
            (9, 'ok', [])]
        assert data['summary'] == {'total': 8, 'ok': 2, 'warning': 3, 'error': 3, 'skipped': 0,
                                   'will_load': 2, 'printings': 2}

    def test_warning_and_error_rows_never_reach_the_collection(self, api):
        data = commit(api, preview(api, make_csv(MIXED))['preview_id'])
        assert mine() == [('OGN', '4', 'S', 3, None), ('OGN', '66', 'N', 2, 'NM')]
        assert {k: data[k] for k in ('created', 'merged', 'replaced', 'skipped', 'charged',
                                     'not_charged', 'already_charged')} == {
            'created': 2, 'merged': 0, 'replaced': 0, 'skipped': 6, 'charged': 2,
            'not_charged': 6, 'already_charged': 0}
        assert [(r['line'], r['charged']) for r in data['rows']] == [
            (2, 'S'), (3, 'N'), (4, 'N'), (5, 'N'), (6, 'N'), (7, 'N'), (8, 'N'), (9, 'S')]

    def test_a_file_without_ok_rows_loads_nothing_and_says_so(self, api):
        pid = preview(api, make_csv([MIXED[1], MIXED[2]]))['preview_id']
        data = commit(api, pid)
        assert (data['charged'], data['not_charged'], data['created'], data['skipped']) == (
            0, 2, 0, 2)
        assert mine() == []
        db.session.expire_all()
        assert db.session.get(RbImportPreview, pid) is None
        _, rows = result_rows(data)
        assert [r['charged'] for r in rows] == ['N', 'N']

    def test_replace_deletes_only_the_printings_of_loaded_rows(self, app, api):
        with app.app_context():
            db.session.add_all([
                RbCollection(rbcol_user='testuser', rbcol_rbset_id='OGN', rbcol_rbcar_id='66',
                             rbcol_foil='N', rbcol_quantity=5, rbcol_selling='N',
                             rbcol_sell_qty=0),
                RbCollection(rbcol_user='testuser', rbcol_rbset_id='OGN', rbcol_rbcar_id='35',
                             rbcol_foil='N', rbcol_quantity=7, rbcol_selling='N',
                             rbcol_sell_qty=0)])
            db.session.commit()
        # OGN-66 N loads; OGN-35 N appears only in rows that do not load (warning, error).
        text = make_csv([ahri(qty='1'), vayne(condition='mint'), vayne(qty='0')])
        data = commit(api, preview(api, text)['preview_id'], 'replace')
        assert (data['replaced'], data['charged'], data['not_charged']) == (1, 1, 2)
        assert mine() == [('OGN', '35', 'N', 7, None), ('OGN', '66', 'N', 1, None)]

    def test_the_replace_count_of_the_preview_is_the_loaded_printings_only(self, api):
        text = make_csv([ahri(), vayne(condition='mint'), ahri(foil='S', qty='0')])
        assert preview(api, text)['summary']['printings'] == 1


class TestResultFile:
    def test_header_rows_and_cells_as_written(self, api):
        data = commit(api, preview(api, make_csv(MIXED))['preview_id'])
        assert data['result_file']['name'].startswith('rbapp_import_result_')
        assert data['result_file']['name'].endswith('.csv')
        header, rows = result_rows(data)
        assert header == RESULT_HEADER
        assert len(rows) == len(MIXED)
        assert list(rows[0].values()) == [
            'OGN', '66', 'Ahri, Alluring', 'N', '2', 'NM', '', '', '', '', '', 'S', '', '', '']
        assert [(r['card_id'], r['charged'], r['similar_id'], r['similar_name'], r['reason'])
                for r in rows] == [
            ('66', 'S', '', '', ''),
            ('66', 'N', '', 'Ahri, Alluring', 'name_mismatch'),
            ('999', 'N', '35', 'Vayne, Hunter', 'card_not_found'),
            ('1', 'N', '', '', 'card_not_found'),
            ('35', 'N', '', '', 'invalid_qty'),
            ('66', 'N', '', '', 'duplicate_row'),
            ('35', 'N', '', '', 'unknown_condition'),
            ('4', 'S', '', '', ''),
        ]
        assert rows[4]['qty'] == '0' and rows[6]['condition'] == 'mint'
        assert rows[3]['set_id'] == 'ZZZ'

    def test_the_compact_rows_carry_the_same_suggestions(self, api):
        data = commit(api, preview(api, make_csv(MIXED))['preview_id'])
        assert data['rows'][2] == {'line': 4, 'charged': 'N', 'reason_codes': ['card_not_found'],
                                   'similar_id': '35', 'similar_name': 'Vayne, Hunter'}

    def test_several_reasons_are_joined_with_a_semicolon(self, api):
        data = commit(api, preview(api, make_csv([vayne(qty='0', purchase_price='x')]))[
            'preview_id'])
        assert result_rows(data)[1][0]['reason'] == 'invalid_qty;invalid_price'

    def test_formula_like_cells_get_a_leading_apostrophe(self, api):
        text = make_csv([row(set_id='OGN', card_id='999', name='=HYPERLINK("x")',
                             language='+1', purchase_price='-1', condition='@x')])
        data = commit(api, preview(api, text)['preview_id'])
        raw = data['result_file']['text']
        assert '"\'=HYPERLINK(""x"")"' in raw
        cells = result_rows(data)[1][0]
        assert (cells['name'], cells['language'], cells['purchase_price'], cells['condition']) == (
            '\'=HYPERLINK("x")', "'+1", "'-1", "'@x")

    def test_a_semicolon_file_gets_a_comma_result_with_its_values(self, api):
        buffer = io.StringIO()
        writer = csv.writer(buffer, delimiter=';', lineterminator='\r\n')
        writer.writerow(HEADER)
        writer.writerow(ahri(purchase_price='12,50'))
        writer.writerow(row(set_id='OGN', card_id='66', name='Ari, Alluring'))
        data = commit(api, preview(api, buffer.getvalue())['preview_id'])
        header, rows = result_rows(data)
        assert header == RESULT_HEADER
        assert [(r['name'], r['purchase_price'], r['charged']) for r in rows] == [
            ('Ahri, Alluring', '12,50', 'S'), ('Ari, Alluring', '', 'N')]
        assert mine() == [('OGN', '66', 'N', 1, None)]


    def test_a_preview_stored_before_this_change_still_commits(self, app, api):
        """A preview made by the previous code (deploy within its 30 minutes) has no cells."""
        pid = preview(api, make_csv([ahri(), vayne(condition='mint')]))['preview_id']
        with app.app_context():
            stored = db.session.get(RbImportPreview, pid)
            stored.rbimp_rows = [{k: v for k, v in r.items()
                                  if k not in ('cells', 'similar_id', 'similar_name')}
                                 for r in stored.rbimp_rows]
            db.session.commit()
        data = commit(api, pid)
        assert (data['charged'], data['not_charged']) == (1, 1)
        _, rows = result_rows(data)
        assert [(r['set_id'], r['charged'], r['reason']) for r in rows] == [
            ('', 'S', ''), ('', 'N', 'unknown_condition')]


class TestSuggestions:
    def suggestion(self, api, *cells):
        rows = preview(api, make_csv(list(cells)))['rows']
        return [(r['similar_id'], r['similar_name']) for r in rows]

    def test_a_name_typo_on_the_right_code_names_the_catalog_card(self, api):
        """Owner's file: `Ari, Alluring` on OGN-66: the id is right, the name is proposed."""
        assert self.suggestion(api, row(set_id='OGN', card_id='66', name='Ari, Alluring')) == [
            ('', 'Ahri, Alluring')]

    def test_a_name_typo_on_an_unknown_code_proposes_the_id_and_its_catalog_name(self, api):
        """Decision Q1 (b): one round of fixing: both the id and the right name are given."""
        assert self.suggestion(api, row(set_id='OGN', card_id='999', name='Ari, Alluring')) == [
            ('66', 'Ahri, Alluring')]

    def test_a_code_of_another_card_shows_what_it_is_and_proposes_the_named_card(self, api):
        assert self.suggestion(api, row(set_id='OGN', card_id='4', name='Ari, Alluring')) == [
            ('66', 'Cleave')]

    def test_an_empty_name_on_an_existing_code_gives_its_catalog_name(self, api):
        """Decision Q2 (b)."""
        found = preview(api, make_csv([row(set_id='OGN', card_id='66', name='')]))['rows'][0]
        assert (found['status'], found['reason_codes']) == ('warning', ['name_mismatch'])
        assert (found['similar_id'], found['similar_name']) == ('', 'Ahri, Alluring')

    def test_an_empty_name_on_an_unknown_code_gives_nothing(self, api):
        assert self.suggestion(api, row(set_id='OGN', card_id='999', name='')) == [('', '')]

    def test_an_unknown_set_gives_nothing(self, api):
        assert self.suggestion(api, row(set_id='ZZZ', card_id='66', name='Ahri, Alluring')) == [
            ('', '')]

    def test_only_the_written_set_is_searched(self, api):
        assert self.suggestion(api, row(set_id='SFD', card_id='999', name='Ari, Alluring'),
                               row(set_id='OGN', card_id='999', name='Delta Gear')) == [
            ('5', 'Ahri, Alluring'), ('', '')]

    def test_a_name_far_from_every_card_gives_no_id(self, api):
        assert self.suggestion(api, row(set_id='OGN', card_id='999', name='Zzyzx Qwop')) == [
            ('', '')]

    def test_ok_rows_and_rows_with_the_right_code_and_name_get_nothing(self, api):
        assert self.suggestion(api, ahri(), ahri(qty='0'), vayne(condition='mint')) == [
            ('', ''), ('', ''), ('', '')]

    def test_ties_prefer_the_plain_printing_with_the_lowest_number(self, api):
        assert self.suggestion(api, row(set_id='OGN', card_id='999', name='Garen Rugged')) == [
            ('45', 'Garen, Rugged')]

    def test_alt_printings_are_proposed_when_nothing_else_exists(self, api):
        assert self.suggestion(api, row(set_id='OGN', card_id='999', name='Lux, Bright')) == [
            ('20a', 'Lux, Bright')]

    def test_the_name_search_stops_after_its_cap(self, api, monkeypatch):
        from app.services import collection_import
        monkeypatch.setattr(collection_import, 'SUGGEST_MAX', 1)
        assert self.suggestion(api, row(set_id='OGN', card_id='999', name='Ari, Alluring'),
                               row(set_id='OGN', card_id='998', name='Ari, Alluring'),
                               row(set_id='OGN', card_id='997', name='Vane, Hunter'),
                               row(set_id='OGN', card_id='4', name='Vane, Hunter')) == [
            ('66', 'Ahri, Alluring'), ('66', 'Ahri, Alluring'), ('', ''), ('', 'Cleave')]

    def test_statements_do_not_grow_with_the_non_ok_rows(self, app, api):
        def count(rows):
            counted = []

            def before(conn, cursor, statement, params, context, executemany):
                counted.append(statement)

            event.listen(db.engine, 'before_cursor_execute', before)
            try:
                preview(api, make_csv(rows))
            finally:
                event.remove(db.engine, 'before_cursor_execute', before)
            return len(counted)

        one = count([ahri(), row(set_id='OGN', card_id='999', name='Ari, Alluring')])
        many = count([ahri()] + [row(set_id=s, card_id=str(900 + i), name=f'Ari {i}, Alluring')
                                 for i in range(60) for s in ('OGN', 'SFD')])
        assert many == one


class TestReUpload:
    def test_fixing_the_not_loaded_rows_and_uploading_the_whole_file_again(self, api):
        """The owner's flow: upload, read the result, fix the N rows, upload the result again."""
        text = make_csv([ahri(qty='2'), row(set_id='OGN', card_id='35', name='Vane, Hunter'),
                         row(set_id='OGN', card_id='999', name='Ari, Alluring', qty='3')])
        first = commit(api, preview(api, text)['preview_id'])
        assert (first['charged'], first['not_charged']) == (1, 2)
        assert mine() == [('OGN', '66', 'N', 2, None)]

        header, rows = result_rows(first)
        fixed = []
        for cells in rows:
            if cells['charged'] == 'N':
                cells['card_id'] = cells['similar_id'] or cells['card_id']
                cells['name'] = cells['similar_name'] or cells['name']
            fixed.append(list(cells.values()))
        again = preview(api, as_csv(fixed, header.split(',')))
        assert [(r['status'], r['reason_codes']) for r in again['rows']] == [
            ('skipped', ['already_charged']), ('ok', []), ('ok', [])]
        assert again['summary'] == {'total': 3, 'ok': 2, 'warning': 0, 'error': 0, 'skipped': 1,
                                    'will_load': 2, 'printings': 2}

        second = commit(api, again['preview_id'])
        assert (second['charged'], second['not_charged'], second['already_charged'],
                second['skipped']) == (2, 0, 1, 1)
        assert mine() == [('OGN', '35', 'N', 1, None), ('OGN', '66', 'N', 5, None)]
        assert [r['charged'] for r in result_rows(second)[1]] == ['S', 'S', 'S']
        assert result_rows(second)[1][0]['reason'] == 'already_charged'

        # The same file a third time loads nothing more.
        third = commit(api, preview(api, second['result_file']['text'])['preview_id'])
        assert (third['charged'], third['already_charged']) == (0, 3)
        assert mine() == [('OGN', '35', 'N', 1, None), ('OGN', '66', 'N', 5, None)]

    @pytest.mark.parametrize('cell', ['s', 'S', ' S '])
    def test_a_charged_cell_s_is_skipped_whatever_its_case(self, api, cell):
        text = as_csv([ahri() + [cell]], [*HEADER, 'charged'])
        found = preview(api, text)['rows'][0]
        assert (found['status'], found['reason_codes']) == ('skipped', ['already_charged'])
        assert (found['similar_id'], found['similar_name']) == ('', '')

    @pytest.mark.parametrize('cell', ['N', '', 'x'])
    def test_any_other_charged_cell_is_read_as_usual(self, api, cell):
        text = as_csv([ahri() + [cell]], [*HEADER, 'CHARGED'])
        assert preview(api, text)['rows'][0]['status'] == 'ok'

    def test_a_duplicate_whose_first_row_was_already_loaded_now_loads(self, api):
        """Decision Q3 (a): skipped rows do not take part in duplicate detection."""
        first = commit(api, preview(api, make_csv([ahri(), ahri()]))['preview_id'])
        assert [r['reason'] for r in result_rows(first)[1]] == ['', 'duplicate_row']
        assert mine() == [('OGN', '66', 'N', 1, None)]
        second = preview(api, first['result_file']['text'])
        assert [r['status'] for r in second['rows']] == ['skipped', 'ok']
        commit(api, second['preview_id'])
        assert mine() == [('OGN', '66', 'N', 2, None)]
