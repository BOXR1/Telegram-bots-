"""
إعدادات الاشتراك الإجباري الديناميكية — قاعدة البيانات
يتيح للمالك تغيير قناة الاشتراك الإجباري من لوحة التحكم دون إعادة تشغيل البوت.
"""

from SCR.database.pool import get_db_pool, get_from_cache, set_cache, clear_cache

_TABLE_READY = False


async def _ensure_table():
    global _TABLE_READY
    if _TABLE_READY:
        return
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS bot_settings (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        await conn.commit()
    _TABLE_READY = True


async def get_force_sub_channel() -> str | None:
    """يجلب قناة الاشتراك الإجباري من قاعدة البيانات (أو None إذا لم تُضبط)."""
    cache_key = "force_sub_channel"
    cached = get_from_cache(cache_key)
    if cached is not None:
        return None if cached == "__none__" else cached
    await _ensure_table()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute(
            "SELECT value FROM bot_settings WHERE key = 'force_sub_channel'"
        )
        row = await cur.fetchone()
    result = row[0] if row else None
    set_cache(cache_key, result if result is not None else "__none__", ttl=60)
    return result


async def set_force_sub_channel(channel: str):
    """يحفظ قناة الاشتراك الإجباري في قاعدة البيانات."""
    await _ensure_table()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            "INSERT OR REPLACE INTO bot_settings (key, value) VALUES ('force_sub_channel', ?)",
            (channel,)
        )
        await conn.commit()
    clear_cache("force_sub_channel")


async def clear_force_sub_channel():
    """يحذف إعداد قناة الاشتراك الإجباري (الرجوع للافتراضي من config)."""
    await _ensure_table()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            "DELETE FROM bot_settings WHERE key = 'force_sub_channel'"
        )
        await conn.commit()
    clear_cache("force_sub_channel")


# ══════════════════════════════════════════════
# تفعيل / تعطيل الاشتراك الإجباري ديناميكياً
# ══════════════════════════════════════════════

async def get_force_sub_enabled() -> bool | None:
    """
    يجلب حالة الاشتراك الإجباري من قاعدة البيانات.
    • True  → مفعّل (مضبوط من لوحة التحكم)
    • False → معطّل (مضبوط من لوحة التحكم)
    • None  → لم يُضبط بعد (استخدم الافتراضي من config.py)
    """
    cache_key = "force_sub_enabled"
    cached = get_from_cache(cache_key)
    if cached is not None:
        if cached == "__none__":
            return None
        return cached == "1"
    await _ensure_table()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute(
            "SELECT value FROM bot_settings WHERE key = 'force_sub_enabled'"
        )
        row = await cur.fetchone()
    result = row[0] if row else None
    set_cache(cache_key, result if result is not None else "__none__", ttl=30)
    return None if result is None else (result == "1")


async def set_force_sub_enabled(enabled: bool):
    """يحفظ حالة الاشتراك الإجباري في قاعدة البيانات ويمسح الكاش."""
    await _ensure_table()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            "INSERT OR REPLACE INTO bot_settings (key, value) VALUES ('force_sub_enabled', ?)",
            ("1" if enabled else "0",)
        )
        await conn.commit()
    clear_cache("force_sub_enabled")
