"""CM-p: the Cardmarket loader no longer creates links.

Real incident (2026-11-30): the loader's own exact-name pass (`_update_product_card_map`, run
inside every load) linked the 49 PROK products and one OGNX product to OGN cards with
`match_type='auto'`, confidence 1.0, the day after the admin had unlinked and ignored them. It
ignored the ignore list, the expansion's mapped set (CM-n) and the foil slots. Since CM-p a load
only loads; the job's `match_clear_cases` (and the manual Auto-match Apply) are the only automatic
writers of links.

No network: `requests.get` inside the loader is replaced by a fake serving the files below."""
import ast
from pathlib import Path

import pytest
import sqlalchemy as sa

from app import db
from app.models import (RbCard, RbSet, RbcmExpansion, RbcmIgnored, RbcmProduct,
                        RbcmProductCardMap)
from app.services import cardmarket_loader, jobs
from app.services.cardmarket_loader import CARDMARKET_URLS, CardmarketLoader

APP_DIR = Path(__file__).resolve().parent.parent / 'app'
TODAY = '20300101'          # loader date under `frozen_clock`


def _single(id_product, name, expansion, metacard):
    return {'idProduct': id_product, 'name': name, 'idCategory': 1655,
            'categoryName': 'Riftbound Single', 'idExpansion': expansion,
            'idMetacard': metacard, 'dateAdded': '2025-07-01 10:00:00'}


FILES = {
    'price_guide': {'priceGuides': [
        {'idProduct': pid, 'idCategory': 1655, 'low': 0.5, 'trend': 1.0, 'avg7': 1.0}
        for pid in (900, 901, 902, 2001)]},
    'singles': {'products': [
        _single(900, 'Annie, Fiery', 6700, 90),      # PROK product, ignored by the admin
        _single(901, 'Ember Fox', 6322, 91),         # OGNX product, only an OGN card has the name
        _single(902, 'Lone Herald', 6286, 92),       # OGN product, the OGN card of its name
    ]},
    'nonsingles': {'products': [
        {'idProduct': 2001, 'name': 'Booster Box', 'idCategory': 1656,
         'categoryName': 'Riftbound Booster Box', 'idExpansion': 6286, 'idMetacard': 601},
    ]},
}


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


@pytest.fixture
def served(monkeypatch, frozen_clock):
    by_url = {url: file_type for file_type, url in CARDMARKET_URLS.items()}
    monkeypatch.setattr(cardmarket_loader.requests, 'get',
                        lambda url, timeout=None: _Response(FILES[by_url[url]]))


@pytest.fixture(autouse=True)
def no_follow_ups(monkeypatch):
    """The jobs queued after a success are tested elsewhere."""
    from app.jobs import daily_prices as job
    monkeypatch.setattr(job, '_queue_follow_ups', lambda: [])


@pytest.fixture
def world(app):
    """Expansions mapped to OGN, OGNX and PROK; one OGN card per product name, no OGNX or
    PROK card; product 900 on the ignore list (the admin unlinked and ignored it)."""
    for set_id in ('OGN', 'OGNX', 'PROK'):
        db.session.add(RbSet(rbset_id=set_id, rbset_name=set_id, rbset_ncard=300))
    for exp_id, set_id in ((6286, 'OGN'), (6322, 'OGNX'), (6700, 'PROK')):
        db.session.add(RbcmExpansion(rbexp_id=exp_id, rbexp_name=set_id, rbexp_rbset_id=set_id))
    for car_id, name, rarity in (('001', 'Annie, Fiery', 'rare'), ('13', 'Ember Fox', 'common'),
                                 ('040', 'Lone Herald', 'rare')):
        db.session.add(RbCard(rbcar_rbset_id='OGN', rbcar_id=car_id, rbcar_name=name,
                              rbcar_type='Unit', rbcar_rarity=rarity))
    db.session.add(RbcmIgnored(rbig_id_product=900, rbig_name='Annie, Fiery'))
    db.session.commit()


def mappings():
    db.session.expire_all()
    return [(m.rbpcm_id_product, m.rbpcm_rbset_id, m.rbpcm_rbcar_id, m.rbpcm_foil,
             m.rbpcm_match_type, float(m.rbpcm_confidence) if m.rbpcm_confidence else None)
            for m in db.session.execute(sa.select(RbcmProductCardMap)
                                        .order_by(RbcmProductCardMap.rbpcm_id_product)).scalars()]


