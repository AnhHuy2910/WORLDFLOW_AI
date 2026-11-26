from alembic import context
from sqlalchemy import create_engine

from backend.config import get_settings
from backend.models import Base

if context.is_offline_mode():
    context.configure(url=get_settings().database_url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    existing = context.config.attributes.get("connection")
    def run(connection):
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
    if existing is not None:
        run(existing)
    else:
        engine = create_engine(get_settings().database_url, hide_parameters=True)
        with engine.connect() as connection:
            run(connection)
