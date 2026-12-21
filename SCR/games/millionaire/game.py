import random
import time
from aiogram import Router, types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from typing import Union

from SCR.games.millionaire.data import get_random_millionaire_questions, PRIZE_LADDER
from SCR.handlers.inline_games._quiz_db import _pick_millionaire_questions_for_user
from SCR.utils.emojis import E
from SCR.games.common import (
    game_sessions,
    check_subscription,
    check_bot_admin,
    is_group_chat,
    create_user_mention,
    create_subscription_keyboard,
    verify_game_session,
    cancel_game_timer,
    start_game_timer,
    update_game_stats,
    FORCE_CHANNEL,
    GAME_TIMEOUTS,
    cleanup_user_sessions,
    send_game_result_with_gif,
    check_private_chat_access,
    send_private_block_required,
)


class MillionaireStates(StatesGroup):
    millionaire = State()


router = Router()


# ─────────────────────────────────────────────
# دوال مساعدة
# ─────────────────────────────────────────────

def get_safe_haven_prize(current_level: int) -> str:
    """يُعيد مبلغ نقطة الأمان الأخيرة التي تجاوزها اللاعب."""
    safe_prize = "0 $"
    for ladder in PRIZE_LADDER:
        if ladder["is_safe_haven"] and ladder["level"] < current_level:
            safe_prize = ladder["prize"]
    return safe_prize


def build_prize_ladder_text(current_level: int) -> str:
    """يبني عرضاً نصياً مختصراً لسلم الجوائز مع تحديد الموضع الحالي."""
    lines = []
    for entry in reversed(PRIZE_LADDER):
        lvl   = entry["level"]
        prize = entry["prize"]
        if lvl == current_level:
            prefix = "▶️"
        elif lvl < current_level:
            prefix = "✅"
        else:
            prefix = "⬜"
        safe = " 🛡️" if entry["is_safe_haven"] else ""
        lines.append(f"{prefix} {lvl:2d}. {prize}{safe}")
    return "\n".join(lines)


def build_question_header(current_level: int, question: dict, timeout: int,
                          extra_line: str = "") -> str:
    """يبني نص رأس سؤال المليون بشكل موحّد."""
    prize      = question["prize"]
    is_safe    = question.get("is_safe_haven", False)
    safe_badge = " 🛡️ نقطة أمان" if is_safe else ""

    safe_banked = get_safe_haven_prize(current_level)

    header = (
        f"💰 <b>من سيربح المليون</b>\n"
        f"━━━━━━━━━━━━━━━━\n"
        f"{E.TARGET} السؤال <b>{current_level}/15</b>  |  {E.TROPHY} الجائزة: <b>{prize}</b>{safe_badge}\n"
        f"💼 مضمون لك: <b>{safe_banked}</b>\n"
        f"⏱️ {timeout} ثانية\n"
    )
    if extra_line:
        header += f"{extra_line}\n"
    header += f"━━━━━━━━━━━━━━━━\n"
    return header


def create_millionaire_keyboard(question: dict, session: dict) -> InlineKeyboardMarkup:
    """يبني لوحة مفاتيح الإجابات مع المساعدات المتاحة."""
    keyboard_rows = []
    removed_options = session.get("removed_options", [])

    labels = ["A", "B", "C", "D"]
    for i in range(4):
        if i in removed_options:
            continue
        keyboard_rows.append([InlineKeyboardButton(
            text=f"{labels[i]}: {question['options'][i]}",
            callback_data=f"mill_ans_{i}", style="primary")])

    used = session.get("used_lifelines", [])

    row1 = []
    if "5050" not in used:
        row1.append(InlineKeyboardButton(text="✂️ 50:50", callback_data="mill_5050", style="primary"))
    if "phone" not in used:
        row1.append(InlineKeyboardButton(text="📞 اتصل بصديق", callback_data="mill_phone", style="primary"))
    if row1:
        keyboard_rows.append(row1)

    row2 = []
    if "audience" not in used:
        row2.append(InlineKeyboardButton(text="👥 استطلاع الجمهور", callback_data="mill_audience", style="primary"))
    row2.append(InlineKeyboardButton(text="💰 انسحب", callback_data="mill_walkaway", style="danger"))
    keyboard_rows.append(row2)

    return InlineKeyboardMarkup(inline_keyboard=keyboard_rows)


