"""F12-a S13: `flask config check`.

Two ways in: the command of a normal app (Click runner, environment from `clean_env`), and a real
`flask config check` process for an environment the app itself would refuse to start with.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.cli.config import is_config_check

ROOT = Path(__file__).resolve().parent.parent
STRONG = 'a-strong-secret-key-of-more-than-thirty-two-characters'
LEAK = 'PLEASE-NEVER-PRINT-ME-0123456789-abcdefghijklmnop'


def _totp_key():
    from cryptography.fernet import Fernet
    return Fernet.generate_key().decode()


def _sound(clean_env, **extra):
    env = {'RB_ENV': 'production', 'SECRET_KEY': STRONG,
           'DATABASE_URL': 'postgresql+psycopg://u:pw-VALUE@h/db',
           'TOTP_ENCRYPTION_KEY': _totp_key(), 'RB_WORKERS': '3'}
    env.update(extra)
    for name, value in env.items():
        if value is None:
            clean_env.delenv(name, raising=False)
        else:
            clean_env.setenv(name, value)
    return env


def _run(app):
    return app.test_cli_runner().invoke(args=['config', 'check'])


class TestOutput:
    def test_a_sound_production_environment(self, app, clean_env):
        env = _sound(clean_env)
        result = _run(app)
        assert result.exit_code == 0, result.output
        lines = result.output.splitlines()
        assert lines[0] == 'OK   RB_ENV'
        assert 'OK   SECRET_KEY' in lines
        assert 'OK   DATABASE_URL' in lines
        assert 'OK   TOTP_ENCRYPTION_KEY' in lines
        assert 'OK   RB_BIND' in lines
        assert 'OK   RB_WORKERS' in lines
        assert 'OK   RB_THREADS' in lines           # F12-c S4.3
        assert 'OK   RB_TIMEOUT' in lines
        assert lines[-1] == 'Result: 0 FAIL, 0 WARN (RB_ENV=production)'
        for value in env.values():
            if value not in ('production', '3'):
                assert value not in result.output
        assert 'pw-VALUE' not in result.output

    def test_rb_env_unset_is_a_warning(self, app, clean_env):
        _sound(clean_env, RB_ENV=None)
        result = _run(app)
        assert result.exit_code == 0
        assert 'WARN RB_ENV is not set: production assumed' in result.output.splitlines()
        assert result.output.splitlines()[-1] == 'Result: 0 FAIL, 1 WARN (RB_ENV=production)'

    def test_failures_exit_one_and_print_names_only(self, app, clean_env):
        _sound(clean_env, SECRET_KEY='short-' + LEAK[:10], TOTP_ENCRYPTION_KEY=LEAK,
               ALTCHA_HMAC_KEY='altcha-' + LEAK[:8], RB_BIND='nonsense ' + LEAK)
        result = _run(app)
        assert result.exit_code == 1
        lines = result.output.splitlines()
        assert 'FAIL SECRET_KEY is too short (minimum 32 characters)' in lines
        assert 'FAIL TOTP_ENCRYPTION_KEY is not a valid key' in lines
        assert 'FAIL ALTCHA_HMAC_KEY is too short (minimum 32 characters)' in lines
        assert 'FAIL RB_BIND must be HOST:PORT or unix:/absolute/path' in lines
        assert lines[-1] == 'Result: 4 FAIL, 0 WARN (RB_ENV=production)'
        assert LEAK[:8] not in result.output

    def test_warnings_alone_exit_zero(self, app, clean_env):
        _sound(clean_env, WTF_CSRF_ENABLED='false', SPA_CSP='off', PROXY_FIX_X_FOR='2')
        result = _run(app)
        assert result.exit_code == 0
        lines = result.output.splitlines()
        assert 'WARN WTF_CSRF_ENABLED is switched off: a kill switch for rollback, not a normal setting' in lines
        assert 'WARN SPA_CSP is off in production' in lines
        assert 'WARN PROXY_FIX_X_FOR is not 1: one proxy hop is expected (F12-R6)' in lines
        assert lines[-1] == 'Result: 0 FAIL, 3 WARN (RB_ENV=production)'

    def test_an_invalid_rb_env(self, app, clean_env):
        _sound(clean_env, RB_ENV='prod-' + LEAK[:6])
        result = _run(app)
        assert result.exit_code == 1
        assert result.output.splitlines() == [
            'FAIL RB_ENV is not valid; allowed values: development, testing, production',
            'Result: 1 FAIL, 0 WARN (RB_ENV=?)']

    def test_a_setting_that_cannot_be_parsed_stops_the_other_checks(self, app, clean_env):
        _sound(clean_env, SPA_CSP='bogus')
        result = _run(app)
        assert result.exit_code == 1
        assert result.output.splitlines() == [
            'OK   RB_ENV',
            'FAIL SPA_CSP must be report-only, enforce or off',
            'Result: 1 FAIL, 0 WARN (RB_ENV=production)']

    def test_flask_debug_on_in_production(self, app, clean_env):
        _sound(clean_env, FLASK_DEBUG='1')
        result = _run(app)
        assert result.exit_code == 1
        assert ('FAIL DEBUG must be off in production (unset FLASK_DEBUG)'
                in result.output.splitlines())

    @pytest.mark.parametrize('name, value, message', [
        ('RB_THREADS', '33', 'FAIL RB_THREADS must be an integer from 1 to 32'),
        ('RB_TIMEOUT', '29', 'FAIL RB_TIMEOUT must be an integer from 30 to 600'),
    ])
    def test_threads_and_timeout_out_of_range(self, app, clean_env, name, value, message):
        """F12-c S4.3: names only, never the value."""
        _sound(clean_env, **{name: value})
        result = _run(app)
        assert result.exit_code == 1
        lines = result.output.splitlines()
        assert message in lines
        assert lines[-1] == 'Result: 1 FAIL, 0 WARN (RB_ENV=production)'

    @pytest.mark.parametrize('name', ['RB_THREADS', 'RB_TIMEOUT'])
    def test_an_invalid_value_is_never_printed(self, app, clean_env, name):
        _sound(clean_env, **{name: LEAK[:12]})
        result = _run(app)
        assert result.exit_code == 1
        assert LEAK[:12] not in result.output

    def test_threads_and_timeout_set(self, app, clean_env):
        _sound(clean_env, RB_THREADS='4', RB_TIMEOUT='300')
        result = _run(app)
        assert result.exit_code == 0, result.output
        assert {'OK   RB_THREADS', 'OK   RB_TIMEOUT'} <= set(result.output.splitlines())

    def test_rb_workers_out_of_range(self, app, clean_env):
        _sound(clean_env, RB_WORKERS='0')
        result = _run(app)
        assert result.exit_code == 1
        assert 'FAIL RB_WORKERS must be an integer from 1 to 64' in result.output.splitlines()


class TestInvocation:
    @pytest.mark.parametrize('argv', [
        ['/srv/rb/venv/bin/flask', 'config', 'check'],
        ['flask', '--app', 'wsgi', 'config', 'check'],
        ['flask', '-A', 'wsgi.py', '--env-file', 'x.env', 'config', 'check'],
        ['/usr/lib/python3/site-packages/flask/__main__.py', 'config', 'check'],
    ])
    def test_detected(self, argv):
        assert is_config_check(argv) is True

    @pytest.mark.parametrize('argv', [
        ['flask', 'config'], ['flask', 'jobs', 'run-pending'], ['flask', 'db', 'check'],
        ['gunicorn', 'config', 'check'], ['pytest', 'config', 'check'], [],
        ['flask', 'users', 'config', 'check'],
    ])
    def test_not_detected(self, argv):
        assert is_config_check(argv) is False


def _process(extra_env):
    """A real `flask config check` from the repo root, no `.env`/`.flaskenv` read."""
    env = {'PATH': os.environ.get('PATH', ''), 'FLASK_SKIP_DOTENV': '1', 'FLASK_APP': 'wsgi.py',
           'RB_WORKERS': '3'}
    env.update(extra_env)
    return subprocess.run([sys.executable, '-m', 'flask', 'config', 'check'], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=120)


class TestWhenTheAppCannotStart:
    def test_a_weak_secret_is_reported_not_raised(self):
        done = _process({'RB_ENV': 'production', 'SECRET_KEY': LEAK[:20],
                         'DATABASE_URL': 'sqlite:///:memory:'})
        assert done.returncode == 1, done.stderr
        assert 'Traceback' not in done.stderr
        lines = done.stdout.splitlines()
        assert 'FAIL SECRET_KEY is too short (minimum 32 characters)' in lines
        assert 'FAIL TOTP_ENCRYPTION_KEY is missing' in lines
        assert lines[-1] == 'Result: 2 FAIL, 0 WARN (RB_ENV=production)'
        assert LEAK[:20] not in done.stdout + done.stderr

    def test_an_unparseable_setting_is_reported_not_raised(self):
        done = _process({'RB_ENV': 'production', 'AVATAR_DIR': 'relative/' + LEAK[:6]})
        assert done.returncode == 1, done.stderr
        assert 'Traceback' not in done.stderr
        assert 'FAIL AVATAR_DIR must be an absolute path' in done.stdout.splitlines()
        assert LEAK[:6] not in done.stdout + done.stderr

    def test_a_sound_environment_exits_zero(self):
        done = _process({'RB_ENV': 'production', 'SECRET_KEY': STRONG,
                         'DATABASE_URL': 'sqlite:///:memory:', 'TOTP_ENCRYPTION_KEY': _totp_key()})
        assert done.returncode == 0, done.stdout + done.stderr
        assert done.stdout.splitlines()[-1] == 'Result: 0 FAIL, 0 WARN (RB_ENV=production)'


class TestMonitoring:
    """F12-e S3.4: the monitoring variables as information, never FAIL, names only."""

    NAMES = ('ALERT_WEBHOOK_URL', 'ALERT_WEBHOOK_FORMAT', 'ALERT_DEDUP_MINUTES',
             'HEARTBEAT_URL_DAILY_PRICES', 'HEARTBEAT_URL_RIOT_SYNC', 'HEARTBEAT_URL_FOO')

    def _env(self, clean_env, **extra):
        for name in self.NAMES:
            clean_env.delenv(name, raising=False)
        return _sound(clean_env, **extra)

    def test_all_unset(self, app, clean_env):
        self._env(clean_env)
        result = _run(app)
        assert result.exit_code == 0, result.output
        lines = result.output.splitlines()
        assert lines[-5:] == [
            'OK   ALERT_WEBHOOK_URL (not set: alerts only in the journal)',
            'OK   ALERT_WEBHOOK_FORMAT',
            'OK   ALERT_DEDUP_MINUTES',
            'OK   HEARTBEAT_URL_<KIND> (none set)',
            'Result: 0 FAIL, 0 WARN (RB_ENV=production)']

    def test_all_set(self, app, clean_env):
        self._env(clean_env, ALERT_WEBHOOK_URL='https://hooks.example.test/' + LEAK,
                  ALERT_WEBHOOK_FORMAT='generic', ALERT_DEDUP_MINUTES='0',
                  HEARTBEAT_URL_RIOT_SYNC='https://hc.example.test/' + LEAK,
                  HEARTBEAT_URL_DAILY_PRICES='http://hc.example.test/' + LEAK)
        result = _run(app)
        assert result.exit_code == 0, result.output
        lines = result.output.splitlines()
        assert 'OK   ALERT_WEBHOOK_URL (set)' in lines
        assert 'OK   HEARTBEAT_URL_<KIND> (set: DAILY_PRICES, RIOT_SYNC)' in lines
        assert lines[-1] == 'Result: 0 FAIL, 0 WARN (RB_ENV=production)'
        assert LEAK[:8] not in result.output and 'example.test' not in result.output

    def test_bad_values_are_warnings(self, app, clean_env):
        self._env(clean_env, ALERT_WEBHOOK_URL='ftp://' + LEAK, ALERT_WEBHOOK_FORMAT='slack',
                  ALERT_DEDUP_MINUTES='soon', HEARTBEAT_URL_FOO='file:///' + LEAK,
                  HEARTBEAT_URL_DAILY_PRICES='https://hc.example.test/x')
        result = _run(app)
        assert result.exit_code == 0, result.output
        lines = result.output.splitlines()
        for line in ('WARN ALERT_WEBHOOK_URL must start with https:// or http://',
                     'WARN ALERT_WEBHOOK_FORMAT must be discord or generic',
                     'WARN ALERT_DEDUP_MINUTES must be a whole number from 0 to 10080',
                     'WARN HEARTBEAT_URL_FOO must start with https:// or http://',
                     'OK   HEARTBEAT_URL_<KIND> (set: DAILY_PRICES)'):
            assert line in lines, line
        assert lines[-1] == 'Result: 0 FAIL, 4 WARN (RB_ENV=production)'
        assert LEAK[:8] not in result.output and 'slack' not in result.output
