"""F4-a S5/S6, F4-b S7: systemd templates under docs/systemd/ and the runbook
section.

The templates hold placeholders only: the same user, working directory and
environment file as docs/riftbound.service, and no host values."""
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SYSTEMD = REPO / 'docs' / 'systemd'
IPV4 = re.compile(r'\b\d{1,3}(?:\.\d{1,3}){3}\b')


def _directives(path):
    """`Key=value` lines of a unit file (comments skipped); repeated keys keep the last."""
    found = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if line and not line.startswith(('#', ';', '[')) and '=' in line:
            key, _, value = line.partition('=')
            found[key] = value
    return found


APP = _directives(REPO / 'docs' / 'riftbound.service')
VENV_FLASK = APP['WorkingDirectory'] + '/venv/bin/flask'

UNITS = ['riftbound-jobs.service', 'riftbound-jobs.timer', 'riftbound-daily.service',
         'riftbound-daily.timer', 'riftbound-daily-retry.service',
         'riftbound-daily-retry.timer', 'riftbound-riot-sync-am.service',
         'riftbound-riot-sync-am.timer', 'riftbound-riot-sync-pm.service',
         'riftbound-riot-sync-pm.timer', 'riftbound-backup.service', 'riftbound-backup.timer',
         'riftbound-sessions-purge.service', 'riftbound-sessions-purge.timer',
         # F12-d: the new backups (the live riftbound-backup.* above stay as they are)
         'riftbound-backup-daily.service', 'riftbound-backup-daily.timer',
         'riftbound-backup-weekly.service', 'riftbound-backup-weekly.timer',
         'riftbound-backup-prune.service', 'riftbound-backup-prune.timer',
         # F12-e: the alert unit and the hourly host checks
         'riftbound-alert@.service', 'riftbound-check-host.service',
         'riftbound-check-host.timer',
         # F13-i G3: the weekly reference snapshots
         'riftbound-reference-refresh.service', 'riftbound-reference-refresh.timer']


def test_exactly_the_twenty_five_templates_exist():
    assert sorted(p.name for p in SYSTEMD.iterdir() if p.is_file()) == sorted(UNITS)
    # F12-c: the one sub-folder holds the go-live drop-in template of the live unit, nothing else
    assert [p.name for p in SYSTEMD.iterdir() if p.is_dir()] == ['rbapp.service.d']
    assert [p.name for p in (SYSTEMD / 'rbapp.service.d').iterdir()] == [
        'production.conf.example']


@pytest.mark.parametrize('name', [u for u in UNITS if u.endswith('.service')])
def test_services_run_oneshot_like_the_app_service(name):
    unit = _directives(SYSTEMD / name)
    assert unit['Type'] == 'oneshot'
    for key in ('User', 'Group', 'WorkingDirectory', 'EnvironmentFile'):
        assert unit[key] == APP[key], key


def test_jobs_service_runs_the_runner_under_flock():
    unit = _directives(SYSTEMD / 'riftbound-jobs.service')
    assert unit['ExecStart'] == (
        f'/usr/bin/flock -n /run/riftbound/jobs.lock {VENV_FLASK} jobs run-pending')
    assert unit['RuntimeDirectory'] == 'riftbound'


def test_jobs_timer_every_minute():
    unit = _directives(SYSTEMD / 'riftbound-jobs.timer')
    assert unit['OnCalendar'] == '*-*-* *:*:00'
    assert unit['Persistent'] == 'false'
    assert unit['Unit'] == 'riftbound-jobs.service'
    assert unit['WantedBy'] == 'timers.target'


def test_daily_units():
    service = SYSTEMD / 'riftbound-daily.service'
    assert _directives(service)['ExecStart'] == f'{VENV_FLASK} jobs enqueue daily_prices'
    timer = _directives(SYSTEMD / 'riftbound-daily.timer')
    assert timer['OnCalendar'] == '*-*-* 06:30:00 Europe/Madrid'
    assert timer['Unit'] == 'riftbound-daily.service'


def test_retry_units_enqueue_unless_succeeded_today():
    service = _directives(SYSTEMD / 'riftbound-daily-retry.service')
    assert service['ExecStart'] == (
        f'{VENV_FLASK} jobs enqueue daily_prices --unless-succeeded-today')
    timer = _directives(SYSTEMD / 'riftbound-daily-retry.timer')
    assert timer['OnCalendar'] == '*-*-* 08:00:00 Europe/Madrid'
    assert timer['Unit'] == 'riftbound-daily-retry.service'


