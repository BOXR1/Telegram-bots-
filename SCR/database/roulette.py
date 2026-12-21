"""
🎡 عمليات قاعدة البيانات لروليت القناة
"""
import json
import logging
from typing import Optional

from SCR.database.pool import db_retry, get_db_pool, get_from_cache, set_cache, clear_cache

logger = logging.getLogger(__name__)

DEFAULT_ROULETTE_TITLE = "🎡 روليت السحب"

DEFAULT_ROULETTE_OPEN_TEXT = (
    "🎡 <b>{title}</b>\n\n"
    "<blockquote>"
    "👑 المنشئ: <b>{creator}</b>\n"
    "👥 المشاركون: <b>{count}</b>\n\n"
    "اضغط «انضم» قبل أن يبدأ السحب\n"
    "<i>القدر وحده يختار من يفوز 🎰</i>"
    "</blockquote>"
)

DEFAULT_ROULETTE_WINNER_TEXT = (
    "🎡 <b>{title}</b> — انتهى!\n\n"
    "<blockquote>"
    "🏆 <b>الفائز:</b>\n"
    "{winner}\n\n"
    "👥 عدد المشاركين: <b>{count}</b>"
    "</blockquote>\n\n"
    "✨ للفائز، وحظاً أوفر للبقية في المرة القادمة"
)

DEFAULT_ROULETTE_CANCEL_TEXT = (
    "🎡 <b>{title}</b>\n\n"
    "<blockquote>❌ تم إلغاء الروليت من قبل المنشئ.</blockquote>"
)


