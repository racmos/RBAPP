"""CM-n: auto-match never links a product of a mapped expansion to a card of another set.

Real incidents (2026-11-27..29): promo products (OGNX, SFDX, ...) were auto-linked to their base
set card before their promo cards existed, and the 49 products of the new PROK expansion (mapped to
PROK, no cards yet) to OGN cards. Both auto-match paths (`cardmarket_matcher.auto_match` and
`daily_prices.classify_unmapped` / `match_clear_cases`, behind Preview / Apply / review) must
consider only the cards of the mapped set; the product goes to the review as `no_candidates` with
`reason_detail: other_set_only` and the cards of other sets in `detail`. Tokens (S2) and products of
unmapped expansions (S3) keep the old behaviour."""
import pytest
import sqlalchemy as sa

from app import db
from app.models import (RbCard, RbSet, RbcmExpansion, RbcmPrice, RbcmProduct,
                        RbcmProductCardMap)
from app.services import cardmarket_matcher as matcher
from app.services import daily_prices

DATE = '20300101'
API = '/riftbound/api/v1/admin/cardmarket'


@pytest.fixture
def world(app):
    for set_id in ('OGN', 'OGNX', 'OGS', 'OGSX', 'PROK', 'UNL', 'VEN', 'SFD', 'SFDX'):
        db.session.add(RbSet(rbset_id=set_id, rbset_name=set_id, rbset_ncard=300))
    for exp_id, set_id in ((6286, 'OGN'), (6322, 'OGNX'), (6700, 'PROK'), (6800, 'UNL'),
                           (6900, 'VEN'), (7000, 'SFD'), (7100, 'SFDX')):
        db.session.add(RbcmExpansion(rbexp_id=exp_id, rbexp_name=set_id, rbexp_rbset_id=set_id))
    db.session.commit()


def card(set_id, car_id, name, rarity='rare', card_type='Unit'):
    db.session.add(RbCard(rbcar_rbset_id=set_id, rbcar_id=car_id, rbcar_name=name,
                          rbcar_type=card_type, rbcar_rarity=rarity))
    db.session.commit()


def product(id_product, name, metacard, expansion, price=1.0):
    db.session.add(RbcmProduct(rbprd_date=DATE, rbprd_id_product=id_product, rbprd_name=name,
                               rbprd_id_metacard=metacard, rbprd_id_expansion=expansion,
                               rbprd_type='single'))
    db.session.add(RbcmPrice(rbprc_date=DATE, rbprc_id_product=id_product, rbprc_low=price))
    db.session.commit()


def mappings():
    db.session.expire_all()
    return [(m.rbpcm_id_product, m.rbpcm_rbset_id, m.rbpcm_rbcar_id, m.rbpcm_foil)
            for m in db.session.execute(sa.select(RbcmProductCardMap)
                                        .order_by(RbcmProductCardMap.rbpcm_id_product)).scalars()]


def proposed():
    return [(s['id_product'], s['rbset_id'], s['rbcar_id'], s['rbpcm_foil'])
            for s in matcher.auto_match(dry_run=True)['samples']]


# --- S1: a mapped expansion links only to its own set -----------------------------------------

def test_a_prok_product_is_not_linked_to_the_ogn_card_of_its_name(world):
    card('OGN', '001', 'Annie, Fiery')
    product(900, 'Annie, Fiery', metacard=90, expansion=6700)
    decided = daily_prices.classify_unmapped(DATE)
    assert decided['links'] == [] and decided['proposed'] == 0
    assert decided['review'] == [{
        'product_id': 900, 'name': 'Annie, Fiery', 'expansion_id': 6700,
        'reason': 'no_candidates', 'candidates': [],
        'reason_detail': 'other_set_only',
        'detail': {'set_id': 'PROK',
                   'candidates': [{'set': 'OGN', 'id': '001', 'name': 'Annie, Fiery'}]}}]
    assert proposed() == []
    daily_prices.match_clear_cases(DATE)
    assert mappings() == []


