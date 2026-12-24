"""
Authorization matrix (ACL-5).

Every URL rule of the app is classified exactly once as

  P  public         anyone, including anonymous
  U  authenticated  anonymous is sent to the login page
  A  admin          anonymous goes to login, a plain user gets 403, an admin passes

in the explicit table below. A rule the table does not know fails the suite and
is named in the message, so adding a route forces a decision. `fnmatch`
wildcards cover whole blueprints (`spa.*`, `api_admin.*`). Units d and e add
their rules here.

"Anonymous denial" has two shapes (API-8, R14): HTML clients (no Accept, or a
browser's) get a 302 to the app's login screen; JSON clients (`Accept:
application/json`, a JSON body) and everything under /riftbound/api/ get a JSON
401, never a redirect. Since the Jinja web was retired (PR 3/3) every protected
rule is under /riftbound/api/.

No test here may reach the internet: `requests.Session.request` is replaced by
a recorder that raises, and the A-class tests assert nothing was recorded for a
plain user.
"""
import re
from fnmatch import fnmatchcase
from types import SimpleNamespace

import pytest
import requests

from tests.conftest import login_as

# endpoint pattern -> class
MATRIX = {
    # --- public -----------------------------------------------------------
    'media.card_image': 'P',                # card images from CARD_IMAGES_DIR (M-d)
    'media.product_image': 'P',             # product images from PRODUCT_IMAGES_DIR (F14-d)
    'legacy_redirects.*': 'P',              # `/`, `/riftbound/` and old Jinja URLs -> the app
    'api_v1.health': 'P',                   # JSON API v1 (unit e)
    'api_v1.meta_config': 'P',
    'api_v1.meta_game': 'P',                      # game metadata for the catalog UI (F2-b)
    'api_v1.auth_session': 'P',
    'api_v1.auth_captcha': 'P',
    'api_v1.auth_login': 'P',
    'api_v1.auth_register': 'P',
    'api_v1.auth_mfa': 'P',                 # F9 unit e: second sign-in step (pending step)
    'api_v1.public_deck': 'P',              # read-only deck behind a share link (F5-g)
    'spa.*': 'P',                           # SPA shell (F1 unit b): the SPA hosts the login screen
    # --- authenticated ----------------------------------------------------
    'api_v1.auth_logout': 'U',
    'api_v1.get_me_prefs': 'U',             # unit c of f1-app-shell
    'api_v1.patch_me_prefs': 'U',
    'api_v1.patch_me_account': 'U',
    'api_v1.list_my_sessions': 'U',          # F9 unit a: signed-in devices
    'api_v1.revoke_my_session': 'U',
    'api_v1.revoke_my_other_sessions': 'U',
    'api_v1.get_me': 'U',                    # F9 unit b: profile and re-authentication
    'api_v1.patch_me': 'U',
    'api_v1.me_reauth': 'U',
    'api_v1.upload_my_avatar': 'U',          # F9 unit c: avatar upload, removal, serving
    'api_v1.delete_my_avatar': 'U',
    'api_v1.user_avatar': 'U',
    'api_v1.mfa_setup': 'U',                 # F9 unit d: TOTP lifecycle (re-auth inside)
    'api_v1.mfa_enable': 'U',
    'api_v1.mfa_disable': 'U',
    'api_v1.mfa_recovery_codes': 'U',
    'api_v1.get_my_api_key': 'U',            # F9 unit h: personal read-only API key
    'api_v1.create_my_api_key': 'U',         # (re-auth inside)
    'api_v1.delete_my_api_key': 'U',
    'api_v1.list_bans': 'U',                # F2 unit a (D-F2-3)
    'api_v1.list_cards': 'U',                # F2 unit c
    'api_v1.get_card': 'U',                  # F2 unit d
    'api_v1.list_collection_groups': 'U',    # F3 unit b
    'api_v1.export_collection': 'U',         # F3 unit d
    'api_v1.preview_collection_import': 'U', # F3 unit e
    'api_v1.commit_collection_import': 'U',
    'api_v1.create_collection_line': 'U',    # F3 unit c
    'api_v1.update_collection_line': 'U',
    'api_v1.delete_collection_line': 'U',
    'api_v1.split_collection_line': 'U',
    'api_v1.bulk_collection_lines': 'U',
    'api_v1.keep_collection_playset': 'U',
    'api_v1.get_card_prices': 'U',           # F2 unit d
    'api_v1.list_products': 'U',             # F14 unit b
    'api_v1.get_product': 'U',
    'api_v1.get_product_prices': 'U',
    'api_v1.list_my_products': 'U',          # F14 unit c
    'api_v1.create_my_product': 'U',
    'api_v1.update_my_product': 'U',
    'api_v1.delete_my_product': 'U',
    'api_v1.list_locations': 'U',            # F16 unit b
    'api_v1.create_location': 'U',
    'api_v1.suggest_location_code': 'U',
    'api_v1.update_location': 'U',
    'api_v1.delete_location': 'U',
    'api_v1.reorder_locations': 'U',
    'api_v1.set_default_location': 'U',      # default location (2026-12-10, S11)
    'api_v1.get_line_locations': 'U',
    'api_v1.put_line_locations': 'U',
    'api_v1.move_line_locations': 'U',
    'api_v1.list_decks': 'U',                # F5 unit d
    'api_v1.create_deck': 'U',
    'api_v1.get_deck': 'U',
    'api_v1.update_deck': 'U',
    'api_v1.delete_deck': 'U',
    'api_v1.put_deck_content': 'U',
    'api_v1.list_deck_versions': 'U',
    'api_v1.create_deck_version': 'U',
    'api_v1.get_deck_version': 'U',
    'api_v1.restore_deck_version': 'U',
    'api_v1.diff_deck_versions': 'U',
    'api_v1.preview_deck_import': 'U',       # F5 unit e
    'api_v1.import_deck': 'U',
    'api_v1.export_deck': 'U',
    'api_v1.share_deck': 'U',                # F5 unit g
    'api_v1.unshare_deck': 'U',
    'api_v1.duplicate_deck': 'U',            # F5 duplicate
    'api_v1.deck_vs_collection_view': 'U',   # F5 unit f
    'api_v1.missing_to_wishlist': 'U',
    'api_v1.deck_to_collection_preview': 'U',  # deck to collection (2026-12-24)
    'api_v1.deck_to_collection_add': 'U',
    'api_v1.list_wishlists': 'U',            # F3-f-2 wishlists
    'api_v1.create_wishlist': 'U',
    'api_v1.update_wishlist': 'U',
    'api_v1.delete_wishlist': 'U',
    'api_v1.reorder_wishlists': 'U',
    'api_v1.list_wishlist_lines': 'U',
    'api_v1.create_wishlist_line': 'U',
    'api_v1.update_wishlist_line': 'U',
    'api_v1.delete_wishlist_line': 'U',
    'api_v1.move_wishlist_lines': 'U',
    'api_v1.list_wishlist_alerts': 'U',      # F4-g-2 wishlist price alerts
    'api_v1.wishlist_alert_lists': 'U',
    'api_v1.read_wishlist_alerts': 'U',
    # --- admin ------------------------------------------------------------
    'api_admin.*': 'A',                     # /riftbound/api/v1/admin/* (F13-a); includes
                                            # /admin/cardmarket/* (CM-a); the expansion products
                                            # list is api_admin.expansion_products (CM-f); the
                                            # missing promo cards are api_admin.promo_cards_list
                                            # and api_admin.promo_cards_create (CM-h); the
                                            # missing printings are
                                            # api_admin.missing_printings_list and
                                            # api_admin.missing_printings_create (CM-m); the
                                            # image manager is api_admin.images_summary,
                                            # api_admin.images_undo and
                                            # api_admin.images_finalize (F13-h); the card
                                            # sanity findings are
                                            # api_admin.list_card_checks (F13-i G2); the
                                            # copies of a base card are
                                            # api_admin.list_card_copies and
                                            # api_admin.apply_card_copies (F13-i G5)
}

