"""F12-a S4-S8: request id, one access line per request, app log format, redaction."""
import json
import logging
import re

import pytest
from flask import current_app

from app.logging_setup import RequestLogMiddleware
from tests.conftest import DEFAULT_PASSWORD, login_as

HEALTH = '/riftbound/api/v1/health'
ACCESS_RE = re.compile(
    r'^(?P<time>\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z) (?P<level>INFO|WARNING|ERROR) '
    r'request_id=(?P<rid>[A-Za-z0-9._:-]{1,64}) method=(?P<method>[A-Z]+) path=(?P<path>\S+) '
    r'status=(?P<status>\d{3}) duration_ms=(?P<ms>\d+)$')
APP_LINE_RE = re.compile(
    r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z (?P<level>[A-Z]+) request_id=(?P<rid>\S+) '
    r'(?P<logger>[\w.]+): (?P<message>.*)$')


def _get(client, *args, **kwargs):
    """GET and read the body: the access line is written once the body has been sent."""
    resp = client.get(*args, **kwargs)
    resp.get_data()
    return resp


def _send(method, *args, **kwargs):
    resp = method(*args, **kwargs)
    resp.get_data()
    return resp


def _access_lines(text):
    return [ACCESS_RE.match(line) for line in text.splitlines() if ACCESS_RE.match(line)]


def _one_access(capfd):
    out = capfd.readouterr().out
    lines = _access_lines(out)
    assert len(lines) == 1, out
    return lines[0]


class TestRequestId:
    def test_a_new_id_is_generated_and_returned(self, client, capfd):
        resp = _get(client, HEALTH)
        rid = resp.headers['X-Request-ID']
        assert re.fullmatch(r'[0-9a-f]{32}', rid)
        assert _one_access(capfd)['rid'] == rid

    def test_each_request_gets_its_own_id(self, client):
        assert _get(client, HEALTH).headers['X-Request-ID'] != _get(client, HEALTH).headers[
            'X-Request-ID']

    def test_a_valid_incoming_id_is_kept(self, client, capfd):
        resp = _get(client, HEALTH, headers={'X-Request-ID': 'abc-123.DEF_4:5'})
        assert resp.headers['X-Request-ID'] == 'abc-123.DEF_4:5'
        assert _one_access(capfd)['rid'] == 'abc-123.DEF_4:5'

    @pytest.mark.parametrize('bad', ['has space', 'x' * 65, 'bad/slash', 'semi;colon', ''])
    def test_an_invalid_incoming_id_is_replaced(self, client, bad):
        rid = _get(client, HEALTH, headers={'X-Request-ID': bad}).headers['X-Request-ID']
        assert re.fullmatch(r'[0-9a-f]{32}', rid)

    @pytest.mark.parametrize('path, status', [
        ('/riftbound/api/v1/nope', 404),           # JSON error
        ('/riftbound/nope', 404),                  # HTML error page
        ('/riftbound/', 302),                      # legacy redirect
        ('/riftbound/media/cards/ogn/none.png', 404),
        ('/riftbound/api/v1/me', 401),             # login required
    ])
    def test_every_response_carries_it(self, client, path, status):
        resp = _get(client, path)
        assert resp.status_code == status
        assert re.fullmatch(r'[0-9a-f]{32}', resp.headers['X-Request-ID'])

    def test_the_api_key_gate_answer_carries_it(self, client):
        resp = _get(client, '/riftbound/api/v1/me/prefs',
                          headers={'Authorization': 'Bearer rb_live_' + '0' * 40})
        assert resp.status_code == 401
        assert 'X-Request-ID' in resp.headers

    def test_the_spa_shell_carries_it(self, spa_app):
        resp = _get(spa_app.test_client(), '/riftbound/app/')
        assert resp.status_code == 200
        assert 'X-Request-ID' in resp.headers


