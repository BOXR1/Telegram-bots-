"""مساعد موحَّد لاستدعاءات Bot API الآمنة من flood-control.

يستبدل أنماط try/except TelegramRetryAfter المكرَّرة في 8 مواقع.

الاستخدام:
    from SCR.core.flood_safe import safe_call
    msg = await safe_call(lambda: bot.send_message(chat_id, text))
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable, Optional, TypeVar

from aiogram.exceptions import (
    TelegramRetryAfter,
    TelegramBadRequest,
    TelegramForbiddenError,
)

from SCR.core import metrics

_logger = logging.getLogger(__name__)
T = TypeVar("T")


async def safe_call(
    coro_factory: Callable[[], Awaitable[T]],
    *,
    max_retries: int = 1,
    extra_pad: float = 1.0,
    swallow_forbidden: bool = True,
    swallow_bad_request: bool = False,
    label: Optional[str] = None,
) -> Optional[T]:
    """ينفّذ استدعاء Bot API مع إعادة محاولة آمنة عند flood-control.

    - عند TelegramRetryAfter: ينام `retry_after + extra_pad` ثم يعيد المحاولة (حتى max_retries).
    - عند TelegramForbiddenError (المستخدم حظر البوت): يعيد None بهدوء.
    - يُحدِّث عدّاد metrics لكل حالة.
    """
    attempts = 0
    while True:
        try:
            return await coro_factory()
        except TelegramRetryAfter as e:
            metrics.incr("flood_control_hits")
            wait = float(e.retry_after) + extra_pad
            tag = f" [{label}]" if label else ""
            _logger.warning(f"flood-control{tag}: ننتظر {wait:.1f}ث (محاولة {attempts + 1}/{max_retries + 1})")
            await asyncio.sleep(wait)
            attempts += 1
            if attempts > max_retries:
                metrics.incr("flood_control_exhausted")
                return None
        except TelegramForbiddenError:
            metrics.incr("send_forbidden")
            if swallow_forbidden:
                return None
            raise
        except TelegramBadRequest:
            metrics.incr("send_bad_request")
            if swallow_bad_request:
                return None
            raise