def test_the_other_set_candidates_are_every_card_of_the_name_sorted(world):
    card('SFD', '030', 'Garen, Rugged')
    card('OGN', '030', 'Garen, Rugged', rarity='common')
    product(901, 'Garen, Rugged', metacard=91, expansion=6700)
    item, = daily_prices.classify_unmapped(DATE)['review']
    assert (item['reason'], item['reason_detail']) == ('no_candidates', 'other_set_only')
    assert item['detail'] == {'set_id': 'PROK', 'candidates': [
        {'set': 'OGN', 'id': '030', 'name': 'Garen, Rugged'},
        {'set': 'SFD', 'id': '030', 'name': 'Garen, Rugged'}]}


def test_a_promo_product_waits_for_its_promo_card_then_links_to_it(world):
    card('OGN', '013', 'Little Spark', rarity='common')
    product(902, 'Little Spark', metacard=92, expansion=6322)
    decided = daily_prices.classify_unmapped(DATE)
    assert decided['links'] == [] and proposed() == []
    assert [(i['reason'], i['reason_detail'], i['detail']) for i in decided['review']] == [
        ('no_candidates', 'other_set_only',
         # CM-o S4: OGNX has a companion set, so the detail names where the card belongs
         {'set_id': 'OGNX', 'suggested_set': 'OGNX',
          'candidates': [{'set': 'OGN', 'id': '013', 'name': 'Little Spark'}]})]
    daily_prices.match_clear_cases(DATE)
    assert mappings() == []                       # neither the N nor the S slot of OGN-013
    card('OGNX', '013', 'Little Spark', rarity='common')
    assert daily_prices.classify_unmapped(DATE)['links'] == [(902, ('OGNX', '013', 'N'))]
    daily_prices.match_clear_cases(DATE)
    assert mappings() == [(902, 'OGNX', '013', 'N')]


def test_an_unlinked_promo_product_is_not_relinked_to_the_base_card(world):
    """The OGNX product the admin unlinked from OGN-13 foil S stays unlinked on the next run."""
    card('OGN', '13', 'Ember Fox', rarity='common')
    db.session.add(RbcmProductCardMap(rbpcm_id_product=50, rbpcm_rbset_id='OGN',
                                      rbpcm_rbcar_id='13', rbpcm_foil='N',
                                      rbpcm_match_type='manual'))
    db.session.commit()
    product(903, 'Ember Fox', metacard=93, expansion=6322, price=4.0)
    result = daily_prices.match_clear_cases(DATE)
    assert mappings() == [(50, 'OGN', '13', 'N')]
    assert result['auto_match']['linked'] == 0
    assert [(i['product_id'], i['reason'], i.get('reason_detail'))
            for i in result['review']] == [(903, 'no_candidates', 'other_set_only')]


def test_auto_match_itself_never_writes_a_cross_set_link(world):
    card('OGN', '014', 'Stone Wall', rarity='common')
    card('OGN', '015', 'Iron Gate')
    product(904, 'Stone Wall', metacard=94, expansion=6322)
    product(905, 'Iron Gate', metacard=95, expansion=6700)
    stats = matcher.auto_match(dry_run=False)
    assert mappings() == []
    assert stats['assigned'] == 0 and stats['samples'] == []


def test_own_set_cards_still_win_when_other_sets_have_the_name(world):
    card('OGN', '020', 'Sky Herald')
    card('PROK', '020', 'Sky Herald')
    product(906, 'Sky Herald', metacard=96, expansion=6700)
    daily_prices.match_clear_cases(DATE)
    assert mappings() == [(906, 'PROK', '020', None)]


def test_a_rune_of_a_set_without_it_lists_the_other_runes(world):
    card('OGN', 'r01', 'Fury Rune', rarity='common', card_type='Basic Rune')
    product(907, 'Fury Rune', metacard=97, expansion=7000)
    item, = daily_prices.classify_unmapped(DATE)['review']
    assert (item['reason'], item['candidates'], item['reason_detail']) == (
        'no_candidates', [], 'other_set_only')
    assert item['detail']['candidates'] == [{'set': 'OGN', 'id': 'r01', 'name': 'Fury Rune'}]


