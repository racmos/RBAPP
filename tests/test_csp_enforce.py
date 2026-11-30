"""F12-b: `SPA_CSP=enforce` (F12-R21).

S0 the one policy text, S1 the setting, S2 the headers of the app document per mode, S3 the inline
error pages, S4 `flask config check`, S5 guards on what the app document loads.
"""
import re
from pathlib import Path

import pytest
from flask import abort

from config import ConfigError, check_settings, load_settings

ROOT = Path(__file__).resolve().parent.parent

# Byte for byte the F1-g report-only text (docs/frontend.md); never invented here.
POLICY = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
          "img-src 'self' data: blob:; font-src 'self'; worker-src 'self' blob: data:; "
          "connect-src 'self'; frame-ancestors 'self'; base-uri 'self'")
FRAME_ONLY = "frame-ancestors 'self'"
ENFORCE = 'Content-Security-Policy'
REPORT_ONLY = 'Content-Security-Policy-Report-Only'
MODES = ('report-only', 'enforce', 'off')
STRONG = 'a-strong-secret-key-of-more-than-thirty-two-characters'


def _directives(policy):
    return {part.split()[0]: part.split()[1:] for part in policy.split('; ')}


def _assert_enforced(resp):
    assert resp.headers.getlist(ENFORCE) == [POLICY]
    assert REPORT_ONLY not in resp.headers
    assert resp.headers.getlist('X-Frame-Options') == ['SAMEORIGIN']


def _assert_frame_only(resp):
    assert resp.headers.getlist(ENFORCE) == [FRAME_ONLY]
    assert REPORT_ONLY not in resp.headers


def _assert_needs_nothing_forbidden(html):
    """The inline error page loads nothing and runs nothing (S3)."""
    lower = html.lower()
    for forbidden in ('<script', '<link', '<img', '<iframe', '<object', '<embed', '<base',
                      '<style', 'url(', 'http://', 'https://', 'javascript:'):
        assert forbidden not in lower, forbidden
    assert re.search(r'\son[a-z]+\s*=', lower) is None
    assert re.findall(r'href="([^"]*)"', html) in ([], ['/riftbound/app/'])
    if 'style=' in lower:
        assert "'unsafe-inline'" in _directives(POLICY)['style-src']


# --- S0: the policy -----------------------------------------------------------------------------

class TestPolicy:
    def test_one_definition_with_the_f1g_text(self):
        from app.security import APP_CSP_POLICY
        assert APP_CSP_POLICY == POLICY

    def test_allows_nothing_external(self):
        for name, sources in _directives(POLICY).items():
            for source in sources:
                assert source in ("'self'", "'unsafe-inline'", 'data:', 'blob:'), (name, source)
        assert "'unsafe-inline'" not in _directives(POLICY)['script-src']

    def test_keeps_what_the_app_needs(self):
        directives = _directives(POLICY)
        assert directives['worker-src'] == ["'self'", 'blob:', 'data:']     # ALTCHA worker (F8)
        assert directives['img-src'] == ["'self'", 'data:', 'blob:']        # QR, previews (F6)
        assert directives['frame-ancestors'] == ["'self'"]


# --- S1: the setting ----------------------------------------------------------------------------

class TestSetting:
    @pytest.mark.parametrize('raw, mode', [
        (None, 'report-only'), ('', 'report-only'), ('  ', 'report-only'),
        ('report-only', 'report-only'), ('enforce', 'enforce'), (' Enforce ', 'enforce'),
        ('ENFORCE', 'enforce'), ('off', 'off'),
    ])
    def test_accepted_values(self, raw, mode):
        environ = {'DATABASE_URL': 'sqlite://'}
        if raw is not None:
            environ['SPA_CSP'] = raw
        assert load_settings('development', environ)['SPA_CSP'] == mode

    @pytest.mark.parametrize('env', ['development', 'testing', 'production'])
    @pytest.mark.parametrize('raw', ['enforcing', 'on', 'true', 'report_only'])
    def test_any_other_value_stops_the_app_naming_the_variable_only(self, env, raw):
        with pytest.raises(ConfigError) as err:
            load_settings(env, {'DATABASE_URL': 'sqlite://', 'SPA_CSP': raw})
        assert str(err.value) == 'SPA_CSP must be report-only, enforce or off'

    def test_the_default_is_report_only(self, clean_env):
        from app import create_app
        clean_env.setenv('RB_ENV', 'testing')
        clean_env.setenv('DATABASE_URL', 'sqlite://')
        assert create_app(TESTING=True).config['SPA_CSP'] == 'report-only'


