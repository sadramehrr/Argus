from alembic import context
from backend.app.config import Settings
from backend.app.db import make_engine
from backend.app.feed_models import Alert
from backend.app.polymarket_models import Market  # noqa: F401 - Register table models.

engine = make_engine(Settings().database_url)
metadata = Alert.metadata


def include_name(name, type_, _parent_names):
    # The retired X feature's tables remain in databases that ran revision 0006.
    return type_ != "table" or name not in {"x_accounts", "x_posts"}


if context.is_offline_mode():
    context.configure(url=engine.url, target_metadata=metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine.connect() as connection:
        context.configure(
            connection=connection, target_metadata=metadata, include_name=include_name
        )
        with context.begin_transaction():
            context.run_migrations()
