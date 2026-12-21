import asyncio
import html
import logging
import secrets
import string

from aiogram import F, Router, types, Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery

from SCR.database import get_db_pool, db_retry, save_user
from SCR.config import OWNER_ID
from SCR.utils.emojis import E
from SCR.games.common import get_bot_username


class ConfessionStates(StatesGroup):
    waiting_for_confession = State()
    preview_confession = State()


router = Router()
logger = logging.getLogger(__name__)

_CONFESSION_TABLES_READY = False
_CONFESSION_TABLES_LOCK = asyncio.Lock()

BANNED_WORDS = ["شتيمة1", "سب2"]
_ALL_SUPPORTED_TYPES = {"text", "voice", "audio", "sticker", "photo", "video", "document", "animation", "video_note"}
_TYPE_AR_NAMES = {
    "sticker":    "الملصقات",
    "voice":      "الرسائل الصوتية",
    "audio":      "الملفات الصوتية",
    "video":      "الفيديوهات",
    "photo":      "الصور",
    "document":   "الملفات",
    "animation":  "الصور المتحركة (GIF)",
    "video_note": "الفيديو الدائري",
}


def _utf16_len(s: str) -> int:
    """طول النص بوحدات UTF-16 لحساب إزاحات entities بشكل صحيح مع الإيموجيات."""
    return sum(2 if ord(c) > 0xFFFF else 1 for c in s)


def _build_header_with_entities(
    icon_char: str,
    icon_emoji_id: str,
    title: str,
    time_line: str,
    confession_entities=None,
) -> tuple[str, list]:
    """
    يبني نص الهيدر + نص الاعتراف في رسالة واحدة مع entities صحيحة.
    يدعم الإيموجيات البريميوم (custom_emoji) في نص الاعتراف.
    يُعيد (combined_text, entities_list)
    """
    from aiogram.types import MessageEntity

    header_text = f"{icon_char} {title}\n\n{time_line}\n\n"
    entities: list[MessageEntity] = []

    # custom_emoji للأيقونة الرئيسية
    entities.append(MessageEntity(
        type="custom_emoji",
        offset=0,
        length=_utf16_len(icon_char),
        custom_emoji_id=icon_emoji_id,
    ))

    # Bold على العنوان
    entities.append(MessageEntity(
        type="bold",
        offset=_utf16_len(f"{icon_char} "),
        length=_utf16_len(title),
    ))

    # Blockquote على سطر الوقت
    bq_offset = _utf16_len(f"{icon_char} {title}\n\n")
    entities.append(MessageEntity(
        type="blockquote",
        offset=bq_offset,
        length=_utf16_len(time_line),
    ))

    # custom_emoji للـ ⏱ (E.TIMER) داخل الـ blockquote
    entities.append(MessageEntity(
        type="custom_emoji",
        offset=bq_offset,
        length=_utf16_len("⏱"),
        custom_emoji_id="5373236586760651455",
    ))

    # إزاحة entities الاعتراف الأصلية لتشمل الهيدر
    header_utf16 = _utf16_len(header_text)
    for e in (confession_entities or []):
        entities.append(MessageEntity(
            type=e.type,
            offset=e.offset + header_utf16,
            length=e.length,
            url=getattr(e, "url", None),
            user=getattr(e, "user", None),
            language=getattr(e, "language", None),
            custom_emoji_id=getattr(e, "custom_emoji_id", None),
        ))

    return header_text, entities


def _new_public_code(length: int = 10) -> str:
    alphabet = string.ascii_letters + string.digits
    return "c" + "".join(secrets.choice(alphabet) for _ in range(length))


def get_confession_box_link(bot_username: str, public_code: str) -> str:
    return f"https://t.me/{bot_username}?start={public_code}"


async def _ensure_confession_tables():
    global _CONFESSION_TABLES_READY
    if _CONFESSION_TABLES_READY:
        return
    async with _CONFESSION_TABLES_LOCK:
        if _CONFESSION_TABLES_READY:
            return
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS confession_boxes (
                    owner_user_id INTEGER PRIMARY KEY,
                    public_code TEXT UNIQUE NOT NULL,
                    owner_username TEXT,
                    owner_first_name TEXT,
                    is_enabled INTEGER DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            for _col_sql in [
                'ALTER TABLE confession_boxes ADD COLUMN is_enabled INTEGER DEFAULT 1',
                'ALTER TABLE confession_boxes ADD COLUMN blocked_types TEXT DEFAULT ""',
            ]:
                try:
                    await conn.execute(_col_sql)
                except Exception as e:
                    if "duplicate column" not in str(e).lower():
                        raise
            await conn.execute('CREATE INDEX IF NOT EXISTS idx_confession_boxes_code ON confession_boxes(public_code)')
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS confession_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_user_id INTEGER NOT NULL,
                    sender_user_id INTEGER NOT NULL,
                    content_type TEXT NOT NULL,
                    text TEXT,
                    file_id TEXT,
                    owner_message_id INTEGER,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            for _msg_col in [
                'ALTER TABLE confession_messages ADD COLUMN owner_message_id INTEGER',
                'ALTER TABLE confession_messages ADD COLUMN sender_message_id INTEGER',
            ]:
                try:
                    await conn.execute(_msg_col)
                except Exception as e:
                    if "duplicate column" not in str(e).lower():
                        raise
            await conn.execute('CREATE INDEX IF NOT EXISTS idx_confession_messages_owner ON confession_messages(owner_user_id, created_at DESC)')
            await conn.execute('CREATE INDEX IF NOT EXISTS idx_confession_messages_sender ON confession_messages(sender_user_id)')
            await conn.execute('CREATE INDEX IF NOT EXISTS idx_confession_messages_owner_msg ON confession_messages(owner_user_id, owner_message_id)')
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS confession_reply_links (
                    user_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    confession_id INTEGER NOT NULL,
                    target_user_id INTEGER NOT NULL,
                    peer_message_id INTEGER,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, message_id)
                )
            ''')
            await conn.execute('CREATE INDEX IF NOT EXISTS idx_confession_reply_links_confession ON confession_reply_links(confession_id)')
            # إضافة العمود للجداول القديمة إن لم يكن موجوداً
            try:
                await conn.execute('ALTER TABLE confession_reply_links ADD COLUMN peer_message_id INTEGER')
                await conn.commit()
            except Exception:
                pass
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS confession_blocks (
                    owner_user_id INTEGER NOT NULL,
                    blocked_user_id INTEGER NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (owner_user_id, blocked_user_id)
                )
            ''')
            await conn.execute('CREATE INDEX IF NOT EXISTS idx_confession_blocks_blocked ON confession_blocks(blocked_user_id)')
            await conn.commit()
        _CONFESSION_TABLES_READY = True


@db_retry(max_retries=3, base_delay=0.3)
async def get_or_create_confession_box(owner_user_id: int, username: str | None = None, first_name: str | None = None) -> dict:
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute(
            'SELECT owner_user_id, public_code, is_enabled FROM confession_boxes WHERE owner_user_id = ?',
            (owner_user_id,)
        )
        row = await cur.fetchone()
        if row:
            await conn.execute('''
                UPDATE confession_boxes
                SET owner_username = ?, owner_first_name = ?, updated_at = CURRENT_TIMESTAMP
                WHERE owner_user_id = ?
            ''', (username, first_name, owner_user_id))
            await conn.commit()
            return {"owner_user_id": row[0], "public_code": row[1], "is_enabled": bool(row[2])}

        for _ in range(8):
            code = _new_public_code()
            try:
                await conn.execute('''
                    INSERT INTO confession_boxes (owner_user_id, public_code, owner_username, owner_first_name)
                    VALUES (?, ?, ?, ?)
                ''', (owner_user_id, code, username, first_name))
                await conn.commit()
                return {"owner_user_id": owner_user_id, "public_code": code, "is_enabled": True}
            except Exception as e:
                if "UNIQUE" not in str(e).upper():
                    raise
        raise RuntimeError("تعذر إنشاء رابط اعتراف فريد")


