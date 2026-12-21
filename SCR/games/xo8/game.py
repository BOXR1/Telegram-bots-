"""
لعبة إكس أو 8×8 للمجموعات
لوحة 8×8 — الفوز بـ 5 رموز متتالية (أفقياً أو عمودياً أو قطرياً)
"""

from __future__ import annotations
import asyncio
import hashlib
import logging
import time
from typing import Optional

from aiogram import Router, types, F
from aiogram.types import (
    InlineKeyboardButton, InlineKeyboardMarkup,
    CallbackQuery, Message,
)
from aiogram.fsm.context import FSMContext

from SCR.games.common import (
    check_subscription, check_bot_admin,
    is_group_chat, create_user_mention, create_subscription_keyboard,
    get_bot, get_bot_username, update_game_stats,
    cleanup_user_sessions, safe_edit_message,
)
from SCR.config import FORCE_CHANNEL
from SCR.games._phrases import win_line
from SCR.utils.emojis import E

logger = logging.getLogger(__name__)
router = Router()

# ═══════════════════════════════════════════
#  ثوابت اللعبة
# ═══════════════════════════════════════════
SIZE         = 8          # أبعاد اللوحة (8×8)
WIN          = 5          # رموز متتالية للفوز
EMPTY        = "⬜"       # خانة فارغة
X_SYM        = "❌"
O_SYM        = "⭕"
LOBBY_TIMEOUT = 45        # ثانية: انتظار اللاعب الثاني
TURN_TIMEOUT  = 60        # ثانية: انتظار الدور

# غرف اللعبة النشطة  {room_id → dict}
xo8_rooms: dict = {}


# ═══════════════════════════════════════════
#  منطق اللوحة
# ═══════════════════════════════════════════

def _check_winner(board: list, last_pos: int, symbol: str) -> bool:
    """هل اللاعب الذي وضع last_pos فاز؟ (5 متتالية)"""
    row, col = divmod(last_pos, SIZE)
    for dr, dc in ((1, 0), (0, 1), (1, 1), (1, -1)):
        count = 1
        for sign in (1, -1):
            rr, cc = row + dr * sign, col + dc * sign
            while 0 <= rr < SIZE and 0 <= cc < SIZE and board[rr * SIZE + cc] == symbol:
                count += 1
                rr += dr * sign
                cc += dc * sign
        if count >= WIN:
            return True
    return False


def _check_draw(board: list) -> bool:
    return EMPTY not in board


def _make_sid(room_id: str) -> str:
    """معرّف قصير (8 حروف hex) لاستخدامه في callback_data"""
    return hashlib.md5(room_id.encode()).hexdigest()[:8]


def _find_room(sid: str) -> Optional[str]:
    """ابحث عن room_id من خلال sid"""
    for rid, r in xo8_rooms.items():
        if r.get("sid") == sid:
            return rid
    return None


# ═══════════════════════════════════════════
#  بناء لوحات المفاتيح
# ═══════════════════════════════════════════

def _kbd_lobby(sid: str) -> InlineKeyboardMarkup:
    """زر الانضمام فقط (قبل بدء اللعبة)"""
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="⭕ انضم للعبة",
            callback_data=f"xo8g_{sid}_join",
            style="primary",
        )
    ]])