# ─────────────────────────────────────────────
# بدء اللعبة
# ─────────────────────────────────────────────

async def millionaire_command(
    event: Union[types.Message, CallbackQuery],
    state: FSMContext,
    user_id: int = None
):
    is_callback = isinstance(event, CallbackQuery)
    message = event.message if is_callback else event
    user    = event.from_user
    actual_user_id = user_id or user.id

    if is_group_chat(message.chat.id, actual_user_id):
        if not await check_private_chat_access(actual_user_id, message.chat.id):
            user_mention = create_user_mention(user.first_name, actual_user_id)
            await send_private_block_required(message, user_mention)
            return

    if is_group_chat(message.chat.id, user.id):
        if not await check_bot_admin(message.chat.id):
            alert = "يجب رفع البوت مشرفاً في المجموعة أولاً"
            if is_callback:
                await event.answer(alert, show_alert=True)
            else:
                await message.answer(alert)
            return

    is_subscribed = await check_subscription(user.id)
    if not is_subscribed:
        user_mention = create_user_mention(user.first_name, user.id)
        text = (
            f"{E.LOCK} {user_mention}\n\n"
            f"اشترك في القناة لاستخدام البوت:\n"
            f"{E.MEGAPHONE} {FORCE_CHANNEL}\n\n"
            f"ثم اضغط «تحقق من الاشتراك»"
        )
        kb = create_subscription_keyboard()
        if is_callback:
            try:
                await message.edit_text(text, reply_markup=kb, parse_mode="HTML")
            except Exception:
                pass
            await event.answer()
        else:
            await message.answer(text, reply_markup=kb, parse_mode="HTML")
        return

    await cleanup_user_sessions(user.id, message.chat.id)

    try:
        game_questions = await _pick_millionaire_questions_for_user(user.id)
    except Exception:
        game_questions = get_random_millionaire_questions()
    current_level  = 1
    question       = game_questions[0]

    session_id = f"{user.id}_{message.chat.id}"
    game_sessions[session_id] = {
        "current_level":    current_level,
        "used_lifelines":   [],
        "removed_options":  [],
        "game":             "millionaire",
        "player_id":        user.id,
        "message_id":       None,
        "start_time":       time.time(),
        "timer_task":       None,
        "current_question": question,
        "game_questions":   game_questions,
    }

    timeout  = GAME_TIMEOUTS.get("millionaire", 60)
    keyboard = create_millionaire_keyboard(question, game_sessions[session_id])

    user_mention = create_user_mention(user.first_name, user.id)
    text = (
        build_question_header(current_level, question, timeout)
        + f"<i>{user_mention}</i>\n\n"
        f"❓ <b>{question['question']}</b>"
    )

    await state.set_state(MillionaireStates.millionaire)

    if is_callback:
        try:
            await message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
            game_sessions[session_id]["message_id"] = message.message_id
        except Exception:
            try:
                await message.delete()
            except Exception:
                pass
            sent = await message.answer(text, reply_markup=keyboard, parse_mode="HTML")
            game_sessions[session_id]["message_id"] = sent.message_id
        await event.answer()
        start_game_timer(
            session_id, message.chat.id,
            game_sessions[session_id]["message_id"],
            "millionaire", state
        )
    else:
        sent = await message.answer(text, reply_markup=keyboard, parse_mode="HTML")
        game_sessions[session_id]["message_id"] = sent.message_id
        start_game_timer(session_id, message.chat.id, sent.message_id, "millionaire", state)


# ─────────────────────────────────────────────
# التحقق من الإجابة
# ─────────────────────────────────────────────