class TestAccessLine:
    def test_format(self, client, capfd):
        _get(client, HEALTH)
        line = _one_access(capfd)
        assert (line['level'], line['method'], line['path'], line['status']) == (
            'INFO', 'GET', HEALTH, '200')

    def test_it_goes_to_stdout_not_stderr(self, client, capfd):
        _get(client, HEALTH)
        captured = capfd.readouterr()
        assert len(_access_lines(captured.out)) == 1
        assert _access_lines(captured.err) == []

    @pytest.mark.parametrize('path, level', [
        (HEALTH, 'INFO'), ('/riftbound/', 'INFO'), ('/riftbound/api/v1/nope', 'WARNING')])
    def test_level_follows_the_status(self, client, capfd, path, level):
        _get(client, path)
        assert _one_access(capfd)['level'] == level

    def test_a_500_is_an_error_line(self, app, capfd):
        @app.get('/riftbound/api/v1/_boom')
        def _boom():
            raise RuntimeError('boom')
        resp = _get(app.test_client(), '/riftbound/api/v1/_boom')
        assert resp.status_code == 500
        line = _one_access(capfd)
        assert (line['level'], line['status']) == ('ERROR', '500')

    def test_the_query_string_is_never_logged(self, client, capfd):
        _get(client, '/riftbound/api/v1/cards?q=findme&token=zzz', headers={'Accept': 'application/json'})
        out = capfd.readouterr().out
        line = _access_lines(out)[0]
        assert line['path'] == '/riftbound/api/v1/cards'
        assert 'findme' not in out and 'zzz' not in out and '?' not in out

    @pytest.mark.parametrize('path, logged', [
        ('/riftbound/app/d/AbCdEfGhIjKlMnOpQrStUv', '/riftbound/app/d/:slug'),
        ('/riftbound/api/v1/public/decks/AbCdEfGhIjKlMnOpQrStUv',
         '/riftbound/api/v1/public/decks/:slug'),
    ])
    def test_share_slugs_are_masked(self, client, capfd, path, logged):
        _get(client, path)
        out = capfd.readouterr().out
        assert _access_lines(out)[0]['path'] == logged
        assert 'AbCdEfGhIjKlMnOpQrStUv' not in out

    def test_a_long_path_is_cut(self, client, capfd):
        _get(client, '/riftbound/' + 'a' * 400)
        path = _access_lines(capfd.readouterr().out)[0]['path']
        assert len(path) == 256
        assert path.endswith('...')

    def test_control_characters_are_escaped(self, client, capfd):
        _get(client, '/riftbound/x%0Ay%1Bz')
        out = capfd.readouterr().out
        [line] = [line for line in out.splitlines() if 'method=GET' in line]
        assert ACCESS_RE.match(line)
        assert '\\x0a' in line and '\\x1b' in line

    def test_nothing_but_the_listed_fields(self, client, capfd):
        _get(client, HEALTH, headers={'User-Agent': 'AgentSmith/1.0', 'Referer': 'https://ref.example/'},
                   environ_base={'REMOTE_ADDR': '203.0.113.77'})
        out = capfd.readouterr().out
        for value in ('AgentSmith', 'ref.example', '203.0.113.77'):
            assert value not in out


class TestMiddleware:
    """`app` is requested only so the access logger is configured (create_app does it)."""

    def test_an_escaping_exception_logs_a_500_and_is_raised(self, app, capfd):
        def broken(environ, start_response):
            raise RuntimeError('escaped')
        mw = RequestLogMiddleware(broken)
        with pytest.raises(RuntimeError):
            mw({'REQUEST_METHOD': 'GET', 'PATH_INFO': '/riftbound/x', 'SCRIPT_NAME': ''},
               lambda *a: None)
        line = _one_access(capfd)
        assert (line['status'], line['level'], line['path']) == ('500', 'ERROR', '/riftbound/x')

    def test_a_file_wrapper_body_is_returned_untouched_and_logged_at_once(self, app, capfd):
        class FileWrapper:
            def __init__(self, f, block=8192):
                self.f = f

            def __iter__(self):
                return iter([b'img'])

        body = FileWrapper(None)

        def app(environ, start_response):
            start_response('200 OK', [('Content-Type', 'image/webp')])
            return body

        headers = {}
        mw = RequestLogMiddleware(app)
        result = mw({'REQUEST_METHOD': 'GET', 'PATH_INFO': '/riftbound/media/cards/a/b.webp',
                     'SCRIPT_NAME': '', 'wsgi.file_wrapper': FileWrapper},
                    lambda status, hdrs, exc=None: headers.update(hdrs))
        assert result is body
        assert 'X-Request-ID' in headers
        assert _one_access(capfd)['status'] == '200'

    def test_logged_once_when_iterated_and_closed(self, app, capfd):
        closed = []

        class Body:
            def __iter__(self):
                return iter([b'a', b'b'])

            def close(self):
                closed.append(True)

        def app(environ, start_response):
            start_response('201 CREATED', [])
            return Body()

        result = RequestLogMiddleware(app)({'REQUEST_METHOD': 'POST', 'PATH_INFO': '/x'},
                                           lambda *a: None)
        assert b''.join(result) == b'ab'
        result.close()
        assert closed == [True]
        assert _one_access(capfd)['status'] == '201'