# --- S2: tokens may still link across sets -----------------------------------------------------

@pytest.mark.parametrize('card_type', ['Token', 'Token Unit', 'token gear'])
def test_a_token_still_links_across_sets(world, card_type):
    card('UNL', 't04', 'Buff', rarity='common', card_type=card_type)
    product(908, 'Buff', metacard=98, expansion=6900)
    assert proposed() == [(908, 'UNL', 't04', 'N')]
    result = daily_prices.match_clear_cases(DATE)
    assert mappings() == [(908, 'UNL', 't04', 'N')]
    assert result['review'] == []


def test_a_token_of_the_own_set_is_preferred(world):
    card('VEN', 't04', 'Recruit', rarity='common', card_type='Token Unit')
    card('UNL', 't04', 'Recruit', rarity='common', card_type='Token Unit')
    product(909, 'Recruit', metacard=99, expansion=6900)
    daily_prices.match_clear_cases(DATE)
    assert mappings() == [(909, 'VEN', 't04', 'N')]


def test_a_non_token_of_the_same_name_is_not_offered_with_the_token(world):
    card('UNL', 't05', 'Sprout', rarity='common', card_type='Token')
    card('OGN', '055', 'Sprout', rarity='common', card_type='Unit')
    product(910, 'Sprout', metacard=100, expansion=6900)
    assert proposed() == [(910, 'UNL', 't05', 'N')]


# --- S3: an unmapped expansion still searches every set ----------------------------------------

def test_a_product_of_an_unmapped_expansion_still_links_by_name(world):
    card('OGN', '040', 'Lone Wolf')
    product(911, 'Lone Wolf', metacard=101, expansion=9999)
    result = daily_prices.match_clear_cases(DATE)
    assert mappings() == [(911, 'OGN', '040', None)]
    assert result['review'] == []


def test_a_product_without_an_expansion_still_links_by_name(world):
    card('SFD', '041', 'Night Owl')
    product(912, 'Night Owl', metacard=102, expansion=None)
    daily_prices.match_clear_cases(DATE)
    assert mappings() == [(912, 'SFD', '041', None)]


# --- S5: stored links are never touched --------------------------------------------------------

def test_a_cross_set_link_already_stored_is_left_alone(world):
    card('OGN', '060', 'Old Mistake')
    db.session.add(RbcmProductCardMap(rbpcm_id_product=913, rbpcm_rbset_id='OGN',
                                      rbpcm_rbcar_id='060', rbpcm_foil=None,
                                      rbpcm_match_type='auto', rbpcm_confidence=0.7))
    db.session.commit()
    product(913, 'Old Mistake', metacard=103, expansion=6700)
    result = daily_prices.match_clear_cases(DATE)
    assert mappings() == [(913, 'OGN', '060', None)] and result['review'] == []


# --- S1 through the admin API (Preview, review) ------------------------------------------------

def test_preview_and_review_show_the_prok_product_as_other_set_only(world, admin_client):
    card('OGN', '001', 'Annie, Fiery')
    product(900, 'Annie, Fiery', metacard=90, expansion=6700)
    preview = admin_client.post(f'{API}/auto-match/preview').get_json()['data']
    assert (preview['clear'], preview['links']) == (0, [])
    review = admin_client.get(f'{API}/review?reason=no_candidates').get_json()['data']
    items = review['items'] if isinstance(review, dict) else review
    assert [(i['product_id'], i['reason_detail'], i['detail']['set_id']) for i in items] == [
        (900, 'other_set_only', 'PROK')]
    assert mappings() == []


# --- S4: the slot owner rule (#162) still decides a token wanted from two sets -----------------

def test_the_slot_owner_rule_still_holds_for_a_token_wanted_across_sets(world):
    card('UNL', 't04', 'Buff', rarity='common', card_type='Token')
    product(914, 'Buff', metacard=104, expansion=6800, price=0.1)
    product(915, 'Buff', metacard=104, expansion=6900, price=0.2)
    assert sorted(proposed()) == [(914, 'UNL', 't04', 'N'), (915, 'UNL', 't04', 'N')]
    result = daily_prices.match_clear_cases(DATE)
    assert mappings() == [(914, 'UNL', 't04', 'N')]
    assert [(i['product_id'], i['reason']) for i in result['review']] == [(915, 'conflict')]