async def check_millionaire_answer(callback: CallbackQuery, state: FSMContext):
    session_id = f"{callback.from_user.id}_{callback.message.chat.id}"

    if not verify_game_session(session_id, callback.from_user.id):
        await callback.answer("ليست جولتك. ابدأ جولة جديدة", show_alert=True)
        return

    session = game_sessions.get(session_id)
    if not session:
        await callback.answer("❌ انتهت الجلسة، ابدأ لعبة جديدة", show_alert=True)
        return
    user_answer   = int(callback.data.split("_")[-1])
    question      = session.get("current_question")

    if not question:
        await callback.answer("❌ انتهت الجلسة، ابدأ لعبة جديدة", show_alert=True)
        return

    correct_answer = question["answer"]
    current_level  = session["current_level"]
    await cancel_game_timer(session_id)

    # ── إجابة صحيحة ──────────────────────────────────────
    if user_answer == correct_answer:

        # ── فاز بالمليون ────────────────────────────────
        if current_level == 15:
            await update_game_stats(
                callback.from_user.id, callback.message.chat.id, "millionaire", True
            )
            game_sessions.pop(session_id, None)
            await state.clear()

            user_id  = callback.from_user.id
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="جولة جديدة", callback_data="game_millionaire", style="primary")],
                [InlineKeyboardButton(text="القائمة", callback_data=f"main_menu_{user_id}", style="danger")]
            ])

            user_mention = create_user_mention(
                callback.from_user.first_name, callback.from_user.id
            )
            result_text = (
                f"🎉 <b>مبروك {user_mention}!</b>\n\n"
                f"✅ إجابة صحيحة في السؤال الأخير\n\n"
                f"🏆 <b>ربحت المليون دولار!</b>\n"
                f"💰 الجائزة النهائية: <b>1,000,000 $</b>\n\n"
                f"🌟 انضم لنادي المليونيرات"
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
                chat_id=callback.message.chat.id,
                result_text=result_text,
                is_winner=True,
                keyboard=keyboard
            )
            await callback.answer("🎉 ربحت المليون 🎉", show_alert=True)
            return

        # ── انتقل للمستوى التالي ──────────────────────────
        next_level    = current_level + 1
        next_question = session["game_questions"][next_level - 1]

        session["current_level"]    = next_level
        session["current_question"] = next_question
        session["start_time"]       = time.time()
        session["removed_options"]  = []

        timeout  = GAME_TIMEOUTS.get("millionaire", 60)
        keyboard = create_millionaire_keyboard(next_question, session)

        text = (
            build_question_header(
                next_level, next_question, timeout,
                extra_line="✅ <b>إجابة صحيحة تقدمت للمستوى التالي</b>"
            )
            + f"❓ <b>{next_question['question']}</b>"
        )

        try:
            await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
        except Exception:
            pass
        await callback.answer("✅ إجابة صحيحة")
        start_game_timer(
            session_id, callback.message.chat.id,
            callback.message.message_id, "millionaire", state
        )

    # ── إجابة خاطئة ──────────────────────────────────────
    else:
        correct_letter = chr(65 + correct_answer)
        safe_prize     = get_safe_haven_prize(current_level)

        await update_game_stats(
            callback.from_user.id, callback.message.chat.id, "millionaire", False
        )
        game_sessions.pop(session_id, None)
        await state.clear()

        user_id  = callback.from_user.id
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="جولة جديدة", callback_data="game_millionaire", style="primary")],
            [InlineKeyboardButton(text="القائمة", callback_data=f"main_menu_{user_id}", style="danger")]
        ])

        result_text = (
            f"❌ <b>إجابة خاطئة في السؤال {current_level}</b>\n\n"
            f"الإجابة الصحيحة: <b>{correct_letter}: {question['options'][correct_answer]}</b>\n\n"
            f"{E.CHART} وصلت للمستوى: <b>{current_level}/15</b>\n"
            f"{E.TROPHY} كنت ستربح: <b>{question['prize']}</b>\n"
            f"💼 مبلغ الأمان المحفوظ لك: <b>{safe_prize}</b>"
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
            chat_id=callback.message.chat.id,
            result_text=result_text,
            is_winner=False,
            keyboard=keyboard
        )
        await callback.answer("❌ إجابة خاطئة", show_alert=True)


# ─────────────────────────────────────────────
# مساعدة 50:50
# ─────────────────────────────────────────────

