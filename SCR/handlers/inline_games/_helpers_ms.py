"""
مساعدات لعبة كاشف الألغام الـ Inline
"""

import html
import random
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from SCR.utils.emojis import E

_IMS_ROWS  = 5
_IMS_COLS  = 5
_IMS_MINES = 5

_IMS_HIDDEN   = "🟦"
_IMS_MINE     = f"{E.BOMB}"
_IMS_FLAG     = f"{E.FLAG2}"
_IMS_EXPLODED = "🔴"
_IMS_NUMS = {0: "⬜", 1: "1️⃣", 2: "2️⃣", 3: "3️⃣",
             4: "4️⃣", 5: "5️⃣", 6: "6️⃣", 7: "7️⃣", 8: "8️⃣"}


def _ims_place_mines(first_row: int, first_col: int):
    safe = {(first_row, first_col)}
    for dr in range(-1, 2):
        for dc in range(-1, 2):
            r, c = first_row + dr, first_col + dc
            if 0 <= r < _IMS_ROWS and 0 <= c < _IMS_COLS:
                safe.add((r, c))
    candidates = [(r, c) for r in range(_IMS_ROWS) for c in range(_IMS_COLS) if (r, c) not in safe]
    random.shuffle(candidates)
    mines = set(candidates[:_IMS_MINES])
    while len(mines) < _IMS_MINES:
        r, c = random.randint(0, _IMS_ROWS - 1), random.randint(0, _IMS_COLS - 1)
        if (r, c) not in safe:
            mines.add((r, c))
    return mines


def _ims_adj(mines, row, col):
    return sum(1 for dr in range(-1, 2) for dc in range(-1, 2)
               if (dr, dc) != (0, 0) and (row + dr, col + dc) in mines)


def _ims_flood(mines, revealed, row, col):
    stack = [(row, col)]
    while stack:
        r, c = stack.pop()
        if (r, c) in revealed or not (0 <= r < _IMS_ROWS and 0 <= c < _IMS_COLS) or (r, c) in mines:
            continue
        revealed.add((r, c))
        if _ims_adj(mines, r, c) == 0:
            for dr in range(-1, 2):
                for dc in range(-1, 2):
                    if (dr, dc) != (0, 0):
                        stack.append((r + dr, c + dc))


def _ims_is_won(mines, revealed):
    return len(revealed - mines) >= _IMS_ROWS * _IMS_COLS - _IMS_MINES


def _ims_build_keyboard(sid: str, g: dict, exploded=None) -> InlineKeyboardMarkup:
    mines     = g.get("mines", set())
    revealed  = g.get("revealed", set())
    flagged   = g.get("flagged", set())
    flag_mode = g.get("flag_mode", False)
    game_over = g.get("game_over", False)

    rows = []
    for r in range(_IMS_ROWS):
        row_btns = []
        for c in range(_IMS_COLS):
            cell = (r, c)
            if game_over and cell == exploded:
                txt = _IMS_EXPLODED
            elif game_over and cell in mines and cell not in flagged:
                txt = _IMS_MINE
            elif cell in revealed:
                txt = _IMS_MINE if cell in mines else _IMS_NUMS[_ims_adj(mines, r, c) if mines else 0]
            elif cell in flagged:
                txt = _IMS_FLAG
            else:
                txt = _IMS_HIDDEN
            cb = "ims_x" if game_over else f"ims_{sid}_{r}_{c}"
            row_btns.append(InlineKeyboardButton(text=txt, callback_data=cb,
            style="primary"))
        rows.append(row_btns)

    remaining = _IMS_MINES - len(flagged)
    if not game_over:
        flag_lbl = f"{'✅' if flag_mode else '🚩'} العلم {'(مفعّل)' if flag_mode else '(معطّل)'}"
        rows.append([
            InlineKeyboardButton(text=flag_lbl, callback_data=f"ims_{sid}_f",
            style="primary"),
            InlineKeyboardButton(text=f"💣 {remaining}", callback_data="ims_x",
            style="primary"),
        ])
    rows.append([InlineKeyboardButton(text="🎮 العب مرة أخرى", switch_inline_query="",
            style="primary")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _ims_text(g: dict) -> str:
    mines    = g.get("mines", set())
    flagged  = g.get("flagged", set())
    revealed = g.get("revealed", set())
    remaining = _IMS_MINES - len(flagged)
    total_safe = _IMS_ROWS * _IMS_COLS - _IMS_MINES
    return (
        f"{E.BOMB} <b>كاشف الألغام</b>\n\n"
        f"<blockquote>{E.PERSON} <b>{html.escape(g['player_name'])}</b>\n"
        f"{E.CHART} {_IMS_ROWS}×{_IMS_COLS} | {E.BOMB} ألغام: {_IMS_MINES}\n"
        f"{E.FLAG2} علامات: {len(flagged)} | {E.BOMB} متبقي: {remaining}\n"
        f"{E.CHECK} مكشوف: {len(revealed - mines)}/{total_safe}</blockquote>\n\n"
        f"{E.FLAG2 + ' وضع العلم مفعّل' if g.get('flag_mode') else E.BULB + ' اضغط خلية للكشف أو فعّل العلم'}"
    )
