"""
مساعدات لعبة حجر ورقة مقص الـ Inline
"""

import html
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from SCR.utils.emojis import E

_RPS_CHOICES = {"r": f"{E.FIST} حجر", "p": f"{E.HAND} ورقة", "s": f"{E.PEACE} مقص"}
_RPS_WINS = {"r": "s", "p": "r", "s": "p"}


def _rps_link(uid: int, name: str) -> str:
    return f'<a href="tg://user?id={uid}">{html.escape(name or "لاعب")}</a>'


def _rps_keyboard(room_id: str) -> InlineKeyboardMarkup:
    rid = room_id
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✊", callback_data=f"ir_{rid}_r", style="primary"),
        InlineKeyboardButton(text="🖐", callback_data=f"ir_{rid}_p", style="primary"),
        InlineKeyboardButton(text="✌️", callback_data=f"ir_{rid}_s", style="primary"),
    ]])


def _rps_text(g: dict, p1: str, p2: str, state: dict) -> str:
    p1e = html.escape(p1 or "لاعب")
    p2e = html.escape(p2 or "لاعب")
    c1 = E.CHECK if state.get("p1_choice") else E.CLOCK
    c2 = E.CHECK if state.get("p2_choice") else E.CLOCK
    return (
        f"{E.SCISSORS} <b>حجر ورقة مقص</b>\n\n"
        f"<blockquote>{E.PERSON} {p1e}  {c1}\n"
        f"{E.PERSON} {p2e}  {c2}</blockquote>\n\n"
        f"اضغط اختيارك (لن يراه خصمك قبل أن يختار)"
    )


def _rps_result_text(g: dict, p1_id: int, p1: str, p2_id: int, p2: str, c1: str, c2: str) -> str:
    p1m = _rps_link(p1_id, p1)
    p2m = _rps_link(p2_id, p2)
    lbl1 = _RPS_CHOICES[c1]
    lbl2 = _RPS_CHOICES[c2]
    if _RPS_WINS[c1] == c2:
        res = f"{E.TROPHY} الفائز: {p1m}"
    elif _RPS_WINS[c2] == c1:
        res = f"{E.TROPHY} الفائز: {p2m}"
    else:
        res = f"{E.HANDSHAKE} <b>تعادل</b>"
    return (
        f"{E.SCISSORS} <b>حجر ورقة مقص</b>\n\n"
        f"<blockquote>{E.PERSON} {p1m}: {lbl1}\n"
        f"{E.PERSON} {p2m}: {lbl2}</blockquote>\n\n"
        f"{res}"
    )
