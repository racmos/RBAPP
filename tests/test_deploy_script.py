"""F12-c: `scripts/deploy.py`, the deploy of `origin/main` into the deployed checkout.

Every command goes through a fake runner: no test runs git, pip, npm, systemctl, journalctl or
curl for real, touches the real service or database, or reaches the network. The checkout is a
temporary folder; the backups folder too.
"""
import ast
import importlib.util
import io
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'scripts' / 'deploy.py'

CURRENT = '1111111' + '1' * 33
TARGET = '2222222' + '2' * 33
PY = '/venv/bin/python'
URL = 'https://rift.example.test'
NOW = datetime(2026, 11, 30, 10, 15, 2)

HEADS_0033 = ("revision = '0032_api_keys'\ndown_revision = '0031_mfa'\n"
              "revision = '0033_product_kinds'\ndown_revision = '0032_api_keys'\n")
HEADS_0034 = HEADS_0033 + "revision = '0034_new'\ndown_revision = '0033_product_kinds'\n"

APP_HEADERS = ('HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nX-Request-ID: abc\r\n'
               'X-Content-Type-Options: nosniff\r\n'
               'Referrer-Policy: strict-origin-when-cross-origin\r\n\r\n')
CONFIG_OK = 'OK   RB_ENV\nOK   SECRET_KEY\nResult: 0 FAIL, 0 WARN (RB_ENV=development)\n'