# --- S1: a load writes no link ------------------------------------------------------------------

def test_a_load_leaves_every_product_unlinked(world, served):
    result = CardmarketLoader().run()
    assert result['success'] is True and result['errors'] == []
    assert db.session.execute(sa.select(sa.func.count()).select_from(RbcmProduct)
                              .where(RbcmProduct.rbprd_date == TODAY)).scalar_one() == 4
    assert mappings() == []


def test_the_loader_result_has_no_mapping_step_or_count(world, served):
    result = CardmarketLoader().run()
    assert sorted(result) == ['date', 'errors', 'steps', 'success']
    assert [step['step'] for step in result['steps']] == [
        'Download', 'Validation', 'Categories & Expansions', 'Products', 'Prices']
    assert {step['status'] for step in result['steps']} == {'SUCCESS'}


def test_a_load_keeps_the_links_already_stored(world, served):
    db.session.add(RbcmProductCardMap(rbpcm_id_product=902, rbpcm_rbset_id='OGN',
                                      rbpcm_rbcar_id='040', rbpcm_match_type='manual',
                                      rbpcm_confidence=1.0))
    db.session.commit()
    assert CardmarketLoader().run()['success'] is True
    assert mappings() == [(902, 'OGN', '040', None, 'manual', 1.0)]


# --- S2/S4: the job links only what match_clear_cases decides -----------------------------------

def test_the_job_links_only_the_same_set_product(world, served):
    jobs.enqueue('daily_prices')
    [ran] = jobs.run_pending()
    assert ran.rbjob_status == 'success'
    # 900: ignored and PROK has no card; 901: OGNX has no card (CM-n); 902: the OGN card
    assert mappings() == [(902, 'OGN', '040', None, 'auto', 0.7)]
    assert ran.rbjob_result['auto_match']['linked'] == 1
    assert [(i['product_id'], i['reason'], i.get('reason_detail'))
            for i in ran.rbjob_result['review']] == [
        (900, 'ignored_pair', None), (901, 'no_candidates', 'other_set_only')]


def test_a_second_job_run_does_not_link_the_unlinked_products(world, served, frozen_clock):
    jobs.enqueue('daily_prices')
    jobs.run_pending()
    frozen_clock.advance(hours=1)
    jobs.enqueue('daily_prices')
    [ran] = jobs.run_pending()
    assert ran.rbjob_status == 'success'
    assert ran.rbjob_result['auto_match']['linked'] == 0
    assert mappings() == [(902, 'OGN', '040', None, 'auto', 0.7)]


# --- S3: the writers of links are known ---------------------------------------------------------

ALLOWED_WRITERS = {
    ('services/cardmarket_matching.py', '_new_link'),     # manual link / relink
    ('services/cardmarket_matcher.py', 'auto_match'),     # write mode (dry_run=False)
    ('services/daily_prices.py', 'add_links'),            # match_clear_cases and Apply
}


def _link_writers():
    """(file under app/, enclosing function) of every `RbcmProductCardMap(...)` call and every
    `insert(RbcmProductCardMap)` in app/."""
    found = set()
    for path in sorted(APP_DIR.rglob('*.py')):
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        rel = path.relative_to(APP_DIR).as_posix()

        def visit(node, function):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                function = node.name
            if isinstance(node, ast.Call):
                name = (node.func.id if isinstance(node.func, ast.Name)
                        else node.func.attr if isinstance(node.func, ast.Attribute) else None)
                first = node.args[0] if node.args else None
                if name == 'RbcmProductCardMap' or (
                        name == 'insert' and isinstance(first, ast.Name)
                        and first.id == 'RbcmProductCardMap'):
                    found.add((rel, function or '<module>'))
            for child in ast.iter_child_nodes(node):
                visit(child, function)

        visit(tree, None)
    return found


def test_only_the_reviewed_functions_create_links():
    writers = _link_writers()
    assert writers - ALLOWED_WRITERS == set(), (
        f'new writer of rbcm_product_card_map, review it (CM-p): {sorted(writers - ALLOWED_WRITERS)}')
    assert writers == ALLOWED_WRITERS


def test_the_loader_module_does_not_know_the_link_model():
    source = (APP_DIR / 'services' / 'cardmarket_loader.py').read_text(encoding='utf-8')
    assert 'RbcmProductCardMap' not in source
