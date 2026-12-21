"""
دوال مساعدة للعبة «روليت الأحكام» inline.

الفكرة:
  • المنشئ ينشر روليت في أي مجموعة.
  • اللاعبون يضغطون «انضمام».
  • المنشئ يضغط «{E.TARGET} دوّر العجلة» → يُختار فائز عشوائي من المشاركين،
    وخاسر عشوائي آخر، ويُعطى الفائز حُكماً جاهزاً من قائمة منوّعة
    لتنفيذه على الخاسر — أو يستطيع اختياره بنفسه.
  • أسماء المشاركين تُعرض داخل blockquote، وعند تجاوز 5 تُطوى تلقائياً
    بـ blockquote expandable.

ملاحظات الأداء/الأمان:
  • الكلاسات هنا لا تحتفظ بحالة — كل الحالة في dict مشترك في _state.py
    مع TTL/تنظيف دوري في الـ handler.
  • الأسماء تُهرَّب HTML وتُقَصَّر إلى 40 حرفاً لمنع الإساءة.
  • قائمة الأحكام طويلة ومتنوّعة (60+) لتجنّب التكرار في الجلسات الكبيرة.
"""

from __future__ import annotations

import html
import random
from typing import Iterable

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from SCR.utils.emojis import E


# ════════════════════════════════════════════════════════════
#  قائمة الأحكام (يمكن إضافة المزيد بسهولة)
# ════════════════════════════════════════════════════════════
AHKAM_LIST: tuple[str, ...] = (
    "يرسل ستيكر مضحك في الجروب 😂",
    "يكتب اسمه بالمقلوب 🔄",
    "يخبر الجميع عن أكثر شيء يحرجه 😳",
    f"يرسل صورة شخصيته الكرتونية المفضّلة {E.PALETTE}",
    "يقول نكتة مرة وحدة بدون ضحك 🤣",
    f"يكتب جملة بلا حروف منقوطة {E.WRITING}",
    f"يرسل آخر صورة في معرضه {E.CAMERA}",
    "يغيّر اسمه في الجروب لمدة ساعة 📛",
    f"يقول 5 صفات إيجابية عن نفسه {E.STAR_GLOW}",
    f"يرسل أغنية يحبها الآن {E.MUSIC}",
    "يخبر الجميع عن أمنيته اليوم 🌙",
    f"يكتب رسالة اعتذار طويلة لشخص يحبه {E.MAIL}",
    f"يقول كلمة سر سخيفة كلما تكلّم لمدة 10 دقايق {E.LINK}",
    "يصف نفسه بثلاث رموز تعبيرية فقط 🤔",
    f"يرسل صوت يقول فيها: «أنا أحلى واحد بالجروب» {E.MIC}",
    "يكتب قصيدة قصيرة عن الجروب 📜",
    f"يخبر الجميع عن أكبر حلم له {E.ROCKET}",
    "يعطي لقباً مضحكاً لكل شخص في الجروب 🏷️",
    "يكتب أكثر شيء يكرهه ثم يمدحه 😅",
    f"يصف يومه بكلمة واحدة فقط {E.NOTE}",
    "يتظاهر أنه مذيع نشرة أخبار لمدة دقيقة 🎙️",
    "يرسل رسالة بصيغة «شكسبير» قديمة 🎭",
    "يقول 3 أشياء لم يخبر بها أحداً من قبل (بسيطة) 🤐",
    "يغنّي مقطع من أغنية بصوته 🎶",
    "يرسم شيئاً ويرسل صورته 🖌️",
    "يعدّ من 1 إلى 20 بالإنجليزي بسرعة 🔢",
    "يخبر الجميع عن أكلة ما جرّبها ويتمنّى يجرّبها 🍕",
    "يكتب لغز ويتركهم يحلّونه 🧩",
    "يقول أحلى ذكرى عنده مع الجروب 💭",
    "يصف نفسه كأنه إعلان تجاري 📺",
    "يرسل صورة قديمة له (محتشمة طبعاً) 👶",
    f"يخبر الجميع باسم أول حب له (الحرف الأول فقط) {E.LOVE}‍{E.FIRE}",
    f"يكتب رسالة تحفيزية للمجموعة {E.MUSCLE}",
    "يقول 3 أشياء يفعلها كل يوم 🔁",
    "يخبر عن أغرب موقف صار له 🌀",
    "يصف الجروب بثلاث كلمات 🌈",
    f"يكتب اسم لاعب آخر ويمدحه بصدق {E.STAR_GLOW}",
    f"يقول جملة بلهجة بلد ثاني {E.GLOBE}",
    "يرسل تحية صباحية مزخرفة 🌅",
    f"يخبر الجميع عن مهارة يتمنّى يتعلّمها {E.TARGET}",
    "يكتب قائمة بـ 5 أفلام يحبها 🎬",
    "يتظاهر أنه قاضٍ ويصدر حكماً مضحكاً 👨‍⚖️",
    "يرسل رمز تعبيري يصف شخصيته 😎",
    "يقول دعاء جميل للجميع 🤲",
    f"يكتب نصيحة ذهبية في الحياة {E.DIAMOND}",
    "يعتذر لـ 3 أشخاص في الجروب بشكل مرح 🙇",
    f"يخبرهم عن أكبر إنجاز له هذا العام {E.TROPHY}",
    "يرسل صورة مكان يحبه 🏞️",
    f"يقول كلمة شكر لشخص أثّر فيه إيجاباً {E.PRAY}",
    f"يكتب ما الذي يفعله لو كان غني فجأة {E.MONEY}",
    "يخبر الجميع عن أكثر شيء يضحكه 😆",
    f"يصف نفسه قبل 5 سنوات وكيف تغيّر {E.CLOCK}",
    "يقول 3 أمنيات لو وجد مصباح علاء الدين 🪔",
    f"يكتب شعاره في الحياة {E.TARGET}",
    f"يخبر الجميع عن أكثر هواية يحبها {E.PALETTE}",
    "يرسل صورة طبق طعامه المفضّل 🍝",
    "يقول مزحة على نفسه 😜",
    "يكتب توقّعاته لمستقبل الجروب 🔮",
    "يصف الخاسر بثلاث صفات إيجابية فقط 🌹",
    "يخبر الجميع بسرّ بسيط لا يعرفه أحد عنه 🤫",
    "يقول جملة رومانسية لشخص يحبه (دون ذكر اسمه) 💕",
)


