"""Application logging (F12-a S4-S8, F12-R8).

- `RequestLogMiddleware` (outermost WSGI layer): request id (`X-Request-ID` kept when sane,
  else a new one), the `X-Request-ID` response header, and ONE access line per request on
  stdout (logger `riftbound.access`) with level, UTC time, request id, method, path WITHOUT the
  query string, status and duration. Nothing else of the request is logged: no IP, header,
  cookie or body value.
- `configure_logging()`: the `app` and `config` loggers write to stderr in the same format, with
  the request id of the current request (or `-`), one line per event (newlines escaped), and a
  last scrub of e-mail addresses and API keys. Levels are not changed.

The handlers write to the PROCESS streams (`sys.__stdout__` / `sys.__stderr__`, looked up at
every write): journald gets them under systemd, and a command's own output captured by Click
(`flask ...` in tests) stays free of log lines. Tests read them with pytest's `capfd`.
"""
import logging
import re
import sys
import time
import uuid

ACCESS_LOGGER = 'riftbound.access'
APP_LOGGERS = ('app', 'config')
REQUEST_ID_HEADER = 'X-Request-ID'
ENVIRON_KEY = 'riftbound.request_id'

_INCOMING_ID = re.compile(r'^[A-Za-z0-9._:-]{1,64}$')
PATH_MAX = 256
# Capability URLs: a deck share slug in the path is a bearer secret (F5-g).
_SLUG_PATHS = (
    re.compile(r'^(/riftbound/app/d/)[^/]+'),
    re.compile(r'^(/riftbound/api/v1/public/decks/)[^/]+'),
)
_EMAIL = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}')
_API_KEY = re.compile(r'rb_live_[0-9A-Za-z]+')
_MARK = '_riftbound_handler'


def request_id_from(environ) -> str:
    """The id of this request: the incoming header when it is sane, else a new uuid4 hex."""
    incoming = environ.get('HTTP_X_REQUEST_ID') or ''
    return incoming if _INCOMING_ID.match(incoming) else uuid.uuid4().hex


def current_request_id() -> str:
    """The id of the request being handled, or `-` outside a request."""
    from flask import has_request_context, request
    if has_request_context():
        return request.environ.get(ENVIRON_KEY) or '-'
    return '-'


def _escape(text: str) -> str:
    """Control characters as escapes (`\\n`, `\\xNN`): one log line stays one line, and a
    client cannot forge a line."""
    out = []
    for char in text:
        if char == '\n':
            out.append('\\n')
        elif ord(char) < 32 or ord(char) == 127:
            out.append(f'\\x{ord(char):02x}')
        else:
            out.append(char)
    return ''.join(out)


def loggable_path(environ) -> str:
    """SCRIPT_NAME + PATH_INFO, never the query string; slugs masked; escaped; <= 256 chars."""
    path = (environ.get('SCRIPT_NAME') or '') + (environ.get('PATH_INFO') or '')
    for pattern in _SLUG_PATHS:
        path = pattern.sub(r'\1:slug', path)
    path = ''.join(f'\\x{ord(c):02x}' if ord(c) < 32 or ord(c) == 127 or c == ' ' else c
                   for c in path)
    if len(path) > PATH_MAX:
        path = path[:PATH_MAX - 3] + '...'
    return path


def scrub(text: str) -> str:
    """Last line of defence: no e-mail address and no API key leaves the process."""
    return _API_KEY.sub('rb_live_[redacted]', _EMAIL.sub('[email]', text))


class _Formatter(logging.Formatter):
    """`<UTC time> <LEVEL> request_id=<id> <rest>`, one line, scrubbed."""

    converter = time.gmtime

    def __init__(self, access: bool):
        rest = '%(message)s' if access else '%(name)s: %(message)s'
        super().__init__(f'%(asctime)s %(levelname)s request_id=%(request_id)s {rest}')

    def formatTime(self, record, datefmt=None):
        stamp = time.strftime('%Y-%m-%dT%H:%M:%S', self.converter(record.created))
        return f'{stamp}.{int(record.msecs):03d}Z'

    def format(self, record):
        if not hasattr(record, 'request_id'):
            record.request_id = current_request_id()
        return scrub(_escape(super().format(record)))


class _LateStreamHandler(logging.StreamHandler):
    """A StreamHandler that looks up the process stdout / stderr at every write."""

    def __init__(self, stream_name: str):
        self._stream_name = stream_name
        super().__init__()

    @property
    def stream(self):
        return (getattr(sys, f'__{self._stream_name}__', None)
                or getattr(sys, self._stream_name))

    @stream.setter
    def stream(self, _value):
        pass


def _install(logger: logging.Logger, stream_name: str, access: bool) -> None:
    if any(getattr(h, _MARK, False) for h in logger.handlers):
        return
    handler = _LateStreamHandler(stream_name)
    handler.setFormatter(_Formatter(access))
    setattr(handler, _MARK, True)
    logger.addHandler(handler)


def configure_logging(app=None) -> None:
    """Install the handlers once per process (idempotent) and drop Flask's default handler."""
    access = logging.getLogger(ACCESS_LOGGER)
    access.setLevel(logging.INFO)
    access.propagate = False
    _install(access, 'stdout', access=True)
    for name in APP_LOGGERS:
        _install(logging.getLogger(name), 'stderr', access=False)
    if app is not None:
        from flask.logging import default_handler
        app.logger.removeHandler(default_handler)


def _level_for(status: int) -> int:
    if status >= 500:
        return logging.ERROR
    if status >= 400:
        return logging.WARNING
    return logging.INFO


class RequestLogMiddleware:
    """Outermost WSGI layer: request id, `X-Request-ID` header, one access line (S4, S5)."""

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app
        self.logger = logging.getLogger(ACCESS_LOGGER)

    def __call__(self, environ, start_response):
        started = time.perf_counter()
        rid = request_id_from(environ)
        environ[ENVIRON_KEY] = rid
        state = {'status': 500, 'logged': False}

        def finish():
            if state['logged']:
                return
            state['logged'] = True
            status = state['status']
            self.logger.log(
                _level_for(status), 'method=%s path=%s status=%d duration_ms=%d',
                _escape(environ.get('REQUEST_METHOD') or '-')[:16], loggable_path(environ),
                status, int((time.perf_counter() - started) * 1000),
                extra={'request_id': rid})

        def logging_start_response(status, headers, exc_info=None):
            try:
                state['status'] = int(str(status).split(' ', 1)[0])
            except ValueError:
                state['status'] = 500
            headers = [(k, v) for k, v in headers if k.lower() != 'x-request-id']
            headers.append((REQUEST_ID_HEADER, rid))
            if exc_info is not None:
                return start_response(status, headers, exc_info)
            return start_response(status, headers)

        try:
            body = self.wsgi_app(environ, logging_start_response)
        except BaseException:
            state['status'] = 500
            finish()
            raise
        wrapper = environ.get('wsgi.file_wrapper')
        if isinstance(wrapper, type) and isinstance(body, wrapper):
            finish()                       # keep the server's sendfile path untouched
            return body
        return _LoggedBody(body, finish)


class _LoggedBody:
    """The response body; the access line is written when it is exhausted or closed."""

    def __init__(self, body, finish):
        self._body = body
        self._finish = finish

    def __iter__(self):
        try:
            yield from self._body
        except GeneratorExit:
            raise                      # garbage collected unread: the server's close() logs
        except BaseException:
            self._finish()
            raise
        self._finish()

    def close(self):
        try:
            close = getattr(self._body, 'close', None)
            if close is not None:
                close()
        finally:
            self._finish()
