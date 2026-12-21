import asyncio
import logging
import time
from aiogram import F
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
    Message,
)

from SCR.config import FORCE_CHANNEL
from SCR.keyboards.menus import (
    create_subscription_keyboard,
    create_online_games_menu,
    create_game_mode_menu,
    create_waiting_keyboard,
    create_play_with_bot_menu
)
from SCR.utils.helpers import is_group_chat, create_user_mention, get_game_name_arabic, AI_SUPPORTED_GAMES
from SCR.utils.subscription import check_subscription
from SCR.games.matchmaking_manager import matchmaking_manager, Match, MatchStatus, MatchPlayer
from SCR.utils.emojis import E

async def _show_game_banner(callback: CallbackQuery, game_type: str, caption: str, keyboard):
    if callback.message is None:
        return
    try:
        if isinstance(callback.message, Message):
            await callback.message.edit_text(caption, reply_markup=keyboard, parse_mode="HTML")
    except Exception:
        try:
            await callback.message.delete()
        except Exception:
            pass
        await callback.message.answer(caption, reply_markup=keyboard, parse_mode="HTML")


async def _show_text_menu(callback: CallbackQuery, text: str, keyboard):
    if callback.message is None:
        return
    try:
        if isinstance(callback.message, Message):
            await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
    except Exception:
        try:
            await callback.message.delete()
        except Exception:
            pass
        await callback.message.answer(text, reply_markup=keyboard, parse_mode="HTML")