# ════════════════════════════════════════════════════════════
#  أدوات تنسيق
# ════════════════════════════════════════════════════════════

def _ahkam_format_name(name: str) -> str:
    safe = html.escape((name or "لاعب").strip())
    if len(safe) > 40:
        safe = safe[:40] + "…"
    return safe


def _ahkam_render_participants(participants: dict) -> str:
    """يعرض المشاركين داخل blockquote، ويُطوى تلقائياً عند تجاوز 5."""
    if not participants:
        return f"<i>لا يوجد مشاركون بعد… كن أول من ينضم {E.PARTY}</i>"
    names = "\n".join(f"• {_ahkam_format_name(n)}" for n in participants.values())
    tag = "blockquote expandable" if len(participants) > 5 else "blockquote"
    return f"<{tag}>{names}</blockquote>"


# ════════════════════════════════════════════════════════════
#  نصوص الرسائل
# ════════════════════════════════════════════════════════════

def ahkam_text_open(game: dict) -> str:
    """نص الرسالة أثناء فتح الانضمام."""
    creator = _ahkam_format_name(game.get("creator_name", "؟"))
    body = _ahkam_render_participants(game["participants"])
    return (
        f"{E.VOTE} <b>روليت الأحكام</b>\n\n"
        f"{E.CROWN} المنشئ: <b>{creator}</b>\n"
        f"{E.PEOPLE} عدد المشاركين: <b>{len(game['participants'])}</b>\n\n"
        f"{body}\n\n"
        f"{E.ZAP} اضغط <b>انضمام</b> للمشاركة، والمنشئ يضغط <b>{E.TARGET} دوّر العجلة</b> "
        "ليُختار فائز يُصدر حكمه على أحد الخاسرين"
    )


