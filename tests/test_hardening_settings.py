"""F12-a S11, S12, S14: `check_settings` findings and `validate_settings` on top of them."""
import pytest

from config import ConfigError, check_settings, load_settings, validate_settings

STRONG = 'a-strong-secret-key-of-more-than-thirty-two-characters'
WEAK_ALTCHA = 'short-altcha-VALUE'


def _totp_key():
    from cryptography.fernet import Fernet
    return Fernet.generate_key().decode()


def _production(**environ):
    """Settings of a sound production environment, changed by `environ`."""
    base = {'SECRET_KEY': STRONG, 'DATABASE_URL': 'postgresql+psycopg://h/db',
            'TOTP_ENCRYPTION_KEY': _totp_key()}
    base.update(environ)
    return load_settings('production', base)


def _by_name(findings):
    return {f.name: f for f in findings}


def _levels(findings, level):
    return [f.name for f in findings if f.level == level]


class TestSoundProduction:
    def test_no_fail_and_no_warn(self):
        findings = check_settings(_production(), 'production')
        assert _levels(findings, 'FAIL') == []
        assert _levels(findings, 'WARN') == []

    def test_every_checked_variable_has_an_ok_line(self):
        names = _levels(check_settings(_production(), 'production'), 'OK')
        assert names == ['SECRET_KEY', 'DATABASE_URL', 'FLASK_DEBUG', 'TOTP_ENCRYPTION_KEY',
                         'ALTCHA_HMAC_KEY', 'SESSION_COOKIE_SECURE', 'REMEMBER_COOKIE_SECURE',
                         'WTF_CSRF_ENABLED', 'RATELIMIT_ENABLED', 'CAPTCHA_PROVIDER',
                         'PROXY_FIX_X_FOR', 'PROXY_FIX_X_PROTO', 'PROXY_FIX_X_HOST', 'SPA_CSP']

    def test_validate_passes(self):
        validate_settings(_production(), 'production')


class TestFailures:
    def test_the_existing_message_text_is_unchanged(self):
        cfg = _production(SECRET_KEY='too-short', TOTP_ENCRYPTION_KEY='')
        cfg['SQLALCHEMY_DATABASE_URI'] = None
        cfg['DEBUG'] = True
        with pytest.raises(ConfigError) as err:
            validate_settings(cfg, 'production')
        assert str(err.value) == (
            'Invalid configuration for RB_ENV=production: '
            'SECRET_KEY is too short (minimum 32 characters); DATABASE_URL is missing; '
            'DEBUG must be off in production (unset FLASK_DEBUG); TOTP_ENCRYPTION_KEY is missing. '
            'Set them in the process environment (see .env.example).')

    def test_debug_is_reported_under_flask_debug(self):
        cfg = _production()
        cfg['DEBUG'] = True
        found = _by_name(check_settings(cfg, 'production'))['FLASK_DEBUG']
        assert (found.level, found.message) == (
            'FAIL', 'DEBUG must be off in production (unset FLASK_DEBUG)')

    @pytest.mark.parametrize('value, message', [
        (WEAK_ALTCHA, 'ALTCHA_HMAC_KEY is too short (minimum 32 characters)'),
        ('change-me-change-me-change-me-change-me', 'ALTCHA_HMAC_KEY is a known default or placeholder'),
    ])
    def test_a_weak_altcha_key_stops_production(self, value, message):
        cfg = _production(ALTCHA_HMAC_KEY=value)
        found = _by_name(check_settings(cfg, 'production'))['ALTCHA_HMAC_KEY']
        assert (found.level, found.message) == ('FAIL', message)
        with pytest.raises(ConfigError) as err:
            validate_settings(cfg, 'production')
        assert message in str(err.value)
        assert value not in str(err.value)

    def test_an_unset_altcha_key_is_fine_it_is_derived(self):
        found = _by_name(check_settings(_production(), 'production'))['ALTCHA_HMAC_KEY']
        assert found.level == 'OK'
        assert found.message == 'ALTCHA_HMAC_KEY (not set: derived from SECRET_KEY)'

    def test_a_strong_altcha_key_is_fine(self):
        found = _by_name(check_settings(_production(ALTCHA_HMAC_KEY=STRONG), 'production'))
        assert found['ALTCHA_HMAC_KEY'].level == 'OK'

    def test_the_altcha_key_is_checked_only_in_production(self):
        cfg = load_settings('development', {'ALTCHA_HMAC_KEY': WEAK_ALTCHA,
                                            'DATABASE_URL': 'sqlite://'})
        assert 'ALTCHA_HMAC_KEY' not in _levels(check_settings(cfg, 'development'), 'FAIL')

    def test_testing_flag_skips_everything(self):
        validate_settings({'TESTING': True}, 'production')


