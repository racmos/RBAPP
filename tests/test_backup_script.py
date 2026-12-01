"""F12-d: `scripts/backup.py`, the backups of the database and the image folders.

Every external command (db_backup.py, age, rsync, rclone) goes through a fake runner and the
heartbeat through a fake fetch: no test runs pg_dump, age, rsync or rclone for real, touches the
real database or backups folder, or reaches the network. Folders are pytest temporary folders.
"""
import hashlib
import importlib.util
import io
import os
import re
import stat
import sys
import tarfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import config

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'scripts' / 'backup.py'
PY = '/venv/bin/python'
NOW = datetime(2026, 12, 1, 2, 30, 0, tzinfo=timezone.utc)
TS = '20261201T023000Z'
DUMP_BYTES = b'PGDMP fake dump'
DUMP_SHA = hashlib.sha256(DUMP_BYTES).hexdigest()
SECRET_URL = 'postgresql+psycopg://rb:hunter2-very-secret@db.example.test:5432/riftbound'
RECIPIENT = 'age1qyqszqgpqyqszqgpqyqszqgpqyqszqgpqyqszqgpqyqszqgpqyqs3290gq'
REMOTE = 'backup-user@offsite.example.test:/srv/rbapp/'
HEARTBEAT = 'https://hc.example.test/ping/abcdef-secret-token'


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


backup = _load(SCRIPT, 'backup_script_under_test')


def _option(argv, flag):
    return argv[argv.index(flag) + 1]


class Fake:
    """A runner that answers like a healthy host. `rules` (substring of the joined argv ->
    (rc, stdout, stderr) or a callable taking argv) win over the defaults."""

    def __init__(self, rules=None, dump=DUMP_BYTES):
        self.calls = []
        self.rules = list((rules or {}).items())
        self.dump = dump

    def joined(self):
        return [' '.join(argv) for argv, _cwd, _env in self.calls]

    def __call__(self, argv, *, cwd=None, env=None):
        argv = [str(a) for a in argv]
        self.calls.append((argv, cwd, env))
        joined = ' '.join(argv)
        for key, answer in self.rules:
            if key in joined:
                answer = answer(argv) if callable(answer) else answer
                return backup.Result(*answer)
        if 'db_backup.py' in joined:
            Path(_option(argv, '--dir'), 'riftbound_nightly_20261201_0330.dump').write_bytes(
                self.dump)
            return backup.Result(0, 'backup riftbound_nightly_20261201_0330.dump 15 bytes\n', '')
        if argv[:2] == ['age', '--version']:
            return backup.Result(0, 'v1.2.1\n', '')
        if argv[0] == 'age' and '-r' in argv:
            source = Path(argv[-1]).read_bytes()
            Path(_option(argv, '-o')).write_bytes(b'age-encryption.org/v1\n' + source[:4])
            return backup.Result(0, '', '')
        return backup.Result(0, '', '')


class Fetch:
    def __init__(self, error=None):
        self.calls = []
        self.error = error

    def __call__(self, url, timeout):
        self.calls.append((url, timeout))
        if self.error:
            raise self.error
        return 200


def run(argv, tmp_path, *, environ=None, runner=None, fetch=None, now=NOW):
    out, err = io.StringIO(), io.StringIO()
    env = {'DATABASE_URL': SECRET_URL}
    env.update(environ or {})
    code = backup.main(argv, runner=runner or Fake(), root=ROOT, environ=env, out=out, err=err,
                       now=lambda: now, python=PY, fetch=fetch or Fetch(),
                       default_dir=tmp_path / 'default-backups')
    return code, out.getvalue(), err.getvalue()


@pytest.fixture
def bdir(tmp_path):
    return tmp_path / 'backups'


@pytest.fixture
def images(tmp_path):
    """The three folders with one file each, as the environment of the app names them."""
    folders = {}
    for var, name in (('AVATAR_DIR', 'avatars'), ('CARD_IMAGES_DIR', 'cards'),
                      ('PRODUCT_IMAGES_DIR', 'products')):
        folder = tmp_path / 'data' / name
        (folder / 'sub').mkdir(parents=True)
        (folder / 'sub' / f'{name}.webp').write_bytes(name.encode())
        folders[var] = str(folder)
    return folders


def _names(folder):
    return sorted(p.name for p in Path(folder).iterdir())


def _manifest(folder):
    return (Path(folder) / 'backup.log').read_text(encoding='utf-8').splitlines()


# --- S1.1/S1.3: the database dump -----------------------------------------------------------------

