"""CM-o: companion promo sets in Missing cards. Cardmarket has ONE promo expansion, "Origins
Promos" (mapped to OGNX), holding the promos of Origins (OGN -> OGNX) and of Proving Grounds
(OGS -> OGSX). `cardmarket_matcher.COMPANION_SETS = {'OGNX': ('OGSX',)}` (CM-n S8) is the single
source: the OGNX plan pairs each card group with OGN base cards as CM-h, and a group whose base
cards are only in OGS proposes OGSX cards (copies of the OGS cards); both -> ambiguous_base.

Data: the CM-h world of tests/test_promo_cards.py (OGN, OGNX, ... products 1001-1016 of the
OGNX expansion 6322) plus:

  Sets: OGS (Proving Grounds), OGSX (Proving Grounds Promos, no expansion of its own).
  OGS cards: 011 Flash (common), 007 Annie, Fiery (rare), 019 Highlander (rare),
  020 Tibbers (epic), 020a Tibbers (showcase), 024 Final Spark (rare), 030 Decisive Strike.
  OGN card: 120 Highlander (rare). OGSX card: 007 Annie, Fiery (made by hand).

  OGNX-expansion singles (6322) on D2:
    5001 Flash            mc 50  0.40 \\ OGSX/011 (its N and S slots)
    5002 Flash (Foil)     mc 50  1.20 /
    5004 Flash            mc 50  2.00 -> manual: no slot left (base OGS/011)
    5003 Annie, Fiery     mc 51  3.00 -> exists OGSX/007
    5005 Highlander       mc 52  1.00 -> manual: ambiguous_base (OGN/120, OGS/019)
    5006 Tibbers          mc 53  2.00 -> OGSX/020a (the lower promo rank, as Echo in CM-h)
    5007 Tibbers          mc 53  unpriced -> OGSX/020 (CM-m S5: unpriced = highest)
    5008 Decisive Strike  mc 54  (linked by hand to OGS/030: left out)
    5010 Final Spark      mc 55  4.00 -> OGSX/024
  Expansion 7002 (SFDX, no companions): 6001 Vayne, Hunter mc 30 (review hint without
  suggested_set).
"""
import pytest

from app import db
from app.models import RbCard, RbSet
from app.models.cardmarket import RbcmProductCardMap
from app.services import cardmarket_matcher as matcher
from app.services import daily_prices
from tests.test_promo_cards import (D2, URL, audits, build, by_status, card, cards_of, ok,
                                    product, refused, statements)

OGS_FLASH = dict(rbcar_name='Flash', rbcar_rarity='Common', rbcar_type='Spell',
                 rbcar_domain='Mind', rbcar_tags=None, rbcar_energy=1, rbcar_power=None,
                 rbcar_might=None, rbcar_ability='Move a unit.', rbcar_artist='OGS Artist',
                 image='ogs_011.png', image_url='https://example.invalid/ogs_011.png')


def build_companions():
    build()
    db.session.add(RbSet(rbset_id='OGS', rbset_name='Proving Grounds'))
    db.session.add(RbSet(rbset_id='OGSX', rbset_name='Proving Grounds Promos'))
    db.session.flush()
    db.session.add(RbCard(rbcar_rbset_id='OGS', rbcar_id='011', **OGS_FLASH))
    card('OGS', '007', 'Annie, Fiery', 'Rare', card_type='Champion Unit')
    card('OGS', '019', 'Highlander', 'Rare')
    card('OGS', '020', 'Tibbers', 'Epic')
    card('OGS', '020a', 'Tibbers', 'Showcase')
    card('OGS', '024', 'Final Spark', 'Rare', card_type='Spell')
    card('OGS', '030', 'Decisive Strike', 'Rare', card_type='Spell')
    card('OGN', '120', 'Highlander', 'Rare')
    card('OGSX', '007', 'Annie, Fiery', 'Rare', card_type='Champion Unit')
    product(5001, 'Flash', 50, 0.4)
    product(5002, 'Flash (Foil)', 50, 1.2)
    product(5004, 'Flash', 50, 2.0)
    product(5003, 'Annie, Fiery', 51, 3.0)
    product(5005, 'Highlander', 52, 1.0)
    product(5006, 'Tibbers', 53, 2.0)
    product(5007, 'Tibbers', 53, None)
    product(5008, 'Decisive Strike', 54, 1.0)
    product(5010, 'Final Spark', 55, 4.0)
    product(6001, 'Vayne, Hunter', 30, 5.0, expansion=7002)
    db.session.add(RbcmProductCardMap(rbpcm_id_product=5008, rbpcm_rbset_id='OGS',
                                      rbpcm_rbcar_id='030', rbpcm_foil=None,
                                      rbpcm_match_type='manual'))
    db.session.commit()


