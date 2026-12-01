"""F12-e S2: `scripts/check_host.py`, the hourly host checks.

`flask jobs list` and `systemctl` go through a fake runner, the disk usage, the certificate, the
health GET and the alert POST through fakes, the clock is fixed: no test reads the real disk usage
numbers, the database, systemd, a certificate or the network. Folders are pytest temporary folders.
"""
import importlib.util
import io
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'scripts' / 'check_host.py'
NOW = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
GB = 1024 ** 3
WEBHOOK = 'https://discord.example.test/api/webhooks/1/hook-secret-token'
DB_SECRET = 'postgresql+psycopg://rb:hunter2-very-secret@db.example.test/riftbound'


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_host = _load(SCRIPT, 'check_host_script_under_test')

HEADER = 'ID  KIND  STATUS  REQUESTED (UTC)  FINISHED (UTC)  MESSAGE'


def jobs_table(*rows):
    lines = [HEADER]
    for job_id, kind, status, requested, finished, message in rows:
        lines.append(f'{job_id}  {kind}  {status}  {requested}  {finished}  {message}')
    return '\n'.join(lines) + '\n'


GOOD_JOBS = jobs_table(
    (12, 'price_alerts', 'success', '2026-12-01 05:40:00', '2026-12-01 05:40:03', '-'),
    (11, 'daily_prices', 'success', '2026-12-01 05:30:00', '2026-12-01 05:31:02', '-'),
    (10, 'daily_prices', 'error', '2026-11-30 05:30:00', '2026-11-30 05:31:00',
     'Loader failed  for ' + DB_SECRET))


class Fake:
    """Runner: `flask jobs list` and `systemctl is-active` answer like a healthy host."""

    def __init__(self, jobs=(0, GOOD_JOBS, ''), systemctl=(0, 'active\n', '')):
        self.calls = []
        self.jobs, self.systemctl = jobs, systemctl

    def __call__(self, argv, *, cwd=None, env=None):
        argv = [str(a) for a in argv]
        self.calls.append((argv, cwd, env))
        if argv[:1] == ['systemctl']:
            return check_host.Result(*self.systemctl)
        if 'jobs' in argv and 'list' in argv:
            return check_host.Result(*self.jobs)
        raise AssertionError(f'unexpected command {argv}')


class Sender:
    def __init__(self, error=None):
        self.calls, self.error = [], error

    def __call__(self, url, body, timeout):
        self.calls.append((url, body))
        if self.error:
            raise self.error
        return 204


@pytest.fixture
def host(tmp_path):
    """A checkout and a backups folder with a fresh encrypted-free daily dump."""
    checkout = tmp_path / 'checkout'
    checkout.mkdir()
    backups = tmp_path / 'backups'
    backups.mkdir()
    dump = backups / 'riftbound_daily_20261201T023000Z.dump'
    dump.write_bytes(b'PGDMP')
    _age(dump, hours=7.5)
    return checkout, backups


def _age(path, hours):
    stamp = (NOW - timedelta(hours=hours)).timestamp()
    os.utime(path, (stamp, stamp))


def usage(percent):
    def _usage(_path):
        total = 100 * GB
        used = percent * GB
        return (total, used, total - used)
    return _usage


def run(argv, host, *, runner=None, environ=None, disk=usage(42), cert=None, fetch=None,
        sender=None, now=NOW):
    checkout, backups = host
    out, err = io.StringIO(), io.StringIO()
    environ = {'RB_BACKUP_DIR': str(backups)} if environ is None else environ
    code = check_host.main(
        argv, runner=runner or Fake(), root=checkout, environ=environ, out=out, err=err,
        now=lambda: now, disk_usage=disk, cert_reader=cert or (lambda h, p, t: NOW),
        fetch=fetch or (lambda url, timeout: 200), sender=sender or Sender(),
        python='/venv/bin/python', hostname='rbhost')
    return code, out.getvalue(), err.getvalue()


def lines(output):
    return output.splitlines()