class TestRunDatabase:
    def test_the_dump_is_taken_by_db_backup_and_renamed(self, tmp_path, bdir):
        fake = Fake()
        code, out, err = run(['run', '--dir', str(bdir)], tmp_path, runner=fake)
        assert code == 0, out + err
        assert _names(bdir) == ['backup.log', f'riftbound_daily_{TS}.dump']
        dump = bdir / f'riftbound_daily_{TS}.dump'
        assert dump.read_bytes() == DUMP_BYTES
        assert stat.S_IMODE(dump.stat().st_mode) == 0o600
        assert stat.S_IMODE(bdir.stat().st_mode) == 0o700
        (argv, cwd, env), = fake.calls
        assert argv[:2] == [PY, str(ROOT / 'scripts' / 'db_backup.py')]
        assert argv[2] == '--dir' and argv[4:] == ['--keep-days', '0']
        work = Path(argv[3])
        assert work.parent == bdir and work.name.startswith('.backup-')
        assert not work.exists()                 # the temporary folder is removed
        assert cwd == ROOT
        assert env['DATABASE_URL'] == SECRET_URL  # db_backup.py reads it, this script never prints it

    def test_the_output(self, tmp_path, bdir):
        code, out, _ = run(['run', '--dir', str(bdir)], tmp_path)
        assert code == 0
        assert out.splitlines() == [
            f'Backup {TS} into {bdir}',
            'WARN: backups are NOT encrypted (BACKUP_ENCRYPTION_RECIPIENT is not set).',
            '==> Database dump (scripts/db_backup.py)',
            f'Artefact: riftbound_daily_{TS}.dump ({len(DUMP_BYTES)} bytes, sha256 {DUMP_SHA})',
            'Manifest: backup.log',
            'Done.',
        ]

    def test_relative_paths_are_made_absolute(self, tmp_path, monkeypatch):
        """The children run in the checkout: a relative --dir must not land there."""
        monkeypatch.chdir(tmp_path)
        fake = Fake()
        assert run(['run', '--dir', 'rel-backups'], tmp_path, runner=fake)[0] == 0
        assert (tmp_path / 'rel-backups' / f'riftbound_daily_{TS}.dump').is_file()
        assert Path(_option(fake.calls[0][0], '--dir')).is_absolute()

    def test_run_is_the_default_subcommand(self, tmp_path, bdir):
        assert run(['--dir', str(bdir)], tmp_path)[0] == 0
        assert (bdir / f'riftbound_daily_{TS}.dump').is_file()

    def test_the_folder_comes_from_rb_backup_dir_then_the_default(self, tmp_path):
        env_dir = tmp_path / 'from-env'
        assert run([], tmp_path, environ={'RB_BACKUP_DIR': str(env_dir)})[0] == 0
        assert (env_dir / f'riftbound_daily_{TS}.dump').is_file()
        assert run([], tmp_path)[0] == 0
        assert (tmp_path / 'default-backups' / f'riftbound_daily_{TS}.dump').is_file()

    def test_a_failing_dump_stops_the_run(self, tmp_path, bdir, images):
        fake = Fake({'db_backup.py': (1, '', f'pg_dump: error: connection to {SECRET_URL} failed')})
        code, out, err = run(['run', '--dir', str(bdir), '--files'], tmp_path, runner=fake,
                             environ=images)
        assert code == 1
        text = out + err
        assert 'FAILED: Database dump failed (scripts/db_backup.py exited 1).' in text
        assert 'hunter2-very-secret' not in text
        assert 'rb:***@' in text
        assert [p.name for p in bdir.iterdir()] == []      # no artefact, no manifest
        assert len(fake.calls) == 1                         # nothing after the failed dump

    def test_a_missing_or_empty_dump_fails(self, tmp_path, bdir):
        code, out, _ = run(['run', '--dir', str(bdir)], tmp_path, runner=Fake(dump=b''))
        assert code == 1
        assert 'FAILED: Database dump missing or empty.' in out
        assert not (bdir / f'riftbound_daily_{TS}.dump').exists()

    def test_the_database_url_is_never_printed(self, tmp_path, bdir):
        code, out, err = run(['run', '--dir', str(bdir)], tmp_path)
        assert SECRET_URL not in out + err and 'hunter2' not in out + err

    def test_db_backup_keeps_its_interface(self):
        """The live nightly timer calls db_backup.py; this unit calls it too, with --dir and
        --keep-days, and it keeps its own file prefix (never pruned by backup.py)."""
        text = (ROOT / 'scripts' / 'db_backup.py').read_text(encoding='utf-8')
        assert "PREFIX = 'riftbound_nightly_'" in text
        assert "parser.add_argument('--dir'" in text
        assert "parser.add_argument('--keep-days', type=int, default=14)" in text


# --- S1.4: the files archive ----------------------------------------------------------------------