@pytest.fixture
def world(app):
    build_companions()
    return app


COMPANIONS = [{'id': 'OGSX', 'name': 'Proving Grounds Promos', 'base': 'OGS',
               'base_name': 'Proving Grounds'}]
OGSX_CREATE = [5001, 5006, 5007, 5010]


def items_of(client):
    return {item['product_id']: item for item in ok(client.get(f'{URL}?set=OGNX'))['items']}


def proposed_of(items, *ids):
    return {pid: (items[pid]['status'], items[pid]['reason'],
                  (items[pid]['proposed'] or {}).get('set_id'),
                  (items[pid]['proposed'] or {}).get('card_id')) for pid in ids}


# ---------------------------------------------------------------------------
# S1: the OGNX plan pairs each card group with the base cards of OGN or of OGS
# ---------------------------------------------------------------------------

class TestPlan:
    def test_companion_sets_is_the_single_source(self):
        assert matcher.COMPANION_SETS == {'OGNX': ('OGSX',)}

    def test_a_name_only_in_ogs_proposes_an_ogsx_copy_of_the_ogs_card(self, admin_client, world):
        items = items_of(admin_client)
        assert items[5001] == {
            'product_id': 5001, 'product_ids': [5001, 5002], 'product_name': 'Flash',
            'price': 0.4, 'expansion_id': 6322,
            'products': [{'id': 5001, 'name': 'Flash', 'price': 0.4, 'foil': 'N'},
                         {'id': 5002, 'name': 'Flash (Foil)', 'price': 1.2, 'foil': 'S'}],
            'base': {'set_id': 'OGS', 'card_id': '011', 'name': 'Flash', 'rarity': 'Common',
                     'type': 'Spell'},
            'proposed': {'set_id': 'OGSX', 'card_id': '011'},
            'status': 'create', 'reason': 'clone'}
        assert proposed_of(items, 5010) == {5010: ('create', 'clone', 'OGSX', '024')}

    def test_slots_price_order_and_rank_per_target_set(self, admin_client, world):
        items = items_of(admin_client)
        # the third Flash product comes after the N and S slots of OGSX/011
        assert (items[5004]['status'], items[5004]['reason'], items[5004]['proposed']) == (
            'manual', 'no_slot', None)
        assert items[5004]['base']['set_id'] == 'OGS'
        # the priced Tibbers takes the lower promo rank (as Echo in CM-h), the unpriced one the
        # highest (CM-m S5)
        assert proposed_of(items, 5006, 5007) == {5006: ('create', 'clone', 'OGSX', '020a'),
                                                  5007: ('create', 'clone', 'OGSX', '020')}

    def test_a_card_already_in_ogsx_is_in_the_catalog(self, admin_client, world):
        items = items_of(admin_client)
        assert proposed_of(items, 5003) == {5003: ('exists', 'in_catalog', 'OGSX', '007')}
        assert items[5003]['base']['set_id'] == 'OGS'

    def test_a_name_in_both_base_sets_is_left_to_the_admin(self, admin_client, world):
        item = items_of(admin_client)[5005]
        assert (item['status'], item['reason'], item['base'], item['proposed']) == (
            'manual', 'ambiguous_base', None, None)
        assert [(one['set_id'], one['card_id']) for one in item['candidates']] == [
            ('OGN', '120'), ('OGS', '019')]

    def test_ogn_names_keep_their_cm_h_plan_without_candidates(self, admin_client, world):
        items = items_of(admin_client)
        assert by_status([items[pid] for pid in (1001, 1002, 1004, 1010, 1011)]) == {
            ('create', '035', (1001,)), ('create', '010', (1002, 1003)),
            ('manual', None, (1004,)), ('manual', None, (1010,)), ('exists', '077', (1011,))}
        assert {items[pid]['proposed']['set_id'] for pid in (1001, 1002, 1011)} == {'OGNX'}
        assert 'candidates' not in items[1001] and 'candidates' not in items[1010]

    def test_linked_products_are_left_out(self, admin_client, world):
        assert 5008 not in items_of(admin_client)

    def test_a_taken_ogsx_slot_counts(self, admin_client, world):
        # alone, 5007 would take the lower rank (OGSX/020a, in the catalog); its slot is taken
        card('OGSX', '020a', 'Tibbers', 'Showcase')
        db.session.add(RbcmProductCardMap(rbpcm_id_product=5006, rbpcm_rbset_id='OGSX',
                                          rbpcm_rbcar_id='020a', rbpcm_foil=None,
                                          rbpcm_match_type='manual'))
        db.session.commit()
        items = items_of(admin_client)
        assert 5006 not in items
        assert proposed_of(items, 5007) == {5007: ('create', 'clone', 'OGSX', '020')}

    def test_header_and_summary_count_both_targets(self, admin_client, world):
        got = ok(admin_client.get(f'{URL}?set=OGNX'))
        assert got['set'] == {'id': 'OGNX', 'name': 'Origins Promos', 'base': 'OGN',
                              'base_name': 'Origins', 'expansions': [6322],
                              'companions': COMPANIONS}
        assert got['summary'] == {'cards_to_create': 11, 'products_to_create': 13,
                                  'exists': 2, 'manual': 5, 'products': 20}

    def test_bounded_statements_with_companion_products(self, admin_client, world):
        few = len(statements(admin_client, 'get', f'{URL}?set=OGNX'))
        for n in range(30):
            name = f'Proving {chr(65 + n % 26)}{n // 26}'
            card('OGS', f'{300 + n}', name, 'Rare')
            product(7000 + n, name, 600 + n, 1.0)
        db.session.commit()
        many = len(statements(admin_client, 'get', f'{URL}?set=OGNX'))
        assert few == many <= 9

    def test_writes_nothing(self, admin_client, world):
        ok(admin_client.get(f'{URL}?set=OGNX'))
        assert cards_of('OGSX') == ['007'] and audits() == []


