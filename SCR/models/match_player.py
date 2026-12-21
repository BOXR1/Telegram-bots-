"""نموذج لاعب في مباراة Online — متوافق مع matchmaking_manager.MatchPlayer القائم."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class MatchPlayer:
    user_id: int
    username: str
    first_name: str
    joined_at: float

    @property
    def display_name(self) -> str:
        return self.first_name or self.username or f"لاعب {self.user_id}"
