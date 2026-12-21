"""أزرار مشتركة قابلة لإعادة الاستخدام عبر كل الألعاب والمعالجات."""
from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


async def add_to_group_button(text: str = "➕ أضف البوت لمجموعة") -> InlineKeyboardButton:
    from SCR.games.common import get_bot_username
    bot_username = await get_bot_username()
    return InlineKeyboardButton(text=text, url=f"https://t.me/{bot_username}?startgroup=true", style="success")


def main_menu_button(text: str = "القائمة", user_id: int | None = None) -> InlineKeyboardButton:
    cb = f"main_menu_{user_id}" if user_id else "main_menu"
    return InlineKeyboardButton(text=text, callback_data=cb, style="danger")


def back_button(callback_data: str = "main_menu", text: str = "🔙 رجوع") -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=callback_data, style="danger")


def play_again_button(game_callback: str, text: str = "جولة جديدة") -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=game_callback, style="primary")


async def private_explanation_keyboard() -> InlineKeyboardMarkup:
    """لوحة موحّدة تُعرض في الخاص للألعاب الجماعية فقط."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [await add_to_group_button()],
        [main_menu_button()],
    ])


async def post_game_keyboard(game_callback: str, user_id: int | None = None) -> InlineKeyboardMarkup:
    """لوحة موحّدة تُعرض بعد انتهاء أي لعبة فردية."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [play_again_button(game_callback)],
        [main_menu_button(user_id=user_id)],
    ])
