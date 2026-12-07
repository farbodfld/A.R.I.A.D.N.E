"""inbox and reminders

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('positions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('portal_invited_on', sa.Date(), nullable=True))

    with op.batch_alter_table('runs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('params', sa.JSON(), nullable=True))

    with op.batch_alter_table('user_settings', schema=None) as batch_op:
        batch_op.add_column(sa.Column('last_inbox_check', sa.DateTime(timezone=True), nullable=True))



def downgrade():
    with op.batch_alter_table('user_settings', schema=None) as batch_op:
        batch_op.drop_column('last_inbox_check')

    with op.batch_alter_table('runs', schema=None) as batch_op:
        batch_op.drop_column('params')

    with op.batch_alter_table('positions', schema=None) as batch_op:
        batch_op.drop_column('portal_invited_on')

