"""
نظام تسجيل الألعاب التلقائي
يكتشف جميع مجلدات الألعاب ويسجلها تلقائياً دون الحاجة لتعديل main.py عند إضافة لعبة جديدة.
"""

import importlib
import logging
import pkgutil
from pathlib import Path
from typing import List, Tuple
from SCR.games.text_commands import register_game_text_commands

logger = logging.getLogger(__name__)

_GAMES_DIR = Path(__file__).parent

_SKIP_MODULES = {"common", "registry", "commands", "matchmaking_manager", "spy_handlers", "duel_handlers", "alchemy", "truefalse"}


def discover_games() -> List[Tuple[str, object]]:
    """اكتشاف جميع وحدات الألعاب تلقائياً من المجلدات الفرعية."""
    games = []
    for item in sorted(_GAMES_DIR.iterdir()):
        if not item.is_dir():
            continue
        name = item.name
        if name.startswith("_") or name in _SKIP_MODULES:
            continue
        init_file = item / "__init__.py"
        if not init_file.exists():
            continue
        try:
            module = importlib.import_module(f"SCR.games.{name}")
            if hasattr(module, "register"):
                games.append((name, module))
            else:
                logger.debug(f"تخطي {name}: لا تحتوي على دالة register()")
        except Exception as e:
            logger.error(f"فشل تحميل لعبة '{name}': {e}", exc_info=True)
    return games


def register_all_games(dp, include_text_commands: bool = True) -> int:
    """تسجيل جميع الألعاب المكتشفة مع الـ Dispatcher. يُعيد عدد الألعاب المسجلة."""
    if include_text_commands:
        try:
            count = register_game_text_commands(dp)
            logger.info(f"✅ تم تسجيل {count} أمر نصي للألعاب من الملف المركزي")
        except Exception as e:
            logger.warning(f"❌ فشل تسجيل أوامر الألعاب النصية المركزية: {e}", exc_info=True)
    games = discover_games()
    registered = 0
    for name, module in games:
        try:
            module.register(dp)
            registered += 1
            logger.info(f"✅ تم تسجيل لعبة: {name}")
        except Exception as e:
            logger.warning(f"❌ فشل تسجيل لعبة {name}: {e}", exc_info=True)
    logger.info(f"تم تسجيل {registered}/{len(games)} لعبة")
    return registered
