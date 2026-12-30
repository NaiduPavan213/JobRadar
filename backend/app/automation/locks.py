from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine


class PostgresAdvisoryLock:
    def __init__(self, engine: AsyncEngine, name: str) -> None:
        self._engine = engine
        self._name = name
        self._connection: AsyncConnection | None = None
        self.acquired = False

    async def try_acquire(self) -> bool:
        if self._connection is not None:
            raise RuntimeError("Advisory lock has already been acquired")
        connection = await self._engine.connect()
        try:
            result = await connection.execute(
                text("SELECT pg_try_advisory_lock(hashtextextended(:name, 0))"),
                {"name": self._name},
            )
            self.acquired = bool(result.scalar_one())
            await connection.commit()
            if not self.acquired:
                await connection.close()
                return False
            self._connection = connection
            return True
        except BaseException:
            await connection.invalidate()
            await connection.close()
            raise

    async def release(self) -> None:
        connection = self._connection
        if connection is None:
            return
        self._connection = None
        try:
            result = await connection.execute(
                text("SELECT pg_advisory_unlock(hashtextextended(:name, 0))"),
                {"name": self._name},
            )
            unlocked = bool(result.scalar_one())
            await connection.commit()
            if not unlocked:
                raise RuntimeError(f"PostgreSQL advisory lock was not held: {self._name}")
        except BaseException:
            await connection.invalidate()
            raise
        finally:
            await connection.close()
