"""Database connection. One `transaction()` is one unit of work: it all commits or none does."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings

# Neon's pooler shares database connections between clients. Not caching prepared statements,
# and giving each a unique name, stops one client's statements clashing with another's.
# pool_pre_ping replaces connections that a sleeping database has dropped.
engine = create_async_engine(
    settings.async_database_url,
    pool_pre_ping=True,
    connect_args={
        "statement_cache_size": 0,
        "prepared_statement_name_func": lambda: f"__asyncpg_{uuid4()}__",
    },
)
_new_session = async_sessionmaker(engine, expire_on_commit=False)


@asynccontextmanager
async def transaction() -> AsyncIterator[AsyncSession]:
    """Commit if the block finishes, roll back if it raises."""
    async with _new_session() as db, db.begin():
        yield db