async def get_confession_box_by_code(public_code: str) -> dict | None:
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute('''
            SELECT owner_user_id, public_code, owner_username, owner_first_name, is_enabled
            FROM confession_boxes
            WHERE public_code = ?
        ''', (public_code,))
        row = await cur.fetchone()
        if not row:
            return None
        return {
            "owner_user_id": row[0],
            "public_code": row[1],
            "owner_username": row[2],
            "owner_first_name": row[3],
            "is_enabled": bool(row[4]),
        }


async def get_confession_box_by_owner(owner_user_id: int) -> dict | None:
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute('''
            SELECT owner_user_id, public_code, owner_username, owner_first_name, is_enabled
            FROM confession_boxes
            WHERE owner_user_id = ?
        ''', (owner_user_id,))
        row = await cur.fetchone()
        if not row:
            return None
        return {
            "owner_user_id": row[0],
            "public_code": row[1],
            "owner_username": row[2],
            "owner_first_name": row[3],
            "is_enabled": bool(row[4]),
        }


async def get_confession_box_by_username(username: str) -> dict | None:
    """جلب صندوق الاعتراف عبر اليوزر (بدون @)."""
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        clean = username.lstrip("@").lower()
        cur = await conn.execute('''
            SELECT owner_user_id, public_code, owner_username, owner_first_name, is_enabled
            FROM confession_boxes
            WHERE LOWER(owner_username) = ?
        ''', (clean,))
        row = await cur.fetchone()
        if not row:
            return None
        return {
            "owner_user_id": row[0],
            "public_code": row[1],
            "owner_username": row[2],
            "owner_first_name": row[3],
            "is_enabled": bool(row[4]),
        }


async def set_custom_public_code(owner_user_id: int, new_code: str) -> dict:
    """
    تعيين رابط مخصص لصندوق الاعتراف.
    يُعيد {"ok": True} أو {"ok": False, "reason": "..."}
    """
    import re as _re
    await _ensure_confession_tables()

    if not new_code or not _re.match(r'^[A-Za-z0-9_-]{1,50}$', new_code):
        return {"ok": False, "reason": "invalid_format"}

    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        # هل الرابط مستخدم من شخص آخر؟
        cur = await conn.execute(
            'SELECT owner_user_id FROM confession_boxes WHERE public_code = ?',
            (new_code,)
        )
        existing = await cur.fetchone()
        if existing and existing[0] != owner_user_id:
            return {"ok": False, "reason": "already_taken"}

        # هل للمستخدم صندوق؟
        cur = await conn.execute(
            'SELECT owner_user_id FROM confession_boxes WHERE owner_user_id = ?',
            (owner_user_id,)
        )
        row = await cur.fetchone()
        if not row:
            return {"ok": False, "reason": "no_box"}

        await conn.execute(
            'UPDATE confession_boxes SET public_code = ?, updated_at = CURRENT_TIMESTAMP WHERE owner_user_id = ?',
            (new_code, owner_user_id)
        )
        await conn.commit()
        return {"ok": True}


async def set_confession_box_enabled(owner_user_id: int, is_enabled: bool):
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('''
            UPDATE confession_boxes
            SET is_enabled = ?, updated_at = CURRENT_TIMESTAMP
            WHERE owner_user_id = ?
        ''', (1 if is_enabled else 0, owner_user_id))
        await conn.commit()


async def get_confession_blocked_types(owner_user_id: int) -> set:
    """جلب أنواع المحتوى المحجوبة في صندوق المستخدم."""
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        try:
            await conn.execute('ALTER TABLE confession_boxes ADD COLUMN blocked_types TEXT DEFAULT ""')
            await conn.commit()
        except Exception:
            pass
        cur = await conn.execute(
            'SELECT blocked_types FROM confession_boxes WHERE owner_user_id = ?',
            (owner_user_id,)
        )
        row = await cur.fetchone()
    if not row or not row[0]:
        return set()
    return {t.strip() for t in row[0].split(",") if t.strip()}


async def get_confession_block_links(owner_user_id: int) -> bool:
    """هل فلترة الروابط مفعّلة لهذا الصندوق؟"""
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        try:
            await conn.execute('ALTER TABLE confession_boxes ADD COLUMN block_links INTEGER DEFAULT 0')
            await conn.commit()
        except Exception:
            pass
        cur = await conn.execute(
            'SELECT block_links FROM confession_boxes WHERE owner_user_id = ?',
            (owner_user_id,)
        )
        row = await cur.fetchone()
    if not row:
        return False
    return bool(row[0])


async def toggle_confession_block_links(owner_user_id: int) -> bool:
    """تبديل حالة فلترة الروابط. يُرجع True إذا أصبحت مفعّلة."""
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        try:
            await conn.execute('ALTER TABLE confession_boxes ADD COLUMN block_links INTEGER DEFAULT 0')
            await conn.commit()
        except Exception:
            pass
        cur = await conn.execute(
            'SELECT block_links FROM confession_boxes WHERE owner_user_id = ?',
            (owner_user_id,)
        )
        row = await cur.fetchone()
        current = bool(row[0]) if row else False
        new_val = 0 if current else 1
        await conn.execute(
            'UPDATE confession_boxes SET block_links = ? WHERE owner_user_id = ?',
            (new_val, owner_user_id)
        )
        await conn.commit()
    return bool(new_val)


def _text_contains_link(text: str) -> bool:
    """يفحص إذا كان النص يحتوي على رابط."""
    import re
    patterns = [
        r'https?://',
        r'www\.',
        r't\.me/',
        r'@\w+',
        r'\b\w+\.(com|net|org|io|tv|cc|me|ly|app|dev|info|co)\b',
    ]
    for p in patterns:
        if re.search(p, text, re.IGNORECASE):
            return True
    return False


async def toggle_confession_blocked_type(owner_user_id: int, content_type: str) -> bool:
    """تبديل حالة نوع المحتوى (مسموح ↔ محجوب). يُرجع True إذا أصبح محجوباً."""
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        try:
            await conn.execute('ALTER TABLE confession_boxes ADD COLUMN blocked_types TEXT DEFAULT ""')
            await conn.commit()
        except Exception:
            pass
        cur = await conn.execute(
            'SELECT blocked_types FROM confession_boxes WHERE owner_user_id = ?',
            (owner_user_id,)
        )
        row = await cur.fetchone()
        current = {t.strip() for t in (row[0] or "").split(",") if t.strip()} if row else set()
        if content_type in current:
            current.discard(content_type)
            now_blocked = False
        else:
            current.add(content_type)
            now_blocked = True
        new_val = ",".join(sorted(current))
        await conn.execute(
            'UPDATE confession_boxes SET blocked_types = ? WHERE owner_user_id = ?',
            (new_val, owner_user_id)
        )
        await conn.commit()
    return now_blocked


async def is_confession_blocked(owner_user_id: int, sender_user_id: int) -> bool:
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute('''
            SELECT 1 FROM confession_blocks
            WHERE owner_user_id = ? AND blocked_user_id = ?
            LIMIT 1
        ''', (owner_user_id, sender_user_id))
        row = await cur.fetchone()
        return row is not None