# ---------------------------------------------------------------------------
# S2: the list of promo sets and the refusal of a companion set
# ---------------------------------------------------------------------------

class TestSets:
    def test_ognx_is_listed_once_with_its_companion(self, admin_client, world):
        got = ok(admin_client.get(URL))
        assert [one['id'] for one in got['sets']] == ['OGNX', 'PLAT']
        assert got['sets'][0] == {'id': 'OGNX', 'name': 'Origins Promos', 'base': 'OGN',
                                  'base_name': 'Origins', 'expansions': [6322],
                                  'companions': COMPANIONS, 'products_missing': 13,
                                  'cards_to_create': 11}
        assert 'companions' not in got['sets'][1]

    def test_bounded_statements_with_companion_products(self, admin_client, world):
        few = len(statements(admin_client, 'get', URL))
        for n in range(30):
            name = f'Proving {chr(65 + n % 26)}{n // 26}'
            card('OGS', f'{300 + n}', name, 'Rare')
            product(7000 + n, name, 600 + n, 1.0)
        db.session.commit()
        many = len(statements(admin_client, 'get', URL))
        assert few == many <= 9

    def test_a_companion_without_its_base_set_is_not_a_companion(self, admin_client, app):
        build()
        db.session.add(RbSet(rbset_id='OGSX', rbset_name='Proving Grounds Promos'))
        db.session.commit()
        got = ok(admin_client.get(f'{URL}?set=OGNX'))
        assert 'companions' not in got['set']
        assert got['summary']['cards_to_create'] == 7

    MESSAGE = 'OGSX has no Cardmarket expansion of its own: its products are in OGNX.'

    def test_the_plan_of_ogsx_is_a_400_naming_ognx(self, admin_client, world):
        body = refused(admin_client.get(f'{URL}?set=OGSX'))
        assert body['code'] == 'validation_error'
        assert body['message'] == self.MESSAGE
        assert body['details'][0]['field'] == 'set'

    def test_creating_in_ogsx_is_a_400_naming_ognx(self, admin_client, world):
        body = refused(admin_client.post(URL, json={'set_id': 'OGSX', 'product_ids': [5001]}))
        assert body['message'] == self.MESSAGE
        assert body['details'][0]['field'] == 'set_id'
        assert cards_of('OGSX') == ['007'] and audits() == []


# ---------------------------------------------------------------------------
# S3: one call creates the cards of OGNX and of OGSX
# ---------------------------------------------------------------------------

