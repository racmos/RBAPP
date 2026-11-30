"""Gunicorn settings of Rift Manager (F12-a S1-S3, F12-R7, D-F12-17).

Used by the systemd unit: `venv/bin/gunicorn -c gunicorn.conf.py` from the checkout.
No secret lives here; the only variables read are RB_BIND and RB_WORKERS (`config.server_settings`).
"""
import os
import sys

# The checkout root, so `config` and `wsgi` import whatever the working directory is.
_ROOT = os.path.dirname(os.path.abspath(__file__))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from config import server_settings  # noqa: E402

_server = server_settings(os.environ)

wsgi_app = 'wsgi:application'

# RB_BIND, default 127.0.0.1:8000 (Nginx on the same host). With Nginx on another host use
# RB_BIND=0.0.0.0:8000 and firewall the port so only the proxy reaches it (F12-R2).
bind = _server['bind']

# RB_WORKERS, default 2 x CPU + 1 capped by half the RAM at ~150 MB per worker. Each worker has
# its own in-memory rate limits (D-F12-3): the Nginx zones are the global limit.
workers = _server['workers']

# A request longer than this is cut; long work runs on the job runner (F4-a).
timeout = 60
graceful_timeout = 30

# Recycle workers now and then (memory growth); the jitter avoids restarting all at once.
max_requests = 1000
max_requests_jitter = 100

# Off on purpose: create_app builds the SQLAlchemy engine and the in-memory limiter at import.
# Preloading would create them in the master and share them with every forked worker
# (connections must not cross a fork), and a HUP reload would not load new code.
preload_app = False

# Gunicorn's access log is off: the app writes one redacted access line per request to stdout
# with its request id (app/logging_setup.py, F12-a S5); Nginx keeps its own access log.
accesslog = None
errorlog = '-'
loglevel = 'info'

proc_name = 'riftbound'
