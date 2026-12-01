"""F12-e S3: job heartbeats (F12-R19).

After a job of a registered kind is recorded `success`, `run_pending` sends one GET to
`HEARTBEAT_URL_<KIND>` when it is set. The opener is a fake: no test reaches the network.
"""
import logging
import urllib.error

import pytest
import sqlalchemy as sa

from app import db
from app.jobs import registry
from app.jobs.registry import JobFailed, JobKind
from app.models import RbJob
from app.services import jobs

PING = 'https://hc.example.test/ping/secret-heartbeat-token'


class Opener:
    def __init__(self, error=None, status=200):
        self.calls, self.error, self.status = [], error, status

    def __call__(self, url, timeout):
        self.calls.append((url, timeout))
        if self.error is not None:
            raise self.error
        return self.status


@pytest.fixture
def opener(monkeypatch):
    fake = Opener()
    monkeypatch.setattr(jobs, '_heartbeat_open', fake)
    return fake


@pytest.fixture
def extra_kinds(app, monkeypatch):
    """Test-only kinds (CHECK enforcement off on the in-memory SQLite connection)."""
    monkeypatch.setattr(registry, '_KINDS', dict(registry._KINDS))
    db.session.execute(sa.text('PRAGMA ignore_check_constraints = ON'))
    db.session.commit()

    def _register(name, handler, timeout_seconds=30):
        registry.register(JobKind(name, handler, timeout_seconds))

    yield _register
    db.session.rollback()
    db.session.execute(sa.text('PRAGMA ignore_check_constraints = OFF'))
    db.session.commit()


def _status(job_id):
    db.session.expire_all()
    job = db.session.get(RbJob, job_id)
    return job.rbjob_status, job.rbjob_result, job.rbjob_message


def test_a_successful_job_pings_its_url(app, opener, monkeypatch):
    monkeypatch.setenv('HEARTBEAT_URL_HEARTBEAT', PING)
    job = jobs.enqueue('heartbeat')
    jobs.run_pending()
    assert opener.calls == [(PING, 5)]
    assert _status(job.rbjob_id)[0] == 'success'


def test_the_variable_is_the_upper_cased_kind(app, extra_kinds, opener, monkeypatch):
    extra_kinds('daily_like', lambda params: {'ok': True})
    monkeypatch.setenv('HEARTBEAT_URL_DAILY_LIKE', PING)
    monkeypatch.setenv('HEARTBEAT_URL_HEARTBEAT', 'https://hc.example.test/other')
    jobs.enqueue('daily_like')
    jobs.run_pending()
    assert opener.calls == [(PING, 5)]


@pytest.mark.parametrize('value', [None, '', '   '])
def test_no_ping_without_the_variable(app, opener, monkeypatch, value):
    monkeypatch.delenv('HEARTBEAT_URL_HEARTBEAT', raising=False)
    if value is not None:
        monkeypatch.setenv('HEARTBEAT_URL_HEARTBEAT', value)
    jobs.enqueue('heartbeat')
    jobs.run_pending()
    assert opener.calls == []


def test_no_ping_for_a_failed_job(app, extra_kinds, opener, monkeypatch):
    def fails(params):
        raise JobFailed('nope')
    extra_kinds('flaky', fails)
    monkeypatch.setenv('HEARTBEAT_URL_FLAKY', PING)
    jobs.enqueue('flaky')
    jobs.run_pending()
    assert opener.calls == []


def test_no_ping_when_the_result_cannot_be_stored(app, extra_kinds, opener, monkeypatch):
    extra_kinds('bad_result', lambda params: {'when': object()})
    monkeypatch.setenv('HEARTBEAT_URL_BAD_RESULT', PING)
    job = jobs.enqueue('bad_result')
    jobs.run_pending()
    assert opener.calls == []
    assert _status(job.rbjob_id)[0] == 'error'


def test_no_ping_for_an_unregistered_kind(app, extra_kinds, opener, monkeypatch):
    extra_kinds('gone', lambda params: {})
    job = jobs.enqueue('gone')
    registry._KINDS.pop('gone')
    monkeypatch.setenv('HEARTBEAT_URL_GONE', PING)
    jobs.run_pending()
    assert opener.calls == []
    assert _status(job.rbjob_id)[0] == 'error'


@pytest.mark.parametrize('url', ['file:///etc/passwd', 'ftp://hc.example.test/x',
                                 'hc.example.test/ping'])
def test_only_http_urls(app, opener, monkeypatch, caplog, url):
    monkeypatch.setenv('HEARTBEAT_URL_HEARTBEAT', url)
    job = jobs.enqueue('heartbeat')
    with caplog.at_level(logging.WARNING, logger='app.services.jobs'):
        jobs.run_pending()
    assert opener.calls == []
    assert [r.getMessage() for r in caplog.records] == [
        'heartbeat ignored kind=heartbeat reason=not_http']
    assert url not in caplog.text
    assert _status(job.rbjob_id)[0] == 'success'


def test_upper_case_schemes_are_http(app, opener, monkeypatch):
    monkeypatch.setenv('HEARTBEAT_URL_HEARTBEAT', 'HTTPS://hc.example.test/ping/x')
    jobs.enqueue('heartbeat')
    jobs.run_pending()
    assert len(opener.calls) == 1


@pytest.mark.parametrize('error, name', [
    (urllib.error.URLError('down ' + PING), 'URLError'),
    (TimeoutError('timed out'), 'TimeoutError'),
    (urllib.error.HTTPError(PING, 500, 'Server Error', {}, None), 'HTTPError'),
    (RuntimeError(PING), 'RuntimeError'),
])
def test_a_failed_ping_is_logged_without_the_url(app, monkeypatch, caplog, error, name):
    monkeypatch.setattr(jobs, '_heartbeat_open', Opener(error=error))
    monkeypatch.setenv('HEARTBEAT_URL_HEARTBEAT', PING)
    job = jobs.enqueue('heartbeat')
    with caplog.at_level(logging.WARNING, logger='app.services.jobs'):
        ran = jobs.run_pending()
    assert [r.getMessage() for r in caplog.records] == [
        f'heartbeat failed kind=heartbeat error={name}']
    assert 'secret-heartbeat-token' not in caplog.text
    assert [j.rbjob_id for j in ran] == [job.rbjob_id]
    status, result, message = _status(job.rbjob_id)
    assert status == 'success' and message is None and result is not None


def test_a_failed_ping_does_not_stop_the_next_job(app, extra_kinds, monkeypatch):
    opener = Opener(error=OSError('down'))
    monkeypatch.setattr(jobs, '_heartbeat_open', opener)
    extra_kinds('second', lambda params: {'n': 2})
    monkeypatch.setenv('HEARTBEAT_URL_HEARTBEAT', PING)
    monkeypatch.setenv('HEARTBEAT_URL_SECOND', PING)
    first = jobs.enqueue('heartbeat')
    second = jobs.enqueue('second')
    ran = jobs.run_pending()
    assert [j.rbjob_id for j in ran] == [first.rbjob_id, second.rbjob_id]
    assert _status(first.rbjob_id)[0] == _status(second.rbjob_id)[0] == 'success'
    assert len(opener.calls) == 2


def test_the_real_opener_uses_urllib_with_a_timeout(monkeypatch):
    import urllib.request
    seen = []

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(request, timeout):
        seen.append((request.full_url, request.get_method(), timeout))
        return Response()

    monkeypatch.setattr(urllib.request, 'urlopen', fake_urlopen)
    assert jobs._heartbeat_open(PING, 5) == 200
    assert seen == [(PING, 'GET', 5)]
