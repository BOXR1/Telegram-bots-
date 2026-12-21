"""
مساعدات لعبتي المبارزة والمحيبس الـ Inline
"""

import asyncio
import html
import random
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from SCR.utils.emojis import E

_DW = {
    "sw": (E.SWORD,   "سيف الفارس",  18, 24, 0.25, 0.00, 0.00),
    "dg": (E.DAGGER,  "خنجر الظل",   14, 19, 0.15, 0.25, 0.00),
    "ms": (E.WAND,    "عصا السحر",   16, 22, 0.15, 0.00, 0.30),
    "ax": (E.AXE,     "فأس المحارب", 20, 26, 0.10, 0.00, 0.00),
    "bw": (E.BOW,     "قوس الصياد",  15, 20, 0.30, 0.00, 0.00),
    "hm": ("🔨",      "مطرقة الرعد", 22, 28, 0.20, 0.00, 0.00),
    "sp": (E.MOAI,    "رمح القتال",  17, 23, 0.20, 0.15, 0.00),
}


def _duel_hp_bar(hp: int, max_hp: int = 100) -> str:
    pct = hp / max_hp
    heart = E.HEART_GREEN if pct > 0.75 else E.HEART_YEL if pct > 0.50 else E.HEART_ORG if pct > 0.25 else E.LOVE
    filled = int(pct * 10)
    bar = "█" * filled + "░" * (10 - filled)
    return f"{heart} {bar} {hp}/{max_hp}"


def _duel_weapon_kb(room_id: str) -> InlineKeyboardMarkup:
    parts = room_id
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="⚔️ سيف",    callback_data=f"idw_{parts}_sw", style="primary"),
            InlineKeyboardButton(text="🗡️ خنجر",   callback_data=f"idw_{parts}_dg", style="primary"),
            InlineKeyboardButton(text="🪄 عصا",    callback_data=f"idw_{parts}_ms", style="primary"),
        ],
        [
            InlineKeyboardButton(text="🪓 فأس",    callback_data=f"idw_{parts}_ax", style="primary"),
            InlineKeyboardButton(text="🏹 قوس",    callback_data=f"idw_{parts}_bw", style="primary"),
            InlineKeyboardButton(text="🔨 مطرقة",  callback_data=f"idw_{parts}_hm", style="primary"),
        ],
        [
            InlineKeyboardButton(text="🗿 رمح",    callback_data=f"idw_{parts}_sp", style="primary"),
        ],
    ])


def _duel_fight_kb(room_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="⚔️ ضرب",   callback_data=f"ida_{room_id}_at", style="primary"),
        InlineKeyboardButton(text="🛡️ صد",    callback_data=f"ida_{room_id}_df", style="primary"),
        InlineKeyboardButton(text="💉 تعافي", callback_data=f"ida_{room_id}_hl", style="primary"),
    ]])


def _duel_weapon_select_text(p1: str, p2: str, g: dict) -> str:
    c1 = f"{E.CHECK} جاهز" if g.get("p1_weapon") else f"{E.CLOCK} يختار..."
    c2 = f"{E.CHECK} جاهز" if g.get("p2_weapon") else f"{E.CLOCK} يختار..."
    return (
        f"{E.SWORD} <b>المبارزة</b>\n\n"
        f"<blockquote>{E.PERSON} <b>{html.escape(p1)}</b>  {c1}\n"
        f"{E.PERSON} <b>{html.escape(p2)}</b>  {c2}</blockquote>\n\n"
        f"اختر سلاحك <i>(اختيارك سري)</i>\n\n"
        f"{E.SWORD}سيف | {E.DAGGER}خنجر | {E.WAND}عصا السحر\n"
        f"{E.AXE}فأس | {E.BOW}قوس | 🔨مطرقة | {E.MOAI}رمح"
    )


def _duel_fight_text(p1: str, p2: str, g: dict, last_log: str = "") -> str:
    w1 = _DW.get(g["p1_weapon"], (E.SWORD, "?", 0, 0, 0, 0, 0))
    w2 = _DW.get(g["p2_weapon"], (E.SWORD, "?", 0, 0, 0, 0, 0))
    cur = g["current_turn"]
    cur_name = html.escape(p1 if cur == g["p1_id"] else p2)
    text = (
        f"{E.SWORD} <b>المبارزة</b>\n\n"
        f"<blockquote>{w1[0]} <b>{html.escape(p1)}</b>\n"
        f"{_duel_hp_bar(g['p1_hp'])}\n\n"
        f"{w2[0]} <b>{html.escape(p2)}</b>\n"
        f"{_duel_hp_bar(g['p2_hp'])}</blockquote>\n\n"
        f"{E.REFRESH} دور: <b>{cur_name}</b>"
    )
    if last_log:
        text += f"\n\n<i>{last_log}</i>"
    return text


