"""ConfessionRepository — واجهة موحّدة لعمليات «صارحني بسرية».

يلتف حول الدوال القائمة في ``SCR.games.confession.game`` بدون كسر التوافق.
"""
from __future__ import annotations

from typing import Any


class ConfessionRepository:
    """واجهة قياسية لعمليات صندوق صارحني بسرية."""

    @staticmethod
    async def is_blocked(owner_user_id: int, sender_user_id: int) -> bool:
        from SCR.games.confession.game import is_confession_blocked
        return await is_confession_blocked(owner_user_id, sender_user_id)

    @staticmethod
    async def block(owner_user_id: int, sender_user_id: int) -> Any:
        from SCR.games.confession.game import block_confession_sender
        return await block_confession_sender(owner_user_id, sender_user_id)

    @staticmethod
    async def unblock(owner_user_id: int, sender_user_id: int) -> bool:
        from SCR.games.confession.game import unblock_confession_sender
        return await unblock_confession_sender(owner_user_id, sender_user_id)

    @staticmethod
    async def get_message(message_id: int) -> Any:
        from SCR.games.confession.game import get_confession_message
        return await get_confession_message(message_id)

    @staticmethod
    async def get_stats(owner_user_id: int) -> Any:
        from SCR.games.confession.game import get_confession_stats
        return await get_confession_stats(owner_user_id)
