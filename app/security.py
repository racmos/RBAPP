"""
Authorization helpers (ACL-3, D11).

`require_admin` runs as a `before_request` hook
(`api_admin.before_request(require_admin)`), so every route of the admin
blueprint, including ones added later, is covered.

Order of the checks: not logged in -> the unauthorized handler (JSON 401, or a
redirect to the app's login screen; never 403); logged in but not admin -> 403,
rendered by the error handler as JSON for JSON clients and as the inline error
page for browsers.

Re-authentication (F9-b S9, S10): `reauth_required` lets a sensitive request through only
when the CURRENT session re-authenticated (signed in, or `POST /me/reauth`) within
`REAUTH_WINDOW`; otherwise a 403 `reauth_required` with the methods the caller can use.
It goes under `login_required` (and under `validate_json` when `when` reads the body).

Security headers (F12-a S9, S10, F12-R22): `apply_security_headers` runs after every request
(`app.after_request`) and never overwrites a header the view already set.

Content Security Policy (F1-g, F12-b S0-S3, F12-R21): `APP_CSP_POLICY` is the one policy text and
`apply_document_csp` the one place that puts it on a response, per `SPA_CSP`: the app document gets
it as report-only (`report-only`, the default) or enforcing (`enforce`); the inline error pages get it
only when enforcing. The enforcing policy contains `frame-ancestors 'self'`, so the F12-a fallback
below is never added next to it (one `Content-Security-Policy` header per response).
"""
from datetime import timedelta
from functools import wraps
from typing import Optional

from flask import abort, current_app
from flask_login import current_user

from app.api.error_codes import ErrorCode
from app.api.responses import fail
from app.services import api_keys, mfa, sessions
from app.utils import clock

REAUTH_WINDOW = timedelta(minutes=10)
REAUTH_MESSAGE = 'Confirm your identity to continue'

# Every response (S9).
SECURITY_HEADERS = (
    ('X-Content-Type-Options', 'nosniff'),
    ('Referrer-Policy', 'strict-origin-when-cross-origin'),
    ('Permissions-Policy', 'camera=(), microphone=(), geolocation=()'),
)
# HTML responses only (S10): framing by this origin only. An enforcing policy the view already
# set (F12-b) carries its own frame-ancestors, so none is added then.
HTML_SECURITY_HEADERS = (
    ('X-Frame-Options', 'SAMEORIGIN'),
    ('Content-Security-Policy', "frame-ancestors 'self'"),
)

# The policy of the app document and the inline error pages (F1-g text, unchanged; F12-b S0).
# Nothing external, no 'unsafe-eval'; inline styles (index.html, ALTCHA, style attributes) and the
# ALTCHA worker (blob:/data:) are allowed. See docs/frontend.md -> "Content Security Policy".
APP_CSP_POLICY = ("default-src 'self'; script-src 'self'; "
                  "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                  "font-src 'self'; worker-src 'self' blob: data:; connect-src 'self'; "
                  "frame-ancestors 'self'; base-uri 'self'")
CSP_ENFORCE_HEADER = 'Content-Security-Policy'
CSP_REPORT_ONLY_HEADER = 'Content-Security-Policy-Report-Only'


def apply_document_csp(response, *, app_document: bool):
    """Put the app's policy on an HTML `response` per `SPA_CSP` (F12-b S2, S3).

    `app_document` is True for the app document (index.html), False for an inline error page.
    `enforce`: `Content-Security-Policy` on both. `report-only` (default):
    `Content-Security-Policy-Report-Only` on the document only. `off`: nothing. Whatever is not
    set here gets the F12-a `frame-ancestors 'self'` from `apply_security_headers`."""
    mode = current_app.config.get('SPA_CSP', 'report-only')
    if mode == 'enforce':
        response.headers[CSP_ENFORCE_HEADER] = APP_CSP_POLICY
    elif mode == 'report-only' and app_document:
        response.headers[CSP_REPORT_ONLY_HEADER] = APP_CSP_POLICY
    return response


def apply_security_headers(response):
    """`after_request` hook: the app's security headers (set once: the proxy stops setting
    them in F12-f)."""
    headers = response.headers
    pairs = SECURITY_HEADERS + (HTML_SECURITY_HEADERS if response.mimetype == 'text/html' else ())
    for name, value in pairs:
        if name not in headers:
            headers[name] = value
    return response


def require_admin():
    """Return a response to stop the request, or None to let it through."""
    if not current_user.is_authenticated:
        return current_app.login_manager.unauthorized()
    if not current_user.is_admin or api_keys.via_key():      # a key never grants admin (F9-h S9)
        abort(403)
    return None


def reauth_until(row) -> Optional[object]:
    """End of the re-authentication window of session `row` when it is still open, else None."""
    if row is None or row.rbses_reauth_at is None:
        return None
    until = row.rbses_reauth_at + REAUTH_WINDOW
    return until if until > clock.utcnow() else None


def reauth_methods(user) -> list[str]:
    """What `user` can re-authenticate with, in the S9 order: `password` (when the account has
    one), `totp` (when 2FA is on, F9-d S13), then `discord`, `google` (F9-f) once that unit
    adds them."""
    methods = ['password'] if user.has_password else []
    if mfa.is_enabled(user.id):
        methods.append('totp')
    return methods


def reauth_failure():
    """None when the current session re-authenticated within the window; otherwise the 403
    `reauth_required` response (F9-b S9)."""
    if reauth_until(sessions.current()) is not None:
        return None
    return fail('Forbidden', REAUTH_MESSAGE, 403, code=ErrorCode.REAUTH_REQUIRED,
                params={'methods': reauth_methods(current_user)})


def reauth_required(view=None, *, when=None):
    """Decorator of a sensitive route (S10). `@reauth_required` always applies the rule;
    `@reauth_required(when=predicate)` only when `predicate()` is true for the request (the
    first password of an account without one, S5). Nothing of a refused request is applied."""
    def decorate(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            if when is None or when():
                refused = reauth_failure()
                if refused is not None:
                    return refused
            return func(*args, **kwargs)
        return wrapper
    return decorate(view) if view is not None else decorate