class TestHealthyHost:
    def test_every_check_ok(self, host):
        checkout, _backups = host
        expiry = NOW + timedelta(days=62, hours=1)
        fetched = []
        code, out, err = run(
            ['--url', 'https://app.example.test/', '--cert-host', 'app.example.test'], host,
            cert=lambda h, p, t: expiry,
            fetch=lambda url, timeout: fetched.append((url, timeout)) or 200)
        assert (code, err) == (0, '')
        assert lines(out) == [
            f'OK   disk {checkout}: 42% used, 58.0 GB free',
            'OK   backup: newest riftbound_daily_20261201T023000Z.dump, 7 h old',
            'OK   daily_prices: last success 2026-12-01 05:31:02 UTC (4 h ago)',
            'OK   jobs: none queued or running for 2 h or more',
            'OK   tls app.example.test: expires 2027-02-01 (62 days)',
            'OK   service rbapp.service: active',
            'OK   health: GET /riftbound/api/v1/health answered 200',
            'Result: 0 FAIL, 0 WARN',
        ]
        assert fetched == [('https://app.example.test/riftbound/api/v1/health', 5)]

    def test_the_commands(self, host):
        checkout, _backups = host
        runner = Fake()
        environ = {'RB_BACKUP_DIR': str(host[1]), 'DATABASE_URL': DB_SECRET}
        run([], host, runner=runner, environ=environ)
        [(jobs_argv, cwd, env), (systemctl, _cwd, _env)] = runner.calls
        assert jobs_argv == ['/venv/bin/python', '-m', 'flask', '--app', 'wsgi', 'jobs', 'list',
                             '--limit', '50']
        assert cwd == checkout and env['DATABASE_URL'] == DB_SECRET
        assert systemctl == ['systemctl', 'is-active', 'rbapp.service']

    def test_skipped_checks_without_their_options(self, host):
        code, out, _err = run([], host)
        assert code == 0
        assert not any(line.startswith(('OK   tls', 'OK   health')) for line in lines(out))


class TestDisk:
    @pytest.mark.parametrize('percent, level', [(79, 'OK  '), (80, 'WARN'), (89, 'WARN'),
                                                (90, 'FAIL'), (99, 'FAIL')])
    def test_thresholds(self, host, percent, level):
        code, out, _err = run([], host, disk=usage(percent))
        free = 100 - percent
        assert f'{level} disk {host[0]}: {percent}% used, {free}.0 GB free' in lines(out)
        assert code == (1 if level == 'FAIL' else 0)

    def test_one_line_per_filesystem_and_missing_folders(self, host, tmp_path):
        data = tmp_path / 'data'
        data.mkdir()
        missing = tmp_path / 'nope'
        _code, out, _err = run(['--data-dir', str(data), '--data-dir', str(missing)], host)
        disk_lines = [line for line in lines(out) if ' disk ' in line]
        # checkout, backups and data share the temporary filesystem: the first path wins
        assert disk_lines == [f'OK   disk {host[0]}: 42% used, 58.0 GB free',
                              f'WARN disk {missing}: folder not found']

    def test_the_percent_ignores_the_reserved_blocks(self, host):
        # like df: used / (used + free); 45 used + 45 free of 100 = 50 %
        _code, out, _err = run([], host, disk=lambda p: (100 * GB, 45 * GB, 45 * GB))
        assert f'OK   disk {host[0]}: 50% used, 45.0 GB free' in lines(out)


