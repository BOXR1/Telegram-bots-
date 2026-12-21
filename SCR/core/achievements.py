"""
نظام الشارات (Achievements/Badges) — 38 شارة في 6 فئات.
الفئات:
  🌱 مستويات       — 11 شارة  (كل 5 مستويات تقريباً)
  🏆 انتصارات      —  9 شارات (1→1000 فوز)
  🔥 سلاسل         —  6 شارات (3→30 متتاليات)
  ✨ مراحل XP      —  5 شارات (100→10000 XP)
  🎮 تنوع الألعاب  —  5 شارات (3→20 لعبة مختلفة)
  🎯 ألعاب محددة   —  8 شارات (20 فوز في لعبة واحدة)
"""
import logging
from typing import Dict, List, Optional

from SCR.database.pool import get_db_pool

logger = logging.getLogger(__name__)


# ─── قاموس كل الشارات ─────────────────────────────────────────────────────────
ACHIEVEMENTS: Dict[str, dict] = {

    # ── 🌱 مستويات ──────────────────────────────────────────────────────────
    "level_3":   {"cat": "مستويات",  "emoji": "🌱",  "title": "البداية",         "desc": "وصلت للمستوى 3"},
    "level_5":   {"cat": "مستويات",  "emoji": "⭐",   "title": "لمعة أولى",       "desc": "وصلت للمستوى 5"},
    "level_10":  {"cat": "مستويات",  "emoji": "🌟",   "title": "نجم صاعد",        "desc": "وصلت للمستوى 10"},
    "level_15":  {"cat": "مستويات",  "emoji": "💫",   "title": "بريق",            "desc": "وصلت للمستوى 15"},
    "level_20":  {"cat": "مستويات",  "emoji": "🔷",   "title": "محترف",           "desc": "وصلت للمستوى 20"},
    "level_25":  {"cat": "مستويات",  "emoji": "💎",   "title": "الماسي",          "desc": "وصلت للمستوى 25"},
    "level_30":  {"cat": "مستويات",  "emoji": "🌙",   "title": "قمر",             "desc": "وصلت للمستوى 30"},
    "level_40":  {"cat": "مستويات",  "emoji": "☀️",   "title": "شمس",             "desc": "وصلت للمستوى 40"},
    "level_50":  {"cat": "مستويات",  "emoji": "👑",   "title": "الملك",           "desc": "وصلت للمستوى 50"},
    "level_75":  {"cat": "مستويات",  "emoji": "🌌",   "title": "نجم الكون",       "desc": "وصلت للمستوى 75"},
    "level_100": {"cat": "مستويات",  "emoji": "🔱",   "title": "إله الألعاب",     "desc": "وصلت للمستوى 100"},
    "level_150": {"cat": "مستويات",  "emoji": "💠",   "title": "ما وراء",         "desc": "وصلت للمستوى 150"},
    "level_200": {"cat": "مستويات",  "emoji": "♾️",   "title": "لا نهائي",        "desc": "وصلت للمستوى 200"},
    "level_300": {"cat": "مستويات",  "emoji": "✴️",   "title": "أسطوري",          "desc": "وصلت للمستوى 300"},
    "level_500": {"cat": "مستويات",  "emoji": "🌀",   "title": "كوني",            "desc": "وصلت للمستوى 500"},

    # ── 🏆 انتصارات ──────────────────────────────────────────────────────────
    "first_win": {"cat": "انتصارات", "emoji": "🥇",   "title": "أول فوز",          "desc": "ربحت أول جولة"},
    "wins_5":    {"cat": "انتصارات", "emoji": "🥉",   "title": "خماسي",           "desc": "5 انتصارات"},
    "wins_10":   {"cat": "انتصارات", "emoji": "🏅",   "title": "محارب",           "desc": "10 انتصارات"},
    "wins_25":   {"cat": "انتصارات", "emoji": "🎖️",  "title": "المنافس",         "desc": "25 انتصاراً"},
    "wins_50":   {"cat": "انتصارات", "emoji": "🏆",   "title": "بطل",             "desc": "50 انتصاراً"},
    "wins_100":  {"cat": "انتصارات", "emoji": "👑",   "title": "أسطورة",          "desc": "100 انتصار"},
    "wins_250":  {"cat": "انتصارات", "emoji": "💎",   "title": "الملك",           "desc": "250 انتصاراً"},
    "wins_500":  {"cat": "انتصارات", "emoji": "🌟",   "title": "نجم البوت",       "desc": "500 انتصار"},
    "wins_1000": {"cat": "انتصارات", "emoji": "🔱",   "title": "الإمبراطور",      "desc": "1000 انتصار"},

    # ── 🔥 سلاسل الانتصار ────────────────────────────────────────────────────
    "streak_3":  {"cat": "سلاسل",    "emoji": "🔥",   "title": "ساخن",            "desc": "3 انتصارات متتالية"},
    "streak_5":  {"cat": "سلاسل",    "emoji": "🔥🔥", "title": "نار",             "desc": "5 انتصارات متتالية"},
    "streak_10": {"cat": "سلاسل",    "emoji": "🌋",   "title": "بركان",           "desc": "10 انتصارات متتالية"},
    "streak_15": {"cat": "سلاسل",    "emoji": "⚡",   "title": "رعد",             "desc": "15 انتصاراً متتالية"},
    "streak_20": {"cat": "سلاسل",    "emoji": "🌪️",  "title": "إعصار",           "desc": "20 انتصاراً متتالية"},
    "streak_30": {"cat": "سلاسل",    "emoji": "🌠",   "title": "نيزك",            "desc": "30 انتصاراً متتالية"},

    # ── ✨ مراحل XP ───────────────────────────────────────────────────────────
    "xp_100":    {"cat": "مراحل XP", "emoji": "💡",   "title": "متعلم",           "desc": "100 نقطة XP"},
    "xp_500":    {"cat": "مراحل XP", "emoji": "📚",   "title": "دارس",            "desc": "500 نقطة XP"},
    "xp_1000":   {"cat": "مراحل XP", "emoji": "🎓",   "title": "خريج",            "desc": "1,000 نقطة XP"},
    "xp_5000":   {"cat": "مراحل XP", "emoji": "🏛️",  "title": "أستاذ",           "desc": "5,000 نقطة XP"},
    "xp_10000":  {"cat": "مراحل XP", "emoji": "🧠",   "title": "عبقري",           "desc": "10,000 نقطة XP"},

    # ── 🎮 تنوع الألعاب ───────────────────────────────────────────────────────
    "games_3":       {"cat": "تنوع",  "emoji": "🎲",  "title": "مستكشف",          "desc": "فاز في 3 ألعاب مختلفة"},
    "polyglot":      {"cat": "تنوع",  "emoji": "🎮",  "title": "متعدد المهارات",  "desc": "فاز في 5 ألعاب مختلفة"},
    "all_rounder":   {"cat": "تنوع",  "emoji": "🎯",  "title": "شامل",            "desc": "فاز في 10 ألعاب مختلفة"},
    "master_of_all": {"cat": "تنوع",  "emoji": "🏅",  "title": "سيد الألعاب",     "desc": "فاز في 15 لعبة مختلفة"},
    "legend_of_all": {"cat": "تنوع",  "emoji": "🌟",  "title": "أسطورة الألعاب",  "desc": "فاز في 20 لعبة مختلفة"},

    # ── 🎯 ألعاب محددة ────────────────────────────────────────────────────────
    "quiz_ace":       {"cat": "ألعاب محددة", "emoji": "📚",  "title": "عبقري المسابقات",      "desc": "20 فوز في المسابقة"},
    "math_genius":    {"cat": "ألعاب محددة", "emoji": "🔢",  "title": "عبقري الرياضيات",      "desc": "20 فوز في الرياضيات"},
    "chess_king":     {"cat": "ألعاب محددة", "emoji": "♟️",  "title": "ملك الداما",           "desc": "15 فوز في الداما"},
    "duel_knight":    {"cat": "ألعاب محددة", "emoji": "⚔️",  "title": "فارس المبارزة",        "desc": "15 فوز في المبارزة"},
    "millionaire_g":  {"cat": "ألعاب محددة", "emoji": "💰",  "title": "المليونير الذهبي",      "desc": "10 فوز في من سيربح المليون"},
    "spy_master":     {"cat": "ألعاب محددة", "emoji": "🕵️", "title": "سيد الجواسيس",         "desc": "10 فوز في الجاسوس"},
    "speedster":      {"cat": "ألعاب محددة", "emoji": "⚡",  "title": "البرق",                "desc": "15 فوز في لعبة السرعة"},
    "flag_expert":    {"cat": "ألعاب محددة", "emoji": "🌍",  "title": "خبير الأعلام",          "desc": "15 فوز في لعبة الأعلام"},
}