def register_online_games_handlers(dp, bot):

    @dp.callback_query(F.data == "play_with_bot_menu")
    async def show_play_with_bot_menu(callback: CallbackQuery):
        if callback.message is None or callback.from_user is None:
            await callback.answer()
            return
        if is_group_chat(callback.message.chat.id, callback.from_user.id):
            await callback.answer("❌ اللعب مع البوت متاح فقط في الرسائل الخاصة", show_alert=True)
            return

        is_subscribed = await check_subscription(callback.from_user.id)
        if not is_subscribed:
            if isinstance(callback.message, Message):
                try:
                    await callback.message.edit_text(
                        f"{E.LOCK} يجب عليك الاشتراك في قناتنا أولاً:\n"
                        f"{E.MEGAPHONE} {FORCE_CHANNEL}",
                        reply_markup=create_subscription_keyboard()
                    )
                except Exception:
                    pass
            await callback.answer()
            return

        await _show_text_menu(
            callback,
            f"{E.ROBOT} <b>العب مع البوت</b>\n\n"
            "اختر لعبة جماعية وتحدّى البوت في الرسائل الخاصة\n\n"
            f"{E.BULB} الألعاب المتاحة ضد البوت:\n"
            "⚔️ المبارزة\n"
            "⭕ إكس أو\n"
            "✂️ حجر ورقة مقص\n"
            "👊 المحيبس",
            create_play_with_bot_menu()
        )
        await callback.answer()

    @dp.callback_query(F.data == "online_games_menu")
    async def show_online_games_menu(callback: CallbackQuery):
        if callback.message is None or callback.from_user is None:
            await callback.answer()
            return
        if is_group_chat(callback.message.chat.id, callback.from_user.id):
            await callback.answer("❌ الألعاب الأونلاين متاحة فقط في الرسائل الخاصة", show_alert=True)
            return

        is_subscribed = await check_subscription(callback.from_user.id)
        if not is_subscribed:
            if isinstance(callback.message, Message):
                try:
                    await callback.message.edit_text(
                        f"{E.LOCK} يجب عليك الاشتراك في قناتنا أولاً:\n"
                        f"{E.MEGAPHONE} {FORCE_CHANNEL}",
                        reply_markup=create_subscription_keyboard()
                    )
                except Exception:
                    pass
            await callback.answer()
            return

        await _show_text_menu(
            callback,
            f"{E.GAMEPAD} <b>ألعاب أونلاين</b>\n\n"
            "اختر لعبة جماعية للبحث عن لاعب آخر\n"
            "سيربطك البوت بأول لاعب يبحث عن نفس اللعبة.\n\n"
            f"{E.BULB} اللعب سيكون في الرسائل الخاصة بينك وبين اللاعب الآخر.",
            create_online_games_menu()
        )
        await callback.answer()

    @dp.callback_query(F.data == "back_to_games")
    async def back_to_games(callback: CallbackQuery):
        if callback.message is None or callback.from_user is None:
            await callback.answer()
            return
        if is_group_chat(callback.message.chat.id, callback.from_user.id):
            games_list = (
                f"{E.GAMEPAD} <b>الألعاب الجماعية</b>\n\n"
                "اختر لعبة جماعية للبدء\n\n"
                f"{E.PIN} الألعاب المتاحة:\n"
                "⚔️ المبارزة\n"
                "⭕ إكس أو\n"
                "✂️ حجر ورقة مقص\n"
                "👊 المحيبس\n"
                "🕵️ برا السالفة"
            )
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⚔️ المبارزة", callback_data="game_duel", style="primary")],
                [
                    InlineKeyboardButton(text="⭕ إكس أو", callback_data="game_tictactoe", style="primary"),
                    InlineKeyboardButton(text="✂️ حجر ورقة مقص", callback_data="game_rps", style="primary"),
                    InlineKeyboardButton(text="👊 المحيبس", callback_data="game_mahabis", style="primary")
                ],
                [InlineKeyboardButton(text="🕵️ برا السالفة؟", callback_data="game_spy", style="primary")],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
            ])
            if isinstance(callback.message, Message):
                try:
                    await callback.message.edit_text(games_list, reply_markup=keyboard, parse_mode="HTML")
                except Exception:
                    pass
            await callback.answer()
            return

        await show_online_games_menu(callback)

    @dp.callback_query(F.data.startswith("select_mode_"))
    async def show_game_mode_selection(callback: CallbackQuery):
        if callback.message is None or callback.from_user is None or callback.data is None:
            await callback.answer()
            return
        if is_group_chat(callback.message.chat.id, callback.from_user.id):
            await callback.answer("❌ الألعاب الأونلاين متاحة فقط في الرسائل الخاصة", show_alert=True)
            return

        is_subscribed = await check_subscription(callback.from_user.id)
        if not is_subscribed:
            if isinstance(callback.message, Message):
                try:
                    await callback.message.edit_text(
                        f"{E.LOCK} يجب عليك الاشتراك في قناتنا أولاً:\n"
                        f"{E.MEGAPHONE} {FORCE_CHANNEL}",
                        reply_markup=create_subscription_keyboard()
                    )
                except Exception:
                    pass
            await callback.answer()
            return

        game_type = callback.data.replace("select_mode_", "")
        game_name = get_game_name_arabic(game_type)

        if game_type in AI_SUPPORTED_GAMES:
            message_text = (
                f"{E.GAMEPAD} <b>{game_name}</b>\n\n"
                f"اختر وضع اللعب:\n\n"
                f"🤖 ضد البوت:\n"
                f"   • ابدأ اللعب فوراً\n"
                f"   • مناسب للتدريب\n\n"
                f"👥 مع لاعب آخر:\n"
                f"   • ابحث عن لاعب حقيقي\n"
                f"   • تحدي وإثارة أكبر"
            )
        else:
            message_text = (
                f"{E.GAMEPAD} <b>{game_name}</b>\n\n"
                f"👥 لعبة جماعية:\n"
                f"   • تحتاج عدة لاعبين حقيقيين\n"
                f"   • ابحث عن لاعبين للانضمام\n"
                f"   • تحدي وإثارة مضاعفة"
            )

        await _show_game_banner(callback, game_type, message_text, create_game_mode_menu(game_type))
        await callback.answer()

    @dp.callback_query(F.data.startswith("play_vs_bot_"))
    async def start_bot_game(callback: CallbackQuery):
        from SCR.games.duel.game import start_online_duel_match
        from SCR.games.tictactoe.game import start_online_tictactoe_match
        from SCR.games.rps.game import start_online_rps_match
        from SCR.games.mahabis.game import start_online_mahabis_match

        if callback.message is None or callback.from_user is None or callback.data is None:
            await callback.answer()
            return
        if is_group_chat(callback.message.chat.id, callback.from_user.id):
            await callback.answer("❌ الألعاب الأونلاين متاحة فقط في الرسائل الخاصة", show_alert=True)
            return

        is_subscribed = await check_subscription(callback.from_user.id)
        if not is_subscribed:
            if isinstance(callback.message, Message):
                try:
                    await callback.message.edit_text(
                        f"{E.LOCK} يجب عليك الاشتراك في قناتنا أولاً:\n"
                        f"{E.MEGAPHONE} {FORCE_CHANNEL}",
                        reply_markup=create_subscription_keyboard()
                    )
                except Exception:
                    pass
            await callback.answer()
            return

        game_type = callback.data.replace("play_vs_bot_", "")

        if game_type not in AI_SUPPORTED_GAMES:
            await callback.answer("⚠️ هذه اللعبة لا تدعم اللعب ضد البوت", show_alert=True)
            game_name = get_game_name_arabic(game_type)
            if isinstance(callback.message, Message):
                try:
                    await callback.message.edit_text(
                        f"{E.GAMEPAD} <b>{game_name}</b>\n\n"
                        f"👥 لعبة جماعية:\n"
                        f"   • تحتاج عدة لاعبين حقيقيين\n"
                        f"   • ابحث عن لاعبين للانضمام\n"
                        f"   • تحدي وإثارة مضاعفة",
                        reply_markup=create_game_mode_menu(game_type),
                        parse_mode="HTML"
                    )
                except Exception:
                    pass
            return

        user_id = callback.from_user.id
        username = callback.from_user.username or ""
        first_name = callback.from_user.first_name

        player = MatchPlayer(
            user_id=user_id,
            username=username,
            first_name=first_name,
            joined_at=time.time()
        )
        ai_player = MatchPlayer(
            user_id=0,
            username="AI_Bot",
            first_name="الكمبيوتر 🤖",
            joined_at=time.time()
        )

        match_id = f"match_{game_type}_ai_{int(time.time())}_{user_id}"
        match = Match(
            match_id=match_id,
            game_type=game_type,
            player1=player,
            player2=ai_player,
            status=MatchStatus.FOUND,
            created_at=time.time()
        )

        matchmaking_manager.active_matches[match_id] = match
        await callback.answer("🤖 جاري بدء اللعبة ضد البوت...")

        try:
            if game_type == "duel":
                await start_online_duel_match(match, is_ai_match=True)
            elif game_type == "tictactoe":
                await start_online_tictactoe_match(match, is_ai_match=True)
            elif game_type == "rps":
                await start_online_rps_match(match, is_ai_match=True)
            elif game_type == "mahabis":
                await start_online_mahabis_match(match, is_ai_match=True)
            else:
                await callback.answer("❌ خطأ غير متوقع", show_alert=True)
                if isinstance(callback.message, Message):
                    await callback.message.edit_text(
                        "❌ حدث خطأ غير متوقع. الرجاء المحاولة مرة أخرى.",
                        reply_markup=create_online_games_menu(),
                        parse_mode="HTML"
                    )
        except Exception as e:
            logging.error(f"خطأ في بدء لعبة البوت: {e}")
            if isinstance(callback.message, Message):
                await callback.message.edit_text(
                    "❌ حدث خطأ في بدء اللعبة. حاول مرة أخرى.",
                    reply_markup=create_game_mode_menu(game_type),
                    parse_mode="HTML"
                )

    @dp.callback_query(F.data.startswith("play_vs_players_"))
    async def join_online_game_queue(callback: CallbackQuery):
        if callback.message is None or callback.from_user is None or callback.data is None:
            await callback.answer()
            return
        if is_group_chat(callback.message.chat.id, callback.from_user.id):
            await callback.answer("❌ الألعاب الأونلاين متاحة فقط في الرسائل الخاصة", show_alert=True)
            return

        is_subscribed = await check_subscription(callback.from_user.id)
        if not is_subscribed:
            if isinstance(callback.message, Message):
                try:
                    await callback.message.edit_text(
                        f"{E.LOCK} يجب عليك الاشتراك في قناتنا أولاً:\n"
                        f"{E.MEGAPHONE} {FORCE_CHANNEL}",
                        reply_markup=create_subscription_keyboard()
                    )
                except Exception:
                    pass
            await callback.answer()
            return

        game_type = callback.data.replace("play_vs_players_", "")
        user_id = callback.from_user.id
        username = callback.from_user.username or ""
        first_name = callback.from_user.first_name

        success, error, match = matchmaking_manager.join_queue(
            user_id, username, first_name, game_type, callback.message.message_id
        )

        if not success:
            await callback.answer(error, show_alert=True)
            return

        if match:
            matchmaking_manager.cancel_timeout_task(match.player1.user_id)
            matchmaking_manager.cancel_timeout_task(match.player2.user_id)
            await callback.answer("🎉 تم إيجاد لاعب")
            await start_online_match(match, bot)
        else:
            queue_size = matchmaking_manager.get_queue_size(game_type)
            waiting_text = (
                f"🔍 <b>البحث عن لاعب...</b>\n"
                f"{E.GAMEPAD} اللعبة: {get_game_name_arabic(game_type)}\n"
                f"{E.PEOPLE} في القائمة: {queue_size} لاعب\n\n"
                f"{E.CLOCK} الرجاء الانتظار حتى ينضم لاعب آخر..."
            )
            await _show_game_banner(callback, game_type, waiting_text, create_waiting_keyboard(game_type))
            await callback.answer("⏳ جارٍ البحث عن لاعب...")

            timeout_task = asyncio.create_task(
                queue_timeout_handler(user_id, game_type, callback.message.chat.id, bot)
            )
            matchmaking_manager.timeout_tasks[user_id] = timeout_task

    @dp.callback_query(F.data.startswith("cancel_queue_"))
    async def cancel_online_queue(callback: CallbackQuery):
        if callback.from_user is None or callback.data is None:
            await callback.answer()
            return
        game_type = callback.data.replace("cancel_queue_", "")
        user_id = callback.from_user.id

        success = matchmaking_manager.leave_queue(user_id)

        if success:
            await _show_text_menu(
                callback,
                f"{E.CROSS} <b>تم إلغاء البحث</b>\n\n"
                "يمكنك البحث عن لعبة أخرى.",
                create_online_games_menu()
            )
            await callback.answer("✅ تم الإلغاء")
        else:
            await callback.answer("❌ لست في قائمة انتظار", show_alert=True)