# --- S8: companion sets (Cardmarket "Origins Promos" holds the OGN and the OGS promos) ---------

def test_the_companion_sets_constant_names_ogsx_for_ognx():
    assert matcher.COMPANION_SETS == {'OGNX': ('OGSX',)}


def test_an_origins_promos_product_named_only_in_ogsx_links_to_ogsx(world):
    card('OGS', '010', 'Rally Cry')
    card('OGSX', '010', 'Rally Cry')
    product(920, 'Rally Cry', metacard=120, expansion=6322)
    assert proposed() == [(920, 'OGSX', '010', None)]
    result = daily_prices.match_clear_cases(DATE)
    assert mappings() == [(920, 'OGSX', '010', None)] and result['review'] == []


def test_an_origins_promos_product_prefers_its_own_set_to_the_companion(world):
    card('OGNX', '011', 'Bright Banner')
    card('OGSX', '011', 'Bright Banner')
    product(921, 'Bright Banner', metacard=121, expansion=6322)
    daily_prices.match_clear_cases(DATE)
    assert mappings() == [(921, 'OGNX', '011', None)]


def test_an_origins_promos_product_named_only_in_the_base_sets_is_not_linked(world):
    card('OGS', '012', 'Proving Strike')
    card('OGN', '012', 'Proving Strike')
    product(922, 'Proving Strike', metacard=122, expansion=6322)
    assert proposed() == []
    result = daily_prices.match_clear_cases(DATE)
    assert mappings() == []
    item, = result['review']
    assert (item['reason'], item['candidates'], item['reason_detail']) == (
        'no_candidates', [], 'other_set_only')
    # CM-o S4: candidates in OGN and OGS -> the card belongs in the mapped set
    assert item['detail'] == {'set_id': 'OGNX', 'suggested_set': 'OGNX', 'candidates': [
        {'set': 'OGN', 'id': '012', 'name': 'Proving Strike'},
        {'set': 'OGS', 'id': '012', 'name': 'Proving Strike'}]}


def test_an_origins_promos_token_still_links_across_sets(world):
    card('UNL', 't06', 'Spark Token', rarity='common', card_type='Token')
    product(923, 'Spark Token', metacard=123, expansion=6322)
    daily_prices.match_clear_cases(DATE)
    assert mappings() == [(923, 'UNL', 't06', 'N')]


def test_another_promo_expansion_does_not_get_the_ogsx_companion(world):
    card('OGSX', '013', 'Lonely Herald')
    product(924, 'Lonely Herald', metacard=124, expansion=7100)
    assert proposed() == []
    result = daily_prices.match_clear_cases(DATE)
    assert mappings() == []
    assert [(i['reason'], i['detail']) for i in result['review']] == [(
        'no_candidates', {'set_id': 'SFDX', 'candidates': [
            {'set': 'OGSX', 'id': '013', 'name': 'Lonely Herald'}]})]


def test_the_slot_owner_rule_holds_for_a_companion_card(world):
    """An OGSX card wanted by the product of an expansion mapped to OGSX and by an Origins
    Promos product: the OGSX product owns the slot (#162), the Origins Promos one conflicts."""
    db.session.add(RbcmExpansion(rbexp_id=6330, rbexp_name='OGSX', rbexp_rbset_id='OGSX'))
    db.session.commit()
    card('OGSX', '014', 'Twin Promo')
    product(925, 'Twin Promo', metacard=125, expansion=6330, price=1.0)
    product(926, 'Twin Promo', metacard=125, expansion=6322, price=2.0)
    result = daily_prices.match_clear_cases(DATE)
    assert mappings() == [(925, 'OGSX', '014', None)]
    assert [(i['product_id'], i['reason']) for i in result['review']] == [(926, 'conflict')]
