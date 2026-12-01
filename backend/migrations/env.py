from alembic import context
from app.core.config import get_settings
from app.db.models import Base
from app.db.session import make_engine

target_metadata = Base.metadata


def run_migrations_online() -> None:
    url = context.config.attributes.get('url') or get_settings().db_url
    if url.startswith('sqlite:///'):
        from pathlib import Path
        Path(url.removeprefix('sqlite:///')).parent.mkdir(parents=True, exist_ok=True)
    engine = make_engine(url)
    with engine.connect() as conn:
        context.configure(connection=conn, target_metadata=target_metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
