"""ميدلوير الاشتراك الإجباري في القناة."""

import logging
from typing import Callable, Dict, Any, Awaitable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Message, CallbackQuery

from SCR.config import OWNER_ID, FORCE_SUB_ENABLED
from SCR.middleware._helpers import (
    is_group_chat,
    is_bot_command,
    channel_link,
    make_sub_keyboard,
)

# الـ callbacks التي تُسمح بدون اشتراك (فحص الاشتراك نفسه فقط)
_ALLOWED_CALLBACKS_WITHOUT_SUB = {"check_sub"}

# الأوامر التي تُسمح بدون اشتراك
_ALLOWED_COMMANDS_WITHOUT_SUB = {"/start", "/help", "/top", "/leaderboard"}


class SubscriptionMiddleware(BaseMiddleware):
    """Middleware يسد جميع الثغرات — يتحقق من الاشتراك قبل أي عملية"""

    _logger = logging.getLogger(__name__)

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        from SCR.utils.subscription import check_subscription, invalidate_subscription_cache

        # إذا كان الاشتراك الإجباري معطلاً في الإعدادات، مرر كل الأحداث دون فحص
        if not FORCE_SUB_ENABLED:
            return await handler(event, data)

        user = getattr(event, 'from_user', None)
        if not user:
            return await handler(event, data)

        user_id = user.id

        # البوتات الوهمية لمشرفي المجموعات والقنوات المرتبطة — تُتجاهل دائماً
        _ANON_ADMIN_IDS = {1087968824, 136817688}
        if user_id in _ANON_ADMIN_IDS:
            return await handler(event, data)

        # المالك يتجاوز الفحص دائماً
        if user_id == OWNER_ID:
            return await handler(event, data)

        # --- فحص Message ---
        if isinstance(event, Message):
            # رسائل الدفع تمر دائماً بدون فحص اشتراك
            if event.successful_payment or event.invoice:
                return await handler(event, data)

            text = event.text or ""
            if is_group_chat(event) and not is_bot_command(event):
                return await handler(event, data)

            stripped = text.strip()
            if stripped.startswith("/"):
                first_word = stripped.split(maxsplit=1)[0].lower().split("@", 1)[0]
                if first_word in _ALLOWED_COMMANDS_WITHOUT_SUB:
                    return await handler(event, data)

            is_subscribed = await check_subscription(user_id)
            if not is_subscribed:
                try:
                    await event.answer(
                        f"🔒 <b>يجب عليك الاشتراك في قناتنا أولاً</b>\n\n"
                        f"📢 {channel_link()}\n\n"
                        f"اشترك ثم اضغط <b>✅ تحقق من الاشتراك</b>",
                        reply_markup=make_sub_keyboard(),
                        parse_mode="HTML"
                    )
                except Exception:
                    pass
                return None

        # --- فحص CallbackQuery ---
        elif isinstance(event, CallbackQuery):
            callback_data = event.data or ""

            if getattr(event, "inline_message_id", None):
                return await handler(event, data)

            if callback_data in _ALLOWED_CALLBACKS_WITHOUT_SUB:
                invalidate_subscription_cache(user_id)
                return await handler(event, data)

            is_subscribed = await check_subscription(user_id)
            if not is_subscribed:
                if event.message and event.message.chat.type in ("group", "supergroup"):
                    from SCR.games.common import send_subscription_required
                    await send_subscription_required(event)
                    return None

                try:
                    await event.answer(
                        "🔒 يجب عليك الاشتراك في القناة أولاً",
                        show_alert=True
                    )
                except Exception:
                    pass

                if isinstance(event.message, Message):
                    try:
                        await event.message.edit_text(
                            f"🔒 <b>يجب عليك الاشتراك في قناتنا أولاً</b>\n\n"
                            f"📢 {channel_link()}\n\n"
                            f"اشترك ثم اضغط <b>✅ تحقق من الاشتراك</b>",
                            reply_markup=make_sub_keyboard(),
                            parse_mode="HTML"
                        )
                    except Exception:
                        try:
                            await event.message.answer(
                                f"🔒 <b>يجب عليك الاشتراك في قناتنا أولاً</b>\n\n"
                                f"📢 {channel_link()}\n\n"
                                f"اشترك ثم اضغط <b>✅ تحقق من الاشتراك</b>",
                                reply_markup=make_sub_keyboard(),
                                parse_mode="HTML"
                            )
                        except Exception:
                            pass
                return None

        return await handler(event, data)