class TestRunFiles:
    def test_no_files_archive_without_files_or_weekly(self, tmp_path, bdir, images):
        run(['run', '--dir', str(bdir)], tmp_path, environ=images)
        assert not list(bdir.glob('riftbound_files_*'))

    @pytest.mark.parametrize('flag', ['--files', '--weekly'])
    def test_the_three_folders_under_fixed_names(self, tmp_path, bdir, images, flag):
        code, out, _ = run(['run', '--dir', str(bdir), flag], tmp_path, environ=images)
        assert code == 0, out
        archive = bdir / f'riftbound_files_{TS}.tar.gz'
        assert stat.S_IMODE(archive.stat().st_mode) == 0o600
        with tarfile.open(archive, 'r:gz') as tar:
            files = sorted(m.name for m in tar.getmembers() if m.isfile())
        assert files == ['avatars/sub/avatars.webp', 'card-images/sub/cards.webp',
                         'product-images/sub/products.webp']
        assert '==> Files archive (avatars, card-images, product-images)' in out
        assert not list(bdir.glob('.*'))                   # no temporary file left
        line, = _manifest(bdir)
        assert f'riftbound_files_{TS}.tar.gz bytes={archive.stat().st_size} sha256=' in line

    def test_a_missing_or_relative_folder_is_skipped_with_a_warning(self, tmp_path, bdir, images):
        images['PRODUCT_IMAGES_DIR'] = str(tmp_path / 'nowhere')
        images['AVATAR_DIR'] = 'relative/avatars'
        code, out, _ = run(['run', '--dir', str(bdir), '--files'], tmp_path, environ=images)
        assert code == 0
        assert 'WARN: AVATAR_DIR is not an absolute path: skipped.' in out
        assert (f"WARN: PRODUCT_IMAGES_DIR folder not found ({tmp_path / 'nowhere'}): skipped."
                in out)
        with tarfile.open(bdir / f'riftbound_files_{TS}.tar.gz', 'r:gz') as tar:
            assert [m.name for m in tar.getmembers() if m.isfile()] == [
                'card-images/sub/cards.webp']

    def test_no_folder_at_all_gives_no_archive(self, tmp_path, bdir):
        environ = {var: str(tmp_path / 'missing' / var) for var in
                   ('AVATAR_DIR', 'CARD_IMAGES_DIR', 'PRODUCT_IMAGES_DIR')}
        code, out, _ = run(['run', '--dir', str(bdir), '--files'], tmp_path, environ=environ)
        assert code == 0
        assert 'WARN: no image folder found: no files archive.' in out
        assert not list(bdir.glob('riftbound_files_*'))

    def test_the_defaults_are_the_apps(self):
        assert [(f.var, f.default) for f in backup.FOLDERS] == [
            ('AVATAR_DIR', config.DEFAULT_AVATAR_DIR),
            ('CARD_IMAGES_DIR', config.DEFAULT_CARD_IMAGES_DIR),
            ('PRODUCT_IMAGES_DIR', config.DEFAULT_PRODUCT_IMAGES_DIR)]
        assert [f.top for f in backup.FOLDERS] == ['avatars', 'card-images', 'product-images']

    def test_a_files_error_keeps_the_database_dump(self, tmp_path, bdir, images, monkeypatch):
        def broken(*args, **kwargs):
            raise PermissionError(13, 'Permission denied')

        monkeypatch.setattr(backup.tarfile, 'open', broken)
        code, out, _ = run(['run', '--dir', str(bdir), '--files'], tmp_path, environ=images)
        assert code == 1
        assert 'FAILED: Files archive failed (PermissionError): the database dump is kept.' in out
        assert f'The local backup is kept in {bdir}: riftbound_daily_{TS}.dump.' in out
        assert _names(bdir) == ['backup.log', f'riftbound_daily_{TS}.dump']


# --- S1.5: encryption ------------------------------------------------------------------------------

