"""
ألعاب الفِكاهة الإنلاين — نسب وقياسات ممتعة بضغطة زر.

كل لعبة:
  • تظهر في نتائج البحث عند كتابة @bot_username.
  • عند اختيارها، تظهر رسالة دعوة جميلة باسم المُنشِئ.
  • عند الضغط على الزر، يحسب البوت نتيجة عشوائية جديدة من 0 إلى 100،
    ويحرّر الرسالة بنتيجة مزخرفة + زر «العب مرة أخرى».
"""

import html
import secrets
import time
from SCR.utils.emojis import E, strip_custom_emojis

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from SCR.handlers.inline_games._state import _TWEMOJI
from SCR.handlers.inline_games._fun_phrases import get_fun_phrase


# ════════════════════════════════════════════════════════════
#  تعريف الألعاب
# ════════════════════════════════════════════════════════════
#
# kind            : معرّف داخلي قصير (يدخل في callback_data)
# title           : عنوان البطاقة في نتائج البحث
# description     : وصفها في نتائج البحث
# emoji           : إيموجي اللعبة
# action          : فعل الدعوة (يظهر في رسالة البطاقة)
# unit            : كيف تُعرض النتيجة («%»، «درجة»، «من 100» …)
# pair            : True إذا كانت اللعبة تُقاس بين شخصين (اسم1 ↔ اسم2)
# tiers           : 5 شرائح (label, comment) من الأدنى للأعلى
# thumbnail_emoji : كود الإيموجي (هكساديسيمال) لـ Twemoji thumbnail
# keywords        : كلمات بحث للظهور في الإنلاين
#
FUN_GAMES = [
    {
        "kind": "hug",
        "title": "🤗 قياس قوة الحضن",
        "description": "كم نسبة قوة حضنك؟ اضغط واكتشف",
        "emoji": "🤗",
        "action": "يريد قياس قوة الحضن معك",
        "unit": "%",
        "pair": True,
        "label_word": "حضن",
        "thumbnail_emoji": "1f917",
        "keywords": ["حضن", "حضنه", "قياس الحضن", "قوة الحضن", "hug"],
    },
    {
        "kind": "love",
        "title": "💘 نسبة الحب",
        "description": "ما نسبة الحب بينك وبين صديقك؟",
        "emoji": "💘",
        "action": "يريد قياس نسبة الحب معك",
        "unit": "%",
        "pair": True,
        "label_word": "حب",
        "tiers": [
            ("💔 لا يوجد حب",     "لا شيء يجمعكما حالياً."),
            ("🌧 حب باهت",        "هناك ودّ، لكن بلا شرارة."),
            ("💖 حب لطيف",        "حب جميل وهادئ."),
            ("💞 حب قوي",         "حب يستحق أن يُروى"),
            ("💘 حب أبدي",        "قلبان نبضهما واحد"),
        ],
        "thumbnail_emoji": "1f498",
        "keywords": ["نسبة الحب", "love", "العشق", "قلب", "احبك", "أحبك"],
    },
    {
        "kind": "iq",
        "title": f"{E.BRAIN} قياس الذكاء",
        "description": "كم نسبة ذكائك اليوم؟",
        "emoji": f"{E.BRAIN}",
        "action": "يريد قياس نسبة ذكائك",
        "unit": "نقطة",
        "pair": False,
        "label_word": "ذكاء",
        "tiers": [
            ("😅 ذكاء متواضع",  "اليوم ليس يومك الذهبي."),
            ("🤔 ذكاء عادي",    "تفكيرك سليم في الغالب."),
            (f"{E.BULB} ذكاء جيد",     "أفكارك تلمع بانتظام"),
            (f"{E.ROCKET} ذكاء عالٍ",    "عقلك حاسوب بشري"),
            ("🧬 عبقري نادر",   "اينشتاين يطلب نصيحتك"),
        ],
        "thumbnail_emoji": "1f9e0",
        "keywords": ["ذكاء", "نسبة الذكاء", "iq", "عبقري", "عقل"],
    },
    {
        "kind": "crazy",
        "title": "😜 نسبة الجنون",
        "description": "كم نسبة جنونك؟ اكتشف الآن",
        "emoji": "😜",
        "action": "يريد قياس نسبة جنونك",
        "unit": "%",
        "pair": False,
        "label_word": "جنون",
        "tiers": [
            ("🧘 عاقل تماماً",    "عقلك يُحسد عليه"),
            ("🙂 عاقل مع لمسة",   "أحياناً تخرج عن المألوف."),
            ("😆 جنون لطيف",      "فيك روح الدعابة"),
            ("🤪 مجنون مُسلٍّ",   "حياتك مغامرة دائمة"),
            ("🚨 جنون كامل",     "احجزوا له غرفة فوراً"),
        ],
        "thumbnail_emoji": "1f61c",
        "keywords": ["جنون", "نسبة الجنون", "مجنون", "crazy"],
    },
    {
        "kind": "lucky",
        "title": "🍀 نسبة الحظ اليوم",
        "description": "هل اليوم يومك؟ تحقّق",
        "emoji": "🍀",
        "action": "يريد قياس حظه اليوم",
        "unit": "%",
        "pair": False,
        "label_word": "حظ",
        "tiers": [
            ("☔ حظ سيّئ",        "ابقَ في البيت اليوم"),
            ("🌫 حظ متذبذب",     "ركّز قبل القرارات."),
            ("🍃 حظ جيد",        "افعل الذي تحبّه."),
            (f"{E.STAR_GLOW} حظ رائع",       "اقتنص الفرص اليوم"),
            (f"{E.TROPHY} حظ خرافي",      "اشترِ يانصيباً الآن"),
        ],
        "thumbnail_emoji": "1f340",
        "keywords": ["حظ", "نسبة الحظ", "lucky", "حظي اليوم", "ابراج"],
    },
    {
        "kind": "beauty",
        "title": f"{E.CROWN} نسبة الجمال",
        "description": "كم نسبة جمالك حسب البوت؟",
        "emoji": f"{E.CROWN}",
        "action": "يريد قياس نسبة جماله",
        "unit": "%",
        "pair": False,
        "label_word": "جمال",
        "tiers": [
            ("🙃 جمال مخفي",      "الجمال من الداخل"),
            ("😊 جمال هادئ",      "ملامح لطيفة ومريحة."),
            (f"{E.SPARKLE} جمال لافت",      "حضورك يُلاحظ بسرعة."),
            (f"{E.DIAMOND} جمال نادر",      "تستحق أن تُرسم لوحة"),
            (f"{E.CROWN} جمال أسطوري",    "العالم يقف لك احتراماً"),
        ],
        "thumbnail_emoji": "1f451",
        "keywords": ["جمال", "نسبة الجمال", "beauty", "وسامة", "حلو"],
    },
    {
        "kind": "lazy",
        "title": "😴 مستوى الكسل",
        "description": "كم نسبة كسلك اليوم؟",
        "emoji": "😴",
        "action": "يريد قياس مستوى كسله",
        "unit": "%",
        "pair": False,
        "label_word": "كسل",
        "tiers": [
            (f"{E.ZAP} نشيط جداً",      "آلة عمل لا تتوقف"),
            ("🏃 نشيط",           "إنتاجيتك ممتازة."),
            ("🛋 كسل خفيف",       "تستحقّ استراحة قهوة."),
            ("😪 كسل واضح",       "السرير يناديك بإلحاح."),
            ("🦥 كسل أسطوري",     "أنت أبطأ من كسلان حقيقي"),
        ],
        "thumbnail_emoji": "1f634",
        "keywords": ["كسل", "كسلان", "lazy", "نوم", "تعب"],
    },
    {
        "kind": "friend",
        "title": f"{E.HANDSHAKE} نسبة الصداقة",
        "description": "ما قوة صداقتك مع صديقك؟",
        "emoji": f"{E.HANDSHAKE}",
        "action": "يريد قياس نسبة الصداقة معك",
        "unit": "%",
        "pair": True,
        "label_word": "صداقة",
        "tiers": [
            ("🥶 صداقة باردة",   "بالكاد تعرفان بعضكما."),
            ("🙂 معارف",          "تحيّة وابتسامة فقط."),
            ("☕ أصدقاء",         "تجمعكما جلسات لطيفة."),
            (f"{E.FIRE} صداقة قوية",     "ظهرٌ لا يخذل"),
            ("💯 أخوّة حقيقية",   "صداقة العمر بلا منازع"),
        ],
        "thumbnail_emoji": "1f91d",
        "keywords": ["صداقة", "صديق", "نسبة الصداقة", "friend", "اخوة"],
    },
    {
        "kind": "brave",
        "title": f"{E.LION} نسبة الشجاعة",
        "description": "هل أنت أسد أم قطّة؟",
        "emoji": f"{E.LION}",
        "action": "يريد قياس شجاعته",
        "unit": "%",
        "pair": False,
        "label_word": "شجاعة",
        "tiers": [
            ("🐭 جبان",          "تخاف من ظلّك"),
            ("🐱 خجول",          "تُفضّل الانسحاب الهادئ."),
            ("🐯 شجاع",          "تواجه التحديات بثقة."),
            ("🦅 مقدام",         "لا تتراجع عن قرار"),
            (f"{E.LION} ملك الشجعان",   "قلبك من حديد"),
        ],
        "thumbnail_emoji": "1f981",
        "keywords": ["شجاعة", "شجاع", "brave", "اسد", "جبان"],
    },
    {
        "kind": "evil",
        "title": "😈 نسبة الشر",
        "description": "كم نسبة الشيطنة في داخلك؟",
        "emoji": "😈",
        "action": "يريد قياس نسبة شيطنته",
        "unit": "%",
        "pair": False,
        "label_word": "شيطنة",
        "tiers": [
            ("😇 ملاك طاهر",       "قلب أبيض كالثلج"),
            ("🙂 طيب القلب",      "خير ولا تُؤذي أحداً."),
            ("😏 شقي لطيف",       "تحب المقالب البريئة."),
            ("😈 شيطان صغير",     "خططك تُربك الجميع"),
            ("👹 شر مطلق",        "ابتعدوا عنه"),
        ],
        "thumbnail_emoji": "1f608",
        "keywords": ["شر", "شيطان", "شيطنة", "evil", "خبيث"],
    },
]

