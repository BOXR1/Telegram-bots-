import time
from aiogram import F
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

from SCR.keyboards.menus import create_online_games_menu
from SCR.games.matchmaking_manager import Match, MatchStatus, MatchPlayer
from SCR.games.rps.game import start_online_rps_match
from SCR.games.tictactoe.game import start_online_tictactoe_match
from SCR.games.duel.game import start_online_duel_match
from SCR.games.mahabis.game import start_online_mahabis_match
from SCR.utils.emojis import E
from SCR.utils.helpers import get_game_name_arabic

pending_rematch_requests = {}
pending_other_game_requests = {}

REMATCH_TTL = 600  # 10 دقائق


def cleanup_expired_rematch_requests():
    now = time.time()
    for store in (pending_rematch_requests, pending_other_game_requests):
        expired = [k for k, v in list(store.items()) if now - v.get("created_at", now) > REMATCH_TTL]
        for key in expired:
            store.pop(key, None)


def register_rematch_handlers(dp, bot):

    @dp.callback_query(F.data.startswith("rematch_invite_"))
    async def rematch_invite_handler(callback: CallbackQuery):
        if callback.from_user is None or callback.data is None:
            await callback.answer()
            return
        parts = callback.data.split("_")
        if len(parts) < 4:
            await callback.answer("خطأ في البيانات", show_alert=True)
            return

        opponent_id = int(parts[2])
        game_type = "_".join(parts[3:])
        requester_id = callback.from_user.id
        requester_name = callback.from_user.first_name

        if game_type in ["rps", "tictactoe", "mahabis", "duel"]:
            cleanup_expired_rematch_requests()

            accept_callback = f"accept_rematch_{requester_id}_{game_type}"
            pending_rematch_requests[accept_callback] = {
                "requester_id": requester_id,
                "requester_name": requester_name,
                "opponent_id": opponent_id,
                "game_type": game_type,
                "created_at": time.time(),
            }

            try:
                await bot.send_message(
                    opponent_id,
                    f"{E.GAMEPAD} {requester_name} يطلب منك إعادة لعبة {get_game_name_arabic(game_type)}\n\nهل تقبل؟",
                    reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                        [InlineKeyboardButton(text="✅ قبول", callback_data=accept_callback, style="primary")],
                        [InlineKeyboardButton(text="❌ رفض", callback_data="main_menu", style="danger")]
                    ])
                )
                await callback.answer(f"✅ تم إرسال طلب إعادة لعبة {get_game_name_arabic(game_type)} للخصم")
            except Exception:
                pending_rematch_requests.pop(accept_callback, None)
                await callback.answer("⚠️ تعذّر إرسال الطلب — تأكد أن الخصم فعّل البوت في خاصه", show_alert=True)
        else:
            await callback.answer("لعبة غير معروفة", show_alert=True)

    @dp.callback_query(F.data.startswith("accept_rematch_"))
    async def accept_rematch_handler(callback: CallbackQuery):
        if callback.from_user is None or callback.data is None:
            await callback.answer()
            return
        if callback.data not in pending_rematch_requests:
            cleanup_expired_rematch_requests()
            await callback.answer("انتهت صلاحية الطلب", show_alert=True)
            return

        request_info = pending_rematch_requests[callback.data]
        requester_id = request_info["requester_id"]
        opponent_id = callback.from_user.id
        game_type = request_info["game_type"]

        player1 = MatchPlayer(
            user_id=requester_id,
            first_name=request_info["requester_name"],
            username="",
            joined_at=time.time()
        )
        player2 = MatchPlayer(
            user_id=opponent_id,
            first_name=callback.from_user.first_name,
            username="",
            joined_at=time.time()
        )

        match_id = f"rematch_{requester_id}_{opponent_id}_{int(time.time())}"
        match = Match(
            match_id=match_id,
            player1=player1,
            player2=player2,
            game_type=game_type,
            status=MatchStatus.STARTED,
            created_at=time.time()
        )

        await callback.answer("✅ تم قبول الطلب جاري بدء اللعبة...")

        game_starters = {
            "rps": start_online_rps_match,
            "tictactoe": start_online_tictactoe_match,
            "duel": start_online_duel_match,
            "mahabis": start_online_mahabis_match,
        }

        if game_type in game_starters:
            await game_starters[game_type](match)

        pending_rematch_requests.pop(callback.data, None)

    @dp.callback_query(F.data.startswith("other_game_invite_"))
    async def other_game_invite_handler(callback: CallbackQuery):
        if callback.from_user is None or callback.data is None:
            await callback.answer()
            return
        opponent_id = int(callback.data.split("_")[3])
        requester_id = callback.from_user.id
        requester_name = callback.from_user.first_name

        game_invite_key = f"game_invite_{requester_id}_{opponent_id}_{int(time.time())}"
        cleanup_expired_rematch_requests()
        pending_other_game_requests[game_invite_key] = {
            "requester_id": requester_id,
            "requester_name": requester_name,
            "opponent_id": opponent_id,
            "created_at": time.time(),
        }

        try:
            await bot.send_message(
                opponent_id,
                f"{E.GAMEPAD} {requester_name} يطلب منك لعب لعبة أخرى\n\nاختر لعبة:",
                reply_markup=create_online_games_menu()
            )
            await callback.answer("✅ تم إرسال طلب لعبة أخرى")
        except Exception:
            pending_other_game_requests.pop(game_invite_key, None)
            await callback.answer("⚠️ تعذّر إرسال الطلب — تأكد أن الخصم فعّل البوت في خاصه", show_alert=True)
