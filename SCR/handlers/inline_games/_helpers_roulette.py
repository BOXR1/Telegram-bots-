"""
دوال مساعدة للعبة روليت السحب inline
"""

import html
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from SCR.utils.emojis import E


def _iroul_format_name(name: str) -> str:
    """يقتبس اسم المشارك (يعرضه بـ blockquote ويقصره إن كان طويلاً)."""
    safe = html.escape((name or "لاعب").strip())
    if len(safe) > 40:
        safe = safe[:40] + "…"
    return safe


def _iroul_keyboard(sid: str, drawn: bool = False) -> InlineKeyboardMarkup:
    """لوحة الأزرار: انضمام + سحب الفائز (وزر إلغاء للمنشئ)."""
    if drawn:
        return InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🎡 العب روليت جديد", switch_inline_query="", style="primary"),
        ]])
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ انضمام للروليت",  callback_data=f"iroul_join_{sid}", style="primary"),
            InlineKeyboardButton(text="🚪 انسحاب",          callback_data=f"iroul_leave_{sid}", style="primary"),
        ],
        [
            InlineKeyboardButton(text="🎯 سحب الفائز",      callback_data=f"iroul_draw_{sid}", style="primary"),
            InlineKeyboardButton(text="❌ إلغاء الروليت",   callback_data=f"iroul_cancel_{sid}", style="primary"),
        ],
    ])


def _iroul_text_open(game: dict) -> str:
    """نص الرسالة أثناء فتح الانضمام."""
    creator = _iroul_format_name(game.get("creator_name", "؟"))
    parts = [
        f"{E.PARTY} <b>روليت السحب</b>\n",
        f"{E.CROWN} المنشئ: <b>{creator}</b>",
        f"{E.PEOPLE} عدد المشاركين: <b>{len(game['participants'])}</b>\n",
    ]
    if game["participants"]:
        names = "\n".join(
            f"• {_iroul_format_name(n)}" for n in game["participants"].values()
        )
        tag = "blockquote expandable" if len(game["participants"]) > 5 else "blockquote"
        parts.append(f"<{tag}>{names}</blockquote>\n")
    else:
        parts.append(f"<i>لا يوجد مشاركون بعد… كن أول من ينضم {E.PARTY}</i>\n")
    parts.append(f"{E.ZAP} اضغط <b>انضمام</b> للمشاركة، والمنشئ يضغط <b>سحب الفائز</b> لاختيار الرابح.")
    return "\n".join(parts)


def _iroul_mention(uid: int, name: str) -> str:
    import html as _html
    safe = _html.escape((name or "لاعب").strip())
    return f'<a href="tg://user?id={uid}">{safe}</a>'


def _iroul_text_winner(game: dict, winner_name: str, winner_uid: int = 0) -> str:
    """نص الرسالة بعد سحب الفائز."""
    creator = _iroul_format_name(game.get("creator_name", "؟"))
    winner = _iroul_mention(winner_uid, winner_name) if winner_uid else _iroul_format_name(winner_name)
    others = [(uid, n) for uid, n in game["participants"].items() if uid != winner_uid]
    parts = [
        f"{E.PARTY} <b>روليت السحب — انتهى</b>\n",
        f"{E.CROWN} المنشئ: <b>{creator}</b>",
        f"{E.PEOPLE} عدد المشاركين: <b>{len(game['participants'])}</b>\n",
        f"{E.TROPHY} <b>الفائز:</b>",
        f"<blockquote>{E.PARTY} {winner}</blockquote>\n",
    ]
    if others:
        names = "\n".join(f"• {_iroul_format_name(n)}" for _, n in others)
        parts.append(f"📋 <b>بقية المشاركين:</b>\n<blockquote expandable>{names}</blockquote>\n")
    parts.append(f"{E.SPARKLE} للفائز، وحظاً أوفر للبقية في المرة القادمة")
    return "\n".join(parts)


def _iroul_text_cancelled(game: dict) -> str:
    creator = _iroul_format_name(game.get("creator_name", "؟"))
    return (
        "🎡 <b>روليت السحب</b>\n\n"
        f"{E.CROWN} المنشئ: <b>{creator}</b>\n"
        f"{E.CROSS} <b>تم إلغاء الروليت من قبل المنشئ.</b>"
    )