@pytest.mark.parametrize('name', ['riftbound-daily.service', 'riftbound-daily-retry.service'])
def test_daily_services_match_the_jobs_service(name):
    jobs_unit = _directives(SYSTEMD / 'riftbound-jobs.service')
    unit = _directives(SYSTEMD / name)
    for key in ('User', 'Group', 'WorkingDirectory', 'Environment', 'EnvironmentFile'):
        assert unit[key] == jobs_unit[key], key


@pytest.mark.parametrize('name', [u for u in UNITS if 'daily' in u])
def test_daily_and_retry_units_no_longer_wait_for_f4b(name):
    assert 'Install with F4-b' not in (SYSTEMD / name).read_text(encoding='utf-8')


@pytest.mark.parametrize('name', UNITS)
def test_no_host_values(name):
    text = (SYSTEMD / name).read_text(encoding='utf-8')
    assert not IPV4.search(text)
    assert 'http' not in text


def _scheduled_jobs_section():
    runbook = (REPO / 'docs' / 'knowledge' / 'ops-runbook.md').read_text(encoding='utf-8')
    return runbook.split('## Scheduled jobs', 1)[1].split('\n## ', 1)[0]


def test_runbook_daily_prices_section():
    section = _scheduled_jobs_section()
    for needle in ('riftbound-daily.service', 'riftbound-daily-retry.service',
                   'systemctl enable --now riftbound-daily.timer riftbound-daily-retry.timer',
                   'flask jobs enqueue daily_prices',
                   'flask jobs enqueue daily_prices --unless-succeeded-today',
                   'flask jobs list', 'flask shell', 'rbjob_result', 'review_total',
                   'no_candidates', 'ambiguous', 'conflict', 'ignored_pair',
                   'systemctl disable --now riftbound-daily.timer riftbound-daily-retry.timer',
                   "DELETE FROM riftbound.rbjobs WHERE rbjob_kind = 'daily_prices'",
                   'flask db downgrade 0007_jobs'):
        assert needle in section, needle
    assert 'flask jobs show' not in section
    assert 'do not install them before F4-b' not in section


def test_runbook_scheduled_jobs_section():
    section = _scheduled_jobs_section()
    for needle in ('docs/systemd/', 'systemctl daemon-reload',
                   'systemctl enable --now riftbound-jobs.timer',
                   'flask jobs enqueue heartbeat', 'flask jobs list',
                   'journalctl -u riftbound-jobs.service', 'flask jobs run-pending',
                   'systemctl disable --now riftbound-jobs.timer', 'F4-b',
                   'flask db upgrade', 'flask db check'):
        assert needle in section, needle


def test_riot_sync_units():
    for slot, hour in (('am', '08:00:00'), ('pm', '14:00:00')):
        service = _directives(SYSTEMD / f'riftbound-riot-sync-{slot}.service')
        assert service['ExecStart'] == (
            f'{VENV_FLASK} jobs enqueue riot_sync --param trigger=schedule '
            f'--param slot={slot}')
        assert service['SuccessExitStatus'] == '1'
        timer = _directives(SYSTEMD / f'riftbound-riot-sync-{slot}.timer')
        assert timer['OnCalendar'] == f'*-*-* {hour} Europe/Madrid'
        assert timer['Unit'] == f'riftbound-riot-sync-{slot}.service'


@pytest.mark.parametrize('name', ['riftbound-riot-sync-am.service',
                                  'riftbound-riot-sync-pm.service'])
def test_riot_services_match_the_jobs_service(name):
    jobs_unit = _directives(SYSTEMD / 'riftbound-jobs.service')
    unit = _directives(SYSTEMD / name)
    for key in ('User', 'Group', 'WorkingDirectory', 'Environment', 'EnvironmentFile'):
        assert unit[key] == jobs_unit[key], key


def test_backup_units():
    service = _directives(SYSTEMD / 'riftbound-backup.service')
    script = APP['WorkingDirectory'] + '/scripts/db_backup.py'
    assert service['ExecStart'] == f"{APP['WorkingDirectory']}/venv/bin/python {script}"
    assert (REPO / 'scripts' / 'db_backup.py').is_file()
    timer = _directives(SYSTEMD / 'riftbound-backup.timer')
    assert timer['OnCalendar'] == '*-*-* 03:30:00 Europe/Madrid'
    # a night missed while the host was off is made up at the next boot
    assert timer['Persistent'] == 'true'
    assert timer['Unit'] == 'riftbound-backup.service'


