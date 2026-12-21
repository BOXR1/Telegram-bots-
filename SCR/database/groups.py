"""
عمليات المجموعات ونشاط الرسائل في قاعدة البيانات
"""

from typing import Optional

from SCR.database.pool import db_retry, get_db_pool, get_from_cache, set_cache, clear_cache


@db_retry(max_retries=3, base_delay=0.3)
async def save_group(chat_id: int, title: Optional[str] = None, chat_type: Optional[str] = None):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('''
            INSERT INTO groups (chat_id, title, type, last_seen)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(chat_id) DO UPDATE SET
                title = ?,
                type = ?,
                last_seen = CURRENT_TIMESTAMP
        ''', (chat_id, title, chat_type, title, chat_type))
        await conn.commit()
        clear_cache("groups")


async def get_all_groups():
    cache_key = "groups_all"
    cached = get_from_cache(cache_key)
    if cached is not None:
        return cached
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute('SELECT chat_id FROM groups') as cursor:
            rows = await cursor.fetchall()
        result = [row[0] for row in rows]
        set_cache(cache_key, result)
        return result


async def get_groups_count():
    cache_key = "groups_count"
    cached = get_from_cache(cache_key)
    if cached is not None:
        return cached
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute('SELECT COUNT(*) FROM groups') as cursor:
            row = await cursor.fetchone()
        result = row[0] if row else 0
        set_cache(cache_key, result)
        return result


async def get_active_groups_count():
    cache_key = "active_groups_count"
    cached = get_from_cache(cache_key)
    if cached is not None:
        return cached
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute('SELECT COUNT(*) FROM groups') as cursor:
            row = await cursor.fetchone()
        result = row[0] if row else 0
        set_cache(cache_key, result)
        return result


async def delete_group(chat_id: int):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('DELETE FROM groups WHERE chat_id = ?', (chat_id,))
        await conn.commit()
        clear_cache("groups")
        clear_cache("groups_count")
        clear_cache("groups_all")


async def get_group_settings(chat_id: int) -> dict:
    cache_key = f"gs_{chat_id}"
    cached = get_from_cache(cache_key)
    if cached is not None:
        return cached
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute(
            'SELECT welcome_enabled, report_enabled FROM group_settings WHERE chat_id = ?',
            (chat_id,)) as cur:
            row = await cur.fetchone()
        result = {
            "welcome_enabled": row[0] if row else 1,
            "report_enabled": row[1] if row else 1,
        }
        set_cache(cache_key, result)
        return result


@db_retry(max_retries=3, base_delay=0.3)
async def set_group_setting(chat_id: int, key: str, value: int):
    allowed = {"welcome_enabled", "report_enabled"}
    if key not in allowed:
        return
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(f'''
            INSERT INTO group_settings (chat_id, {key}, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(chat_id) DO UPDATE SET
                {key} = ?,
                updated_at = CURRENT_TIMESTAMP
        ''', (chat_id, value, value))
        await conn.commit()
        clear_cache(f"gs_{chat_id}")


@db_retry(max_retries=3, base_delay=0.3)
async def increment_message_count(user_id: int, chat_id: int,
                                   first_name: str = "", username: str = ""):
    from datetime import date as _date
    today = str(_date.today())
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('''
            INSERT INTO message_activity (user_id, chat_id, date, count, first_name, username)
            VALUES (?, ?, ?, 1, ?, ?)
            ON CONFLICT(user_id, chat_id, date) DO UPDATE SET
                count      = count + 1,
                first_name = ?,
                username   = ?
        ''', (user_id, chat_id, today, first_name, username, first_name, username))
        await conn.commit()


async def get_daily_activity(chat_id: int, day: str) -> list:
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute('''
            SELECT user_id, first_name, username, count
            FROM message_activity
            WHERE chat_id = ? AND date = ?
            ORDER BY count DESC
        ''', (chat_id, day)) as cur:
            rows = await cur.fetchall()
        return [{"user_id": r[0], "first_name": r[1],
                 "username": r[2], "count": r[3]} for r in rows]


async def get_all_report_groups() -> list:
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute('''
            SELECT g.chat_id FROM groups g
            LEFT JOIN group_settings gs ON gs.chat_id = g.chat_id
            WHERE COALESCE(gs.report_enabled, 1) = 1
        ''') as cur:
            rows = await cur.fetchall()
        return [r[0] for r in rows]


async def cleanup_old_activity(days: int = 7):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('''
            DELETE FROM message_activity
            WHERE date < date('now', ?)
        ''', (f"-{days} days",))
        await conn.commit()
