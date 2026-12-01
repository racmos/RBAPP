"""F12-f S3: the production Nginx template (`docs/nginx_config`) and the go-live guide
(`docs/production.md`).

Re-creates the guard M-a removed (`tests/test_nginx_config_doc.py`). The template is a document
the owner applies on another host; this test reads it as text, never runs Nginx. Each number that
comes from the app (body sizes, rate-limit bursts, long routes) is read from the code, so a change
to a limit there fails here until the template follows.
"""
import math
import re
from pathlib import Path

import pytest

from app.api.v1 import decks as decks_api
from app.schemas.validators import DECK_TEXT_MAX_BYTES
from app.services import account, auth, avatars, collection_import, image_upload, mfa

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / 'docs' / 'nginx_config'
GUIDE = ROOT / 'docs' / 'production.md'
RUNBOOK = ROOT / 'docs' / 'knowledge' / 'ops-runbook.md'
MIB = 1024 * 1024
UPSTREAM = 'http://riftbound_app'

IPV4 = re.compile(r'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])')
# An IPv6 literal: three or more hex groups (`2001:db8:0:0:0:0:0:1`) or a `::` form (`fe80::1`,
# `::1`). The unspecified `[::]` of a `listen` line is removed before the check.
IPV6 = re.compile(r'(?<![\w:])(?:[0-9A-Fa-f]{1,4}:){2,7}[0-9A-Fa-f]{1,4}(?![\w:])'
                  r'|(?<![\w:])(?=[0-9A-Fa-f:]*::)[0-9A-Fa-f:]{3,}(?![\w:])')
REAL_HOST = re.compile(
    r'\b[a-z0-9][a-z0-9-]*\.(?:[a-z0-9-]+\.)*'
    r'(?:com|net|org|es|eu|io|dev|app|gg|info|xyz|me|co|uk|de|fr|cloud|site|online|lan|home|internal)\b',
    re.IGNORECASE)


# --- parsing helpers ---------------------------------------------------------------------------

def _raw():
    return TEMPLATE.read_text(encoding='utf-8')


def _strip_comments(text):
    return '\n'.join(line.split('#', 1)[0] for line in text.splitlines())


def _comments(text):
    return '\n'.join(line.split('#', 1)[1] for line in text.splitlines() if '#' in line)


def _blocks(text, keyword):
    """Every `<keyword> <header> { <body> }` of `text` (comments already removed), nested
    blocks included in the body."""
    found = []
    for match in re.finditer(rf'(?<![\w$]){keyword}\b([^{{;]*)\{{', text):
        depth, start = 1, match.end()
        pos = start
        while depth:
            char = text[pos]
            depth += char == '{'
            depth -= char == '}'
            pos += 1
        found.append((match.group(1).strip(), text[start:pos - 1]))
    return found


def _own(body):
    """The directives of a block body, without its nested blocks."""
    out, depth = [], 0
    for char in body:
        depth += char == '{'
        if depth == 0:
            out.append(char)
        depth -= char == '}'
    return re.sub(r'[^\n;]*\{', '', ''.join(out))


def _directive(body, name):
    """Values of the directive `name` in a block body (its own level only)."""
    return [m.group(1).strip() for m in re.finditer(rf'(?<![\w$]){name}\s+([^;]*);', _own(body))]


def _active():
    return _strip_comments(_raw())


def _tls_server():
    servers = [body for _, body in _blocks(_active(), 'server')
               if any('443' in v for v in _directive(body, 'listen'))]
    assert len(servers) == 1, 'exactly one TLS server block'
    return servers[0]


def _locations():
    return _blocks(_tls_server(), 'location')


def _matched_location(path):
    """The location Nginx picks for `path`: exact, then the longest prefix (`^~` stops),
    then the first regex in file order, else the longest prefix."""
    exact, prefixes, regexes = [], [], []
    for header, body in _locations():
        parts = header.split(None, 1)
        if parts[0] == '=':
            if parts[1] == path:
                exact.append((header, body))
        elif parts[0] in ('~', '~*'):
            flags = re.IGNORECASE if parts[0] == '~*' else 0
            if re.search(parts[1], path, flags):
                regexes.append((header, body))
        else:
            prefix = parts[1] if parts[0] == '^~' else parts[0]
            if path.startswith(prefix):
                prefixes.append((len(prefix), parts[0] == '^~', header, body))
    if exact:
        return exact[0]
    longest = max(prefixes, default=None)
    if longest and longest[1]:
        return longest[2], longest[3]
    if regexes:
        return regexes[0]
    assert longest, f'no location covers {path}'
    return longest[2], longest[3]


