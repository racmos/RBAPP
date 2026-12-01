"""F12-e S1: `scripts/alert.py`, the alert sender.

The HTTP POST goes through a fake sender and the state lives in a pytest temporary folder: no test
reaches the network, a webhook or the real `~/.local/state`.
"""
import importlib.util
import io
import json
import os
import re
import stat
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'scripts' / 'alert.py'
NOW = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
WEBHOOK = 'https://discord.example.test/api/webhooks/123/very-secret-webhook-token'


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


alert = _load(SCRIPT, 'alert_script_under_test')


class Sender:
    """Records every POST; answers `status` or raises `error`."""

    def __init__(self, status=204, error=None):
        self.calls = []
        self.status, self.error = status, error

    def __call__(self, url, body, timeout):
        self.calls.append((url, json.loads(body.decode('utf-8')), timeout))
        if self.error is not None:
            raise self.error
        return self.status


@pytest.fixture
def env(tmp_path):
    return {'ALERT_WEBHOOK_URL': WEBHOOK, 'RB_STATE_DIR': str(tmp_path / 'state')}


def send(argv, environ, sender=None, now=NOW):
    out, err = io.StringIO(), io.StringIO()
    code = alert.main(argv, environ=environ, sender=sender or Sender(), now=lambda: now,
                      host='rbhost', out=out, err=err)
    return code, out.getvalue(), err.getvalue()


BASIC = ['send', '--title', 'riftbound-jobs.service failed', '--message', 'Check the journal']


class TestSend:
    def test_a_discord_body_by_default(self, env):
        sender = Sender()
        code, out, err = send(BASIC, env, sender)
        assert (code, out, err) == (0, 'Alert sent.\n', '')
        [(url, body, timeout)] = sender.calls
        assert url == WEBHOOK and timeout == 10
        assert body == {
            'content': '**[FAIL] riftbound-jobs.service failed**\nCheck the journal\n'
                       'rbhost - 2026-12-01 10:00:00 UTC',
            'allowed_mentions': {'parse': []}}

    def test_a_warning(self, env):
        sender = Sender()
        send([*BASIC, '--severity', 'warn'], env, sender)
        assert sender.calls[0][1]['content'].startswith('**[WARN] riftbound-jobs.service')

    def test_the_generic_format(self, env):
        sender = Sender(status=200)
        env['ALERT_WEBHOOK_FORMAT'] = 'generic'
        code, out, _err = send([*BASIC, '--severity', 'warn'], env, sender)
        assert code == 0 and out == 'Alert sent.\n'
        assert sender.calls[0][1] == {'title': 'riftbound-jobs.service failed',
                                      'message': 'Check the journal', 'severity': 'warn',
                                      'host': 'rbhost'}

    def test_an_unknown_format_falls_back_to_discord(self, env):
        sender = Sender()
        env['ALERT_WEBHOOK_FORMAT'] = 'slack'
        code, _out, err = send(BASIC, env, sender)
        assert code == 0
        assert err == 'WARN: ALERT_WEBHOOK_FORMAT must be discord or generic: discord used.\n'
        assert 'content' in sender.calls[0][1]

    def test_a_bad_severity_is_a_usage_error(self, env):
        with pytest.raises(SystemExit) as exc:
            send([*BASIC, '--severity', 'info'], env)
        assert exc.value.code == 2


class TestNoWebhook:
    @pytest.mark.parametrize('value', [None, '', '   '])
    def test_one_line_on_stderr_and_exit_0(self, tmp_path, value):
        environ = {'RB_STATE_DIR': str(tmp_path / 'state')}
        if value is not None:
            environ['ALERT_WEBHOOK_URL'] = value
        sender = Sender()
        code, out, err = send(['send', '--title', 'T', '--message', 'line one\nline two'],
                              environ, sender)
        assert (code, out) == (0, '')
        assert err == ('ALERT [FAIL] T: line one line two '
                       '(ALERT_WEBHOOK_URL is not set: not sent)\n')
        assert sender.calls == []
        assert not (tmp_path / 'state').exists()