# --- S2: the app document -----------------------------------------------------------------------

DOCUMENT_PATHS = ('/riftbound/app/', '/riftbound/app/index.html', '/riftbound/app/collection',
                  '/riftbound/app/decks/12')


class TestDocument:
    @pytest.mark.parametrize('path', DOCUMENT_PATHS)
    def test_enforce_sends_the_policy_once_and_no_report_only(self, spa_app, path):
        spa_app.config['SPA_CSP'] = 'enforce'
        resp = spa_app.test_client().get(path)
        assert resp.status_code == 200
        _assert_enforced(resp)

    @pytest.mark.parametrize('path', DOCUMENT_PATHS)
    def test_report_only_is_unchanged(self, spa_app, path):
        resp = spa_app.test_client().get(path)
        assert resp.status_code == 200
        assert resp.headers.getlist(REPORT_ONLY) == [POLICY]
        assert resp.headers.getlist(ENFORCE) == [FRAME_ONLY]

    def test_off_keeps_only_the_frame_ancestors_fallback(self, spa_app):
        spa_app.config['SPA_CSP'] = 'off'
        resp = spa_app.test_client().get('/riftbound/app/')
        _assert_frame_only(resp)

    @pytest.mark.parametrize('mode', MODES)
    @pytest.mark.parametrize('path', ['/riftbound/app/assets/app-abc123.js', '/riftbound/app/sw.js',
                                      '/riftbound/app/manifest.webmanifest',
                                      '/riftbound/app/pwa-192x192.png'])
    def test_assets_never_get_a_csp(self, spa_app, mode, path):
        spa_app.config['SPA_CSP'] = mode
        resp = spa_app.test_client().get(path)
        assert resp.status_code == 200
        assert ENFORCE not in resp.headers
        assert REPORT_ONLY not in resp.headers

    @pytest.mark.parametrize('mode', MODES)
    def test_json_never_gets_a_csp(self, app, mode):
        app.config['SPA_CSP'] = mode
        client = app.test_client()
        for path in ('/riftbound/api/v1/health', '/riftbound/api/v1/nope'):
            resp = client.get(path)
            assert resp.mimetype == 'application/json'
            assert ENFORCE not in resp.headers
            assert REPORT_ONLY not in resp.headers

    @pytest.mark.parametrize('mode', MODES)
    def test_redirects_keep_only_frame_ancestors(self, app, mode):
        app.config['SPA_CSP'] = mode
        resp = app.test_client().get('/riftbound/')
        assert resp.status_code == 302
        _assert_frame_only(resp)


# --- S3: the inline error pages -----------------------------------------------------------------

@pytest.fixture
def probe_app(app):
    """`app` with a route that aborts with the status in its path (403, 405, 429...)."""
    @app.get('/riftbound/_csp_probe/<int:status>')
    def _csp_probe(status):
        abort(status)
    return app


