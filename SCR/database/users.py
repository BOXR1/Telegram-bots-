"""
عمليات المستخدمين في قاعدة البيانات
"""

from typing import Dict, Optional

from SCR.database.pool import db_retry, get_db_pool, get_from_cache, set_cache, clear_cache


@db_retry(max_retries=3, base_delay=0.3)
async def save_user(user_id: int, username: Optional[str] = None,
                    first_name: Optional[str] = None, last_name: Optional[str] = None,
                    is_bot: bool = False):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('''
            INSERT INTO users (user_id, username, first_name, last_name, is_bot, last_seen)
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id) DO UPDATE SET
                username = ?,
                first_name = ?,
                last_name = ?,
                last_seen = CURRENT_TIMESTAMP
        ''', (user_id, username, first_name, last_name, 1 if is_bot else 0,
              username, first_name, last_name))
        # زامن الاسم في global_leaderboard إذا كان للمستخدم سجل هناك
        if first_name and first_name != 'مستخدم':
            await conn.execute('''
                UPDATE global_leaderboard
                SET first_name = ?, username = ?
                WHERE user_id = ?
            ''', (first_name, username, user_id))
        elif username:
            await conn.execute('''
                UPDATE global_leaderboard
                SET username = ?
                WHERE user_id = ? AND (first_name IS NULL OR first_name = 'مستخدم')
            ''', (username, user_id))
        await conn.commit()
        clear_cache("users")
        clear_cache("leaderboard_")


async def get_all_users():
    cache_key = "users_all"
    cached = get_from_cache(cache_key)
    if cached is not None:
        return cached
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        # لا نرسل للمستخدمين الذين حظروا البوت أو تم تعطيل حساباتهم سابقاً.
        # إبقاؤهم ضمن قائمة البث كان يسبب آلاف المحاولات الفاشلة في كل بث.
        async with conn.execute(
            'SELECT user_id FROM users WHERE is_bot = 0 AND is_blocked = 0'
        ) as cursor:
            rows = await cursor.fetchall()
        result = [row[0] for row in rows]
        set_cache(cache_key, result)
        return result


async def get_users_count(active_only: bool = True):
    cache_key = f"users_count_active_{active_only}"
    cached = get_from_cache(cache_key)
    if cached is not None:
        return cached
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        if active_only:
            query = 'SELECT COUNT(*) FROM users WHERE is_bot = 0 AND is_blocked = 0'
        else:
            query = 'SELECT COUNT(*) FROM users WHERE is_bot = 0'
        async with conn.execute(query) as cursor:
            row = await cursor.fetchone()
        result = row[0] if row else 0
        set_cache(cache_key, result)
        return result


async def delete_user(user_id: int):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('DELETE FROM users WHERE user_id = ?', (user_id,))
        await conn.commit()
        clear_cache("users")
        clear_cache("users_count")
        clear_cache("users_all")


async def mark_user_blocked(user_id: int, is_blocked: bool = True):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            'UPDATE users SET is_blocked = ? WHERE user_id = ?',
            (1 if is_blocked else 0, user_id))
        await conn.commit()
        clear_cache(f"user_{user_id}")
        clear_cache(f"user_blocked_{user_id}")
        clear_cache("blocked_count")
        clear_cache("users_count")


@db_retry(max_retries=3, base_delay=0.3)
async def is_user_blocked(user_id: int) -> bool:
    cache_key = f"user_blocked_{user_id}"
    cached = get_from_cache(cache_key)
    if cached is not None:
        return cached
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute(
                'SELECT is_blocked FROM users WHERE user_id = ?', (user_id,)) as cursor:
            row = await cursor.fetchone()
        result = bool(row[0]) if row else False
        set_cache(cache_key, result)
        return result


async def get_blocked_users_count():
    cache_key = "blocked_count"
    cached = get_from_cache(cache_key)
    if cached is not None:
        return cached
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute('SELECT COUNT(*) FROM users WHERE is_blocked = 1') as cursor:
            row = await cursor.fetchone()
        result = row[0] if row else 0
        set_cache(cache_key, result)
        return result


@db_retry(max_retries=3, base_delay=0.3)
async def get_user_info(user_id: int) -> Optional[Dict]:
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute('''
            SELECT user_id, username, first_name, last_name
            FROM users WHERE user_id = ?
        ''', (user_id,)) as cursor:
            row = await cursor.fetchone()
        if row:
            return {
                'user_id': row[0],
                'username': row[1],
                'first_name': row[2] or 'مستخدم',
                'last_name': row[3]
            }
        return None


async def get_user_by_username(username: str) -> Optional[Dict]:
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute('''
            SELECT user_id, username, first_name, last_name
            FROM users WHERE username = ?
        ''', (username,)) as cursor:
            row = await cursor.fetchone()
        if row:
            return {
                'user_id': row[0],
                'username': row[1],
                'first_name': row[2] or 'مستخدم',
                'last_name': row[3]
            }
        return None
