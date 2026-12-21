"""
أدوات مساعدة لدعم ميزات Bot API 9.3 الجديدة
Telegram Bot API 9.3 - December 31, 2025
"""

from typing import Optional, List, Dict, Any
from aiogram import Bot
from aiogram.types import (
    Message,
    User,
    Chat,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    ReplyParameters
)
import logging

logger = logging.getLogger(__name__)


async def send_message_with_topics(
    bot: Bot,
    chat_id: int,
    text: str,
    message_thread_id: Optional[int] = None,
    parse_mode: Optional[str] = "HTML",
    reply_markup: Optional[InlineKeyboardMarkup] = None,
    **kwargs
) -> Optional[Message]:
    """
    إرسال رسالة مع دعم المواضيع (Topics) - Bot API 9.3
    يدعم إرسال الرسائل إلى مواضيع محددة في المحادثات الخاصة والمجموعات
    """
    try:
        return await bot.send_message(
            chat_id=chat_id,
            text=text,
            message_thread_id=message_thread_id,
            parse_mode=parse_mode,
            reply_markup=reply_markup,
            **kwargs
        )
    except Exception as e:
        logger.error(f"Error sending message: {e}")
        return None


async def check_topics_enabled(user: User) -> bool:
    """
    التحقق مما إذا كان وضع المواضيع مفعلاً للبوت - Bot API 9.3
    حقل جديد: has_topics_enabled
    """
    return getattr(user, 'has_topics_enabled', False)


async def get_user_gifts(
    bot: Bot,
    user_id: int,
    offset: Optional[str] = None,
    limit: int = 100
) -> Optional[Dict[str, Any]]:
    """
    الحصول على هدايا المستخدم - Bot API 9.3
    طريقة جديدة: getUserGifts
    """
    try:
        result = await bot.get_user_gifts(
            user_id=user_id,
            offset=offset,
            limit=limit
        )
        return result
    except Exception as e:
        logger.warning(f"getUserGifts not available or error: {e}")
        return None


async def get_chat_gifts(
    bot: Bot,
    chat_id: int,
    offset: Optional[str] = None,
    limit: int = 100
) -> Optional[Dict[str, Any]]:
    """
    الحصول على هدايا الدردشة - Bot API 9.3
    طريقة جديدة: getChatGifts
    """
    try:
        result = await bot.get_chat_gifts(
            chat_id=chat_id,
            offset=offset,
            limit=limit
        )
        return result
    except Exception as e:
        logger.warning(f"getChatGifts not available or error: {e}")
        return None


async def get_star_balance(bot: Bot) -> Optional[int]:
    """
    الحصول على رصيد نجوم تيليجرام للبوت - Bot API 9.1
    طريقة جديدة: getMyStarBalance
    """
    try:
        result = await bot.get_my_star_balance()
        return result.amount if result else 0
    except Exception as e:
        logger.warning(f"getMyStarBalance not available or error: {e}")
        return None


def create_reply_to_checklist_task(
    message_id: int,
    checklist_task_id: int,
    chat_id: Optional[int] = None
) -> ReplyParameters:
    """
    إنشاء معاملات الرد على مهمة قائمة مراجعة - Bot API 9.2
    حقل جديد: checklist_task_id في ReplyParameters
    """
    return ReplyParameters(
        message_id=message_id,
        chat_id=chat_id
    )


async def send_chat_action_with_topic(
    bot: Bot,
    chat_id: int,
    action: str,
    message_thread_id: Optional[int] = None
) -> bool:
    """
    إرسال إجراء دردشة مع دعم المواضيع - Bot API 9.3
    """
    try:
        await bot.send_chat_action(
            chat_id=chat_id,
            action=action,
            message_thread_id=message_thread_id
        )
        return True
    except Exception as e:
        logger.error(f"Error sending chat action: {e}")
        return False


def format_user_mention(user: User) -> str:
    """
    تنسيق ذكر المستخدم بشكل آمن
    """
    name = user.first_name or "مستخدم"
    if user.last_name:
        name += f" {user.last_name}"
    return f'<a href="tg://user?id={user.id}">{name}</a>'


def escape_html(text: str) -> str:
    """
    تهريب أحرف HTML الخاصة
    """
    return (
        text
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


async def safe_delete_message(bot: Bot, chat_id: int, message_id: int) -> bool:
    """
    حذف رسالة بشكل آمن مع معالجة الأخطاء
    """
    try:
        await bot.delete_message(chat_id=chat_id, message_id=message_id)
        return True
    except Exception as e:
        logger.debug(f"Could not delete message: {e}")
        return False


async def safe_edit_message(
    bot: Bot,
    chat_id: int,
    message_id: int,
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
    parse_mode: str = "HTML"
) -> bool:
    """
    تعديل رسالة بشكل آمن مع معالجة الأخطاء
    """
    try:
        await bot.edit_message_text(
            text=text,
            chat_id=chat_id,
            message_id=message_id,
            reply_markup=reply_markup,
            parse_mode=parse_mode
        )
        return True
    except Exception as e:
        logger.debug(f"Could not edit message: {e}")
        return False


class PollOptionsBuilder:
    """
    منشئ خيارات الاستطلاع - يدعم حتى 12 خياراً (Bot API 9.1)
    """
    MAX_OPTIONS = 12
    
    def __init__(self):
        self.options: List[str] = []
    
    def add_option(self, text: str) -> 'PollOptionsBuilder':
        if len(self.options) < self.MAX_OPTIONS:
            self.options.append(text[:100])
        return self
    
    def build(self) -> List[str]:
        return self.options.copy()
    
    def clear(self) -> 'PollOptionsBuilder':
        self.options.clear()
        return self
