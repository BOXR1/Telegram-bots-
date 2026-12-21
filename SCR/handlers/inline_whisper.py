"""
ميزة الهمسة الإنلاين — Inline Secret Whisper

المستخدم يكتب @BOT_USERNAME ثم النص في أي محادثة، فتظهر أربعة خيارات:
  1. همسة للجميع   — كل من يضغط الزر يرى النص
  2. همسة سرية     — أول شخص يضغط فقط يرى النص، ثم تُقفل مع اسم القارئ
  3. همسة خاصة     — شخص محدد بـ @username فقط يرى النص
  4. همسة مؤقتة    — تنتهي بعد مدة يختارها المرسل (5 / 30 / 60 دقيقة)
"""

import asyncio
import html
import logging
import re
import secrets
import string
import time

from aiogram import F
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    CallbackQuery,
    InlineQueryResultArticle,
    InputTextMessageContent,
    LinkPreviewOptions,
)

from SCR.database import get_db_pool

_TWEMOJI      = "https://cdnjs.cloudflare.com/ajax/libs/twemoji/14.0.2/72x72"
_THUMB_PUBLIC  = f"{_TWEMOJI}/1f513.png"   # 🔓
_THUMB_SECRET  = f"{_TWEMOJI}/1f512.png"   # 🔒
_THUMB_PRIVATE = f"{_TWEMOJI}/1f510.png"   # 🔐
_THUMB_TEMP    = f"{_TWEMOJI}/23f3.png"    # ⏳

logger = logging.getLogger(__name__)

MAX_WHISPER_LEN = 200
WHISPER_TTL     = 24 * 60 * 60   # 24 ساعة للهمسات العادية
_POPUP_LIMIT    = 195             # حد نص popup في Telegram (الرسمي 200)

# خيارات المدة للهمسة المؤقتة: (ثواني، وصف عربي، معرف قصير)
TEMP_DURATIONS = [
    (5  * 60, "5 دقائق",  "5m"),
    (30 * 60, "30 دقيقة", "30m"),
    (60 * 60, "ساعة",     "1h"),
]

_TABLES_READY = False
_TABLES_LOCK  = asyncio.Lock()


# ──────────────────────────── مساعدات ────────────────────────────

def _trunc(text: str, limit: int = _POPUP_LIMIT) -> str:
    """يقصّر النص ليناسب حد Telegram popup (200 حرف)"""
    if len(text) <= limit:
        return text
    return text[:limit - 1] + "…"


def _popup(sender: str, content: str, suffix: str = "") -> str:
    """يبني نص popup محدود الطول"""
    base = f"💬 {content}"
    if suffix:
        full = f"{base}\n\n{suffix}"
        if len(full) <= _POPUP_LIMIT:
            return full
        # قلّص المحتوى لو الكل لا يتسع
        available = _POPUP_LIMIT - len("💬 ") - len(f"\n\n{suffix}") - 1
        return f"💬 {content[:max(0, available)]}…\n\n{suffix}"
    return _trunc(base)


# ──────────────────────────── قاعدة البيانات ────────────────────────────

