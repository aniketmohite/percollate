"""initial schema: users, projects, runs

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-29
"""
from alembic import op
import sqlalchemy as sa

revision = '0001_initial'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'users',
        sa.Column('id', sa.String(32), primary_key=True),
        sa.Column('email', sa.String(320), nullable=False),
        sa.Column('password_hash', sa.String(255), nullable=False),
        sa.Column('session_version', sa.Integer, nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('email', name='uq_users_email'),
        sa.CheckConstraint('email = lower(email)', name='ck_users_email_normalised'),
    )
    op.create_table(
        'projects',
        sa.Column('id', sa.String(32), primary_key=True),
        sa.Column('user_id', sa.String(32), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name', sa.String(200), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='active'),
        sa.Column('file_manifest', sa.JSON, nullable=False),
        sa.Column('knowledge_base', sa.JSON, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status in ('active','deleting')", name='ck_projects_status'),
    )
    op.create_index('ix_projects_user_id', 'projects', ['user_id'])
    op.create_table(
        'runs',
        sa.Column('id', sa.String(32), primary_key=True),
        sa.Column('project_id', sa.String(32), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('type', sa.String(40), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='pending'),
        sa.Column('input_snapshot', sa.JSON, nullable=False),
        sa.Column('results', sa.JSON, nullable=True),
        sa.Column('execution_metadata', sa.JSON, nullable=False),
        sa.Column('error', sa.JSON, nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status in ('pending','running','succeeded','partial','blocked','failed','cancelled')", name='ck_runs_status'),
    )
    op.create_index('ix_runs_project_id', 'runs', ['project_id'])
    op.create_index('ix_runs_status', 'runs', ['status'])


def downgrade() -> None:
    op.drop_index('ix_runs_status', 'runs'); op.drop_index('ix_runs_project_id', 'runs'); op.drop_table('runs')
    op.drop_index('ix_projects_user_id', 'projects'); op.drop_table('projects')
    op.drop_table('users')