class TestEncryption:
    def test_every_artefact_is_encrypted_and_the_plain_file_removed(self, tmp_path, bdir, images):
        fake = Fake()
        environ = dict(images, BACKUP_ENCRYPTION_RECIPIENT=RECIPIENT)
        code, out, _ = run(['run', '--dir', str(bdir), '--files'], tmp_path, runner=fake,
                           environ=environ)
        assert code == 0, out
        assert _names(bdir) == ['backup.log', f'riftbound_daily_{TS}.dump.age',
                                f'riftbound_files_{TS}.tar.gz.age']
        for name in _names(bdir)[1:]:
            assert stat.S_IMODE((bdir / name).stat().st_mode) == 0o600
        commands = fake.joined()
        assert commands[0] == 'age --version'
        assert f'age -r {RECIPIENT} -o {bdir}/riftbound_daily_{TS}.dump.age {bdir}/riftbound_daily_{TS}.dump' in commands
        assert f'age -r {RECIPIENT} -o {bdir}/riftbound_files_{TS}.tar.gz.age {bdir}/riftbound_files_{TS}.tar.gz' in commands
        assert 'NOT encrypted' not in out
        assert '==> Encryption (age)' in out
        assert _manifest(bdir)[0].split()[2:4] == ['encrypted=yes', 'offsite=no']

    def test_the_age_executable_comes_from_age(self, tmp_path, bdir):
        fake = Fake({'/opt/age --version': (0, 'v1', ''),
                     '/opt/age -r': lambda argv: (Path(_option(argv, '-o')).write_bytes(b'x'),
                                                  (0, '', ''))[1]})
        environ = {'BACKUP_ENCRYPTION_RECIPIENT': RECIPIENT, 'AGE': '/opt/age'}
        assert run(['run', '--dir', str(bdir)], tmp_path, runner=fake, environ=environ)[0] == 0
        assert fake.joined()[0] == '/opt/age --version'

    def test_age_missing_stops_before_anything_is_written(self, tmp_path, bdir):
        fake = Fake({'age --version': (127, '', 'age: command not found')})
        environ = {'BACKUP_ENCRYPTION_RECIPIENT': RECIPIENT}
        code, out, _ = run(['run', '--dir', str(bdir), '--files'], tmp_path, runner=fake,
                           environ=environ)
        assert code == 1
        assert ('FAILED: BACKUP_ENCRYPTION_RECIPIENT is set but age is not available '
                '(age --version exited 127): nothing was backed up.') in out
        assert fake.joined() == ['age --version']
        assert not bdir.exists() or not list(bdir.iterdir())

    def test_a_failed_encryption_keeps_the_plain_file(self, tmp_path, bdir):
        def half_written(argv):
            Path(_option(argv, '-o')).write_bytes(b'partial')
            return (1, '', 'age: error: write failed')

        fake = Fake({'age -r': half_written})
        environ = {'BACKUP_ENCRYPTION_RECIPIENT': RECIPIENT, 'BACKUP_REMOTE': REMOTE}
        code, out, _ = run(['run', '--dir', str(bdir)], tmp_path, runner=fake, environ=environ)
        assert code == 1
        assert (f'FAILED: Encryption of riftbound_daily_{TS}.dump failed (age exited 1): the '
                'plain file is kept.') in out
        assert 'FAILED: Off-site copy skipped: an artefact is not encrypted.' in out
        assert _names(bdir) == ['backup.log', f'riftbound_daily_{TS}.dump']
        assert not any(c.startswith('rsync') for c in fake.joined())
        assert _manifest(bdir)[0].split()[2:4] == ['encrypted=no', 'offsite=no']

    def test_an_empty_encrypted_file_keeps_the_plain_file(self, tmp_path, bdir):
        fake = Fake({'age -r': lambda argv: (Path(_option(argv, '-o')).write_bytes(b''),
                                             (0, '', ''))[1]})
        environ = {'BACKUP_ENCRYPTION_RECIPIENT': RECIPIENT}
        code, out, _ = run(['run', '--dir', str(bdir)], tmp_path, runner=fake, environ=environ)
        assert code == 1
        assert f'FAILED: Encryption of riftbound_daily_{TS}.dump failed (age exited 0)' in out
        assert _names(bdir) == ['backup.log', f'riftbound_daily_{TS}.dump']


# --- S1.6: off-site copy ---------------------------------------------------------------------------

