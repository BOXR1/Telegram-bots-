from aiogram import types, F
from aiogram.filters import CommandStart
from aiogram.types import CallbackQuery, Message, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext

from SCR.database import save_user, save_group, get_user_channels
from SCR.keyboards.menus import create_main_menu, create_subscription_keyboard, create_private_games_menu
from SCR.utils.helpers import create_user_mention, is_group_chat
from SCR.utils.subscription import check_subscription, check_bot_admin
from SCR.utils.emojis import E

# ── خريطة معرّف اللعبة → نص البحث الذي يُفعّل inline mode لها ──────────────
_GAME_INLINE_QUERY: dict[str, str] = {
    "tictactoe":      "xo",
    "connectfour":    "c4",
    "xo8":            "xo8",
    "duel":           "duel",
    "rps":            "rps",
    "mahabis":        "mahabis",
    "millionaire":    "millionaire",
    "minesweeper":    "minesweeper",
    "mquiz3":         "مسابقة 3",
    "mquiz5":         "مسابقة 5",
    "mquiz10":        "مسابقة 10",
    "confession":     "اعتراف",
    "roulette":       "روليت",
    "ahkam":          "احكام",
    "animaljamad":    "حيوان جماد",
    "gg_flag":        "علم",
    "gg_scramble":    "scramble",
    "gg_math":        "رياضيات",
    "gg_speed":       "سرعة",
    "gg_translation": "ترجمة",
    "gg_proverbs":    "مثل",
    "gg_ghayma":      "غيمة",
    "hideseek":       "غميضة",
    "gg_odd_word":    "odd",
    "gg_guess_dish":  "طبخة",
    # ألعاب الفكاهة (fun_*)
    "fun_crush":      "crush",
    "fun_iq":         "iq",
    "fun_rizz":       "rizz",
    "fun_luck":       "luck",
    "fun_couple":     "couple",
    "fun_bff":        "bff",
}


# خريطة لون اللعبة → style الزر
_COLOR_TO_STYLE: dict[str, str] = {
    "🔵": "primary",
    "🔴": "danger",
    "🟢": "success",
    "🟡": "primary",
    "🟣": "primary",
    "🟠": "danger",
    "🟤": "primary",
}


def _clean_title(raw: str) -> str:
    """يزيل تاجات <tg-emoji> ويُبقي الإيموجي الاحتياطي فقط — ليُعرض في نص الزر."""
    from SCR.utils.emojis import strip_custom_emojis
    return strip_custom_emojis(raw)


