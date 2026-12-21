from typing import Union, Set, Tuple, List
from aiogram import Dispatcher, Router, types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
import random
import time
import logging

from SCR.games.common import (
    game_sessions, check_subscription, check_bot_admin,
    is_group_chat, create_user_mention, start_game_timer, cancel_game_timer,
    cleanup_user_sessions, create_subscription_keyboard, GAME_TIMEOUTS,
    check_private_chat_access, send_game_result_with_gif
)
from SCR.database import update_game_stats
from SCR.config import FORCE_CHANNEL
from SCR.utils.emojis import E

logger = logging.getLogger(__name__)

router = Router()

ROWS = 5
COLS = 5
MINES_COUNT = 5

NUMBER_EMOJIS = {
    0: "⬜",
    1: "1️⃣",
    2: "2️⃣",
    3: "3️⃣",
    4: "4️⃣",
    5: "5️⃣",
    6: "6️⃣",
    7: "7️⃣",
    8: "8️⃣",
}

HIDDEN_EMOJI   = "🟦"
MINE_EMOJI     = "💣"
FLAG_EMOJI     = "🚩"
EXPLODED_EMOJI = "🔴"


class MinesweeperStates(StatesGroup):
    playing = State()


def _place_mines(first_row: int, first_col: int) -> Set[Tuple[int, int]]:
    """ضع الألغام عشوائياً مع ضمان أن الخلية الأولى آمنة."""
    safe = {(first_row, first_col)}
    for dr in range(-1, 2):
        for dc in range(-1, 2):
            r, c = first_row + dr, first_col + dc
            if 0 <= r < ROWS and 0 <= c < COLS:
                safe.add((r, c))
    candidates = [(r, c) for r in range(ROWS) for c in range(COLS) if (r, c) not in safe]
    random.shuffle(candidates)
    mines = set(candidates[:MINES_COUNT])
    while len(mines) < MINES_COUNT:
        r, c = random.randint(0, ROWS - 1), random.randint(0, COLS - 1)
        if (r, c) not in safe:
            mines.add((r, c))
    return mines


def _count_adjacent(mines: Set[Tuple[int, int]], row: int, col: int) -> int:
    count = 0
    for dr in range(-1, 2):
        for dc in range(-1, 2):
            if dr == 0 and dc == 0:
                continue
            if (row + dr, col + dc) in mines:
                count += 1
    return count


def _flood_fill(mines: Set[Tuple[int, int]], revealed: Set[Tuple[int, int]], row: int, col: int):
    """كشف كل الخلايا الفارغة المتصلة."""
    stack = [(row, col)]
    while stack:
        r, c = stack.pop()
        if (r, c) in revealed:
            continue
        if not (0 <= r < ROWS and 0 <= c < COLS):
            continue
        if (r, c) in mines:
            continue
        revealed.add((r, c))
        if _count_adjacent(mines, r, c) == 0:
            for dr in range(-1, 2):
                for dc in range(-1, 2):
                    nr, nc = r + dr, c + dc
                    if (nr, nc) not in revealed:
                        stack.append((nr, nc))


def _build_keyboard(session: dict, exploded: Tuple[int, int] = None) -> InlineKeyboardMarkup:
    mines: Set[Tuple[int, int]]    = session.get("mines", set())
    revealed: Set[Tuple[int, int]] = session.get("revealed", set())
    flagged: Set[Tuple[int, int]]  = session.get("flagged", set())
    flag_mode: bool                = session.get("flag_mode", False)
    game_over: bool                = session.get("game_over", False)
    player_id: int                 = session["player_id"]
    mines_ready: bool              = bool(mines)

    rows: List[List[InlineKeyboardButton]] = []

    for r in range(ROWS):
        row_btns = []
        for c in range(COLS):
            cell = (r, c)
            if game_over and cell == exploded:
                text = EXPLODED_EMOJI
            elif game_over and cell in mines and cell not in flagged:
                text = MINE_EMOJI
            elif cell in revealed:
                if cell in mines:
                    text = MINE_EMOJI
                else:
                    n = _count_adjacent(mines, r, c) if mines_ready else 0
                    text = NUMBER_EMOJIS[n]
            elif cell in flagged:
                text = FLAG_EMOJI
            else:
                text = HIDDEN_EMOJI

            if game_over:
                cb = "ms_noop"
            else:
                cb = f"ms_cell_{r}_{c}"

            row_btns.append(InlineKeyboardButton(text=text, callback_data=cb, style="primary"))
        rows.append(row_btns)

    remaining_mines = MINES_COUNT - len(flagged)
    if not game_over:
        flag_btn_text = f"{'✅' if flag_mode else '🚩'} وضع العلم {'(مفعّل)' if flag_mode else '(معطّل)'}"
        rows.append([
            InlineKeyboardButton(text=flag_btn_text, callback_data="ms_toggle_flag", style="primary"),
            InlineKeyboardButton(text=f"💣 متبقي: {remaining_mines}", callback_data="ms_noop", style="danger"),
        ])

    rows.append([
        InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_minesweeper", style="primary"),
        InlineKeyboardButton(text="🏠 القائمة", callback_data="main_menu", style="danger"),
    ])

    return InlineKeyboardMarkup(inline_keyboard=rows)


