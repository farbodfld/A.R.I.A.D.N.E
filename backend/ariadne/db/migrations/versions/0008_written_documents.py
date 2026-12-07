"""written documents

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa


revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('documents', schema=None) as batch_op:
        batch_op.add_column(sa.Column('position_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('version', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('content', sa.JSON(), nullable=True))
        batch_op.create_index(batch_op.f('ix_documents_position_id'), ['position_id'], unique=False)
        batch_op.create_foreign_key(batch_op.f('fk_documents_position_id_positions'), 'positions', ['position_id'], ['id'], ondelete='CASCADE')



def downgrade():
    with op.batch_alter_table('documents', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_documents_position_id_positions'), type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_documents_position_id'))
        batch_op.drop_column('content')
        batch_op.drop_column('version')
        batch_op.drop_column('position_id')