async def _ensure_tables():
    global _TABLES_READY
    if _TABLES_READY:
        return
    async with _TABLES_LOCK:
        if _TABLES_READY:
            return
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            # الجدول الكامل — يشمل sent منذ البداية
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS inline_whispers (
                    id              TEXT PRIMARY KEY,
                    content         TEXT NOT NULL,
                    sender_id       INTEGER NOT NULL,
                    sender_name     TEXT,
                    whisper_type    TEXT NOT NULL,
                    target_username TEXT,
                    read_by         INTEGER,
                    reader_name     TEXT,
                    read_at         INTEGER,
                    inline_msg_id   TEXT,
                    expires_at      INTEGER,
                    notified        INTEGER NOT NULL DEFAULT 0,
                    sent            INTEGER NOT NULL DEFAULT 0,
                     view_count      INTEGER NOT NULL DEFAULT 0,
                    created_at      INTEGER NOT NULL
                )
            """)
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS inline_whisper_views (
                    whisper_id  TEXT NOT NULL,
                    user_id     INTEGER NOT NULL,
                    viewed_at   INTEGER NOT NULL,
                    PRIMARY KEY (whisper_id, user_id)
                )
            """)
            # ترحيل قواعد البيانات القديمة
            for col_def in (
                "reader_name TEXT",
                "inline_msg_id TEXT",
                "expires_at INTEGER",
                "notified INTEGER NOT NULL DEFAULT 0",
                "sent INTEGER NOT NULL DEFAULT 0",
                 "view_count INTEGER NOT NULL DEFAULT 0",
            ):
                try:
                    await conn.execute(
                        f"ALTER TABLE inline_whispers ADD COLUMN {col_def}"
                    )
                except Exception:
                    pass
            await conn.commit()
        _TABLES_READY = True


def _new_id(length: int = 10) -> str:
    alpha = string.ascii_letters + string.digits
    return "".join(secrets.choice(alpha) for _ in range(length))


async def create_inline_whisper(
    content: str,
    sender_id: int,
    sender_name: str,
    whisper_type: str,
    target_username: str | None = None,
    temp_ttl_secs: int | None = None,
) -> str:
    await _ensure_tables()
    pool = await get_db_pool()
    now     = int(time.time())
    expires = now + (temp_ttl_secs if temp_ttl_secs is not None else WHISPER_TTL)
    async with pool.write_connection() as conn:
        for _ in range(5):
            wid = _new_id()
            try:
                await conn.execute(
                    """INSERT INTO inline_whispers
                       (id, content, sender_id, sender_name, whisper_type,
                        target_username, expires_at, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (wid, content, sender_id, sender_name,
                     whisper_type, target_username, expires, now)
                )
                await conn.commit()
                return wid
            except Exception as e:
                if "UNIQUE" not in str(e).upper():
                    raise
    raise RuntimeError("تعذر إنشاء همسة إنلاين")


async def get_inline_whisper(wid: str) -> dict | None:
    await _ensure_tables()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute(
            """SELECT id, content, sender_id, sender_name, whisper_type,
                      target_username, read_by, reader_name, read_at,
                       inline_msg_id, expires_at, notified, view_count
               FROM inline_whispers WHERE id = ?""",
            (wid,)
        )
        row = await cur.fetchone()
        if not row:
            return None
        now        = int(time.time())
        expires_at = row[10]
        is_expired = bool(expires_at and now > expires_at)
        wtype      = row[4]
        # الهمسات العادية المنتهية → غير موجودة
        if is_expired and wtype != "temp":
            return None
        return {
            "id": row[0], "content": row[1],
            "sender_id": row[2], "sender_name": row[3],
            "whisper_type": wtype, "target_username": row[5],
            "read_by": row[6], "reader_name": row[7],
            "read_at": row[8], "inline_msg_id": row[9],
            "expires_at": expires_at, "notified": row[11],
             "view_count": row[12] or 0,
            "is_expired": is_expired,
        }


async def update_inline_msg_id(wid: str, inline_msg_id: str):
    """يُستدعى عند chosen_inline_result — يُثبّت الرسالة ويعلّمها كـ 'مُرسَلة'"""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            "UPDATE inline_whispers SET inline_msg_id = ?, sent = 1 WHERE id = ?",
            (inline_msg_id, wid)
        )
        await conn.commit()


async def mark_read(wid: str, user_id: int, reader_name: str) -> bool:
    """
    يُعلّم الهمسة كمقروءة — يعيد True فقط إذا نجح (لم يسبق قراءتها).
    يستخدم UPDATE مشروط لتجنب race condition.
    """
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute(
            """UPDATE inline_whispers
               SET read_by = ?, reader_name = ?, read_at = ?
               WHERE id = ? AND read_by IS NULL""",
            (user_id, reader_name, int(time.time()), wid)
        )
        await conn.commit()
        return cur.rowcount > 0  # type: ignore[union-attr]


async def mark_notified(wid: str):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            "UPDATE inline_whispers SET notified = 1 WHERE id = ?",
            (wid,)
        )
        await conn.commit()


async def register_view(wid: str, user_id: int) -> int:
    """يسجل المشاهد مرة واحدة ويعيد عدد الأشخاص الذين شاهدوها."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute(
            """INSERT OR IGNORE INTO inline_whisper_views
               (whisper_id, user_id, viewed_at) VALUES (?, ?, ?)""",
            (wid, user_id, int(time.time())),
        )
        cur = await conn.execute(
            "SELECT COUNT(*) FROM inline_whisper_views WHERE whisper_id = ?",
            (wid,),
        )
        row = await cur.fetchone()
        await conn.execute(
            "UPDATE inline_whispers SET view_count = ? WHERE id = ?",
            (int(row[0]) if row else 0, wid),
        )
        await conn.commit()
        return int(row[0]) if row else 0