def _ahkam_mention(uid: int, name: str) -> str:
    safe = html.escape((name or "لاعب").strip())
    if len(safe) > 40:
        safe = safe[:40] + "…"
    return f'<a href="tg://user?id={uid}">{safe}</a>' if uid else safe


def ahkam_text_result(game: dict) -> str:
    """نص الرسالة بعد تدوير العجلة وإصدار الحكم."""
    creator = _ahkam_format_name(game.get("creator_name", "؟"))
    winner_id  = game.get("winner_id", 0)
    target_id  = game.get("target_id", 0)
    winner = _ahkam_mention(winner_id, game.get("winner_name", "؟"))
    target = _ahkam_mention(target_id, game.get("target_name", "؟"))
    verdict = game.get("verdict", "—")

    others = [
        n for uid, n in game["participants"].items()
        if uid != game.get("winner_id") and uid != game.get("target_id")
    ]
    parts = [
        "⚖️ <b>روليت الأحكام — انتهى</b>\n",
        f"{E.CROWN} المنشئ: <b>{creator}</b>",
        f"{E.PEOPLE} عدد المشاركين: <b>{len(game['participants'])}</b>\n",
        f"{E.TROPHY} <b>الفائز (القاضي):</b>",
        f"<blockquote>👨‍⚖️ {winner}</blockquote>",
        f"{E.TARGET} <b>المحكوم عليه:</b>",
        f"<blockquote>😅 {target}</blockquote>",
        "📜 <b>الحكم:</b>",
        f"<blockquote>{verdict}</blockquote>",
    ]
    if others:
        names = "\n".join(f"• {_ahkam_format_name(n)}" for n in others)
        tag = "blockquote expandable" if len(others) > 5 else "blockquote"
        parts.append(f"\n📋 <b>بقية المشاركين:</b>\n<{tag}>{names}</{tag.split()[0]}>")
    parts.append(
        f"\n{E.BULB} <b>تنويه:</b> الحكم الذي ظهر ليس شرطاً للتنفيذ — "
        "يستطيع الفائز اختيار حكم آخر من عنده إن شاء.\n"
        f"{E.SPARKLE} نفِّذ الحكم بروح رياضية {E.PARTY}"
    )
    return "\n".join(parts)


def ahkam_text_cancelled(game: dict) -> str:
    creator = _ahkam_format_name(game.get("creator_name", "؟"))
    return (
        f"{E.VOTE} <b>روليت الأحكام</b>\n\n"
        f"{E.CROWN} المنشئ: <b>{creator}</b>\n"
        f"{E.CROSS} <b>تم إلغاء الروليت من قبل المنشئ.</b>"
    )


# ════════════════════════════════════════════════════════════
#  لوحات الأزرار
# ════════════════════════════════════════════════════════════

def ahkam_keyboard(sid: str, finished: bool = False) -> InlineKeyboardMarkup:
    if finished:
        return InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="⚖️ روليت أحكام جديد", switch_inline_query="", style="primary")
        ]])
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ انضمام", callback_data=f"iahk_join_{sid}", style="primary"),
        InlineKeyboardButton(text="🎯 دوّر العجلة", callback_data=f"iahk_spin_{sid}", style="primary"),
    ]])


# ════════════════════════════════════════════════════════════
#  منطق اختيار الحكم
# ════════════════════════════════════════════════════════════

def pick_verdict(exclude: Iterable[str] = ()) -> str:
    """يختار حكماً عشوائياً مع محاولة تجنّب التكرار القريب."""
    pool = [v for v in AHKAM_LIST if v not in set(exclude)]
    if not pool:
        pool = list(AHKAM_LIST)
    return random.choice(pool)
