"""ميدلوير مزامنة بيانات المستخدم — يُحدّث الاسم واليوزرنيم عند كل تفاعل."""

import time
from typing import Callable, Dict, Any, Awaitable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject


# cache بسيط: user_id → (first_name, username, timestamp)
# يُعيد الكتابة كل 10 دقائق فقط حتى لا يُثقّل قاعدة البيانات
_CACHE_TTL = 600
_seen: Dict[int, tuple] = {}


class UserSyncMiddleware(BaseMiddleware):
    """يُحدّث بيانات المستخدم في جدولَي users و global_leaderboard عند كل رسالة أو callback."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        user = getattr(event, 'from_user', None)
        _ANON_IDS = {1087968824, 136817688}
        if user and not getattr(user, 'is_bot', False) and user.id not in _ANON_IDS:
            now = time.monotonic()
            cached = _seen.get(user.id)
            name = user.first_name or None
            uname = user.username or None
            # أعد الكتابة فقط إذا تغيّر الاسم أو انتهت مدة الـ cache
            if (
                cached is None
                or now - cached[2] > _CACHE_TTL
                or cached[0] != name
                or cached[1] != uname
            ):
                _seen[user.id] = (name, uname, now)
                try:
                    from SCR.database.users import save_user
                    await save_user(user.id, uname, name, getattr(user, 'last_name', None))
                except Exception:
                    pass

        return await handler(event, data)
