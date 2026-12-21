"""تكوين Logging موحّد لكل البوت.

استخدم ``get_logger(__name__)`` بدلاً من ``logging.getLogger`` المباشر للحصول
على نفس التهيئة (مستوى افتراضي + تنسيق موحّد) عبر كل المكونات.
"""
from __future__ import annotations

import logging
import sys
from typing import Final

_DEFAULT_FORMAT: Final[str] = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
_INITIALISED = False


def _ensure_initialised(level: int = logging.INFO) -> None:
    global _INITIALISED
    if _INITIALISED:
        return
    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setLevel(logging.WARNING)
        handler.setFormatter(logging.Formatter(_DEFAULT_FORMAT))
        root.addHandler(handler)
    root.setLevel(level)
    _INITIALISED = True


def get_logger(name: str | None = None, level: int | None = None) -> logging.Logger:
    """يُرجع logger موحّد التهيئة. ``name`` غالباً ``__name__``."""
    _ensure_initialised()
    logger = logging.getLogger(name)
    if level is not None:
        logger.setLevel(level)
    return logger