def _build_inline_games_keyboard() -> InlineKeyboardMarkup:
    """يبني لوحة مفاتيح بجميع ألعاب الـ inline مرتّبة في صفوف من زرّين."""
    from SCR.handlers.inline_games._state import INLINE_GAMES
    rows: list[list[InlineKeyboardButton]] = []
    pair: list[InlineKeyboardButton] = []
    for game in INLINE_GAMES:
        gid = game["id"]
        query = _GAME_INLINE_QUERY.get(gid)
        if query is None:
            if gid.startswith("fun_"):
                query = gid[len("fun_"):]
            else:
                query = ""
        color = game.get("color", "🔵")
        style = _COLOR_TO_STYLE.get(color, "primary")
        title = _clean_title(game["title"])
        kwargs: dict = dict(text=title, switch_inline_query=query)
        kwargs["style"] = style
        pair.append(InlineKeyboardButton(**kwargs))
        if len(pair) == 2:
            rows.append(pair)
            pair = []
    if pair:
        rows.append(pair)
    # زر "العب الكل" في الأسفل
    rows.append([InlineKeyboardButton(
        text="🎮 عرض جميع الألعاب",
        switch_inline_query="",
        style="success",
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _build_inline_games_keyboard_with_back() -> InlineKeyboardMarkup:
    """نفس القائمة لكن مع زر رجوع للقائمة الرئيسية في الأسفل."""
    from SCR.handlers.inline_games._state import INLINE_GAMES
    rows: list[list[InlineKeyboardButton]] = []
    pair: list[InlineKeyboardButton] = []
    for game in INLINE_GAMES:
        gid = game["id"]
        query = _GAME_INLINE_QUERY.get(gid)
        if query is None:
            if gid.startswith("fun_"):
                query = gid[len("fun_"):]
            else:
                query = ""
        color = game.get("color", "🔵")
        style = _COLOR_TO_STYLE.get(color, "primary")
        title = _clean_title(game["title"])
        kwargs: dict = dict(text=title, switch_inline_query=query)
        kwargs["style"] = style
        pair.append(InlineKeyboardButton(**kwargs))
        if len(pair) == 2:
            rows.append(pair)
            pair = []
    if pair:
        rows.append(pair)
    rows.append([InlineKeyboardButton(
        text="🎮 عرض جميع الألعاب",
        switch_inline_query="",
        style="success",
    )])
    rows.append([InlineKeyboardButton(
        text="🔙 رجوع للقائمة",
        callback_data="main_menu",
        style="danger",
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


_INLINE_GAMES_TEXT = (
    f"{E.GAMEPAD} <b>ألعاب الإنلاين</b>\n\n"
    "<blockquote>"
    "اختر لعبة من القائمة أدناه 👇\n"
    "ثم اختر المحادثة أو المجموعة التي تريد اللعب فيها\n"
    "وسيبدأ البوت اللعبة فوراً!"
    "</blockquote>"
)


async def _user_has_channel(user_id: int) -> bool:
    try:
        channels = await get_user_channels(user_id)
        return bool(channels)
    except Exception:
        return False


def _build_welcome(user_mention: str) -> str:
    return (
        f"أهلاً {user_mention} {E.WAVE}\n\n"
        f"{E.GAMEPAD} <b>بوت الألعاب</b>\n\n"
        f"{E.DOT} <b>28 لعبة</b> فردية وجماعية\n"
        f"{E.DOT} نافس أصدقاءك وتصدّر لوحة الترتيب\n"
        f"{E.DOT} العب، تعلّم، واستمتع بلا حدود\n\n"
        f"اختر ما يعجبك من القائمة {E.POINT_DOWN}"
    )


def register_start_handlers(dp, bot):

    @dp.message(CommandStart())
    async def start_command(message: types.Message, state: FSMContext):
        await state.clear()
        if message.from_user is None:
            return
        user_id = message.from_user.id
        chat_id = message.chat.id

        if message.text and len(message.text.split()) > 1:
            args = message.text.split()[1]
            if args.startswith("confess_"):
                try:
                    target_chat_id = args.split("_")[1]
                    from SCR.games.confession.game import handle_confess_start
                    await handle_confess_start(message, state, target_chat_id)
                    return
                except (IndexError, ValueError):
                    pass
            elif args.startswith("animaljamad_") or args.startswith("aj_"):
                try:
                    token = args.split("_", 1)[1]
                    from SCR.games.animaljamad.game import handle_animaljamad_start
                    await handle_animaljamad_start(message, state, token)
                    return
                except (IndexError, ValueError):
                    pass
            elif args.startswith("gg_"):
                try:
                    token = args[len("gg_"):]
                    from SCR.handlers.inline_games._helpers_group import handle_group_game_start
                    await handle_group_game_start(message, state, token)
                    return
                except Exception:
                    pass
            elif args == "millionaire":
                is_subscribed = await check_subscription(user_id)
                if not is_subscribed:
                    from SCR.utils.subscription import get_channel_mention
                    await message.answer(
                        f"{E.LOCK} يجب الاشتراك في القناة أولاً:\n{E.MEGAPHONE} {get_channel_mention()}",
                        reply_markup=create_subscription_keyboard(),
                        parse_mode="HTML"
                    )
                    return
                from SCR.games.millionaire.game import millionaire_command
                await millionaire_command(message, state)
                return
            elif args == "spy":
                is_subscribed = await check_subscription(user_id)
                if not is_subscribed:
                    from SCR.utils.subscription import get_channel_mention
                    await message.answer(
                        f"{E.LOCK} يجب الاشتراك في القناة أولاً:\n{E.MEGAPHONE} {get_channel_mention()}",
                        reply_markup=create_subscription_keyboard(),
                        parse_mode="HTML"
                    )
                    return
                await message.answer(
                    f"{E.SPY} <b>برا السالفة</b>\n\nأضف البوت إلى مجموعتك واكتب <code>برا السالفة</code> · من 3 إلى 8 لاعبين",
                    parse_mode="HTML"
                )
                return
            elif args == "inline":
                # ── قادم من زر القناة — نعرض له قائمة الألعاب inline ──
                await save_user(user_id, message.from_user.username, message.from_user.first_name)
                is_subscribed = await check_subscription(user_id)
                if not is_subscribed:
                    from SCR.utils.subscription import get_channel_mention
                    await message.answer(
                        f"{E.LOCK} اشترك في القناة أولاً لاستخدام البوت:\n{E.LOUDSPEAKER} {get_channel_mention()}",
                        reply_markup=create_subscription_keyboard(),
                        parse_mode="HTML"
                    )
                    return
                await message.answer(
                    _INLINE_GAMES_TEXT,
                    reply_markup=_build_inline_games_keyboard(),
                    parse_mode="HTML",
                )
                return
            else:
                try:
                    from SCR.games.confession.game import get_confession_box_by_code, handle_confession_box_start
                    box = await get_confession_box_by_code(args)
                    if box:
                        await handle_confession_box_start(message, state, args)
                        return
                except Exception:
                    pass

        if is_group_chat(chat_id, user_id):
            await save_group(chat_id, message.chat.title)
            is_admin = await check_bot_admin(chat_id)
            if not is_admin:
                await message.reply("يجب رفع البوت مشرفاً في المجموعة أولاً")
                return
        else:
            await save_user(user_id, message.from_user.username, message.from_user.first_name)

        is_subscribed = await check_subscription(user_id)
        if not is_subscribed:
            from SCR.utils.subscription import get_channel_mention
            await message.answer(
                f"{E.LOCK} اشترك في القناة لاستخدام البوت:\n{E.LOUDSPEAKER} {get_channel_mention()}",
                reply_markup=create_subscription_keyboard(),
                parse_mode="HTML"
            )
            return

        is_private = not is_group_chat(chat_id, user_id)
        user_mention = create_user_mention(message.from_user.first_name, user_id)
        has_ch = await _user_has_channel(user_id) if is_private else False

        await message.answer(
            _build_welcome(user_mention),
            reply_markup=create_main_menu(is_private, has_channel=has_ch),
            parse_mode="HTML"
        )

    @dp.callback_query(F.data == "channel_inline_games_menu")
    async def channel_inline_games_callback(callback: CallbackQuery):
        if callback.message is None:
            await callback.answer()
            return
        try:
            if isinstance(callback.message, Message):
                await callback.message.edit_text(
                    _INLINE_GAMES_TEXT,
                    reply_markup=_build_inline_games_keyboard_with_back(),
                    parse_mode="HTML",
                )
        except Exception:
            try:
                await callback.message.answer(
                    _INLINE_GAMES_TEXT,
                    reply_markup=_build_inline_games_keyboard_with_back(),
                    parse_mode="HTML",
                )
            except Exception:
                pass
        await callback.answer()

    @dp.callback_query(F.data == "noop")
    async def noop_callback(callback: CallbackQuery):
        await callback.answer()

    @dp.callback_query(F.data == "private_games_menu")
    async def private_games_menu_callback(callback: CallbackQuery):
        if callback.message is None:
            await callback.answer()
            return
        try:
            if isinstance(callback.message, Message):
                await callback.message.edit_text(
                    "🎮 <b>الألعاب والزخرفة</b>\n\nاختر ما يعجبك 👇",
                    reply_markup=create_private_games_menu(),
                    parse_mode="HTML"
                )
        except Exception:
            pass
        await callback.answer()

    @dp.callback_query(F.data.startswith("main_menu"))
    async def main_menu_callback(callback: CallbackQuery, state: FSMContext):
        await state.clear()
        if callback.from_user is None or callback.message is None:
            await callback.answer()
            return

        callback_parts = (callback.data or "").split("_")
        if len(callback_parts) > 2:
            try:
                allowed_user_id = int(callback_parts[2])
                if callback.from_user.id != allowed_user_id:
                    await callback.answer("هذا الزر ليس لك", show_alert=True)
                    return
            except ValueError:
                pass

        msg = callback.message
        is_private = not is_group_chat(msg.chat.id, callback.from_user.id)
        user_mention = create_user_mention(callback.from_user.first_name, callback.from_user.id)
        welcome_text = _build_welcome(user_mention)
        has_ch = await _user_has_channel(callback.from_user.id) if is_private else False

        try:
            if isinstance(msg, Message):
                if msg.animation or msg.photo or msg.video:
                    await msg.delete()
                    await msg.answer(
                        welcome_text,
                        reply_markup=create_main_menu(is_private, has_channel=has_ch),
                        parse_mode="HTML"
                    )
                else:
                    await msg.edit_text(
                        welcome_text,
                        reply_markup=create_main_menu(is_private, has_channel=has_ch),
                        parse_mode="HTML"
                    )
        except Exception:
            try:
                await msg.answer(
                    welcome_text,
                    reply_markup=create_main_menu(is_private, has_channel=has_ch),
                    parse_mode="HTML"
                )
            except Exception:
                pass

        await callback.answer()

    @dp.callback_query(F.data == "check_sub")
    async def check_subscription_callback(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        from SCR.utils.subscription import invalidate_subscription_cache
        invalidate_subscription_cache(callback.from_user.id)
        is_subscribed = await check_subscription(callback.from_user.id)
        if is_subscribed:
            user_mention = create_user_mention(callback.from_user.first_name, callback.from_user.id)
            welcome_text = _build_welcome(user_mention)
            msg = callback.message
            try:
                if isinstance(msg, Message):
                    is_private = not is_group_chat(msg.chat.id, callback.from_user.id)
                    has_ch = await _user_has_channel(callback.from_user.id) if is_private else False
                    try:
                        await msg.edit_text(
                            welcome_text,
                            reply_markup=create_main_menu(is_private, has_channel=has_ch),
                            parse_mode="HTML"
                        )
                    except Exception:
                        await msg.answer(
                            welcome_text,
                            reply_markup=create_main_menu(is_private, has_channel=has_ch),
                            parse_mode="HTML"
                        )
            except Exception:
                await callback.answer("✅ تم التحقق أرسل /start لفتح القائمة.", show_alert=True)
        else:
            await callback.answer("❌ لم تشترك في القناة بعد", show_alert=True)
