"""Container-local health probes; never contact real providers or Telegram."""
import asyncio
import sys
from pathlib import Path

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory

from .runtime import resources


async def check(role):
    store, redis, streams, _ = resources()
    try:
        async with asyncio.timeout(8):
            await redis.ping()
            if role == "migrate":
                config = Config("checker/stack/alembic.ini")
                expected = set(ScriptDirectory.from_config(config).get_heads())
                async with store.engine.connect() as conn:
                    actual = await conn.run_sync(
                        lambda sync: set(MigrationContext.configure(sync).get_current_heads())
                    )
                if actual != expected:
                    raise RuntimeError("migration pending")
                return

            args = Path("/proc/1/cmdline").read_bytes().split(b"\0")
            if b"checker.stack.runtime" not in args or role.encode() not in args:
                raise RuntimeError("runtime process absent")
            await store.settings()
            if role == "worker":
                # Single worker container, two async workers, TTL 15 seconds.
                active = sum([1 async for _ in redis.scan_iter(match=streams.prefix + ":heartbeat:*")])
                if active < 2:
                    raise RuntimeError("worker heartbeat missing")
    finally:
        await redis.aclose()
        await store.close()


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in {"worker", "bot", "monitor", "migrate"}:
        sys.exit("invalid probe role")
    try:
        asyncio.run(check(sys.argv[1]))
    except Exception as exc:
        # Never print a DB URL, token or secret.
        sys.exit("health probe failed: " + type(exc).__name__)