class TestOffsite:
    def env(self, **extra):
        return dict({'BACKUP_ENCRYPTION_RECIPIENT': RECIPIENT, 'BACKUP_REMOTE': REMOTE}, **extra)

    def test_rsync_copies_only_the_new_encrypted_files(self, tmp_path, bdir, images):
        bdir.mkdir()
        (bdir / 'riftbound_daily_20261130T023000Z.dump.age').write_bytes(b'old')
        fake = Fake()
        code, out, err = run(['run', '--dir', str(bdir), '--files'], tmp_path, runner=fake,
                             environ=dict(images, **self.env()))
        assert code == 0, out
        rsync = [argv for argv, _c, _e in fake.calls if argv[0] == 'rsync']
        assert rsync == [['rsync', '-a', '--partial', str(bdir / f'riftbound_daily_{TS}.dump.age'),
                          str(bdir / f'riftbound_files_{TS}.tar.gz.age'), REMOTE]]
        assert '==> Off-site copy (rsync)' in out
        assert 'Off-site: copied 2 file(s) with rsync.' in out
        assert REMOTE not in out + err and 'offsite.example' not in out + err
        assert _manifest(bdir)[0].split()[2:4] == ['encrypted=yes', 'offsite=yes']

    def test_rclone_copies_each_file(self, tmp_path, bdir):
        fake = Fake()
        environ = self.env(BACKUP_REMOTE='vault:rbapp', BACKUP_REMOTE_TOOL='rclone')
        code, out, _ = run(['run', '--dir', str(bdir)], tmp_path, runner=fake, environ=environ)
        assert code == 0, out
        rclone = [argv for argv, _c, _e in fake.calls if argv[0] == 'rclone']
        assert rclone == [['rclone', 'copyto', str(bdir / f'riftbound_daily_{TS}.dump.age'),
                           f'vault:rbapp/riftbound_daily_{TS}.dump.age']]
        assert 'Off-site: copied 1 file(s) with rclone.' in out

    def test_never_delete_on_the_remote(self, tmp_path, bdir):
        for tool in ('rsync', 'rclone'):
            fake = Fake()
            run(['run', '--dir', str(bdir)], tmp_path, runner=fake,
                environ=self.env(BACKUP_REMOTE_TOOL=tool))
            assert not any('--delete' in c or ' sync ' in c for c in fake.joined())

    def test_another_tool_is_a_usage_error(self, tmp_path, bdir):
        fake = Fake()
        code, out, err = run(['run', '--dir', str(bdir)], tmp_path, runner=fake,
                             environ=self.env(BACKUP_REMOTE_TOOL='scp'))
        assert code == 2
        assert err.splitlines() == ['Error: BACKUP_REMOTE_TOOL must be rsync or rclone.']
        assert fake.calls == []

    def test_plain_backups_are_never_copied(self, tmp_path, bdir):
        fake = Fake()
        code, out, _ = run(['run', '--dir', str(bdir)], tmp_path, runner=fake,
                           environ={'BACKUP_REMOTE': REMOTE})
        assert code == 1
        assert ('FAILED: BACKUP_REMOTE is set but BACKUP_ENCRYPTION_RECIPIENT is not: plain '
                'backups are never copied off the host.') in out
        assert f'The local backup is kept in {bdir}: riftbound_daily_{TS}.dump.' in out
        assert not any(c.startswith(('rsync', 'rclone')) for c in fake.joined())
        assert (bdir / f'riftbound_daily_{TS}.dump').is_file()

    def test_a_copy_failure_exits_1_after_the_local_backup(self, tmp_path, bdir):
        fake = Fake({'rsync': (23, '', f'rsync: connection to {REMOTE} failed')})
        fetch = Fetch()
        code, out, err = run(['run', '--dir', str(bdir)], tmp_path, runner=fake,
                             environ=self.env(BACKUP_HEARTBEAT_URL=HEARTBEAT), fetch=fetch)
        assert code == 1
        assert 'FAILED: Off-site copy failed (rsync exited 23).' in out
        assert f'The local backup is kept in {bdir}: riftbound_daily_{TS}.dump.age.' in out
        assert REMOTE not in out + err
        assert (bdir / f'riftbound_daily_{TS}.dump.age').is_file()
        assert _manifest(bdir)[0].split()[2:4] == ['encrypted=yes', 'offsite=no']
        assert fetch.calls == []                            # no heartbeat after a failure


# --- S1.7: heartbeat --------------------------------------------------------------------------------

class TestHeartbeat:
    def test_one_get_after_success(self, tmp_path, bdir):
        fetch = Fetch()
        code, out, err = run(['run', '--dir', str(bdir)], tmp_path, fetch=fetch,
                             environ={'BACKUP_HEARTBEAT_URL': HEARTBEAT})
        assert code == 0
        assert fetch.calls == [(HEARTBEAT, 10)]
        assert out.splitlines()[-2:] == ['Heartbeat: sent.', 'Done.']
        assert 'secret-token' not in out + err and 'hc.example' not in out + err

    def test_the_option_wins_over_the_variable(self, tmp_path, bdir):
        fetch = Fetch()
        run(['run', '--dir', str(bdir), '--heartbeat-url', 'http://other.example.test/x'],
            tmp_path, fetch=fetch, environ={'BACKUP_HEARTBEAT_URL': HEARTBEAT})
        assert fetch.calls == [('http://other.example.test/x', 10)]

    def test_no_ping_without_a_url_or_after_a_failure(self, tmp_path, bdir):
        fetch = Fetch()
        run(['run', '--dir', str(bdir)], tmp_path, fetch=fetch)
        run(['run', '--dir', str(bdir)], tmp_path, fetch=fetch,
            runner=Fake({'db_backup.py': (1, '', '')}),
            environ={'BACKUP_HEARTBEAT_URL': HEARTBEAT})
        assert fetch.calls == []

    def test_a_failed_ping_only_warns(self, tmp_path, bdir):
        fetch = Fetch(error=TimeoutError('timed out'))
        code, out, err = run(['run', '--dir', str(bdir)], tmp_path, fetch=fetch,
                             environ={'BACKUP_HEARTBEAT_URL': HEARTBEAT})
        assert code == 0
        assert 'WARN: heartbeat ping failed (TimeoutError).' in out
        assert 'secret-token' not in out + err

    def test_only_http_urls(self, tmp_path, bdir):
        fake = Fake()
        code, _, err = run(['run', '--dir', str(bdir), '--heartbeat-url', 'file:///etc/passwd'],
                           tmp_path, runner=fake)
        assert code == 2
        assert err.splitlines() == ['Error: --heartbeat-url must start with http:// or https://.']
        assert fake.calls == []

    def test_the_real_fetch_refuses_other_schemes(self):
        with pytest.raises(ValueError):
            backup.http_get('file:///etc/passwd', 10)


