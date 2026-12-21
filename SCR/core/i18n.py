"""
طبقة ترجمة (i18n) خفيفة للنصوص الموحّدة.
استخدام: t("welcome", name="علي")
يمكن إضافة لغات جديدة في DEFAULT_LOCALE أو ملفات JSON لاحقاً.
"""
from typing import Any

DEFAULT_LOCALE = "ar"

_STRINGS = {
    "ar": {
        # عام
        "play_again":      "🎮 العب مرة أخرى",
        "round_ended":     "⏰ انتهى الوقت",
        "you_won":         "🎉 فزت بالجولة",
        "wrong_answer":    "❌ إجابة غير صحيحة، حاول مرة أخرى",
        "expired_link":    "⌛ هذه الجولة انتهت أو لم تعد متاحة",
        "invalid_link":    "⌛ رابط غير صالح",
        # ملفات تعريف
        "level":           "المستوى",
        "xp":              "نقاط الخبرة",
        "streak":          "السلسلة الحالية",
        "best_streak":     "أعلى سلسلة",
        "wins":            "الانتصارات",
        "achievements":    "الإنجازات",
        "no_achievements": "لم تحرز إنجازات بعد",
        "recent_games":    "آخر الألعاب",
        # تنبيهات
        "level_up":        "🎊 ترقّيت إلى المستوى {level}",
        "achievement_new": "🏅 إنجاز جديد: {title}",
    }
}


def t(key: str, locale: str = DEFAULT_LOCALE, **kwargs: Any) -> str:
    """يرجع النص المترجَم. إذا لم يوجد، يرجع المفتاح نفسه."""
    locale_map = _STRINGS.get(locale) or _STRINGS[DEFAULT_LOCALE]
    text = locale_map.get(key, key)
    if kwargs:
        try:
            return text.format(**kwargs)
        except Exception:
            return text
    return text