async def ensure_roulette_columns():
    """إضافة أعمدة الروليت وجدول الجلسات إن لم تكن موجودة."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        for col_def in [
            "ALTER TABLE user_channels ADD COLUMN roulette_title TEXT",
            "ALTER TABLE user_channels ADD COLUMN roulette_open_text TEXT",
            "ALTER TABLE user_channels ADD COLUMN roulette_winner_text TEXT",
            "ALTER TABLE user_channels ADD COLUMN roulette_cancel_text TEXT",
            "ALTER TABLE user_channels ADD COLUMN roulette_draw_minutes INTEGER DEFAULT 0",
            "ALTER TABLE user_channels ADD COLUMN roulette_force_sub TEXT",
            "ALTER TABLE user_channels ADD COLUMN roulette_min_parts INTEGER DEFAULT 2",
            "ALTER TABLE user_channels ADD COLUMN roulette_max_parts INTEGER DEFAULT 0",
            "ALTER TABLE user_channels ADD COLUMN roulette_pin_msg INTEGER DEFAULT 0",
        ]:
            try:
                await conn.execute(col_def)
                await conn.commit()
            except Exception:
                pass

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS channel_roulette_sessions (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_id      INTEGER NOT NULL,
                session_id      TEXT UNIQUE NOT NULL,
                message_id      INTEGER,
                status          TEXT DEFAULT 'open',
                creator_id      INTEGER,
                creator_name    TEXT,
                draw_at         TEXT,
                participants    TEXT DEFAULT '{}',
                winner_id       INTEGER,
                winner_name     TEXT,
                created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                drawn_at        TIMESTAMP
            )
        ''')
        await conn.commit()


async def get_roulette_settings(channel_id: int) -> dict:
    """جلب إعدادات الروليت للقناة."""
    cache_key = f"roul_cfg_{channel_id}"
    cached = get_from_cache(cache_key)
    if cached is not None:
        return cached

    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute(
            '''SELECT roulette_title, roulette_open_text, roulette_winner_text,
                      roulette_cancel_text, roulette_draw_minutes, roulette_force_sub,
                      roulette_min_parts, roulette_max_parts, roulette_pin_msg
               FROM user_channels WHERE channel_id = ?''',
            (channel_id,)
        )
        row = await cur.fetchone()

    if not row:
        return _default_settings()

    result = {
        "title":         row[0] or DEFAULT_ROULETTE_TITLE,
        "open_text":     row[1] or DEFAULT_ROULETTE_OPEN_TEXT,
        "winner_text":   row[2] or DEFAULT_ROULETTE_WINNER_TEXT,
        "cancel_text":   row[3] or DEFAULT_ROULETTE_CANCEL_TEXT,
        "draw_minutes":  row[4] if row[4] is not None else 0,
        "force_sub":     row[5] or "",
        "min_parts":     row[6] if row[6] is not None else 2,
        "max_parts":     row[7] if row[7] is not None else 0,
        "pin_msg":       bool(row[8]),
    }
    set_cache(cache_key, result, ttl=30)
    return result


def _default_settings() -> dict:
    return {
        "title":        DEFAULT_ROULETTE_TITLE,
        "open_text":    DEFAULT_ROULETTE_OPEN_TEXT,
        "winner_text":  DEFAULT_ROULETTE_WINNER_TEXT,
        "cancel_text":  DEFAULT_ROULETTE_CANCEL_TEXT,
        "draw_minutes": 0,
        "force_sub":    "",
        "min_parts":    2,
        "max_parts":    0,
        "pin_msg":      False,
    }


@db_retry(max_retries=3, base_delay=0.3)
async def update_roulette_setting(channel_id: int, field: str, value):
    """تحديث حقل واحد من إعدادات الروليت."""
    _allowed = {
        "roulette_title", "roulette_open_text", "roulette_winner_text",
        "roulette_cancel_text", "roulette_draw_minutes", "roulette_force_sub",
        "roulette_min_parts", "roulette_max_parts", "roulette_pin_msg",
    }
    if field not in _allowed:
        raise ValueError(f"حقل غير مسموح: {field}")
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            f'UPDATE user_channels SET {field} = ? WHERE channel_id = ?',
            (value, channel_id)
        )
        await conn.commit()
    clear_cache(f"roul_cfg_{channel_id}")


@db_retry(max_retries=3, base_delay=0.3)
async def create_roulette_session(
    channel_id: int,
    session_id: str,
    creator_id: int,
    creator_name: str,
    draw_at: Optional[str] = None,
) -> bool:
    """إنشاء جلسة روليت جديدة في القناة."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        try:
            await conn.execute(
                '''INSERT INTO channel_roulette_sessions
                   (channel_id, session_id, creator_id, creator_name, draw_at, participants)
                   VALUES (?, ?, ?, ?, ?, '{}')''',
                (channel_id, session_id, creator_id, creator_name, draw_at)
            )
            await conn.commit()
            return True
        except Exception as e:
            logger.error(f"خطأ في إنشاء جلسة الروليت: {e}")
            return False


@db_retry(max_retries=3, base_delay=0.3)
async def save_roulette_message_id(session_id: str, message_id: int):
    """حفظ message_id بعد إرسال الرسالة في القناة."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            'UPDATE channel_roulette_sessions SET message_id = ? WHERE session_id = ?',
            (message_id, session_id)
        )
        await conn.commit()


async def get_roulette_session(session_id: str) -> Optional[dict]:
    """جلب بيانات جلسة روليت بواسطة session_id."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute(
            '''SELECT channel_id, session_id, message_id, status, creator_id, creator_name,
                      draw_at, participants, winner_id, winner_name, created_at
               FROM channel_roulette_sessions WHERE session_id = ?''',
            (session_id,)
        )
        row = await cur.fetchone()

    if not row:
        return None

    parts = {}
    try:
        parts = json.loads(row[7] or '{}')
    except Exception:
        pass

    return {
        "channel_id":   row[0],
        "session_id":   row[1],
        "message_id":   row[2],
        "status":       row[3],
        "creator_id":   row[4],
        "creator_name": row[5],
        "draw_at":      row[6],
        "participants": parts,
        "winner_id":    row[8],
        "winner_name":  row[9],
        "created_at":   row[10],
    }


