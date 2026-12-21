"""
الحالة المشتركة لجميع ألعاب الـ Inline
"""

import asyncio
import random
from typing import Any

_TWEMOJI = "https://cdnjs.cloudflare.com/ajax/libs/twemoji/14.0.2/72x72"

INLINE_GAMES = [
    {
        "id": "tictactoe",
        "title": "⭕ إكس أو",
        "description": "ضع رمزك قبله واغلق الطريق — 3 متتاليات تحسم الأمر",
        "emoji": "⭕",
        "color": "🔵",
        "thumbnail_url": "https://i.imgur.com/Qdq3Bkd.png",
    },
    {
        "id": "connectfour",
        "title": "🎯 أربعة على التوالي",
        "description": "أسقط القطع في لوحة 6×7 واصنع أربعة متتالية",
        "emoji": "🎯",
        "color": "🔵",
        "thumbnail_url": "https://i.imgur.com/Qdq3Bkd.png",
    },
    {
        "id": "wouldrather",
        "title": "🤔 لو خيروك",
        "description": "سؤالان صعبان — اختر وشاهد رأي المجموعة مباشرة",
        "emoji": "🤔",
        "color": "🟣",
        "thumbnail_url": f"{_TWEMOJI}/1f914.png",
    },
    {
        "id": "xo8",
        "title": "❎ إكس أو 8×8",
        "description": "لوحة ضخمة 8×8 — كوّن 5 رموز متتالية قبل أن يسبقك",
        "emoji": "❎",
        "color": "🔵",
        "thumbnail_url": "https://i.imgur.com/Qdq3Bkd.png",
    },
    {
        "id": "duel",
        "title": "⚔️ المبارزة",
        "description": "اختر سلاحك وأرسل الضربة — من سيبقى واقفاً؟",
        "emoji": "⚔️",
        "color": "🔴",
        "thumbnail_url": f"{_TWEMOJI}/2694.png",
    },
    {
        "id": "rps",
        "title": "✂️ حجر ورقة مقص",
        "description": "ثلاثة خيارات واحد فقط يكسر الآخر — من يفوز؟",
        "emoji": "✂️",
        "color": "🟢",
        "thumbnail_url": f"{_TWEMOJI}/2702.png",
    },
    {
        "id": "mahabis",
        "title": "👊 المحيبس",
        "description": "الخاتم في يد واحدة — خمّن أيها وانتزع الفوز",
        "emoji": "👊",
        "color": "🟡",
        "thumbnail_url": f"{_TWEMOJI}/1f44a.png",
    },
    {
        "id": "millionaire",
        "title": "💰 من سيربح المليون",
        "description": "15 سؤالاً متصاعداً مع 3 مساعدات — هل تصل للقمة؟",
        "emoji": "💰",
        "color": "🟡",
        "thumbnail_url": f"{_TWEMOJI}/1f4b0.png",
    },
    {
        "id": "minesweeper",
        "title": "💣 كاشف الألغام",
        "description": "افتح الخلايا بحذر — خطأ واحد يعني الانفجار",
        "emoji": "💣",
        "color": "🟤",
        "thumbnail_url": f"{_TWEMOJI}/1f4a3.png",
    },
    {
        "id": "mquiz3",
        "title": "🏆 مسابقة ثقافية — 3 جولات",
        "description": "3 أسئلة سريعة — أسرع الحضور في الإجابة يتصدر",
        "emoji": "🏆",
        "color": "🟣",
        "thumbnail_url": f"{_TWEMOJI}/1f3c6.png",
    },
    {
        "id": "mquiz5",
        "title": "🎯 مسابقة ثقافية — 5 جولات",
        "description": "5 جولات ثقافية متنوعة — من يحافظ على تركيزه حتى النهاية؟",
        "emoji": "🎯",
        "color": "🟣",
        "thumbnail_url": f"{_TWEMOJI}/1f3af.png",
    },
    {
        "id": "mquiz10",
        "title": "🌟 مسابقة ثقافية — 10 جولات",
        "description": "10 جولات مكثفة — المتصدر الحقيقي هو من يصمد للنهاية",
        "emoji": "🌟",
        "color": "🟣",
        "thumbnail_url": f"{_TWEMOJI}/1f31f.png",
    },
    {
        "id": "confession",
        "title": "💌 صارحني",
        "description": "أطلق صندوقك السري — ودع القلوب تتكلم بلا خوف",
        "emoji": "💌",
        "color": "🟣",
        "thumbnail_url": f"{_TWEMOJI}/1f48c.png",
    },
    {
        "id": "roulette",
        "title": "🎡 روليت السحب",
        "description": "الجميع يدخل — القدر وحده يختار من يفوز",
        "emoji": "🎡",
        "color": "🔴",
        "thumbnail_url": f"{_TWEMOJI}/1f3a1.png",
        "hidden": True,   # مُخفي من البحث — يُطلق فقط من إدارة القناة
    },
    {
        "id": "ahkam",
        "title": "⚖️ روليت الأحكام",
        "description": "الفائز يحكم على الخاسر — والحكم لا مفر منه 😂",
        "emoji": "⚖️",
        "color": "🟠",
        "thumbnail_url": f"{_TWEMOJI}/2696.png",
    },
    {
        "id": "animaljamad",
        "title": "🐾 حيوان جماد",
        "description": "فئة وحرف — أول من يرسل الجواب في الخاص يفوز",
        "emoji": "🐾",
        "color": "🟢",
        "thumbnail_url": f"{_TWEMOJI}/1f43e.png",
    },
    {
        "id": "gg_flag",
        "title": "🌍 خمن العلم",
        "description": "علم دولة يظهر — أرسل اسمها في الخاص قبل الجميع",
        "emoji": "🌍",
        "color": "🔵",
        "thumbnail_url": f"{_TWEMOJI}/1f3f3.png",
    },
    {
        "id": "gg_scramble",
        "title": "🔤 ترتيب الحروف",
        "description": "حروف مبعثرة تنتظر من يرتبها — هل أنت الأسرع؟",
        "emoji": "🔤",
        "color": "🟢",
        "thumbnail_url": f"{_TWEMOJI}/1f524.png",
    },
    {
        "id": "gg_math",
        "title": "📐 تحدي الرياضيات",
        "description": "مسألة حسابية واحدة — أسرع عقل يرسل الجواب يفوز",
        "emoji": "📐",
        "color": "🟡",
        "thumbnail_url": f"{_TWEMOJI}/1f522.png",
    },
    {
        "id": "gg_speed",
        "title": "⚡ تحدي السرعة",
        "description": "انسخ الجملة بالضبط في الخاص — الأسرع بلا أخطاء يفوز",
        "emoji": "⚡",
        "color": "🟠",
        "thumbnail_url": f"{_TWEMOJI}/26a1.png",
    },
    {
        "id": "gg_translation",
        "title": "🌐 ترجمة الكلمات",
        "description": "كلمة إنجليزية — ترجمها بالعربية في الخاص قبل الجميع",
        "emoji": "🌐",
        "color": "🔵",
        "thumbnail_url": f"{_TWEMOJI}/1f310.png",
    },
    {
        "id": "gg_proverbs",
        "title": "💬 أكمل المثل",
        "description": "بداية مثل عربي أصيل — أكمله في الخاص قبل الجميع",
        "emoji": "💬",
        "color": "🟣",
        "thumbnail_url": f"{_TWEMOJI}/1f4ac.png",
    },
    {
        "id": "gg_ghayma",
        "title": "☁️ غيمة الإيموجي",
        "description": "إيموجيات مجتمعة تخفي معنى — خمّنه في الخاص قبل الجميع",
        "emoji": "☁️",
        "color": "🔵",
        "thumbnail_url": f"{_TWEMOJI}/2601.png",
    },
    {
        "id": "hideseek",
        "title": "🙈 الغميضة الجماعية",
        "description": "باحث واحد والكل يختبئ سراً — 7 محاولات فقط لإيجادهم!",
        "emoji": "🙈",
        "color": "🟣",
        "thumbnail_url": f"{_TWEMOJI}/1f648.png",
    },
    {
        "id": "gg_odd_word",
        "title": "🔍 الكلمة المختلفة",
        "description": "4 كلمات وواحدة لا تنتمي — أرسل الكلمة المختلفة في الخاص · أول إجابة تفوز",
        "emoji": "🔍",
        "color": "🟢",
        "thumbnail_url": f"{_TWEMOJI}/1f50d.png",
    },
    {
        "id": "gg_guess_dish",
        "title": "🍽 خمّن الطبخة",
        "description": "مكونات طبخة مشهورة — خمّن اسمها في الخاص · أول إجابة تفوز",
        "emoji": "🍽",
        "color": "🟠",
        "thumbnail_url": f"{_TWEMOJI}/1f37d.png",
    },
]

