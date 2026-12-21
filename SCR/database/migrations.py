"""
نظام ترحيلات (migrations) خفيف لقاعدة البيانات.
يضمن تطبيق التغييرات على المخطّط بشكل تدريجي وآمن.
"""
import logging
from typing import Callable, List, Tuple

from SCR.database.pool import get_db_pool

logger = logging.getLogger(__name__)


_MIGRATIONS: List[Tuple[int, str, Callable]] = []


def register(version: int, name: str):
    """ديكوريتور لتسجيل ترحيل جديد."""
    def _wrap(fn):
        _MIGRATIONS.append((version, name, fn))
        return fn
    return _wrap


async def _ensure_table(conn):
    await conn.execute('''
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version    INTEGER PRIMARY KEY,
            name       TEXT NOT NULL,
            applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    await conn.commit()


async def run_migrations():
    """يطبّق جميع الترحيلات غير المنفّذة بالترتيب."""
    from SCR.database import migrations_data  # noqa

    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await _ensure_table(conn)
        cur = await conn.execute("SELECT version FROM schema_migrations")
        applied = {r[0] for r in await cur.fetchall()}

        ordered = sorted(_MIGRATIONS, key=lambda x: x[0])
        for version, name, fn in ordered:
            if version in applied:
                continue
            logger.info(f"⚙️  تطبيق ترحيل #{version}: {name}")
            try:
                await fn(conn)
                await conn.execute(
                    "INSERT INTO schema_migrations (version, name) VALUES (?, ?)",
                    (version, name),
                )
                await conn.commit()
                logger.info(f"✅ ترحيل #{version} تمّ")
            except Exception as e:
                logger.error(f"❌ فشل ترحيل #{version} ({name}): {e}", exc_info=True)
                raise