def test_runbook_nightly_backup_section():
    runbook = (REPO / 'docs' / 'knowledge' / 'ops-runbook.md').read_text(encoding='utf-8')
    section = runbook.split('## Nightly backup', 1)[1].split('\n## ', 1)[0]
    for needle in ('scripts/db_backup.py', 'riftbound-backup.timer', 'enable --now',
                   'disable --now', 'riftbound_pre_', 'ls -l ~/backups/rbapp'):
        assert needle in section, needle


# --- F9-a S14: the daily session purge -------------------------------------------------------

def test_sessions_purge_units():
    service = _directives(SYSTEMD / 'riftbound-sessions-purge.service')
    assert service['ExecStart'] == (
        f'{VENV_FLASK} jobs enqueue sessions_purge --unless-succeeded-today')
    jobs_unit = _directives(SYSTEMD / 'riftbound-jobs.service')
    for key in ('User', 'Group', 'WorkingDirectory', 'Environment', 'EnvironmentFile'):
        assert service[key] == jobs_unit[key], key
    timer = _directives(SYSTEMD / 'riftbound-sessions-purge.timer')
    assert timer['OnCalendar'] == '*-*-* 04:15:00 Europe/Madrid'
    assert timer['Persistent'] == 'true'
    assert timer['Unit'] == 'riftbound-sessions-purge.service'
    assert timer['WantedBy'] == 'timers.target'


def test_runbook_sessions_purge_section():
    section = _scheduled_jobs_section().split('### Session purge (F9-a)', 1)[1].split('\n### ', 1)[0]
    for needle in ('riftbound-sessions-purge.service', 'riftbound-sessions-purge.timer',
                   'systemctl enable --now riftbound-sessions-purge.timer',
                   'systemctl disable --now riftbound-sessions-purge.timer',
                   'flask sessions purge --dry-run', 'flask jobs enqueue sessions_purge',
                   'flask jobs list',
                   "DELETE FROM riftbound.rbjobs WHERE rbjob_kind = 'sessions_purge'",
                   'flask db downgrade 0028_legacy_schema_cleanup', 'signs in again'):
        assert needle in section, needle


# --- F12-d: daily / weekly / prune backups -------------------------------------------------------

BACKUP_SCRIPT = APP['WorkingDirectory'] + '/scripts/backup.py'
VENV_PYTHON = APP['WorkingDirectory'] + '/venv/bin/python'


@pytest.mark.parametrize('slot, args, calendar', [
    ('daily', 'run', '*-*-* 03:30:00 Europe/Madrid'),
    ('weekly', 'run --weekly', 'Sun *-*-* 04:00:00 Europe/Madrid'),
    ('prune', 'prune', '*-*-* 04:30:00 Europe/Madrid'),
])
def test_f12d_backup_units(slot, args, calendar):
    service_path = SYSTEMD / f'riftbound-backup-{slot}.service'
    service = _directives(service_path)
    assert service['Type'] == 'oneshot'
    assert service['ExecStart'] == f'{VENV_PYTHON} {BACKUP_SCRIPT} {args}'
    for key in ('User', 'Group', 'WorkingDirectory', 'EnvironmentFile'):
        assert service[key] == APP[key], key
    # F12-e: a failure posts an alert (was: only a comment, no OnFailure= yet)
    assert service['OnFailure'] == 'riftbound-alert@%n.service'
    timer = _directives(SYSTEMD / f'riftbound-backup-{slot}.timer')
    assert timer['OnCalendar'] == calendar
    assert timer['Persistent'] == 'true'
    assert timer['Unit'] == f'riftbound-backup-{slot}.service'
    assert timer['WantedBy'] == 'timers.target'
    assert (REPO / 'scripts' / 'backup.py').is_file()


def test_the_live_nightly_backup_is_untouched():
    """The live timer keeps calling db_backup.py (F12-d adds units, it replaces none)."""
    service = _directives(SYSTEMD / 'riftbound-backup.service')
    assert service['ExecStart'].endswith('/scripts/db_backup.py')


# --- F12-e: alert unit, host checks, OnFailure= ----------------------------------------------------

ALERTED = ['riftbound-jobs.service', 'riftbound-daily.service', 'riftbound-daily-retry.service',
           'riftbound-riot-sync-am.service', 'riftbound-riot-sync-pm.service',
           'riftbound-sessions-purge.service', 'riftbound-backup.service',
           'riftbound-backup-daily.service', 'riftbound-backup-weekly.service',
           'riftbound-backup-prune.service', 'riftbound-check-host.service',
           'riftbound-reference-refresh.service']


def _unit_section(path):
    text = path.read_text(encoding='utf-8')
    return text.split('[Unit]', 1)[1].split('[Service]', 1)[0]