async def queue_timeout_handler(user_id: int, game_type: str, chat_id: int, bot):
    await asyncio.sleep(10)

    if not matchmaking_manager.is_in_queue(user_id):
        return

    matchmaking_manager.leave_queue(user_id)
    game_name = get_game_name_arabic(game_type)

    try:
        await bot.send_message(
            chat_id,
            f"{E.CROSS} <b>لم يتم إيجاد لاعب</b>\n\n"
            f"{E.GAMEPAD} اللعبة: {game_name}\n\n"
            f"لم ينضم أي لاعب آخر خلال وقت الانتظار.\n"
            f"يمكنك محاولة البحث من جديد أو اختيار لعبة أخرى.",
            reply_markup=create_online_games_menu(),
            parse_mode="HTML"
        )
    except Exception as e:
        logging.error(f"خطأ في queue timeout handler: {e}")


async def start_online_match(match: Match, bot):
    from SCR.games.duel.game import start_online_duel_match
    from SCR.games.tictactoe.game import start_online_tictactoe_match
    from SCR.games.rps.game import start_online_rps_match
    from SCR.games.mahabis.game import start_online_mahabis_match
    from SCR.games.quickdraw.game import start_online_quickdraw_match
    from SCR.games.checkers.game import start_online_checkers_match

    player1 = match.player1
    player2 = match.player2
    game_type = match.game_type

    # حذف رسائل الانتظار/الاختيار القديمة لكلا اللاعبين
    for player in [player1, player2]:
        if player.message_id and player.user_id != 0:
            try:
                await bot.delete_message(chat_id=player.user_id, message_id=player.message_id)
            except Exception:
                pass

    player1_mention = create_user_mention(player1.first_name, player1.user_id)
    player2_mention = create_user_mention(player2.first_name, player2.user_id)

    match_text = (
        f"{E.PARTY} <b>تم إيجاد لاعب</b>\n"
        f"{E.GAMEPAD} اللعبة: {get_game_name_arabic(game_type)}\n\n"
        f"{E.PEOPLE} اللاعبون:\n"
        f"  • {player1_mention}\n"
        f"  • {player2_mention}\n\n"
        f"{E.ZAP} ستبدأ اللعبة الآن..."
    )

    vs_bytes = None
    try:
        from SCR.services.vs_image import generate_vs_image
        from aiogram.types import BufferedInputFile
        vs_buf = await generate_vs_image(
            bot,
            player1.user_id, player1.first_name,
            player2.user_id, player2.first_name,
        )
        if vs_buf:
            vs_bytes = vs_buf.read()
            logging.info(f"VS image generated for online match: {len(vs_bytes)} bytes")
        else:
            logging.warning("generate_vs_image returned None for online match")
    except Exception as e:
        logging.error(f"خطأ في توليد صورة VS للمباراة الأونلاين: {e}", exc_info=True)

    for pid in [player1.user_id, player2.user_id]:
        try:
            if vs_bytes:
                from aiogram.types import BufferedInputFile
                photo = BufferedInputFile(vs_bytes, filename="vs.jpg")
                await bot.send_photo(
                    chat_id=pid,
                    photo=photo,
                    caption=match_text,
                    parse_mode="HTML",
                )
                logging.info(f"VS image sent to {pid}")
            else:
                await bot.send_message(chat_id=pid, text=match_text, parse_mode="HTML")
        except Exception as e:
            logging.error(f"فشل إرسال صورة VS لـ {pid}: {e}", exc_info=True)
            try:
                await bot.send_message(chat_id=pid, text=match_text, parse_mode="HTML")
            except Exception:
                pass

    await asyncio.sleep(1)

    try:
        if game_type == "duel":
            await start_online_duel_match(match)
        elif game_type == "tictactoe":
            await start_online_tictactoe_match(match)
        elif game_type == "rps":
            await start_online_rps_match(match)
        elif game_type == "mahabis":
            await start_online_mahabis_match(match)
        elif game_type == "quickdraw":
            await start_online_quickdraw_match(match)
        elif game_type == "checkers":
            await start_online_checkers_match(match)
        else:
            error_msg = f"{E.WARNING} اللعبة {get_game_name_arabic(game_type)} قيد التطوير حالياً."
            await bot.send_message(player1.user_id, error_msg, parse_mode="HTML")
            await bot.send_message(player2.user_id, error_msg, parse_mode="HTML")
    except Exception as e:
        logging.error(f"خطأ في بدء لعبة {game_type}: {e}")
        try:
            error_msg = "❌ حدث خطأ في بدء اللعبة. الرجاء محاولة البحث من جديد."
            await bot.send_message(player1.user_id, error_msg)
            await bot.send_message(player2.user_id, error_msg)
        except Exception:
            pass
