"""عدّادات metrics بسيطة للمراقبة (في الذاكرة + flush دوري لـDB)."""
import asyncio
import time
from collections import defaultdict
from typing import Dict

_counters: Dict[str, int] = defaultdict(int)
_gauges: Dict[str, float] = {}
_started_at = time.time()
_lock = asyncio.Lock()


def incr(name: str, n: int = 1):
    _counters[name] += n


def gauge(name: str, value: float):
    _gauges[name] = value


def snapshot() -> dict:
    return {
        "uptime_sec": int(time.time() - _started_at),
        "counters": dict(_counters),
        "gauges": dict(_gauges),
    }


async def flush_to_db():
    """يحفظ العدّادات في metrics_counters لتجميع طويل المدى."""
    if not _counters:
        return
    try:
        from SCR.database.pool import get_db_pool
        pool = await get_db_pool()
        async with _lock:
            items = list(_counters.items())
            if not items:
                return
        async with pool.write_connection() as conn:
            for name, value in items:
                await conn.execute(
                    """INSERT INTO metrics_counters (name, value, updated_at)
                       VALUES (?, ?, CURRENT_TIMESTAMP)
                       ON CONFLICT(name) DO UPDATE SET
                         value = value + excluded.value,
                         updated_at = CURRENT_TIMESTAMP""",
                    (name, value),
                )
            await conn.commit()
        async with _lock:
            for name, _ in items:
                _counters.pop(name, None)
    except Exception:
        pass


async def reset_counters():
    async with _lock:
        _counters.clear()
        _gauges.clear()


async def snapshot_and_reset() -> dict:
    async with _lock:
        data = {"counters": dict(_counters), "gauges": dict(_gauges)}
        _counters.clear()
        _gauges.clear()
        return data
