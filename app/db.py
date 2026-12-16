"""Connection pool and the one place tenant context is set."""
from contextlib import asynccontextmanager
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool


class Db:
    def __init__(self, url: str, max_size: int = 5, timeout: float = 10):
        self.pool = AsyncConnectionPool(url, min_size=1, max_size=max_size, open=False,
                                        kwargs={"row_factory": dict_row}, timeout=timeout)

    async def open(self) -> None:
        await self.pool.open(wait=True, timeout=30)

    async def close(self) -> None:
        await self.pool.close()

    @asynccontextmanager
    async def tx(self, org_id: int | None = None, readonly: bool = False, timeout_ms: int = 5000):
        """One transaction. app.org_id is set with is_local=true so it dies with the transaction
        and can never leak to the next request that reuses the pooled connection."""
        async with self.pool.connection() as conn:
            async with conn.transaction():
                if readonly:
                    await conn.execute("SET TRANSACTION READ ONLY")
                await conn.execute("SELECT set_config('statement_timeout', %s, true)", (str(timeout_ms),))
                if org_id is not None:
                    await conn.execute("SELECT set_config('app.org_id', %s, true)", (str(int(org_id)),))
                yield conn