# --- S1.8: manifest ---------------------------------------------------------------------------------

class TestManifest:
    def test_one_line_per_run_appended(self, tmp_path, bdir, images):
        run(['run', '--dir', str(bdir)], tmp_path)
        later = NOW + timedelta(days=1)
        run(['run', '--dir', str(bdir), '--files'], tmp_path, environ=images, now=later)
        first, second = _manifest(bdir)
        assert first == (f'2026-12-01T02:30:00Z run encrypted=no offsite=no '
                         f'riftbound_daily_{TS}.dump bytes={len(DUMP_BYTES)} sha256={DUMP_SHA}')
        archive = bdir / 'riftbound_files_20261202T023000Z.tar.gz'
        archive_sha = hashlib.sha256(archive.read_bytes()).hexdigest()
        assert second == ('2026-12-02T02:30:00Z run encrypted=no offsite=no '
                          f'riftbound_daily_20261202T023000Z.dump bytes={len(DUMP_BYTES)} '
                          f'sha256={DUMP_SHA}; riftbound_files_20261202T023000Z.tar.gz '
                          f'bytes={archive.stat().st_size} sha256={archive_sha}')
        assert stat.S_IMODE((bdir / 'backup.log').stat().st_mode) == 0o600


# --- S3: the encrypted copy of the environment file -----------------------------------------------------

class TestEnvFile:
    @pytest.fixture
    def env_file(self, tmp_path):
        path = tmp_path / 'secrets' / 'riftbound.env'
        path.parent.mkdir()
        path.write_text('TOTP_ENCRYPTION_KEY=very-secret-fernet-key-value\n', encoding='utf-8')
        return path

    def test_an_encrypted_copy_without_a_plain_one(self, tmp_path, bdir, env_file):
        fake = Fake()
        environ = {'BACKUP_ENCRYPTION_RECIPIENT': RECIPIENT, 'BACKUP_REMOTE': REMOTE}
        code, out, err = run(['run', '--dir', str(bdir), '--env-file', str(env_file)], tmp_path,
                             runner=fake, environ=environ)
        assert code == 0, out
        assert _names(bdir) == ['backup.log', f'riftbound_daily_{TS}.dump.age',
                                f'riftbound_env_{TS}.age']
        assert (f'age -r {RECIPIENT} -o {bdir}/.riftbound_env_{TS}.age.tmp {env_file}'
                in fake.joined())
        rsync = [argv for argv, _c, _e in fake.calls if argv[0] == 'rsync'][0]
        assert str(bdir / f'riftbound_env_{TS}.age') in rsync
        text = out + err + (bdir / 'backup.log').read_text(encoding='utf-8')
        assert 'very-secret' not in text
        assert str(env_file) not in text and 'secrets' not in text

    def test_refused_without_encryption(self, tmp_path, bdir, env_file):
        fake = Fake()
        code, _, err = run(['run', '--dir', str(bdir), '--env-file', str(env_file)], tmp_path,
                           runner=fake)
        assert code == 2
        assert err.splitlines() == ['Error: --env-file needs BACKUP_ENCRYPTION_RECIPIENT: the '
                                    'secrets file is never stored in plain text.']
        assert fake.calls == []
        assert not bdir.exists()

    def test_an_unreadable_file(self, tmp_path, bdir):
        fake = Fake()
        code, _, err = run(['run', '--dir', str(bdir), '--env-file', str(tmp_path / 'nope')],
                           tmp_path, runner=fake,
                           environ={'BACKUP_ENCRYPTION_RECIPIENT': RECIPIENT})
        assert code == 2
        assert err.splitlines() == ['Error: cannot read --env-file.']
        assert fake.calls == []


# --- S1.9: prune --------------------------------------------------------------------------------------

def _ts(day, hour=2, minute=30):
    return (day.replace(hour=hour, minute=minute)).strftime('%Y%m%dT%H%M%SZ')


