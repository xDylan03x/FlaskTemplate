"""Add passkeys

Revision ID: 3ed87870864e
Revises: c7e51348b9ce
Create Date: 2026-12-17 16:04:02

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '3ed87870864e'
down_revision = 'c7e51348b9ce'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('user') as batch_op:
        batch_op.add_column(sa.Column('passkey_identity', sa.String(length=32), nullable=True))
        batch_op.create_unique_constraint('uq_user_passkey_identity', ['passkey_identity'])

    op.create_table(
        'passkey',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('uuid36', sa.String(length=36), nullable=False, unique=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('user.id'), nullable=False),
        sa.Column('name', sa.String(length=64), nullable=False),
        sa.Column('service_sid', sa.String(length=34), nullable=False),
        sa.Column('factor_sid', sa.String(length=34), nullable=False, unique=True),
        sa.Column('credential_id', sa.String(length=1400), nullable=True, unique=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('enrollment_expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_passkey_user_id', 'passkey', ['user_id'])


def downgrade():
    op.drop_index('ix_passkey_user_id', table_name='passkey')
    op.drop_table('passkey')
    with op.batch_alter_table('user') as batch_op:
        batch_op.drop_constraint('uq_user_passkey_identity', type_='unique')
        batch_op.drop_column('passkey_identity')
