"""نموذج جلسة لعبة موحّد."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
import time


@dataclass
class GameSession:
    """يمثل جلسة لعبة واحدة (للألعاب الفردية أو الجماعية).

    يُستخدم بشكل اختياري بدل القواميس الخام في ``game_sessions``.
    """

    session_id: str
    game: str
    player_id: int
    chat_id: int
    answer: Any = None
    message_id: int | None = None
    start_time: float = field(default_factory=time.time)
    timer_task: Any = None
    extra: dict = field(default_factory=dict)

    def elapsed(self) -> float:
        return time.time() - self.start_time

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "game": self.game,
            "player_id": self.player_id,
            "chat_id": self.chat_id,
            "answer": self.answer,
            "message_id": self.message_id,
            "start_time": self.start_time,
            "timer_task": self.timer_task,
            **self.extra,
        }

    @classmethod
    def from_dict(cls, session_id: str, data: dict) -> "GameSession":
        known = {"game", "player_id", "chat_id", "answer", "message_id", "start_time", "timer_task"}
        extra = {k: v for k, v in data.items() if k not in known}
        return cls(
            session_id=session_id,
            game=data.get("game", ""),
            player_id=data.get("player_id", 0),
            chat_id=data.get("chat_id", 0),
            answer=data.get("answer"),
            message_id=data.get("message_id"),
            start_time=data.get("start_time", time.time()),
            timer_task=data.get("timer_task"),
            extra=extra,
        )
