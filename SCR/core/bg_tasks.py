"""تتبّع آمن لمهام الخلفية لمنع GC من إلغائها صامتاً.

Python 3.11+: asyncio.create_task() يحتفظ بمرجع ضعيف فقط، فإذا لم يُحتفظ
بالنتيجة في متغيّر فقد يُجمع المهمة قبل اكتمالها وتختفي اللعبة بهدوء.

الاستخدام:
    from SCR.core.bg_tasks import bg_task
    bg_task(my_coroutine(), name="expire_room")
"""
from __future__ import annotations

import asyncio
import logging
from typing import Coroutine, Set

_logger = logging.getLogger(__name__)
_tasks: Set[asyncio.Task] = set()


def bg_task(coro: Coroutine, *, name: str | None = None) -> asyncio.Task:
    """يُنشئ Task ويحتفظ بمرجع قوي لها حتى تنتهي.

    يسجِّل أي استثناء غير ملتقَط (لتفادي 'Task exception was never retrieved').
    """
    task = asyncio.create_task(coro, name=name) if name else asyncio.create_task(coro)
    _tasks.add(task)

    def _done(t: asyncio.Task):
        _tasks.discard(t)
        if t.cancelled():
            return
        exc = t.exception()
        if exc is not None:
            _logger.error(
                "خطأ في مهمة الخلفية %s: %s",
                t.get_name(),
                exc,
                exc_info=exc,
            )

    task.add_done_callback(_done)
    return task


def active_count() -> int:
    """عدد مهام الخلفية النشطة (للمراقبة)."""
    return len(_tasks)