@db_retry(max_retries=3, base_delay=0.3)
async def add_roulette_participant(session_id: str, user_id: int, user_name: str, max_parts: int = 0) -> str:
    """
    إضافة مشارك للروليت.
    Returns: 'added' | 'already' | 'closed' | 'full'
    """
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute(
            'SELECT participants, status FROM channel_roulette_sessions WHERE session_id = ?',
            (session_id,)
        )
        row = await cur.fetchone()
        if not row:
            return 'closed'
        if row[1] != 'open':
            return 'closed'

        parts = {}
        try:
            parts = json.loads(row[0] or '{}')
        except Exception:
            pass

        uid_str = str(user_id)
        if uid_str in parts:
            return 'already'

        if max_parts and len(parts) >= max_parts:
            return 'full'

        parts[uid_str] = user_name
        await conn.execute(
            'UPDATE channel_roulette_sessions SET participants = ? WHERE session_id = ?',
            (json.dumps(parts, ensure_ascii=False), session_id)
        )
        await conn.commit()
        return 'added'


@db_retry(max_retries=3, base_delay=0.3)
async def remove_roulette_participant(session_id: str, user_id: int) -> str:
    """
    إزالة مشارك من الروليت.
    Returns: 'removed' | 'not_found' | 'closed'
    """
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute(
            'SELECT participants, status FROM channel_roulette_sessions WHERE session_id = ?',
            (session_id,)
        )
        row = await cur.fetchone()
        if not row:
            return 'closed'
        if row[1] != 'open':
            return 'closed'

        parts = {}
        try:
            parts = json.loads(row[0] or '{}')
        except Exception:
            pass

        uid_str = str(user_id)
        if uid_str not in parts:
            return 'not_found'

        parts.pop(uid_str, None)
        await conn.execute(
            'UPDATE channel_roulette_sessions SET participants = ? WHERE session_id = ?',
            (json.dumps(parts, ensure_ascii=False), session_id)
        )
        await conn.commit()
        return 'removed'


@db_retry(max_retries=3, base_delay=0.3)
async def close_roulette_session(
    session_id: str,
    status: str,
    winner_id: int = None,
    winner_name: str = None,
):
    """إغلاق جلسة الروليت (drawn / cancelled)."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            '''UPDATE channel_roulette_sessions
               SET status = ?, winner_id = ?, winner_name = ?, drawn_at = datetime('now')
               WHERE session_id = ?''',
            (status, winner_id, winner_name, session_id)
        )
        await conn.commit()


async def get_roulette_history(channel_id: int, limit: int = 10) -> list:
    """جلب آخر سحوبات قناة."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute(
            '''SELECT session_id, winner_name, participants, drawn_at, created_at
               FROM channel_roulette_sessions
               WHERE channel_id = ? AND status = 'drawn'
               ORDER BY drawn_at DESC LIMIT ?''',
            (channel_id, limit)
        )
        rows = await cur.fetchall()

    result = []
    for r in rows:
        parts = {}
        try:
            parts = json.loads(r[2] or '{}')
        except Exception:
            pass
        result.append({
            "session_id":  r[0],
            "winner_name": r[1],
            "count":       len(parts),
            "drawn_at":    r[3],
            "created_at":  r[4],
        })
    return result


async def cleanup_old_roulette_sessions(days: int = 30) -> int:
    """حذف جلسات الروليت المنتهية (drawn/cancelled) الأقدم من N يوم لمنع تضخم DB."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute(
            """DELETE FROM channel_roulette_sessions
               WHERE status IN ('drawn', 'cancelled')
               AND created_at < datetime('now', ? || ' days')""",
            (f"-{days}",)
        )
        deleted = cur.rowcount
        await conn.commit()
    return deleted


async def get_open_roulette_session(channel_id: int) -> Optional[dict]:
    """جلب الجلسة المفتوحة حالياً للقناة إن وجدت."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute(
            '''SELECT session_id FROM channel_roulette_sessions
               WHERE channel_id = ? AND status = 'open'
               ORDER BY created_at DESC LIMIT 1''',
            (channel_id,)
        )
        row = await cur.fetchone()
    if not row:
        return None
    return await get_roulette_session(row[0])
