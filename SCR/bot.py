import asyncio
import logging
import os
import re
import sys
from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.enums import ParseMode
from SCR.config import BOT_TOKEN
from SCR.middleware import (
    BlockedUserMiddleware, BlockedUserCallbackMiddleware,
    RateLimitMiddleware, ErrorHandlerMiddleware, SubscriptionMiddleware,
    UserSyncMiddleware, WatchdogMiddleware
)
from SCR.core.logging.error_logger import setup_error_logging
from SCR.core.json_logging import maybe_install_json_logging

logging.getLogger("aiogram").setLevel(logging.WARNING)
logging.getLogger("apscheduler").setLevel(logging.WARNING)
logging.getLogger("asyncio").setLevel(logging.WARNING)
logging.getLogger("aiosqlite").setLevel(logging.WARNING)

_console_handler = logging.StreamHandler(sys.stdout)
_console_handler.setLevel(logging.WARNING)
_console_handler.setFormatter(logging.Formatter(
    '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
))
_root_logger = logging.getLogger()
if not any(
    isinstance(h, logging.StreamHandler) and getattr(h, 'stream', None) is sys.stdout
    for h in _root_logger.handlers
):
    _root_logger.addHandler(_console_handler)

setup_error_logging()
maybe_install_json_logging()

logger = logging.getLogger(__name__)

if not BOT_TOKEN:
    logger.error("BOT_TOKEN environment variable is required")
    raise ValueError("BOT_TOKEN environment variable is required. Please set it in your environment.")


_TG_EMOJI_RE = re.compile(r'<tg-emoji[^>]*>(.*?)</tg-emoji>', re.DOTALL)


def _strip_tg_emoji(text: str) -> str:
    """إزالة تاجات tg-emoji مع الإبقاء على النص الاحتياطي."""
    return _TG_EMOJI_RE.sub(r'\1', text)


class SafeEmojiSession(AiohttpSession):
    """
    Session مُحسَّنة تعترض خطأ DOCUMENT_INVALID تلقائياً:
    تُزيل تاجات <tg-emoji> من الرسالة وتُعيد الإرسال فوراً.
    هذا يحمي جميع الـ handlers بدون أي تعديل إضافي.
    """

    async def make_request(self, bot, method, timeout=None):
        retries = 3
        for attempt in range(retries):
            try:
                return await super().make_request(bot, method, timeout)
            except TelegramBadRequest as exc:
                if "DOCUMENT_INVALID" not in str(exc):
                    raise
                # حاول إزالة الأيموجيات المخصصة وأعد الإرسال
                stripped_any = False
                for field in ("text", "caption"):
                    val = getattr(method, field, None)
                    if val and "<tg-emoji" in val:
                        setattr(method, field, _strip_tg_emoji(val))
                        stripped_any = True
                if not stripped_any:
                    raise  # لا توجد أيموجيات مخصصة — أعد الخطأ
                logger.warning("DOCUMENT_INVALID — أُعيد الإرسال بدون tg-emoji")
                try:
                    return await super().make_request(bot, method, timeout)
                except Exception:
                    raise exc  # أعد الخطأ الأصلي إذا فشلت حتى بدون أيموجيات
            except (TelegramNetworkError, asyncio.TimeoutError, TimeoutError) as exc:
                if attempt == retries - 1:
                    raise
                delay = 1.0 * (2 ** attempt)
                logger.warning(
                    "Telegram request timeout/network error for %s "
                    "(attempt %s/%s): %s — retrying in %ss",
                    type(method).__name__,
                    attempt + 1,
                    retries,
                    exc,
                    delay,
                )
                await asyncio.sleep(delay)


# ── Session مع إعادة المحاولة + مهلة مناسبة ─────────────────────────────────
_bot_session = SafeEmojiSession(timeout=120)

bot = Bot(
    token=BOT_TOKEN,
    session=_bot_session,
    default=DefaultBotProperties(
        parse_mode=ParseMode.HTML,
        link_preview_is_disabled=False
    )
)

def _build_storage():
    """يستخدم تخزين SQLite الدائم افتراضياً (يمكن العودة للذاكرة عبر FSM_STORAGE=memory)."""
    if os.environ.get("FSM_STORAGE", "sqlite").lower() == "memory":
        logger.info("FSM Storage: MemoryStorage (لا تستمر بعد إعادة التشغيل)")
        return MemoryStorage()
    try:
        from SCR.core.storage import SQLiteStorage
        logger.info("FSM Storage: SQLiteStorage (دائم)")
        return SQLiteStorage()
    except Exception as e:
        logger.warning(f"⚠️ تعذّر استخدام SQLiteStorage، الرجوع إلى MemoryStorage: {e}")
        return MemoryStorage()


dp = Dispatcher(storage=_build_storage())

# ── Watchdog أولاً: يسجّل كل update قبل أي middleware آخر ────────────────
dp.message.middleware(WatchdogMiddleware())
dp.callback_query.middleware(WatchdogMiddleware())
dp.inline_query.middleware(WatchdogMiddleware())

dp.message.middleware(UserSyncMiddleware())
dp.callback_query.middleware(UserSyncMiddleware())
dp.message.middleware(ErrorHandlerMiddleware())
dp.callback_query.middleware(ErrorHandlerMiddleware())
dp.message.middleware(RateLimitMiddleware())
dp.message.middleware(BlockedUserMiddleware())
dp.callback_query.middleware(BlockedUserCallbackMiddleware())
# الاشتراك الإجباري — يُطبّق على جميع الرسائل والأزرار بدون استثناء
dp.message.middleware(SubscriptionMiddleware())
dp.callback_query.middleware(SubscriptionMiddleware())

logger.info("Bot initialized successfully with Bot API 9.3 support")