async def millionaire_5050(callback: CallbackQuery, state: FSMContext):
    session_id = f"{callback.from_user.id}_{callback.message.chat.id}"

    if not verify_game_session(session_id, callback.from_user.id):
        await callback.answer("❌ هذه ليست لعبتك", show_alert=True)
        return

    session = game_sessions.get(session_id)
    if not session:
        await callback.answer("❌ انتهت الجلسة، ابدأ لعبة جديدة", show_alert=True)
        return

    if "5050" in session["used_lifelines"]:
        await callback.answer("❌ لقد استخدمت هذه المساعدة مسبقاً", show_alert=True)
        return

    question = session.get("current_question")
    if not question:
        await callback.answer("❌ انتهت الجلسة، ابدأ لعبة جديدة", show_alert=True)
        return

    session["used_lifelines"].append("5050")
    correct_answer  = question["answer"]
    wrong_options   = [i for i in range(4) if i != correct_answer]
    options_to_remove = random.sample(wrong_options, 2)
    session["removed_options"] = options_to_remove

    current_level = session["current_level"]
    timeout       = GAME_TIMEOUTS.get("millionaire", 60)
    keyboard      = create_millionaire_keyboard(question, session)

    text = (
        build_question_header(
            current_level, question, timeout,
            extra_line="✂️ <b>مساعدة 50:50 — حُذف خياران خاطئان</b>"
        )
        + f"❓ <b>{question['question']}</b>"
    )

    try:
        await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
    except Exception:
        pass
    await cancel_game_timer(session_id)
    start_game_timer(
        session_id, callback.message.chat.id,
        callback.message.message_id, "millionaire", state
    )
    await callback.answer("✂️ تم حذف خيارين خاطئين")


# ─────────────────────────────────────────────
# مساعدة اتصل بصديق
# ─────────────────────────────────────────────

async def millionaire_phone(callback: CallbackQuery, state: FSMContext):
    session_id = f"{callback.from_user.id}_{callback.message.chat.id}"

    if not verify_game_session(session_id, callback.from_user.id):
        await callback.answer("❌ هذه ليست لعبتك", show_alert=True)
        return

    session = game_sessions.get(session_id)
    if not session:
        await callback.answer("❌ انتهت الجلسة، ابدأ لعبة جديدة", show_alert=True)
        return

    if "phone" in session["used_lifelines"]:
        await callback.answer("❌ لقد استخدمت هذه المساعدة مسبقاً", show_alert=True)
        return

    question = session.get("current_question")
    if not question:
        await callback.answer("❌ انتهت الجلسة، ابدأ لعبة جديدة", show_alert=True)
        return

    session["used_lifelines"].append("phone")
    correct_answer = question["answer"]

    if random.random() < 0.75:
        friend_answer = correct_answer
        confidence    = random.randint(65, 92)
        certainty     = "واثق جداً"
    else:
        wrong_opts    = [i for i in range(4) if i != correct_answer]
        friend_answer = random.choice(wrong_opts)
        confidence    = random.randint(40, 60)
        certainty     = "غير متأكد"

    friend_letter = chr(65 + friend_answer)

    await cancel_game_timer(session_id)
    start_game_timer(
        session_id, callback.message.chat.id,
        callback.message.message_id, "millionaire", state
    )
    await callback.answer(
        f"📞 صديقك يقول:\n\n"
        f"أعتقد أن الإجابة هي ➡️ {friend_letter}\n"
        f"نسبة ثقته: {confidence}%\n"
        f"({certainty})",
        show_alert=True
    )


# ─────────────────────────────────────────────
# مساعدة استطلاع الجمهور
# ─────────────────────────────────────────────