class TestFailures:
    @pytest.mark.parametrize('error, name', [
        (urllib.error.URLError('down ' + WEBHOOK), 'URLError'),
        (TimeoutError('timed out'), 'TimeoutError'),
        (urllib.error.HTTPError(WEBHOOK, 404, 'Not Found', {}, None), 'HTTPError'),
    ])
    def test_a_failed_delivery_exits_1_without_the_url(self, env, error, name):
        code, out, err = send(BASIC, env, Sender(error=error))
        assert code == 1 and out == ''
        assert err == f'FAILED: alert delivery failed ({name}).\n'
        assert 'very-secret' not in out + err

    def test_a_non_2xx_answer_is_a_failure(self, env):
        code, _out, err = send(BASIC, env, Sender(status=302))
        assert code == 1 and 'FAILED: alert delivery failed' in err

    def test_a_webhook_that_is_not_http(self, env):
        env['ALERT_WEBHOOK_URL'] = 'file:///etc/passwd'
        sender = Sender()
        code, out, err = send(BASIC, env, sender)
        assert code == 1 and out == ''
        assert err == ('FAILED: alert not sent: ALERT_WEBHOOK_URL must start with https:// '
                       'or http://.\n')
        assert sender.calls == []
        assert '/etc/passwd' not in err

    def test_the_real_sender_refuses_other_schemes(self):
        with pytest.raises(ValueError):
            alert.http_post('file:///etc/passwd', b'{}', 1)


class TestRedaction:
    def test_secrets_never_reach_the_body(self, env):
        sender = Sender()
        message = ('db postgresql://rb:hunter2-pw@db.example.test/x key '
                   'rb_live_0123456789abcdef0123456789abcdef01234567 header bearer abc.def-ghi '
                   'user someone.name+tag@example.org url ' + WEBHOOK)
        send(['send', '--title', 'mail admin@example.org', '--message', message], env, sender)
        content = sender.calls[0][1]['content']
        for secret in ('hunter2-pw', '0123456789abcdef', 'abc.def-ghi', 'someone.name',
                       'admin@example.org', 'very-secret-webhook-token'):
            assert secret not in content, secret
        assert 'postgresql://rb:***@db.example.test' in content
        assert 'rb_live_[redacted]' in content
        assert 'Bearer [redacted]' in content
        assert '[email]' in content

    def test_the_stderr_line_is_redacted_too(self, tmp_path):
        environ = {'RB_STATE_DIR': str(tmp_path)}
        _code, _out, err = send(['send', '--title', 'T', '--message', 'Bearer s3cr3t-token'],
                                environ)
        assert 's3cr3t' not in err and 'Bearer [redacted]' in err

    def test_long_messages_are_cut_to_1500_characters(self, env):
        sender = Sender(status=200)
        env['ALERT_WEBHOOK_FORMAT'] = 'generic'
        send(['send', '--title', 'x' * 300, '--message', 'a' * 5000], env, sender)
        body = sender.calls[0][1]
        assert body['message'] == 'a' * 1497 + '...'
        assert len(body['message']) == 1500
        assert len(body['title']) == 200 and body['title'].endswith('...')

    def test_a_message_at_the_limit_is_kept(self, env):
        sender = Sender(status=200)
        env['ALERT_WEBHOOK_FORMAT'] = 'generic'
        send(['send', '--title', 'T', '--message', 'b' * 1500], env, sender)
        assert sender.calls[0][1]['message'] == 'b' * 1500