def _is_won(mines: Set[Tuple[int, int]], revealed: Set[Tuple[int, int]]) -> bool:
    total_safe = ROWS * COLS - MINES_COUNT
    return len(revealed - mines) >= total_safe


def _game_status_text(session: dict, user_mention: str) -> str:
    mines_count    = len(session.get("mines", set()))
    flagged_count  = len(session.get("flagged", set()))
    revealed_count = len(session.get("revealed", set()))
    remaining      = mines_count - flagged_count
    total_safe     = ROWS * COLS - mines_count
    progress       = revealed_count
    timeout        = GAME_TIMEOUTS.get("minesweeper", 180)

    return (
        f"<i>{user_mention} · {timeout} ثانية</i>\n\n"
        f"{E.CHART} الحجم: {ROWS}×{COLS} | {E.BOMB} الألغام: {mines_count}\n"
        f"{E.FLAG2} علامات: {flagged_count} | {E.BOMB} متبقي: {remaining}\n"
        f"✅ مكشوف: {progress}/{total_safe}\n\n"
        f"🟦 = مخفي  |  {E.FLAG2} = علامة\n"
        f"⬜ = آمن  |  {E.BOMB} = لغم\n\n"
        f"{E.BULB} <i>اضغط على وضع العلم لتضع علامة على الألغام</i>"
    )


