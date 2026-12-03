"""Application settings (unit a, specs CFG-1..7).

Settings come ONLY from environment variables (a git-ignored `.env` is read in
development; see `app/__init__.py`). Everything here is a pure function of the
environment mapping it receives, so it is trivially testable:

    resolve_env(environ)          -> 'development' | 'testing' | 'production'
    load_settings(env, environ)   -> dict of Flask config values
    check_settings(cfg, env)      -> findings OK / WARN / FAIL (names only, never values)
    validate_settings(cfg, env)   -> raises ConfigError on the FAIL findings
    engine_options(db_uri)        -> SQLAlchemy engine options for that URI
    server_settings(environ)      -> Gunicorn bind, workers, threads, timeout (gunicorn.conf.py,
                                     F12-a, F12-c)
    check_environment(environ)    -> every finding `flask config check` prints (F12-a)

Nothing in this module may hold a credential or a default secret.
"""
import hashlib
import logging
import os
import re
import secrets
from datetime import timedelta
from pathlib import Path
from typing import Any, Mapping, NamedTuple, Optional

logger = logging.getLogger(__name__)

ENVIRONMENTS = ('development', 'testing', 'production')
DEFAULT_ENV = 'production'          # an unconfigured host must never start insecure

SECRET_KEY_MIN_LENGTH = 32
# Substrings (case-insensitive) that mark a placeholder key.
_WEAK_KEY_MARKERS = ('change-me', 'changeme')
# sha256 of known-bad keys, compared against key.strip().lower(). Stored as
# digests so the legacy default never appears as a literal in tracked code
# (CFG-1). Entries: the legacy hard-coded default and the old .env.example value.
SECRET_KEY_DENYLIST_SHA256 = frozenset({
    'ce7ca3d53a67c65f0c8f18d34041d17107e345ac7f831627ef805c69eae77155',
    '192f0a7b20fac1f96c28c62fc6a1a0f998b9efb97ad76e020445b46789289a3c',
})

# Hosts the admin may point the Cardmarket loader at (ACL-7). Default: the host
# of the built-in download URLs. Override with a comma-separated list in
# CARDMARKET_ALLOWED_HOSTS.
CARDMARKET_ALLOWED_HOSTS = ('downloads.s3.cardmarket.com',)

CAPTCHA_PROVIDERS = ('none', 'altcha')

# Content-Security-Policy mode of the app document and the inline error pages (F1 unit g,
# F12-b). The first one is the default. Overridden by SPA_CSP.
SPA_CSP_MODES = ('report-only', 'enforce', 'off')

# Where the Vite build lives (HOST-1). Overridden by FRONTEND_DIST.
DEFAULT_FRONTEND_DIST = str(Path(__file__).resolve().parent / 'frontend' / 'dist')

# Root of the card images (M-d): the folder that holds ogn/, ogs/, ... Git-ignored
# (`/data/`). Overridden by CARD_IMAGES_DIR, which must be an absolute path.
DEFAULT_CARD_IMAGES_DIR = str(Path(__file__).resolve().parent / 'data' / 'card-images')

# Root of the product images (F14-d): plain files `<product id>.<ext>`. Git-ignored
# (`/data/`). Overridden by PRODUCT_IMAGES_DIR, same rules as CARD_IMAGES_DIR.
DEFAULT_PRODUCT_IMAGES_DIR = str(Path(__file__).resolve().parent / 'data' / 'product-images')

# Root of the avatars (F9-c): `<user id>-<version>-<size>.webp` files. Git-ignored
# (`/data/`). Overridden by AVATAR_DIR, same rules as CARD_IMAGES_DIR.
DEFAULT_AVATAR_DIR = str(Path(__file__).resolve().parent / 'data' / 'avatars')

# Reference snapshots of the card guard (F13-i G3): dotgg.json and piltover.json. Git-ignored
# (`/data/`). Overridden by REFERENCE_DIR, same rules as CARD_IMAGES_DIR.
DEFAULT_REFERENCE_DIR = str(Path(__file__).resolve().parent / 'data' / 'reference')

# User-Agent of `flask cards reference refresh` (F13-i G3): names the tool, never a host
# name or an e-mail. Overridden by REFERENCE_USER_AGENT.
DEFAULT_REFERENCE_USER_AGENT = 'RiftManager-reference-refresh/1.0'
REFERENCE_USER_AGENT_MAX = 200

