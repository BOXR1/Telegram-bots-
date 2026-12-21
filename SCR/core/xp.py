"""
نظام XP/المستويات/الرتب/شريط التقدم الموحّد لجميع الألعاب.
يُستدعى تلقائياً من update_game_stats عند الفوز.
"""
import logging
from typing import Optional, Tuple

from SCR.database.pool import get_db_pool, clear_cache

logger = logging.getLogger(__name__)


# ─── نقاط XP لكل لعبة عند الفوز ──────────────────────────────────────────────
XP_PER_WIN = {
    "default":      10,
    "quiz":         15,
    "millionaire":  25,
    "duel":         20,
    "minesweeper":  20,
    "checkers":     20,
    "tictactoe":    10,
    "rps":          5,
    "math":         12,
    "speed":        12,
    "scramble":     12,
    "translation":  12,
    "flag":         12,
    "proverbs":     12,
    "spy":          18,
    "alchemy":      15,
    "memory":       12,
    "riddle":       12,
    "mostlikely":   8,
    "hideseek":     15,
    "mahabis":      10,
}


# ─── الرتب حسب المستوى (بلا حدود — تتصاعد إلى ما لا نهاية) ──────────────────
RANK_TIERS = [
    (500, "🌀", "كوني"),
    (300, "✴️", "أسطوري"),
    (200, "♾️",  "لا نهائي"),
    (150, "💠", "ما وراء"),
    (100, "🔱", "إله الألعاب"),
    (75,  "🌟", "خارق"),
    (50,  "👑", "أسطورة"),
    (40,  "🌙", "قمر"),
    (30,  "☀️", "شمس"),
    (25,  "💎", "الماسي"),
    (20,  "🔷", "محترف"),
    (15,  "🥇", "بطل"),
    (10,  "🥈", "متمرس"),
    (5,   "⚔️", "محارب"),
    (1,   "🌱", "مبتدئ"),
]


def get_rank_title(level: int) -> tuple[str, str]:
    """يُعيد (emoji, title) للرتبة المناسبة للمستوى — بلا سقف."""
    for min_level, emoji, title in RANK_TIERS:
        if level >= min_level:
            return emoji, title
    return "🌱", "مبتدئ"


# ─── حسابات المستويات ─────────────────────────────────────────────────────────
def level_from_xp(xp: int) -> int:
    """
    صيغة مستوى تصاعدية: المستوى N يحتاج N*100 XP تراكمياً.
    المستوى 1 = 0-99 XP
    المستوى 2 = 100-299 XP
    المستوى 3 = 300-599 XP ... إلخ
    """
    if xp <= 0:
        return 1
    n, total = 1, 100
    while xp >= total:
        n += 1
        total += n * 100
    return n


def xp_for_level_start(level: int) -> int:
    """إجمالي XP المطلوب لبداية مستوى معيّن."""
    if level <= 1:
        return 0
    return sum(i * 100 for i in range(1, level))


def xp_needed_for_level(level: int) -> int:
    """كمية XP المطلوبة لإنجاز هذا المستوى (من بدايته حتى نهايته)."""
    return level * 100


def xp_needed_for_next_level(xp: int) -> int:
    """كمية XP الباقية للمستوى القادم."""
    cur_lvl = level_from_xp(xp)
    level_start = xp_for_level_start(cur_lvl)
    level_total = xp_needed_for_level(cur_lvl)
    return level_start + level_total - xp


def xp_progress_bar(xp: int, width: int = 12) -> str:
    """
    يُنشئ شريط XP بصري.
    مثال: ████████░░░░  67%  (450/675)
    """
    cur_lvl   = level_from_xp(xp)
    lvl_start = xp_for_level_start(cur_lvl)
    lvl_total = xp_needed_for_level(cur_lvl)

    current_in_level = xp - lvl_start
    pct = min(int((current_in_level / lvl_total) * 100), 100)
    filled  = int((current_in_level / lvl_total) * width)
    filled  = max(0, min(filled, width))
    empty   = width - filled

    bar = "█" * filled + "░" * empty
    return f"{bar}  {pct}%\n{current_in_level:,} / {lvl_total:,} XP"