# ── ألعاب الفِكاهة (نسب وقياسات) — تُسجَّل ديناميكياً ──
def _register_fun_games() -> None:
    from SCR.handlers.inline_games._helpers_fun import FUN_GAMES, fun_inline_thumbnail
    for g in FUN_GAMES:
        INLINE_GAMES.append({
            "id": f"fun_{g['kind']}",
            "title": g["title"],
            "description": g["description"],
            "emoji": g["emoji"],
            "color": "🟣",
            "thumbnail_url": fun_inline_thumbnail(g),
        })


_register_fun_games()

inline_pending_rooms: dict[str, dict[str, Any]] = {}
inline_active_games: dict[str, dict[str, Any]] = {}
inline_ms_games: dict[str, dict[str, Any]] = {}
inline_mill_games: dict[str, dict[str, Any]] = {}
inline_checkers_games: dict[str, dict[str, Any]] = {}
inline_xo8_games: dict[str, dict[str, Any]] = {}
inline_quiz_games: dict[str, dict[str, Any]] = {}
inline_multiquiz_games: dict[str, dict[str, Any]] = {}
# تُجهّز المسابقات الثقافية أثناء بحث المستخدم حتى تظهر الجولة الأولى
# مباشرةً عند اختيار النتيجة، بدل عرض رسالة "جاري التحضير".
inline_prepared_multiquiz: dict[str, dict[str, Any]] = {}
# قفل لكل جلسة مسابقة لمنع race condition في تحديث النقاط
_imquiz_locks: dict[str, asyncio.Lock] = {}

def get_imquiz_lock(sid: str) -> asyncio.Lock:
    """يُعيد قفل asyncio الخاص بجلسة المسابقة، وينشئه إن لم يكن موجوداً."""
    if sid not in _imquiz_locks:
        _imquiz_locks[sid] = asyncio.Lock()
    return _imquiz_locks[sid]

def remove_imquiz_lock(sid: str) -> None:
    """يحذف قفل الجلسة عند انتهائها."""
    _imquiz_locks.pop(sid, None)
inline_roulette_games: dict[str, dict[str, Any]] = {}
inline_ahkam_games: dict[str, dict[str, Any]] = {}

_secure_random = random.SystemRandom()
_inline_quiz_history_ready = False
_INLINE_QUIZ_COOLDOWN_DAYS = 3