_TRUE_WORDS = frozenset({'1', 'true', 'yes', 'on'})
_FALSE_WORDS = frozenset({'0', 'false', 'no', 'off'})

# Trusted reverse-proxy hops (CFG-7): name -> default
_PROXY_FIX_DEFAULTS = {
    'PROXY_FIX_X_FOR': 1,
    'PROXY_FIX_X_PROTO': 1,
    'PROXY_FIX_X_HOST': 1,
}


class ConfigError(RuntimeError):
    """Invalid configuration. Messages name variables, NEVER their values."""


def resolve_env(environ: Mapping[str, str]) -> str:
    """Effective environment from RB_ENV (CFG-2). Unset or blank means production."""
    raw = (environ.get('RB_ENV') or '').strip().lower()
    if not raw:
        return DEFAULT_ENV
    if raw not in ENVIRONMENTS:
        raise ConfigError(
            f"RB_ENV={raw!r} is not valid; allowed values: {', '.join(ENVIRONMENTS)}"
        )
    return raw


def _int_setting(environ: Mapping[str, str], name: str, default: int) -> int:
    text = (environ.get(name) or '').strip()
    if not text:
        return default
    if not (text.isascii() and text.isdigit()):
        raise ConfigError(f'{name} must be a non-negative integer')
    return int(text)


def _bool_setting(environ: Mapping[str, str], name: str, default: bool) -> bool:
    """A true/false switch (1/0, true/false, yes/no, on/off). Blank keeps `default`."""
    text = (environ.get(name) or '').strip().lower()
    if not text:
        return default
    if text in _TRUE_WORDS:
        return True
    if text in _FALSE_WORDS:
        return False
    raise ConfigError(f'{name} must be true or false')


def _spa_csp_setting(environ: Mapping[str, str]) -> str:
    """SPA_CSP: report-only (default), enforce (F12-b) or off. Parsed on every load like the
    true/false switches, so a bad value stops the app in every environment."""
    text = (environ.get('SPA_CSP') or '').strip().lower()
    if not text:
        return SPA_CSP_MODES[0]
    if text in SPA_CSP_MODES:
        return text
    raise ConfigError('SPA_CSP must be report-only, enforce or off')


def _images_dir_setting(environ: Mapping[str, str], name: str, default: str) -> str:
    """CARD_IMAGES_DIR / PRODUCT_IMAGES_DIR / AVATAR_DIR / REFERENCE_DIR (F13-i G3): blank
    keeps `default` (under <project>/data); a relative path stops the app in every environment
    (it would depend on the working directory). The directory is created on first write, not
    here."""
    text = (environ.get(name) or '').strip()
    if not text:
        return default
    if not os.path.isabs(text):
        raise ConfigError(f'{name} must be an absolute path')
    return text


def _user_agent_setting(environ: Mapping[str, str]) -> str:
    """REFERENCE_USER_AGENT (F13-i G3): blank keeps the default; anything but printable ASCII
    of at most REFERENCE_USER_AGENT_MAX characters stops the app (it becomes a header)."""
    text = (environ.get('REFERENCE_USER_AGENT') or '').strip()
    if not text:
        return DEFAULT_REFERENCE_USER_AGENT
    if len(text) > REFERENCE_USER_AGENT_MAX or not all(' ' <= ch <= '~' for ch in text):
        raise ConfigError('REFERENCE_USER_AGENT must be printable ASCII text of at most '
                          f'{REFERENCE_USER_AGENT_MAX} characters')
    return text


def _host_list(environ: Mapping[str, str], name: str, default: tuple) -> tuple:
    """A comma-separated list of host names, lower-cased; blank keeps `default`."""
    hosts = tuple(h.strip().lower() for h in (environ.get(name) or '').split(',') if h.strip())
    return hosts or default


