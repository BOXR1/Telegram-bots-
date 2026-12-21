import logging
import time
import uuid

from aiogram import F
from aiogram.types import (
    InlineQuery,
    InlineQueryResultArticle,
    InputTextMessageContent,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    ChosenInlineResult,
)

from SCR.games.tictactoe.game import inline_ttt_rooms, _build_inline_waiting_keyboard

logger = logging.getLogger(__name__)


def register_inline_ttt_handlers(dp, bot):

    @dp.inline_query(F.query.in_(["", "xo", "اكس", "إكس", "اكس او", "إكس أو", "xoxo", "tic", "ttt"]))
    async def inline_tictactoe_query(query: InlineQuery):
        room_id = str(uuid.uuid4())[:12]

        result = InlineQueryResultArticle(
            id=room_id,
            title="⭕ إكس أو — العب مع صديق",
            description="أرسل اللعبة في أي محادثة وادعُ صديقك للانضمام",
            input_message_content=InputTextMessageContent(
                message_text=(
                    "⭕ <b>لعبة إكس أو</b>\n\n"
                    "<blockquote>👥 في انتظار لاعب ثانٍ للانضمام...\n\n"
                    "اضغط على الزر أدناه للانضمام والبدء 🎮</blockquote>"
                ),
                parse_mode="HTML",
            ),
            reply_markup=_build_inline_waiting_keyboard(room_id),
            thumbnail_url="https://i.imgur.com/Qdq3Bkd.png",
            thumbnail_width=100,
            thumbnail_height=100,
        )

        await query.answer(
            results=[result],
            cache_time=0,
            is_personal=True,
        )

    @dp.chosen_inline_result()
    async def on_chosen_inline_result(chosen: ChosenInlineResult):
        room_id = chosen.result_id
        inline_message_id = chosen.inline_message_id

        if not inline_message_id:
            logger.warning(f"chosen_inline_result بدون inline_message_id للغرفة {room_id}")
            return

        inline_ttt_rooms[room_id] = {
            "player1": chosen.from_user.id,
            "player1_name": chosen.from_user.first_name,
            "player2": None,
            "player2_name": None,
            "board": ["⬜"] * 9,
            "current_turn": chosen.from_user.id,
            "inline_message_id": inline_message_id,
            "lobby_timer": None,
            "turn_timer": None,
            "created_at": time.time(),
        }

        from SCR.games.tictactoe.game import _start_inline_lobby_timer
        _start_inline_lobby_timer(room_id, inline_message_id)

        logger.info(
            f"غرفة inline إكس أو جديدة: {room_id} من {chosen.from_user.first_name} ({chosen.from_user.id})"
        )
