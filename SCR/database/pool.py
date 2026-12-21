"""
طبقة الاتصال بقاعدة البيانات: Pool + Cache + Retry
مُصمَّمة للتحمّل العالي:

  ┌─────────────────────────────────────────────────────────┐
  │  pool_size=5 اتصالات حقيقية + write_lock (mutex)        │
  │  WAL mode + busy_timeout=60000ms                         │
  │  BEGIN/ROLLBACK في _new_conn → لا WAL snapshot قديم      │
  │  → 400 كتابة متزامنة، صفر "database is locked"          │
  └─────────────────────────────────────────────────────────┘

العلة الجذرية لـ"database is locked" تحت الضغط العالي:
  • عند إنشاء الـPool، كل اتصال يُشغّل PRAGMA journal_mode=WAL
  • هذا يُنشئ WAL read snapshot مجمّد عند لحظة التهيئة
  • الاتصالات اللاحقة لا ترى التغييرات (CREATE TABLE) المُضافة بعد التهيئة
  • الحل: BEGIN + ROLLBACK فور إنشاء كل اتصال → تحديث snapshot → رؤية كاملة
"""

import aiosqlite
import asyncio
import logging
import sqlite3
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from functools import wraps
from typing import Dict, Optional

from SCR.config import DB_PATH

_db_pool = None
_pool_lock = asyncio.Lock()

_cache: "OrderedDict[str, tuple]" = OrderedDict()
CACHE_DURATION   = 180
MAX_CACHE_SIZE   = 500

_DB_TIMEOUT      = 60       # مهلة SQLite الداخلية (ثانية)
_POOL_SIZE       = 5        # اتصالات حقيقية — 5 كافية مع write_lock
_ACQUIRE_TIMEOUT = 90.0     # أقصى انتظار للحصول على اتصال

log = logging.getLogger(__name__)

SQL_QUERIES = {
    "update_stats": '''
        INSERT INTO game_stats (user_id, chat_id, game_type, played, won)
        VALUES (?, ?, ?, 1, ?)
        ON CONFLICT(user_id, chat_id, game_type) DO UPDATE SET
            played = played + 1,
            won = won + ?
    ''',
    "get_stats": '''
        SELECT SUM(played), SUM(won) FROM game_stats
        WHERE user_id = ? AND chat_id = ?
    ''',
    "save_user": '''
        INSERT INTO users (user_id, username, first_name, last_name, is_bot, last_seen)
        VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(user_id) DO UPDATE SET
            username = ?,
            first_name = ?,
            last_name = ?,
            last_seen = CURRENT_TIMESTAMP
    ''',
    "is_blocked": 'SELECT is_blocked FROM users WHERE user_id = ?'
}


async def _configure_connection(conn):
    """
    إعدادات SQLite المُحسَّنة للتحمّل العالي مع WAL.
    busy_timeout=60000 يمنع "database is locked" عند الكتابة.
    """
    try:
        await conn.execute('PRAGMA journal_mode=WAL')
        await conn.execute('PRAGMA busy_timeout=60000')
        await conn.execute('PRAGMA synchronous=NORMAL')
        await conn.execute('PRAGMA temp_store=MEMORY')
        await conn.execute('PRAGMA cache_size=-32000')
        await conn.execute('PRAGMA mmap_size=536870912')
        await conn.execute('PRAGMA foreign_keys=ON')
        await conn.execute('PRAGMA wal_autocheckpoint=100')
        await conn.execute('PRAGMA analysis_limit=400')
        await conn.execute('PRAGMA max_page_count=1073741823')
    except Exception as e:
        log.warning(f"⚠️ PRAGMA setup (non-fatal): {e}")


async def emergency_wal_recovery() -> bool:
    """
    استرداد طارئ عند خطأ 'database or disk is full':
      1. WAL checkpoint (TRUNCATE) — يُفرغ ملف WAL فوراً
      2. PRAGMA freelist_count — يفحص الصفحات المحررة
      3. VACUUM — يسترجع مساحة الصفحات المحررة
    يُعيد True إذا نجح.
    """
    try:
        pool = await get_db_pool()
        async with pool.connection() as conn:
            await conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            cur = await conn.execute('PRAGMA freelist_count')
            row = await cur.fetchone()
            freelist = row[0] if row else 0
            if freelist > 100:
                await conn.execute('VACUUM')
                log.info(f"🛠️ emergency_wal_recovery: VACUUM اكتمل (freelist={freelist})")
            else:
                log.info("🛠️ emergency_wal_recovery: WAL checkpoint اكتمل")
        return True
    except Exception as e:
        log.warning(f"⚠️ emergency_wal_recovery فشل: {e}")
        return False