def _kbd_playing(sid: str, board: list) -> InlineKeyboardMarkup:
    """لوحة اللعب الكاملة — كل الأزرار زرقاء + زر استسلام"""
    rows = []
    for r in range(SIZE):
        row_btns = []
        for c in range(SIZE):
            pos = r * SIZE + c
            row_btns.append(InlineKeyboardButton(
                text=board[pos],
                callback_data=f"xo8g_{sid}_{pos}",
                style="primary",
            ))
        rows.append(row_btns)
    rows.append([
        InlineKeyboardButton(
            text="🏳️ استسلام",
            callback_data=f"xo8g_{sid}_resign",
            style="danger",
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _kbd_finished(sid: str, board: list, winner_sym: str | None = None) -> InlineKeyboardMarkup:
    """
    اللوحة النهائية — الرموز ❌⭕ تبقى كما هي لكن لون الزر يتغير:
    • خانات الفائز  → أخضر (success)
    • خانات الخاسر  → أحمر  (danger)
    • خانات فارغة   → أزرق  (primary)
    • تعادل / بدون فائز → كل الأزرار زرقاء
    """
    loser_sym = None
    if winner_sym:
        loser_sym = O_SYM if winner_sym == X_SYM else X_SYM

    rows = []
    for r in range(SIZE):
        row_btns = []
        for c in range(SIZE):
            pos  = r * SIZE + c
            cell = board[pos]
            if winner_sym and cell == winner_sym:
                style = "success"   # أخضر
            elif loser_sym and cell == loser_sym:
                style = "danger"    # أحمر
            else:
                style = "primary"   # أزرق (فارغة أو تعادل)
            row_btns.append(InlineKeyboardButton(
                text=cell,
                callback_data=f"xo8g_{sid}_done",
                style=style,
            ))
        rows.append(row_btns)
    rows.append([
        InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_xo8", style="primary"),
        InlineKeyboardButton(text="🏠 القائمة",    callback_data="main_menu",  style="danger"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ═══════════════════════════════════════════
#  نصوص الرسائل
# ═══════════════════════════════════════════

def _text_lobby(p1_mention: str) -> str:
    return (
        f"❎ <b>إكس أو 8×8</b>\n\n"
        f"{E.GAMEPAD} {p1_mention} <b>يريد اللعب</b>\n"
        f"👥 <i>في انتظار لاعب ثانٍ...</i>\n\n"
        f"<blockquote>كوّن {WIN} رموز متتالية قبل خصمك وانتزع الفوز ❎</blockquote>"
    )


def _text_playing(p1_mention: str, p2_mention: str, turn_mention: str) -> str:
    return (
        f"❎ <b>إكس أو 8×8</b>\n\n"
        f"❌ {p1_mention}\n"
        f"⭕ {p2_mention}\n\n"
        f"{E.REFRESH} الدور: <b>{turn_mention}</b>"
    )


def _text_winner(p1_mention: str, p2_mention: str, winner_mention: str, extra: str = "") -> str:
    base = (
        f"❎ <b>إكس أو 8×8</b>\n\n"
        f"❌ {p1_mention}  •  ⭕ {p2_mention}\n"
        f"━━━━━━━━━━━━━━━\n\n"
    )
    if extra:
        base += f"{extra}\n"
    base += (
        f"🏆 الفائز: {winner_mention}\n\n"
        f"<blockquote>{win_line(winner_mention)}</blockquote>"
    )
    return base


def _text_draw(p1_mention: str, p2_mention: str) -> str:
    return (
        f"❎ <b>إكس أو 8×8</b>\n\n"
        f"❌ {p1_mention}  •  ⭕ {p2_mention}\n"
        f"━━━━━━━━━━━━━━━\n\n"
        f"🤝 <b>تعادل! امتلأت اللوحة بدون فائز.</b>"
    )


def _text_timeout(winner_mention: str, p1_mention: str, p2_mention: str) -> str:
    return (
        f"❎ <b>إكس أو 8×8</b>\n\n"
        f"❌ {p1_mention}  •  ⭕ {p2_mention}\n"
        f"━━━━━━━━━━━━━━━\n\n"
        f"⏰ <b>انتهى وقت الدور!</b>\n"
        f"🏆 الفائز: {winner_mention}\n\n"
        f"<blockquote>الانسحاب في وقته حكمة 💪</blockquote>"
    )


# ═══════════════════════════════════════════
#  المؤقتات
# ═══════════════════════════════════════════

async def _lobby_timeout_handler(room_id: str):
    room = xo8_rooms.get(room_id)
    deadline = (room or {}).get("lobby_deadline", time.time() + LOBBY_TIMEOUT)
    await asyncio.sleep(max(0, deadline - time.time()))
    if room_id not in xo8_rooms:
        return
    room = xo8_rooms.pop(room_id, None)
    if not room:
        return
    try:
        bot = get_bot()
        await bot.edit_message_text(
            chat_id=room["chat_id"],
            message_id=room["message_id"],
            text=(
                "❎ <b>إكس أو 8×8</b>\n\n"
                "⏱️ <b>انتهى وقت الانتظار</b>\n"
                "لم ينضم أحد للعبة..."
            ),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_xo8", style="primary"),
                InlineKeyboardButton(text="🏠 القائمة",    callback_data="main_menu",  style="danger"),
            ]]),
            parse_mode="HTML",
        )
    except Exception:
        pass


async def _turn_timeout_handler(room_id: str):
    room = xo8_rooms.get(room_id)
    deadline = (room or {}).get("turn_deadline", time.time() + TURN_TIMEOUT)
    await asyncio.sleep(max(0, deadline - time.time()))
    if room_id not in xo8_rooms:
        return
    room = xo8_rooms.pop(room_id, None)
    if not room:
        return

    cur = room["current_turn"]
    if cur == room["player1"]:
        winner_id, winner_name = room["player2"], room["player2_name"]
        loser_id = room["player1"]
    else:
        winner_id, winner_name = room["player1"], room["player1_name"]
        loser_id = room["player2"]

    await update_game_stats(winner_id, room["chat_id"], "xo8", True)
    await update_game_stats(loser_id,  room["chat_id"], "xo8", False)

    p1 = create_user_mention(room["player1_name"], room["player1"])
    p2 = create_user_mention(room["player2_name"], room["player2"])
    winner_mention = create_user_mention(winner_name, winner_id)

    winner_sym = X_SYM if winner_id == room["player1"] else O_SYM

    try:
        bot = get_bot()
        await bot.edit_message_text(
            chat_id=room["chat_id"],
            message_id=room["message_id"],
            text=_text_timeout(winner_mention, p1, p2),
            reply_markup=_kbd_finished(room["sid"], room["board"], winner_sym),
            parse_mode="HTML",
        )
    except Exception:
        pass


async def cancel_room_timer(room_id: str):
    if room_id not in xo8_rooms:
        return
    room = xo8_rooms[room_id]
    for key in ("lobby_timer", "turn_timer"):
        task = room.get(key)
        if task and not task.done():
            task.cancel()
        room[key] = None


def _start_lobby_timer(room_id: str, preserve_deadline: bool = False):
    if room_id in xo8_rooms and not preserve_deadline:
        xo8_rooms[room_id]["lobby_deadline"] = time.time() + LOBBY_TIMEOUT
    task = asyncio.create_task(_lobby_timeout_handler(room_id))
    if room_id in xo8_rooms:
        xo8_rooms[room_id]["lobby_timer"] = task


def _start_turn_timer(room_id: str, preserve_deadline: bool = False):
    if room_id in xo8_rooms and not preserve_deadline:
        xo8_rooms[room_id]["turn_deadline"] = time.time() + TURN_TIMEOUT
    task = asyncio.create_task(_turn_timeout_handler(room_id))
    if room_id in xo8_rooms:
        xo8_rooms[room_id]["turn_timer"] = task


# ═══════════════════════════════════════════
#  معالج بدء اللعبة (أمر نصي أو callback)
# ═══════════════════════════════════════════

async def xo8_command(event, state: FSMContext, user_id: int = None):
    """يُطلَق عند كتابة الأمر في المجموعة أو الضغط على زر game_xo8"""
    is_cb = isinstance(event, CallbackQuery)
    message: Message = event.message if is_cb else event
    user = event.from_user
    uid = user_id or user.id

    # ─── خاص: أخبر بأن اللعبة مجموعات فقط ───
    if not is_group_chat(message.chat.id, uid):
        bot_username = await get_bot_username()
        text = (
            "❎ <b>إكس أو 8×8</b>\n\n"
            "لوحة ضخمة 8×8 — كوّن <b>5 رموز متتالية</b> قبل خصمك!\n\n"
            "<b>📍 طريقة اللعب:</b>\n"
            "أضف البوت لمجموعتك واكتب:\n"
            "<code>اكس او 8</code>\n\n"
            "اللعبة مجموعات فقط ✔️"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(
                text="➕ أضف البوت لمجموعة",
                url=f"https://t.me/{bot_username}?startgroup=true",
                style="primary",
            )],
            [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")],
        ])
        if is_cb:
            try:    await message.edit_text(text, reply_markup=kb, parse_mode="HTML")
            except Exception: await message.answer(text, reply_markup=kb, parse_mode="HTML")
            await event.answer()
        else:
            await message.answer(text, reply_markup=kb, parse_mode="HTML")
        return

    # ─── تحقق: البوت مشرف ───
    if not await check_bot_admin(message.chat.id):
        msg = "يجب رفع البوت مشرفاً في المجموعة أولاً"
        if is_cb: await event.answer(msg, show_alert=True)
        else:      await message.answer(msg)
        return

    # ─── تحقق: اشتراك ───
    if not await check_subscription(uid):
        user_mention = create_user_mention(user.first_name, uid)
        text = (
            f"{E.LOCK} {user_mention}\n\n"
            f"اشترك في القناة لاستخدام البوت:\n"
            f"{E.MEGAPHONE} {FORCE_CHANNEL}\n\n"
            "ثم اضغط «تحقق من الاشتراك»"
        )
        if is_cb:
            try: await message.edit_text(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
            except Exception: pass
            await event.answer()
        else:
            await message.answer(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
        return

    # ─── تنظيف الجلسات القديمة ───
    await cleanup_user_sessions(uid, message.chat.id)

    # ─── إنشاء الغرفة ───
    room_id = f"xo8_{uid}_{int(time.time())}"
    sid     = _make_sid(room_id)
    xo8_rooms[room_id] = {
        "player1":      uid,
        "player1_name": user.first_name,
        "player2":      None,
        "player2_name": None,
        "board":        [EMPTY] * (SIZE * SIZE),
        "current_turn": uid,
        "chat_id":      message.chat.id,
        "message_id":   None,
        "lobby_timer":  None,
        "turn_timer":   None,
        "sid":          sid,
    }

    p1_mention = create_user_mention(user.first_name, uid)
    text = _text_lobby(p1_mention)
    kb   = _kbd_lobby(sid)

    if is_cb:
        try:    await message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        except Exception: pass
        await event.answer()
        if room_id in xo8_rooms:
            xo8_rooms[room_id]["message_id"] = message.message_id
    else:
        sent = await message.answer(text, reply_markup=kb, parse_mode="HTML")
        if room_id in xo8_rooms:
            xo8_rooms[room_id]["message_id"] = sent.message_id

    if room_id in xo8_rooms:
        _start_lobby_timer(room_id)


# ═══════════════════════════════════════════
#  معالج جميع أزرار xo8g_
# ═══════════════════════════════════════════

async def _xo8_callback(callback: CallbackQuery, state: FSMContext):
    """
    يعالج كل callback_data التي تبدأ بـ xo8g_
    الصيغة: xo8g_{sid}_{action}
      action = join | resign | done | <رقم الموضع 0-63>
    """
    parts = callback.data.split("_")
    # ["xo8g", "<sid>", "<action>"]
    if len(parts) < 3:
        await callback.answer()
        return

    sid    = parts[1]
    action = parts[2]
    user   = callback.from_user

    # ── زر لوحة منتهية (no-op) ─────────────────────
    if action == "done":
        await callback.answer("اللعبة انتهت ✅")
        return

    # ── انضمام ─────────────────────────────────────
    if action == "join":
        room_id = _find_room(sid)
        if not room_id:
            await callback.answer("اللعبة غير موجودة أو انتهت", show_alert=True)
            return

        room = xo8_rooms[room_id]

        if user.id == room["player1"]:
            await callback.answer("لا يمكنك اللعب مع نفسك 😄", show_alert=True)
            return
        if room["player2"] is not None:
            await callback.answer("اللعبة مكتملة بالفعل", show_alert=True)
            return
        if not await check_subscription(user.id):
            await callback.answer(
                f"يجب الاشتراك في {FORCE_CHANNEL} أولاً",
                show_alert=True,
            )
            return

        room["player2"]      = user.id
        room["player2_name"] = user.first_name
        await cancel_room_timer(room_id)
        await callback.answer("✅ انضممت للعبة!")

        p1 = create_user_mention(room["player1_name"], room["player1"])
        p2 = create_user_mention(room["player2_name"], room["player2"])
        turn_p = p1  # اللاعب الأول يبدأ

        try:
            await callback.message.edit_text(
                _text_playing(p1, p2, turn_p),
                reply_markup=_kbd_playing(sid, room["board"]),
                parse_mode="HTML",
            )
            room["message_id"] = callback.message.message_id
        except Exception:
            pass

        _start_turn_timer(room_id)
        return

    # ── استسلام ────────────────────────────────────
    if action == "resign":
        room_id = _find_room(sid)
        if not room_id:
            await callback.answer("اللعبة غير موجودة", show_alert=True)
            return

        room = xo8_rooms[room_id]
        if user.id not in (room["player1"], room["player2"]):
            await callback.answer("🚫 أنت لست لاعباً في هذه المباراة", show_alert=True)
            return

        winner_id   = room["player2"] if user.id == room["player1"] else room["player1"]
        winner_name = room["player2_name"] if user.id == room["player1"] else room["player1_name"]
        await cancel_room_timer(room_id)

        await update_game_stats(winner_id, room["chat_id"], "xo8", True)
        await update_game_stats(user.id,   room["chat_id"], "xo8", False)

        p1            = create_user_mention(room["player1_name"], room["player1"])
        p2            = create_user_mention(room["player2_name"], room["player2"])
        winner_m      = create_user_mention(winner_name, winner_id)
        resigner_m    = create_user_mention(user.first_name, user.id)
        board        = room["board"]
        chat_id      = room["chat_id"]
        msg_id       = room["message_id"]
        winner_sym_r = X_SYM if winner_id == room["player1"] else O_SYM

        xo8_rooms.pop(room_id, None)
        await callback.answer("🏳️ استسلمت")

        try:
            bot = get_bot()
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=msg_id,
                text=_text_winner(p1, p2, winner_m, extra=f"🏳️ {resigner_m} استسلم"),
                reply_markup=_kbd_finished(sid, board, winner_sym_r),
                parse_mode="HTML",
            )
        except Exception:
            pass
        return

    # ── حركة (رقم موضع) ────────────────────────────
    try:
        pos = int(action)
    except ValueError:
        await callback.answer()
        return

    room_id = _find_room(sid)
    if not room_id:
        await callback.answer("اللعبة غير موجودة", show_alert=True)
        return

    room    = xo8_rooms[room_id]
    board   = room["board"]
    chat_id = room["chat_id"]
    msg_id  = room["message_id"]

    if user.id not in (room["player1"], room["player2"]):
        await callback.answer("🚫 أنت لست لاعباً في هذه المباراة", show_alert=True)
        return
    if user.id != room["current_turn"]:
        await callback.answer("⏳ ليس دورك", show_alert=True)
        return
    if pos < 0 or pos >= SIZE * SIZE:
        await callback.answer("خانة غير صحيحة", show_alert=True)
        return
    if board[pos] != EMPTY:
        await callback.answer("🚫 هذه الخانة محجوزة", show_alert=True)
        return

    # ضع الرمز (تحقق أن الغرفة لم تُغلَق من مؤقت الدور في آن واحد)
    symbol     = X_SYM if user.id == room["player1"] else O_SYM
    board[pos] = symbol
    await cancel_room_timer(room_id)
    # guard: إذا أزال المؤقت الغرفة قبل الإلغاء
    if room_id not in xo8_rooms:
        await callback.answer("اللعبة انتهت للتو ⏰")
        return

    p1 = create_user_mention(room["player1_name"], room["player1"])
    p2 = create_user_mention(room["player2_name"], room["player2"])

    # ── فوز؟ ──
    if _check_winner(board, pos, symbol):
        winner_mention = create_user_mention(user.first_name, user.id)
        loser_id       = room["player2"] if user.id == room["player1"] else room["player1"]

        await update_game_stats(user.id,  chat_id, "xo8", True)
        await update_game_stats(loser_id, chat_id, "xo8", False)

        xo8_rooms.pop(room_id, None)
        await callback.answer("🏆 فزت!")

        try:
            await callback.message.react([types.ReactionTypeEmoji(emoji="🎉")])
        except Exception:
            pass

        try:
            bot = get_bot()
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=msg_id,
                text=_text_winner(p1, p2, winner_mention),
                reply_markup=_kbd_finished(sid, board, symbol),
                parse_mode="HTML",
            )
        except Exception:
            pass
        return

    # ── تعادل؟ ──
    if _check_draw(board):
        xo8_rooms.pop(room_id, None)
        await callback.answer("🤝 تعادل!")

        try:
            bot = get_bot()
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=msg_id,
                text=_text_draw(p1, p2),
                reply_markup=_kbd_finished(sid, board),
                parse_mode="HTML",
            )
        except Exception:
            pass
        return

    # ── استمرار ──
    room["current_turn"] = (
        room["player2"] if user.id == room["player1"] else room["player1"]
    )
    next_name    = (
        room["player1_name"] if room["current_turn"] == room["player1"]
        else room["player2_name"]
    )
    next_mention = create_user_mention(next_name, room["current_turn"])

    try:
        await callback.answer("✅ تم")
    except Exception:
        pass

    try:
        bot = get_bot()
        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=msg_id,
            text=_text_playing(p1, p2, next_mention),
            reply_markup=_kbd_playing(sid, board),
            parse_mode="HTML",
        )
    except Exception:
        pass

    _start_turn_timer(room_id)


# ═══════════════════════════════════════════
#  تسجيل الـ Handlers
# ═══════════════════════════════════════════

async def _game_xo8_menu_callback(callback: CallbackQuery, state: FSMContext):
    """معالج زر game_xo8 من القائمة أو زر جولة جديدة"""
    await xo8_command(callback, state)


def register(dp):
    # كل أزرار xo8g_ في معالج واحد
    router.callback_query.register(_xo8_callback, F.data.startswith("xo8g_"))
    # زر game_xo8 من القائمة / جولة جديدة
    router.callback_query.register(_game_xo8_menu_callback, F.data == "game_xo8")
    dp.include_router(router)
