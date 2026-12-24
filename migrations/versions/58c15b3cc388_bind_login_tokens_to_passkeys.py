"""Bind login tokens to passkeys

Revision ID: 58c15b3cc388
Revises: 3ed87870864e
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '58c15b3cc388'
down_revision = '3ed87870864e'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('login_token') as batch_op:
        batch_op.add_column(sa.Column('passkey_uuid', sa.String(length=36), nullable=True))


def downgrade():
    with op.batch_alter_table('login_token') as batch_op:
        batch_op.drop_column('passkey_uuid')