class TestWarnings:
    @pytest.mark.parametrize('name', ['SESSION_COOKIE_SECURE', 'REMEMBER_COOKIE_SECURE'])
    def test_insecure_cookies_in_production(self, name):
        cfg = _production(**{name: 'false'})
        found = _by_name(check_settings(cfg, 'production'))[name]
        assert (found.level, found.message) == (
            'WARN', f'{name} is off in production: cookies travel over plain HTTP')
        validate_settings(cfg, 'production')           # a WARN never stops the app

    @pytest.mark.parametrize('name, value', [('WTF_CSRF_ENABLED', 'false'),
                                             ('RATELIMIT_ENABLED', 'false'),
                                             ('CAPTCHA_PROVIDER', 'none')])
    @pytest.mark.parametrize('env', ['production', 'development'])
    def test_kill_switches(self, name, value, env):
        environ = {'SECRET_KEY': STRONG, 'DATABASE_URL': 'sqlite://',
                   'TOTP_ENCRYPTION_KEY': _totp_key(), name: value}
        cfg = load_settings(env, environ)
        found = _by_name(check_settings(cfg, env))[name]
        assert (found.level, found.message) == (
            'WARN', f'{name} is switched off: a kill switch for rollback, not a normal setting')
        validate_settings(cfg, env)

    def test_kill_switches_are_not_reported_in_testing(self):
        cfg = load_settings('testing', {'DATABASE_URL': 'sqlite://'})
        names = {f.name for f in check_settings(cfg, 'testing')}
        assert not names & {'WTF_CSRF_ENABLED', 'RATELIMIT_ENABLED', 'CAPTCHA_PROVIDER'}

    @pytest.mark.parametrize('name', ['PROXY_FIX_X_FOR', 'PROXY_FIX_X_PROTO', 'PROXY_FIX_X_HOST'])
    @pytest.mark.parametrize('value', ['0', '2'])
    def test_proxy_hops_other_than_one(self, name, value):
        cfg = _production(**{name: value})
        found = _by_name(check_settings(cfg, 'production'))[name]
        assert (found.level, found.message) == (
            'WARN', f'{name} is not 1: one proxy hop is expected (F12-R6)')
        validate_settings(cfg, 'production')

    def test_spa_csp_off(self):
        cfg = _production(SPA_CSP='off')
        found = _by_name(check_settings(cfg, 'production'))['SPA_CSP']
        assert (found.level, found.message) == ('WARN', 'SPA_CSP is off in production')

    def test_development_without_a_totp_key(self):
        cfg = load_settings('development', {'DATABASE_URL': 'sqlite://'})
        found = _by_name(check_settings(cfg, 'development'))['TOTP_ENCRYPTION_KEY']
        assert found.level == 'WARN'
        assert found.message.startswith('TOTP_ENCRYPTION_KEY is not set')
        validate_settings(cfg, 'development')

    def test_development_has_no_production_warnings(self):
        cfg = load_settings('development', {'DATABASE_URL': 'sqlite://', 'SPA_CSP': 'off',
                                            'PROXY_FIX_X_FOR': '0',
                                            'TOTP_ENCRYPTION_KEY': _totp_key()})
        assert _levels(check_settings(cfg, 'development'), 'WARN') == []

    def test_warnings_are_not_logged_at_start_up(self, caplog):
        cfg = _production(SPA_CSP='off', PROXY_FIX_X_FOR='2', SESSION_COOKIE_SECURE='false')
        with caplog.at_level('DEBUG'):
            validate_settings(cfg, 'production')
        assert caplog.text == ''


class TestNoValues:
    def test_no_message_carries_a_value(self):
        secret = 'VALUE-THAT-MUST-NOT-LEAK'
        cfg = _production(SECRET_KEY=secret, ALTCHA_HMAC_KEY=secret + 'x',
                          TOTP_ENCRYPTION_KEY=secret)
        cfg['SQLALCHEMY_DATABASE_URI'] = None
        for finding in check_settings(cfg, 'production'):
            assert secret not in finding.message
            assert finding.message.startswith(finding.name) or finding.name == 'FLASK_DEBUG'
