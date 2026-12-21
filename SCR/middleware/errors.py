"""ميدلوير معالجة الأخطاء المركزي مع إشعار المالك."""

import asyncio
import logging
from typing import Callable, Dict, Any, Awaitable

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramRetryAfter
from aiogram.types import TelegramObject, Message, CallbackQuery

from SCR.config import OWNER_ID

_last_wal_recovery: float = 0.0  # منع تكرار الاسترداد بشكل متسارع


_SILENT_ERROR_PHRASES = (
    "message is not modified",
    "Forbidden: bot was blocked by the user",
    "Forbidden: user is deactivated",
    "Bad Request: chat not found",
    "Bad Request: message to delete not found",
    "Bad Request: message to edit not found",
    "Bad Request: MESSAGE_ID_INVALID",
    "have no rights to send a message",
    "bot is not a member",
    "database is locked",
    "disk I/O error",
    "unable to open database",
    "InaccessibleMessage",
    "object has no attribute 'edit_text'",
    "object has no attribute 'answer'",
    "object has no attribute 'delete'",
    "Message can't be deleted",
    # Flood control
    "Too Many Requests",
    "Flood control exceeded",
    "retry after",
    # أخطاء شبكة مؤقتة
    "ServerDisconnectedError",
    "Server disconnected",
    "TimeoutError",
    "Connection reset",
    "Cannot connect to host",
    # أخطاء Pool — معالجة داخلياً
    "can't start new thread",
    "DB overloaded",
    "DB timeout",
    "Pool exhausted",
    "overloaded",
    # callback قديم — المستخدم ضغط زر بعد انتهاء صلاحيته
    "query is too old and response timeout expired or query ID is invalid",
    # الرسالة المراد الرد عليها محذوفة
    "Bad Request: message to be replied not found",
    # المستخدم لم يبدأ المحادثة مع البوت
    "bot can't initiate conversation with a user",
    # مجموعة فيها مواضيع (Forum) وتطلب تحديد موضوع
    "channel direct messages topic must be specified",
    "topic must be specified",
    # إيموجي مخصص غير صالح — يُعالج محلياً في الـ handler المعني
    "DOCUMENT_INVALID",
    # قاعدة البيانات أو القرص ممتلئ — يُعالج في مكان آخر
    "database or disk is full",
    "disk is full",
    # رسائل Telegram غير متاحة
    "message to forward not found",
    "Bad Request: message can't be forwarded",
    "Bad Request: poll has already been closed",
    "Bad Request: not enough rights",
    "Forbidden: bot is not a member",
    "Forbidden: bot was kicked",
    # صلاحيات المشرف — البوت ليس مشرفاً في القناة/المجموعة
    "need administrator rights in the channel chat",
    "CHAT_ADMIN_REQUIRED",
    "not enough rights to send",
    "need administrator rights",
    # لا يمكن تعديل رسالة القناة
    "message can't be edited",
    "MESSAGE_NOT_MODIFIED",
    # المستخدم حظر البوت أو حذف المحادثة
    "user_not_participant",
    "peer_id_invalid",
)


def _is_silent_error(e: Exception) -> bool:
    if isinstance(e, TelegramRetryAfter):
        return True
    msg = str(e)
    return any(phrase in msg for phrase in _SILENT_ERROR_PHRASES)


class ErrorHandlerMiddleware(BaseMiddleware):
    """Middleware للتعامل مع الأخطاء بشكل مركزي مع إشعار المشرف."""

    _logger = logging.getLogger(__name__)
    _ignored_exceptions = (asyncio.CancelledError,)

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        try:
            return await handler(event, data)

        except TelegramRetryAfter as e:
            wait_sec = int(e.retry_after) + 2
            self._logger.warning("Flood control: ننتظر %ds ثم نعيد المحاولة", wait_sec)
            await asyncio.sleep(wait_sec)
            try:
                return await handler(event, data)
            except Exception:
                return None

        except self._ignored_exceptions:
            raise

        except OSError as e:
            # أخطاء نظام الملفات مثل "No space left on device"
            _e_str = str(e)
            if "No space left on device" in _e_str or "ENOSPC" in _e_str:
                self._logger.warning(f"[DISK] القرص ممتلئ، تخطّي العملية: {e}")
                # محاولة تنظيف فوري
                try:
                    from SCR.core.bg_tasks import bg_task
                    import asyncio as _asyncio
                    async def _quick_disk_cleanup():
                        import shutil, glob, os as _os
                        for p in glob.glob("/tmp/social_dl_*"):
                            shutil.rmtree(p, ignore_errors=True)
                        for p in glob.glob("/tmp/ytdl_*"):
                            shutil.rmtree(p, ignore_errors=True)
                    bg_task(_quick_disk_cleanup(), name="disk_cleanup_emergency")
                except Exception:
                    pass
                if isinstance(event, Message):
                    try:
                        await event.reply("⚠️ مساحة التخزين ممتلئة مؤقتاً، حاول لاحقاً.")
                    except Exception:
                        pass
                elif isinstance(event, CallbackQuery):
                    try:
                        await event.answer("⚠️ مساحة التخزين ممتلئة، حاول لاحقاً.", show_alert=True)
                    except Exception:
                        pass
                return None
            # أخطاء OS أخرى — عاملها كخطأ عام
            raise

        except Exception as e:
            if _is_silent_error(e):
                # عند "database or disk is full": تشغيل استرداد WAL فوري
                if "database or disk is full" in str(e) or "disk is full" in str(e):
                    global _last_wal_recovery
                    import time as _time
                    now = _time.time()
                    if now - _last_wal_recovery > 60:
                        _last_wal_recovery = now
                        try:
                            from SCR.database.pool import emergency_wal_recovery
                            from SCR.core.bg_tasks import bg_task
                            bg_task(emergency_wal_recovery(), name="wal_recovery")
                        except Exception:
                            pass
                self._logger.debug(f"تجاهل خطأ معتاد: {e}")
                return None

            import traceback
            tb = traceback.format_exc()
            self._logger.error(f"خطأ غير متوقع: {e}\n{tb}")

            try:
                bot = data.get("bot")
                if bot:
                    user = getattr(event, "from_user", None)
                    chat_id = None
                    if isinstance(event, Message):
                        chat_id = event.chat.id
                    elif isinstance(event, CallbackQuery) and event.message:
                        chat_id = event.message.chat.id
                    username = f"@{user.username}" if user and user.username else "-"

                    error_text = (
                        f"⚠️ <b>خطأ في البوت</b>\n\n"
                        f"👤 المستخدم: {user.id if user else 'غير معروف'}"
                        f" ({username})\n"
                        f"💬 المحادثة: {chat_id or 'غير معروف'}\n"
                        f"❌ الخطأ: <code>{str(e)[:300]}</code>"
                    )
                    await bot.send_message(
                        chat_id=OWNER_ID,
                        text=error_text,
                        parse_mode="HTML"
                    )
            except Exception:
                pass

            if isinstance(event, Message):
                try:
                    await event.reply("❌ حدث خطأ أثناء معالجة طلبك. حاول مرة أخرى.")
                except Exception:
                    pass
            elif isinstance(event, CallbackQuery):
                try:
                    await event.answer("❌ حدث خطأ. حاول مرة أخرى.", show_alert=True)
                except Exception:
                    pass

            return None