def _effective(path, name):
    """The value of `name` for a request to `path`: its location's own, else the server's."""
    _, body = _matched_location(path)
    own = _directive(body, name)
    return own[-1] if own else _directive(_tls_server(), name)[-1]


def _route_exists(app, path, method):
    app.url_map.bind('localhost').match(path, method=method)


def _python_regex(pattern):
    """Nginx (PCRE) named groups `(?<name>...)` in Python's spelling `(?P<name>...)`."""
    return re.sub(r'\(\?<(?=[A-Za-z])', '(?P<', pattern)


def _first_window_count(limit):
    """`10/minute;50/hour` → 10, `60 per minute` → 60: the requests of the shortest window."""
    return int(re.match(r'\s*(\d+)', limit.split(';')[0]).group(1))


# --- S1: redirect, TLS, proxy headers, upstream --------------------------------------------------

def test_template_keeps_crlf_line_endings():
    data = TEMPLATE.read_bytes()
    assert data.count(b'\n') == data.count(b'\r\n')


def test_http_redirects_to_https_with_301():
    plain = [body for _, body in _blocks(_active(), 'server')
             if any(v.split()[0].endswith('80') for v in _directive(body, 'listen'))]
    assert len(plain) == 1
    body = plain[0]
    assert _directive(body, 'server_name') == ['<PUBLIC_HOST>']
    assert 'return 301 https://<PUBLIC_HOST>$request_uri;' in body


def test_tls_settings():
    server = _tls_server()
    assert _directive(server, 'server_name') == ['<PUBLIC_HOST>']
    assert _directive(server, 'ssl_protocols') == ['TLSv1.2 TLSv1.3']
    assert not re.search(r'TLSv1(?:\.1)?(?![.\d])', _active()), 'TLS 1.0 / 1.1 never enabled'
    assert _directive(server, 'ssl_session_cache')[0].startswith('shared:')
    assert _directive(server, 'ssl_session_tickets') == ['off']
    ciphers = _directive(server, 'ssl_ciphers')[0]
    assert ciphers.startswith('ECDHE-') and 'CBC' not in ciphers and 'RC4' not in ciphers
    for name in ('ssl_certificate', 'ssl_certificate_key'):
        assert _directive(server, name)[0].startswith('<CERT_DIR>/')
    assert 'ssl_stapling' in _raw(), 'OCSP stapling is documented'


def test_server_tokens_off_in_both_servers():
    servers = _blocks(_active(), 'server')
    assert len(servers) == 2
    for _, body in servers:
        assert _directive(body, 'server_tokens') == ['off']


def test_proxy_headers_once_at_server_level():
    headers = _directive(_tls_server(), 'proxy_set_header')
    for expected in ('Host $host', 'X-Forwarded-For $proxy_add_x_forwarded_for',
                     'X-Forwarded-Proto $scheme', 'X-Forwarded-Host $host', 'X-Real-IP $remote_addr',
                     'X-Request-ID $request_id', 'Connection ""'):
        assert expected in headers, expected
    assert _directive(_tls_server(), 'proxy_http_version') == ['1.1']
    for header, body in _locations():
        assert not _directive(body, 'proxy_set_header'), f'{header} would drop the server headers'
    active = _active().lower()
    assert 'proxy_set_header referer' not in active, 'Referer is never stripped or rewritten'
    assert 'referrer-policy' not in active


def test_one_upstream_on_port_5000_with_keepalive():
    upstreams = _blocks(_active(), 'upstream')
    assert [name for name, _ in upstreams] == ['riftbound_app']
    body = upstreams[0][1]
    assert _directive(body, 'server') == ['<APP_HOST>:5000']
    assert int(_directive(body, 'keepalive')[0]) > 0


def test_every_proxy_pass_goes_to_the_one_upstream():
    """Owner answer 2026-12-01 (option A): several `proxy_pass` lines, all to `riftbound_app`;
    nothing is served from disk and nothing is cached by Nginx."""
    active = _active()
    passes = re.findall(r'proxy_pass\s+([^;]+);', active)
    assert passes and set(passes) == {UPSTREAM}
    for header, body in _locations():
        assert _directive(body, 'proxy_pass') == [UPSTREAM], header
    for forbidden in ('root', 'alias', 'try_files', 'proxy_cache_path', 'expires', 'add_header'):
        assert not re.search(rf'(?<![\w$]){forbidden}\s', active), forbidden
    assert set(re.findall(r'(?<![\w$])proxy_cache\s+([^;]+);', active)) == {'off'}