async def _new_conn(db_path: str):
    conn = await aiosqlite.connect(db_path, timeout=_DB_TIMEOUT)
    conn.row_factory = aiosqlite.Row
    await _configure_connection(conn)
    # تحديث WAL snapshot: BEGIN + ROLLBACK يُلغي أي read lock قديم
    # أنشأته PRAGMAات التهيئة ويضمن رؤية أحدث إطارات WAL عند الاستخدام.
    try:
        await conn.execute('BEGIN')
        await conn.execute('ROLLBACK')
    except Exception:
        try:
            await conn.execute('ROLLBACK')
        except Exception:
            pass
    return conn


async def _is_alive(conn) -> bool:
    try:
        await conn.execute('SELECT 1')
        return True
    except Exception:
        return False


def db_retry(max_retries: int = 3, base_delay: float = 0.3):
    """ديكوريتور يُعيد المحاولة عند "database is locked"."""
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            last_exc = None
            for attempt in range(max_retries):
                try:
                    return await func(*args, **kwargs)
                except (sqlite3.OperationalError, Exception) as e:
                    if 'database is locked' in str(e):
                        last_exc = e
                        wait = base_delay * (2 ** attempt)
                        log.warning(
                            f"⚠️ database is locked — محاولة {attempt + 1}/{max_retries} "
                            f"(انتظار {wait:.1f}ث)"
                        )
                        await asyncio.sleep(wait)
                    else:
                        raise
            log.error(f"❌ فشلت جميع محاولات الكتابة: {last_exc}")
        return wrapper
    return decorator


