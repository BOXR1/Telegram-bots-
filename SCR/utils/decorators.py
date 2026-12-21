"""ديكوريترز موحّدة لتقليل تكرار الفحوصات في معالجات الألعاب.

أمثلة الاستخدام:

    from SCR.utils.decorators import private_only, group_only, require_subscription

    @private_only("هذه اللعبة متاحة في الخاص فقط")
    async def my_handler(message: Message): ...

    @require_subscription
    async def another_handler(message: Message): ...
"""
from __future__ import annotations

import functools
import logging
from typing import Callable, Awaitable, Any

from aiogram.types import Message, CallbackQuery

logger = logging.getLogger(__name__)


def _extract_chat_user(event: Any) -> tuple[int | None, int | None, Any]:
    """يستخرج (chat_id, user_id, message) من Message أو CallbackQuery."""
    if isinstance(event, CallbackQuery):
        msg = event.message
        chat_id = msg.chat.id if msg else None
        user_id = event.from_user.id if event.from_user else None
        return chat_id, user_id, msg
    if isinstance(event, Message):
        chat_id = event.chat.id
        user_id = event.from_user.id if event.from_user else None
        return chat_id, user_id, event
    return None, None, None


def private_only(error_text: str = "❌ هذا الأمر متاح في الخاص فقط."):
    """يسمح بالتنفيذ فقط إذا كانت المحادثة خاصة (chat.id == from_user.id)."""
    def decorator(func: Callable[..., Awaitable[Any]]):
        @functools.wraps(func)
        async def wrapper(event, *args, **kwargs):
            chat_id, user_id, msg = _extract_chat_user(event)
            if chat_id is not None and user_id is not None and chat_id != user_id:
                if isinstance(event, CallbackQuery):
                    await event.answer(error_text, show_alert=True)
                elif msg is not None:
                    await msg.answer(error_text)
                return
            return await func(event, *args, **kwargs)
        return wrapper
    return decorator


def group_only(error_text: str = "❌ هذا الأمر متاح في المجموعات فقط."):
    """يسمح بالتنفيذ فقط في المجموعات (chat.id != from_user.id)."""
    def decorator(func: Callable[..., Awaitable[Any]]):
        @functools.wraps(func)
        async def wrapper(event, *args, **kwargs):
            chat_id, user_id, msg = _extract_chat_user(event)
            if chat_id is not None and user_id is not None and chat_id == user_id:
                if isinstance(event, CallbackQuery):
                    await event.answer(error_text, show_alert=True)
                elif msg is not None:
                    await msg.answer(error_text)
                return
            return await func(event, *args, **kwargs)
        return wrapper
    return decorator


def require_subscription(func: Callable[..., Awaitable[Any]]):
    """يتحقق من اشتراك المستخدم في القناة قبل تنفيذ المعالج."""
    from SCR.games.common import check_subscription, create_subscription_keyboard
    from SCR.config import FORCE_CHANNEL
    from SCR.utils.emojis import E
    from SCR.utils.helpers import create_user_mention

    @functools.wraps(func)
    async def wrapper(event, *args, **kwargs):
        _, user_id, msg = _extract_chat_user(event)
        if user_id is None:
            return await func(event, *args, **kwargs)

        if await check_subscription(user_id):
            return await func(event, *args, **kwargs)

        first_name = event.from_user.first_name if event.from_user else "صديقي"
        user_mention = create_user_mention(first_name, user_id)
        text = (
            f"{E.LOCK} {user_mention}\n\n"
            f"اشترك في القناة لاستخدام البوت:\n"
            f"{E.MEGAPHONE} {FORCE_CHANNEL}\n\n"
            f"بعد الاشتراك اضغط على زر «تحقق من الاشتراك»"
        )
        try:
            if isinstance(event, CallbackQuery):
                await msg.edit_text(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
                await event.answer()
            else:
                await msg.answer(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
        except Exception as exc:
            logger.debug(f"require_subscription send error: {exc}")
        return None
    return wrapper


def require_group_admin(func: Callable[..., Awaitable[Any]]):
    """يتحقق من أن البوت مشرف في المجموعة قبل التنفيذ (يُتجاهَل في الخاص)."""
    from SCR.games.common import check_bot_admin

    @functools.wraps(func)
    async def wrapper(event, *args, **kwargs):
        chat_id, user_id, msg = _extract_chat_user(event)
        if chat_id is None or user_id is None:
            return await func(event, *args, **kwargs)
        if chat_id == user_id:
            return await func(event, *args, **kwargs)
        if not await check_bot_admin(chat_id):
            warn = "يجب رفع البوت مشرفاً في المجموعة أولاً"
            if isinstance(event, CallbackQuery):
                await event.answer(warn, show_alert=True)
            elif msg is not None:
                await msg.answer(warn)
            return None
        return await func(event, *args, **kwargs)
    return wrapper