def test_service_worker_and_media_locations():
    header, body = _matched_location('/riftbound/app/sw.js')
    assert header == '= /riftbound/app/sw.js'
    assert _directive(body, 'proxy_cache') == ['off']
    header, body = _matched_location('/riftbound/media/cards/ogn/ogn_1.webp')
    assert header == '/riftbound/media/'
    assert _matched_location('/riftbound/media/products/1.webp')[0] == '/riftbound/media/'


# --- S1: body sizes per location, from the code ---------------------------------------------------

BODY_SIZES = [
    # (path, method, expected value, source in the code)
    ('/riftbound/api/v1/me/avatar', 'POST',
     f'{math.ceil(avatars.MAX_BODY_BYTES / MIB)}m', 'avatars.MAX_BODY_BYTES'),
    ('/riftbound/api/v1/admin/cards/OGN/66/image', 'POST',
     f'{image_upload.MAX_FILE_MB + 1}m', 'image_upload.MAX_FILE_MB + 1 MB multipart'),
    ('/riftbound/api/v1/admin/cards/PLAT/sfd189/image', 'POST',
     f'{image_upload.MAX_FILE_MB + 1}m', 'image_upload.MAX_FILE_MB + 1 MB multipart'),
    ('/riftbound/api/v1/admin/products/123/image', 'POST',
     f'{image_upload.MAX_FILE_MB + 1}m', 'image_upload.MAX_FILE_MB + 1 MB multipart'),
    ('/riftbound/api/v1/collection/import/preview', 'POST',
     f'{math.ceil(collection_import.MAX_BYTES * 3 / 2 / MIB)}m', 'collection_import.MAX_BYTES x 1.5 (JSON)'),
    ('/riftbound/api/v1/decks/import/preview', 'POST',
     f'{2 * DECK_TEXT_MAX_BYTES // 1024}k', 'DECK_TEXT_MAX_BYTES x 2 (JSON)'),
    ('/riftbound/api/v1/decks/import', 'POST',
     f'{2 * DECK_TEXT_MAX_BYTES // 1024}k', 'DECK_TEXT_MAX_BYTES x 2 (JSON)'),
]


def test_default_body_size_is_one_megabyte():
    assert _directive(_tls_server(), 'client_max_body_size') == ['1m']
    for path in ('/riftbound/api/v1/collection', '/riftbound/api/v1/auth/login',
                 '/riftbound/api/v1/admin/riot/changes/bulk', '/riftbound/app/'):
        assert _effective(path, 'client_max_body_size') == '1m', path


@pytest.mark.parametrize('path, method, expected, source', BODY_SIZES)
def test_body_size_per_location_matches_the_code(app, path, method, expected, source):
    _route_exists(app, path, method)
    assert _effective(path, 'client_max_body_size') == expected, source


def test_upload_limits_the_template_was_written_for():
    """If one of these changes, re-derive the value in `docs/nginx_config` and BODY_SIZES."""
    assert avatars.MAX_BODY_BYTES == 5 * MIB + 64 * 1024
    assert image_upload.MAX_FILE_MB == 10
    assert collection_import.MAX_BYTES == 2 * MIB
    assert DECK_TEXT_MAX_BYTES == 64 * 1024


# --- S1: timeouts --------------------------------------------------------------------------------

LONG_ROUTES = [  # finding of F12-c (`docs/requirements/F12/F12-c-deploy-script.md`)
    ('/riftbound/api/v1/admin/riot/changes/bulk', 'POST'),
    ('/riftbound/api/v1/admin/cardmarket/auto-match/preview', 'POST'),
    ('/riftbound/api/v1/admin/cardmarket/auto-match/apply', 'POST'),
    ('/riftbound/api/v1/admin/cardmarket/review', 'GET'),
]


def test_default_read_timeout_is_60_seconds():
    assert _directive(_tls_server(), 'proxy_read_timeout') == ['60s']
    for path in ('/riftbound/api/v1/admin/riot/changes/7/approve', '/riftbound/api/v1/cards',
                 '/riftbound/api/v1/admin/cardmarket/unmatched', '/riftbound/app/'):
        assert _effective(path, 'proxy_read_timeout') == '60s', path