LOGIN_PATH = '/riftbound/app/login'
API_PREFIX = '/riftbound/api/'
SESSION_PATH = '/riftbound/api/v1/auth/session'
# The old login URL: a public redirect TO the login screen, not a denial.
OLD_LOGIN = 'legacy_redirects.login'
# Endpoints that end the caller's session: always requested last.
LOGOUT_ENDPOINTS = ('api_v1.auth_logout',)
# Rules that may end the caller's own session (the sample id 1 is the user's first session,
# F9-a): checked like any U rule, then the client signs in again.
SESSION_ENDING_ENDPOINTS = ('api_v1.revoke_my_session',)
JSON = {'Accept': 'application/json'}


def classify(rule):
    """The class (P/U/A) of one rule, or raise naming it when the table has no
    entry (or more than one)."""
    matches = {pattern for pattern in MATRIX if fnmatchcase(rule.endpoint, pattern)}
    if not matches:
        raise AssertionError(
            f'unclassified rule {rule.rule!r} (endpoint {rule.endpoint!r}): '
            'add it to MATRIX in tests/test_authz_matrix.py as P, U or A')
    classes = {MATRIX[pattern] for pattern in matches}
    if len(matches) > 1:
        raise AssertionError(
            f'rule {rule.rule!r} (endpoint {rule.endpoint!r}) is classified more '
            f'than once: {sorted(matches)}')
    return classes.pop()