def load_settings(env: str, environ: Mapping[str, str]) -> dict[str, Any]:
    """Read the Flask config values that come from the environment (CFG-1, CFG-7).

    Missing SECRET_KEY / DATABASE_URL stay None here; `validate_settings` turns
    that into an error AFTER test overrides are applied. In development a
    missing SECRET_KEY gets a random per-process key (D2).
    """
    secret_key = environ.get('SECRET_KEY') or None
    if secret_key is None and env == 'development':
        secret_key = secrets.token_urlsafe(48)
        logger.warning(
            'SECRET_KEY is not set: using a random key for this process '
            '(sessions will not survive a restart)'
        )

    settings: dict[str, Any] = {
        'RB_ENV': env,
        'SECRET_KEY': secret_key,
        'SQLALCHEMY_DATABASE_URI': environ.get('DATABASE_URL') or None,
        'SQLALCHEMY_TRACK_MODIFICATIONS': False,
        # Reported by GET /riftbound/api/v1/health; set RB_VERSION at deploy time.
        'APP_VERSION': (environ.get('RB_VERSION') or '').strip() or 'dev',
    }
    for name, default in _PROXY_FIX_DEFAULTS.items():
        settings[name] = _int_setting(environ, name, default)
    settings['CARDMARKET_ALLOWED_HOSTS'] = _host_list(
        environ, 'CARDMARKET_ALLOWED_HOSTS', CARDMARKET_ALLOWED_HOSTS)
    settings['FRONTEND_DIST'] = (environ.get('FRONTEND_DIST') or '').strip() or DEFAULT_FRONTEND_DIST
    settings['SPA_CSP'] = _spa_csp_setting(environ)
    settings['CARD_IMAGES_DIR'] = _images_dir_setting(
        environ, 'CARD_IMAGES_DIR', DEFAULT_CARD_IMAGES_DIR)
    settings['PRODUCT_IMAGES_DIR'] = _images_dir_setting(
        environ, 'PRODUCT_IMAGES_DIR', DEFAULT_PRODUCT_IMAGES_DIR)
    settings['AVATAR_DIR'] = _images_dir_setting(environ, 'AVATAR_DIR', DEFAULT_AVATAR_DIR)
    # F13-i G3: the reference snapshots and the User-Agent of their weekly refresh.
    settings['REFERENCE_DIR'] = _images_dir_setting(
        environ, 'REFERENCE_DIR', DEFAULT_REFERENCE_DIR)
    settings['REFERENCE_USER_AGENT'] = _user_agent_setting(environ)
    # F9-d: Fernet key of the TOTP secrets; checked by `validate_settings` (never logged).
    settings['TOTP_ENCRYPTION_KEY'] = (environ.get('TOTP_ENCRYPTION_KEY') or '').strip() or None
    settings.update(_session_settings(env, environ))
    settings.update(_protection_settings(env, environ))
    return settings


REMEMBER_COOKIE_DURATION = timedelta(days=30)


def _session_settings(env: str, environ: Mapping[str, str]) -> dict[str, Any]:
    """Session and remember cookie flags (SESS-1).

    HttpOnly always; SameSite=Lax, never Strict (future OAuth callbacks are
    cross-site top-level GETs); Secure only in production unless the
    environment says otherwise.
    """
    secure_default = env == 'production'
    cookies: dict[str, Any] = {}
    for prefix in ('SESSION', 'REMEMBER'):
        cookies[f'{prefix}_COOKIE_HTTPONLY'] = True
        cookies[f'{prefix}_COOKIE_SAMESITE'] = 'Lax'
        cookies[f'{prefix}_COOKIE_SECURE'] = _bool_setting(
            environ, f'{prefix}_COOKIE_SECURE', secure_default)
    # "Remember me" lasts 30 days from login (absolute: the cookie is not
    # refreshed on use, so a stolen one cannot live for ever). A constant, not
    # an env var: nobody asked for it to vary (D8).
    cookies['REMEMBER_COOKIE_DURATION'] = REMEMBER_COOKIE_DURATION
    return cookies