@pytest.mark.parametrize('path, method', LONG_ROUTES)
def test_long_admin_routes_get_300_seconds(app, path, method):
    _route_exists(app, path, method)
    assert _effective(path, 'proxy_read_timeout') == '300s'


def test_only_one_location_raises_the_timeout():
    raised = [header for header, body in _locations() if _directive(body, 'proxy_read_timeout')]
    assert len(raised) == 1


# --- S1: rate-limit zones ------------------------------------------------------------------------

ZONES = {
    # zone: (rate, burst, the app limit of the shortest window, a path it covers, method)
    'rb_auth': ('20r/m', 10, auth.LOGIN_RATE_LIMIT, '/riftbound/api/v1/auth/login', 'POST'),
    'rb_mfa': ('10r/m', 10, auth.MFA_SIGNIN_RATE_LIMIT, '/riftbound/api/v1/auth/mfa', 'POST'),
    'rb_2fa': ('1r/m', 20, mfa.MFA_RATE_LIMIT, '/riftbound/api/v1/me/2fa/setup', 'POST'),
    'rb_reauth': ('1r/m', 20, account.REAUTH_RATE_LIMIT, '/riftbound/api/v1/me/reauth', 'POST'),
    'rb_apikey': ('1r/m', 10, None, '/riftbound/api/v1/me/api-key', 'POST'),
    'rb_public': ('60r/m', 60, decks_api.PUBLIC_DECK_RATE_LIMIT,
                  '/riftbound/api/v1/public/decks/AbCdEfGhIjKlMnOpQrStUv', 'GET'),
}


def _zones():
    out = {}
    for match in re.finditer(r'limit_req_zone\s+\$(\w+)\s+zone=(\w+):\d+m\s+rate=(\w+/\w);', _active()):
        out[match.group(2)] = (match.group(1), match.group(3))
    return out


def _key_map(variable):
    """The regex of the one non-default entry of `map "$request_method:$uri" $<variable>`."""
    for header, body in _blocks(_active(), 'map'):
        if header.split()[-1] == f'${variable}':
            assert header.split()[0] == '"$request_method:$uri"'
            entries = re.findall(r'"~([^"]+)"\s+\$binary_remote_addr;', body)
            assert _directive(body, 'default') == ['""']
            return entries
    raise AssertionError(f'no map for ${variable}')


def test_zone_set():
    assert set(_zones()) == set(ZONES)
    assert _directive(_tls_server(), 'limit_req_status') == ['429']


@pytest.mark.parametrize('zone', sorted(ZONES))
def test_zone_rate_burst_and_key(app, zone):
    rate, burst, app_limit, path, method = ZONES[zone]
    variable, actual_rate = _zones()[zone]
    assert actual_rate == rate
    used = [v for v in _directive(_tls_server(), 'limit_req') if v.split()[0] == f'zone={zone}']
    assert used == [f'zone={zone} burst={burst} nodelay']
    if app_limit is not None:
        # A legitimate client meets the app's own message (with its code) before Nginx's 429.
        assert burst + 1 >= _first_window_count(app_limit)
    _route_exists(app, path, method)
    assert any(re.search(entry, f'{method}:{path}') for entry in _key_map(variable))
    assert not any(re.search(entry, f'GET:/riftbound/api/v1/cards') for entry in _key_map(variable))


def test_limit_req_only_at_server_level():
    """A `limit_req` inside a location would drop every server-level one there."""
    for header, body in _locations():
        assert not _directive(body, 'limit_req'), header


# --- S1: gzip, security headers, HSTS, logs --------------------------------------------------------

def test_gzip_for_text_types_only():
    server = _tls_server()
    assert _directive(server, 'gzip') == ['on']
    types = _directive(server, 'gzip_types')[0].split()
    for expected in ('text/css', 'application/javascript', 'application/json',
                     'application/manifest+json', 'image/svg+xml'):
        assert expected in types
    assert not [t for t in types if t.startswith('image/') and t != 'image/svg+xml']


def test_the_app_sets_the_security_headers_not_nginx():
    active = _active().lower()
    for header in ('x-frame-options', 'x-content-type-options', 'permissions-policy',
                   'content-security-policy'):
        assert header not in active, header