# قاموس سريع للبحث عن لعبة من خلال kind
FUN_BY_KIND = {g["kind"]: g for g in FUN_GAMES}


# ════════════════════════════════════════════════════════════
#  حالة الذاكرة
# ════════════════════════════════════════════════════════════
#
# room_id ("fun_<kind>_<short>") -> {
#     "kind", "creator_id", "creator_name", "inline_message_id",
#     "created_at", "finished"
# }
#
inline_fun_rooms: dict = {}

# تنظيف بسيط: نسقط الغرف الأقدم من 6 ساعات
_FUN_ROOM_TTL = 6 * 60 * 60


def _purge_old_fun_rooms() -> None:
    if len(inline_fun_rooms) < 500:
        return
    now = time.time()
    stale = [rid for rid, r in inline_fun_rooms.items()
             if now - r.get("created_at", now) > _FUN_ROOM_TTL]
    for rid in stale:
        inline_fun_rooms.pop(rid, None)


# ════════════════════════════════════════════════════════════
#  حساب النتيجة (عشوائي ثابت لنفس الزوج/اليوم)
# ════════════════════════════════════════════════════════════

def compute_fun_percent(kind: str, creator_id: int, partner_id: int) -> int:
    """
    يُرجع نسبة عشوائية حقيقية بين 0 و100 — تتغير في كل ضغطة.
    """
    return secrets.randbelow(101)


