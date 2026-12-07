"""portals

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa


revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('portal_applications',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('position_id', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('packed_on', sa.Date(), nullable=True),
    sa.Column('pack', sa.JSON(), nullable=True),
    sa.Column('issues', sa.JSON(), nullable=False),
    sa.Column('folder', sa.Text(), nullable=True),
    sa.Column('nudged', sa.JSON(), nullable=False),
    sa.Column('fill_status', sa.String(length=20), nullable=True),
    sa.Column('fill_message', sa.Text(), nullable=True),
    sa.Column('fill_command', sa.String(length=12), nullable=True),
    sa.Column('fill_log', sa.JSON(), nullable=False),
    sa.Column('submitted_on', sa.Date(), nullable=True),
    sa.Column('reference', sa.Text(), nullable=True),
    sa.Column('manifest', sa.JSON(), nullable=True),
    sa.Column('submitted_files', sa.JSON(), nullable=False),
    sa.Column('outcome', sa.String(length=16), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.ForeignKeyConstraint(['position_id'], ['positions.id'], name=op.f('fk_portal_applications_position_id_positions'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_portal_applications_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_portal_applications')),
    sa.UniqueConstraint('user_id', 'position_id', name=op.f('uq_portal_applications_user_id'))
    )
    with op.batch_alter_table('portal_applications', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_portal_applications_position_id'), ['position_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_portal_applications_user_id'), ['user_id'], unique=False)



def downgrade():
    with op.batch_alter_table('portal_applications', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_portal_applications_user_id'))
        batch_op.drop_index(batch_op.f('ix_portal_applications_position_id'))

    op.drop_table('portal_applications')
