"""
عمليات قاعدة البيانات لإدارة قنوات المستخدمين.
"""
import logging
from typing import Optional

from SCR.database.pool import db_retry, get_db_pool, get_from_cache, set_cache, clear_cache

logger = logging.getLogger(__name__)


@db_retry(max_retries=3, base_delay=0.3)
async def link_channel(user_id: int, channel_id: int, title: str, username: Optional[str] = None):
    """ربط قناة بمستخدم."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('''
            INSERT INTO user_channels (user_id, channel_id, title, username, linked_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(channel_id) DO UPDATE SET
                user_id  = ?,
                title    = ?,
                username = ?,
                linked_at = CURRENT_TIMESTAMP
        ''', (user_id, channel_id, title, username, user_id, title, username))
        await conn.commit()
        clear_cache(f"uch_{user_id}")
        clear_cache(f"ch_{channel_id}")


async def get_user_channels(user_id: int) -> list:
    """جلب كل القنوات المربوطة بمستخدم."""
    cache_key = f"uch_{user_id}"
    cached = get_from_cache(cache_key)
    if cached is not None:
        return cached
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute(
            '''SELECT channel_id, title, username, kick_leavers, linked_at,
                      COALESCE(kicked_count, 0), COALESCE(forward_confess, 0)
               FROM user_channels WHERE user_id = ? ORDER BY linked_at DESC''',
            (user_id,)
        ) as cur:
            rows = await cur.fetchall()
    result = [
        {
            "channel_id": r[0],
            "title": r[1],
            "username": r[2],
            "kick_leavers": bool(r[3]),
            "linked_at": r[4],
            "kicked_count": r[5],
            "forward_confess": bool(r[6]),
        }
        for r in rows
    ]
    set_cache(cache_key, result, ttl=30)
    return result


async def get_channels_count() -> int:
    """عدد القنوات المرتبطة بالبوت من جميع المستخدمين."""
    cache_key = "channels_count"
    cached = get_from_cache(cache_key)
    if cached is not None:
        return cached
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute(
            "SELECT COUNT(*) FROM user_channels"
        ) as cur:
            row = await cur.fetchone()
    result = int(row[0]) if row else 0
    set_cache(cache_key, result, ttl=30)
    return result


async def get_channel_info(channel_id: int) -> Optional[dict]:
    """جلب معلومات قناة واحدة."""
    cache_key = f"ch_{channel_id}"
    cached = get_from_cache(cache_key)
    if cached is not None:
        return cached
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute(
            '''SELECT user_id, channel_id, title, username, kick_leavers, linked_at,
                      COALESCE(kicked_count, 0), COALESCE(forward_confess, 0),
                      COALESCE(welcome_msg, ''), COALESCE(welcome_enabled, 0),
                      COALESCE(farewell_msg, ''), COALESCE(farewell_enabled, 0),
                      COALESCE(notify_milestone, 0), COALESCE(weekly_report, 0),
                      COALESCE(scheduled_msg, ''), COALESCE(scheduled_interval, 'daily'),
                      COALESCE(scheduled_enabled, 0), COALESCE(scheduled_last_sent, ''),
                      COALESCE(scheduled_time, '09:00')
               FROM user_channels WHERE channel_id = ?''',
            (channel_id,)
        ) as cur:
            row = await cur.fetchone()
    if not row:
        return None
    result = {
        "user_id": row[0],
        "channel_id": row[1],
        "title": row[2],
        "username": row[3],
        "kick_leavers": bool(row[4]),
        "linked_at": row[5],
        "kicked_count": row[6],
        "forward_confess": bool(row[7]),
        "welcome_msg": row[8] or "",
        "welcome_enabled": bool(row[9]),
        "farewell_msg": row[10] or "",
        "farewell_enabled": bool(row[11]),
        "notify_milestone": row[12] or 0,
        "weekly_report": bool(row[13]),
        "scheduled_msg": row[14] or "",
        "scheduled_interval": row[15] or "daily",
        "scheduled_enabled": bool(row[16]),
        "scheduled_last_sent": row[17] or "",
        "scheduled_time": row[18] or "09:00",
    }
    set_cache(cache_key, result, ttl=30)
    return result


async def get_channel_owner(channel_id: int) -> Optional[int]:
    """جلب معرف مالك القناة."""
    info = await get_channel_info(channel_id)
    return info["user_id"] if info else None


@db_retry(max_retries=3, base_delay=0.3)
async def set_kick_leavers(channel_id: int, enabled: bool):
    """تفعيل أو إيقاف خاصية طرد المغادرين."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            'UPDATE user_channels SET kick_leavers = ? WHERE channel_id = ?',
            (int(enabled), channel_id)
        )
        await conn.commit()
        clear_cache(f"ch_{channel_id}")
        row = await (await conn.execute(
            'SELECT user_id FROM user_channels WHERE channel_id = ?', (channel_id,)
        )).fetchone()
        if row:
            clear_cache(f"uch_{row[0]}")


