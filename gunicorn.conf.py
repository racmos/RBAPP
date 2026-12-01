"""Gunicorn settings of Rift Manager (F12-a S1-S3, F12-c S4, F12-R7, D-F12-17).

Used by the systemd unit: `venv/bin/gunicorn -c gunicorn.conf.py` from the checkout.
No secret lives here; the only variables read are RB_BIND, RB_WORKERS, RB_THREADS and RB_TIMEOUT
(`config.server_settings`). The live unit (1 worker x 4 threads, port 5000) is
RB_BIND=0.0.0.0:5000 RB_WORKERS=1 RB_THREADS=4 (RB_TIMEOUT=300 reproduces it exactly).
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

# RB_THREADS (F12-c), 1..32; unset or 1 = Gunicorn's sync worker (one request per worker).
# More than 1 = the gthread worker: N requests at once in one process (shared memory and one
# in-memory rate limiter per worker, D-F12-3).
if (_server['threads'] or 1) > 1:
    worker_class = 'gthread'
    threads = _server['threads']
else:
    worker_class = 'sync'
    threads = 1

# RB_TIMEOUT (F12-c), 30..600, default 60. With the sync worker a request longer than this is cut;
# with gthread it only detects a hung worker process. Long work runs on the job runner (F4-a).
timeout = _server['timeout']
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