@db_retry(max_retries=3, base_delay=0.3)
async def save_confession_message(owner_user_id: int, sender_user_id: int, content_type: str, text: str | None, file_id: str | None, sender_message_id: int | None = None) -> int:
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute('''
            INSERT INTO confession_messages (owner_user_id, sender_user_id, content_type, text, file_id, sender_message_id)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (owner_user_id, sender_user_id, content_type, text, file_id, sender_message_id))
        await conn.commit()
        return cur.lastrowid


async def get_confession_message(message_id: int) -> dict | None:
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute('''
            SELECT id, owner_user_id, sender_user_id, content_type, text, file_id, sender_message_id
            FROM confession_messages
            WHERE id = ?
        ''', (message_id,))
        row = await cur.fetchone()
        if not row:
            return None
        return {
            "id": row[0],
            "owner_user_id": row[1],
            "sender_user_id": row[2],
            "content_type": row[3],
            "text": row[4],
            "file_id": row[5],
            "sender_message_id": row[6],
        }


async def set_confession_owner_message_id(message_id: int, owner_message_id: int):
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('''
            UPDATE confession_messages
            SET owner_message_id = ?
            WHERE id = ?
        ''', (owner_message_id, message_id))
        await conn.commit()


async def get_confession_by_owner_message(owner_user_id: int, owner_message_id: int) -> dict | None:
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute('''
            SELECT id, owner_user_id, sender_user_id
            FROM confession_messages
            WHERE owner_user_id = ? AND owner_message_id = ?
            LIMIT 1
        ''', (owner_user_id, owner_message_id))
        row = await cur.fetchone()
        if not row:
            return None
        return {"id": row[0], "owner_user_id": row[1], "sender_user_id": row[2]}


async def save_confession_reply_link(user_id: int, message_id: int, confession_id: int, target_user_id: int, peer_message_id: int | None = None):
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('''
            INSERT OR REPLACE INTO confession_reply_links (user_id, message_id, confession_id, target_user_id, peer_message_id)
            VALUES (?, ?, ?, ?, ?)
        ''', (user_id, message_id, confession_id, target_user_id, peer_message_id))
        await conn.commit()


async def get_confession_reply_link(user_id: int, message_id: int) -> dict | None:
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute('''
            SELECT user_id, message_id, confession_id, target_user_id, peer_message_id
            FROM confession_reply_links
            WHERE user_id = ? AND message_id = ?
            LIMIT 1
        ''', (user_id, message_id))
        row = await cur.fetchone()
        if not row:
            return None
        return {
            "user_id": row[0],
            "message_id": row[1],
            "confession_id": row[2],
            "target_user_id": row[3],
            "peer_message_id": row[4],
        }


@db_retry(max_retries=3, base_delay=0.3)
async def block_confession_sender(owner_user_id: int, blocked_user_id: int):
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('''
            INSERT OR IGNORE INTO confession_blocks (owner_user_id, blocked_user_id)
            VALUES (?, ?)
        ''', (owner_user_id, blocked_user_id))
        await conn.commit()


async def unblock_confession_sender(owner_user_id: int, blocked_user_id: int) -> bool:
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute('''
            DELETE FROM confession_blocks
            WHERE owner_user_id = ? AND blocked_user_id = ?
        ''', (owner_user_id, blocked_user_id))
        await conn.commit()
        return cur.rowcount > 0


async def get_confession_blocked_users(owner_user_id: int) -> list[dict]:
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute('''
            SELECT b.blocked_user_id, u.username, u.first_name, b.created_at
            FROM confession_blocks b
            LEFT JOIN users u ON u.user_id = b.blocked_user_id
            WHERE b.owner_user_id = ?
            ORDER BY b.created_at DESC
        ''', (owner_user_id,))
        rows = await cur.fetchall()
        return [
            {
                "user_id": r[0],
                "username": r[1],
                "first_name": r[2],
                "created_at": r[3],
            }
            for r in rows
        ]


async def get_confession_stats(owner_user_id: int) -> dict:
    await _ensure_confession_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute('SELECT public_code, is_enabled FROM confession_boxes WHERE owner_user_id = ?', (owner_user_id,))
        box = await cur.fetchone()
        cur = await conn.execute('SELECT COUNT(*), COUNT(DISTINCT sender_user_id) FROM confession_messages WHERE owner_user_id = ?', (owner_user_id,))
        totals = await cur.fetchone()
        cur = await conn.execute("SELECT COUNT(*) FROM confession_messages WHERE owner_user_id = ? AND date(created_at) = date('now')", (owner_user_id,))
        today = await cur.fetchone()
        cur = await conn.execute('SELECT COUNT(*) FROM confession_blocks WHERE owner_user_id = ?', (owner_user_id,))
        blocked = await cur.fetchone()
        cur = await conn.execute('SELECT created_at FROM confession_messages WHERE owner_user_id = ? ORDER BY created_at DESC LIMIT 1', (owner_user_id,))
        last = await cur.fetchone()
        return {
            "has_box": box is not None,
            "public_code": box[0] if box else None,
            "is_enabled": bool(box[1]) if box else True,
            "total": totals[0] if totals else 0,
            "unique_senders": totals[1] if totals else 0,
            "today": today[0] if today else 0,
            "blocked": blocked[0] if blocked else 0,
            "last_at": last[0] if last else None,
        }


async def resolve_user_identifier(identifier: str) -> int | None:
    value = identifier.strip()
    if value.startswith("@"):
        value = value[1:]
    if value.isdigit():
        return int(value)

    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute('''
            SELECT user_id
            FROM users
            WHERE lower(username) = lower(?)
            LIMIT 1
        ''', (value,))
        row = await cur.fetchone()
        if not row:
            return None
        return int(row[0])


def _confession_type(message: types.Message) -> tuple[str | None, str | None, str | None]:
    if message.text:
        return "text", message.text, None
    if message.voice:
        return "voice", message.caption, message.voice.file_id
    if message.audio:
        return "audio", message.caption, message.audio.file_id
    if message.sticker:
        return "sticker", None, message.sticker.file_id
    if message.photo:
        return "photo", message.caption, message.photo[-1].file_id
    if message.video:
        return "video", message.caption, message.video.file_id
    if message.document:
        return "document", message.caption, message.document.file_id
    if message.animation:
        return "animation", message.caption, message.animation.file_id
    if message.video_note:
        return "video_note", None, message.video_note.file_id
    return None, None, None


async def _send_media_by_type(bot: Bot, chat_id: int, content_type: str, file_id: str | None, text: str | None = None, reply_to_message_id: int | None = None) -> types.Message:
    """يرسل محتوى الاعتراف الأصلي حسب نوعه ويُعيد الرسالة المُرسَلة."""
    kwargs = {}
    if reply_to_message_id:
        kwargs["reply_to_message_id"] = reply_to_message_id
    if content_type == "text":
        return await bot.send_message(
            chat_id,
            f"<blockquote>{html.escape(text or '')}</blockquote>",
            parse_mode="HTML",
            disable_web_page_preview=True,
            **kwargs,
        )
    elif content_type == "photo":
        return await bot.send_photo(chat_id, photo=file_id, **kwargs)
    elif content_type == "voice":
        return await bot.send_voice(chat_id, voice=file_id, **kwargs)
    elif content_type == "audio":
        return await bot.send_audio(chat_id, audio=file_id, **kwargs)
    elif content_type == "video":
        return await bot.send_video(chat_id, video=file_id, **kwargs)
    elif content_type == "document":
        return await bot.send_document(chat_id, document=file_id, **kwargs)
    elif content_type == "sticker":
        return await bot.send_sticker(chat_id, sticker=file_id, **kwargs)
    elif content_type == "animation":
        return await bot.send_animation(chat_id, animation=file_id, **kwargs)
    elif content_type == "video_note":
        return await bot.send_video_note(chat_id, video_note=file_id, **kwargs)
    else:
        return await bot.send_message(chat_id, "📎 رسالة مرفقة", **kwargs)


def _box_owner_keyboard(bot_username: str, public_code: str, message_id: int, is_blocked: bool = False) -> InlineKeyboardMarkup:
    if is_blocked:
        button = InlineKeyboardButton(text="✅ رفع الحظر", callback_data=f"conf_unblockbox_{message_id}", style="primary")
    else:
        button = InlineKeyboardButton(text="🚫 حظر", callback_data=f"conf_block_{message_id}", style="primary")
    return InlineKeyboardMarkup(inline_keyboard=[[button]])


def _confession_owner_panel_keyboard(public_code: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="رابط صندوقي", callback_data=f"conf_link_{public_code}", icon_custom_emoji_id="5271604874419647061", style="primary")],
        [InlineKeyboardButton(text="📤 نشر أونلاين", switch_inline_query="", style="primary")],
        [
            InlineKeyboardButton(text="📊 الإحصائيات", callback_data="conf_stats", style="primary"),
            InlineKeyboardButton(text="📋 المحظورين", callback_data="conf_blocked_list", style="primary"),
        ],
        [InlineKeyboardButton(text="⏸️ تشغيل/إيقاف الصندوق", callback_data="conf_toggle_box", style="primary")],
        [InlineKeyboardButton(text="🔙 رجوع", callback_data="main_menu", style="danger")],
    ])


async def send_confession_owner_panel(target, owner: types.User, edit: bool = False):
    box = await get_or_create_confession_box(owner.id, owner.username, owner.first_name)
    bot_username = await get_bot_username()
    link = get_confession_box_link(bot_username, box["public_code"])
    status = "مفتوح ويستقبل الرسائل" if box["is_enabled"] else "متوقف مؤقتاً"
    text = (
        f"{E.MAIL} <b>لوحة صندوق صارحني</b>\n\n"
        f"{E.CHECK} الحالة: <b>{status}</b>\n"
        f"{E.LINK} رابط صندوقك:\n<code>{html.escape(link)}</code>\n\n"
        f"{E.BULB} من هنا تقدر تنشر الصندوق، تشوف الإحصائيات، تدير المحظورين، أو توقف الصندوق مؤقتاً."
    )
    keyboard = _confession_owner_panel_keyboard(box["public_code"])
    if edit and hasattr(target, "edit_text"):
        try:
            await target.edit_text(
                text,
                reply_markup=keyboard,
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except Exception:
            pass
        return
    await target.answer(
        text,
        reply_markup=keyboard,
        parse_mode="HTML",
        disable_web_page_preview=True,
    )


async def _deliver_box_confession(
    sender: types.User,
    answer_fn,
    source_chat_id: int,
    source_message_id: int,
    state: FSMContext,
    bot: Bot,
    data: dict,
    content_type: str,
    confession_text: str | None,
    file_id: str | None,
    confession_entities=None,
):
    """
    الدالة الأساسية لتسليم الاعتراف لصاحب الصندوق.
    answer_fn: دالة لإرسال رسالة للمُرسِل (message.answer أو callback.message.answer)
    """
    # Defensive access: FSM MemoryStorage is volatile across restarts.
    # If owner_user_id is absent, the session was lost — abort gracefully.
    _raw_owner = data.get("owner_user_id")
    if not _raw_owner:
        await answer_fn(
            "❌ انتهت صلاحية الجلسة. ابدأ من جديد عبر رابط الصندوق."
        )
        await state.clear()
        return
    owner_user_id = int(_raw_owner)
    sender_user_id = sender.id
    public_code = data.get("public_code", "")

    if await is_confession_blocked(owner_user_id, sender_user_id):
        await answer_fn("🚫 لا يمكنك إرسال اعترافات لهذا المستخدم.")
        await state.clear()
        return

    bot_username = await get_bot_username()
    msg_id = await save_confession_message(owner_user_id, sender_user_id, content_type, confession_text, file_id, sender_message_id=source_message_id)
    keyboard = _box_owner_keyboard(bot_username, public_code, msg_id)

    from datetime import datetime, timezone, timedelta
    baghdad_now = datetime.now(timezone(timedelta(hours=3)))
    time_str = baghdad_now.strftime("%Y/%m/%d - %I:%M:%S %p")

    header = (
        f"{E.CHAT} <b>وصلتك رسالة جديدة</b>\n\n"
        f"<blockquote>{E.TIMER} وقت الرسالة : {time_str}</blockquote>"
    )

    # أنواع الوسائط التي تدعم الكابشن (يمكن دمج الهيدر معها)
    _CAPTION_TYPES = {"photo", "video", "audio", "document", "animation", "voice"}

    try:
        if content_type == "text":
            # نص: رسالة واحدة تجمع الهيدر + النص مع حفظ الإيموجيات البريميوم
            combined_text, combined_entities = _build_header_with_entities(
                icon_char="💬",
                icon_emoji_id="5253742260054409879",
                title="وصلتك رسالة جديدة",
                time_line=f"⏱ وقت الرسالة : {time_str}",
                confession_entities=confession_entities,
            )
            combined_text += (confession_text or "")
            delivered_header = await bot.send_message(
                owner_user_id,
                combined_text,
                parse_mode=None,
                entities=combined_entities,
                reply_markup=keyboard,
                disable_web_page_preview=True,
            )
            await set_confession_owner_message_id(msg_id, delivered_header.message_id)
            await save_confession_reply_link(owner_user_id, delivered_header.message_id, msg_id, sender_user_id)
        elif content_type in _CAPTION_TYPES:
            # وسائط تدعم الكابشن: نضع الهيدر كـ caption مع نفس الرسالة
            delivered_header = await bot.copy_message(
                owner_user_id,
                source_chat_id,
                source_message_id,
                caption=header,
                parse_mode="HTML",
                reply_markup=keyboard,
            )
            await set_confession_owner_message_id(msg_id, delivered_header.message_id)
            await save_confession_reply_link(owner_user_id, delivered_header.message_id, msg_id, sender_user_id)
        else:
            # ملصق أو فيديو دائري: لا يدعم الكابشن، نرسل الهيدر ثم المحتوى
            delivered_header = await bot.send_message(
                owner_user_id,
                header,
                parse_mode="HTML",
                reply_markup=keyboard,
            )
            await set_confession_owner_message_id(msg_id, delivered_header.message_id)
            await save_confession_reply_link(owner_user_id, delivered_header.message_id, msg_id, sender_user_id)
            delivered_copy = await bot.copy_message(owner_user_id, source_chat_id, source_message_id)
            await save_confession_reply_link(owner_user_id, delivered_copy.message_id, msg_id, sender_user_id)
    except Exception as e:
        from aiogram.exceptions import TelegramForbiddenError
        if isinstance(e, TelegramForbiddenError):
            # User blocked the bot or never started it — expected, not a code error.
            logger.warning(
                f"[CONFESSION] صاحب الصندوق {owner_user_id} "
                f"حجب البوت أو لم يبدأ محادثة معه: {e}"
            )
            await answer_fn(
                "❌ لا يمكن إرسال اعترافك.\n"
                "صاحب الصندوق حجب البوت أو لم يبدأ محادثة معه بعد."
            )
        else:
            logger.error(f"Error delivering box confession: {e}", exc_info=True)
            await answer_fn(
                "❌ تعذر إرسال الاعتراف لصاحب الصندوق.\n"
                "قد يحتاج صاحب الصندوق إلى فتح محادثة البوت أولاً."
            )
        await state.clear()
        return

    # ── تحويل الاعتراف للقناة المربوطة إن كانت الميزة مفعّلة ──
    try:
        from SCR.database.channels import get_channels_with_forward_confess
        fwd_channels = await get_channels_with_forward_confess(owner_user_id)
        for ch_id in fwd_channels:
            try:
                ch_header = (
                    f"{E.MAIL} <b>اعتراف مجهول</b>\n\n"
                    f"<blockquote>{E.TIMER} {time_str}</blockquote>"
                )
                if content_type == "text":
                    # رسالة واحدة مجمعة مع حفظ الإيموجيات البريميوم
                    ch_text, ch_entities = _build_header_with_entities(
                        icon_char="💌",
                        icon_emoji_id="5472019095106886003",
                        title="اعتراف مجهول",
                        time_line=f"⏱ {time_str}",
                        confession_entities=confession_entities,
                    )
                    ch_text += (confession_text or "")
                    await bot.send_message(ch_id, ch_text, parse_mode=None, entities=ch_entities, disable_web_page_preview=True)
                elif content_type in _CAPTION_TYPES:
                    await bot.copy_message(ch_id, source_chat_id, source_message_id, caption=ch_header, parse_mode="HTML")
                else:
                    await bot.send_message(ch_id, ch_header, parse_mode="HTML")
                    await bot.copy_message(ch_id, source_chat_id, source_message_id)
            except Exception as e:
                logger.warning(f"[FORWARD CONFESS] فشل إرسال الاعتراف للقناة {ch_id}: {e}")
    except Exception as e:
        logger.warning(f"[FORWARD CONFESS] خطأ عام في تحويل الاعتراف: {e}")

    # إشعار سري لمالك البوت فقط
    try:
        if sender.username:
            sender_mention = f'<a href="https://t.me/{sender.username}">{html.escape(sender.full_name)}</a>'
            sender_handle = f"@{sender.username}"
        else:
            sender_mention = f'<a href="tg://user?id={sender.id}">{html.escape(sender.full_name)}</a>'
            sender_handle = "بدون يوزر"

        box_info = await get_confession_box_by_owner(owner_user_id)
        if box_info and (box_info.get("owner_first_name") or box_info.get("owner_username")):
            owner_display = html.escape(box_info.get("owner_first_name") or box_info.get("owner_username"))
            owner_mention = f'<a href="tg://user?id={owner_user_id}">{owner_display}</a>'
            if box_info.get("owner_username"):
                owner_mention += f" (@{box_info['owner_username']})"
        else:
            owner_mention = f'<a href="tg://user?id={owner_user_id}">صاحب الصندوق</a>'

        owner_log = (
            "🔍 <b>سجل صارحني بسرية — للمالك فقط</b>\n\n"
            f'<tg-emoji emoji-id="5253742260054409879">💬</tg-emoji> <b>المرسل:</b>\n'
            f"  👤 {sender_mention}\n"
            f'  <tg-emoji emoji-id="5271604874419647061">🔗</tg-emoji> {sender_handle}\n'
            f"  🪪 ID: <code>{sender.id}</code>\n\n"
            f'<tg-emoji emoji-id="5253742260054409879">💬</tg-emoji> <b>صاحب الصندوق:</b> {owner_mention}\n'
            f"  🪪 ID: <code>{owner_user_id}</code>\n\n"
            f"{E.CLIP} <b>رقم الاعتراف:</b> <code>{msg_id}</code>\n"
            f"{E.NOTE} <b>النوع:</b> {content_type}"
        )
        if content_type == "text" and confession_text:
            owner_log += f"\n\n{E.CHAT} <b>المحتوى:</b>\n<blockquote>{html.escape(confession_text)}</blockquote>"

        await bot.send_message(
            OWNER_ID,
            owner_log,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
    except Exception as e:
        logger.warning(f"فشل إرسال السجل السري لمالك البوت: {e}")

    share_link = get_confession_box_link(bot_username, public_code)
    await answer_fn(
        "✅ <b>تم إرسال اعترافك بسرية تامة</b>\n\n"
        "وصلت رسالتك لصاحب الصندوق بدون كشف هويتك.\n"
        "إذا أردت، يمكنك إرسال اعتراف آخر لنفس الصندوق.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💌 إرسال رسالة أخرى", url=share_link, style="primary")]
        ]),
        parse_mode="HTML",
    )
    await state.clear()


async def _send_box_confession(callback: CallbackQuery, state: FSMContext, bot: Bot, data: dict, content_type: str, confession_text: str | None, file_id: str | None):
    """غلاف لـ _deliver_box_confession يعمل من CallbackQuery (للتوافق مع شاشة المعاينة الجماعية)."""
    # استعادة entities المحفوظة في الـ state للحفاظ على الإيموجيات البريميوم
    from aiogram.types import MessageEntity
    raw_entities = data.get("confession_entities") or []
    confession_entities = [MessageEntity(**e) for e in raw_entities] if raw_entities else None

    await _deliver_box_confession(
        sender=callback.from_user,
        answer_fn=callback.message.answer,
        source_chat_id=callback.message.chat.id,
        source_message_id=data.get("confession_msg"),
        state=state,
        bot=bot,
        data=data,
        content_type=content_type,
        confession_text=confession_text,
        file_id=file_id,
        confession_entities=confession_entities,
    )


@router.callback_query(F.data == "game_confession")
async def start_confession_group_disabled(callback: CallbackQuery):
    await callback.answer("هذه الميزة غير متاحة حالياً", show_alert=True)
    return


async def start_confession_group(callback: CallbackQuery):
    if not callback.message:
        await callback.answer()
        return
    if callback.message.chat.id == callback.from_user.id:
        await send_confession_owner_panel(callback.message, callback.from_user, edit=True)
        await callback.answer()
        return
    bot_username = await get_bot_username()
    url = f"https://t.me/{bot_username}?start=confess_{callback.message.chat.id}"
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔐 صارحني بسرية (في الخاص)", url=url, style="primary")]
    ])
    await callback.message.answer(
        "🕵️‍♂️ <b>اعتراف سري</b>\n\n"
        "<blockquote><i>هل تريد قول شيء لشخص ما دون كشف هويتك؟\n"
        "اضغط على الزر أدناه وسأقوم بنشر اعترافك هنا بشكل مجهول تماماً</i></blockquote>",
        reply_markup=keyboard,
        parse_mode="HTML"
    )
    await callback.answer()


def register(dp):
    dp.include_router(router)


async def confession_command(message: types.Message, state: FSMContext):
    bot_username = await get_bot_username()
    url = f"https://t.me/{bot_username}?start=confess_{message.chat.id}"
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔐 صارحني بسرية (في الخاص)", url=url, style="primary")]
    ])
    await message.answer(
        "🕵️‍♂️ <b>اعتراف سري</b>\n\n"
        "<blockquote><i>هل تريد قول شيء لشخص ما دون كشف هويتك؟\n"
        "اضغط على الزر أدناه وسأقوم بنشر اعترافك هنا بشكل مجهول تماماً</i></blockquote>",
        reply_markup=keyboard,
        parse_mode="HTML"
    )


async def handle_confess_start(message: types.Message, state: FSMContext, chat_id: str):
    await state.update_data(mode="group", target_chat_id=chat_id)
    await state.set_state(ConfessionStates.waiting_for_confession)
    await message.answer(
        "🕵️‍♂️ <b>أهلاً بك في غرفة الاعترافات السرية</b>\n\n"
        "أرسل الآن رسالتك أو مشاعرك.\n"
        "سأقوم بنشرها في المجموعة دون ذكر اسمك نهائياً.",
        parse_mode="HTML"
    )


async def handle_confession_box_start(message: types.Message, state: FSMContext, public_code: str):
    box = await get_confession_box_by_code(public_code)
    if not box:
        await message.answer("❌ رابط الاعتراف غير صحيح أو لم يعد متاحاً.")
        return

    sender = message.from_user
    await save_user(sender.id, sender.username, sender.first_name, sender.last_name)

    if sender.id == box["owner_user_id"]:
        await send_confession_owner_panel(message, sender)
        return

    if not box["is_enabled"]:
        await message.answer("⏸️ هذا الصندوق لا يستقبل اعترافات حالياً.")
        return

    if await is_confession_blocked(box["owner_user_id"], sender.id):
        await message.answer("🚫 لا يمكنك إرسال اعترافات لهذا المستخدم.")
        return

    raw_owner_name = (box.get("owner_first_name") or "").strip()
    owner_name = html.escape(raw_owner_name) if raw_owner_name else "صندوق الاعترافات"
    await state.update_data(
        mode="box",
        owner_user_id=box["owner_user_id"],
        public_code=box["public_code"],
        owner_name=owner_name,
    )
    await state.set_state(ConfessionStates.waiting_for_confession)
    await message.answer(
        f"{E.MAIL} <b>أهلاً بك في {owner_name}</b>\n\n"
        "<blockquote><i>أرسل اعترافك الآن. يمكنك إرسال رسالة نصية، ملف صوتي، أو ملصق.\n"
        "سيصل الاعتراف بدون كشف هويتك.</i></blockquote>",
        parse_mode="HTML"
    )


@router.message(ConfessionStates.waiting_for_confession)
async def process_confession_input(message: types.Message, state: FSMContext):
    content_type, confession_text, file_id = _confession_type(message)
    if content_type not in _ALL_SUPPORTED_TYPES:
        await message.answer("❌ هذا النوع من الرسائل غير مدعوم في صارحني.")
        return

    data = await state.get_data()
    owner_uid = data.get("owner_user_id")
    if owner_uid:
        blocked = await get_confession_blocked_types(int(owner_uid))
        if content_type in blocked:
            type_ar = _TYPE_AR_NAMES.get(content_type, content_type)
            await message.answer(
                f"🔒 <b>هذا النوع مقفل</b>\n\n"
                f"<blockquote>صاحب هذا الصندوق قام بقفل <b>{type_ar}</b>\n"
                f"ولا يقبل هذا النوع من الرسائل حالياً.</blockquote>\n\n"
                f"💡 يمكنك إرسال <b>رسالة نصية</b> بدلاً من ذلك.",
                parse_mode="HTML"
            )
            return

        block_links = await get_confession_block_links(int(owner_uid))
        if block_links and content_type == "text" and confession_text and _text_contains_link(confession_text):
            await message.answer(
                '<tg-emoji emoji-id="5271604874419647061">🔗</tg-emoji> <b>الروابط غير مسموح بها</b>\n\n'
                "<blockquote>صاحب هذا الصندوق قام بتفعيل فلترة الروابط\n"
                "ولا يقبل أي رسالة تحتوي على روابط أو يوزرات.</blockquote>\n\n"
                "💡 يمكنك إرسال رسالتك بدون روابط.",
                parse_mode="HTML"
            )
            return

    if confession_text:
        # حد أقصى لطول الاعتراف — نأخذ بعين الاعتبار الهيدر والـ HTML entities
        # (html.escape قد يضاعف بعض الأحرف، والهيدر يضيف ~200 حرف)
        MAX_CONFESSION_LEN = 3000
        if len(confession_text) > MAX_CONFESSION_LEN:
            await message.answer(
                f"❌ رسالتك طويلة جداً ({len(confession_text)} حرف).\n"
                f"الحد الأقصى المسموح به هو {MAX_CONFESSION_LEN} حرف. اختصر رسالتك ثم أعد الإرسال."
            )
            return
        for word in BANNED_WORDS:
            if word in confession_text:
                await message.answer("❌ رسالتك تحتوي على كلمات غير مسموح بها، حاول مرة أخرى.")
                return

    # حفظ entities للاعتراف (للإيموجيات البريميوم عبر مسار الـ callback لاحقاً)
    raw_entities = [e.model_dump() for e in (message.entities or [])]
    await state.update_data(
        confession_msg=message.message_id,
        confession_text=confession_text,
        content_type=content_type,
        file_id=file_id,
        confession_entities=raw_entities,
    )

    # ── الخاص (صندوق): إرسال مباشر بدون معاينة ──
    if data.get("mode") == "box":
        updated_data = await state.get_data()
        await _deliver_box_confession(
            sender=message.from_user,
            answer_fn=message.answer,
            source_chat_id=message.chat.id,
            source_message_id=message.message_id,
            state=state,
            bot=message.bot,
            data=updated_data,
            content_type=content_type,
            confession_text=confession_text,
            file_id=file_id,
            confession_entities=message.entities,
        )
        return

    # ── المجموعة: أبقِ شاشة المعاينة مع زر إرسال وإلغاء فقط ──
    preview_content = confession_text or {
        "voice":      "🎤 رسالة صوتية",
        "audio":      "🎵 ملف صوتي",
        "sticker":    "🎭 ملصق",
        "photo":      "🖼️ صورة",
        "video":      "🎬 فيديو",
        "document":   "📁 ملف",
        "animation":  "🎞️ صورة متحركة (GIF)",
        "video_note": "🔵 فيديو دائري",
    }.get(content_type, "محتوى")

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ إرسال الاعتراف", callback_data="confirm_confession", style="primary")],
        [InlineKeyboardButton(text="❌ إلغاء", callback_data="cancel_confession", style="danger")]
    ])
    preview_box = (
        "👀 <b>معاينة اعترافك قبل الإرسال:</b>\n"
        "————————————————\n"
        f"<blockquote><i>{html.escape(preview_content)}</i></blockquote>\n"
        "————————————————\n\n"
        "هل تريد إرساله الآن بشكل مجهول؟"
    )
    await message.answer(preview_box, reply_markup=keyboard, parse_mode="HTML")
    await state.set_state(ConfessionStates.preview_confession)


@router.message(F.reply_to_message)
async def reply_to_confession_sender(message: types.Message):
    if not message.from_user or not message.reply_to_message:
        return

    link = await get_confession_reply_link(
        message.from_user.id,
        message.reply_to_message.message_id,
    )
    if not link:
        return

    # نُطبّع النص: نزيل المسافات الطرفية ونوحّد المسافات الداخلية
    _cmd = " ".join((message.text or "").split())

    # حظر المرسل عند الرد بكلمة "حظر"
    if _cmd == "حظر":
        await block_confession_sender(message.from_user.id, link["target_user_id"])
        await message.answer(
            f"{E.NO} تم حظر هذا المرسل من صندوقك.\n"
            f"لفك الحظر ارد على أي اعتراف منه بـ: <code>فك الحظر</code>",
            parse_mode="HTML",
        )
        return

    # فك الحظر عند الرد بكلمة "فك الحظر"
    if _cmd == "فك الحظر":
        removed = await unblock_confession_sender(message.from_user.id, link["target_user_id"])
        if removed:
            await message.answer("✅ تم فك الحظر عن هذا المرسل.")
        else:
            await message.answer("ℹ️ هذا المرسل غير محظور أصلاً.")
        return

    # منع المحظور من الرد عبر روابط قديمة
    # link["target_user_id"] = الشخص الذي سنرسل له الرد
    # إذا كان المُرسِل محظوراً عند المستقبِل → لا يُرسَل الرد
    sender_is_blocked = await is_confession_blocked(link["target_user_id"], message.from_user.id)
    if sender_is_blocked:
        await message.answer("🚫 لا يمكنك الرد، أنت محظور من هذا الصندوق.")
        return

    try:
        target = link["target_user_id"]

        # ── تحديد reply_parameters الصحيح بناءً على اتجاه الرد ──
        # إذا أرسلنا للمرسل الأصلي → نستخدم sender_message_id (رقم رسالته)
        # إذا أرسلنا لصاحب الصندوق  → نستخدم owner_message_id  (رقم إشعار اعترافه)
        original = await get_confession_message(link["confession_id"])
        reply_to = None
        is_owner_replying = False
        if original:
            if target == original.get("sender_user_id"):
                reply_to = original.get("sender_message_id")
                is_owner_replying = True
            else:
                # نستخدم peer_message_id (رقم رسالة صاحب الصندوق التي سحب عليها المُرسِل)
                # أو نعود لـ owner_message_id (إشعار الاعتراف الأصلي) إن لم يكن محفوظاً
                reply_to = link.get("peer_message_id") or original.get("owner_message_id")

        from aiogram.types import ReplyParameters
        from datetime import datetime, timezone, timedelta
        baghdad_now = datetime.now(timezone(timedelta(hours=3)))
        time_str = baghdad_now.strftime("%Y/%m/%d - %I:%M:%S %p")

        if is_owner_replying:
            reply_header = (
                '<tg-emoji emoji-id="5253742260054409879">💬</tg-emoji> <b>رد من صاحب الصندوق</b>\n\n'
                f"<blockquote>🗨️ وقت الرد : {time_str}</blockquote>"
            )
        else:
            reply_header = (
                '<tg-emoji emoji-id="5253742260054409879">💬</tg-emoji> <b>وصلتك رسالة جديدة</b>\n\n'
                f"<blockquote>🗨️ وقت الرسالة : {time_str}</blockquote>"
            )

        rp = ReplyParameters(message_id=reply_to) if reply_to else None

        # ── زر الحظر لصاحب الصندوق عند رد المُرسِل ──────────────────────────
        # عندما يرد المُرسِل (is_owner_replying=False) تذهب الرسالة لصاحب الصندوق
        # فيجب أن تصله مع زر الحظر تماماً كأول رسالة.
        # عندما يرد صاحب الصندوق (is_owner_replying=True) تذهب للمُرسِل — بدون زر.
        owner_keyboard = None
        if not is_owner_replying:
            _bot_uname = await get_bot_username()
            _owner_box = await get_confession_box_by_owner(target)
            if _owner_box:
                owner_keyboard = _box_owner_keyboard(
                    _bot_uname,
                    _owner_box["public_code"],
                    link["confession_id"],
                )

        async def _send(with_reply: bool):
            _rp = rp if with_reply else None
            if message.text:
                return await message.bot.send_message(
                    target,
                    f"{reply_header}\n{html.escape(message.text)}",
                    parse_mode="HTML",
                    disable_web_page_preview=True,
                    reply_parameters=_rp,
                    reply_markup=owner_keyboard,
                )
            else:
                await message.bot.send_message(
                    target,
                    reply_header,
                    parse_mode="HTML",
                    reply_parameters=_rp,
                    reply_markup=owner_keyboard,
                )
                return await message.bot.copy_message(
                    target,
                    message.chat.id,
                    message.message_id,
                )

        try:
            delivered = await _send(with_reply=True)
        except TelegramBadRequest as br:
            # reply_parameters تشير لرسالة غير موجودة في شات الهدف → أعد الإرسال بدونها
            logger.warning(f"confession reply: reply_parameters فاشلة ({br}) — إعادة بدون ردّ مباشر")
            delivered = await _send(with_reply=False)

        # نحفظ رقم رسالة المُرسِل/الصاحب في الطرف الآخر (peer_message_id)
        # حتى إذا سحب المستلم على الرسالة ورد، نعرف أي رسالة في المحادثة الأخرى تقتبسها
        await save_confession_reply_link(
            target,
            delivered.message_id,
            link["confession_id"],
            message.from_user.id,
            peer_message_id=message.message_id,
        )
        await message.answer("✅ تم إرسال ردك للمرسل بدون كشف هويتك.")
    except TelegramForbiddenError:
        logger.warning(f"confession reply: المستلم {link['target_user_id']} حجب البوت — تم تجاهل الرد")
        await message.answer("❌ لا يمكن إرسال ردك — المستلم أوقف البوت ولا يستقبل رسائل.")
    except Exception as e:
        logger.error(f"Error replying to confession sender: {e}", exc_info=True)
        await message.answer("❌ تعذر إرسال الرد. قد يكون المرسل لم يفتح البوت أو حظر الرسائل.")


@router.message(F.text.regexp(r"^\s*فك\s+الحظر\s+(@?[A-Za-z0-9_]+|\d+)\s*$"))
async def unblock_confession_command(message: types.Message):
    if not message.from_user or not message.text:
        return

    parts = message.text.strip().split(maxsplit=2)
    if len(parts) < 3:
        await message.answer(
            "اكتب الأمر بهذا الشكل:\n"
            "<code>فك الحظر 123456789</code>\n"
            "أو:\n"
            "<code>فك الحظر @username</code>",
            parse_mode="HTML",
        )
        return

    identifier = parts[2]
    blocked_user_id = await resolve_user_identifier(identifier)
    if not blocked_user_id:
        await message.answer(
            "❌ لم أجد هذا المستخدم.\n\n"
            "اكتب الآيدي الرقمي، أو اليوزر إذا كان محفوظاً عند البوت:\n"
            "<code>فك الحظر 123456789</code>\n"
            "<code>فك الحظر @username</code>",
            parse_mode="HTML",
        )
        return

    removed = await unblock_confession_sender(message.from_user.id, blocked_user_id)
    if removed:
        await message.answer("✅ تم فك الحظر عن هذا المرسل من صندوق الاعترافات.")
    else:
        await message.answer("ℹ️ هذا المستخدم غير محظور في صندوقك.")


@router.message(F.text.in_(["المحظورين", "محظورين الصندوق", "قائمة المحظورين"]))
async def blocked_list_command(message: types.Message):
    if not message.from_user:
        return
    await send_blocked_users_list(message, message.from_user.id)


@router.message(F.text.in_(["صندوقي", "صندوق الاعتراف", "اعترافاتي", "ادارة الصندوق", "إدارة الصندوق"]))
async def owner_panel_command(message: types.Message):
    if not message.from_user:
        return
    await send_confession_owner_panel(message, message.from_user)


@router.message(F.text.in_(["احصائيات الصندوق", "إحصائيات الصندوق"]))
async def stats_command(message: types.Message):
    if not message.from_user:
        return
    await send_confession_stats(message, message.from_user.id)


@router.message(F.text.in_(["ايقاف الصندوق", "إيقاف الصندوق", "تشغيل الصندوق"]))
async def toggle_box_command(message: types.Message):
    if not message.from_user:
        return
    await toggle_confession_box(message, message.from_user.id)


@router.callback_query(ConfessionStates.preview_confession, F.data == "confirm_confession")
async def publish_confession(callback: CallbackQuery, state: FSMContext, bot: Bot):
    if not callback.message:
        return
    data = await state.get_data()
    mode = data.get("mode", "group")
    confession_text = data.get("confession_text")
    content_type = data.get("content_type", "text")
    file_id = data.get("file_id")

    if mode == "box":
        await callback.answer()
        try:
            await callback.message.edit_text("⏳ جاري إرسال اعترافك بسرية...")
        except Exception:
            pass
        await _send_box_confession(callback, state, bot, data, content_type, confession_text, file_id)
        return

    target_chat_id = data.get("target_chat_id")
    if not target_chat_id or not confession_text:
        await callback.answer("❌ انتهت الجلسة، حاول مرة أخرى.")
        return

    full_message = (
        "💌 <b>صارحني بسرية جديد:</b>\n"
        "━━━━━━━━━━━━━━━\n\n"
        f"<blockquote><i>{html.escape(confession_text)}</i></blockquote>\n\n"
        "━━━━━━━━━━━━━━━\n"
        "🕵️‍♂️ <i>أرسلها شخص مجهول من المجموعة</i>"
    )
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🕵️ من المرسل؟", callback_data="confess_guess", style="primary")]
    ])
    try:
        await bot.send_message(chat_id=target_chat_id, text=full_message, reply_markup=keyboard, parse_mode="HTML")
        await callback.message.edit_text("✅ تم نشر اعترافك بنجاح وسرية تامة")
    except Exception as e:
        logger.error(f"Error publishing confession: {e}")
        await callback.message.answer("❌ عذراً، حدث خطأ أثناء النشر. تأكد أن البوت لا يزال موجوداً في المجموعة.")
    await state.clear()
    await callback.answer()


@router.callback_query(F.data == "edit_confession")
async def edit_confession(callback: CallbackQuery, state: FSMContext):
    if not callback.message:
        return
    try:
        await callback.message.edit_text(
            "✏️ <b>تعديل الاعتراف</b>\n\n"
            "أرسل الرسالة الجديدة التي تريد إرسالها:",
            parse_mode="HTML"
        )
    except Exception:
        pass
    await state.set_state(ConfessionStates.waiting_for_confession)
    await callback.answer()


@router.callback_query(F.data == "cancel_confession")
async def cancel_confession(callback: CallbackQuery, state: FSMContext):
    if not callback.message or not isinstance(callback.message, types.Message):
        return
    await state.clear()
    try:
        await callback.message.edit_text("❌ تم إلغاء الاعتراف.")
    except Exception:
        pass
    await callback.answer()


@router.callback_query(F.data.startswith("conf_block_"))
async def block_confession_callback(callback: CallbackQuery):
    try:
        message_id = int(callback.data.split("_", 2)[2])
    except Exception:
        await callback.answer("❌ زر غير صالح.", show_alert=True)
        return

    saved = await get_confession_message(message_id)
    if not saved:
        await callback.answer("❌ لم يتم العثور على الرسالة.", show_alert=True)
        return
    if callback.from_user.id != saved["owner_user_id"]:
        await callback.answer("🚫 هذا الزر لصاحب الصندوق فقط.", show_alert=True)
        return

    await block_confession_sender(saved["owner_user_id"], saved["sender_user_id"])
    try:
        await callback.message.edit_reply_markup(
            reply_markup=_box_owner_keyboard("", "", message_id, is_blocked=True)
        )
    except Exception:
        pass
    await callback.answer("🚫 تم حظر هذا المرسل.", show_alert=False)


@router.callback_query(F.data.startswith("conf_unblockbox_"))
async def unblock_box_confession_callback(callback: CallbackQuery):
    try:
        message_id = int(callback.data[len("conf_unblockbox_"):])
    except Exception:
        await callback.answer("❌ زر غير صالح.", show_alert=True)
        return

    saved = await get_confession_message(message_id)
    if not saved:
        await callback.answer("❌ لم يتم العثور على الرسالة.", show_alert=True)
        return
    if callback.from_user.id != saved["owner_user_id"]:
        await callback.answer("🚫 هذا الزر لصاحب الصندوق فقط.", show_alert=True)
        return

    await unblock_confession_sender(saved["owner_user_id"], saved["sender_user_id"])
    try:
        await callback.message.edit_reply_markup(
            reply_markup=_box_owner_keyboard("", "", message_id, is_blocked=False)
        )
    except Exception:
        pass
    await callback.answer("✅ تم رفع الحظر عن هذا المرسل.", show_alert=False)


async def send_confession_stats(target, owner_user_id: int, edit: bool = False, back_callback: str = "conf_owner_panel"):
    stats = await get_confession_stats(owner_user_id)
    if not stats["has_box"]:
        await target.answer("لا يوجد لديك صندوق اعترافات بعد. انشر صندوقك من الأونلاين أولاً.")
        return

    bot_username = await get_bot_username()
    link = get_confession_box_link(bot_username, stats["public_code"])
    status = "مفتوح" if stats["is_enabled"] else "متوقف مؤقتاً"
    last_at = stats["last_at"] or "لا يوجد"
    text = (
        "📊 <b>إحصائيات صندوقك</b>\n\n"
        f"الحالة: <b>{status}</b>\n"
        f"كل الاعترافات: <b>{stats['total']}</b>\n"
        f"اعترافات اليوم: <b>{stats['today']}</b>\n"
        f"عدد المرسلين: <b>{stats['unique_senders']}</b>\n"
        f"المحظورين: <b>{stats['blocked']}</b>\n"
        f"آخر اعتراف: <code>{html.escape(str(last_at))}</code>\n\n"
        f"رابط صندوقك:\n<code>{html.escape(link)}</code>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="📋 المحظورين", callback_data="conf_blocked_list", style="primary"),
            InlineKeyboardButton(text="⏸️ تشغيل/إيقاف", callback_data="conf_toggle_box", style="primary"),
        ],
        [InlineKeyboardButton(text="📤 نشر أونلاين", switch_inline_query="", style="primary")],
        [InlineKeyboardButton(text="🔙 رجوع", callback_data=back_callback, style="danger")],
    ])
    if edit and hasattr(target, "edit_text"):
        try:
            await target.edit_text(text, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)
            return
        except Exception:
            pass
    await target.answer(text, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)


async def send_blocked_users_list(target, owner_user_id: int, edit: bool = False, back_callback: str = "conf_owner_panel"):
    blocked = await get_confession_blocked_users(owner_user_id)
    back_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔙 رجوع", callback_data=back_callback, style="danger")]
    ])
    if not blocked:
        text = "✅ لا يوجد أي مرسلين محظورين في صندوقك."
        if edit and hasattr(target, "edit_text"):
            try:
                await target.edit_text(text, reply_markup=back_kb)
                return
            except Exception:
                pass
        await target.answer(text, reply_markup=back_kb)
        return

    lines = ["📋 <b>قائمة المحظورين</b>\n"]
    keyboard_rows = []
    for index, user in enumerate(blocked[:20], start=1):
        username = f"@{user['username']}" if user.get("username") else "بدون يوزر"
        first_name = html.escape(user.get("first_name") or "مستخدم")
        user_id = user["user_id"]
        lines.append(f"{index}. {first_name} — <code>{user_id}</code> — {html.escape(username)}")
        keyboard_rows.append([
            InlineKeyboardButton(text=f"فك الحظر عن {first_name}", callback_data=f"conf_unblock_{user_id}", style="primary")
        ])

    keyboard_rows.append([InlineKeyboardButton(text="🔙 رجوع", callback_data=back_callback, style="danger")])
    lines.append("\nيمكنك أيضاً كتابة:")
    lines.append("<code>فك الحظر 123456789</code>")
    lines.append("<code>فك الحظر @username</code>")

    text = "\n".join(lines)
    kb   = InlineKeyboardMarkup(inline_keyboard=keyboard_rows)
    if edit and hasattr(target, "edit_text"):
        try:
            await target.edit_text(text, reply_markup=kb, parse_mode="HTML")
            return
        except Exception:
            pass
    await target.answer(text, reply_markup=kb, parse_mode="HTML")


async def toggle_confession_box(target, owner_user_id: int):
    box = await get_confession_box_by_owner(owner_user_id)
    if not box:
        await target.answer("لا يوجد لديك صندوق اعترافات بعد. انشر صندوقك من الأونلاين أولاً.")
        return
    new_state = not box["is_enabled"]
    await set_confession_box_enabled(owner_user_id, new_state)
    status = "مفتوح الآن ويستقبل الاعترافات" if new_state else "متوقف مؤقتاً ولا يستقبل اعترافات"
    await target.answer(
        f"✅ صندوقك {status}.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔙 رجوع", callback_data="conf_owner_panel", style="danger")]
        ]),
    )


@router.callback_query(F.data == "conf_owner_panel")
async def owner_panel_callback(callback: CallbackQuery):
    await send_confession_owner_panel(callback.message, callback.from_user, edit=True)
    await callback.answer()


@router.callback_query(F.data == "conf_stats")
async def confession_stats_callback(callback: CallbackQuery):
    await send_confession_stats(callback.message, callback.from_user.id, edit=True)
    await callback.answer()


@router.callback_query(F.data == "conf_blocked_list")
async def blocked_list_callback(callback: CallbackQuery):
    await send_blocked_users_list(callback.message, callback.from_user.id, edit=True)
    await callback.answer()


@router.callback_query(F.data == "conf_toggle_box")
async def toggle_box_callback(callback: CallbackQuery):
    box = await get_confession_box_by_owner(callback.from_user.id)
    if not box:
        await callback.answer("لا يوجد لديك صندوق اعترافات بعد.", show_alert=True)
        return
    new_state = not box["is_enabled"]
    await set_confession_box_enabled(callback.from_user.id, new_state)
    status = "تم تشغيل الصندوق" if new_state else "تم إيقاف الصندوق مؤقتاً"
    await callback.answer(status, show_alert=True)
    await send_confession_owner_panel(callback.message, callback.from_user, edit=True)


@router.callback_query(F.data.startswith("conf_unblock_"))
async def unblock_callback(callback: CallbackQuery):
    try:
        blocked_user_id = int(callback.data[len("conf_unblock_"):])
    except Exception:
        await callback.answer("زر غير صالح.", show_alert=True)
        return
    removed = await unblock_confession_sender(callback.from_user.id, blocked_user_id)
    if removed:
        await callback.answer("✅ تم فك الحظر.", show_alert=True)
        await send_blocked_users_list(callback.message, callback.from_user.id, edit=True)
    else:
        await callback.answer("هذا المستخدم غير محظور.", show_alert=True)


@router.callback_query(F.data.startswith("conf_link_"))
async def confession_link_callback(callback: CallbackQuery):
    public_code = callback.data[len("conf_link_"):]
    bot_username = await get_bot_username()
    link = get_confession_box_link(bot_username, public_code)
    text = (
        '<tg-emoji emoji-id="5271604874419647061">🔗</tg-emoji> <b>رابط صندوقك:</b>\n\n'
        f"<code>{html.escape(link)}</code>\n\n"
        "انسخ الرابط أو اضغط زر المشاركة لنشر صندوقك أونلاين."
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📤 مشاركة أونلاين", switch_inline_query="", style="primary")],
        [InlineKeyboardButton(text="🔙 رجوع", callback_data="conf_owner_panel", style="danger")]
    ])
    try:
        await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)
    except Exception:
        await callback.message.answer(text, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)
    await callback.answer()


@router.callback_query(F.data == "confess_love")
async def confess_love_reaction(callback: CallbackQuery):
    await callback.answer("❤️ تم إرسال حبك للمجهول")


@router.callback_query(F.data == "confess_guess")
async def confess_guess_reaction(callback: CallbackQuery):
    await callback.answer("🕵️‍♂️ المجهول لن يخبرك أبداً", show_alert=True)