# ──────────────────────────── مهام الخلفية ────────────────────────────

async def _start_background_tasks(bot):
    """تهيئة جداول الهمسات قبل تشغيل مهام التنظيف الدورية."""
    try:
        await _ensure_tables()
    except Exception as e:
        logger.error(f"تعذر تهيئة جداول الهمسات الإنلاين: {e}")
        return

    await asyncio.gather(
        _cleanup_expired(),
        _expire_temp_whispers(bot),
    )


async def _cleanup_expired():
    """حذف الهمسات غير المُرسَلة والمنتهية القديمة دورياً"""
    while True:
        try:
            await asyncio.sleep(1800)
            pool = await get_db_pool()
            now = int(time.time())
            async with pool.write_connection() as conn:
                # لم يختارها أحد بعد 10 دقائق
                await conn.execute(
                    "DELETE FROM inline_whispers WHERE sent = 0 AND created_at < ?",
                    (now - 600,)
                )
                # مُرسَلة ومنتهية منذ أكثر من ساعة
                await conn.execute(
                    """DELETE FROM inline_whispers
                       WHERE sent = 1 AND expires_at IS NOT NULL AND expires_at < ?""",
                    (now - 3600,)
                )
                await conn.commit()
        except Exception as e:
            logger.warning(f"inline_whisper cleanup error: {e}")


async def _expire_temp_whispers(bot):
    """تعديل أزرار الهمسات المؤقتة المنتهية تلقائياً"""
    while True:
        try:
            await asyncio.sleep(30)
            pool = await get_db_pool()
            now = int(time.time())
            async with pool.write_connection() as conn:
                cur = await conn.execute(
                    """SELECT id, inline_msg_id FROM inline_whispers
                       WHERE whisper_type = 'temp'
                         AND expires_at IS NOT NULL AND expires_at < ?
                         AND notified = 0 AND inline_msg_id IS NOT NULL
                         AND sent = 1""",
                    (now,)
                )
                rows = await cur.fetchall()
            for wid, inline_msg_id in rows:
                try:
                    await bot.edit_message_reply_markup(
                        inline_message_id=inline_msg_id,
                        reply_markup=_expired_temp_button(wid),
                    )
                except Exception as e:
                    logger.debug(f"temp expire edit failed {wid}: {e}")
                finally:
                    await mark_notified(wid)
        except Exception as e:
            logger.warning(f"_expire_temp_whispers error: {e}")


# ──────────────────────────── بناء الأزرار ────────────────────────────

