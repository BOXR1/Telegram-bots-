"""StatsRepository — وصول موحّد لإحصائيات الألعاب.

يستخدم نفس وظائف ``SCR.database`` الحالية كـ backend دون كسر التوافق.
"""
from __future__ import annotations

from typing import Any

from SCR.database import update_game_stats as _update_game_stats


class StatsRepository:
    """واجهة قياسية لتحديث وقراءة إحصائيات اللاعبين."""

    @staticmethod
    async def record_result(user_id: int, chat_id: int, game: str, won: bool) -> Any:
        """يسجل نتيجة لعبة (فوز/خسارة) للاعب."""
        return await _update_game_stats(user_id, chat_id, game, won)

    @staticmethod
    async def record_win(user_id: int, chat_id: int, game: str) -> Any:
        return await _update_game_stats(user_id, chat_id, game, True)

    @staticmethod
    async def record_loss(user_id: int, chat_id: int, game: str) -> Any:
        return await _update_game_stats(user_id, chat_id, game, False)
