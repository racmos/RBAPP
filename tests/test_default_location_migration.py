"""Default location (owner feedback 2026-12-10, S11 / L2): migration `0034_default_location`
adds `rblocations.rbloc_is_default` (NOT NULL, default false) and the partial unique index
`rblocations_user_default_uq` (one default per user), and backfills one default for every user
who has locations: the one with the lowest position (tie: lowest id). Users without locations get
none. The downgrade drops the index and the column (the locations stay). Runs on SQLite here; the
`postgres`-marked copy runs on PostgreSQL 18 in CI (`migrations-pg`)."""
import importlib.util
from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError

from app import create_app, db
from tests.migration_helpers import downgrade, drift, inspector, rows, run, upgrade

BEFORE = '0033_product_kinds'
REVISION = '0034_default_location'
USER = ("INSERT INTO riftbound.rbusers (id, username, email, password_hash, is_admin, is_blocked, "
        "failed_login_count) VALUES (:id, :name, :email, 'x', :no, :no, 0)")
LOCATION = ("INSERT INTO riftbound.rblocations (rbloc_id, rbloc_user, rbloc_code, "
            "rbloc_description, rbloc_position, rbloc_updated_at) VALUES (:id, :user, :code, NULL, "
            ":pos, '2030-01-01 12:00:00')")
WITH_FLAG = ("INSERT INTO riftbound.rblocations (rbloc_id, rbloc_user, rbloc_code, "
             "rbloc_description, rbloc_position, rbloc_is_default, rbloc_updated_at) VALUES (:id, "
             ":user, :code, NULL, :pos, :default, '2030-01-01 12:00:00')")


def seed_before():
    """ana: three locations whose lowest position is not the lowest id; bo: one; cy: none."""
    for user_id, name in ((1, 'ana'), (2, 'bo'), (3, 'cy')):
        run(USER, id=user_id, name=name, email=f'{name}@test.com', no=False)
    for location_id, user, code, pos in ((1, 'ana', 'A', 3), (2, 'ana', 'B', 1),
                                         (3, 'ana', 'C', 2), (4, 'bo', 'X', 1)):
        run(LOCATION, id=location_id, user=user, code=code, pos=pos)


def defaults():
    return rows('SELECT rbloc_user, rbloc_code FROM riftbound.rblocations '
                'WHERE rbloc_is_default ORDER BY rbloc_user')


def flags():
    return rows('SELECT rbloc_id, rbloc_is_default FROM riftbound.rblocations ORDER BY rbloc_id')


def test_the_column_and_the_partial_unique_index(migration_app):
    upgrade(REVISION)
    columns = {c['name']: c for c in inspector().get_columns('rblocations', schema='riftbound')}
    assert columns['rbloc_is_default']['nullable'] is False
    # SQLAlchemy cannot reflect partial indexes on SQLite: read the DDL itself.
    assert rows("SELECT sql FROM riftbound.sqlite_master "
                "WHERE name = 'rblocations_user_default_uq'") == [(
        'CREATE UNIQUE INDEX rblocations_user_default_uq ON rblocations (rbloc_user) '
        'WHERE rbloc_is_default',)]


def test_the_backfill_marks_the_lowest_position_of_each_user_with_locations(migration_app):
    upgrade(BEFORE)
    seed_before()
    upgrade(REVISION)
    assert defaults() == [('ana', 'B'), ('bo', 'X')]          # cy has no location: no default
    assert flags() == [(1, False), (2, True), (3, False), (4, True)]


def test_one_default_per_user_and_new_rows_are_not_default(migration_app):
    upgrade(BEFORE)
    seed_before()
    upgrade(REVISION)
    with pytest.raises(IntegrityError):
        run(WITH_FLAG, id=10, user='ana', code='D', pos=4, default=True)
    run(WITH_FLAG, id=11, user='cy', code='Y', pos=1, default=True)     # another user's first
    run(LOCATION, id=12, user='ana', code='E', pos=5)                  # server default: false
    assert defaults() == [('ana', 'B'), ('bo', 'X'), ('cy', 'Y')]
    assert rows('SELECT rbloc_is_default FROM riftbound.rblocations WHERE rbloc_id = 12') == [
        (False,)]


def test_round_trip_and_drift(migration_app):
    upgrade(BEFORE)
    seed_before()
    upgrade()
    assert drift() == []
    run('UPDATE riftbound.rblocations SET rbloc_is_default = :no WHERE rbloc_user = :user',
        no=False, user='ana')
    run('UPDATE riftbound.rblocations SET rbloc_is_default = :yes WHERE rbloc_id = 3', yes=True)
    downgrade(BEFORE)
    names = {c['name'] for c in inspector().get_columns('rblocations', schema='riftbound')}
    assert 'rbloc_is_default' not in names
    assert rows("SELECT name FROM riftbound.sqlite_master "
                "WHERE name = 'rblocations_user_default_uq'") == []
    assert rows('SELECT rbloc_id, rbloc_code, rbloc_position FROM riftbound.rblocations '
                'ORDER BY rbloc_id') == [(1, 'A', 3), (2, 'B', 1), (3, 'C', 2), (4, 'X', 1)]
    assert rows("SELECT sql FROM riftbound.sqlite_master "
                "WHERE name = 'rblocations_user_code_uq'") != []   # the other indexes stay
    upgrade()
    assert drift() == []
    assert defaults() == [('ana', 'B'), ('bo', 'X')]   # the choice made after 0034 is not kept


def test_the_revision_chains_and_states_the_data_loss():
    versions = Path(__file__).resolve().parents[1] / 'migrations' / 'versions'
    spec = importlib.util.spec_from_file_location('m_0034', versions / f'{REVISION}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert (module.revision, module.down_revision) == (REVISION, BEFORE)
    assert "drops every user's default location choice" in ' '.join(module.__doc__.split())


# --- PostgreSQL 18 (CI `migrations-pg`, `pytest -m postgres`) ---------------------------------

@pytest.fixture
def pg_migration_app(pg_url, tmp_path):
    app = create_app(TESTING=True, SQLALCHEMY_DATABASE_URI=pg_url, SECRET_KEY='test-secret-key',
                     LEGACY_BACKUP_DIR=str(tmp_path / 'backups'))
    with app.app_context():
        yield app
        db.session.remove()
        db.engine.dispose()


@pytest.mark.postgres
def test_postgres_backfill_index_and_round_trip(pg_migration_app):
    upgrade(BEFORE)
    seed_before()
    upgrade(REVISION)
    assert defaults() == [('ana', 'B'), ('bo', 'X')]
    assert flags() == [(1, False), (2, True), (3, False), (4, True)]
    with pytest.raises(IntegrityError):
        run(WITH_FLAG, id=10, user='ana', code='D', pos=4, default=True)
    assert drift() == []
    downgrade(BEFORE)
    names = {c['name'] for c in inspector().get_columns('rblocations', schema='riftbound')}
    assert 'rbloc_is_default' not in names
    assert len(rows('SELECT rbloc_id FROM riftbound.rblocations')) == 4
    upgrade()
    assert drift() == []
    assert defaults() == [('ana', 'B'), ('bo', 'X')]
