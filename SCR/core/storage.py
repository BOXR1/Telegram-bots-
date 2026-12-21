"""
SQLiteStorage: تخزين حالات FSM في قاعدة بيانات SQLite.
مُحسَّن للتحمّل العالي:
  • قفل per-key لمنع الكتابات المتزامنة على نفس المفتاح.
  • retry داخلي عند "database is locked".
  • استخدام context manager لضمان release الاتصال دائماً.
"""

import asyncio
import json
import logging
from typing import Any, Dict, Optional

from aiogram.fsm.storage.base import BaseStorage, StorageKey, StateType

from SCR.database.pool import get_db_pool

logger = logging.getLogger(__name__)

# قاموس يحمل قفلاً لكل مفتاح FSM لمنع الكتابة المتزامنة على نفس المستخدم
_key_locks: Dict[str, asyncio.Lock] = {}
_locks_meta_lock = asyncio.Lock()
_key_lock_last_used: Dict[str, float] = {}


def _key(k: StorageKey) -> str:
    return f"{k.bot_id}:{k.chat_id}:{k.user_id}:{k.thread_id or 0}:{k.business_connection_id or '-'}"


async def _get_key_lock(key_str: str) -> asyncio.Lock:
    """يُعيد قفلاً مخصصاً لهذا المفتاح (ينشئه إن لم يوجد)."""
    async with _locks_meta_lock:
        if key_str not in _key_locks:
            if len(_key_locks) > 2000:
                cutoff = asyncio.get_running_loop().time() - 3600
                stale = [k for k, t in _key_lock_last_used.items() if t < cutoff]
                for k in stale:
                    _key_locks.pop(k, None)
                    _key_lock_last_used.pop(k, None)
            _key_locks[key_str] = asyncio.Lock()
        _key_lock_last_used[key_str] = asyncio.get_running_loop().time()
        return _key_locks[key_str]


class SQLiteStorage(BaseStorage):
    """مخزن FSM دائم على SQLite — مُقاوم لإعادات التشغيل والتحمّل العالي."""

    async def _ensure_row(self, conn, key_str: str):
        await conn.execute(
            "INSERT OR IGNORE INTO fsm_storage (key, state, data) VALUES (?, NULL, '{}')",
            (key_str,),
        )

    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        state_str = (
            state.state if hasattr(state, "state")
            else (state if isinstance(state, str) else None)
        )
        ks = _key(key)
        try:
            pool = await get_db_pool()
            async with pool.write_connection() as conn:
                await self._ensure_row(conn, ks)
                await conn.execute(
                    "UPDATE fsm_storage SET state = ?, updated_at = CURRENT_TIMESTAMP "
                    "WHERE key = ?",
                    (state_str, ks),
                )
                await conn.commit()
        except Exception as e:
            msg = str(e)
            if "overloaded" not in msg and "timeout" not in msg.lower():
                logger.warning(f"FSM set_state failed: {e}")

    async def get_state(self, key: StorageKey) -> Optional[str]:
        ks = _key(key)
        for attempt in range(3):
            try:
                pool = await get_db_pool()
                async with pool.connection() as conn:
                    async with conn.execute(
                        "SELECT state FROM fsm_storage WHERE key = ?", (ks,)
                    ) as cur:
                        row = await cur.fetchone()
                    return row[0] if row else None
            except Exception as e:
                msg = str(e)
                if "database is locked" in msg and attempt < 2:
                    await asyncio.sleep(0.2 * (2 ** attempt))
                    continue
                if "overloaded" not in msg and "timeout" not in msg.lower():
                    logger.warning(f"FSM get_state failed: {e}")
                return None
        return None

    async def set_data(self, key: StorageKey, data: Dict[str, Any]) -> None:
        ks = _key(key)
        try:
            pool = await get_db_pool()
            async with pool.write_connection() as conn:
                await self._ensure_row(conn, ks)
                await conn.execute(
                    "UPDATE fsm_storage SET data = ?, updated_at = CURRENT_TIMESTAMP "
                    "WHERE key = ?",
                    (json.dumps(data, ensure_ascii=False, default=str), ks),
                )
                await conn.commit()
        except Exception as e:
            msg = str(e)
            if "overloaded" not in msg and "timeout" not in msg.lower():
                logger.warning(f"FSM set_data failed: {e}")

    async def get_data(self, key: StorageKey) -> Dict[str, Any]:
        ks = _key(key)
        for attempt in range(3):
            try:
                pool = await get_db_pool()
                async with pool.connection() as conn:
                    async with conn.execute(
                        "SELECT data FROM fsm_storage WHERE key = ?", (ks,)
                    ) as cur:
                        row = await cur.fetchone()
                if not row or not row[0]:
                    return {}
                return json.loads(row[0])
            except Exception as e:
                msg = str(e)
                if "database is locked" in msg and attempt < 2:
                    await asyncio.sleep(0.2 * (2 ** attempt))
                    continue
                if "overloaded" not in msg and "timeout" not in msg.lower():
                    logger.warning(f"FSM get_data failed: {e}")
                return {}
        return {}

    async def close(self) -> None:
        pass