class TestCreate:
    def test_one_call_creates_in_both_sets_with_one_audit_row(self, admin_client, world):
        got = ok(admin_client.post(URL, json={'set_id': 'OGNX',
                                              'product_ids': [1001] + OGSX_CREATE}), 201)
        assert [(c['set_id'], c['card_id'], c['base'], c['product_ids'])
                for c in got['created']] == [
            ('OGNX', '035', {'set_id': 'OGN', 'card_id': '035'}, [1001]),
            ('OGSX', '011', {'set_id': 'OGS', 'card_id': '011'}, [5001, 5002]),
            ('OGSX', '020a', {'set_id': 'OGS', 'card_id': '020a'}, [5006]),
            ('OGSX', '020', {'set_id': 'OGS', 'card_id': '020'}, [5007]),
            ('OGSX', '024', {'set_id': 'OGS', 'card_id': '024'}, [5010])]
        assert cards_of('OGSX') == ['007', '011', '020', '020a', '024']
        assert cards_of('OGNX') == ['035', '077']
        assert audits() == [('cardmarket.promo_cards.create', 'set', 'OGNX', {
            'set_id': 'OGNX', 'base': 'OGN', 'created': 5, 'skipped': 0, 'products': 5,
            'cards': ['035', '011', '020a', '020', '024'], 'sets': {'OGNX': 1, 'OGSX': 4}})]

    def test_only_ogsx_cards_still_list_both_sets_in_the_audit(self, admin_client, world):
        ok(admin_client.post(URL, json={'set_id': 'OGNX', 'product_ids': [5010]}), 201)
        assert audits()[0][3]['sets'] == {'OGNX': 0, 'OGSX': 1}

    def test_the_ogsx_card_copies_the_ogs_card_but_the_image(self, admin_client, world):
        ok(admin_client.post(URL, json={'set_id': 'OGNX', 'product_ids': [5002]}), 201)
        db.session.expire_all()
        clone = db.session.get(RbCard, ('OGSX', '011'))
        fields = ('rbcar_name', 'rbcar_rarity', 'rbcar_type', 'rbcar_domain', 'rbcar_tags',
                  'rbcar_energy', 'rbcar_power', 'rbcar_might', 'rbcar_ability',
                  'rbcar_artist')
        assert {f: getattr(clone, f) for f in fields} == {f: OGS_FLASH[f] for f in fields}
        assert clone.image is None and clone.image_url is None

    def test_an_existing_ogsx_card_is_skipped(self, admin_client, world):
        got = ok(admin_client.post(URL, json={'set_id': 'OGNX', 'product_ids': [5003]}), 200)
        assert got == {'created': [], 'skipped': [
            {'set_id': 'OGSX', 'card_id': '007', 'reason': 'in_catalog',
             'product_ids': [5003]}]}

    @pytest.mark.parametrize('ids,message', [
        ([5001, 5005], 'These products get no promo card: 5005 (a base card of this name in '
                       'several sets: OGN-120, OGS-019).'),
        ([1010], 'These products get no promo card: 1010 (no card of this name in OGN or '
                 'OGS).'),
    ])
    def test_manual_products_are_refused_and_nothing_is_written(self, admin_client, world,
                                                                ids, message):
        body = refused(admin_client.post(URL, json={'set_id': 'OGNX', 'product_ids': ids}))
        assert body['message'] == message
        assert cards_of('OGSX') == ['007'] and cards_of('OGNX') == ['077'] and audits() == []

    def test_bounded_statements_whatever_the_number_of_cards(self, admin_client, world):
        one = len(statements(admin_client, 'post', URL,
                             json={'set_id': 'OGNX', 'product_ids': [5010]}))
        four = len(statements(admin_client, 'post', URL,
                              json={'set_id': 'OGNX', 'product_ids': [1001, 5001, 5006, 5007]}))
        assert one == four <= 13


# ---------------------------------------------------------------------------
# S3 / S4: Auto-match afterwards and the review hint
# ---------------------------------------------------------------------------

def review_of(product_id):
    decided = daily_prices.classify_unmapped(D2)
    return next(item for item in decided['review'] if item['product_id'] == product_id)


class TestAutoMatch:
    def test_after_the_creation_the_ogs_promo_links_to_ogsx_as_a_clear_case(
            self, admin_client, world):
        assert review_of(5010)['reason'] == 'no_candidates'
        ok(admin_client.post(URL, json={'set_id': 'OGNX', 'product_ids': [5010]}), 201)
        decided = daily_prices.classify_unmapped(D2)
        assert (5010, ('OGSX', '024', None)) in decided['links']
        daily_prices.match_clear_cases(D2)
        db.session.expire_all()
        link = db.session.get(RbcmProductCardMap, 5010)
        assert (link.rbpcm_rbset_id, link.rbpcm_rbcar_id, link.rbpcm_match_type) == (
            'OGSX', '024', 'auto')

    def test_a_name_only_in_ogs_suggests_ogsx(self, world):
        item = review_of(5010)
        assert item['reason_detail'] == 'other_set_only'
        assert item['detail'] == {'set_id': 'OGNX', 'suggested_set': 'OGSX', 'candidates': [
            {'set': 'OGS', 'id': '024', 'name': 'Final Spark'}]}

    def test_a_name_in_ogn_or_in_both_base_sets_suggests_ognx(self, world):
        assert review_of(1001)['detail']['suggested_set'] == 'OGNX'
        highlander = review_of(5005)['detail']
        assert highlander['suggested_set'] == 'OGNX'
        assert [(one['set'], one['id']) for one in highlander['candidates']] == [
            ('OGN', '120'), ('OGS', '019')]

    def test_a_set_without_companions_has_no_suggested_set(self, world):
        # 6001 is a product of expansion 7002, mapped to SFDX (no companions)
        detail = review_of(6001)['detail']
        assert detail == {'set_id': 'SFDX', 'candidates': [
            {'set': 'OGN', 'id': '035', 'name': 'Vayne, Hunter'}]}