def test_hsts_is_only_a_comment():
    assert 'Strict-Transport-Security' not in _active()
    comments = _comments(_raw())
    assert 'add_header Strict-Transport-Security "max-age=31536000" always;' in comments
    assert 'one-way' in comments.lower()


def test_access_log_has_no_query_string():
    formats = re.findall(r'log_format\s+(\w+)((?:\s+\'[^\']*\')+)\s*;', _active())
    assert formats, 'a log_format is defined'
    for name, text in formats:
        for forbidden in (r'\$request_uri', r'\$args', r'\$query_string', r'\$arg_\w+',
                          r'\$request(?![_a-z])', r'\$http_referer', r'\$http_cookie',
                          r'\$http_authorization'):
            assert not re.search(forbidden, text), f'{name}: {forbidden}'
        assert '$rb_log_uri' in text and '$request_id' in text
    logs = _directive(_tls_server(), 'access_log')
    assert logs and all(v.startswith('<NGINX_LOG_DIR>/') and v.split()[1] in dict(formats) for v in logs)


def test_share_slugs_are_masked_in_the_access_log():
    for header, body in _blocks(_active(), 'map'):
        if header.split() == ['$uri', '$rb_log_uri']:
            entries = re.findall(r'"~([^"]+)"\s+"([^"]+)";', body)
            break
    else:
        raise AssertionError('no map $uri $rb_log_uri')
    for path in ('/riftbound/app/d/AbCdEfGhIjKlMnOpQrStUv',
                 '/riftbound/api/v1/public/decks/AbCdEfGhIjKlMnOpQrStUv'):
        hits = [value for pattern, value in entries if re.search(_python_regex(pattern), path)]
        assert hits and ':slug' in hits[0]


def test_logrotate_snippet_daily_14_days():
    comments = _comments(_raw())
    assert '<NGINX_LOG_DIR>/riftbound.*.log {' in comments
    for line in ('daily', 'rotate 14', 'compress'):
        assert re.search(rf'(?m)^\s*{line}\s*$', comments), line


# --- S1: placeholders only ------------------------------------------------------------------------

def test_no_address_or_real_host_in_the_template():
    raw = _raw()
    assert not IPV4.findall(raw)
    assert not IPV6.findall(raw.replace('[::]', '')), IPV6.findall(raw.replace('[::]', ''))
    assert not REAL_HOST.findall(raw), REAL_HOST.findall(raw)
    assert 'example.' not in raw.lower()
    for placeholder in ('<PUBLIC_HOST>', '<APP_HOST>', '<CERT_DIR>', '<NGINX_LOG_DIR>'):
        assert placeholder in raw
    assert set(re.findall(r'<[A-Z_]+>', raw)) == {
        '<PUBLIC_HOST>', '<APP_HOST>', '<CERT_DIR>', '<NGINX_LOG_DIR>'}


# --- S2: the go-live guide ------------------------------------------------------------------------

REQUIRED_SECTIONS = (
    'Go-live switch to RB_ENV=production',
    'Backups (F12-d)',
    'Monitoring and alerts (F12-e)',
    'Content Security Policy enforcing (F12-b)',
)


def _runbook_headings():
    return {m.group(1).strip() for m in re.finditer(r'(?m)^#{2,4} (.+)$', RUNBOOK.read_text(encoding='utf-8'))}


def _guide():
    return GUIDE.read_text(encoding='utf-8')


def test_guide_links_runbook_sections_that_exist():
    text = ' '.join(_guide().split())          # a link may wrap over two lines
    linked = set(re.findall(r'ops-runbook\.md` → "([^"]+)"', text))
    for section in REQUIRED_SECTIONS:
        assert section in linked, section
    missing = sorted(linked - _runbook_headings())
    assert not missing, f'not a heading of ops-runbook.md: {missing}'


def test_guide_steps_in_order():
    numbers = [int(n) for n in re.findall(r'(?m)^## (\d+)\. ', _guide())]
    assert numbers == list(range(11))


def test_guide_has_no_address_or_real_host():
    text = _guide()
    assert not [ip for ip in IPV4.findall(text) if ip != '0.0.0.0']
    assert not REAL_HOST.findall(text), REAL_HOST.findall(text)


def test_runbook_points_to_the_guide():
    assert 'docs/production.md' in RUNBOOK.read_text(encoding='utf-8')