async def millionaire_audience(callback: CallbackQuery, state: FSMContext):
    session_id = f"{callback.from_user.id}_{callback.message.chat.id}"

    if not verify_game_session(session_id, callback.from_user.id):
        await callback.answer("❌ هذه ليست لعبتك", show_alert=True)
        return

    session = game_sessions.get(session_id)
    if not session:
        await callback.answer("❌ انتهت الجلسة، ابدأ لعبة جديدة", show_alert=True)
        return

    if "audience" in session["used_lifelines"]:
        await callback.answer("❌ لقد استخدمت هذه المساعدة مسبقاً", show_alert=True)
        return

    question = session.get("current_question")
    if not question:
        await callback.answer("❌ انتهت الجلسة، ابدأ لعبة جديدة", show_alert=True)
        return

    session["used_lifelines"].append("audience")
    correct_answer = question["answer"]
    removed        = session.get("removed_options", [])
    active         = [i for i in range(4) if i not in removed]

    # توليد نسب واقعية
    pcts = {i: 0 for i in active}
    pcts[correct_answer] = random.randint(50, 78)
    remaining = 100 - pcts[correct_answer]
    others    = [i for i in active if i != correct_answer]
    random.shuffle(others)
    for idx, opt in enumerate(others):
        if idx == len(others) - 1:
            pcts[opt] = remaining
        else:
            share      = random.randint(0, remaining)
            pcts[opt]  = share
            remaining -= share

    bars  = {0: "▓", 25: "▓▓", 50: "▓▓▓", 75: "▓▓▓▓"}
    lines = ["👥 استطلاع الجمهور:\n"]
    for i in range(4):
        if i not in active:
            continue
        ltr   = chr(65 + i)
        pct   = pcts[i]
        bar   = "█" * (pct // 10)
        lines.append(f"{ltr}: {bar} {pct}%")

    await cancel_game_timer(session_id)
    start_game_timer(
        session_id, callback.message.chat.id,
        callback.message.message_id, "millionaire", state
    )
    await callback.answer("\n".join(lines), show_alert=True)


# ─────────────────────────────────────────────
# الانسحاب
# ─────────────────────────────────────────────

async def millionaire_walkaway(callback: CallbackQuery, state: FSMContext):
    session_id = f"{callback.from_user.id}_{callback.message.chat.id}"

    if not verify_game_session(session_id, callback.from_user.id):
        await callback.answer("❌ هذه ليست لعبتك", show_alert=True)
        return

    session = game_sessions.get(session_id)
    if not session:
        await callback.answer("❌ انتهت الجلسة، ابدأ لعبة جديدة", show_alert=True)
        return
    current_level = session.get("current_level", 0)

    # الجائزة التي يحملها = الجائزة المضمونة حتى الآن (نقطة أمان سابقة أو صفر)
    banked_prize = get_safe_haven_prize(current_level)

    await cancel_game_timer(session_id)
    await update_game_stats(
        callback.from_user.id, callback.message.chat.id, "millionaire", False
    )
    game_sessions.pop(session_id, None)
    await state.clear()

    user_id  = callback.from_user.id
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="جولة جديدة", callback_data="game_millionaire", style="primary")],
        [InlineKeyboardButton(text="القائمة", callback_data=f"main_menu_{user_id}", style="danger")]
    ])

    text = (
        f"💰 <b>انسحبت من اللعبة</b>\n"
        f"{E.CHART} وصلت للمستوى: <b>{current_level}/15</b>\n"
        f"💼 مبلغ الأمان المحفوظ: <b>{banked_prize}</b>\n\n"
        f"شكراً على اللعب {E.GAMEPAD}"
    )

    try:
        await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
    except Exception:
        pass
    await callback.answer("💰 تم الانسحاب بنجاح")


# ─────────────────────────────────────────────
# تسجيل الهاندلرز
# ─────────────────────────────────────────────

def register(dp):
    router.message.register(
        millionaire_command,
        F.text.in_(["مليون", "المليون", "من سيربح المليون"])
    )
    # callback واحد فقط — يُزيل التسجيل المكرر السابق
    router.callback_query.register(millionaire_command, F.data == "game_millionaire")
    router.callback_query.register(check_millionaire_answer, F.data.startswith("mill_ans_"))
    router.callback_query.register(millionaire_5050,     F.data == "mill_5050")
    router.callback_query.register(millionaire_phone,    F.data == "mill_phone")
    router.callback_query.register(millionaire_audience, F.data == "mill_audience")
    router.callback_query.register(millionaire_walkaway, F.data == "mill_walkaway")
    dp.include_router(router)