def _load():
    spec = importlib.util.spec_from_file_location('deploy_script_under_test', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


deploy = _load()


class Fake:
    """A runner that answers like a healthy host. `rules` (substring of the joined argv ->
    (rc, stdout, stderr) or a callable) win over the defaults, first match first."""

    def __init__(self, paths=(), *, rules=None, status='', branch='main', ancestor=0,
                 jobs='No jobs.\n', heads_target=HEADS_0033, up_to_date=False):
        self.calls = []
        self.pulled = False
        self.paths = list(paths)
        self.rules = list((rules or {}).items())
        self.status = status
        self.branch = branch
        self.ancestor = ancestor
        self.jobs = jobs
        self.heads_target = heads_target
        self.up_to_date = up_to_date

    def target(self):
        return CURRENT if self.up_to_date else TARGET

    def head(self):
        return self.target() if self.pulled else CURRENT

    def defaults(self):
        log = '' if self.up_to_date else '2222222 feat(x): second\n1a1a1a1 docs: first\n'
        return [
            ('git fetch origin', (0, '', '')),
            ('git rev-parse --abbrev-ref HEAD', lambda *a: (0, self.branch + '\n', '')),
            ('git rev-parse origin/main', lambda *a: (0, self.target() + '\n', '')),
            ('git rev-parse HEAD', lambda *a: (0, self.head() + '\n', '')),
            ('git log', (0, log, '')),
            ('git diff --name-only', lambda *a: (0, ''.join(p + '\n' for p in self.paths), '')),
            ('git merge-base', lambda *a: (self.ancestor, '', '')),
            ('git status', lambda *a: (0, self.status, '')),
            ('git grep', self._grep),
            ('git pull', self._pull),
            ('jobs list', lambda *a: (0, self.jobs, '')),
            ('config check', (0, CONFIG_OK, '')),
            ('db_backup.py', self._backup),
            ('curl', self._curl),
            ('journalctl', (0, 'INFO request_id=1 method=GET path=/x status=200\n', '')),
        ]

    def _grep(self, argv, cwd, env):
        return 0, (self.heads_target if 'origin/main' in argv else HEADS_0033), ''

    def _pull(self, argv, cwd, env):
        self.pulled = True
        return 0, 'Fast-forward\n', ''

    @staticmethod
    def _backup(argv, cwd, env):
        folder = Path(argv[argv.index('--dir') + 1])
        (folder / 'riftbound_nightly_20261130_1015.dump').write_bytes(b'PGDMP-data')
        return 0, 'backup riftbound_nightly_20261130_1015.dump 10 bytes; removed 0\n', ''

    @staticmethod
    def _curl(argv, cwd, env):
        url = argv[-1]
        if url.endswith('/riftbound/api/v1/health'):
            return 0, 'HTTP/1.1 200 OK\r\nX-Request-ID: h\r\n\r\n200', ''
        if url.endswith('/riftbound/app/'):
            return 0, APP_HEADERS + '200', ''
        if url.endswith('/riftbound/api/v1/admin/overview'):
            return 0, 'HTTP/1.1 401 UNAUTHORIZED\r\n\r\n401', ''
        return 0, 'HTTP/1.1 404 NOT FOUND\r\n\r\n404', ''

    def __call__(self, argv, *, cwd=None, env=None):
        self.calls.append((list(argv), cwd, env))
        joined = ' '.join(argv)
        for key, answer in self.rules + self.defaults():
            if key in joined:
                result = answer(argv, cwd, env) if callable(answer) else answer
                return deploy.Result(*result)
        return deploy.Result(0, '', '')

    # helpers for the assertions
    def joined(self):
        return [' '.join(argv) for argv, _, _ in self.calls]

    def index(self, fragment):
        for i, joined in enumerate(self.joined()):
            if fragment in joined:
                return i
        raise AssertionError(f'{fragment!r} not run: {self.joined()}')

    def ran(self, fragment):
        return any(fragment in joined for joined in self.joined())


@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / 'checkout'
    (root / 'frontend').mkdir(parents=True)
    return root


@pytest.fixture
def backups(tmp_path):
    return tmp_path / 'backups'


def run(fake, checkout, backups, *args, environ=None, euid=1000):
    out, err, sleeps = io.StringIO(), io.StringIO(), []
    env = {'HOME': str(checkout.parent)} if environ is None else environ
    code = deploy.main(list(args), runner=fake, root=checkout, environ=env, out=out, err=err,
                       now=lambda: NOW, sleep=sleeps.append, geteuid=lambda: euid, python=PY,
                       default_backup_dir=backups)
    return code, out.getvalue(), err.getvalue(), sleeps


def apply(fake, checkout, backups, *args, **kw):
    return run(fake, checkout, backups, '--apply', '--url', URL, *args, **kw)


# --- S1: dry run ---------------------------------------------------------------------------------

class TestDryRun:
    def test_the_plan(self, checkout, backups):
        fake = Fake(['app/api/v1/meta.py', 'docs/knowledge/state.md', 'frontend/src/main.tsx'])
        code, out, err, _ = run(fake, checkout, backups, '--url', URL + '/',
                                '--allow-modified', '.atl/skill-registry.md')
        assert code == 0, out + err
        assert out.splitlines() == [
            'Deploy plan (dry run: nothing changes; add --apply to deploy)',
            f'Checkout:  {checkout}',
            'Service:   rbapp.service',
            f'URL:       {URL}',
            'Current:   1111111 on main',
            'Target:    2222222 (origin/main)',
            'Commits:   2',
            '  2222222 feat(x): second',
            '  1a1a1a1 docs: first',
            'Changed paths: 3',
            '  app/api/v1/meta.py',
            '  docs/knowledge/state.md',
            '  frontend/src/main.tsx',
            'migrations/versions changed: no',
            'requirements.txt changed: no',
            'frontend/ changed: yes (package-lock.json: no)',
            'Migration head: 0033_product_kinds -> 0033_product_kinds',
            'Allowed modified paths: .atl/skill-registry.md',
            'Steps with --apply:',
            '  1. preflight: clean tree, on main, fast-forward, no queued or running job, not root',
            '  2. flask config check',
            '  3. backup: skipped (no migration; --backup forces one)',
            '  4. git pull --ff-only origin main',
            '  5. pip install: skipped (requirements.txt unchanged)',
            '  6. flask db upgrade + flask db check: skipped (no migration)',
            '  7. frontend: npm ci skipped (package-lock.json unchanged); npm run build; '
            'npm run check:dist',
            '  8. restart rbapp.service (backend changed)',
            '  9. smoke checks: health 200, /riftbound/app/ 200, anonymous admin API 401, '
            'headers, journal',
        ]

    def test_it_runs_only_git_fetch_and_read_only_git(self, checkout, backups):
        fake = Fake(['app/x.py', 'migrations/versions/0034_new.py'])
        run(fake, checkout, backups, '--url', URL)
        assert fake.calls, 'nothing ran'
        for argv, cwd, _ in fake.calls:
            assert argv[0] == 'git'
            assert argv[1] in {'fetch', 'rev-parse', 'log', 'diff', 'merge-base', 'status', 'grep'}
            assert cwd == checkout
        assert fake.joined().count('git fetch origin') == 1
        assert not backups.exists()

    def test_migrations_requirements_and_lockfile(self, checkout, backups):
        fake = Fake(['migrations/versions/0034_new.py', 'requirements.txt',
                     'frontend/package-lock.json'], heads_target=HEADS_0034)
        code, out, _, _ = run(fake, checkout, backups)
        assert code == 0
        lines = out.splitlines()
        assert 'URL:       (not set: --url or RB_URL)' in lines
        assert 'migrations/versions changed: yes' in lines
        assert 'requirements.txt changed: yes' in lines
        assert 'frontend/ changed: yes (package-lock.json: yes)' in lines
        assert 'Migration head: 0033_product_kinds -> 0034_new' in lines
        assert 'Allowed modified paths: none' in lines
        assert '  3. backup: yes (migrations changed)' in lines
        assert '  5. pip install -r requirements.txt' in lines
        assert '  6. flask db upgrade + flask db check' in lines
        assert '  7. frontend: npm ci; npm run build; npm run check:dist' in lines
        assert ('  8. restart rbapp.service (migrations changed, requirements.txt changed)'
                in lines)

    def test_flags_change_the_steps(self, checkout, backups):
        fake = Fake(['docs/a.md'])
        code, out, _, _ = run(fake, checkout, backups, '--backup', '--restart', '--no-smoke',
                              '--skip-config-check', '--service', 'other.service')
        assert code == 0
        lines = out.splitlines()
        assert '  2. flask config check: SKIPPED (--skip-config-check)' in lines
        assert '  3. backup: yes (--backup)' in lines
        assert '  7. frontend: skipped (frontend/ unchanged)' in lines
        assert '  8. restart other.service (--restart)' in lines
        assert '  9. smoke checks: SKIPPED (--no-smoke)' in lines
        assert lines.count(deploy.WARN_SKIP_CONFIG) == 1
        assert lines.count(deploy.WARN_NO_SMOKE) == 1

    @pytest.mark.parametrize('paths, line', [
        (['frontend/src/a.ts'], '  8. Restart: not needed (frontend-only deploy: the new build is '
                                'served on the next request).'),
        (['docs/a.md', 'README.md', 'openspec/x.yaml'], '  8. Restart: not needed (docs-only deploy).'),
        (['scripts/deploy.py', 'tests/test_x.py'],
         '  8. Restart: not needed (no backend, migration or requirements change).'),
    ])
    def test_no_restart_is_said(self, checkout, backups, paths, line):
        code, out, _, _ = run(Fake(paths), checkout, backups)
        assert code == 0
        assert line in out.splitlines()

    def test_up_to_date(self, checkout, backups):
        code, out, _, _ = run(Fake(up_to_date=True), checkout, backups)
        assert code == 0
        assert 'Commits:   0' in out.splitlines()
        assert 'Already at origin/main (1111111): nothing to deploy.' in out.splitlines()

    def test_what_would_stop_is_listed(self, checkout, backups):
        fake = Fake(['app/x.py'], status=' M app/y.py\nM  config.py\n', branch='feat/x', ancestor=1)
        code, out, _, _ = run(fake, checkout, backups, euid=0)
        assert code == 0
        lines = out.splitlines()
        assert 'Would stop: ' + deploy.MSG_ROOT in lines
        assert "Would stop: The checkout is on 'feat/x', not main." in lines
        assert ('Would stop: Tracked files are modified: app/y.py, config.py (commit or stash them, '
                'or pass --allow-modified PATH for a file the deploy may leave alone).') in lines
        assert ('Would stop: origin/main is not a fast-forward of HEAD: the checkout has local '
                'commits.') in lines
        assert lines.index('Steps with --apply:') > lines.index("Would stop: The checkout is on "
                                                                "'feat/x', not main.")

    def test_a_failing_fetch(self, checkout, backups):
        fake = Fake(rules={'git fetch origin': (128, '', 'fatal: unable to access')})
        code, out, _, _ = run(fake, checkout, backups)
        assert code == 1
        assert 'FAILED: git fetch origin failed (exit 128).' in out.splitlines()

    @pytest.mark.parametrize('url', ['rift.example.test', 'ftp://x', 'javascript:alert(1)'])
    def test_a_bad_url_is_a_usage_error(self, checkout, backups, url):
        fake = Fake()
        code, out, err, _ = run(fake, checkout, backups, '--url', url)
        assert code == 2
        assert err.splitlines() == ['Error: --url must start with http:// or https://']
        assert fake.calls == []

    def test_settings_from_the_environment(self, checkout, backups):
        fake = Fake(['app/x.py'])
        code, out, _, _ = run(fake, checkout, backups, environ={
            'HOME': str(checkout.parent), 'RB_SERVICE': 'svc.service', 'RB_URL': URL})
        assert code == 0
        assert 'Service:   svc.service' in out.splitlines()
        assert f'URL:       {URL}' in out.splitlines()

    def test_help_runs_without_the_app(self):
        done = subprocess.run([sys.executable, '-I', str(SCRIPT), '--help'],
                              capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
        assert '--apply' in done.stdout and '--allow-modified' in done.stdout

    def test_standard_library_only(self):
        tree = ast.parse(SCRIPT.read_text(encoding='utf-8'))
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.update(alias.name.split('.')[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                modules.add(node.module.split('.')[0])
        assert modules <= set(sys.stdlib_module_names) | {'__future__'}, modules


# --- S2: --apply ---------------------------------------------------------------------------------

class TestApply:
    def test_a_backend_deploy_in_order(self, checkout, backups):
        fake = Fake(['app/api/v1/meta.py'])
        code, out, err, sleeps = apply(fake, checkout, backups)
        assert code == 0, out + err
        order = [fake.index(f) for f in (
            'git fetch origin', 'jobs list --limit 50', 'config check', 'git pull --ff-only origin main',
            'systemctl restart rbapp.service', '/riftbound/api/v1/health', '/riftbound/app/',
            '/riftbound/api/v1/admin/overview', 'journalctl -u rbapp.service')]
        assert order == sorted(order)
        # the configuration is checked again with the new code, before the restart
        checks = [i for i, j in enumerate(fake.joined()) if 'config check' in j]
        assert len(checks) == 2
        assert checks[0] < fake.index('git pull') < checks[1] < fake.index('systemctl restart')
        for fragment in ('db_backup.py', 'pip install', 'db upgrade', 'npm '):
            assert not fake.ran(fragment), fragment
        assert ['sudo'] != fake.calls[fake.index('systemctl')][0][:1]
        assert fake.calls[fake.index('jobs list')][0] == [
            PY, '-m', 'flask', '--app', 'wsgi', 'jobs', 'list', '--limit', '50']
        assert fake.calls[fake.index('config check')][0] == [
            PY, '-m', 'flask', '--app', 'wsgi', 'config', 'check']
        assert fake.calls[fake.index('journalctl')][0] == [
            'journalctl', '-u', 'rbapp.service', '--since', '2026-11-30 10:15:02', '--no-pager',
            '-o', 'cat']
        assert sleeps == []
        lines = out.splitlines()
        assert 'Restart: rbapp.service (backend changed)' in lines
        assert '    OK   SECRET_KEY' in lines
        summary = lines[lines.index('Summary'):]
        assert summary == [
            'Summary',
            f'  Previous commit: {CURRENT}',
            f'  New commit:      {TARGET}',
            '  Backup:          none',
            '  Restart:         done',
            '  Smoke checks:    passed',
            'Rollback (printed only, never run by this script):',
            f'  git -C {checkout} reset --hard {CURRENT}',
            '  systemctl restart rbapp.service',
            "  The database is never downgraded automatically: `flask db downgrade` or restoring "
            "a backup only with the owner's go-ahead.",
        ]

    def test_a_frontend_only_deploy_does_not_restart(self, checkout, backups):
        fake = Fake(['frontend/src/a.ts'])
        code, out, _, _ = apply(fake, checkout, backups)
        assert code == 0, out
        assert not fake.ran('systemctl')
        assert not fake.ran('npm ci')
        build, check = fake.index('npm run build'), fake.index('npm run check:dist')
        assert fake.index('git pull') < build < check < fake.index('/health')
        assert fake.calls[build][1] == checkout / 'frontend'
        assert fake.joined().count(f'{PY} -m flask --app wsgi config check') == 1
        assert ('Restart: not needed (frontend-only deploy: the new build is served on the next '
                'request).') in out.splitlines()
        assert '  Restart:         not needed' in out.splitlines()
        assert ('  cd ' + str(checkout / 'frontend') + ' && npm ci && npm run build && '
                'npm run check:dist') in out.splitlines()

    def test_a_docs_only_deploy(self, checkout, backups):
        fake = Fake(['docs/knowledge/state.md'])
        code, out, _, _ = apply(fake, checkout, backups)
        assert code == 0
        assert 'Restart: not needed (docs-only deploy).' in out.splitlines()
        for fragment in ('systemctl', 'npm', 'pip', 'db upgrade', 'db_backup.py'):
            assert not fake.ran(fragment), fragment
        assert fake.ran('git pull') and fake.ran('/health')

    def test_a_migration_deploy_takes_a_backup_first(self, checkout, backups):
        fake = Fake(['migrations/versions/0034_new.py', 'app/models/x.py'],
                    heads_target=HEADS_0034)
        code, out, _, _ = apply(fake, checkout, backups)
        assert code == 0, out
        dump = backups / 'riftbound_pre_2222222_20261130_101502.dump'
        assert dump.read_bytes() == b'PGDMP-data'
        assert sorted(p.name for p in backups.iterdir()) == [dump.name]   # temp folder removed
        argv, cwd, _ = fake.calls[fake.index('db_backup.py')]
        assert argv[:2] == [PY, str(checkout / 'scripts' / 'db_backup.py')]
        assert argv[2] == '--dir' and Path(argv[3]).parent == backups
        assert argv[4:] == ['--keep-days', '0']
        order = [fake.index(f) for f in ('config check', 'db_backup.py', 'git pull', 'db upgrade',
                                         'db check', 'systemctl restart')]
        assert order == sorted(order)
        assert fake.calls[fake.index('db upgrade')][0] == [PY, '-m', 'flask', '--app', 'wsgi',
                                                           'db', 'upgrade']
        assert f'Backup: {dump} (10 bytes)' in out.splitlines()
        rollback = out.splitlines()[out.splitlines().index(deploy.ROLLBACK_TITLE):]
        assert rollback[1:3] == [
            "  Only with the owner's go-ahead, BEFORE the reset: "
            f'{PY} -m flask --app wsgi db downgrade 0033_product_kinds',
            f'  git -C {checkout} reset --hard {CURRENT}']
        assert f'  Backup:          {dump}' in out.splitlines()
        assert ("  The database is never downgraded automatically: `flask db downgrade` or restoring "
                f"{dump} only with the owner's go-ahead.") in out.splitlines()

    def test_requirements_and_lockfile(self, checkout, backups):
        fake = Fake(['requirements.txt', 'frontend/package-lock.json'])
        code, out, _, _ = apply(fake, checkout, backups, '--sudo')
        assert code == 0, out
        pip = fake.index('pip install')
        assert fake.calls[pip][0] == [PY, '-m', 'pip', 'install', '-r', 'requirements.txt']
        order = [fake.index(f) for f in ('git pull', 'pip install', 'npm ci', 'npm run build',
                                         'npm run check:dist', 'systemctl restart')]
        assert order == sorted(order)
        assert fake.calls[fake.index('systemctl')][0] == ['sudo', 'systemctl', 'restart',
                                                          'rbapp.service']
        assert fake.calls[fake.index('journalctl')][0][:2] == ['sudo', 'journalctl']
        assert not fake.ran('db_backup.py')
        assert f'  {PY} -m pip install -r requirements.txt' in out.splitlines()
        assert '  sudo systemctl restart rbapp.service' in out.splitlines()

    def test_nothing_to_deploy(self, checkout, backups):
        fake = Fake(up_to_date=True)
        code, out, _, _ = apply(fake, checkout, backups)
        assert code == 0
        assert out.splitlines()[-1] == 'Already at origin/main (1111111): nothing to deploy.'
        assert all(argv[0] == 'git' and argv[1] != 'pull' for argv, _, _ in fake.calls)

    def test_restart_flag_when_up_to_date(self, checkout, backups):
        fake = Fake(up_to_date=True)
        code, out, _, _ = apply(fake, checkout, backups, '--restart')
        assert code == 0, out
        assert not fake.ran('git pull')
        assert fake.ran('systemctl restart rbapp.service')
        assert 'Restart: rbapp.service (--restart)' in out.splitlines()
        assert f'  New commit:      {CURRENT}' in out.splitlines()

    def test_backup_flag(self, checkout, backups):
        fake = Fake(['docs/a.md'])
        code, _, _, _ = apply(fake, checkout, backups, '--backup')
        assert code == 0
        assert (backups / 'riftbound_pre_2222222_20261130_101502.dump').exists()

    def test_backup_dir_option(self, checkout, tmp_path, backups):
        other = tmp_path / 'elsewhere'
        code, _, _, _ = apply(Fake(['docs/a.md']), checkout, backups, '--backup',
                              '--backup-dir', str(other))
        assert code == 0
        assert [p.name for p in other.iterdir()] == ['riftbound_pre_2222222_20261130_101502.dump']
        assert not backups.exists()


class TestPreflight:
    def _fails(self, fake, checkout, backups, message, *args, euid=1000):
        code, out, _, _ = apply(fake, checkout, backups, *args, euid=euid)
        assert code == 1
        lines = out.splitlines()
        assert 'FAILED: ' + message in lines
        assert 'Nothing was changed on the checkout.' in lines
        assert 'Rollback (printed only, never run by this script):' not in lines
        assert not fake.ran('git pull')
        assert not fake.ran('systemctl')
        return lines

    def test_root(self, checkout, backups):
        self._fails(Fake(['app/x.py']), checkout, backups, deploy.MSG_ROOT, euid=0)

    def test_branch(self, checkout, backups):
        self._fails(Fake(['app/x.py'], branch='feat/x'), checkout, backups,
                    "The checkout is on 'feat/x', not main.")

    def test_dirty_tree(self, checkout, backups):
        fake = Fake(['app/x.py'], status=' M .atl/skill-registry.md\nR  a.py -> b.py\n')
        self._fails(fake, checkout, backups,
                    'Tracked files are modified: .atl/skill-registry.md, b.py (commit or stash them, '
                    'or pass --allow-modified PATH for a file the deploy may leave alone).',
                    '--allow-modified', 'a.py')

    def test_an_allowed_modified_file_passes(self, checkout, backups):
        fake = Fake(['app/x.py'], status=' M .atl/skill-registry.md\n')
        code, out, _, _ = apply(fake, checkout, backups, '--allow-modified',
                                '.atl/skill-registry.md')
        assert code == 0, out
        assert fake.ran('git pull')

    def test_an_allowed_file_the_pull_changes(self, checkout, backups):
        fake = Fake(['app/x.py', '.atl/skill-registry.md'], status=' M .atl/skill-registry.md\n')
        self._fails(fake, checkout, backups,
                    '--allow-modified .atl/skill-registry.md: the incoming commits change it, '
                    'the pull would fail.', '--allow-modified', '.atl/skill-registry.md')

    def test_not_a_fast_forward(self, checkout, backups):
        self._fails(Fake(['app/x.py'], ancestor=1), checkout, backups,
                    'origin/main is not a fast-forward of HEAD: the checkout has local commits.')

    @pytest.mark.parametrize('status', ['queued', 'running'])
    def test_an_active_job(self, checkout, backups, status):
        jobs = ('ID  KIND  STATUS  REQUESTED (UTC)  FINISHED (UTC)  MESSAGE\n'
                f'42  daily_prices  {status}  2026-11-30 05:30:00  -  -\n'
                '41  heartbeat  success  2026-11-29 05:30:00  2026-11-29 05:30:01  ok done\n')
        self._fails(Fake(['app/x.py'], jobs=jobs), checkout, backups,
                    f'A job is queued or running (job 42 daily_prices {status}): wait until it ends, '
                    'then deploy.')

    def test_finished_jobs_do_not_block(self, checkout, backups):
        jobs = ('ID  KIND  STATUS  REQUESTED (UTC)  FINISHED (UTC)  MESSAGE\n'
                '41  heartbeat  error  2026-11-29 05:30:00  2026-11-29 05:30:01  running out\n')
        code, out, _, _ = apply(Fake(['docs/a.md'], jobs=jobs), checkout, backups)
        assert code == 0, out

    def test_jobs_cannot_be_listed(self, checkout, backups):
        fake = Fake(['app/x.py'], rules={'jobs list': (1, '', 'Traceback ...')})
        self._fails(fake, checkout, backups, 'Could not list the jobs (flask jobs list exited 1).')

    def test_config_check_fail(self, checkout, backups):
        fake = Fake(['app/x.py'], rules={'config check': (
            1, 'FAIL SECRET_KEY is missing\nResult: 1 FAIL, 0 WARN (RB_ENV=production)\n', '')})
        lines = self._fails(fake, checkout, backups,
                            'flask config check found a FAIL (exit 1): fix the service environment, '
                            'then deploy again.')
        assert '    FAIL SECRET_KEY is missing' in lines
        assert not fake.ran('db_backup.py')

    def test_backup_failure_stops_before_the_pull(self, checkout, backups):
        fake = Fake(['migrations/versions/0034_new.py'],
                    rules={'db_backup.py': (2, '', 'DATABASE_URL is not set')})
        self._fails(fake, checkout, backups, 'Backup failed (scripts/db_backup.py exited 2).')

    def test_an_empty_backup_is_kept_and_stops(self, checkout, backups):
        def empty(argv, cwd, env):
            (Path(argv[argv.index('--dir') + 1]) / 'riftbound_nightly_x.dump').write_bytes(b'')
            return 0, '', ''
        fake = Fake(['migrations/versions/0034_new.py'], rules={'db_backup.py': empty})
        dump = backups / 'riftbound_pre_2222222_20261130_101502.dump'
        self._fails(fake, checkout, backups, f'Backup file missing or empty: {dump}.')
        assert dump.exists()

    def test_no_backup_file(self, checkout, backups):
        fake = Fake(['migrations/versions/0034_new.py'], rules={'db_backup.py': (0, '', '')})
        dump = backups / 'riftbound_pre_2222222_20261130_101502.dump'
        self._fails(fake, checkout, backups, f'Backup file missing or empty: {dump}.')


class TestFailuresAfterThePull:
    def _fails(self, fake, checkout, backups, message):
        code, out, _, _ = apply(fake, checkout, backups)
        assert code == 1
        lines = out.splitlines()
        assert 'FAILED: ' + message in lines
        assert 'Rollback (printed only, never run by this script):' in lines
        assert f'  git -C {checkout} reset --hard {CURRENT}' in lines
        assert 'Summary' not in lines
        return lines

    def test_pull(self, checkout, backups):
        fake = Fake(['app/x.py'], rules={'git pull': (1, '', 'fatal: Not possible')})
        self._fails(fake, checkout, backups, 'git pull --ff-only failed (exit 1).')
        assert not fake.ran('systemctl')

    def test_pip(self, checkout, backups):
        fake = Fake(['requirements.txt'], rules={'pip install': (1, 'ERROR: no matching', '')})
        lines = self._fails(fake, checkout, backups, 'pip install failed (exit 1).')
        assert not fake.ran('systemctl')
        assert '  | ERROR: no matching' in lines

    def test_db_upgrade(self, checkout, backups):
        fake = Fake(['migrations/versions/0034_new.py'], heads_target=HEADS_0034,
                    rules={'db upgrade': (1, '', 'sqlalchemy error')})
        lines = self._fails(fake, checkout, backups, 'flask db upgrade failed (exit 1).')
        assert not fake.ran('db check') and not fake.ran('systemctl')
        assert any(line.startswith('  The database is never downgraded automatically') and
                   'riftbound_pre_2222222_20261130_101502.dump' in line for line in lines)

    def test_db_check(self, checkout, backups):
        fake = Fake(['migrations/versions/0034_new.py'], rules={'db check': (1, '', 'drift')})
        self._fails(fake, checkout, backups,
                    'flask db check failed (exit 1): the models and the migrations disagree.')

    @pytest.mark.parametrize('command', ['npm ci', 'npm run build', 'npm run check:dist'])
    def test_frontend(self, checkout, backups, command):
        fake = Fake(['frontend/package-lock.json'], rules={command: (1, '', 'boom')})
        self._fails(fake, checkout, backups, f'{command} failed (exit 1).')

    def test_config_check_after_the_pull(self, checkout, backups):
        state = {'n': 0}

        def second_fails(argv, cwd, env):
            state['n'] += 1
            return (0, CONFIG_OK, '') if state['n'] == 1 else (1, 'FAIL RB_THREADS must be', '')
        fake = Fake(['config.py'], rules={'config check': second_fails})
        self._fails(fake, checkout, backups, 'flask config check found a FAIL (exit 1): fix the '
                                             'service environment, then deploy again.')
        assert not fake.ran('systemctl')

    def test_restart(self, checkout, backups):
        fake = Fake(['app/x.py'], rules={'systemctl restart': (1, '', 'Access denied')})
        self._fails(fake, checkout, backups, 'systemctl restart rbapp.service failed (exit 1).')
        assert not fake.ran('curl')


class TestSmoke:
    def test_health_is_polled_after_a_restart(self, checkout, backups):
        answers = iter(['503', '502', '200'])

        def health(argv, cwd, env):
            return 0, 'HTTP/1.1 x\r\n\r\n' + next(answers), ''
        fake = Fake(['app/x.py'], rules={'/riftbound/api/v1/health': health})
        code, out, _, sleeps = apply(fake, checkout, backups)
        assert code == 0, out
        assert sleeps == [3, 3]

    def test_health_never_comes_up(self, checkout, backups):
        fake = Fake(['app/x.py'], rules={'/riftbound/api/v1/health': (0, '503', '')})
        code, out, _, sleeps = apply(fake, checkout, backups)
        assert code == 1
        assert len(sleeps) == 19
        assert fake.joined().count(next(j for j in fake.joined() if '/health' in j)) == 20
        assert ('FAILED: Smoke check failed: GET /riftbound/api/v1/health answered 503, '
                'expected 200.') in out.splitlines()
        assert 'Rollback (printed only, never run by this script):' in out.splitlines()

    def test_no_polling_without_a_restart(self, checkout, backups):
        fake = Fake(['frontend/a.ts'], rules={'/riftbound/api/v1/health': (7, '000', 'refused')})
        code, out, _, sleeps = apply(fake, checkout, backups)
        assert code == 1 and sleeps == []
        assert ('FAILED: Smoke check failed: GET /riftbound/api/v1/health answered 000, '
                'expected 200.') in out.splitlines()

    @pytest.mark.parametrize('header', ['X-Request-ID', 'X-Content-Type-Options', 'Referrer-Policy'])
    def test_a_missing_header(self, checkout, backups, header):
        headers = re.sub(rf'{header}: [^\r]*\r\n', '', APP_HEADERS)
        fake = Fake(['app/x.py'], rules={'/riftbound/app/': (0, headers + '200', '')})
        code, out, _, _ = apply(fake, checkout, backups)
        assert code == 1
        assert (f'FAILED: Smoke check failed: header {header} missing on /riftbound/app/.'
                in out.splitlines())

    def test_headers_are_case_insensitive(self, checkout, backups):
        fake = Fake(['app/x.py'], rules={'/riftbound/app/': (0, APP_HEADERS.lower() + '200', '')})
        assert apply(fake, checkout, backups)[0] == 0

    def test_the_admin_api_must_refuse_anonymous(self, checkout, backups):
        fake = Fake(['app/x.py'], rules={'/admin/overview': (0, '200', '')})
        code, out, _, _ = apply(fake, checkout, backups)
        assert code == 1
        assert ('FAILED: Smoke check failed: GET /riftbound/api/v1/admin/overview answered 200, '
                'expected 401.') in out.splitlines()

    def test_the_app_shell(self, checkout, backups):
        fake = Fake(['app/x.py'], rules={'/riftbound/app/': (0, APP_HEADERS + '503', '')})
        code, out, _, _ = apply(fake, checkout, backups)
        assert code == 1
        assert ('FAILED: Smoke check failed: GET /riftbound/app/ answered 503, expected 200.'
                in out.splitlines())

    def test_a_traceback_in_the_journal(self, checkout, backups):
        fake = Fake(['app/x.py'], rules={'journalctl': (
            0, 'ERROR request_id=- app: boom\\nTraceback (most recent call last):\\n', '')})
        code, out, _, _ = apply(fake, checkout, backups)
        assert code == 1
        assert ('FAILED: Smoke check failed: Traceback in the journal of rbapp.service since '
                '2026-11-30 10:15:02.') in out.splitlines()

    @pytest.mark.parametrize('answer', [
        (1, '', 'Failed to open'),
        (0, 'No journal files were opened due to insufficient permissions.\n', ''),
        (0, '', 'Hint: You are currently not seeing messages from other users and the system.'),
    ])
    def test_the_journal_cannot_be_read(self, checkout, backups, answer):
        fake = Fake(['app/x.py'], rules={'journalctl': answer})
        code, out, _, _ = apply(fake, checkout, backups)
        assert code == 1
        assert (f'FAILED: Smoke check failed: could not read the journal of rbapp.service '
                f'(journalctl exited {answer[0]}; try --sudo).') in out.splitlines()

    def test_the_curl_command(self, checkout, backups):
        fake = Fake(['app/x.py'])
        apply(fake, checkout, backups)
        argv = fake.calls[fake.index('/riftbound/api/v1/health')][0]
        assert argv == ['curl', '-sS', '-o', '/dev/null', '-D', '-', '--max-time', '15',
                        '-w', '%{http_code}', URL + '/riftbound/api/v1/health']

    def test_url_is_required_with_apply(self, checkout, backups):
        fake = Fake(['app/x.py'])
        code, out, err, _ = run(fake, checkout, backups, '--apply')
        assert code == 2
        assert err.splitlines() == [
            'Error: --url or RB_URL is required for the smoke checks (or pass --no-smoke).']
        assert fake.calls == []

    def test_no_smoke(self, checkout, backups):
        fake = Fake(['app/x.py'])
        code, out, _, _ = run(fake, checkout, backups, '--apply', '--no-smoke')
        assert code == 0, out
        assert not fake.ran('curl') and not fake.ran('journalctl')
        lines = out.splitlines()
        assert lines[0] == deploy.WARN_NO_SMOKE
        assert '  Smoke checks:    SKIPPED (--no-smoke)' in lines


# --- S3: safety ----------------------------------------------------------------------------------

FORBIDDEN_GIT = {'commit', 'push', 'reset', 'stash', 'clean', 'checkout', 'restore', 'rebase',
                 'merge', 'tag'}


class TestSafety:
    def test_no_git_write_and_no_dotenv(self, checkout, backups):
        fake = Fake(['migrations/versions/0034_new.py', 'requirements.txt',
                     'frontend/package-lock.json', 'app/x.py'])
        code, _, _, _ = apply(fake, checkout, backups, '--backup', '--restart')
        assert code == 0
        for argv, _, _ in fake.calls:
            if argv[0] == 'git':
                assert argv[1] not in FORBIDDEN_GIT, argv
            assert not any(a == '.env' or a.endswith('/.env') for a in argv), argv

    def test_skip_config_check(self, checkout, backups):
        fake = Fake(['app/x.py'])
        code, out, _, _ = apply(fake, checkout, backups, '--skip-config-check')
        assert code == 0, out
        assert not fake.ran('config check')
        assert out.splitlines()[0] == deploy.WARN_SKIP_CONFIG
        assert deploy.WARN_SKIP_CONFIG == (
            'WARNING: --skip-config-check: flask config check is NOT run; a FAIL in the '
            'environment would stop the app at the restart.')
        assert deploy.WARN_NO_SMOKE == (
            'WARNING: --no-smoke: the smoke checks are NOT run; check the service by hand '
            '(ops-runbook "Deploy after a merge", step 7).')

    def test_env_file_reaches_only_the_python_commands(self, checkout, backups, tmp_path):
        secret = 'postgresql+psycopg://rb:VERY-SECRET-PW@db.internal:5432/riftbound'
        env_file = tmp_path / 'svc.env'
        env_file.write_text(f'# comment\n\nRB_ENV=production\nDATABASE_URL="{secret}"\n'
                            "SECRET_KEY='another-secret-value-0123456789abcdef'\n",
                            encoding='utf-8')
        fake = Fake(['migrations/versions/0034_new.py', 'frontend/package-lock.json',
                     'app/x.py'])
        code, out, err, _ = apply(fake, checkout, backups, '--env-file', str(env_file),
                                  environ={'HOME': str(checkout.parent), 'PATH': '/bin'})
        assert code == 0, out
        for argv, _, env in fake.calls:
            if argv[0] == PY:
                assert env['DATABASE_URL'] == secret
                assert env['SECRET_KEY'] == 'another-secret-value-0123456789abcdef'
                assert env['RB_ENV'] == 'production'
                assert env['FLASK_SKIP_DOTENV'] == '1'
                assert env['PATH'] == '/bin'
            else:
                assert env is None or 'DATABASE_URL' not in env, argv
        assert 'VERY-SECRET' not in out + err
        assert 'another-secret' not in out + err

    def test_child_output_is_redacted(self, checkout, backups, tmp_path):
        env_file = tmp_path / 'svc.env'
        env_file.write_text('SECRET_KEY=another-secret-value-0123456789abcdef\n', encoding='utf-8')
        leak = ('could not connect to postgresql+psycopg://rb:PW-LEAK-123@h/db with '
                'another-secret-value-0123456789abcdef')
        fake = Fake(['migrations/versions/0034_new.py'], rules={'db upgrade': (1, '', leak)})
        code, out, err, _ = apply(fake, checkout, backups, '--env-file', str(env_file))
        assert code == 1
        assert 'PW-LEAK-123' not in out + err
        assert 'another-secret-value' not in out + err
        assert ('  | could not connect to postgresql+psycopg://rb:***@h/db with [redacted]'
                in out.splitlines())

    def test_a_missing_env_file(self, checkout, backups, tmp_path):
        fake = Fake()
        code, _, err, _ = apply(fake, checkout, backups, '--env-file', str(tmp_path / 'nope.env'))
        assert code == 2
        assert err.splitlines() == ['Error: cannot read --env-file.']
        assert fake.calls == []

    def test_the_real_runner(self):
        runner = deploy.SubprocessRunner()
        done = runner([sys.executable, '-c', 'import sys; print("out"); print("err", file=sys.stderr)'])
        assert done == deploy.Result(0, 'out\n', 'err\n')
        missing = runner(['/nonexistent/definitely-not-a-command'])
        assert missing.returncode == 127


# --- S5/S6: templates and docs -------------------------------------------------------------------

class TestGoLiveTemplate:
    def test_the_drop_in_template(self):
        text = (ROOT / 'docs' / 'systemd' / 'rbapp.service.d' /
                'production.conf.example').read_text(encoding='utf-8')
        lines = [line for line in text.splitlines() if line and not line.startswith('#')]
        assert lines == [
            '[Service]',
            'WorkingDirectory=<deployed checkout>',
            'EnvironmentFile=<service environment file>',
            'ExecStart=',
            'ExecStart=<deployed checkout>/venv/bin/gunicorn -c gunicorn.conf.py',
        ]
        # no host address (the wildcard bind 0.0.0.0 is not one)
        addresses = set(re.findall(r'\b\d{1,3}(?:\.\d{1,3}){3}\b', text)) - {'0.0.0.0'}
        assert not addresses

    def test_runbook_sections(self):
        text = (ROOT / 'docs' / 'knowledge' / 'ops-runbook.md').read_text(encoding='utf-8')
        assert '## Deploy script (F12-c)' in text
        assert '## Go-live switch to RB_ENV=production' in text
        assert '--allow-modified .atl/skill-registry.md' in text

    def test_env_additions(self):
        text = (ROOT / 'docs' / 'knowledge' / 'env-additions-f12c.txt').read_text(encoding='utf-8')
        assert text.startswith('\n')
        names = [line.split('=')[0] for line in text.splitlines()
                 if line and not line.startswith('#')]
        assert names == ['RB_THREADS', 'RB_TIMEOUT']
        assert all(len(line) <= 60 for line in text.splitlines())