@pytest.fixture
def history(tmp_path):
    """Six months of daily dumps at 02:30 UTC, a weekly run at 03:00 every Sunday (dump +
    files archive), a manual --files on Tuesday 1 Dec, and files this script never owns."""
    folder = tmp_path / 'backups'
    folder.mkdir()
    day = datetime(2026, 6, 1, tzinfo=timezone.utc)
    while day.date() <= NOW.date():
        (folder / f'riftbound_daily_{_ts(day)}.dump.age').write_bytes(b'd')
        if day.weekday() == 6:
            (folder / f'riftbound_daily_{_ts(day, 3, 0)}.dump.age').write_bytes(b'd')
            (folder / f'riftbound_files_{_ts(day, 3, 0)}.tar.gz.age').write_bytes(b'f')
        day += timedelta(days=1)
    (folder / f'riftbound_files_{_ts(NOW, 10, 0)}.tar.gz').write_bytes(b'f')
    # a plain + encrypted pair of one old stamp (an encryption that failed, then worked)
    (folder / 'riftbound_daily_20260610T023000Z.dump').write_bytes(b'd')
    others = ['riftbound_nightly_20260101_0330.dump', 'riftbound_pre_abc1234_20260101_000000.dump',
              'riftbound_env_20260601T023000Z.age', 'backup.log', 'notes.txt',
              '.riftbound_files_20260601T023000Z.tar.gz.tmp', 'riftbound_daily_bad.dump',
              'riftbound_daily_20260601T023000Z.tar.gz', 'riftbound_files_20260601T030000Z.dump']
    for name in others:
        (folder / name).write_bytes(b'x\n')
    (folder / 'riftbound_daily_20260102T000000Z.dump').mkdir()     # not a regular file
    return folder, others + ['riftbound_daily_20260102T000000Z.dump']


KEPT_DUMPS = ['20260701T023000Z', '20260801T023000Z', '20260901T023000Z', '20261001T023000Z',
              '20261101T023000Z', '20261115T030000Z', '20261122T030000Z', '20261125T023000Z',
              '20261126T023000Z', '20261127T023000Z', '20261128T023000Z', '20261129T030000Z',
              '20261130T023000Z', '20261201T023000Z']
KEPT_FILES = ['20261004T030000Z', '20261101T030000Z', '20261115T030000Z', '20261122T030000Z',
              '20261129T030000Z']


class TestPrune:
    def test_retention(self, tmp_path, history):
        folder, others = history
        code, out, err = run(['prune', '--dir', str(folder)], tmp_path)
        assert code == 0, out + err
        names = set(_names(folder))
        dumps = sorted(n[len('riftbound_daily_'):-len('.dump.age')] for n in names
                       if n.startswith('riftbound_daily_2') and n.endswith('.dump.age'))
        assert dumps == KEPT_DUMPS
        files = sorted(n for n in names if n.startswith('riftbound_files_2')
                       and n.endswith('.tar.gz.age'))
        assert files == [f'riftbound_files_{t}.tar.gz.age' for t in KEPT_FILES]
        assert f'riftbound_files_{_ts(NOW, 10, 0)}.tar.gz' in names
        assert 'riftbound_daily_20260610T023000Z.dump' not in names   # pair removed together
        for name in others:
            assert name in names, name                                  # never touched
        assert 'Deleted: riftbound_daily_20260610T023000Z.dump' in out
        assert _manifest(folder)[-1].startswith('2026-12-01T02:30:00Z prune deleted=')

    def test_the_summary_lines(self, tmp_path, history):
        folder, _ = history
        _, out, _ = run(['prune', '--dir', str(folder)], tmp_path)
        lines = out.splitlines()
        assert lines[0] == f'Prune {folder}'
        found_dumps = 184 + 26 + 1                  # daily + Sunday runs + the plain pair file
        assert lines[1] == f'Daily dumps: {found_dumps} found, 14 kept, {found_dumps - 14} to delete'
        assert lines[2] == 'Files archives: 27 found, 6 kept, 21 to delete'
        assert lines[-1] == 'Done.'

    def test_dry_run_deletes_nothing(self, tmp_path, history):
        folder, _ = history
        before = _names(folder)
        code, out, _ = run(['prune', '--dir', str(folder), '--dry-run'], tmp_path)
        assert code == 0
        assert _names(folder) == before
        assert out.splitlines()[0] == f'Prune {folder} (dry run: nothing is deleted)'
        assert 'Would delete: riftbound_daily_20260602T023000Z.dump.age' in out
        assert 'Deleted:' not in out
        assert 'prune' not in (folder / 'backup.log').read_text(encoding='utf-8')

    def test_the_newest_of_a_day_wins(self, tmp_path):
        folder = tmp_path / 'b'
        folder.mkdir()
        for t in ('20261201T010000Z', '20261201T023000Z', '20261201T040000Z'):
            (folder / f'riftbound_daily_{t}.dump').write_bytes(b'd')
        run(['prune', '--dir', str(folder)], tmp_path)
        # 04:00 is the day's newest; 01:00 is the oldest of the month (monthly copy)
        assert _names(folder) == ['backup.log', 'riftbound_daily_20261201T010000Z.dump',
                                  'riftbound_daily_20261201T040000Z.dump']

    def test_an_empty_or_missing_folder(self, tmp_path):
        code, out, _ = run(['prune', '--dir', str(tmp_path / 'none'), '--dry-run'], tmp_path)
        assert code == 0
        assert 'Daily dumps: 0 found, 0 kept, 0 to delete' in out

    def test_a_delete_error(self, tmp_path, history, monkeypatch):
        folder, _ = history

        def refuse(self, *args, **kwargs):
            raise PermissionError(13, 'denied')

        monkeypatch.setattr(backup.Path, 'unlink', refuse)
        code, out, _ = run(['prune', '--dir', str(folder)], tmp_path)
        assert code == 1
        assert re.search(r'FAILED: could not delete riftbound_\w+\.\S+ \(PermissionError\)\.', out)

    def test_keep_rules(self):
        stamps = [datetime(2026, 11, d, 2, 30, tzinfo=timezone.utc) for d in range(1, 31)]
        keep = backup.keep_stamps(stamps, daily=2, weekly=1, monthly=1)
        assert sorted(s.day for s in keep) == [1, 29, 30]