class TestBackup:
    def test_too_old(self, host):
        _age(host[1] / 'riftbound_daily_20261201T023000Z.dump', hours=26.5)
        code, out, _err = run([], host)
        assert code == 1
        assert ('FAIL backup: newest riftbound_daily_20261201T023000Z.dump is 26 h old '
                '(limit 26 h)') in lines(out)

    def test_exactly_26_hours_is_still_ok(self, host):
        _age(host[1] / 'riftbound_daily_20261201T023000Z.dump', hours=26)
        code, _out, _err = run([], host)
        assert code == 0

    def test_the_newest_of_daily_and_nightly(self, host):
        nightly = host[1] / 'riftbound_nightly_20261201_0330.dump.age'
        nightly.write_bytes(b'age')
        _age(nightly, hours=1)
        other = host[1] / 'riftbound_pre_abc1234_20261201_090000.dump'
        other.write_bytes(b'x')
        _age(other, hours=0)
        _code, out, _err = run([], host)
        assert 'OK   backup: newest riftbound_nightly_20261201_0330.dump.age, 1 h old' in lines(out)

    def test_none(self, host):
        (host[1] / 'riftbound_daily_20261201T023000Z.dump').unlink()
        (host[1] / 'riftbound_files_20261201T023000Z.tar.gz').write_bytes(b'x')
        code, out, _err = run([], host)
        assert code == 1
        assert (f'FAIL backup: no riftbound_daily_* or riftbound_nightly_* dump in {host[1]}'
                in lines(out))

    def test_missing_folder(self, host, tmp_path):
        code, out, _err = run(['--backup-dir', str(tmp_path / 'gone')], host)
        assert code == 1
        assert f"FAIL backup: folder not found ({tmp_path / 'gone'})" in lines(out)

    def test_empty(self, host):
        (host[1] / 'riftbound_daily_20261201T023000Z.dump').write_bytes(b'')
        _age(host[1] / 'riftbound_daily_20261201T023000Z.dump', hours=1)
        _code, out, _err = run([], host)
        assert 'FAIL backup: newest riftbound_daily_20261201T023000Z.dump is empty' in lines(out)

    def test_not_encrypted_while_a_recipient_is_set(self, host):
        environ = {'RB_BACKUP_DIR': str(host[1]), 'BACKUP_ENCRYPTION_RECIPIENT': 'age1abc'}
        code, out, _err = run([], host, environ=environ)
        assert code == 0
        assert ('WARN backup: newest riftbound_daily_20261201T023000Z.dump is not encrypted but '
                'BACKUP_ENCRYPTION_RECIPIENT is set') in lines(out)
        assert 'age1abc' not in out

    def test_encrypted_while_a_recipient_is_set(self, host):
        dump = host[1] / 'riftbound_daily_20261201T023000Z.dump'
        dump.rename(dump.with_name(dump.name + '.age'))
        environ = {'RB_BACKUP_DIR': str(host[1]), 'BACKUP_ENCRYPTION_RECIPIENT': 'age1abc'}
        _code, out, _err = run([], host, environ=environ)
        assert 'OK   backup: newest riftbound_daily_20261201T023000Z.dump.age, 7 h old' in lines(out)

    def test_the_option_wins_and_the_default_folder(self, host, tmp_path, monkeypatch):
        monkeypatch.setenv('HOME', str(tmp_path / 'home'))
        _code, out, _err = run([], host, environ={})
        assert ('FAIL backup: folder not found ('
                f"{tmp_path / 'home' / 'backups' / 'rbapp'})") in lines(out)
        _code, out, _err = run(['--backup-dir', str(host[1])], host, environ={})
        assert any(line.startswith('OK   backup: newest') for line in lines(out))


class TestJobs:
    def test_last_success_too_old(self, host):
        table = jobs_table(
            (5, 'daily_prices', 'success', '2026-11-30 07:00:00', '2026-11-30 07:59:00', '-'))
        code, out, _err = run([], host, runner=Fake(jobs=(0, table, '')))
        assert code == 1
        assert ('FAIL daily_prices: last success 2026-11-30 07:59:00 UTC (26 h ago, limit 26 h)'
                in lines(out))

    def test_no_success(self, host):
        table = jobs_table(
            (5, 'daily_prices', 'error', '2026-12-01 05:30:00', '2026-12-01 05:31:00', 'boom'),
            (4, 'value_snapshot', 'success', '2026-12-01 05:32:00', '2026-12-01 05:32:10', '-'))
        code, out, _err = run([], host, runner=Fake(jobs=(0, table, '')))
        assert code == 1
        assert 'FAIL daily_prices: no successful run in the last 50 jobs' in lines(out)
        assert 'boom' not in out

    def test_no_jobs_at_all(self, host):
        code, out, _err = run([], host, runner=Fake(jobs=(0, 'No jobs.\n', '')))
        assert code == 1
        assert 'FAIL daily_prices: no successful run in the last 50 jobs' in lines(out)
        assert 'OK   jobs: none queued or running for 2 h or more' in lines(out)

    def test_the_command_fails(self, host):
        runner = Fake(jobs=(1, '', 'Error: ' + DB_SECRET))
        code, out, err = run([], host, runner=runner)
        assert code == 0
        assert 'WARN daily_prices: could not read the jobs (flask jobs list exited 1)' in lines(out)
        assert not any(line.startswith(('OK   jobs', 'WARN job ')) for line in lines(out))
        assert 'hunter2' not in out + err

    @pytest.mark.parametrize('stdout', ['garbage\n', '', 'ID KIND\n1 x\n',
                                        HEADER + '\n12  daily_prices\n',
                                        HEADER + '\n12  daily_prices  success  never  never  -\n'])
    def test_unparseable_output_is_a_warning(self, host, stdout):
        code, out, _err = run([], host, runner=Fake(jobs=(0, stdout, '')))
        assert code == 0
        assert 'WARN daily_prices: could not parse flask jobs list' in lines(out)

    def test_stuck_jobs(self, host):
        table = jobs_table(
            (14, 'riot_sync', 'running', '2026-12-01 06:00:00', '-', '-'),
            (13, 'value_snapshot', 'queued', '2026-12-01 08:00:00', '-', '-'),
            (12, 'products_refresh', 'queued', '2026-12-01 08:00:01', '-', '-'),
            (11, 'daily_prices', 'success', '2026-12-01 05:30:00', '2026-12-01 05:31:02', '-'))
        code, out, _err = run([], host, runner=Fake(jobs=(0, table, '')))
        assert code == 0
        assert 'WARN job 14: riot_sync running since 2026-12-01 06:00:00 UTC (4 h)' in lines(out)
        assert 'WARN job 13: value_snapshot queued since 2026-12-01 08:00:00 UTC (2 h)' in lines(out)
        assert not any('job 12' in line for line in lines(out))
        assert not any(line.startswith('OK   jobs') for line in lines(out))

    def test_messages_with_double_spaces_are_ignored(self, host):
        _code, out, _err = run([], host)
        assert 'OK   daily_prices: last success 2026-12-01 05:31:02 UTC (4 h ago)' in lines(out)
        assert 'hunter2' not in out and 'Loader' not in out