@db_retry(max_retries=3, base_delay=0.3)
async def unlink_channel(user_id: int, channel_id: int):
    """إلغاء ربط قناة بمستخدم."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            'DELETE FROM user_channels WHERE user_id = ? AND channel_id = ?',
            (user_id, channel_id)
        )
        await conn.commit()
        clear_cache(f"uch_{user_id}")
        clear_cache(f"ch_{channel_id}")


@db_retry(max_retries=3, base_delay=0.3)
async def set_forward_confess(channel_id: int, enabled: bool):
    """تفعيل أو إيقاف تحويل الاعترافات للقناة."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            'UPDATE user_channels SET forward_confess = ? WHERE channel_id = ?',
            (int(enabled), channel_id)
        )
        await conn.commit()
        clear_cache(f"ch_{channel_id}")
        row = await (await conn.execute(
            'SELECT user_id FROM user_channels WHERE channel_id = ?', (channel_id,)
        )).fetchone()
        if row:
            clear_cache(f"uch_{row[0]}")


async def get_channels_with_forward_confess(owner_user_id: int) -> list:
    """جلب قنوات المستخدم التي تحويل الاعترافات مفعّل فيها."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute(
            'SELECT channel_id FROM user_channels WHERE user_id = ? AND forward_confess = 1',
            (owner_user_id,)
        ) as cur:
            rows = await cur.fetchall()
    return [r[0] for r in rows]


@db_retry(max_retries=3, base_delay=0.3)
async def increment_kicked_count(channel_id: int):
    """زيادة عداد المطرودين لقناة معينة بمقدار واحد."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            'UPDATE user_channels SET kicked_count = COALESCE(kicked_count, 0) + 1 WHERE channel_id = ?',
            (channel_id,)
        )
        await conn.commit()
        clear_cache(f"ch_{channel_id}")


DEFAULT_CONFESS_POST_TEXT = (
    "💌 <b>صارحني!</b>\n\n"
    "<blockquote>هل لديك شيء تريد قوله بشكل مجهول؟\n"
    "أرسل لي اعترافك أو سؤالك أو رأيك دون أن يعرف أحد هويتك! 🤫\n\n"
    "👇 <b>اضغط الزر أدناه وأرسل رسالتك الآن</b></blockquote>"
)


@db_retry(max_retries=3, base_delay=0.3)
async def set_confess_post_text(channel_id: int, text: str):
    """حفظ نص منشور صارحني المخصص للقناة."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        try:
            await conn.execute(
                'ALTER TABLE user_channels ADD COLUMN confess_post_text TEXT'
            )
        except Exception:
            pass
        await conn.execute(
            'UPDATE user_channels SET confess_post_text = ? WHERE channel_id = ?',
            (text, channel_id)
        )
        await conn.commit()
        clear_cache(f"ch_{channel_id}")


async def get_confess_post_text(channel_id: int) -> str:
    """جلب نص منشور صارحني المخصص، أو النص الافتراضي."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        try:
            await conn.execute(
                'ALTER TABLE user_channels ADD COLUMN confess_post_text TEXT'
            )
            await conn.commit()
        except Exception:
            pass
        cur = await conn.execute(
            'SELECT confess_post_text FROM user_channels WHERE channel_id = ?',
            (channel_id,)
        )
        row = await cur.fetchone()
    if row and row[0]:
        return row[0]
    return DEFAULT_CONFESS_POST_TEXT


async def get_user_confess_post_text(user_id: int) -> str:
    """جلب النص المخصص لمنشور صارحني للمستخدم من أول قناة لها نص مخصص، أو الافتراضي."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        try:
            await conn.execute('ALTER TABLE user_channels ADD COLUMN confess_post_text TEXT')
            await conn.commit()
        except Exception:
            pass
        cur = await conn.execute(
            '''SELECT confess_post_text FROM user_channels
               WHERE user_id = ? AND confess_post_text IS NOT NULL
               ORDER BY linked_at DESC LIMIT 1''',
            (user_id,)
        )
        row = await cur.fetchone()
    if row and row[0]:
        return row[0]
    return DEFAULT_CONFESS_POST_TEXT


async def get_kick_leavers_channels() -> list:
    """جلب جميع القنوات التي تفعّل طرد المغادرين."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute(
            'SELECT channel_id FROM user_channels WHERE kick_leavers = 1'
        ) as cur:
            rows = await cur.fetchall()
    return [r[0] for r in rows]