def _protection_settings(env: str, environ: Mapping[str, str]) -> dict[str, Any]:
    """CSRF, rate limiter, lockout and captcha (unit d).

    The three protections default to ON everywhere except `testing`, where the
    93 baseline tests rely on them being off; dedicated fixtures turn them on.
    Each has an environment kill switch for rollback. Turning one off outside
    testing is logged as a warning.
    """
    protected = env != 'testing'
    csrf = _bool_setting(environ, 'WTF_CSRF_ENABLED', protected)
    limiter = _bool_setting(environ, 'RATELIMIT_ENABLED', protected)
    provider = (environ.get('CAPTCHA_PROVIDER') or '').strip().lower() or (
        'altcha' if protected else 'none')
    if provider not in CAPTCHA_PROVIDERS:
        raise ConfigError(
            f"CAPTCHA_PROVIDER is not valid; allowed values: {', '.join(CAPTCHA_PROVIDERS)}")

    if env != 'testing':
        for name, active in (('WTF_CSRF_ENABLED', csrf), ('RATELIMIT_ENABLED', limiter),
                             ('CAPTCHA_PROVIDER', provider != 'none')):
            if not active:
                logger.warning('%s is switched off in RB_ENV=%s: this protection '
                               'is a kill switch for rollback, not a normal setting', name, env)

    return {
        'WTF_CSRF_ENABLED': csrf,
        'WTF_CSRF_TIME_LIMIT': None,        # a token lives as long as the session (CSRF-1)
        'RATELIMIT_ENABLED': limiter,
        'RATELIMIT_STORAGE_URI': (environ.get('RATELIMIT_STORAGE_URI') or '').strip()
                                 or 'memory://',
        'LOGIN_MAX_FAILURES': _int_setting(environ, 'LOGIN_MAX_FAILURES', 5),
        'LOGIN_LOCK_BASE_MINUTES': _int_setting(environ, 'LOGIN_LOCK_BASE_MINUTES', 15),
        'LOGIN_LOCK_MAX_MINUTES': _int_setting(environ, 'LOGIN_LOCK_MAX_MINUTES', 1440),
        'CAPTCHA_PROVIDER': provider,
        'ALTCHA_HMAC_KEY': (environ.get('ALTCHA_HMAC_KEY') or '').strip() or None,
        'ALTCHA_EXPIRE_SECONDS': _int_setting(environ, 'ALTCHA_EXPIRE_SECONDS', 300),
        'ALTCHA_MAX_NUMBER': _int_setting(environ, 'ALTCHA_MAX_NUMBER', 1_000_000),
    }


def _secret_key_problem(key: Optional[str]) -> Optional[str]:
    """Why `key` is unacceptable (never includes the key), or None if it is fine."""
    if not key:
        return 'is missing'
    normalized = key.strip().lower()
    if (any(marker in normalized for marker in _WEAK_KEY_MARKERS)
            or hashlib.sha256(normalized.encode()).hexdigest() in SECRET_KEY_DENYLIST_SHA256):
        return 'is a known default or placeholder'
    if len(key) < SECRET_KEY_MIN_LENGTH:
        return f'is too short (minimum {SECRET_KEY_MIN_LENGTH} characters)'
    return None


def totp_key_problem(key: Optional[str]) -> Optional[str]:
    """Why TOTP_ENCRYPTION_KEY is unusable (never includes the key), or None when it is a
    Fernet key: URL-safe base64 of 32 bytes (F9-d S2)."""
    if not key:
        return 'is missing'
    from cryptography.fernet import Fernet
    try:
        Fernet(key)
    except (ValueError, TypeError):
        return 'is not a valid key'
    return None


class Finding(NamedTuple):
    """One result of a settings check (F12-a S11). `message` names the variable, never its
    value; for OK it is the name (plus a note)."""
    level: str          # 'OK' | 'WARN' | 'FAIL'
    name: str
    message: str


def _ok(name: str, note: str = '') -> Finding:
    return Finding('OK', name, f'{name} ({note})' if note else name)


def _secret_finding(name: str, problem: Optional[str]) -> Finding:
    return Finding('FAIL', name, f'{name} {problem}') if problem else _ok(name)


TOTP_UNSET_WARNING = ('TOTP_ENCRYPTION_KEY is not set: two-factor authentication is '
                      'unavailable in this process')