def sample_url(rule):
    """A concrete URL for `rule`: ints get 1, every other converter gets 'x'."""
    def fill(match):
        return '1' if match.group(0).startswith('<int:') else 'x'
    return re.sub(r'<[^>]+>', fill, rule.rule)


def method_for(rule):
    methods = rule.methods - {'HEAD', 'OPTIONS'}
    return 'GET' if 'GET' in methods else sorted(methods)[0]


def call(client, rule, **headers):
    """Request `rule` with an empty form (no JSON, no Accept unless given) so the
    answer is what a plain browser form post would get."""
    method = method_for(rule)
    url = sample_url(rule)
    if method == 'GET':
        return client.get(url, headers=headers)
    return client.open(url, method=method, data={}, headers=headers)


def is_login_redirect(resp):
    return resp.status_code == 302 and resp.headers.get('Location', '').startswith(LOGIN_PATH)


def is_json_401(resp):
    body = resp.get_json(silent=True) or {}
    return (resp.status_code == 401 and 'Location' not in resp.headers
            and body.get('success') is False and body.get('error') == 'Unauthorized')


def is_denied(resp):
    return resp.status_code in (401, 403) or is_login_redirect(resp)


@pytest.fixture
def outbound(monkeypatch):
    """Record (and refuse) every HTTP request made through `requests`."""
    calls = []

    def refuse(self, method, url, *args, **kwargs):
        calls.append((method, url))
        raise requests.ConnectionError('network disabled in tests')

    monkeypatch.setattr(requests.Session, 'request', refuse)
    return calls


@pytest.fixture
def rules(app):
    """Every rule, with the logouts last: they end the session of the client that calls them."""
    return sorted(app.url_map.iter_rules(),
                  key=lambda r: (r.endpoint in LOGOUT_ENDPOINTS, r.endpoint, r.rule))


def failures_for(rules_, wanted_class, check):
    failed = []
    for rule in rules_:
        if classify(rule) != wanted_class:
            continue
        problem = check(rule)
        if problem:
            failed.append(f'{method_for(rule)} {rule.rule} ({rule.endpoint}): {problem}')
    return failed


def expect_login_redirect(client):
    """Anonymous denial for a plain (HTML) client: a redirect to the login page,
    except under /riftbound/api/, which always answers a JSON 401."""
    def check(rule):
        resp = call(client, rule)
        if rule.rule.startswith(API_PREFIX):
            if not is_json_401(resp):
                return f'expected a JSON 401 under the API prefix, got {resp.status_code}'
        elif not is_login_redirect(resp):
            return f'expected a redirect to {LOGIN_PATH}, got {resp.status_code}'
    return check


# ---------------------------------------------------------------------------
# The table itself
# ---------------------------------------------------------------------------

class TestMatrixIsComplete:
    def test_every_rule_of_the_app_is_classified_exactly_once(self, rules):
        assert len(rules) > 60                  # the whole url_map, not an empty list
        assert {classify(rule) for rule in rules} == {'P', 'U', 'A'}

    def test_an_unclassified_rule_fails_naming_it(self):
        rule = SimpleNamespace(rule='/riftbound/brand-new', endpoint='brandnew.index')
        with pytest.raises(AssertionError) as err:
            classify(rule)
        assert '/riftbound/brand-new' in str(err.value)
        assert 'brandnew.index' in str(err.value)

    def test_a_rule_matched_by_two_entries_fails(self, monkeypatch):
        monkeypatch.setitem(MATRIX, 'api_v1.list_*', 'U')       # overlaps 'api_v1.list_bans'
        rule = SimpleNamespace(rule='/riftbound/api/v1/bans', endpoint='api_v1.list_bans')
        with pytest.raises(AssertionError, match='more than once'):
            classify(rule)

    def test_no_table_entry_is_stale(self, rules):
        for pattern in MATRIX:
            assert any(fnmatchcase(rule.endpoint, pattern) for rule in rules), (
                f'MATRIX entry {pattern!r} matches no rule; remove it')

    def test_the_old_jinja_urls_are_public_redirects(self, rules):
        redirect_rules = [r for r in rules if r.endpoint.startswith('legacy_redirects.')]
        assert len(redirect_rules) == 12
        assert {classify(r) for r in redirect_rules} == {'P'}
        assert {method_for(r) for r in redirect_rules} == {'GET'}

    def test_every_protected_rule_is_under_the_api(self, rules):
        protected = [r.rule for r in rules if classify(r) in ('U', 'A')]
        assert protected and all(rule.startswith(API_PREFIX) for rule in protected)