class TestTls:
    @pytest.mark.parametrize('days, level', [(14, 'OK  '), (13, 'WARN'), (3, 'WARN'),
                                             (2, 'FAIL'), (0, 'FAIL')])
    def test_thresholds(self, host, days, level):
        expiry = NOW + timedelta(days=days, minutes=1)
        code, out, _err = run(['--cert-host', 'app.example.test'], host,
                              cert=lambda h, p, t: expiry)
        assert (f'{level} tls app.example.test: expires {expiry:%Y-%m-%d} ({days} days)'
                in lines(out))
        assert code == (1 if level == 'FAIL' else 0)

    def test_host_port_and_timeout(self, host):
        seen = []
        _code, out, _err = run(['--cert-host', 'app.example.test:8443'], host,
                               cert=lambda h, p, t: seen.append((h, p, t)) or NOW + timedelta(30))
        assert seen == [('app.example.test', 8443, 5)]
        assert any(line.startswith('OK   tls app.example.test:8443: expires') for line in lines(out))

    def test_the_default_port(self, host):
        seen = []
        run(['--cert-host', 'app.example.test'], host,
            cert=lambda h, p, t: seen.append(p) or NOW + timedelta(30))
        assert seen == [443]

    def test_a_check_that_fails(self, host):
        import ssl

        def broken(h, p, t):
            raise ssl.SSLCertVerificationError('certificate has expired')
        code, out, _err = run(['--cert-host', 'app.example.test'], host, cert=broken)
        assert code == 1
        assert ('FAIL tls app.example.test: could not check the certificate '
                '(SSLCertVerificationError)') in lines(out)

    @pytest.mark.parametrize('value', ['app.example.test:', 'app.example.test:https',
                                       'app.example.test:70000', ':443', 'a b'])
    def test_bad_values(self, host, value):
        code, out, err = run(['--cert-host', value], host)
        assert (code, out) == (2, '')
        assert err == 'Error: --cert-host must be HOST or HOST:PORT.\n'


class TestService:
    def test_inactive(self, host):
        code, out, _err = run([], host, runner=Fake(systemctl=(3, 'inactive\n', '')))
        assert code == 1
        assert ('FAIL service rbapp.service: inactive (systemctl is-active exited 3)'
                in lines(out))

    def test_no_systemctl(self, host):
        runner = Fake(systemctl=(127, '', 'systemctl: command not found'))
        code, out, _err = run([], host, runner=runner)
        assert code == 0
        assert 'WARN service rbapp.service: systemctl is not available' in lines(out)

    def test_the_option_and_the_variable(self, host):
        runner = Fake()
        environ = {'RB_BACKUP_DIR': str(host[1]), 'RB_SERVICE': 'other.service'}
        run([], host, runner=runner, environ=environ)
        run(['--service', 'mine@x.service'], host, runner=runner, environ=environ)
        calls = [argv for argv, _c, _e in runner.calls if argv[0] == 'systemctl']
        assert calls == [['systemctl', 'is-active', 'other.service'],
                         ['systemctl', 'is-active', 'mine@x.service']]

    def test_a_bad_name(self, host):
        code, out, err = run(['--service', 'rb app;rm'], host)
        assert (code, out, err) == (2, '', 'Error: --service is not a valid unit name.\n')


