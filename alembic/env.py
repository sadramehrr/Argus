from alembic import context
from backend.app.config import Settings
from backend.app.db import make_engine
from backend.app.polymarket_models import Market

engine = make_engine(Settings().database_url)
metadata = Market.metadata

if context.is_offline_mode():
    context.configure(url=engine.url, target_metadata=metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=metadata)
        with context.begin_transaction():
            context.run_migrations()