@pytest.mark.parametrize('name', ALERTED)
def test_failures_start_the_alert_unit(name):
    assert 'OnFailure=riftbound-alert@%n.service' in _unit_section(SYSTEMD / name).splitlines()


def test_every_other_service_is_alerted_except_the_alert_unit():
    services = {u for u in UNITS if u.endswith('.service')}
    assert services - set(ALERTED) == {'riftbound-alert@.service'}
    assert 'OnFailure' not in _directives(SYSTEMD / 'riftbound-alert@.service')   # no loop


def test_alert_unit():
    unit = _directives(SYSTEMD / 'riftbound-alert@.service')
    assert unit['ExecStart'] == (
        f'{VENV_PYTHON} {APP["WorkingDirectory"]}/scripts/alert.py send --severity fail '
        '--title "%i failed" --message "The systemd unit %i failed. Check: journalctl -u %i '
        '-n 50 --no-pager"')
    assert unit['StateDirectory'] == 'rbapp'
    assert unit['Environment'] == '"RB_STATE_DIR=/var/lib/rbapp"'
    assert (REPO / 'scripts' / 'alert.py').is_file()


def test_check_host_units():
    service = _directives(SYSTEMD / 'riftbound-check-host.service')
    assert service['ExecStart'] == (
        f'{VENV_PYTHON} {APP["WorkingDirectory"]}/scripts/check_host.py --alert '
        f'--data-dir {APP["WorkingDirectory"]} --url <APP_URL> --cert-host <PUBLIC_HOST>')
    # exit 1 = a FAIL the script already alerted; 2 (usage) and 3 (crash, delivery) alert
    assert service['SuccessExitStatus'] == '1'
    assert service['StateDirectory'] == 'rbapp'
    assert service['Environment'] == '"RB_STATE_DIR=/var/lib/rbapp"'
    timer = _directives(SYSTEMD / 'riftbound-check-host.timer')
    assert timer['OnCalendar'] == '*-*-* *:10:00'
    assert timer['Persistent'] == 'false'
    assert timer['Unit'] == 'riftbound-check-host.service'
    assert timer['WantedBy'] == 'timers.target'
    assert (REPO / 'scripts' / 'check_host.py').is_file()


def test_runbook_monitoring_section_names_every_unit():
    runbook = (REPO / 'docs' / 'knowledge' / 'ops-runbook.md').read_text(encoding='utf-8')
    section = runbook.split('## Monitoring and alerts (F12-e)', 1)[1].split('\n## ', 1)[0]
    for name in ALERTED + ['riftbound-alert@.service', 'riftbound-check-host.timer']:
        assert name in section, name


# --- F13-i G3: the weekly reference snapshots ----------------------------------------------------

def test_reference_refresh_units():
    service = _directives(SYSTEMD / 'riftbound-reference-refresh.service')
    assert service['Type'] == 'oneshot'
    assert service['ExecStart'] == (
        f'/usr/bin/flock -n /run/riftbound-reference/refresh.lock {VENV_FLASK} '
        'cards reference refresh')
    assert service['RuntimeDirectory'] == 'riftbound-reference'
    jobs_unit = _directives(SYSTEMD / 'riftbound-jobs.service')
    for key in ('User', 'Group', 'WorkingDirectory', 'Environment', 'EnvironmentFile'):
        assert service[key] == jobs_unit[key], key
    assert service['OnFailure'] == 'riftbound-alert@%n.service'
    assert service['After'] == 'network-online.target'
    assert service['Wants'] == 'network-online.target'
    timer = _directives(SYSTEMD / 'riftbound-reference-refresh.timer')
    assert timer['OnCalendar'] == 'Sun *-*-* 05:30:00 Europe/Madrid'
    assert timer['Persistent'] == 'true'
    assert timer['Unit'] == 'riftbound-reference-refresh.service'
    assert timer['WantedBy'] == 'timers.target'


def test_runbook_reference_snapshots_section():
    runbook = (REPO / 'docs' / 'knowledge' / 'ops-runbook.md').read_text(encoding='utf-8')
    section = runbook.split('## Reference snapshots (F13-i G3)', 1)[1].split('\n## ', 1)[0]
    for needle in ('riftbound-reference-refresh.service', 'riftbound-reference-refresh.timer',
                   'systemctl enable --now riftbound-reference-refresh.timer',
                   'systemctl disable --now riftbound-reference-refresh.timer',
                   'flask cards reference refresh --dry-run', 'flask cards reference refresh',
                   'flask cards reference status', 'STALE', 'REFERENCE_DIR',
                   'REFERENCE_USER_AGENT', 'robots.txt', 'never calls', 'terms'):
        assert needle in section, needle