TOTAL_ACHIEVEMENTS = len(ACHIEVEMENTS)


# ─── دوال المساعدة ────────────────────────────────────────────────────────────
async def _has(conn, user_id: int, code: str) -> bool:
    async with conn.execute(
        "SELECT 1 FROM user_achievements WHERE user_id = ? AND code = ?",
        (user_id, code),
    ) as cur:
        return bool(await cur.fetchone())


async def _grant(conn, user_id: int, code: str) -> bool:
    if await _has(conn, user_id, code):
        return False
    try:
        await conn.execute(
            "INSERT INTO user_achievements (user_id, code) VALUES (?, ?)",
            (user_id, code),
        )
        return True
    except Exception:
        return False


# ─── الدالة الرئيسية للفحص والمنح ────────────────────────────────────────────
async def check_and_grant(
    user_id: int,
    total_wins: int,
    current_streak: int,
    level: int,
    distinct_games_won: int,
    xp: int = 0,
    game_wins: Optional[Dict[str, int]] = None,
) -> List[str]:
    """
    يتحقّق من الشارات الجديدة ويمنحها.
    يرجع قائمة codes الشارات الجديدة.
    """
    new_codes: List[str] = []
    gw = game_wins or {}

    try:
        pool = await get_db_pool()
        async with pool.write_connection() as conn:

            # ── مستويات ──────────────────────────────────────────────────────
            for n, code in [
                (3, "level_3"), (5, "level_5"), (10, "level_10"),
                (15, "level_15"), (20, "level_20"), (25, "level_25"),
                (30, "level_30"), (40, "level_40"), (50, "level_50"),
                (75, "level_75"), (100, "level_100"), (150, "level_150"),
                (200, "level_200"), (300, "level_300"), (500, "level_500"),
            ]:
                if level >= n and await _grant(conn, user_id, code):
                    new_codes.append(code)

            # ── انتصارات ─────────────────────────────────────────────────────
            if total_wins >= 1 and await _grant(conn, user_id, "first_win"):
                new_codes.append("first_win")
            for n, code in [
                (5, "wins_5"), (10, "wins_10"), (25, "wins_25"),
                (50, "wins_50"), (100, "wins_100"), (250, "wins_250"),
                (500, "wins_500"), (1000, "wins_1000"),
            ]:
                if total_wins >= n and await _grant(conn, user_id, code):
                    new_codes.append(code)

            # ── سلاسل ────────────────────────────────────────────────────────
            for n, code in [
                (3, "streak_3"), (5, "streak_5"), (10, "streak_10"),
                (15, "streak_15"), (20, "streak_20"), (30, "streak_30"),
            ]:
                if current_streak >= n and await _grant(conn, user_id, code):
                    new_codes.append(code)

            # ── مراحل XP ─────────────────────────────────────────────────────
            for n, code in [
                (100, "xp_100"), (500, "xp_500"), (1000, "xp_1000"),
                (5000, "xp_5000"), (10000, "xp_10000"),
            ]:
                if xp >= n and await _grant(conn, user_id, code):
                    new_codes.append(code)

            # ── تنوع الألعاب ─────────────────────────────────────────────────
            for n, code in [
                (3, "games_3"), (5, "polyglot"), (10, "all_rounder"),
                (15, "master_of_all"), (20, "legend_of_all"),
            ]:
                if distinct_games_won >= n and await _grant(conn, user_id, code):
                    new_codes.append(code)

            # ── ألعاب محددة ───────────────────────────────────────────────────
            spec = [
                ("quiz",        20, "quiz_ace"),
                ("math",        20, "math_genius"),
                ("checkers",    15, "chess_king"),
                ("duel",        15, "duel_knight"),
                ("millionaire", 10, "millionaire_g"),
                ("spy",         10, "spy_master"),
                ("speed",       15, "speedster"),
                ("flag",        15, "flag_expert"),
            ]
            for game_type, n, code in spec:
                if gw.get(game_type, 0) >= n and await _grant(conn, user_id, code):
                    new_codes.append(code)

            if new_codes:
                await conn.commit()

    except Exception as e:
        logger.warning(f"check_and_grant failed for user={user_id}: {e}")

    return new_codes


