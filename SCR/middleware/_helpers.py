"""دوال مساعدة مشتركة بين الـ middlewares."""

from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton
from SCR.config import FORCE_CHANNEL


def is_group_chat(message: Message) -> bool:
    return message.chat.type in ("group", "supergroup")


def is_bot_command(message: Message) -> bool:
    text = (message.text or message.caption or "").strip()
    if not text.startswith("/"):
        return False
    first_word = text.split(maxsplit=1)[0].lower()
    command = first_word.split("@", 1)[0]
    return command.startswith("/")


def channel_link() -> str:
    """يُنشئ رابط HTML باسم القناة الحقيقي."""
    from SCR.utils.subscription import get_channel_mention
    return get_channel_mention()


def make_sub_keyboard() -> InlineKeyboardMarkup:
    from SCR.utils.subscription import _last_resolved_channel
    active = _last_resolved_channel or FORCE_CHANNEL
    username = active.lstrip('@')
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 اشترك في القناة", url=f"https://t.me/{username}", style="success")],
        [InlineKeyboardButton(text="✅ تحقق من الاشتراك", callback_data="check_sub", style="success")]
    ])