class TestAppLogLines:
    def test_format_and_request_id_on_stderr(self, app, capfd):
        @app.get('/riftbound/api/v1/_warn')
        def _warn():
            current_app.logger.warning('something odd')
            return {'ok': True}
        resp = _get(app.test_client(), '/riftbound/api/v1/_warn')
        err = capfd.readouterr().err
        [line] = [APP_LINE_RE.match(x) for x in err.splitlines() if 'something odd' in x]
        assert line is not None, err
        assert (line['level'], line['logger'], line['message']) == ('WARNING', 'app', 'something odd')
        assert line['rid'] == resp.headers['X-Request-ID']

    def test_outside_a_request_the_id_is_a_dash(self, app, capfd):
        logging.getLogger('app.services.jobs').warning('job note')
        err = capfd.readouterr().err
        [line] = [APP_LINE_RE.match(x) for x in err.splitlines() if 'job note' in x]
        assert (line['rid'], line['logger']) == ('-', 'app.services.jobs')

    def test_one_line_per_event_even_with_a_traceback(self, app, capfd):
        try:
            raise ValueError('first\nsecond')
        except ValueError:
            logging.getLogger('app').exception('failed\nhere')
        err = [x for x in capfd.readouterr().err.splitlines() if x.strip()]
        [line] = [x for x in err if 'failed' in x]
        assert len([x for x in err if 'Traceback' in x or 'ValueError' in x]) == 1
        assert 'failed\\nhere' in line and 'Traceback' in line and 'first\\nsecond' in line

    def test_no_double_line_from_flask_default_handler(self, app, capfd):
        with app.test_request_context('/'):
            current_app.logger.error('only once')
        err = capfd.readouterr().err
        assert err.count('only once') == 1

    def test_emails_and_api_keys_are_redacted(self, app, capfd):
        key = 'rb_live_' + 'ab12' * 10
        logging.getLogger('app').warning('user ana.lopez+x@example.org used %s', key)
        err = capfd.readouterr().err
        assert 'ana.lopez' not in err and 'example.org' not in err
        assert 'ab12ab12' not in err
        assert 'user [email] used rb_live_[redacted]' in err

    def test_a_second_app_adds_no_second_handler(self, app, capfd):
        from app import create_app
        create_app(TESTING=True, SQLALCHEMY_DATABASE_URI='sqlite:///:memory:',
                   SECRET_KEY='test-secret-key')
        logging.getLogger('app').warning('count me')
        assert capfd.readouterr().err.count('count me') == 1


class TestNothingSecretIsLogged:
    """S8: requests carrying every kind of secret; none of the values reaches any log output."""

    def test_secrets_never_reach_the_logs(self, app, client, make_user, capfd, caplog):
        from app.models import User
        from app.services import api_keys
        caplog.set_level(logging.DEBUG)

        email = 'leak.target@mail-example.net'
        password = 'Sup3r-Secret-Pass-77'
        csrf = 'CsrfTokenValue-Q9w8e7r6'
        totp = '864209'
        recovery = 'RCVY-7Q2M-ZX81'
        user = make_user('leaky', email=email, password=password)

        # login with remember: session and remember cookies exist afterwards
        resp = _send(client.post, '/riftbound/api/v1/auth/login',
                           json={'username': 'leaky', 'password': password, 'remember': True},
                           headers={'X-CSRFToken': csrf})
        assert resp.status_code == 200
        session_cookie = client.get_cookie('session').value
        remember_cookie = client.get_cookie('remember_token').value
        # wrong password, e-mail and password in the body
        _send(client.post, '/riftbound/api/v1/auth/login',
                    json={'username': email, 'password': password + 'x'},
                    headers={'X-CSRFToken': csrf})
        login_as(client, 'leaky', password=password)
        # e-mail change and a password change (body), CSRF header, query string with secrets
        _send(client.patch, f'/riftbound/api/v1/me/account?email={email}&code={totp}&token={csrf}',
                     json={'email': email, 'password': password + '!', 'current_password': password},
                     headers={'X-CSRFToken': csrf})
        # TOTP and recovery codes
        _send(client.post, '/riftbound/api/v1/auth/mfa', json={'code': totp})
        _send(client.post, '/riftbound/api/v1/auth/mfa', json={'recovery_code': recovery})
        _send(client.post, '/riftbound/api/v1/me/reauth', json={'password': password},
                    headers={'X-CSRFToken': csrf})
        # a registration with e-mail and password
        _send(client.post, '/riftbound/api/v1/auth/register',
                    json={'username': 'leaky2', 'email': 'second.' + email, 'password': password})
        # an API key, valid and invalid, on a GET and on a refused POST
        with app.app_context():
            uid = User.query.filter_by(username='leaky').one().id
        key, _ = api_keys.create(uid)
        _send(client.get, '/riftbound/api/v1/me/prefs', headers={'Authorization': f'Bearer {key}'})
        _send(client.post, '/riftbound/api/v1/me/prefs', headers={'Authorization': f'Bearer {key}'})
        _send(client.get, '/riftbound/api/v1/me', headers={'Authorization': 'Bearer rb_live_' + 'f' * 40})

        captured = capfd.readouterr()
        everything = '\n'.join([captured.out, captured.err, caplog.text,
                                *(json.dumps(r.args, default=str) for r in caplog.records
                                  if r.args)])
        assert len(_access_lines(captured.out)) >= 10      # the test really logged requests
        secrets = {
            'e-mail': email, 'e-mail local part': 'leak.target', 'password': password,
            'csrf token': csrf, 'totp code': totp, 'recovery code': recovery,
            'session cookie': session_cookie, 'remember cookie': remember_cookie,
            'api key': key, 'api key body': key[len('rb_live_'):], 'bad key': 'f' * 40,
        }
        for label, value in secrets.items():
            assert value not in everything, label
        assert user.id == uid
        assert DEFAULT_PASSWORD not in everything
