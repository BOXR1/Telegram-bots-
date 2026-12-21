"""معالج لعبة الدامة للوضع الإنلاين."""

import html
import logging

from aiogram import F
from aiogram.types import CallbackQuery

from SCR.utils.emojis import E
from SCR.handlers.inline_games._state import inline_checkers_games
from SCR.handlers.inline_games._helpers_common import _started_keyboard
from SCR.handlers.inline_games._helpers_checkers import (
    _ichk_board_keyboard, _ichk_status_text,
)

logger = logging.getLogger(__name__)


def register(dp, bot):
    async def _ichk_refresh(short_id: str, last_move: str = ""):
        g = inline_checkers_games.get(short_id)
        if not g:
            return
        board = g["board"]
        selected = g.get("selected")
        if selected:
            valid_dests = board.get_valid_moves(selected[0], selected[1])
            kb = _ichk_board_keyboard(short_id, board, selected=selected, valid_dests=valid_dests)
        else:
            selectable = {(r, c) for r, c, _ in board.get_all_valid_moves_for_player(board.current_player)}
            kb = _ichk_board_keyboard(short_id, board, selectable=selectable)
        try:
            await bot.edit_message_text(
                inline_message_id=g["imid"],
                text=_ichk_status_text(g["p1_name"], g["p2_name"], board, last_move),
                reply_markup=kb,
                parse_mode="HTML",
            )
        except Exception as e:
            logger.debug(f"ichk refresh error: {e}")

    @dp.callback_query(F.data.startswith("ichk_"))
    async def inline_checkers_action(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        parts = callback.data.split("_")
        if len(parts) < 3:
            await callback.answer()
            return

        short_id = parts[1]
        action   = parts[2]

        g = inline_checkers_games.get(short_id)
        if not g:
            await callback.answer("⚠️ اللعبة انتهت أو غير موجودة", show_alert=True)
            return

        uid    = callback.from_user.id
        board  = g["board"]
        p1_id, p2_id     = g["p1_id"], g["p2_id"]
        p1_name, p2_name = g["p1_name"], g["p2_name"]

        if uid not in (p1_id, p2_id):
            await callback.answer("🚫 أنت لست لاعباً في هذه المباراة", show_alert=True)
            return

        cur_player = "white" if board.current_player == "white" else "black"
        cur_id     = p1_id if cur_player == "white" else p2_id
        if uid != cur_id:
            await callback.answer(f"⏳ ليس دورك الآن", show_alert=True)
            return

        if action == "no":
            await callback.answer()
            return

        if action == "deselect":
            g["selected"] = None
            await callback.answer()
            await _ichk_refresh(short_id)
            return

        if action == "resign":
            winner_id   = p2_id if uid == p1_id else p1_id
            winner_name = p2_name if uid == p1_id else p1_name
            winner_m = f'<a href="tg://user?id={winner_id}">{html.escape(winner_name or "لاعب")}</a>'
            inline_checkers_games.pop(short_id, None)
            try:
                await bot.edit_message_text(
                    inline_message_id=g["imid"],
                    text=(
                        f"{E.RED_DOT} <b>الدامة</b>\n\n"
                        f"{E.FLAG} <b>{html.escape(callback.from_user.first_name)}</b> استسلم\n\n"
                        f"{E.TROPHY} الفائز: {winner_m} {E.PARTY}"
                    ),
                    reply_markup=_started_keyboard(),
                    parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"ichk resign error: {e}")
            await callback.answer("🏳️ استسلمت")
            return

        if action == "sel" and len(parts) == 5:
            row, col = int(parts[3]), int(parts[4])
            if not board.is_player_piece(row, col, cur_player):
                await callback.answer("🚫 لا يمكنك تحريك قطع خصمك", show_alert=True)
                return
            moves = board.get_valid_moves(row, col)
            if not moves:
                await callback.answer("⚠️ هذه القطعة لا تملك حركات متاحة", show_alert=False)
                return
            if board.has_mandatory_capture(cur_player):
                captures = [m for m in moves if m[2]]
                if not captures:
                    await callback.answer("⚠️ الأكل إجباري اختر قطعة يمكنها الأكل", show_alert=True)
                    return
            g["selected"] = (row, col)
            await callback.answer()
            await _ichk_refresh(short_id)
            return

        if action == "mv" and len(parts) == 5:
            sel = g.get("selected")
            if not sel:
                await callback.answer("⚠️ اختر قطعة أولاً", show_alert=False)
                return
            to_row, to_col = int(parts[3]), int(parts[4])
            success, can_continue, promoted = board.make_move(sel[0], sel[1], to_row, to_col)
            if not success:
                await callback.answer("⚠️ حركة غير صحيحة", show_alert=True)
                return

            last_move_txt = f"▶️ {html.escape(callback.from_user.first_name)}: {chr(97+sel[1])}{8-sel[0]} ← {chr(97+to_col)}{8-to_row}"
            if promoted:
                last_move_txt += f" {E.CROWN} ترقية إلى ملك"

            winner = board.check_winner()
            if winner or board.is_draw():
                inline_checkers_games.pop(short_id, None)
                if board.is_draw() and not winner:
                    result_text = (
                        f"{E.RED_DOT} <b>الدامة</b>\n\n{E.HANDSHAKE} <b>تعادل</b>\n\n"
                        f"{E.BLUE_CIRCLE} {html.escape(p1_name)} vs {E.RED_DOT} {html.escape(p2_name)}\n\n"
                        f"لعبة رائعة من الطرفين"
                    )
                else:
                    winner_name = p1_name if winner == "white" else p2_name
                    loser_name  = p2_name if winner == "white" else p1_name
                    winner_id2  = p1_id if winner == "white" else p2_id
                    loser_id2   = p2_id if winner == "white" else p1_id
                    winner_m2 = f'<a href="tg://user?id={winner_id2}">{html.escape(winner_name or "لاعب")}</a>'
                    loser_m2  = f'<a href="tg://user?id={loser_id2}">{html.escape(loser_name or "لاعب")}</a>'
                    result_text = (
                        f"{E.RED_DOT} <b>الدامة انتهت</b>\n\n"
                        f"{E.TROPHY} الفائز: {winner_m2} {E.PARTY}\n"
                        f"{E.SAD2} الخاسر: {loser_m2}\n\n"
                        f"{last_move_txt}"
                    )
                try:
                    await bot.edit_message_text(
                        inline_message_id=g["imid"], text=result_text,
                        reply_markup=_started_keyboard(), parse_mode="HTML",
                    )
                except Exception as e:
                    logger.debug(f"ichk win error: {e}")
                await callback.answer(f"🏆 انتهت اللعبة")
                return

            if can_continue:
                board.must_capture_from = can_continue
                g["selected"] = can_continue
                await callback.answer("🔄 أكل متعدد اختر الوجهة التالية")
            else:
                board.must_capture_from = None
                g["selected"] = None
                board.switch_player()
                await callback.answer(f"✅ تم التحريك")
            await _ichk_refresh(short_id, last_move_txt)
            return

        await callback.answer()
