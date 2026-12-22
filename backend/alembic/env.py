from alembic import context
from sqlalchemy import create_engine
from backend.app.config import setting

engine = create_engine(setting("MIGRATION_URL"))
with engine.begin() as connection:
    context.configure(connection=connection, transactional_ddl=True)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