class TestHealth:
    def test_a_bad_status(self, host):
        code, out, _err = run(['--url', 'http://127.0.0.1:5000'], host,
                              fetch=lambda url, timeout: 503)
        assert code == 1
        assert 'FAIL health: GET /riftbound/api/v1/health answered 503' in lines(out)

    def test_no_answer(self, host):
        def down(url, timeout):
            raise ConnectionRefusedError(url)
        code, out, _err = run(['--url', 'https://u:pw-secret@app.example.test'], host, fetch=down)
        assert code == 1
        assert 'FAIL health: no answer (ConnectionRefusedError)' in lines(out)
        assert 'pw-secret' not in out and 'app.example.test' not in out

    @pytest.mark.parametrize('value', ['ftp://x', 'app.example.test', 'https://'])
    def test_bad_urls(self, host, value):
        code, out, err = run(['--url', value], host)
        assert (code, out) == (2, '')
        assert err == 'Error: --url must start with http:// or https://\n'

    def test_the_real_fetch_returns_http_error_codes(self, monkeypatch):
        import urllib.error
        import urllib.request

        def fake_urlopen(request, timeout):
            raise urllib.error.HTTPError(request.full_url, 503, 'Unavailable', {}, None)
        monkeypatch.setattr(urllib.request, 'urlopen', fake_urlopen)
        assert check_host.http_status('https://app.example.test/x', 5) == 503
        with pytest.raises(ValueError):
            check_host.http_status('file:///etc/passwd', 5)


class TestCrash:
    def test_a_crashing_check_is_a_fail_and_the_others_run(self, host):
        def broken(_path):
            raise PermissionError('no')
        code, out, _err = run([], host, disk=broken)
        assert code == 1
        assert f'FAIL disk {host[0]}: check crashed (PermissionError)' in lines(out)
        assert 'OK   service rbapp.service: active' in lines(out)


class TestAlert:
    def _env(self, host, tmp_path, **extra):
        env = {'RB_BACKUP_DIR': str(host[1]), 'ALERT_WEBHOOK_URL': WEBHOOK,
               'RB_STATE_DIR': str(tmp_path / 'state')}
        env.update(extra)
        return env

    def test_nothing_is_sent_when_everything_is_ok(self, host, tmp_path):
        sender = Sender()
        code, out, _err = run(['--alert'], host, environ=self._env(host, tmp_path),
                              sender=sender)
        assert code == 0 and sender.calls == []
        assert not any(line.startswith('Alert ') for line in lines(out))

    def test_each_warn_and_fail_once(self, host, tmp_path):
        sender = Sender()
        env = self._env(host, tmp_path)
        code, out, _err = run(['--alert'], host, environ=env, sender=sender, disk=usage(85),
                              runner=Fake(systemctl=(3, 'failed\n', '')))
        assert code == 1
        assert lines(out)[-3:] == [f'Alert disk {host[0]}: sent', 'Alert service rbapp.service: sent',
                                   'Result: 1 FAIL, 1 WARN']
        contents = [body for _url, body in sender.calls]
        assert len(contents) == 2
        assert b'**[WARN] check_host: WARN disk' in contents[0]
        assert b'**[FAIL] check_host: FAIL service rbapp.service**' in contents[1]
        # the next hour the numbers change, the alert is the same check: skipped
        code, out, _err = run(['--alert'], host, environ=env, sender=sender, disk=usage(86),
                              runner=Fake(systemctl=(3, 'failed\n', '')),
                              now=NOW + timedelta(minutes=30))
        assert f'Alert disk {host[0]}: skipped (sent less than 60 min ago)' in lines(out)
        assert len(sender.calls) == 2

    def test_without_a_webhook(self, host, tmp_path):
        env = {'RB_BACKUP_DIR': str(host[1]), 'RB_STATE_DIR': str(tmp_path / 'state')}
        code, out, err = run(['--alert'], host, environ=env, disk=usage(95))
        assert code == 1
        assert f'Alert disk {host[0]}: not sent (ALERT_WEBHOOK_URL is not set)' in lines(out)
        assert err.startswith('ALERT [FAIL] check_host: FAIL disk ')

    def test_a_delivery_failure_exits_3(self, host, tmp_path):
        code, out, _err = run(['--alert'], host, environ=self._env(host, tmp_path),
                              disk=usage(85), sender=Sender(error=OSError('down')))
        assert code == 3
        assert f'Alert disk {host[0]}: FAILED (OSError)' in lines(out)
        assert lines(out)[-1] == 'Result: 0 FAIL, 1 WARN'
        assert 'hook-secret' not in out

    def test_no_alert_without_the_option(self, host, tmp_path):
        sender = Sender()
        run([], host, environ=self._env(host, tmp_path), disk=usage(95), sender=sender)
        assert sender.calls == []


