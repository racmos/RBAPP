"""locations: the default location of each user (rblocations.rbloc_is_default)

Owner feedback 2026-12-10 (S11, answer L2): every user has one default location, where the
next copies added to the collection go; "mark as default" moves it to another location.

Upgrade: adds `rblocations.rbloc_is_default BOOLEAN NOT NULL DEFAULT false` and the partial
unique index `rblocations_user_default_uq` on `(rbloc_user) WHERE rbloc_is_default` (at most one
default per user, like `rbwishlists_user_default_uq`). Backfill: every user who has locations
gets one default, the location with the lowest `rbloc_position` (tie: the lowest `rbloc_id`;
positions are unique per user, so the tie never happens on valid data). Users without locations
get none. No other column or table is touched.

Data loss on downgrade: the downgrade drops the index and the column, so it drops every user's
default location choice; the locations and their copies stay. A later upgrade backfills the
lowest position again, not the choice made in between.

Portable: plain ALTER TABLE on PostgreSQL 18 and SQLite (ADD COLUMN with a constant default,
DROP COLUMN natively since SQLite 3.35), so SQLite never rebuilds `rblocations` (a batch rebuild
would lose the expression index `rblocations_user_code_uq`, which SQLite cannot reflect). The
backfill is one correlated UPDATE built with SQLAlchemy Core.

Revision ID: 0034_default_location
Revises: 0033_product_kinds
Create Date: 2026-12-10

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '0034_default_location'
down_revision = '0033_product_kinds'
branch_labels = None
depends_on = None

SCHEMA = 'riftbound'
TABLE = 'rblocations'
INDEX = 'rblocations_user_default_uq'
DEFAULT = 'rbloc_is_default'
COMMENT = 'Default location of the user: new copies go there (at most one per user)'


def _backfill():
    """Mark the lowest position (tie: lowest id) of every user's locations as the default."""
    table = sa.table(TABLE, sa.column('rbloc_id', sa.BigInteger()),
                     sa.column('rbloc_user', sa.String(64)),
                     sa.column('rbloc_position', sa.Integer()),
                     sa.column(DEFAULT, sa.Boolean()), schema=SCHEMA)
    other = table.alias('other')
    earlier = sa.select(sa.literal(1)).select_from(other).where(
        other.c.rbloc_user == table.c.rbloc_user,
        sa.or_(other.c.rbloc_position < table.c.rbloc_position,
               sa.and_(other.c.rbloc_position == table.c.rbloc_position,
                       other.c.rbloc_id < table.c.rbloc_id)))
    op.execute(sa.update(table).where(~sa.exists(earlier)).values({DEFAULT: sa.true()}))


def upgrade():
    op.add_column(TABLE, sa.Column(DEFAULT, sa.Boolean(), server_default=sa.false(),
                                   nullable=False, comment=COMMENT), schema=SCHEMA)
    _backfill()
    op.create_index(INDEX, TABLE, ['rbloc_user'], unique=True, schema=SCHEMA,
                    postgresql_where=sa.text(DEFAULT), sqlite_where=sa.text(DEFAULT))


def downgrade():
    op.drop_index(INDEX, table_name=TABLE, schema=SCHEMA)
    op.drop_column(TABLE, DEFAULT, schema=SCHEMA)
