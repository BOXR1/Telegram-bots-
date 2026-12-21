"""ميدلوير التحقق من المستخدمين المحظورين (للرسائل والكول-باكس)."""

from typing import Callable, Dict, Any, Awaitable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Message, CallbackQuery

from SCR.config import OWNER_ID
from SCR.database import is_user_blocked


class BlockedUserMiddleware(BaseMiddleware):
    """Middleware للتحقق من المستخدمين المحظورين"""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        user = getattr(event, 'from_user', None)
        user_id = user.id if user else None

        _ANON_ADMIN_IDS = {1087968824, 136817688}
        if user_id in _ANON_ADMIN_IDS:
            return await handler(event, data)

        if user_id and user_id != OWNER_ID:
            # رسائل الدفع تمر دائماً
            if isinstance(event, Message) and (event.successful_payment or event.invoice):
                return await handler(event, data)

            # رسالة في الخاص = دليل قاطع أن المستخدم لم يحظر البوت → امسح العلامة
            if isinstance(event, Message) and event.chat.type == "private":
                from SCR.database import mark_user_blocked, clear_cache
                from SCR.utils.cache import private_access_cache
                try:
                    await mark_user_blocked(user_id, False)
                    private_access_cache.set(user_id, True)
                    clear_cache("blocked_count")
                except Exception:
                    pass
                return await handler(event, data)

            try:
                blocked = await is_user_blocked(user_id)
            except Exception:
                blocked = False
            if blocked:
                if isinstance(event, Message) and event.chat.type in ['group', 'supergroup']:
                    return None

        return await handler(event, data)


class BlockedUserCallbackMiddleware(BaseMiddleware):
    """Middleware للتحقق من المستخدمين المحظورين في الـ callbacks"""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        user = getattr(event, 'from_user', None)
        user_id = user.id if user else None

        _ANON_ADMIN_IDS = {1087968824, 136817688}
        if user_id in _ANON_ADMIN_IDS:
            return await handler(event, data)

        # ألعاب الإنلاين (تأتي عبر inline_message_id) — بلا أي قيود
        if isinstance(event, CallbackQuery) and getattr(event, "inline_message_id", None):
            return await handler(event, data)

        if user_id and user_id != OWNER_ID:
            try:
                blocked = await is_user_blocked(user_id)
            except Exception:
                blocked = False
            if blocked:
                if isinstance(event, CallbackQuery):
                    if event.message and event.message.chat.type in ['group', 'supergroup']:
                        try:
                            await event.answer(
                                "⛔ لا يمكنك استخدام البوت قم بفك حظره أولاً في الخاص.",
                                show_alert=True
                            )
                        except Exception:
                            pass
                        return None

        return await handler(event, data)