# ─── award_xp ─────────────────────────────────────────────────────────────────
async def award_xp(user_id: int, game_type: str, won: bool) -> Optional[Tuple[int, int, int, bool]]:
    """
    يضيف XP للمستخدم ويحدّث المستوى وسلسلة الانتصارات.
    يرجع (new_xp, new_level, current_streak, leveled_up) أو None عند الخطأ.
    """
    if not won:
        return None
    xp_gain = XP_PER_WIN.get(game_type, XP_PER_WIN["default"])

    try:
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            await conn.execute(
                "INSERT OR IGNORE INTO user_profiles (user_id) VALUES (?)",
                (user_id,),
            )
            async with conn.execute(
                "SELECT xp, level, current_streak, best_streak FROM user_profiles WHERE user_id = ?",
                (user_id,),
            ) as cur:
                row = await cur.fetchone()
            old_xp     = row[0] if row else 0
            old_level  = row[1] if row else 1
            cur_streak = (row[2] if row else 0) + 1
            best_streak = max(row[3] if row else 0, cur_streak)

            new_xp    = old_xp + xp_gain
            new_level = level_from_xp(new_xp)
            leveled_up = new_level > old_level

            await conn.execute(
                """UPDATE user_profiles
                   SET xp = ?, level = ?, current_streak = ?, best_streak = ?,
                       last_win_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
                   WHERE user_id = ?""",
                (new_xp, new_level, cur_streak, best_streak, user_id),
            )
            await conn.commit()
            clear_cache(f"profile_{user_id}")
            return new_xp, new_level, cur_streak, leveled_up
    except Exception as e:
        logger.warning(f"award_xp failed for user={user_id}: {e}")
        return None


async def reset_streak(user_id: int):
    """يصفّر سلسلة الانتصارات (عند الخسارة)."""
    try:
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            await conn.execute(
                "INSERT OR IGNORE INTO user_profiles (user_id) VALUES (?)",
                (user_id,),
            )
            await conn.execute(
                "UPDATE user_profiles SET current_streak = 0 WHERE user_id = ?",
                (user_id,),
            )
            await conn.commit()
            clear_cache(f"profile_{user_id}")
    except Exception:
        pass


async def get_profile(user_id: int) -> dict:
    """يجلب ملف اللاعب الكامل (XP، مستوى، سلسلة، رتبة، شريط تقدم)."""
    try:
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            async with conn.execute(
                "SELECT xp, level, current_streak, best_streak FROM user_profiles WHERE user_id = ?",
                (user_id,),
            ) as cur:
                row = await cur.fetchone()
        if not row:
            xp, level, streak, best = 0, 1, 0, 0
        else:
            xp, level, streak, best = row[0], row[1], row[2], row[3]

        rank_emoji, rank_title = get_rank_title(level)
        return {
            "xp":             xp,
            "level":          level,
            "current_streak": streak,
            "best_streak":    best,
            "next_level_in":  xp_needed_for_next_level(xp),
            "rank_emoji":     rank_emoji,
            "rank_title":     rank_title,
            "progress_bar":   xp_progress_bar(xp),
        }
    except Exception:
        return {
            "xp": 0, "level": 1, "current_streak": 0, "best_streak": 0,
            "next_level_in": 100, "rank_emoji": "🌱", "rank_title": "مبتدئ",
            "progress_bar": xp_progress_bar(0),
        }


async def get_xp_leaderboard(limit: int = 10):
    try:
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            async with conn.execute(
                """SELECT p.user_id, COALESCE(u.first_name, 'لاعب'), p.xp, p.level
                   FROM user_profiles p
                   LEFT JOIN users u ON u.user_id = p.user_id
                   ORDER BY p.xp DESC LIMIT ?""",
                (limit,),
            ) as cur:
                return await cur.fetchall()
    except Exception:
        return []
