from __future__ import annotations
import html
import re
from SCR.config import OWNER_ID


def create_user_mention(name: str | None, user_id: int) -> str:
    if name is None:
        name = "مجهول"
    clean = re.sub(r"\s+", " ", name.replace("\u200b", "").replace("\u3164", "")).strip()
    if not clean:
        clean = "مجهول"
    return f'<a href="tg://user?id={user_id}">{html.escape(clean)}</a>'


def is_group_chat(chat_id: int, user_id: int) -> bool:
    return chat_id != user_id


def verify_game_session(session_id: str, user_id: int, game_sessions: dict) -> bool:
    if session_id not in game_sessions:
        return False
    session = game_sessions[session_id]
    if "player_id" in session and session["player_id"] != user_id:
        return False
    return True


def is_owner(user_id: int) -> bool:
    return user_id == OWNER_ID


def get_game_name_arabic(game_type: str) -> str:
    game_names = {
        "duel":          "⚔️ المبارزة",
        "tictactoe":     "⭕ إكس أو",
        "connectfour":   "🎯 أربعة على التوالي",
        "rps":           "✂️ حجر ورقة مقص",
        "mahabis":       "👊 المحيبس",
        "quickdraw":     "🎯 الهدف السريع",
        "quiz":          "🧠 اختبار الذكاء",
        "channel_quiz":  "📚 مسابقة القناة",
        "scramble":      "🔤 ترتيب الكلمات",
        "memory":        "🧩 لعبة الذاكرة",
        "math":          "🔢 تحدي الرياضيات",
        "translation":   "🌍 ترجمة الكلمات",
        "riddle":        "🧩 الألغاز",
        "truefalse":     "✅ صح أم خطأ",
        "speed_typing":  "⚡ الأسرع",
        "millionaire":   "💰 المليون",
        "crossword":     "🔡 الحروف المتقاطعة",
        "spy":           "🕵️ برا السالفة",
        "flag":          "🏳️ خمن العلم",
        "cups":          "🥤 تخمين الأكواب",
        "proverbs":      "🎤 أكمل المثل",
        "checkers":      "🏁 الدامة",
        "confession":    "💌 صندوق الاعترافات",
        "mostlikely":    "🤔 الأكثر احتمالاً",
        "alchemy":       "⚗️ معركة الكيميائيين",
    }
    return game_names.get(game_type, game_type)


AI_SUPPORTED_GAMES = ["duel", "tictactoe", "rps", "mahabis"]
