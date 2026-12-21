"""Alembic entry point. Uses the app's engine unless a caller (the tests) passes its own."""

from alembic import context

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.models import Base
from app.db.session import get_engine

engine = context.config.attributes.get("engine")
if engine is None:
    configure_logging(get_settings().log_level)
    engine = get_engine()

with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