def _duel_calc_attack(wkey: str) -> tuple:
    _, _, mn, mx, crit_p, dbl_p, heal_p = _DW[wkey]
    dmg = random.randint(mn, mx)
    critical = random.random() < crit_p
    if critical:
        dmg = int(dmg * 1.5)
    double = random.random() < dbl_p
    extra = random.randint(mn // 2, mx // 2) if double else 0
    self_heal = int(dmg * heal_p)
    return dmg, extra, critical, double, self_heal


def _mahabis_hide_keyboard(room_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🤲 اليسار", callback_data=f"imhb_{room_id}_hL", style="primary"),
        InlineKeyboardButton(text="اليمين 🤲", callback_data=f"imhb_{room_id}_hR", style="primary"),
    ]])


def _mahabis_guess_keyboard(room_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🤲 اليسار", callback_data=f"imhb_{room_id}_gL", style="primary"),
        InlineKeyboardButton(text="اليمين 🤲", callback_data=f"imhb_{room_id}_gR", style="primary"),
    ]])


def _mahabis_text_hide(p1: str, p2: str) -> str:
    return (
        f"{E.HANDSHAKE} <b>المحيبس</b>\n\n"
        f"<blockquote>{E.PALM_UP} <b>{html.escape(p1)}</b> يخفي الخاتم...\n"
        f"{E.SEARCH} <b>{html.escape(p2)}</b> ينتظر ليخمّن</blockquote>\n\n"
        f"يا {html.escape(p1)}، في أي يد ستخفي الخاتم؟\n"
        f"<i>(اختيارك سري، لن يراه خصمك)</i>"
    )


def _mahabis_text_guess(p1: str, p2: str) -> str:
    return (
        f"{E.HANDSHAKE} <b>المحيبس</b>\n\n"
        f"<blockquote>{E.CHECK} <b>{html.escape(p1)}</b> أخفى الخاتم\n"
        f"{E.SEARCH} <b>{html.escape(p2)}</b>، في أي يد الخاتم؟</blockquote>"
    )


def _mahabis_link(uid: int, name: str) -> str:
    return f'<a href="tg://user?id={uid}">{html.escape(name or "لاعب")}</a>'


def _mahabis_result_text(hider: str, guesser: str, hidden: str, guess: str,
                         hider_id: int = 0, guesser_id: int = 0) -> str:
    hand_name = {"L": f"اليسار {E.PRAY}", "R": f"اليمين {E.PRAY}"}
    correct = hidden == guess
    hider_m   = _mahabis_link(hider_id, hider)   if hider_id   else f"<b>{html.escape(hider)}</b>"
    guesser_m = _mahabis_link(guesser_id, guesser) if guesser_id else f"<b>{html.escape(guesser)}</b>"
    if correct:
        res = f"{E.CHECK} {guesser_m} خمّن صح — فاز المخمّن {E.PARTY}"
    else:
        res = (
            f"{E.CROSS} {guesser_m} خطأ — الخاتم كان في {hand_name[hidden]}\n"
            f"{E.TROPHY} فاز {hider_m}"
        )
    return (
        f"{E.HANDSHAKE} <b>المحيبس</b>\n\n"
        f"<blockquote>{E.PALM_UP} {hider_m} أخفى في: {hand_name[hidden]}\n"
        f"{E.SEARCH} {guesser_m} خمّن: {hand_name[guess]}</blockquote>\n\n"
        f"{res}"
    )


async def _expire_room(room_id: str, bot):
    from SCR.handlers.inline_games._state import inline_pending_rooms
    from SCR.handlers.inline_games._helpers_common import _game_info, _started_keyboard
    await asyncio.sleep(120)

    # ── إذا انضم لاعع أول وما زال ينتظر لاعباً ثانياً، أعطِه وقتاً إضافياً ──
    room_check = inline_pending_rooms.get(room_id)
    if room_check and room_check.get("player1_id") is not None:
        await asyncio.sleep(300)   # 5 دقائق إضافية بعد انضمام اللاعع الأول

    room = inline_pending_rooms.pop(room_id, None)
    if not room:
        return
    imid = room.get("inline_message_id")
    if not imid:
        return
    import logging
    _log = logging.getLogger(__name__)
    try:
        game = _game_info(room["game_type"])
        has_p1 = room.get("player1_id") is not None
        body = (
            f"{E.TIMER} انتهى وقت انتظار اللاعب الثاني\n\nابدأ لعبة جديدة"
            if has_p1 else
            f"{E.TIMER} انتهى وقت الانتظار\n\nلم ينضم أحد. ابدأ لعبة جديدة"
        )
        await bot.edit_message_text(
            inline_message_id=imid,
            text=f"{game['emoji']} <b>{game['title']}</b>\n\n{body}",
            reply_markup=_started_keyboard(),
            parse_mode="HTML",
        )
    except Exception as e:
        _log.debug(f"inline expire room {room_id}: {e}")