def build_lock_button(
    wid: str,
    read: bool = False,
    reader_name: str | None = None,
    viewer_count: int | None = None,
    with_reply: bool = False,
) -> InlineKeyboardMarkup:
    if viewer_count is not None:
        label = f"👀 شاهدها {viewer_count} شخص"
        cb = f"iw_done_{wid}"
    elif read:
        name_part = f" — {reader_name}" if reader_name else ""
        label = f"🔒 تم قرائة الهمسة{name_part}"
        # زر Telegram حد نصه 64 بايت
        while len(label.encode("utf-8")) > 62:
            reader_name = (reader_name or "")[:-1]
            label = f"🔒 تم قرائة الهمسة — {reader_name}…"
        cb = f"iw_done_{wid}"
    else:
        label = "👀 اكشف الهمسة"
        cb = f"iw_read_{wid}"
    rows = [[InlineKeyboardButton(text=label, callback_data=cb, style="primary")]]
    if with_reply:
        rows.append(_whisper_reply_row())
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _whisper_reply_row() -> list[InlineKeyboardButton]:
    return [InlineKeyboardButton(
        text="✉️ ردّ بهمسة",
        switch_inline_query="",
        style="primary",
    )]


def build_temp_button(
    wid: str,
    viewer_count: int | None = None,
    with_reply: bool = False,
) -> InlineKeyboardMarkup:
    if viewer_count is not None:
        label = f"👀 شاهدها {viewer_count} شخص"
        callback_data = f"iw_done_{wid}"
    else:
        label = "⚡ اكشفها قبل انتهاء الوقت"
        callback_data = f"iw_read_{wid}"
    rows = [[InlineKeyboardButton(
        text=label,
        callback_data=callback_data,
        style="primary",
    )]]
    if with_reply:
        rows.append(_whisper_reply_row())
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _expired_temp_button(wid: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="⏰ انتهت صلاحية الهمسة المؤقتة",
            callback_data=f"iw_done_{wid}", style="primary")
    ]])


# ──────────────────────────── نص الرسالة ────────────────────────────

def build_whisper_msg_text(
    sender_name: str,
    whisper_type: str,
    target_username: str | None,
    bot_username: str,
    temp_label: str | None = None,
) -> str:
    via = f"✉️ همسة عبر @{bot_username}"

    if whisper_type == "public":
        body = "🔓 همسة مفتوحة\n👀 رسالة مخفية بانتظارك"
    elif whisper_type == "secret":
        body = "🔒 همسة سرية\n🔥 أول شخص يكشفها يقرأها"
    elif whisper_type == "private":
        if target_username:
            target = f'<a href="https://t.me/{target_username}">@{target_username}</a>'
        else:
            target = "شخص محدد"
        body = f"🔐 همسة خاصة لـ {target}\n💌 هذه الرسالة موجهة لك"
    else:  # temp
        dur = temp_label or "مؤقتة"
        body = f"⏳ همسة مؤقتة — تنتهي بعد {dur}\n⚡ افتحها قبل فوات الوقت"

    return f"{via}\n<blockquote>{body}</blockquote>"


# ──────────────────────────── استخراج @يوزر ────────────────────────────

def extract_target_username(text: str) -> tuple[str, str | None]:
    """استخراج @username من أي مكان في النص (البداية أو النهاية)"""
    # النهاية أولاً
    match = re.search(r"@([A-Za-z0-9_]{1,32})\s*$", text)
    if match:
        username = match.group(1)
        clean = text[:match.start()].strip()
        return (clean or text), username
    # البداية
    match = re.match(r"^\s*@([A-Za-z0-9_]{1,32})\s+", text)
    if match:
        username = match.group(1)
        clean = text[match.end():].strip()
        return (clean or text), username
    return text, None


# ──────────────────────────── بناء نتائج الإنلاين ────────────────────────────