# --- S1.1: the command line ---------------------------------------------------------------------------

class TestUsage:
    def test_an_unknown_subcommand(self, tmp_path):
        with pytest.raises(SystemExit) as exc:
            run(['backup-everything'], tmp_path)
        assert exc.value.code == 2

    def test_the_real_runner_is_the_deploy_one(self):
        deploy = sys.modules['deploy']
        assert backup.SubprocessRunner is deploy.SubprocessRunner
        assert backup.redact is deploy.redact

    def test_no_shell_and_no_third_party_import(self):
        text = SCRIPT.read_text(encoding='utf-8')
        assert 'shell=True' not in text
        imports = set(re.findall(r'^(?:from|import) (\w+)', text, re.MULTILINE))
        assert imports <= {'__future__', 'argparse', 'hashlib', 'os', 're', 'sys', 'tarfile',
                           'tempfile', 'urllib', 'datetime', 'pathlib', 'typing', 'config',
                           'deploy', 'shutil'}


# --- S5: docs --------------------------------------------------------------------------------------------

class TestDocs:
    def test_env_additions(self):
        text = (ROOT / 'docs' / 'knowledge' / 'env-additions-f12d.txt').read_text(encoding='utf-8')
        assert text.startswith('\n')
        lines = text.splitlines()
        names = [line.split('=')[0] for line in lines if line and not line.startswith('#')]
        assert names == ['RB_BACKUP_DIR', 'BACKUP_ENCRYPTION_RECIPIENT', 'BACKUP_REMOTE',
                         'BACKUP_REMOTE_TOOL', 'BACKUP_HEARTBEAT_URL', 'RB_RESTORE_DATABASE_URL',
                         'RB_BACKUP_IDENTITY']
        assert all(line.endswith('=') for line in lines if line and not line.startswith('#'))
        assert all(len(line) <= 60 for line in lines)

    def test_runbook_section(self):
        text = (ROOT / 'docs' / 'knowledge' / 'ops-runbook.md').read_text(encoding='utf-8')
        section = text.split('## Backups (F12-d)', 1)[1].split('\n## ', 1)[0]
        for needle in ('scripts/backup.py run', 'scripts/backup.py prune --dry-run',
                       'scripts/restore_check.py', 'age-keygen', 'BACKUP_ENCRYPTION_RECIPIENT',
                       'BACKUP_REMOTE', 'BACKUP_REMOTE_TOOL', 'BACKUP_HEARTBEAT_URL',
                       'RB_BACKUP_DIR', 'RB_RESTORE_DATABASE_URL', 'RB_BACKUP_IDENTITY',
                       'TOTP_ENCRYPTION_KEY', '--env-file', 'riftbound-backup-daily.timer',
                       'riftbound-backup-weekly.timer', 'riftbound-backup-prune.timer',
                       'systemctl disable --now riftbound-backup.timer', 'Rollback',
                       'restore_check'):
            assert needle in section, needle

    def test_state_and_agents(self):
        state = (ROOT / 'docs' / 'knowledge' / 'state.md').read_text(encoding='utf-8')
        assert '| F12-d backups | implemented, not deployed |' in state
        agents = (ROOT / 'AGENTS.md').read_bytes()
        assert agents.count(b'\n') == agents.count(b'\r\n')
        text = agents.decode('utf-8')
        for needle in ('backup.py', 'restore_check.py', 'BACKUP_ENCRYPTION_RECIPIENT',
                       'RB_RESTORE_DATABASE_URL'):
            assert needle in text, needle
