"""Alembic online runner. No application startup or implicit create_all."""

from alembic import context
from sqlalchemy import create_engine, pool

from config import Config, database_uri
from models import db

engine = create_engine(
    database_uri(Config.SQLALCHEMY_DATABASE_URI, neon_direct=True),
    poolclass=pool.NullPool,
)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=db.metadata)
    with context.begin_transaction():
        if connection.dialect.name == "postgresql":
            connection.exec_driver_sql("SELECT pg_advisory_xact_lock(37126291)")
        context.run_migrations()
