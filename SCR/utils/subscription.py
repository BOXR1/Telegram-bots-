import time
import logging
from aiogram.exceptions import TelegramForbiddenError, TelegramBadRequest
from SCR.bot import bot
from SCR.config import OWNER_ID, FORCE_CHANNEL

# =============================================
# تطبيع معرّف القناة: يحوّل أي صيغة لـ @username أو -100xxxxxx
# =============================================
def _normalize_channel(ch: str) -> str:
    """
    يُحوّل أي صيغة لمعرّف القناة إلى صيغة مقبولة من تيليجرام:
      https://t.me/username  →  @username
      t.me/username          →  @username
      username               →  @username
      @username              →  @username
      -1001234567890         →  -1001234567890  (بدون تغيير)
    """
    ch = ch.strip()
    if not ch:
        return ch
    # إذا كان ID رقمي سالب (قناة بـ ID عددي) → أعده كما هو
    if ch.startswith("-") and ch[1:].isdigit():
        return ch
    # احذف بروتوكول الرابط وt.me/
    for prefix in ("https://t.me/", "http://t.me/", "t.me/"):
        if ch.lower().startswith(prefix):
            ch = ch[len(prefix):]
            break
    # تأكد من وجود @
    ch = ch.lstrip("@")
    return f"@{ch}" if ch else ch


# =============================================
# المساعد: جلب القناة النشطة (DB أولاً ثم config)
# =============================================
async def _active_force_channel() -> str:
    try:
        from SCR.database.force_sub import get_force_sub_channel
        db_ch = await get_force_sub_channel()
        if db_ch:
            return _normalize_channel(db_ch)
    except Exception:
        pass
    return _normalize_channel(FORCE_CHANNEL)

logger = logging.getLogger(__name__)

# =============================================
# كاش الـ ID الرقمي واسم القناة
# =============================================
_resolved_channel_id = None
_resolved_channel_title = None
_last_resolved_channel: str = ""


def _set_last_resolved(ch: str):
    global _last_resolved_channel
    _last_resolved_channel = ch

# =============================================
# كاش حالة الاشتراك لكل مستخدم
# {user_id: (is_subscribed, expire_timestamp)}
# =============================================
_sub_cache: dict[int, tuple[bool, float]] = {}

_CACHE_TTL_SUBSCRIBED     = 300   # 5 دقائق للمشتركين
_CACHE_TTL_NOT_SUBSCRIBED = 30    # 30 ثانية لغير المشتركين (يتيح التحقق السريع)


def _cache_get(user_id: int) -> bool | None:
    """يُعيد النتيجة المخزنة إن كانت صالحة، وإلا None."""
    entry = _sub_cache.get(user_id)
    if entry and time.monotonic() < entry[1]:
        return entry[0]
    return None


def _cache_set(user_id: int, is_subscribed: bool) -> None:
    ttl = _CACHE_TTL_SUBSCRIBED if is_subscribed else _CACHE_TTL_NOT_SUBSCRIBED
    _sub_cache[user_id] = (is_subscribed, time.monotonic() + ttl)


def invalidate_subscription_cache(user_id: int) -> None:
    """يمسح كاش مستخدم معين — يُستخدم عند الضغط على 'تحقق من الاشتراك'."""
    _sub_cache.pop(user_id, None)


async def resolve_channel_id() -> int | str:
    """يُحوّل username القناة إلى ID رقمي واسمها الحقيقي ويُخزّنهما.
    يستخدم الإعداد الديناميكي من قاعدة البيانات إن وُجد، وإلا config."""
    global _resolved_channel_id, _resolved_channel_title
    force_ch = await _active_force_channel()
    # أعد التحليل إذا تغيرت القناة
    if _resolved_channel_id is not None and _last_resolved_channel == force_ch:
        return _resolved_channel_id
    try:
        chat = await bot.get_chat(force_ch)
        _resolved_channel_id = chat.id
        _resolved_channel_title = chat.title or force_ch
        _set_last_resolved(force_ch)
        logger.info(
            f"✅ تم تحليل قناة الاشتراك: {force_ch} → ID: {_resolved_channel_id} | الاسم: {_resolved_channel_title}"
        )
        return _resolved_channel_id
    except Exception as e:
        logger.error(f"⚠️ فشل تحليل ID القناة {force_ch}: {e}")
        return force_ch


def get_channel_mention() -> str:
    """
    يُعيد اسم القناة الحقيقي كرابط HTML ممنشن.
    مثال: <a href="https://t.me/BOT_BO_X">قناة الألعاب</a>
    """
    active = _last_resolved_channel or FORCE_CHANNEL
    username = active.lstrip('@')
    title = _resolved_channel_title or active
    return f'<a href="https://t.me/{username}">{title}</a>'


async def _is_force_sub_active() -> bool:
    """يقرأ حالة الاشتراك الإجباري: DB أولاً ثم config.py."""
    try:
        from SCR.database.force_sub import get_force_sub_enabled
        db_val = await get_force_sub_enabled()
        if db_val is not None:
            return db_val
    except Exception:
        pass
    from SCR.config import FORCE_SUB_ENABLED
    return FORCE_SUB_ENABLED


async def check_subscription(user_id: int) -> bool:
    if not await _is_force_sub_active():
        return True

    if user_id == OWNER_ID:
        return True

    # ← قراءة الكاش أولاً (بدون أي اتصال بالشبكة)
    cached = _cache_get(user_id)
    if cached is not None:
        return cached

    force_ch = await _active_force_channel()
    channel  = await resolve_channel_id()

    try:
        member = await bot.get_chat_member(chat_id=channel, user_id=user_id)
        result = member.status in ["member", "administrator", "creator"]
        _cache_set(user_id, result)
        return result

    except TelegramBadRequest as e:
        error_msg = str(e).lower()
        if "user not found" in error_msg or "participant_id_invalid" in error_msg:
            _cache_set(user_id, False)
            return False
        if "member list is inaccessible" in error_msg:
            logger.error(
                f"⚠️ قناة {force_ch} (ID: {channel}) — قائمة الأعضاء غير قابلة للوصول. "
                f"تأكد من أن البوت مشرف في القناة وأن صلاحية 'إضافة المشتركين' مفعّلة."
            )
            _cache_set(user_id, False)
            return False
        if "chat not found" in error_msg:
            logger.error(f"⚠️ القناة {force_ch} غير موجودة أو الـ username غير صحيح.")
            _cache_set(user_id, False)
            return False
        logger.error(f"خطأ في التحقق من الاشتراك (BadRequest): {e}")
        _cache_set(user_id, False)
        return False

    except TelegramForbiddenError as e:
        logger.error(f"⚠️ البوت ممنوع من الوصول للقناة {force_ch}: {e}")
        _cache_set(user_id, False)
        return False

    except Exception as e:
        logger.error(f"خطأ غير متوقع في التحقق من الاشتراك: {e}")
        _cache_set(user_id, False)
        return False


async def check_bot_admin(chat_id: int) -> bool:
    try:
        bot_member = await bot.get_chat_member(chat_id=chat_id, user_id=bot.id)
        return bot_member.status in ["administrator", "creator"]
    except Exception as e:
        logging.error(f"خطأ في التحقق من صلاحيات البوت: {e}")
        return True
