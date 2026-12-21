"""ميدلوير الحد من معدل الرسائل لمنع السبام."""

import asyncio
import time
from collections import defaultdict
from typing import Callable, Dict, Any, Awaitable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Message

from SCR.config import OWNER_ID
from SCR.middleware._helpers import is_group_chat, is_bot_command


class RateLimitMiddleware(BaseMiddleware):
    """Middleware للحد من عدد الرسائل لمنع السبام"""

    def __init__(self, rate_limit: float = 0.5, max_requests: int = 10):
        self.rate_limit = rate_limit
        self.max_requests = max_requests
        self.user_requests: Dict[int, list] = defaultdict(list)
        self.blocked_users: Dict[int, float] = {}
        self.cleanup_interval = 60
        self.last_cleanup = time.time()

    def _cleanup(self):
        current_time = time.time()
        if current_time - self.last_cleanup > self.cleanup_interval:
            cutoff = current_time - 60
            for user_id in list(self.user_requests.keys()):
                self.user_requests[user_id] = [
                    t for t in self.user_requests[user_id] if t > cutoff
                ]
                if not self.user_requests[user_id]:
                    del self.user_requests[user_id]

            for user_id in list(self.blocked_users.keys()):
                if current_time > self.blocked_users[user_id]:
                    del self.blocked_users[user_id]

            self.last_cleanup = current_time

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        user = getattr(event, 'from_user', None)
        if not user:
            return await handler(event, data)

        user_id = user.id

        if user_id == OWNER_ID:
            return await handler(event, data)

        if isinstance(event, Message) and is_group_chat(event) and not is_bot_command(event):
            return await handler(event, data)

        current_time = time.time()
        self._cleanup()

        if user_id in self.blocked_users:
            if current_time < self.blocked_users[user_id]:
                return None
            del self.blocked_users[user_id]

        self.user_requests[user_id].append(current_time)

        recent_requests = [
            t for t in self.user_requests[user_id]
            if current_time - t < 10
        ]
        self.user_requests[user_id] = recent_requests

        if len(recent_requests) > self.max_requests:
            self.blocked_users[user_id] = current_time + 30
            if isinstance(event, Message):
                if not is_group_chat(event):
                    try:
                        await event.reply("⚠️ أنت ترسل رسائل كثيرة انتظر 30 ثانية.")
                    except Exception:
                        pass
            return None

        if len(recent_requests) >= 2:
            time_diff = recent_requests[-1] - recent_requests[-2]
            if time_diff < self.rate_limit:
                await asyncio.sleep(self.rate_limit - time_diff)

        return await handler(event, data)
