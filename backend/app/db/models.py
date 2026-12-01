"""Exactly three application tables: users, projects, runs. Schema is owned by Alembic migrations."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def new_id() -> str:
    return uuid.uuid4().hex          # 128-bit random, not sequential


def now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


PROJECT_STATUSES = ('active', 'deleting')
RUN_STATUSES = ('pending', 'running', 'succeeded', 'partial', 'blocked', 'failed', 'cancelled')


class User(Base):
    __tablename__ = 'users'
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)          # stored normalised (lower-case)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    session_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)    # bump to invalidate sessions
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=now)
    __table_args__ = (CheckConstraint("email = lower(email)", name='ck_users_email_normalised'),)


class Project(Base):
    __tablename__ = 'projects'
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default='active')
    file_manifest: Mapped[dict] = mapped_column(JSON, nullable=False, default=lambda: {'sources': []})
    knowledge_base: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=now, onupdate=now)
    runs = relationship('Run', back_populates='project', cascade='all, delete-orphan', passive_deletes=True)
    __table_args__ = (Index('ix_projects_user_id', 'user_id'),
                      CheckConstraint("status in ('active','deleting')", name='ck_projects_status'))


class Run(Base):
    __tablename__ = 'runs'
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey('projects.id', ondelete='CASCADE'), nullable=False)
    type: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default='pending')
    input_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    results: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    execution_metadata: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=now, onupdate=now)
    project = relationship('Project', back_populates='runs')
    __table_args__ = (Index('ix_runs_project_id', 'project_id'), Index('ix_runs_status', 'status'),
                      CheckConstraint("status in ('pending','running','succeeded','partial','blocked','failed','cancelled')", name='ck_runs_status'))