async def ensure_channel_extra_columns():
    """إضافة الأعمدة الجديدة وإنشاء جداول إضافية عند الحاجة."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        for col_def in [
            "ALTER TABLE user_channels ADD COLUMN welcome_msg TEXT",
            "ALTER TABLE user_channels ADD COLUMN welcome_enabled INTEGER DEFAULT 0",
            "ALTER TABLE user_channels ADD COLUMN farewell_msg TEXT",
            "ALTER TABLE user_channels ADD COLUMN farewell_enabled INTEGER DEFAULT 0",
            "ALTER TABLE user_channels ADD COLUMN notify_milestone INTEGER DEFAULT 0",
            "ALTER TABLE user_channels ADD COLUMN weekly_report INTEGER DEFAULT 0",
            "ALTER TABLE user_channels ADD COLUMN scheduled_msg TEXT",
            "ALTER TABLE user_channels ADD COLUMN scheduled_interval TEXT DEFAULT 'daily'",
            "ALTER TABLE user_channels ADD COLUMN scheduled_enabled INTEGER DEFAULT 0",
            "ALTER TABLE user_channels ADD COLUMN scheduled_last_sent TEXT",
            "ALTER TABLE user_channels ADD COLUMN scheduled_time TEXT DEFAULT '09:00'",
        ]:
            try:
                await conn.execute(col_def)
                await conn.commit()
            except Exception:
                pass
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS channel_kicked_users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                user_name TEXT,
                first_name TEXT,
                kicked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(channel_id, user_id)
            )
        ''')
        await conn.commit()


@db_retry(max_retries=3, base_delay=0.3)
async def set_welcome_msg(channel_id: int, text: str):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('UPDATE user_channels SET welcome_msg = ? WHERE channel_id = ?', (text, channel_id))
        await conn.commit()
        clear_cache(f"ch_{channel_id}")


@db_retry(max_retries=3, base_delay=0.3)
async def set_welcome_enabled(channel_id: int, enabled: bool):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('UPDATE user_channels SET welcome_enabled = ? WHERE channel_id = ?', (int(enabled), channel_id))
        await conn.commit()
        clear_cache(f"ch_{channel_id}")


@db_retry(max_retries=3, base_delay=0.3)
async def set_farewell_msg(channel_id: int, text: str):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('UPDATE user_channels SET farewell_msg = ? WHERE channel_id = ?', (text, channel_id))
        await conn.commit()
        clear_cache(f"ch_{channel_id}")


@db_retry(max_retries=3, base_delay=0.3)
async def set_farewell_enabled(channel_id: int, enabled: bool):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('UPDATE user_channels SET farewell_enabled = ? WHERE channel_id = ?', (int(enabled), channel_id))
        await conn.commit()
        clear_cache(f"ch_{channel_id}")


@db_retry(max_retries=3, base_delay=0.3)
async def set_notify_milestone(channel_id: int, count: int):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('UPDATE user_channels SET notify_milestone = ? WHERE channel_id = ?', (count, channel_id))
        await conn.commit()
        clear_cache(f"ch_{channel_id}")


@db_retry(max_retries=3, base_delay=0.3)
async def set_weekly_report(channel_id: int, enabled: bool):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('UPDATE user_channels SET weekly_report = ? WHERE channel_id = ?', (int(enabled), channel_id))
        await conn.commit()
        clear_cache(f"ch_{channel_id}")


async def get_channels_with_weekly_report() -> list:
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute(
            'SELECT channel_id, user_id, title FROM user_channels WHERE weekly_report = 1'
        ) as cur:
            rows = await cur.fetchall()
    return [{"channel_id": r[0], "user_id": r[1], "title": r[2]} for r in rows]


@db_retry(max_retries=3, base_delay=0.3)
async def set_scheduled_post(channel_id: int, text: str, interval: str):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            'UPDATE user_channels SET scheduled_msg = ?, scheduled_interval = ? WHERE channel_id = ?',
            (text, interval, channel_id)
        )
        await conn.commit()
        clear_cache(f"ch_{channel_id}")


@db_retry(max_retries=3, base_delay=0.3)
async def set_scheduled_enabled(channel_id: int, enabled: bool):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('UPDATE user_channels SET scheduled_enabled = ? WHERE channel_id = ?', (int(enabled), channel_id))
        await conn.commit()
        clear_cache(f"ch_{channel_id}")


@db_retry(max_retries=3, base_delay=0.3)
async def update_scheduled_last_sent(channel_id: int):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            "UPDATE user_channels SET scheduled_last_sent = datetime('now') WHERE channel_id = ?",
            (channel_id,)
        )
        await conn.commit()
        clear_cache(f"ch_{channel_id}")


async def get_channels_with_scheduled_posts() -> list:
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute(
            '''SELECT channel_id, user_id, title, scheduled_msg, scheduled_interval,
                      COALESCE(scheduled_last_sent, '') as last_sent,
                      COALESCE(scheduled_time, '09:00') as sched_time
               FROM user_channels
               WHERE scheduled_enabled = 1 AND scheduled_msg IS NOT NULL AND scheduled_msg != ''
            '''
        ) as cur:
            rows = await cur.fetchall()
    return [
        {"channel_id": r[0], "user_id": r[1], "title": r[2],
         "scheduled_msg": r[3], "scheduled_interval": r[4],
         "scheduled_last_sent": r[5], "scheduled_time": r[6]}
        for r in rows
    ]


@db_retry(max_retries=3, base_delay=0.3)
async def set_scheduled_time(channel_id: int, time_str: str):
    """تحديث وقت النشر المجدول (بصيغة HH:00)."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('UPDATE user_channels SET scheduled_time = ? WHERE channel_id = ?', (time_str, channel_id))
        await conn.commit()
        clear_cache(f"ch_{channel_id}")