def check_settings(cfg: Mapping[str, Any], env: str) -> list[Finding]:
    """Every check of the effective settings (CFG-3, D2, F12-R11), in a fixed order: the
    start-up FAILs first (their messages are unchanged), then the production hardening.

    Only features that exist today are checked (no VAPID / OAuth: no code). A WARN never stops
    the app; `flask config check` prints them.
    """
    findings: list[Finding] = []
    production = env == 'production'

    if env != 'development':
        findings.append(_secret_finding('SECRET_KEY', _secret_key_problem(cfg.get('SECRET_KEY'))))
    findings.append(Finding('FAIL', 'DATABASE_URL', 'DATABASE_URL is missing')
                    if not cfg.get('SQLALCHEMY_DATABASE_URI') else _ok('DATABASE_URL'))
    if production:
        findings.append(Finding('FAIL', 'FLASK_DEBUG',
                                'DEBUG must be off in production (unset FLASK_DEBUG)')
                        if cfg.get('DEBUG') else _ok('FLASK_DEBUG'))
    # F9-d S2: required in production; optional in development (2FA is then unavailable),
    # but a key that is set must be valid.
    totp_problem = totp_key_problem(cfg.get('TOTP_ENCRYPTION_KEY'))
    if totp_problem and (production or totp_problem != 'is missing'):
        findings.append(Finding('FAIL', 'TOTP_ENCRYPTION_KEY', f'TOTP_ENCRYPTION_KEY {totp_problem}'))
    elif totp_problem:
        findings.append(Finding('WARN', 'TOTP_ENCRYPTION_KEY', TOTP_UNSET_WARNING))
    else:
        findings.append(_ok('TOTP_ENCRYPTION_KEY'))

    if production:
        # F12-a S12: a weak explicit ALTCHA key is a weak secret (F12-R11); unset is derived.
        altcha = cfg.get('ALTCHA_HMAC_KEY')
        findings.append(_secret_finding('ALTCHA_HMAC_KEY', _secret_key_problem(altcha))
                        if altcha else _ok('ALTCHA_HMAC_KEY', 'not set: derived from SECRET_KEY'))
        for prefix in ('SESSION', 'REMEMBER'):
            name = f'{prefix}_COOKIE_SECURE'
            findings.append(_ok(name) if cfg.get(name) else Finding(
                'WARN', name, f'{name} is off in production: cookies travel over plain HTTP'))
    if env != 'testing':
        # The kill switches stay a WARN: a FAIL would stop the app when the rollback needs them.
        for name, active in (('WTF_CSRF_ENABLED', cfg.get('WTF_CSRF_ENABLED')),
                             ('RATELIMIT_ENABLED', cfg.get('RATELIMIT_ENABLED')),
                             ('CAPTCHA_PROVIDER', cfg.get('CAPTCHA_PROVIDER') != 'none')):
            findings.append(_ok(name) if active else Finding(
                'WARN', name,
                f'{name} is switched off: a kill switch for rollback, not a normal setting'))
    if production:
        for name in _PROXY_FIX_DEFAULTS:
            findings.append(_ok(name) if cfg.get(name) == 1 else Finding(
                'WARN', name, f'{name} is not 1: one proxy hop is expected (F12-R6)'))
        findings.append(Finding('WARN', 'SPA_CSP', 'SPA_CSP is off in production')
                        if cfg.get('SPA_CSP') == 'off' else _ok('SPA_CSP'))
    return findings


def validate_settings(cfg: Mapping[str, Any], env: str) -> None:
    """Fail fast on an unsafe configuration (CFG-3, D2).

    Called by `create_app` AFTER test overrides are applied. `TESTING=True`
    skips every check. The error lists the offending variable NAMES only. WARN findings are
    not logged here (F12-a S11: `flask config check` shows them), except the development
    warning about a missing TOTP key, logged as before.
    """
    if cfg.get('TESTING'):
        return

    findings = check_settings(cfg, env)
    problems = [f.message for f in findings if f.level == 'FAIL']
    if any(f.name == 'TOTP_ENCRYPTION_KEY' and f.level == 'WARN' for f in findings):
        logger.warning(TOTP_UNSET_WARNING)

    if problems:
        raise ConfigError(
            f'Invalid configuration for RB_ENV={env}: ' + '; '.join(problems)
            + '. Set them in the process environment (see .env.example).'
        )


# ---------------------------------------------------------------------------
# Gunicorn (gunicorn.conf.py, F12-a S1-S3, D-F12-17)
# ---------------------------------------------------------------------------

DEFAULT_BIND = '127.0.0.1:8000'
WORKERS_MAX = 64
THREADS_MAX = 32                             # RB_THREADS 1..32 (F12-c S4)
DEFAULT_TIMEOUT = 60                         # RB_TIMEOUT 30..600, blank = 60 (F12-c S4)
TIMEOUT_MIN, TIMEOUT_MAX = 30, 600
WORKER_MEMORY_BYTES = 150 * 1024 * 1024      # ~150 MB per worker (D-F12-17)
_BIND_TCP = re.compile(r'^(?:\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+):(\d{1,5})$')