# ─── جلب شارات المستخدم ───────────────────────────────────────────────────────
async def get_user_achievements(user_id: int) -> List[dict]:
    try:
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            async with conn.execute(
                "SELECT code, unlocked_at FROM user_achievements WHERE user_id = ? ORDER BY unlocked_at ASC",
                (user_id,),
            ) as cur:
                rows = await cur.fetchall()
        out = []
        for code, ts in rows:
            meta = ACHIEVEMENTS.get(code)
            if meta:
                out.append({"code": code, "unlocked_at": ts, **meta})
        return out
    except Exception:
        return []


async def get_game_wins_by_type(user_id: int) -> Dict[str, int]:
    """يجلب عدد الانتصارات لكل نوع لعبة للمستخدم."""
    try:
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            async with conn.execute(
                "SELECT game_type, SUM(won) FROM game_stats WHERE user_id = ? GROUP BY game_type",
                (user_id,),
            ) as cur:
                rows = await cur.fetchall()
        return {r[0]: (r[1] or 0) for r in rows}
    except Exception:
        return {}


def format_achievement(code: str) -> Optional[str]:
    a = ACHIEVEMENTS.get(code)
    if not a:
        return None
    return f"{a['emoji']} <b>{a['title']}</b> — <i>{a['desc']}</i>"


def format_achievements_compact(achieved: List[dict]) -> str:
    """يُنسّق قائمة الشارات المكتسبة في سطور مضغوطة."""
    if not achieved:
        return "لا توجد شارات بعد — العب وفز لتكتسب شاراتك! 🎮"
    lines = []
    for a in achieved:
        lines.append(f"{a['emoji']} <b>{a['title']}</b>  <i>{a['desc']}</i>")
    return "\n".join(lines)