@db_retry(max_retries=3, base_delay=0.3)
async def set_scheduled_msg_only(channel_id: int, text: str):
    """تحديث نص الرسالة المجدولة فقط."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('UPDATE user_channels SET scheduled_msg = ? WHERE channel_id = ?', (text, channel_id))
        await conn.commit()
        clear_cache(f"ch_{channel_id}")


@db_retry(max_retries=3, base_delay=0.3)
async def set_scheduled_interval_only(channel_id: int, interval: str):
    """تحديث تكرار النشر المجدول فقط."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('UPDATE user_channels SET scheduled_interval = ? WHERE channel_id = ?', (interval, channel_id))
        await conn.commit()
        clear_cache(f"ch_{channel_id}")


@db_retry(max_retries=3, base_delay=0.3)
async def clear_scheduled_post(channel_id: int):
    """مسح إعداد النشر المجدول بالكامل."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            '''UPDATE user_channels SET scheduled_msg = NULL, scheduled_enabled = 0,
               scheduled_interval = 'daily', scheduled_time = '09:00', scheduled_last_sent = NULL
               WHERE channel_id = ?''',
            (channel_id,)
        )
        await conn.commit()
        clear_cache(f"ch_{channel_id}")


@db_retry(max_retries=3, base_delay=0.3)
async def clear_welcome_msg(channel_id: int):
    """مسح رسالة الترحيب وإيقافها."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            'UPDATE user_channels SET welcome_msg = NULL, welcome_enabled = 0 WHERE channel_id = ?',
            (channel_id,)
        )
        await conn.commit()
        clear_cache(f"ch_{channel_id}")


@db_retry(max_retries=3, base_delay=0.3)
async def clear_farewell_msg(channel_id: int):
    """مسح رسالة الوداع وإيقافها."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            'UPDATE user_channels SET farewell_msg = NULL, farewell_enabled = 0 WHERE channel_id = ?',
            (channel_id,)
        )
        await conn.commit()
        clear_cache(f"ch_{channel_id}")


async def get_channels_with_milestone() -> list:
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute(
            'SELECT channel_id, user_id, title, notify_milestone FROM user_channels WHERE notify_milestone > 0'
        ) as cur:
            rows = await cur.fetchall()
    return [{"channel_id": r[0], "user_id": r[1], "title": r[2], "notify_milestone": r[3]} for r in rows]


@db_retry(max_retries=3, base_delay=0.3)
async def add_kicked_user(channel_id: int, user_id: int, user_name: Optional[str], first_name: Optional[str]):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            '''INSERT OR REPLACE INTO channel_kicked_users (channel_id, user_id, user_name, first_name, kicked_at)
               VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)''',
            (channel_id, user_id, user_name, first_name)
        )
        await conn.commit()


async def get_kicked_users(channel_id: int, limit: int = 20) -> list:
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute(
            '''SELECT user_id, user_name, first_name, kicked_at FROM channel_kicked_users
               WHERE channel_id = ? ORDER BY kicked_at DESC LIMIT ?''',
            (channel_id, limit)
        ) as cur:
            rows = await cur.fetchall()
    return [{"user_id": r[0], "user_name": r[1], "first_name": r[2], "kicked_at": r[3]} for r in rows]


async def get_kicked_users_count(channel_id: int) -> int:
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute(
            'SELECT COUNT(*) FROM channel_kicked_users WHERE channel_id = ?', (channel_id,)
        )
        row = await cur.fetchone()
    return row[0] if row else 0


@db_retry(max_retries=3, base_delay=0.3)
async def remove_kicked_user(channel_id: int, user_id: int):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            'DELETE FROM channel_kicked_users WHERE channel_id = ? AND user_id = ?',
            (channel_id, user_id)
        )
        await conn.commit()