# ---------------------------------------------------------------------------
# Enforcement
# ---------------------------------------------------------------------------

class TestPublicRules:
    def test_anonymous_is_never_denied(self, app, client, rules, outbound):
        def check(rule):
            resp = call(client, rule)
            if rule.endpoint == OLD_LOGIN:
                # Its whole job is to send the bookmark to the login screen.
                if resp.headers.get('Location') != LOGIN_PATH:
                    return f'expected the redirect to {LOGIN_PATH}, got {resp.status_code}'
            elif is_denied(resp):
                return f'denied with {resp.status_code}'
        failed = failures_for(rules, 'P', check)
        assert not failed, '\n'.join(failed)

    def test_logged_in_users_are_not_denied_either(self, app, authenticated_client, rules, outbound):
        def check(rule):
            resp = call(authenticated_client, rule)
            if resp.status_code in (401, 403):
                return f'denied with {resp.status_code}'
        failed = failures_for(rules, 'P', check)
        assert not failed, '\n'.join(failed)


class TestSpaIsPublic:
    """HOST-1: the SPA routes are public (F1 unit b)."""

    def test_the_spa_rules_are_classified_public(self, rules):
        spa_rules = [r for r in rules if r.endpoint.startswith('spa.')]
        assert len(spa_rules) == 2
        assert {classify(r) for r in spa_rules} == {'P'}

    @pytest.mark.parametrize('url', ['/riftbound/app/', '/riftbound/app/account/interface'])
    def test_anonymous_gets_the_shell(self, spa_app, client, url):
        assert client.get(url).status_code == 200


class TestAuthenticatedRules:
    def test_anonymous_is_sent_to_the_login_page(self, app, client, rules, outbound):
        failed = failures_for(rules, 'U', expect_login_redirect(client))
        assert not failed, '\n'.join(failed)

    def test_ordinary_users_and_admins_get_through(self, app, authenticated_client,
                                                   admin_client, rules, outbound):
        def check(rule):
            for who, client, username in (('user', authenticated_client, 'testuser'),
                                          ('admin', admin_client, 'admin')):
                if rule.endpoint in LOGOUT_ENDPOINTS:
                    # An earlier logout rule ended this session: start a new one.
                    login_as(client, username)
                resp = call(client, rule)
                if rule.endpoint in LOGOUT_ENDPOINTS:
                    # Prove the logout ran with a live session: the session is gone.
                    session = client.get(SESSION_PATH).get_json()['data']
                    if resp.status_code != 200 or session['authenticated']:
                        return f'{who}: logout did not end the session'
                elif is_denied(resp):
                    return f'{who} was denied with {resp.status_code}'
                if rule.endpoint in SESSION_ENDING_ENDPOINTS:
                    login_as(client, username)
        failed = failures_for(rules, 'U', check)
        assert not failed, '\n'.join(failed)


class TestAdminRules:
    def test_anonymous_is_sent_to_the_login_page_never_403(self, app, client, rules, outbound):
        failed = failures_for(rules, 'A', expect_login_redirect(client))
        assert not failed, '\n'.join(failed)

    def test_a_plain_user_gets_403_and_causes_no_outbound_request(
            self, app, authenticated_client, rules, outbound):
        def check(rule):
            resp = call(authenticated_client, rule)
            if resp.status_code != 403:
                return f'expected 403, got {resp.status_code}'
        failed = failures_for(rules, 'A', check)
        assert not failed, '\n'.join(failed)
        assert outbound == []

    def test_an_admin_passes_the_guard(self, app, admin_client, rules, outbound):
        def check(rule):
            resp = call(admin_client, rule)
            if is_denied(resp):
                return f'admin was denied with {resp.status_code}'
        failed = failures_for(rules, 'A', check)
        assert not failed, '\n'.join(failed)


# ---------------------------------------------------------------------------
# Anonymous JSON clients (API-8, R14)
# ---------------------------------------------------------------------------