class TestErrorPages:
    def test_404_page(self, app):
        app.config['SPA_CSP'] = 'enforce'
        resp = app.test_client().get('/riftbound/nope')
        assert (resp.status_code, resp.mimetype) == (404, 'text/html')
        _assert_enforced(resp)
        _assert_needs_nothing_forbidden(resp.get_data(as_text=True))

    def test_429_page(self, probe_app):
        probe_app.config['SPA_CSP'] = 'enforce'
        resp = probe_app.test_client().get('/riftbound/_csp_probe/429')
        assert (resp.status_code, resp.mimetype) == (429, 'text/html')
        assert resp.headers['Retry-After'].isdigit()
        _assert_enforced(resp)
        _assert_needs_nothing_forbidden(resp.get_data(as_text=True))

    @pytest.mark.parametrize('status', [400, 401, 403, 500])
    def test_other_statuses(self, probe_app, status):
        probe_app.config['SPA_CSP'] = 'enforce'
        resp = probe_app.test_client().get(f'/riftbound/_csp_probe/{status}')
        assert (resp.status_code, resp.mimetype) == (status, 'text/html')
        _assert_enforced(resp)
        _assert_needs_nothing_forbidden(resp.get_data(as_text=True))

    def test_spa_503_without_a_build(self, app, tmp_path):
        app.config.update(SPA_CSP='enforce', FRONTEND_DIST=str(tmp_path / 'no-dist'))
        resp = app.test_client().get('/riftbound/app/')
        assert (resp.status_code, resp.mimetype) == (503, 'text/html')
        assert resp.headers['Cache-Control'] == 'no-store'
        _assert_enforced(resp)
        _assert_needs_nothing_forbidden(resp.get_data(as_text=True))

    def test_spa_404_for_a_missing_file(self, spa_app):
        spa_app.config['SPA_CSP'] = 'enforce'
        resp = spa_app.test_client().get('/riftbound/app/assets/missing.js')
        assert (resp.status_code, resp.mimetype) == (404, 'text/html')
        _assert_enforced(resp)
        _assert_needs_nothing_forbidden(resp.get_data(as_text=True))

    def test_json_errors_get_no_policy(self, app, tmp_path):
        app.config.update(SPA_CSP='enforce', FRONTEND_DIST=str(tmp_path / 'no-dist'))
        resp = app.test_client().get('/riftbound/app/', headers={'Accept': 'application/json'})
        assert (resp.status_code, resp.mimetype) == (503, 'application/json')
        assert ENFORCE not in resp.headers

    @pytest.mark.parametrize('mode', ['report-only', 'off'])
    def test_unchanged_in_the_other_modes(self, probe_app, tmp_path, mode):
        probe_app.config['SPA_CSP'] = mode
        client = probe_app.test_client()
        _assert_frame_only(client.get('/riftbound/nope'))
        _assert_frame_only(client.get('/riftbound/_csp_probe/429'))
        probe_app.config['FRONTEND_DIST'] = str(tmp_path / 'no-dist')
        _assert_frame_only(client.get('/riftbound/app/'))


# --- S4: flask config check ---------------------------------------------------------------------

def _production(**environ):
    from cryptography.fernet import Fernet
    base = {'SECRET_KEY': STRONG, 'DATABASE_URL': 'postgresql+psycopg://h/db',
            'TOTP_ENCRYPTION_KEY': Fernet.generate_key().decode()}
    base.update(environ)
    return load_settings('production', base)


class TestConfigCheck:
    @pytest.mark.parametrize('raw, level, message', [
        (None, 'OK', 'SPA_CSP'),
        ('report-only', 'OK', 'SPA_CSP'),
        ('enforce', 'OK', 'SPA_CSP'),
        ('off', 'WARN', 'SPA_CSP is off in production'),
    ])
    def test_findings(self, raw, level, message):
        cfg = _production(**({'SPA_CSP': raw} if raw is not None else {}))
        found = {f.name: f for f in check_settings(cfg, 'production')}['SPA_CSP']
        assert (found.level, found.message) == (level, message)

    def test_the_command_with_enforce(self, app, clean_env):
        from cryptography.fernet import Fernet
        for name, value in {'RB_ENV': 'production', 'SECRET_KEY': STRONG,
                            'DATABASE_URL': 'postgresql+psycopg://h/db', 'RB_WORKERS': '3',
                            'TOTP_ENCRYPTION_KEY': Fernet.generate_key().decode(),
                            'SPA_CSP': 'enforce'}.items():
            clean_env.setenv(name, value)
        result = app.test_cli_runner().invoke(args=['config', 'check'])
        assert result.exit_code == 0, result.output
        lines = result.output.splitlines()
        assert 'OK   SPA_CSP' in lines
        assert lines[-1] == 'Result: 0 FAIL, 0 WARN (RB_ENV=production)'


# --- S5: what the app document loads -----------------------------------------------------------

class TestFrontendSources:
    def test_index_html_has_no_inline_script_or_handler(self):
        html = (ROOT / 'frontend' / 'index.html').read_text(encoding='utf-8')
        scripts = re.findall(r'<script\b([^>]*)>(.*?)</script>', html, flags=re.S | re.I)
        assert scripts, 'the entry script is missing'
        for attrs, body in scripts:
            assert 'src=' in attrs and body.strip() == '', 'inline script'
        assert re.search(r'<[^>]+\son[a-z]+\s*=', html, flags=re.I) is None
        assert re.search(r'(src|href)="(https?:)?//', html) is None

    def test_inline_style_is_covered_by_the_policy(self):
        html = (ROOT / 'frontend' / 'index.html').read_text(encoding='utf-8')
        if '<style' in html:
            assert "'unsafe-inline'" in _directives(POLICY)['style-src']

    def test_the_service_worker_is_registered_without_an_inline_script(self):
        options = (ROOT / 'frontend' / 'pwa-options.ts').read_text(encoding='utf-8')
        assert 'injectRegister: false' in options
