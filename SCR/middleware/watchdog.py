"""Middleware بسيط يُسجّل نبضة عند كل تحديث — يغذّي الـ Watchdog."""

from typing import Callable, Dict, Any, Awaitable
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject


class WatchdogMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        # سجّل وصول تحديث — يُخبر الـ Watchdog أن البوت يستقبل updates
        try:
            from SCR.scheduler.tasks import record_update
            record_update()
        except Exception:
            pass
        return await handler(event, data)
