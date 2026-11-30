"""F12-a S9-S10: the security headers the app sets (F12-R22)."""
import pytest
from flask import make_response

EVERY = {
    'X-Content-Type-Options': 'nosniff',
    'Referrer-Policy': 'strict-origin-when-cross-origin',
    'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
}
HTML_ONLY = {
    'X-Frame-Options': 'SAMEORIGIN',
    'Content-Security-Policy': "frame-ancestors 'self'",
}


def _assert_every(resp):
    for name, value in EVERY.items():
        assert resp.headers.getlist(name) == [value], name


def _assert_html(resp):
    _assert_every(resp)
    for name, value in HTML_ONLY.items():
        assert resp.headers.getlist(name) == [value], name


def _assert_not_html(resp):
    _assert_every(resp)
    for name in HTML_ONLY:
        assert name not in resp.headers, name


class TestNonHtml:
    def test_json_api(self, client):
        resp = client.get('/riftbound/api/v1/health')
        assert resp.mimetype == 'application/json'
        _assert_not_html(resp)

    def test_json_error(self, client):
        resp = client.get('/riftbound/api/v1/nope')
        assert resp.status_code == 404
        _assert_not_html(resp)

    def test_spa_asset(self, spa_app):
        resp = spa_app.test_client().get('/riftbound/app/assets/app-abc123.js')
        assert resp.status_code == 200
        _assert_not_html(resp)

    def test_api_key_gate_answer(self, client):
        resp = client.get('/riftbound/api/v1/me/prefs',
                          headers={'Authorization': 'Bearer rb_live_' + '0' * 40})
        assert resp.status_code == 401
        _assert_not_html(resp)


class TestHtml:
    def test_spa_shell_keeps_its_report_only_policy(self, spa_app):
        resp = spa_app.test_client().get('/riftbound/app/')
        assert resp.status_code == 200
        _assert_html(resp)
        assert 'Content-Security-Policy-Report-Only' in resp.headers

    def test_spa_shell_with_csp_off(self, spa_app):
        spa_app.config['SPA_CSP'] = 'off'
        resp = spa_app.test_client().get('/riftbound/app/collection')
        _assert_html(resp)
        assert 'Content-Security-Policy-Report-Only' not in resp.headers

    def test_error_page(self, client):
        resp = client.get('/riftbound/nope')
        assert (resp.status_code, resp.mimetype) == (404, 'text/html')
        _assert_html(resp)

    def test_redirect(self, client):
        resp = client.get('/riftbound/')
        assert resp.status_code == 302
        _assert_html(resp)

    def test_media_not_found(self, client):
        resp = client.get('/riftbound/media/cards/ogn/none.png')
        assert resp.status_code == 404
        _assert_every(resp)


class TestNeverOverwrites:
    @pytest.fixture
    def probe(self, app):
        @app.get('/riftbound/api/v1/_own_headers')
        def _own_headers():
            resp = make_response('<p>x</p>')
            resp.headers['Content-Security-Policy'] = "default-src 'self'; frame-ancestors 'none'"
            resp.headers['X-Frame-Options'] = 'DENY'
            resp.headers['Referrer-Policy'] = 'no-referrer'
            return resp
        return app.test_client()

    def test_headers_set_by_the_view_win(self, probe):
        resp = probe.get('/riftbound/api/v1/_own_headers')
        assert resp.headers.getlist('Content-Security-Policy') == [
            "default-src 'self'; frame-ancestors 'none'"]
        assert resp.headers.getlist('X-Frame-Options') == ['DENY']
        assert resp.headers.getlist('Referrer-Policy') == ['no-referrer']
        assert resp.headers.getlist('X-Content-Type-Options') == ['nosniff']