async def minesweeper_command(event: Union[types.Message, CallbackQuery], state: FSMContext, user_id: int = None):
    """بدء لعبة الكاشف عن الألغام"""
    is_callback = isinstance(event, CallbackQuery)
    message     = event.message if is_callback else event
    user        = event.from_user
    actual_user_id = user_id or user.id

    if is_group_chat(message.chat.id, actual_user_id):
        if not await check_private_chat_access(actual_user_id, message.chat.id):
            user_mention = create_user_mention(user.first_name, actual_user_id)
            from SCR.games.common import send_private_block_required
            await send_private_block_required(event, user_mention)
            return

    if is_group_chat(message.chat.id, actual_user_id):
        is_admin = await check_bot_admin(message.chat.id)
        if not is_admin:
            msg = "يجب رفع البوت مشرفاً في المجموعة أولاً"
            if is_callback:
                await event.answer(msg, show_alert=True)
            else:
                await message.answer(msg)
            return

    is_subscribed = await check_subscription(actual_user_id)
    if not is_subscribed:
        user_mention = create_user_mention(user.first_name, actual_user_id)
        text = (
            f"{E.LOCK} {user_mention}\n\n"
            f"اشترك في القناة لاستخدام البوت:\n"
            f"{E.MEGAPHONE} {FORCE_CHANNEL}\n\n"
            f"ثم اضغط «تحقق من الاشتراك»"
        )
        if is_callback:
            try:
                await message.edit_text(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
            except Exception:
                pass
            await event.answer()
        else:
            await message.answer(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
        return

    await cleanup_user_sessions(actual_user_id, message.chat.id)

    session_id = f"{actual_user_id}_{message.chat.id}"
    user_mention = create_user_mention(user.first_name, actual_user_id)
    timeout = GAME_TIMEOUTS.get("minesweeper", 180)

    session: dict = {
        "game": "minesweeper",
        "player_id": actual_user_id,
        "chat_id": message.chat.id,
        "mines": set(),
        "revealed": set(),
        "flagged": set(),
        "flag_mode": False,
        "game_over": False,
        "won": False,
        "start_time": time.time(),
        "message_id": None,
        "timer_task": None,
    }
    game_sessions[session_id] = session

    keyboard = _build_keyboard(session)
    status_text = (
        f"<i>{user_mention} · {timeout} ثانية</i>\n\n"
        f"{E.CHART} الحجم: {ROWS}×{COLS} | {E.BOMB} الألغام: {MINES_COUNT}\n\n"
        f"🟦 = مخفي  |  {E.FLAG2} = علامة\n"
        f"⬜ = آمن  |  {E.BOMB} = لغم\n\n"
        f"{E.BULB} <i>اضغط على أي خلية للبدء</i>"
    )

    try:
        if is_callback:
            try:
                await message.edit_text(status_text, reply_markup=keyboard, parse_mode="HTML")
            except Exception as edit_err:
                err_str = str(edit_err).lower()
                if "message is not modified" in err_str:
                    pass
                else:
                    logger.error(f"خطأ في إرسال رسالة minesweeper: {edit_err}")
                    return
            session["message_id"] = message.message_id
            try:
                await event.answer()
            except Exception:
                pass
        else:
            sent = await message.answer(status_text, reply_markup=keyboard, parse_mode="HTML")
            session["message_id"] = sent.message_id
    except Exception as e:
        logger.error(f"خطأ في إرسال رسالة minesweeper: {e}")
        return

    await state.set_state(MinesweeperStates.playing)
    start_game_timer(session_id, message.chat.id, session["message_id"], "minesweeper", state)


async def handle_cell_click(callback: CallbackQuery, state: FSMContext):
    """معالجة النقر على خلية"""
    user_id    = callback.from_user.id
    chat_id    = callback.message.chat.id
    session_id = f"{user_id}_{chat_id}"

    if session_id not in game_sessions:
        await callback.answer("❌ انتهت اللعبة ابدأ لعبة جديدة", show_alert=True)
        return

    session = game_sessions[session_id]

    if session.get("game") != "minesweeper":
        await callback.answer("❌ خطأ في اللعبة", show_alert=True)
        return

    if session.get("player_id") != user_id:
        await callback.answer("❌ هذه ليست لعبتك", show_alert=True)
        return

    if session.get("game_over"):
        await callback.answer("🔚 اللعبة انتهت", show_alert=False)
        return

    parts = callback.data.split("_")
    try:
        row, col = int(parts[2]), int(parts[3])
    except (IndexError, ValueError):
        await callback.answer("❌ خطأ في البيانات", show_alert=True)
        return

    cell        = (row, col)
    mines: Set  = session["mines"]
    revealed    = session["revealed"]
    flagged     = session["flagged"]
    flag_mode   = session["flag_mode"]

    if cell in revealed:
        await callback.answer("هذه الخلية مكشوفة بالفعل", show_alert=False)
        return

    if flag_mode:
        if cell in flagged:
            flagged.discard(cell)
            await callback.answer("🚩 تمت إزالة العلامة")
        else:
            flagged.add(cell)
            await callback.answer("🚩 تم وضع علامة لغم")
    else:
        if cell in flagged:
            await callback.answer("أزل العلامة أولاً لكشف هذه الخلية", show_alert=False)
            return

        if not mines:
            mines = _place_mines(row, col)
            session["mines"] = mines

        if cell in mines:
            session["game_over"] = True
            session["won"]       = False

            all_mines = mines.copy()
            revealed.update(all_mines)

            await cancel_game_timer(session_id)

            try:
                await update_game_stats(user_id, chat_id, "minesweeper", False)
            except Exception as e:
                logger.error(f"خطأ في تحديث إحصائيات minesweeper: {e}")

            if session_id in game_sessions:
                game_sessions.pop(session_id, None)

            try:
                await state.clear()
            except Exception:
                pass

            session["revealed"] = revealed
            keyboard = _build_keyboard(session, exploded=cell)
            user_mention = create_user_mention(callback.from_user.first_name, user_id)

            result_text = (
                f"{E.EXPLOSION} <b>انفجر اللغم</b>\n\n"
                f"{E.PERSON} اللاعب: {user_mention}\n"
                f"{E.BOMB} كانت هناك {MINES_COUNT} ألغام مخفية\n"
                f"⏱️ الوقت: {time.time() - session['start_time']:.1f} ثانية\n\n"
                f"😔 حظ أوفر في المرة القادمة"
            )

            try:
                await callback.message.react([types.ReactionTypeEmoji(emoji="😢")])
            except Exception:
                pass
            try:
                await callback.message.delete()
            except Exception:
                pass

            await send_game_result_with_gif(
                chat_id=chat_id,
                result_text=result_text,
                is_winner=False,
                keyboard=keyboard
            )
            await callback.answer("💥 انفجر اللغم", show_alert=True)
            return
        else:
            _flood_fill(mines, revealed, row, col)

        if _is_won(mines, revealed):
            session["game_over"] = True
            session["won"]       = True

            flagged.update(mines)
            session["revealed"] = set(
                (r, c) for r in range(ROWS) for c in range(COLS)
            )

            await cancel_game_timer(session_id)

            elapsed = time.time() - session["start_time"]

            try:
                await update_game_stats(user_id, chat_id, "minesweeper", True)
            except Exception as e:
                logger.error(f"خطأ في تحديث إحصائيات minesweeper: {e}")

            if session_id in game_sessions:
                game_sessions.pop(session_id, None)

            try:
                await state.clear()
            except Exception:
                pass

            keyboard = _build_keyboard(session)
            user_mention = create_user_mention(callback.from_user.first_name, user_id)

            result_text = (
                f"{E.PARTY} <b>فزت نجحت في تجنب كل الألغام</b>\n\n"
                f"{E.PERSON} اللاعب: {user_mention}\n"
                f"{E.BOMB} الألغام المعثور عليها: {MINES_COUNT}/{MINES_COUNT}\n"
                f"⏱️ الوقت: {elapsed:.1f} ثانية\n\n"
                f"{E.TROPHY} أنت الكاشف"
            )

            try:
                await callback.message.react([types.ReactionTypeEmoji(emoji="🎉")])
            except Exception:
                pass
            try:
                await callback.message.delete()
            except Exception:
                pass

            await send_game_result_with_gif(
                chat_id=chat_id,
                result_text=result_text,
                is_winner=True,
                keyboard=keyboard
            )
            await callback.answer("🎉 فزت", show_alert=True)
            return

        await callback.answer()

    user_mention = create_user_mention(callback.from_user.first_name, user_id)
    status_text  = _game_status_text(session, user_mention)
    keyboard     = _build_keyboard(session)

    try:
        await callback.message.edit_text(status_text, reply_markup=keyboard, parse_mode="HTML")
    except Exception as e:
        logger.debug(f"لا يوجد تغيير في الرسالة أو خطأ في التحرير: {e}")


async def handle_toggle_flag(callback: CallbackQuery, state: FSMContext):
    """تبديل وضع العلم"""
    user_id    = callback.from_user.id
    chat_id    = callback.message.chat.id
    session_id = f"{user_id}_{chat_id}"

    if session_id not in game_sessions:
        await callback.answer("❌ لا توجد لعبة نشطة", show_alert=True)
        return

    session = game_sessions[session_id]

    if session.get("game") != "minesweeper":
        await callback.answer("❌ خطأ في اللعبة", show_alert=True)
        return

    if session.get("player_id") != user_id:
        await callback.answer("❌ هذه ليست لعبتك", show_alert=True)
        return

    if session.get("game_over"):
        await callback.answer("🔚 اللعبة انتهت", show_alert=False)
        return

    session["flag_mode"] = not session["flag_mode"]
    mode_text = "مفعّل 🚩" if session["flag_mode"] else "معطّل 🔓"
    await callback.answer(f"وضع العلم: {mode_text}")

    user_mention = create_user_mention(callback.from_user.first_name, user_id)
    status_text  = _game_status_text(session, user_mention)
    keyboard     = _build_keyboard(session)

    try:
        await callback.message.edit_text(status_text, reply_markup=keyboard, parse_mode="HTML")
    except Exception as e:
        logger.debug(f"خطأ في تحديث الرسالة: {e}")


async def handle_noop(callback: CallbackQuery):
    """معالج الأزرار غير القابلة للضغط"""
    await callback.answer()


def register(dp):
    """تسجيل معالجات لعبة الكاشف عن الألغام"""
    router.message.register(minesweeper_command, Command("mines", "minesweeper"))
    router.message.register(
        minesweeper_command,
        F.text.in_(["ماين سويبر", "minesweeper", "الألغام", "كاشف الألغام", "متفجرات", "mines", "ألغام"])
    )
    router.callback_query.register(minesweeper_command, F.data == "game_minesweeper")
    router.callback_query.register(handle_cell_click, F.data.startswith("ms_cell_"))
    router.callback_query.register(handle_toggle_flag, F.data == "ms_toggle_flag")
    router.callback_query.register(handle_noop, F.data == "ms_noop")
    dp.include_router(router)
