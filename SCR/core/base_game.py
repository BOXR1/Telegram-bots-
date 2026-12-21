"""``BaseGame`` — قاعدة موحّدة لكل ألعاب البوت.

الفائدة: تقلل التكرار في كل ملف ``game.py`` وتوفّر دالة ``register`` قياسية
بالإضافة إلى hooks جاهزة للفحوصات الشائعة (الاشتراك، صلاحيات البوت، الخاص…).

استخدام نموذجي::

    class MyGame(BaseGame):
        slug = "mygame"
        display_name = "🎮 لعبتي"
        is_group_only = False

        async def start(self, event, user_id: int) -> None:
            ...

        def register(self, dp) -> None:
            dp.callback_query.register(self.start, F.data == f"game_{self.slug}")

ليست إلزامية على الألعاب القائمة، لكنها موصى بها لأي لعبة جديدة.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from aiogram import Dispatcher
from aiogram.types import CallbackQuery, Message

from SCR.core.logging import get_logger

logger = get_logger(__name__)


class BaseGame(ABC):
    slug: str = ""
    display_name: str = ""
    is_group_only: bool = False
    is_private_only: bool = False
    requires_subscription: bool = True
    requires_bot_admin_in_group: bool = True

    @abstractmethod
    async def start(self, event: Any, user_id: int) -> None:
        """نقطة الدخول الرئيسية للعبة (تستقبل Message أو CallbackQuery)."""

    @abstractmethod
    def register(self, dp: Dispatcher) -> None:
        """اربط معالجاتك مع الـ dispatcher. على الفئات الفرعية تنفيذها."""

    @staticmethod
    def is_group_chat(chat_id: int, user_id: int) -> bool:
        return chat_id != user_id

    @classmethod
    async def deny_in_private(cls, event: Any, message_text: str | None = None) -> None:
        text = message_text or (
            f"❌ <b>{cls.display_name}</b> لعبة جماعية — أضف البوت لمجموعتك للعب."
        )
        if isinstance(event, CallbackQuery):
            try:
                await event.message.answer(text, parse_mode="HTML")
                await event.answer()
            except Exception as exc:  # noqa: BLE001
                logger.debug(f"deny_in_private send fail: {exc}")
        elif isinstance(event, Message):
            try:
                await event.answer(text, parse_mode="HTML")
            except Exception as exc:  # noqa: BLE001
                logger.debug(f"deny_in_private send fail: {exc}")
