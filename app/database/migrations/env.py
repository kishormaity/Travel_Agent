from alembic import context
from app.database.engine import engine_for


def migrate(connection):
    context.configure(connection=connection, transactional_ddl=True)
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get("connection")
if connection is not None:
    migrate(connection)
else:
    engine = engine_for()
    try:
        with engine.connect() as conn:
            migrate(conn)
    except Exception:
        raise RuntimeError("Database migration failed") from None
    finally:
        engine.dispose()