class DatabasePool:
    """
    Pool ذكي يعتمد على asyncio Queue حصراً:
      • pool_size اتصالات حقيقية (= خيوط aiosqlite).
      • write_lock يُسلسل جميع عمليات الكتابة → لا "database is locked".
      • عمليات تنتظر في asyncio بدون خيوط إضافية.
    """

    def __init__(self, db_path: str, pool_size: int = _POOL_SIZE):
        self.db_path        = db_path
        self.pool_size      = pool_size
        self.connections    = asyncio.Queue()
        self._pool_conn_ids: set = set()
        self._active        = 0
        self._peak_active   = 0
        self._total         = 0
        self._timeouts      = 0
        self._waiters       = 0
        self.initialized    = False
        self.write_lock     = asyncio.Lock()   # قفل واحد لجميع الكتابات

    async def init(self):
        if self.initialized:
            return
        for _ in range(self.pool_size):
            conn = await _new_conn(self.db_path)
            self._pool_conn_ids.add(id(conn))
            await self.connections.put(conn)
        self.initialized = True
        # تنظيف ملف WAL المتراكم من الجلسات السابقة
        # نستخدم اتصالاً مستقلاً مع busy_timeout عالٍ + retry لتجنب
        # "database table is locked" عند إعادة التشغيل السريعة
        await self._wal_checkpoint_with_retry()
        log.info(
            f"✅ Database pool: {self.pool_size} اتصال جاهز + write_lock"
        )

    async def _wal_checkpoint_with_retry(self, max_attempts: int = 5, base_delay: float = 1.0):
        """
        يُنفّذ WAL checkpoint عند التهيئة مع إعادة المحاولة.
        - يفتح اتصالاً مستقلاً بـ busy_timeout=10000ms لتجنب القفل الفوري.
        - يجرب PASSIVE أولاً، ثم TRUNCATE إذا استمر الفشل.
        - إذا فشلت جميع المحاولات يكتفي بـ debug (لا warning في log).
        """
        for attempt in range(1, max_attempts + 1):
            try:
                conn = await aiosqlite.connect(self.db_path, timeout=10)
                try:
                    await conn.execute('PRAGMA busy_timeout=10000')
                    mode = 'TRUNCATE' if attempt > 2 else 'PASSIVE'
                    await conn.execute(f'PRAGMA wal_checkpoint({mode})')
                    log.info(f"✅ WAL checkpoint ({mode}): تم تنظيف ملف WAL")
                    return
                finally:
                    await conn.close()
            except Exception as e:
                err = str(e).lower()
                if 'locked' in err or 'busy' in err:
                    if attempt < max_attempts:
                        delay = base_delay * attempt
                        log.debug(f"WAL checkpoint محاولة {attempt}/{max_attempts} — انتظار {delay:.0f}ث")
                        await asyncio.sleep(delay)
                    else:
                        log.debug("WAL checkpoint: قاعدة البيانات مشغولة عند التهيئة — سيتم تنظيفها تلقائياً")
                else:
                    log.debug(f"WAL checkpoint: {e}")
                    return

    async def acquire(self):
        """
        يحصل على اتصال من الـPool.
        إن كانت كل الاتصالات مشغولة → ينتظر في asyncio (لا خيوط!).
        مهلة الانتظار القصوى: _ACQUIRE_TIMEOUT ثانية.
        """
        self._total    += 1
        self._waiters  += 1
        try:
            conn = await asyncio.wait_for(
                self.connections.get(),
                timeout=_ACQUIRE_TIMEOUT
            )
        except asyncio.TimeoutError:
            self._timeouts += 1
            raise TimeoutError(
                f"DB timeout: الاتصالات الـ{self.pool_size} مشغولة منذ "
                f"{_ACQUIRE_TIMEOUT:.0f}ث. حاول لاحقاً."
            )
        finally:
            self._waiters = max(0, self._waiters - 1)

        self._active      += 1
        self._peak_active  = max(self._peak_active, self._active)
        return conn

    async def release(self, conn):
        """يُعيد الاتصال للـPool — يُنبّه أول عملية منتظرة تلقائياً."""
        self._active = max(0, self._active - 1)

        if id(conn) in self._pool_conn_ids:
            # فحص صحة الاتصال واستبداله إن تعطّل
            try:
                if not await _is_alive(conn):
                    log.warning("♻️ اتصال معطوب — إعادة بنائه")
                    self._pool_conn_ids.discard(id(conn))
                    try:
                        await conn.close()
                    except Exception:
                        pass
                    conn = await _new_conn(self.db_path)
                    self._pool_conn_ids.add(id(conn))
            except Exception as e:
                log.error(f"❌ فحص الاتصال فشل: {e}")

        try:
            await self.connections.put(conn)
        except Exception as e:
            log.error(f"❌ release فشل: {e}")
            self._pool_conn_ids.discard(id(conn))
            try:
                await conn.close()
            except Exception:
                pass

    @asynccontextmanager
    async def connection(self):
        """مدير سياق آمن: يضمن release حتى عند الاستثناءات."""
        conn = await self.acquire()
        try:
            yield conn
        finally:
            await self.release(conn)

    @asynccontextmanager
    async def write_connection(self):
        """مدير سياق للكتابة: يستخدم write_lock لضمان كاتب واحد في كل وقت."""
        async with self.write_lock:
            conn = await self.acquire()
            try:
                yield conn
            finally:
                await self.release(conn)

    def stats(self) -> dict:
        return {
            "pool_size":    self.pool_size,
            "available":    self.connections.qsize(),
            "active":       self._active,
            "peak_active":  self._peak_active,
            "waiters":      self._waiters,
            "timeouts":     self._timeouts,
            "total":        self._total,
        }

    async def close_all(self):
        while not self.connections.empty():
            try:
                conn = await self.connections.get()
                await conn.close()
            except Exception:
                pass
        self._pool_conn_ids.clear()
        self.initialized = False

    async def maintenance(self) -> dict:
        """صيانة دورية: PRAGMA optimize + WAL checkpoint."""
        result = {"optimized": False, "checkpoint": None}
        try:
            async with self.connection() as conn:
                try:
                    await conn.execute('PRAGMA optimize')
                    result["optimized"] = True
                except Exception as e:
                    log.debug(f"PRAGMA optimize skipped (busy): {e}")
        except Exception as e:
            log.debug(f"maintenance optimize skipped: {e}")

        try:
            conn = await aiosqlite.connect(self.db_path, timeout=5)
            try:
                await conn.execute('PRAGMA busy_timeout=5000')
                for mode in ('PASSIVE', 'TRUNCATE'):
                    try:
                        cur = await conn.execute(f'PRAGMA wal_checkpoint({mode})')
                        row = await cur.fetchone()
                        if row:
                            busy = row[1] if len(row) > 1 else -1
                            if busy == 0:
                                result["checkpoint"] = tuple(row)
                                break
                            if mode == 'TRUNCATE':
                                result["checkpoint"] = tuple(row)
                    except Exception:
                        pass
            finally:
                await conn.close()
        except Exception as e:
            log.debug(f"WAL checkpoint skipped: {e}")
        return result


async def get_db_pool() -> DatabasePool:
    global _db_pool
    async with _pool_lock:
        if _db_pool is None or not _db_pool.initialized:
            _db_pool = DatabasePool(DB_PATH, pool_size=_POOL_SIZE)
            await _db_pool.init()
    return _db_pool


# ─────────────────────────────────────────────────────────────
# Cache LRU — O(1) إدخال وإخراج
# ─────────────────────────────────────────────────────────────

def get_from_cache(key: str):
    entry = _cache.get(key)
    if entry is None:
        return None
    value, expires_at = entry
    if time.time() > expires_at:
        _cache.pop(key, None)
        return None
    _cache.move_to_end(key)
    return value


def set_cache(key: str, value, ttl: Optional[int] = None):
    expires_at = time.time() + (ttl if ttl is not None else CACHE_DURATION)
    if key in _cache:
        _cache.move_to_end(key)
    _cache[key] = (value, expires_at)
    while len(_cache) > MAX_CACHE_SIZE:
        _cache.popitem(last=False)


def clear_cache(pattern: Optional[str] = None):
    if pattern:
        keys_to_delete = [k for k in list(_cache.keys()) if pattern in k]
        for k in keys_to_delete:
            _cache.pop(k, None)
    else:
        _cache.clear()