def _bind_setting(environ: Mapping[str, str]) -> str:
    """RB_BIND: HOST:PORT or unix:/absolute/path; blank = 127.0.0.1:8000 (S2)."""
    text = (environ.get('RB_BIND') or '').strip()
    if not text:
        return DEFAULT_BIND
    if text.startswith('unix:'):
        if os.path.isabs(text[len('unix:'):]):
            return text
    else:
        match = _BIND_TCP.match(text)
        if match and 1 <= int(match.group(1)) <= 65535:
            return text
    raise ConfigError('RB_BIND must be HOST:PORT or unix:/absolute/path')


def usable_cpus() -> Optional[int]:
    """CPUs this process may run on, or None when unknown."""
    try:
        return len(os.sched_getaffinity(0)) or None
    except (AttributeError, OSError):
        return os.cpu_count()


def total_memory_bytes() -> Optional[int]:
    """MemTotal of the host, or None when unknown."""
    try:
        with open('/proc/meminfo', encoding='ascii') as meminfo:
            for line in meminfo:
                if line.startswith('MemTotal:'):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    try:
        return os.sysconf('SC_PHYS_PAGES') * os.sysconf('SC_PAGE_SIZE')
    except (AttributeError, OSError, ValueError):
        return None


def _workers_setting(environ: Mapping[str, str], cpu_count: Optional[int],
                     mem_total_bytes: Optional[int]) -> int:
    """RB_WORKERS (1..64), else 2 x CPU + 1 capped by half the RAM at ~150 MB each (S3)."""
    text = (environ.get('RB_WORKERS') or '').strip()
    if text:
        if text.isascii() and text.isdigit() and 1 <= int(text) <= WORKERS_MAX:
            return int(text)
        raise ConfigError(f'RB_WORKERS must be an integer from 1 to {WORKERS_MAX}')
    workers = 2 * (cpu_count or 1) + 1
    if mem_total_bytes:
        # Half of the RAM is the app's budget: PostgreSQL, the jobs and the OS need the rest.
        workers = min(workers, max(1, (mem_total_bytes // 2) // WORKER_MEMORY_BYTES))
    return min(workers, WORKERS_MAX)


def _ranged_int(environ: Mapping[str, str], name: str, low: int, high: int,
                default: Optional[int]) -> Optional[int]:
    """An integer from `low` to `high`; blank keeps `default`. The error names the variable only."""
    text = (environ.get(name) or '').strip()
    if not text:
        return default
    if text.isascii() and text.isdigit() and low <= int(text) <= high:
        return int(text)
    raise ConfigError(f'{name} must be an integer from {low} to {high}')


def _threads_setting(environ: Mapping[str, str]) -> Optional[int]:
    """RB_THREADS (1..32); blank = None, Gunicorn's sync worker as in F12-a (F12-c S4.1)."""
    return _ranged_int(environ, 'RB_THREADS', 1, THREADS_MAX, None)


def _timeout_setting(environ: Mapping[str, str]) -> int:
    """RB_TIMEOUT in seconds (30..600); blank = 60 (F12-c S4.1)."""
    return _ranged_int(environ, 'RB_TIMEOUT', TIMEOUT_MIN, TIMEOUT_MAX, DEFAULT_TIMEOUT)


_HOST = object()


def server_settings(environ: Mapping[str, str], cpu_count: Any = _HOST,
                    mem_total_bytes: Any = _HOST) -> dict[str, Any]:
    """Gunicorn `bind`, `workers`, `threads` and `timeout` from RB_BIND / RB_WORKERS (F12-a S2,
    S3) and RB_THREADS / RB_TIMEOUT (F12-c S4). Reads no other variable. CPU and RAM default to
    this host's; None means unknown. `threads` None = not set (sync worker)."""
    if cpu_count is _HOST:
        cpu_count = usable_cpus()
    if mem_total_bytes is _HOST:
        mem_total_bytes = total_memory_bytes()
    return {'bind': _bind_setting(environ),
            'workers': _workers_setting(environ, cpu_count, mem_total_bytes),
            'threads': _threads_setting(environ),
            'timeout': _timeout_setting(environ)}


def check_environment(environ: Mapping[str, str], *,
                      debug: bool = False) -> tuple[str, list[Finding]]:
    """Every finding of `flask config check` (F12-a S13) for `environ`: `(env label, findings)`.
    Never raises ConfigError: a setting that cannot be parsed is a FAIL and stops the checks."""
    try:
        env = resolve_env(environ)
    except ConfigError:
        return '?', [Finding('FAIL', 'RB_ENV', 'RB_ENV is not valid; allowed values: '
                             + ', '.join(ENVIRONMENTS))]
    findings = [_ok('RB_ENV') if (environ.get('RB_ENV') or '').strip()
                else Finding('WARN', 'RB_ENV', 'RB_ENV is not set: production assumed')]
    try:
        cfg = load_settings(env, environ)
    except ConfigError as err:                      # its messages name the variable only
        return env, findings + [Finding('FAIL', str(err).split(' ', 1)[0], str(err))]
    cfg['DEBUG'] = debug
    findings += check_settings(cfg, env)
    for name, read in (('RB_BIND', _bind_setting),
                       ('RB_WORKERS', lambda e: _workers_setting(e, 1, None)),
                       ('RB_THREADS', _threads_setting),
                       ('RB_TIMEOUT', _timeout_setting)):
        try:
            read(environ)
            findings.append(_ok(name))
        except ConfigError as err:
            findings.append(Finding('FAIL', name, str(err)))
    return env, findings + monitoring_findings(environ)


HEARTBEAT_ENV_PREFIX = 'HEARTBEAT_URL_'
ALERT_FORMATS = ('discord', 'generic')
ALERT_DEDUP_MAX_MINUTES = 10080


def _is_http(value: str) -> bool:
    return value.lower().startswith(('http://', 'https://'))


def monitoring_findings(environ: Mapping[str, str]) -> list[Finding]:
    """F12-e S3.4: the alert and heartbeat variables of scripts/alert.py, scripts/check_host.py
    and the job runner, as information: OK or WARN, never FAIL (the app does not need them).
    Names only: never a URL or a value."""
    findings = []
    url = (environ.get('ALERT_WEBHOOK_URL') or '').strip()
    if not url:
        findings.append(_ok('ALERT_WEBHOOK_URL', 'not set: alerts only in the journal'))
    elif _is_http(url):
        findings.append(_ok('ALERT_WEBHOOK_URL', 'set'))
    else:
        findings.append(Finding('WARN', 'ALERT_WEBHOOK_URL',
                                'ALERT_WEBHOOK_URL must start with https:// or http://'))
    fmt = (environ.get('ALERT_WEBHOOK_FORMAT') or '').strip().lower()
    findings.append(_ok('ALERT_WEBHOOK_FORMAT') if not fmt or fmt in ALERT_FORMATS else Finding(
        'WARN', 'ALERT_WEBHOOK_FORMAT', 'ALERT_WEBHOOK_FORMAT must be discord or generic'))
    dedup = (environ.get('ALERT_DEDUP_MINUTES') or '').strip()
    valid = not dedup or (dedup.isdigit() and int(dedup) <= ALERT_DEDUP_MAX_MINUTES)
    findings.append(_ok('ALERT_DEDUP_MINUTES') if valid else Finding(
        'WARN', 'ALERT_DEDUP_MINUTES',
        f'ALERT_DEDUP_MINUTES must be a whole number from 0 to {ALERT_DEDUP_MAX_MINUTES}'))
    good, bad = [], []
    for name in sorted(environ):
        value = (environ.get(name) or '').strip()
        if name.startswith(HEARTBEAT_ENV_PREFIX) and value:
            (good if _is_http(value) else bad).append(name)
    for name in bad:
        findings.append(Finding('WARN', name, f'{name} must start with https:// or http://'))
    kinds = ', '.join(n[len(HEARTBEAT_ENV_PREFIX):] for n in good)
    findings.append(_ok(f'{HEARTBEAT_ENV_PREFIX}<KIND>', f'set: {kinds}' if kinds else 'none set'))
    return findings


def engine_options(db_uri: Optional[str]) -> dict[str, Any]:
    """SQLAlchemy engine options for the effective URI (CFG-5).

    SQLite (tests) does not accept client_encoding; PostgreSQL gets utf8.
    """
    if (db_uri or '').startswith('sqlite'):
        return {'pool_pre_ping': True}
    return {
        'connect_args': {'client_encoding': 'utf8'},
        'pool_pre_ping': True,
    }
