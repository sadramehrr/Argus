from alembic import context
from backend.app.config import Settings
from backend.app.db import make_engine
from backend.app.feed_models import Alert
from backend.app.polymarket_models import Market  # noqa: F401 - Register table models.

engine = make_engine(Settings().database_url)
metadata = Alert.metadata

if context.is_offline_mode():
    context.configure(url=engine.url, target_metadata=metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=metadata)
        with context.begin_transaction():
            context.run_migrations()