class TestScript:
    def test_a_crash_of_the_script(self, host, monkeypatch):
        def boom(*_a, **_k):
            raise RuntimeError('x')
        monkeypatch.setattr(check_host, 'run_checks', boom)
        code, out, _err = run([], host)
        assert code == 3
        assert out.endswith('FAILED: check_host crashed (RuntimeError).\n')

    def test_the_real_runner_is_the_deploy_one(self):
        assert check_host.SubprocessRunner is sys.modules['deploy'].SubprocessRunner

    def test_alerts_go_through_the_alert_module(self):
        assert check_host.alert.deliver.__module__ == 'alert'

    def test_no_shell_and_no_third_party_import(self):
        text = SCRIPT.read_text(encoding='utf-8')
        assert 'shell=True' not in text
        imports = set(re.findall(r'^(?:from|import) (\w+)', text, re.MULTILINE))
        assert imports <= {'__future__', 'argparse', 'os', 're', 'shutil', 'socket', 'ssl',
                           'sys', 'urllib', 'datetime', 'pathlib', 'typing', 'alert', 'deploy'}


# --- S5: docs ----------------------------------------------------------------------------------

class TestDocs:
    def test_env_additions(self):
        text = (ROOT / 'docs' / 'knowledge' / 'env-additions-f12e.txt').read_text(encoding='utf-8')
        assert text.startswith('\n')
        names = [line.split('=')[0] for line in text.splitlines()
                 if line and not line.startswith('#')]
        assert names == ['ALERT_WEBHOOK_URL', 'ALERT_WEBHOOK_FORMAT', 'ALERT_DEDUP_MINUTES',
                         'RB_STATE_DIR', 'HEARTBEAT_URL_DAILY_PRICES', 'HEARTBEAT_URL_RIOT_SYNC',
                         'HEARTBEAT_URL_VALUE_SNAPSHOT', 'HEARTBEAT_URL_PRODUCTS_REFRESH',
                         'HEARTBEAT_URL_PRICE_ALERTS', 'HEARTBEAT_URL_SESSIONS_PURGE']
        assert all(line.endswith('=') for line in text.splitlines()
                   if line and not line.startswith('#'))
        assert all(len(line) <= 60 for line in text.splitlines())

    def test_runbook_section(self):
        text = (ROOT / 'docs' / 'knowledge' / 'ops-runbook.md').read_text(encoding='utf-8')
        section = text.split('## Monitoring and alerts (F12-e)', 1)[1].split('\n## ', 1)[0]
        for needle in ('scripts/alert.py send --title test --message test',
                       'scripts/check_host.py', 'ALERT_WEBHOOK_URL', 'ALERT_WEBHOOK_FORMAT',
                       'ALERT_DEDUP_MINUTES', 'RB_STATE_DIR', 'HEARTBEAT_URL_DAILY_PRICES',
                       'HEARTBEAT_URL_<KIND>', 'Webhook', '/riftbound/api/v1/health',
                       '5 minutes', 'riftbound-alert@.service', 'riftbound-check-host.timer',
                       'OnFailure=riftbound-alert@%n.service', 'systemctl daemon-reload',
                       'Rollback', 'flask config check'):
            assert needle in section, needle
        assert 'discord.com/api/webhooks/' not in text

    def test_state_agents_and_readme(self):
        state = (ROOT / 'docs' / 'knowledge' / 'state.md').read_text(encoding='utf-8')
        assert '| F12-e monitoring | implemented, not deployed |' in state
        agents = (ROOT / 'AGENTS.md').read_bytes()
        assert agents.count(b'\n') == agents.count(b'\r\n')
        text = agents.decode('utf-8')
        for needle in ('alert.py', 'check_host.py', 'ALERT_WEBHOOK_URL', 'HEARTBEAT_URL_<KIND>',
                       'RB_STATE_DIR', 'riftbound-alert@.service'):
            assert needle in text, needle
        readme = (ROOT / 'docs' / 'requirements' / 'F12' / 'README.md').read_text(encoding='utf-8')
        assert '**F12-e done by scripts, 2026-12-01:**' in readme