class TestDedup:
    def test_the_same_alert_within_the_window_is_skipped(self, env):
        sender = Sender()
        assert send(BASIC, env, sender)[0] == 0
        code, out, err = send(BASIC, env, sender, now=NOW + timedelta(minutes=59))
        assert (code, out, err) == (
            0, 'Alert skipped: the same alert was sent less than 60 min ago.\n', '')
        assert len(sender.calls) == 1

    def test_after_the_window_it_is_sent_again(self, env):
        sender = Sender()
        send(BASIC, env, sender)
        send(BASIC, env, sender, now=NOW + timedelta(minutes=60))
        assert len(sender.calls) == 2

    def test_a_different_alert_is_sent(self, env):
        sender = Sender()
        send(BASIC, env, sender)
        send(['send', '--title', 'other', '--message', 'Check the journal'], env, sender)
        send([*BASIC, '--severity', 'warn'], env, sender)
        assert len(sender.calls) == 3

    def test_the_window_comes_from_the_variable(self, env):
        sender = Sender()
        env['ALERT_DEDUP_MINUTES'] = '5'
        send(BASIC, env, sender)
        _code, out, _err = send(BASIC, env, sender, now=NOW + timedelta(minutes=4))
        assert out == 'Alert skipped: the same alert was sent less than 5 min ago.\n'
        send(BASIC, env, sender, now=NOW + timedelta(minutes=5))
        assert len(sender.calls) == 2

    def test_zero_turns_it_off(self, env):
        sender = Sender()
        env['ALERT_DEDUP_MINUTES'] = '0'
        send(BASIC, env, sender)
        send(BASIC, env, sender)
        assert len(sender.calls) == 2

    @pytest.mark.parametrize('value', ['ten', '-1', '10081', '1.5'])
    def test_an_invalid_window_warns_and_uses_60(self, env, value):
        sender = Sender()
        env['ALERT_DEDUP_MINUTES'] = value
        send(BASIC, env, sender)
        code, out, err = send(BASIC, env, sender, now=NOW + timedelta(minutes=59))
        assert code == 0
        assert err == ('WARN: ALERT_DEDUP_MINUTES must be a whole number from 0 to 10080: '
                       '60 used.\n')
        assert out.startswith('Alert skipped') and len(sender.calls) == 1

    def test_a_failed_delivery_is_not_recorded(self, env):
        send(BASIC, env, Sender(error=OSError('down')))
        sender = Sender()
        assert send(BASIC, env, sender)[0] == 0
        assert len(sender.calls) == 1

    def test_the_state_file(self, env, tmp_path):
        send(BASIC, env)
        folder = tmp_path / 'state'
        path = folder / 'alerts.json'
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        data = json.loads(path.read_text(encoding='utf-8'))
        [(key, when)] = data.items()
        assert re.fullmatch(r'[0-9a-f]{64}', key)
        assert when == NOW.timestamp()
        assert sorted(p.name for p in folder.iterdir()) == ['alerts.json']
        assert 'Check the journal' not in path.read_text(encoding='utf-8')

    def test_old_entries_are_dropped(self, env, tmp_path):
        folder = tmp_path / 'state'
        folder.mkdir()
        stale = (NOW - timedelta(days=8)).timestamp()
        (folder / 'alerts.json').write_text(json.dumps({'a' * 64: stale}), encoding='utf-8')
        send(BASIC, env)
        data = json.loads((folder / 'alerts.json').read_text(encoding='utf-8'))
        assert 'a' * 64 not in data and len(data) == 1

    @pytest.mark.parametrize('content', ['not json', '[1, 2]', '{"k": "x"}'])
    def test_a_broken_state_counts_as_empty(self, env, tmp_path, content):
        folder = tmp_path / 'state'
        folder.mkdir()
        (folder / 'alerts.json').write_text(content, encoding='utf-8')
        sender = Sender()
        assert send(BASIC, env, sender)[0] == 0
        assert len(sender.calls) == 1

    def test_a_state_that_cannot_be_saved_only_warns(self, env, tmp_path):
        blocker = tmp_path / 'blocker'
        blocker.write_text('a file, not a folder', encoding='utf-8')
        env['RB_STATE_DIR'] = str(blocker / 'state')
        code, out, err = send(BASIC, env)
        assert (code, out) == (0, 'Alert sent.\n')
        assert re.fullmatch(r'WARN: could not save the alert state \(\w+\): the next identical '
                            r'alert is not suppressed\.\n', err)

    def test_the_default_state_folder(self, monkeypatch, tmp_path):
        monkeypatch.setenv('HOME', str(tmp_path))
        sender = Sender()
        send(BASIC, {'ALERT_WEBHOOK_URL': WEBHOOK}, sender)
        assert (tmp_path / '.local' / 'state' / 'rbapp' / 'alerts.json').is_file()


class TestDeliver:
    """The function check_host.py calls."""

    def test_statuses(self, env):
        sender = Sender()
        kwargs = dict(environ=env, sender=sender, now=lambda: NOW, host='h', err=io.StringIO())
        first = alert.deliver('T', 'M', 'warn', key='k1', **kwargs)
        assert first == alert.Delivery('sent', '')
        assert alert.deliver('T', 'other text', 'warn', key='k1', **kwargs).status == 'duplicate'
        assert alert.deliver('T', 'M', 'warn', key='k2', **kwargs).status == 'sent'
        failing = dict(kwargs, sender=Sender(error=OSError('x')))
        assert alert.deliver('T', 'M', 'fail', key='k3', **failing) == alert.Delivery(
            'failed', 'OSError')
        off = dict(kwargs, environ={'RB_STATE_DIR': env['RB_STATE_DIR']})
        assert alert.deliver('T', 'M', 'fail', **off).status == 'off'


class TestScript:
    def test_no_shell_and_no_third_party_import(self):
        text = SCRIPT.read_text(encoding='utf-8')
        assert 'shell=True' not in text
        imports = set(re.findall(r'^(?:from|import) (\w+)', text, re.MULTILINE))
        assert imports <= {'__future__', 'argparse', 'hashlib', 'json', 'os', 're', 'socket',
                           'sys', 'urllib', 'datetime', 'pathlib', 'typing', 'deploy'}

    def test_the_redaction_starts_from_the_deploy_one(self):
        import sys
        assert alert.deploy_redact is sys.modules['deploy'].redact

    def test_the_url_is_never_in_the_source_output_strings(self):
        # the webhook value is only passed to the sender, never formatted into a line
        text = SCRIPT.read_text(encoding='utf-8')
        assert not re.search(r"f'[^']*\{(self\.)?url\}", text)
        assert os.access(SCRIPT, os.R_OK)
