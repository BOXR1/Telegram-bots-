"""
دوال مساعدة مشتركة لألعاب الـ Inline
"""

import html
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from SCR.utils.emojis import E
from SCR.handlers.inline_games._state import INLINE_GAMES
import SCR.config as _cfg


def _game_info(game_id: str) -> dict:
    for g in INLINE_GAMES:
        if g["id"] == game_id:
            return g
    return {}


def _waiting_keyboard(room_id: str, game_type: str = "") -> InlineKeyboardMarkup:
    if game_type == "tictactoe":
        prefix = "join_ittt_"
    else:
        prefix = "ig_join_"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ انضم للعبة", callback_data=f"{prefix}{room_id}", style="primary")]
    ])


def _started_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎮 العب مرة أخرى", switch_inline_query="", style="primary")],
        [InlineKeyboardButton(text="🏠 القائمة الرئيسية", url=f"https://t.me/{_cfg.BOT_USERNAME}?start=menu", style="primary")],
    ])


_WAITING_TEMPLATES = {
    # ملاحظة: في الوضع inline، المنشئ لا يُصبح لاعباً — ينتظر لاعبان مختلفان للانضمام
    "tictactoe": (
        f"⭕ <b>إكس أو</b>\n\n"
        f"<blockquote>{E.PEOPLE} اللعبة جاهزة — في انتظار لاعبَين للانضمام\n"
        f"أول من يكوّن 3 رموز متتالية يفوز! {E.FINISH_FLAG}\n\n"
        f"اضغط <b>انضم للعبة</b> وابدأ المنافسة {E.GAMEPAD}</blockquote>"
    ),
    "xo8": (
        f"❎ <b>إكس أو 8×8</b>\n\n"
        f"<blockquote>{E.PEOPLE} اللعبة جاهزة — في انتظار لاعبَين للانضمام\n"
        f"كوّن 5 رموز متتالية على لوحة 8×8 قبل خصمك! {E.TARGET}\n\n"
        f"اضغط <b>انضم للعبة</b> وابدأ المنافسة {E.GAMEPAD}</blockquote>"
    ),
    "connectfour": (
        f"🎯 <b>أربعة على التوالي</b>\n\n"
        f"<blockquote>{E.PEOPLE} اللعبة جاهزة — في انتظار لاعبَين للانضمام\n"
        f"أسقط القطع في لوحة 6×7 واصنع أربعة متتالية!\n\n"
        f"اضغط <b>انضم للعبة</b> وابدأ المنافسة {E.GAMEPAD}</blockquote>"
    ),
    "duel": (
        f"{E.SWORD} <b>المبارزة</b>\n\n"
        f"<blockquote>{E.PERSON} <b>{{name}}</b> سحب سيفه ويبحث عن خصم\n"
        f"هل عندك الجرأة تواجهه؟ اختر سلاحك وانضم {E.EXPLOSION}</blockquote>"
    ),
    "rps": (
        f"{E.SCISSORS} <b>حجر ورقة مقص</b>\n\n"
        f"<blockquote>{E.PERSON} <b>{{name}}</b> رمى قفازه ويتحداك\n"
        f"حجر؟ ورقة؟ مقص؟ — اختر بحكمة وانضم 🪨</blockquote>"
    ),
    "mahabis": (
        f"{E.FIST_PUNCH} <b>المحيبس</b>\n\n"
        f"<blockquote>{E.PERSON} <b>{{name}}</b> أخفى الخاتم في إحدى يديه\n"
        f"خمّن أي يد تمسكه — انضم وابدأ التحدي 💍</blockquote>"
    ),
    "checkers": (
        f"♟️ <b>الدامة</b>\n\n"
        f"<blockquote>{E.PERSON} <b>{{name}}</b> رتّب قطعه على الرقعة وينتظرك\n"
        f"كل خطوة تقرّبك من الفوز أو الخسارة — انضم ♟️</blockquote>"
    ),
}

def _waiting_text(game_info: dict, player1_name: str) -> str:
    player_link = html.escape(player1_name)
    gid = game_info.get("id", "")
    tpl = _WAITING_TEMPLATES.get(gid)
    if tpl:
        return tpl.format(name=player_link)
    return (
        f"{game_info['emoji']} <b>{game_info['title']}</b>\n\n"
        f"<blockquote>{E.PERSON} <b>{player_link}</b> يريد اللعب معك\n"
        f"{E.PEOPLE} في انتظار لاعب ثانٍ...\n\n"
        f"اضغط <b>انضم للعبة</b> وابدأ المنافسة {E.GAMEPAD}</blockquote>"
    )