async def build_whisper_inline_results(
    text: str,
    sender_id: int,
    sender_name: str,
    bot_username: str,
) -> list:
    text = text[:MAX_WHISPER_LEN]
    clean_text, target_uname = extract_target_username(text)
    private_text = clean_text if target_uname else text
    preview = text[:50] + ("…" if len(text) > 50 else "")

    # إذا كان النص موجهاً لشخص محدد → أظهر الهمسة الخاصة فقط
    if target_uname:
        wid_prv = await create_inline_whisper(
            private_text, sender_id, sender_name, "private", target_uname
        )
        return [
            InlineQueryResultArticle(
                id=f"iw_prv_{wid_prv}",
                title=f"🔐 همسة خاصة لـ @{target_uname}",
                description=f"فقط @{target_uname} يقدر يشوفها",
                input_message_content=InputTextMessageContent(
                    message_text=build_whisper_msg_text(sender_name, "private", target_uname, bot_username),
                    parse_mode="HTML",
                    link_preview_options=LinkPreviewOptions(is_disabled=True),
                ),
                reply_markup=build_lock_button(wid_prv),
                thumbnail_url=_THUMB_PRIVATE, thumbnail_width=72, thumbnail_height=72,
            )
        ]

    wid_pub = await create_inline_whisper(text, sender_id, sender_name, "public")
    wid_sec = await create_inline_whisper(text, sender_id, sender_name, "secret")

    results = [
        InlineQueryResultArticle(
            id=f"iw_pub_{wid_pub}",
            title="🔓 همسة للجميع",
            description="الكل يقدر يشوفها بعد الضغط",
            input_message_content=InputTextMessageContent(
                message_text=build_whisper_msg_text(sender_name, "public", None, bot_username),
                parse_mode="HTML",
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            ),
            reply_markup=build_lock_button(wid_pub),
            thumbnail_url=_THUMB_PUBLIC, thumbnail_width=72, thumbnail_height=72,
        ),
        InlineQueryResultArticle(
            id=f"iw_sec_{wid_sec}",
            title="🔒 همسة سرية — أول شخص يقرأها فقط",
            description="أول من يضغط يشوفها",
            input_message_content=InputTextMessageContent(
                message_text=build_whisper_msg_text(sender_name, "secret", None, bot_username),
                parse_mode="HTML",
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            ),
            reply_markup=build_lock_button(wid_sec),
            thumbnail_url=_THUMB_SECRET, thumbnail_width=72, thumbnail_height=72,
        ),
    ]

    for ttl_secs, dur_label, dur_id in TEMP_DURATIONS:
        wid_tmp = await create_inline_whisper(
            text, sender_id, sender_name, "temp", temp_ttl_secs=ttl_secs
        )
        results.append(InlineQueryResultArticle(
            id=f"iw_tmp_{dur_id}_{wid_tmp}",
            title=f"⏳ همسة مؤقتة — {dur_label}",
            description=f"تنتهي بعد {dur_label}",
            input_message_content=InputTextMessageContent(
                message_text=build_whisper_msg_text(
                    sender_name, "temp", None, bot_username, temp_label=dur_label
                ),
                parse_mode="HTML",
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            ),
            reply_markup=build_temp_button(wid_tmp),
            thumbnail_url=_THUMB_TEMP, thumbnail_width=72, thumbnail_height=72,
        ))

    return results


# ──────────────────────────── Callbacks ────────────────────────────

def _fmt_remaining(expires_at: int) -> str:
    secs = max(0, expires_at - int(time.time()))
    if secs >= 3600:
        h, m = secs // 3600, (secs % 3600) // 60
        return f"{h}س {m}د" if m else f"{h} ساعة"
    if secs >= 60:
        m, s = secs // 60, secs % 60
        return f"{m}:{s:02d} دقيقة"
    return f"{secs} ثانية"