class TestAnonymousJsonClients:
    def test_every_protected_rule_answers_a_json_401(self, app, client, rules, outbound):
        def check(rule):
            resp = call(client, rule, **JSON)
            if not is_json_401(resp):
                return f'expected a JSON 401, got {resp.status_code} {resp.content_type}'
        failed = failures_for(rules, 'U', check) + failures_for(rules, 'A', check)
        assert not failed, '\n'.join(failed)

    def test_both_protected_classes_were_checked(self, rules):
        assert sum(classify(r) == 'U' for r in rules) > 10
        assert sum(classify(r) == 'A' for r in rules) > 25

    def test_a_json_body_alone_is_enough(self, app, client, rules, outbound):
        post_rules = [r for r in rules if classify(r) in ('U', 'A') and 'POST' in r.methods]
        assert len(post_rules) > 20

        def check(rule):
            resp = client.post(sample_url(rule), json={})
            if not is_json_401(resp):
                return f'expected a JSON 401, got {resp.status_code}'
        failed = failures_for(post_rules, 'U', check) + failures_for(post_rules, 'A', check)
        assert not failed, '\n'.join(failed)
        assert outbound == []

    def test_public_rules_never_answer_401_to_anonymous_json_clients(self, app, client, rules,
                                                                    outbound):
        def check(rule):
            resp = call(client, rule, **JSON)
            if resp.status_code in (401, 403):
                return f'denied with {resp.status_code}'
        failed = failures_for(rules, 'P', check)
        assert not failed, '\n'.join(failed)


# ---------------------------------------------------------------------------
# Personal API keys (F9-h S8, AC4)
# ---------------------------------------------------------------------------

UNSAFE_METHODS = ('POST', 'PUT', 'PATCH', 'DELETE')
API_V1 = '/riftbound/api/v1'
READ_ONLY = {'success': False, 'error': 'Forbidden', 'message': 'API keys can only read data',
             'code': 'api_key_read_only'}


@pytest.fixture
def admin_key(app, make_user):
    """The key of an admin: the strongest account a key can belong to."""
    from app.services import api_keys
    admin = make_user('keyadmin', is_admin=True)
    key, _ = api_keys.create(admin.id)
    return {'Authorization': f'Bearer {key}'}


def under_the_api(rule):
    return rule.rule.startswith(API_V1 + '/')


class TestApiKeys:
    def test_no_unsafe_rule_ever_accepts_a_key(self, app, admin_key, rules, outbound):
        """Every POST/PUT/PATCH/DELETE of every rule under the API, admin or not, with a valid
        key and a JSON body: 403 `api_key_read_only`, so no unsafe request ever runs with a key
        (CSRF keeps no exemption)."""
        checked, failed = 0, []
        for rule in rules:
            if not under_the_api(rule):
                continue
            for method in sorted(set(rule.methods) & set(UNSAFE_METHODS)):
                checked += 1
                resp = app.test_client().open(sample_url(rule), method=method, json={},
                                              headers=admin_key)
                if resp.status_code != 403 or resp.get_json(silent=True) != READ_ONLY:
                    failed.append(f'{method} {rule.rule}: {resp.status_code}')
        assert checked > 70
        assert not failed, '\n'.join(failed)
        assert outbound == []

    def test_every_deny_list_read_rule_refuses_a_key(self, app, admin_key, rules, outbound):
        from app.services import api_keys
        denied = [r for r in rules if under_the_api(r) and 'GET' in r.methods
                  and api_keys.is_denied(sample_url(r), r.rule)]
        assert {r.endpoint for r in denied} >= {
            'api_v1.auth_session', 'api_v1.auth_captcha', 'api_v1.get_me',
            'api_v1.list_my_sessions', 'api_v1.get_my_api_key'}
        assert sum(r.endpoint.startswith('api_admin.') for r in denied) > 15
        failed = []
        for rule in denied:
            resp = app.test_client().get(sample_url(rule), headers=admin_key)
            if resp.status_code != 403 or resp.get_json(silent=True) != READ_ONLY:
                failed.append(f'GET {rule.rule}: {resp.status_code}')
        assert not failed, '\n'.join(failed)
        assert outbound == []

    def test_every_other_read_rule_lets_a_key_in(self, app, admin_key, rules, outbound):
        from app.services import api_keys
        readable = [r for r in rules if under_the_api(r) and 'GET' in r.methods
                    and not api_keys.is_denied(sample_url(r), r.rule)]
        assert {classify(r) for r in readable} == {'P', 'U'}
        failed = []
        for rule in readable:
            resp = app.test_client().get(sample_url(rule), headers=admin_key)
            if resp.status_code in (401, 403):
                failed.append(f'GET {rule.rule}: {resp.status_code}')
            elif resp.headers.getlist('Set-Cookie'):
                failed.append(f'GET {rule.rule}: sets a cookie')
        assert not failed, '\n'.join(failed)
