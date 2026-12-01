"""F12-d S2: `scripts/restore_check.py`, the restore drill.

Every age, psql, pg_restore and tar call goes through a fake runner: no test reaches a database,
decrypts anything for real or touches the real backups folder.
"""
import importlib.util
import io
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'scripts' / 'restore_check.py'
LIVE_URL = 'postgresql+psycopg://rb:live-password-1@db.example.test:5432/riftbound'
RESTORE_URL = 'postgresql+psycopg://rbcheck:restore-pass-99@db.example.test:6543/postgres?sslmode=require'
DB = 'rb_restore_check'
TABLES = ['rbusers', 'rbcards', 'rbset', 'rbcm_price', 'rbcm_product_card_map']
COUNTS = {'rbusers': 3, 'rbcards': 1204, 'rbset': 9, 'rbcm_price': 88000,
          'rbcm_product_card_map': 950}


def _load():
    spec = importlib.util.spec_from_file_location('restore_check_under_test', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


restore = _load()


def _option(argv, flag):
    return argv[argv.index(flag) + 1]


LISTING = ('avatars/\navatars/1-1-256.webp\ncard-images/\ncard-images/ogn/ogn_001.webp\n'
           'card-images/ogn/ogn_002.png\nproduct-images/\nproduct-images/7.webp\n')


class Fake:
    def __init__(self, rules=None, counts=None, listing=LISTING):
        self.calls = []
        self.rules = list((rules or {}).items())
        self.counts = dict(COUNTS if counts is None else counts)
        self.listing = listing

    def joined(self):
        return [' '.join(argv) for argv, _cwd, _env in self.calls]

    def __call__(self, argv, *, cwd=None, env=None):
        argv = [str(a) for a in argv]
        self.calls.append((argv, cwd, env))
        joined = ' '.join(argv)
        for key, answer in self.rules:
            if key in joined:
                answer = answer(argv) if callable(answer) else answer
                return restore.Result(*answer)
        if argv[0] == 'age' and '-d' in argv:
            Path(_option(argv, '-o')).write_bytes(b'plain')
            return restore.Result(0, '', '')
        if argv[0] == 'psql':
            sql = _option(argv, '-c')
            for table, count in self.counts.items():
                if sql == f'SELECT count(*) FROM riftbound.{table}':
                    return restore.Result(0, f'{count}\n', '')
            if sql.startswith('SELECT count(*)'):
                return restore.Result(1, '', 'ERROR:  relation does not exist')
            return restore.Result(0, '', '')
        if argv[0] == 'tar':
            return restore.Result(0, self.listing, '')
        return restore.Result(0, '', '')


@pytest.fixture
def bdir(tmp_path):
    folder = tmp_path / 'backups'
    folder.mkdir()
    (folder / 'riftbound_daily_20261130T023000Z.dump').write_bytes(b'old')
    (folder / 'riftbound_daily_20261201T023000Z.dump').write_bytes(b'new')
    (folder / 'riftbound_nightly_20261202_0330.dump').write_bytes(b'nightly')   # not ours
    (folder / 'riftbound_files_20261129T030000Z.tar.gz').write_bytes(b'tar')
    return folder


@pytest.fixture
def images(tmp_path):
    env = {}
    for var, name in (('AVATAR_DIR', 'avatars'), ('CARD_IMAGES_DIR', 'cards'),
                      ('PRODUCT_IMAGES_DIR', 'products')):
        folder = tmp_path / 'data' / name / 'deep'
        folder.mkdir(parents=True)
        (folder / 'x.webp').write_bytes(b'x')
        env[var] = str(folder.parent)
    return env


def check(argv, *, environ=None, runner=None, base=None):
    out, err = io.StringIO(), io.StringIO()
    env = {'DATABASE_URL': LIVE_URL, 'RB_RESTORE_DATABASE_URL': RESTORE_URL}
    # the image folders of the host: nowhere unless a test gives them (never the real ones)
    env.update({var: f'/nonexistent-f12d/{var}' for var in
                ('AVATAR_DIR', 'CARD_IMAGES_DIR', 'PRODUCT_IMAGES_DIR')})
    env.update(environ or {})
    env = {k: v for k, v in env.items() if v is not None}
    code = restore.main(argv, runner=runner or Fake(), environ=env, out=out, err=err,
                        default_dir=base or Path('/nonexistent-f12d/backups'))
    return code, out.getvalue(), err.getvalue()


class TestRefusals:
    @pytest.mark.parametrize('name, message', [
        ('riftbound', "Error: refusing --database riftbound: the name must contain 'restore_check'."),
        ('scratch', "Error: refusing --database scratch: the name must contain 'restore_check'."),
        ('rb-restore_check', 'Error: refusing --database rb-restore_check: use letters, digits and '
                             'underscores only.'),
        ('x;DROP restore_check', 'Error: refusing --database x;DROP restore_check: use letters, '
                                 'digits and underscores only.'),
    ])
    def test_bad_names(self, bdir, name, message):
        fake = Fake()
        code, _, err = check(['--database', name, '--dir', str(bdir)], runner=fake)
        assert code == 2
        assert err.splitlines() == [message]
        assert fake.calls == []

    def test_the_name_rule_ignores_case(self, bdir):
        assert check(['--database', 'RB_Restore_Check', '--dir', str(bdir)])[0] == 0

    def test_the_live_database_is_refused(self, bdir):
        fake = Fake()
        environ = {'DATABASE_URL': 'postgresql://rb:pw@db.example.test/RB_restore_check_live'}
        code, _, err = check(['--database', 'rb_restore_check_live', '--dir', str(bdir)],
                             runner=fake, environ=environ)
        assert code == 2
        assert err.splitlines() == ['Error: refusing --database rb_restore_check_live: it is the '
                                    'database of DATABASE_URL.']
        assert fake.calls == []

    def test_the_restore_url_is_required_and_never_the_live_one(self, bdir):
        code, _, err = check(['--database', DB, '--dir', str(bdir)],
                             environ={'RB_RESTORE_DATABASE_URL': None})
        assert code == 2
        assert err.splitlines() == ['Error: RB_RESTORE_DATABASE_URL is not set (the connection for '
                                    'the restore check; never the live DATABASE_URL).']
        code, _, err = check(['--database', DB, '--dir', str(bdir)],
                             environ={'RB_RESTORE_DATABASE_URL': LIVE_URL})
        assert code == 2
        assert err.splitlines() == ['Error: RB_RESTORE_DATABASE_URL must not be the live '
                                    'DATABASE_URL.']
        code, _, err = check(['--database', DB, '--dir', str(bdir)],
                             environ={'RB_RESTORE_DATABASE_URL': 'mysql://x:y@h/db'})
        assert code == 2
        assert err.splitlines() == ['Error: RB_RESTORE_DATABASE_URL must be a postgresql:// URL.']

    def test_no_dump(self, tmp_path):
        empty = tmp_path / 'empty'
        empty.mkdir()
        code, _, err = check(['--database', DB, '--dir', str(empty)])
        assert code == 2
        assert err.splitlines() == [f'Error: no riftbound_daily_* dump in {empty}.']
        code, _, err = check(['--database', DB, '--dump', str(tmp_path / 'nope.dump')])
        assert err.splitlines() == ['Error: --dump: file not found.']

    def test_an_encrypted_dump_needs_an_identity(self, bdir, tmp_path):
        (bdir / 'riftbound_daily_20261202T023000Z.dump.age').write_bytes(b'enc')
        fake = Fake()
        code, _, err = check(['--database', DB, '--dir', str(bdir)], runner=fake)
        assert code == 2
        assert err.splitlines() == ['Error: riftbound_daily_20261202T023000Z.dump.age is encrypted: '
                                    '--identity or RB_BACKUP_IDENTITY is required.']
        secret_path = str(tmp_path / 'keys' / 'identity.txt')
        code, out, err = check(['--database', DB, '--dir', str(bdir), '--identity', secret_path],
                               runner=fake)
        assert code == 2
        assert err.splitlines() == ['Error: the identity file does not exist.']
        assert secret_path not in out + err
        assert fake.calls == []


class TestRestore:
    def test_the_drill(self, bdir, images):
        fake = Fake()
        code, out, err = check(['--database', DB, '--dir', str(bdir)], runner=fake,
                               environ=images)
        assert code == 0, out + err
        assert out.splitlines() == [
            'Restore check',
            'Dump:      riftbound_daily_20261201T023000Z.dump',
            f'Database:  {DB}',
            '==> psql: connect',
            '==> pg_restore --clean --if-exists --no-owner',
            'OK   rbusers 3 rows',
            'OK   rbcards 1204 rows',
            'OK   rbset 9 rows',
            'OK   rbcm_price 88000 rows',
            'OK   rbcm_product_card_map 950 rows',
            'Files:     riftbound_files_20261129T030000Z.tar.gz',
            'OK   avatars 1 files',
            'OK   card-images 2 files',
            'OK   product-images 1 files',
            'Result: passed',
            f'Note: {DB} now holds a copy of the production data (personal data included): drop '
            'it when the drill is done.',
        ]
        commands = [argv for argv, _cwd, _env in fake.calls]
        connection = ['-h', 'db.example.test', '-p', '6543', '-U', 'rbcheck']
        assert commands[0] == ['psql', '-X', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *connection,
                               '-d', DB, '-c', 'SELECT 1']
        assert commands[1] == ['pg_restore', '--clean', '--if-exists', '--no-owner', *connection,
                               '-d', DB, str(bdir / 'riftbound_daily_20261201T023000Z.dump')]
        assert [argv[-1] for argv in commands[2:7]] == [
            f'SELECT count(*) FROM riftbound.{t}' for t in TABLES]
        assert commands[7] == ['tar', '-tzf', str(bdir / 'riftbound_files_20261129T030000Z.tar.gz')]
        for _argv, _cwd, env in fake.calls[:7]:
            assert env['PGPASSWORD'] == 'restore-pass-99'
            assert env['PGSSLMODE'] == 'require'
        assert all('restore-pass-99' not in ' '.join(a) and 'live-password' not in ' '.join(a)
                   for a in commands)
        assert 'restore-pass-99' not in out + err and 'live-password' not in out + err

    def test_the_executables_come_from_the_environment(self, bdir):
        fake = Fake({'/opt/psql': (0, '5\n', '')})
        environ = {'PSQL': '/opt/psql', 'PG_RESTORE': '/opt/pg_restore'}
        check(['--database', DB, '--dir', str(bdir)], runner=fake, environ=environ)
        assert fake.calls[0][0][0] == '/opt/psql'
        assert fake.calls[1][0][0] == '/opt/pg_restore'

    def test_create_runs_create_database(self, bdir):
        fake = Fake()
        code, out, _ = check(['--database', DB, '--dir', str(bdir), '--create'], runner=fake)
        assert code == 0, out
        first = fake.calls[0][0]
        assert first[-4:] == ['-d', 'postgres', '-c', f'CREATE DATABASE "{DB}"']
        assert '==> psql: CREATE DATABASE' in out

    def test_create_refused_by_the_server(self, bdir):
        fake = Fake({'CREATE DATABASE': (1, '', 'ERROR:  permission denied to create database')})
        code, out, _ = check(['--database', DB, '--dir', str(bdir), '--create'], runner=fake)
        assert code == 1
        assert (f'FAILED: could not create database {DB} (psql exited 1): the role may not be '
                'allowed to create databases; ask the database administrator, then run without '
                '--create.') in out
        assert not any('pg_restore' in c for c in fake.joined())
        assert out.splitlines()[-1] == 'Result: FAILED (1 problem(s))'

    def test_without_create_a_missing_database_fails(self, bdir):
        fake = Fake({'SELECT 1': (2, '', 'FATAL:  database does not exist')})
        code, out, _ = check(['--database', DB, '--dir', str(bdir)], runner=fake)
        assert code == 1
        assert (f'FAILED: cannot connect to database {DB} (psql exited 2): create it first or '
                'pass --create.') in out
        assert not any('pg_restore' in c or 'CREATE' in c for c in fake.joined())

    def test_a_failed_restore(self, bdir):
        fake = Fake({'pg_restore': (1, '', 'pg_restore: error: could not execute query')})
        code, out, _ = check(['--database', DB, '--dir', str(bdir)], runner=fake)
        assert code == 1
        assert 'FAILED: pg_restore exited 1.' in out
        assert not any('count(*)' in c for c in fake.joined())

    def test_an_empty_and_a_missing_table(self, bdir):
        counts = dict(COUNTS, rbusers=0)
        del counts['rbcm_price']
        code, out, _ = check(['--database', DB, '--dir', str(bdir)], runner=Fake(counts=counts))
        assert code == 1
        assert 'FAIL rbusers: empty' in out
        assert 'FAIL rbcm_price: missing or unreadable (psql exited 1)' in out
        assert 'OK   rbcards 1204 rows' in out
        assert 'Result: FAILED (2 problem(s))' in out

    def test_an_encrypted_dump_is_decrypted_into_a_scratch_folder(self, bdir, tmp_path):
        (bdir / 'riftbound_daily_20261202T023000Z.dump.age').write_bytes(b'enc')
        identity = tmp_path / 'keys' / 'identity.txt'
        identity.parent.mkdir()
        identity.write_text('AGE-SECRET-KEY-1FAKE', encoding='utf-8')
        fake = Fake()
        code, out, err = check(['--database', DB, '--dir', str(bdir)], runner=fake,
                               environ={'RB_BACKUP_IDENTITY': str(identity)})
        assert code == 0, out
        decrypt = fake.calls[0][0]
        scratch = Path(_option(decrypt, '-o')).parent
        assert decrypt == ['age', '-d', '-i', str(identity), '-o',
                           str(scratch / 'riftbound_daily_20261202T023000Z.dump'),
                           str(bdir / 'riftbound_daily_20261202T023000Z.dump.age')]
        assert scratch.parent == bdir and scratch.name.startswith('.restore-check-')
        restore_argv = [a for a, _c, _e in fake.calls if a[0] == 'pg_restore'][0]
        assert restore_argv[-1] == str(scratch / 'riftbound_daily_20261202T023000Z.dump')
        assert not scratch.exists()                       # removed at the end
        assert 'Dump:      riftbound_daily_20261202T023000Z.dump.age (encrypted)' in out
        assert str(identity) not in out + err and 'AGE-SECRET' not in out + err

    def test_a_failed_decryption(self, bdir, tmp_path):
        (bdir / 'riftbound_daily_20261202T023000Z.dump.age').write_bytes(b'enc')
        identity = tmp_path / 'id.txt'
        identity.write_text('k', encoding='utf-8')
        fake = Fake({'age -d': (1, '', 'age: error: no identity matched any of the recipients')})
        code, out, _ = check(['--database', DB, '--dir', str(bdir), '--identity', str(identity)],
                             runner=fake)
        assert code == 1
        assert 'FAILED: age -d exited 1 (riftbound_daily_20261202T023000Z.dump.age).' in out
        assert not any(c.startswith(('psql', 'pg_restore')) for c in fake.joined())
        assert not list(bdir.glob('.restore-check-*'))

    def test_the_default_folder(self, tmp_path):
        folder = tmp_path / 'env-folder'
        folder.mkdir()
        (folder / 'riftbound_daily_20261201T023000Z.dump').write_bytes(b'd')
        code, out, _ = check(['--database', DB], environ={'RB_BACKUP_DIR': str(folder)})
        assert code == 0, out
        code, out, _ = check(['--database', DB], base=folder)
        assert code == 0, out


class TestFiles:
    def test_a_folder_without_files_in_the_archive_fails(self, bdir, images):
        fake = Fake(listing='avatars/\navatars/a.webp\ncard-images/\nproduct-images/\n')
        code, out, _ = check(['--database', DB, '--dir', str(bdir)], runner=fake, environ=images)
        assert code == 1
        assert 'FAIL card-images: no file in the archive' in out
        assert 'FAIL product-images: no file in the archive' in out

    def test_a_folder_empty_on_this_host_is_skipped(self, bdir, images, tmp_path):
        empty = tmp_path / 'empty-products'
        empty.mkdir()
        environ = dict(images, PRODUCT_IMAGES_DIR=str(empty),
                       AVATAR_DIR=str(tmp_path / 'missing'))
        fake = Fake(listing='card-images/ogn/1.webp\n')
        code, out, _ = check(['--database', DB, '--dir', str(bdir)], runner=fake, environ=environ)
        assert code == 0, out
        assert 'SKIP avatars: no files on this host' in out
        assert 'SKIP product-images: no files on this host' in out
        assert 'OK   card-images 1 files' in out

    def test_no_archive_only_warns(self, bdir, images):
        (bdir / 'riftbound_files_20261129T030000Z.tar.gz').unlink()
        code, out, _ = check(['--database', DB, '--dir', str(bdir)], environ=images)
        assert code == 0
        assert f'WARN: no riftbound_files_* archive in {bdir}: files not checked.' in out

    def test_an_explicit_archive_must_exist(self, bdir, tmp_path):
        code, _, err = check(['--database', DB, '--dir', str(bdir), '--files',
                              str(tmp_path / 'nope.tar.gz')])
        assert code == 2
        assert err.splitlines() == ['Error: --files: file not found.']

    def test_a_broken_archive(self, bdir, images):
        fake = Fake({'tar -tzf': (2, '', 'gzip: stdin: not in gzip format')})
        code, out, _ = check(['--database', DB, '--dir', str(bdir)], runner=fake, environ=images)
        assert code == 1
        assert 'FAIL files archive: tar exited 2' in out

    def test_an_encrypted_archive_is_decrypted(self, bdir, images, tmp_path):
        (bdir / 'riftbound_files_20261206T030000Z.tar.gz.age').write_bytes(b'enc')
        identity = tmp_path / 'id.txt'
        identity.write_text('k', encoding='utf-8')
        fake = Fake()
        code, out, _ = check(['--database', DB, '--dir', str(bdir), '--identity', str(identity)],
                             runner=fake, environ=images)
        assert code == 0, out
        tar = [a for a, _c, _e in fake.calls if a[0] == 'tar'][0]
        assert tar[-1].endswith('/riftbound_files_20261206T030000Z.tar.gz')
        assert '.restore-check-' in tar[-1]
        assert 'Files:     riftbound_files_20261206T030000Z.tar.gz.age (encrypted)' in out
