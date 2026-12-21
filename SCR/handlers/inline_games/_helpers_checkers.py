"""
مساعدات لعبة الدامة الـ Inline
"""

import html
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from SCR.utils.emojis import E

EMPTY_SQ    = "⬛"
WHITE_PIECE = "⚪"
WHITE_KING  = f"{E.CROWN}"
BLACK_PIECE = "🔴"
BLACK_KING  = "♛"

_DISPLAY = {
    "⚪": "🔵",
    f"{E.CROWN}": f"{E.DIAMOND}",
    "🔴": "🔴",
    "♛":  "🔶",
    "⬛": "⬛",
}

SEL_PIECE  = "🟢"
POSS_MOVE  = "🟡"
EMPTY_DARK = "⬛"
EMPTY_LITE = "⬜"


def _ichk_board_keyboard(short_id: str, board, selected=None, valid_dests=None, selectable=None) -> InlineKeyboardMarkup:
    valid_dest_coords = {(m[0], m[1]) for m in valid_dests} if valid_dests else set()
    keyboard = []
    for row in range(8):
        row_buttons = []
        for col in range(8):
            raw_piece = board.board[row][col]
            if selected and (row, col) == selected:
                display = SEL_PIECE
                cb = f"ichk_{short_id}_deselect"
            elif (row, col) in valid_dest_coords:
                display = POSS_MOVE
                cb = f"ichk_{short_id}_mv_{row}_{col}"
            elif (row + col) % 2 == 0:
                display = EMPTY_LITE
                cb = f"ichk_{short_id}_no"
            else:
                display = _DISPLAY.get(raw_piece, raw_piece) if raw_piece != EMPTY_SQ else EMPTY_DARK
                if selectable and (row, col) in selectable:
                    cb = f"ichk_{short_id}_sel_{row}_{col}"
                else:
                    cb = f"ichk_{short_id}_no"
            row_buttons.append(InlineKeyboardButton(text=display, callback_data=cb,
            style="primary"))
        keyboard.append(row_buttons)
    keyboard.append([
        InlineKeyboardButton(text="🏳️ استسلام", callback_data=f"ichk_{short_id}_resign",
            style="primary"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def _count_pieces(board, player: str):
    regular = kings = 0
    wp = WHITE_PIECE if player == "white" else BLACK_PIECE
    wk = WHITE_KING  if player == "white" else BLACK_KING
    for row in range(8):
        for col in range(8):
            p = board.board[row][col]
            if p == wp:
                regular += 1
            elif p == wk:
                kings += 1
    return regular, kings


def _ichk_status_text(p1_name: str, p2_name: str, board, last_move: str = "") -> str:
    w_r, w_k = _count_pieces(board, "white")
    b_r, b_k = _count_pieces(board, "black")
    cur = p1_name if board.current_player == "white" else p2_name
    cur_emoji = E.BLUE_CIRCLE if board.current_player == "white" else E.RED_DOT
    mandatory = board.has_mandatory_capture(board.current_player)
    text = (
        f"{E.TARGET} <b>الدامة</b>\n\n"
        f"<blockquote>{E.BLUE_CIRCLE} <b>{html.escape(p1_name)}</b>: {w_r} قطعة {E.DIAMOND * w_k if w_k else ''}\n"
        f"{E.RED_DOT} <b>{html.escape(p2_name)}</b>: {b_r} قطعة {'🔶' * b_k if b_k else ''}</blockquote>\n\n"
        f"{cur_emoji} دور: <b>{html.escape(cur)}</b>"
    )
    if mandatory:
        text += "\n⚠️ <b>الأكل إجباري</b>"
    if board.must_capture_from:
        text += f"\n{E.REFRESH} <b>أكل متعدد — اختر الوجهة</b>"
    if last_move:
        text += f"\n\n<i>{last_move}</i>"
    return text