def percent_to_tier_index(percent: int) -> int:
    if percent <= 10:
        return 0
    if percent <= 30:
        return 1
    if percent <= 60:
        return 2
    if percent <= 85:
        return 3
    return 4


def _percent_bar(percent: int, width: int = 10) -> str:
    filled = round(percent / 100 * width)
    filled = max(0, min(width, filled))
    return "▰" * filled + "▱" * (width - filled)


# ════════════════════════════════════════════════════════════
#  بناء النصوص واللوحات
# ════════════════════════════════════════════════════════════

def fun_intro_text(game: dict, creator_name: str) -> str:
    name = html.escape((creator_name or "؟").strip())
    return (
        f"{game['emoji']} <b>{name}</b> {game['action']}\n\n"
        f"<blockquote><i>اضغط الزر أدناه لمعرفة النتيجة</i></blockquote>"
    )


def fun_play_keyboard(room_id: str, kind: str) -> InlineKeyboardMarkup:
    short = room_id.split("_", 2)[-1]  # بعد "fun_<kind>_"
    emoji = strip_custom_emojis(FUN_BY_KIND[kind]['emoji'])
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text=f"{emoji} اضغط لمعرفة النتيجة",
            callback_data=f"funp_{kind}_{short}", style="primary")
    ]])


def fun_replay_keyboard(kind: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="🎮 العب مرة أخرى",
            switch_inline_query="", style="primary")
    ]])


def fun_result_text(
    game: dict,
    creator_name: str,
    partner_name: str,
    percent: int,
) -> str:
    tier_index = percent_to_tier_index(percent)
    label, comment = get_fun_phrase(game["kind"], tier_index)
    pname = html.escape((partner_name or "؟").strip())
    title_clean = html.escape(game["title"].replace(game["emoji"], "").strip())
    unit = game.get("unit", "%")

    return (
        f'"{pname}"\n'
        f"{game['emoji']} {title_clean}: "
        f"<b>{percent}{unit if unit == '%' else ' ' + unit}</b>\n"
        f"💭 <i>{html.escape(label + ' — ' + comment)}</i>"
    )


def fun_inline_thumbnail(game: dict) -> str:
    return f"{_TWEMOJI}/{game['thumbnail_emoji']}.png"
