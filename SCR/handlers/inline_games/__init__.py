"""
حزمة معالجات ألعاب الـ Inline
تُصدِّر register_inline_games_handlers فقط
"""

from SCR.handlers.inline_games._handlers import register_inline_games_handlers
from SCR.handlers.inline_games._state import INLINE_GAMES

__all__ = ["register_inline_games_handlers", "INLINE_GAMES"]