def register_inline_whisper_callbacks(dp, bot):
    # لا تبدأ مهام التنظيف قبل إنشاء الجداول؛ وإلا يظهر تحذير
    # "no such table: inline_whispers" عند أول دورة تنظيف.
    asyncio.create_task(_start_background_tasks(bot))

    @dp.callback_query(F.data.startswith("iw_read_"))
    async def read_inline_whisper(callback: CallbackQuery):
        wid     = callback.data[len("iw_read_"):]
        whisper = await get_inline_whisper(wid)
        user    = callback.from_user

        if not whisper:
            await callback.answer("⏰ انتهت صلاحية هذه الهمسة أو لم تعد متاحة.", show_alert=True)
            return

        wtype       = whisper["whisper_type"]
        content     = whisper["content"]
        sender_safe = html.escape((whisper["sender_name"] or "مستخدم").strip())
        is_sender   = user.id == whisper["sender_id"]
        is_expired  = whisper.get("is_expired", False)

        # ── همسة مؤقتة ──
        if wtype == "temp":
            if is_expired:
                await callback.answer("⏰ انتهت صلاحية الهمسة المؤقتة!", show_alert=True)
                if whisper["inline_msg_id"] and not whisper["notified"]:
                    try:
                        await callback.bot.edit_message_reply_markup(
                            inline_message_id=whisper["inline_msg_id"],
                            reply_markup=_expired_temp_button(wid),
                        )
                        await mark_notified(wid)
                    except Exception:
                        await mark_notified(wid)
                return
            remaining = _fmt_remaining(whisper["expires_at"])
            viewers = await register_view(wid, user.id)
            text = _popup(
                sender_safe,
                content,
                f"⏳ تبقى: {remaining}\n👀 المشاهدون: {viewers}",
            )
            await callback.answer(text, show_alert=True)
            if whisper["inline_msg_id"]:
                try:
                    await callback.bot.edit_message_reply_markup(
                        inline_message_id=whisper["inline_msg_id"],
                        reply_markup=build_temp_button(
                            wid, viewer_count=viewers, with_reply=True
                        ),
                    )
                except Exception:
                    pass
            return

        # ── همسة للجميع ──
        if wtype == "public":
            viewers = await register_view(wid, user.id)
            await callback.answer(
                _popup(sender_safe, content, f"👀 المشاهدون: {viewers}"),
                show_alert=True,
            )
            if whisper["inline_msg_id"]:
                try:
                    await callback.bot.edit_message_reply_markup(
                        inline_message_id=whisper["inline_msg_id"],
                        reply_markup=build_lock_button(
                            wid, viewer_count=viewers, with_reply=True
                        ),
                    )
                except Exception:
                    pass
            return

        # ── همسة سرية ──
        if wtype == "secret":
            if is_sender:
                suffix = (
                    f"🔒 قرأها: {html.escape(whisper['reader_name'] or 'شخص ما')}"
                    if whisper["read_by"] else "⏳ لم يقرأها أحد بعد"
                )
                await callback.answer(_popup(sender_safe, content, suffix), show_alert=True)
                return

            if whisper["read_by"]:
                if whisper["read_by"] == user.id:
                    await callback.answer(_popup(sender_safe, content), show_alert=True)
                else:
                    reader = html.escape(whisper["reader_name"] or "شخص ما")
                    await callback.answer(
                        _trunc(f"🔒 تم قراءة هذه الهمسة من قِبل {reader}!"),
                        show_alert=True,
                    )
                return

            # أول قراءة — atomic
            reader_name = (user.first_name or user.username or "مستخدم").strip()
            did_read = await mark_read(wid, user.id, reader_name)
            if not did_read:
                # سبقه شخص آخر في نفس اللحظة
                fresh = await get_inline_whisper(wid)
                rival = html.escape((fresh or {}).get("reader_name") or "شخص ما")
                await callback.answer(
                    _trunc(f"🔒 سبقك {rival} وقرأها للتو!"), show_alert=True
                )
                return

            await callback.answer(
                _popup(sender_safe, content),
                show_alert=True,
            )
            if whisper["inline_msg_id"]:
                try:
                    await callback.bot.edit_message_reply_markup(
                        inline_message_id=whisper["inline_msg_id"],
                        reply_markup=build_lock_button(
                            wid,
                            read=True,
                            reader_name=reader_name,
                            with_reply=True,
                        ),
                    )
                except Exception:
                    pass
            return

        # ── همسة خاصة ──
        if wtype == "private":
            target_uname = (whisper["target_username"] or "").lower()
            user_uname   = (user.username or "").lower()
            is_target    = bool(user_uname) and user_uname == target_uname

            if not is_target and not is_sender:
                await callback.answer(
                    _trunc(f"🔐 هذه الهمسة خاصة لـ @{whisper['target_username']} فقط!"),
                    show_alert=True,
                )
                return

            if is_sender:
                suffix = (
                    f"🔒 قرأها: {html.escape(whisper['reader_name'] or 'شخص ما')}"
                    if whisper["read_by"] else "⏳ لم يقرأها بعد"
                )
                await callback.answer(_popup(sender_safe, content, suffix), show_alert=True)
                return

            if whisper["read_by"]:
                await callback.answer(_popup(sender_safe, content), show_alert=True)
                return

            reader_name = (user.first_name or user.username or "مستخدم").strip()
            await mark_read(wid, user.id, reader_name)
            await callback.answer(
                _popup(sender_safe, content),
                show_alert=True,
            )
            if whisper["inline_msg_id"]:
                try:
                    await callback.bot.edit_message_reply_markup(
                        inline_message_id=whisper["inline_msg_id"],
                        reply_markup=build_lock_button(
                            wid,
                            read=True,
                            reader_name=reader_name,
                            with_reply=True,
                        ),
                    )
                except Exception:
                    pass

    @dp.callback_query(F.data.startswith("iw_done_"))
    async def done_inline_whisper(callback: CallbackQuery):
        wid     = callback.data[len("iw_done_"):]
        whisper = await get_inline_whisper(wid)

        if not whisper:
            await callback.answer("⏰ انتهت صلاحية هذه الهمسة.", show_alert=True)
            return

        user      = callback.from_user
        sndr      = html.escape((whisper["sender_name"] or "مستخدم").strip())
        content   = whisper["content"]
        is_sender = user.id == whisper["sender_id"]
        is_reader = user.id == whisper["read_by"]

        if whisper["whisper_type"] == "temp":
            if whisper.get("is_expired"):
                await callback.answer("⏰ انتهت صلاحية الهمسة المؤقتة!", show_alert=True)
                return
            viewers = await register_view(wid, user.id)
            remaining = _fmt_remaining(whisper["expires_at"])
            await callback.answer(
                _popup(
                    sndr,
                    content,
                    f"⏳ تبقى: {remaining}\n👀 المشاهدون: {viewers}",
                ),
                show_alert=True,
            )
            if whisper["inline_msg_id"]:
                try:
                    await callback.bot.edit_message_reply_markup(
                        inline_message_id=whisper["inline_msg_id"],
                        reply_markup=build_temp_button(
                            wid, viewer_count=viewers, with_reply=True
                        ),
                    )
                except Exception:
                    pass
            return

        if whisper["whisper_type"] == "public":
            viewers = await register_view(wid, user.id)
            await callback.answer(
                _popup(sndr, content, f"👀 المشاهدون: {viewers}"),
                show_alert=True,
            )
            if whisper["inline_msg_id"]:
                try:
                    await callback.bot.edit_message_reply_markup(
                        inline_message_id=whisper["inline_msg_id"],
                        reply_markup=build_lock_button(
                            wid, viewer_count=viewers, with_reply=True
                        ),
                    )
                except Exception:
                    pass
            return

        if is_sender or is_reader:
            await callback.answer(_popup(sndr, content), show_alert=True)
        else:
            reader = html.escape(whisper["reader_name"] or "شخص ما")
            await callback.answer(
                _trunc(f"🔒 تم قراءة هذه الهمسة من قِبل {reader}!"),
                show_alert=True,
            )
