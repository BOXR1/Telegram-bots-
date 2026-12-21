from __future__ import annotations
import asyncio
import logging
import time
import html
import random
from typing import Dict, Any, Optional
from aiogram import Bot, Dispatcher, types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext

from SCR.config import FORCE_CHANNEL, CHANNEL_ID, GAME_TIMEOUTS, OWNER_ID
from SCR.database import update_game_stats, mark_user_blocked
from aiogram.exceptions import TelegramForbiddenError
from SCR.utils.emojis import E
from SCR.utils.cache import (
    subscription_cache as _subscription_cache,
    admin_cache as _admin_cache,
    private_access_cache as _private_access_cache,
    cleanup_all_caches,
)


def cleanup_caches():
    cleanup_all_caches()

def _is_real_block_error(e: Exception) -> bool:
    """يميّز بين حظر حقيقي وعدم بدء المحادثة.

    TelegramForbiddenError له حالتان:
    - "bot was blocked by the user"         ← حظر حقيقي ✅
    - "bot can't initiate conversation"     ← لم يبدأ البوت في الخاص قط ❌
    - "user is deactivated"                 ← حساب محذوف ❌
    فقط الأولى تُعدّ حظراً حقيقياً يستحق وضع العلامة.
    """
    msg = str(e).lower()
    return "blocked by the user" in msg


async def check_private_chat_access(user_id: int, chat_id: int = None) -> bool:
    """التحقق مما إذا كان المستخدم قد حظر البوت في الخاص.

    سياسة آمنة لتفادي إنذارات حظر كاذبة:
    - إذا تم التحقق إيجابياً → كاش True لمدة TTL الافتراضية.
    - إذا رجع TelegramForbiddenError بسبب حظر حقيقي → is_blocked=True وكاش False لـ60 ثانية.
    - إذا رجع TelegramForbiddenError لأن المستخدم لم يبدأ البوت قط → لا نضع علامة حظر،
      نعيد False فقط (لا يمكن مراسلته في الخاص).
    - أي خطأ عابر آخر (شبكة/تايم آوت/تيليجرام مزدحم) → نعتبره وصولاً متاحاً ولا نحفظ شيئاً
      حتى لا نُظهر للمستخدم رسالة «أنت حاظر للبوت» وهو لم يحظر فعلاً.
    """
    if chat_id and chat_id == user_id:
        return True

    cached = _private_access_cache.get(user_id)
    if cached is not None:
        return cached

    try:
        bot = get_bot()
        await bot.send_chat_action(chat_id=user_id, action="typing")
    except TelegramForbiddenError as e:
        if _is_real_block_error(e):
            await mark_user_blocked(user_id, True)
        _private_access_cache.set(user_id, False, ttl=60)
        return False
    except Exception as e:
        logging.debug(f"check_private_chat_access transient error for {user_id}: {e}")
        return True

    try:
        await mark_user_blocked(user_id, False)
    except Exception:
        pass
    _private_access_cache.set(user_id, True)
    return True

async def send_private_block_required(callback_or_message, user_mention: str = None):
    bot_username = await get_bot_username()
    text = (
        f"{user_mention or ''}\n"
        f"شغّل البوت في الخاص أولاً لتتمكن من استخدامه هنا"
    )

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="فتح المحادثة الخاصة", url=f"https://t.me/{bot_username}?start=start", style="primary")]
    ])
    
    if isinstance(callback_or_message, CallbackQuery):
        await callback_or_message.message.answer(text, reply_markup=keyboard, parse_mode="HTML")
        await callback_or_message.answer()
    else:
        await callback_or_message.answer(text, reply_markup=keyboard, parse_mode="HTML")


async def send_subscription_required(callback: CallbackQuery):
    """يعالج حالة عدم الاشتراك عند الضغط على زر (مثل الانضمام للعبة):
    • يرد على الكولباك بتنبيه نصي بسيط (بدون HTML لأن نوافذ show_alert لا تدعمها).
    • يرسل رسالة فعلية في المحادثة تمنشن المستخدم باسمه، وتشرح له خطوات الاشتراك
      (الاشتراك بالقناة، فتح خاص البوت، ثم التحقق) مع أزرار لكل خطوة."""
    try:
        await callback.answer(
            "🔒 يجب الاشتراك في القناة الإجبارية أولاً للانضمام للعبة",
            show_alert=True
        )
    except Exception:
        pass

    user = callback.from_user
    mention = create_user_mention(user.first_name, user.id)
    text = (
        f"{E.LOCK} {mention}\n\n"
        f"لا يمكنك الانضمام للعبة قبل الاشتراك في القناة الإجبارية.\n"
        f"اتبع الخطوات التالية:\n\n"
        f"1️⃣ اشترك في القناة: {E.MEGAPHONE} {FORCE_CHANNEL}\n"
        f"2️⃣ افتح البوت في الخاص\n"
        f"3️⃣ اضغط «تحقق من الاشتراك»"
    )

    _ch = FORCE_CHANNEL.strip()
    if _ch.startswith("https://t.me/") or _ch.startswith("http://t.me/"):
        channel_url = _ch.split("?")[0]
    elif _ch.startswith("t.me/"):
        channel_url = f"https://{_ch}"
    else:
        channel_url = f"https://t.me/{_ch.lstrip('@')}"

    bot_username = await get_bot_username()
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 اشترك في القناة", url=channel_url, style="success")],
        [InlineKeyboardButton(text="💬 افتح البوت في الخاص", url=f"https://t.me/{bot_username}?start=start", style="primary")],
        [InlineKeyboardButton(text="✅ تحقق من الاشتراك", callback_data="check_sub", style="success")]
    ])

    try:
        await callback.message.answer(text, reply_markup=keyboard)
    except Exception as e:
        logging.error(f"خطأ في إرسال رسالة الاشتراك: {e}")


game_sessions: Dict[str, Any] = {}
used_questions: Dict[str, list] = {}
_MAX_USED_QUESTIONS = 500  # حد أقصى لعدد المفاتيح في used_questions


def track_used_question(session_id: str, question_id):
    """تتبع الأسئلة المستخدمة مع حماية من تضخم الذاكرة"""
    if session_id not in used_questions:
        if len(used_questions) >= _MAX_USED_QUESTIONS:
            # حذف أقدم إدخال عند الامتلاء
            oldest_key = next(iter(used_questions))
            del used_questions[oldest_key]
        used_questions[session_id] = []
    used_questions[session_id].append(question_id)

_bot: Optional[Bot] = None
_dp: Optional[Dispatcher] = None
_bot_username: Optional[str] = None


def init_common(bot: Bot, dp: Dispatcher):
    global _bot, _dp
    _bot = bot
    _dp = dp


def get_bot() -> Bot:
    if _bot is None:
        raise RuntimeError("Bot not initialized. Call init_common first.")
    return _bot


def get_dp() -> Dispatcher:
    if _dp is None:
        raise RuntimeError("Dispatcher not initialized. Call init_common first.")
    return _dp


async def get_bot_username() -> str:
    global _bot_username
    if _bot_username is None:
        bot = get_bot()
        info = await bot.get_me()
        _bot_username = info.username
    return _bot_username


async def _is_force_sub_active() -> bool:
    """يقرأ حالة الاشتراك الإجباري: DB أولاً ثم config.py."""
    try:
        from SCR.database.force_sub import get_force_sub_enabled
        db_val = await get_force_sub_enabled()
        if db_val is not None:
            return db_val
    except Exception:
        pass
    from SCR.config import FORCE_SUB_ENABLED
    return FORCE_SUB_ENABLED


async def check_subscription(user_id: int) -> bool:
    if not await _is_force_sub_active():
        return True

    if user_id == OWNER_ID:
        return True

    cached = _subscription_cache.get(user_id)
    if cached is not None:
        return cached

    try:
        bot = get_bot()
        member = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        result = member.status in ["member", "administrator", "creator"]
        _subscription_cache.set(user_id, result)
        return result
    except Exception as e:
        logging.error(f"خطأ في التحقق من الاشتراك: {e}")
        return True


async def check_bot_admin(chat_id: int) -> bool:
    cached = _admin_cache.get(chat_id)
    if cached is not None:
        return cached

    try:
        bot = get_bot()
        bot_member = await bot.get_chat_member(chat_id=chat_id, user_id=bot.id)
        result = bot_member.status in ["administrator", "creator"]
        _admin_cache.set(chat_id, result)
        return result
    except Exception as e:
        logging.error(f"خطأ في التحقق من صلاحيات البوت: {e}")
        return True

from SCR.utils.helpers import is_group_chat  # noqa: F401  - re-export موحّد


def create_user_mention(name: str | None, user_id: int) -> str:
    if name is None:
        name = "User"
    # Remove zero-width spaces or special characters that might be in the name
    clean_name = name.replace("\u200b", "").replace("\u3164", "").strip()
    if not clean_name:
        clean_name = "User"
    safe_name = html.escape(clean_name)
    return f'<a href="tg://user?id={user_id}">{safe_name}</a>'


def create_subscription_keyboard():
    # استخرج اسم القناة من FORCE_CHANNEL
    # يدعم الصيغ: @channel | channel | t.me/channel | https://t.me/channel
    _ch = FORCE_CHANNEL.strip()
    if _ch.startswith("https://t.me/") or _ch.startswith("http://t.me/"):
        channel_url = _ch.split("?")[0]  # أزل أي query string
    elif _ch.startswith("t.me/"):
        channel_url = f"https://{_ch}"
    else:
        _ch = _ch.lstrip("@")
        channel_url = f"https://t.me/{_ch}"
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 اشترك في القناة", url=channel_url, style="success")],
        [InlineKeyboardButton(text="✅ تحقق من الاشتراك", callback_data="check_sub", style="success")]
    ])
    return keyboard


def verify_game_session(session_id: str, user_id: int) -> bool:
    if session_id not in game_sessions:
        return False
    session = game_sessions[session_id]
    if "player_id" in session and session["player_id"] != user_id:
        return False
    return True


async def cancel_game_timer(session_id: str):
    if session_id in game_sessions:
        session = game_sessions[session_id]
        if "timer_task" in session and session["timer_task"] is not None:
            if not session["timer_task"].done():
                session["timer_task"].cancel()
            session["timer_task"] = None


async def cleanup_user_sessions(user_id: int, chat_id: int, message_id: int = None):
    """إلغاء جميع الجلسات والمؤقتات القديمة للمستخدم"""
    # 1. تنظيف جلسات الألعاب الفردية
    sessions_to_remove = []
    for sid, session in list(game_sessions.items()):
        if session.get("player_id") == user_id:
            if "timer_task" in session and session["timer_task"] is not None:
                if not session["timer_task"].done():
                    session["timer_task"].cancel()
            sessions_to_remove.append(sid)

    for sid in sessions_to_remove:
        game_sessions.pop(sid, None)

    # 2. تنظيف غرف الألعاب الجماعية
    try:
        from SCR.games.tictactoe.game import tictactoe_rooms, cancel_room_timer as cancel_ttt
        ttt_to_del = [rid for rid, r in list(tictactoe_rooms.items())
                      if r.get("player1") == user_id or r.get("player2") == user_id]
        for rid in ttt_to_del:
            try: await cancel_ttt(rid)
            except Exception: pass
            tictactoe_rooms.pop(rid, None)
    except Exception as e:
        logging.warning(f"cleanup tictactoe error: {e}")

    try:
        from SCR.games.rps.game import rps_rooms, cancel_room_timer as cancel_rps
        rps_to_del = [rid for rid, r in list(rps_rooms.items())
                      if r.get("player1") == user_id or r.get("player2") == user_id]
        for rid in rps_to_del:
            try: await cancel_rps(rid)
            except Exception: pass
            rps_rooms.pop(rid, None)
    except Exception as e:
        logging.warning(f"cleanup rps error: {e}")

    try:
        from SCR.games.mahabis.game import mahabis_rooms, cancel_room_timer as cancel_mhb
        mhb_to_del = [rid for rid, r in list(mahabis_rooms.items())
                      if r.get("creator") == user_id or r.get("player2") == user_id]
        for rid in mhb_to_del:
            try: await cancel_mhb(rid)
            except Exception: pass
            mahabis_rooms.pop(rid, None)
    except Exception as e:
        logging.warning(f"cleanup mahabis error: {e}")

    try:
        from SCR.games.checkers.game import checkers_rooms, cancel_room_timer as cancel_chk
        chk_to_del = [rid for rid, r in list(checkers_rooms.items())
                      if r.get("player1") == user_id or r.get("player2") == user_id]
        for rid in chk_to_del:
            try: await cancel_chk(rid)
            except Exception: pass
            checkers_rooms.pop(rid, None)
    except Exception as e:
        logging.warning(f"cleanup checkers error: {e}")

    try:
        from SCR.games.connectfour.game import connectfour_rooms, cancel_room_timer as cancel_c4
        c4_to_del = [
            rid for rid, r in list(connectfour_rooms.items())
            if r.get("player1") == user_id or r.get("player2") == user_id
        ]
        for rid in c4_to_del:
            try:
                await cancel_c4(rid)
            except Exception:
                pass
            connectfour_rooms.pop(rid, None)
    except Exception as e:
        logging.warning(f"cleanup connectfour error: {e}")

    try:
        from SCR.games.xo8.game import xo8_rooms, cancel_room_timer as cancel_xo8
        xo8_to_del = [rid for rid, r in list(xo8_rooms.items())
                      if r.get("player1") == user_id or r.get("player2") == user_id]
        for rid in xo8_to_del:
            try: await cancel_xo8(rid)
            except Exception: pass
            xo8_rooms.pop(rid, None)
    except Exception as e:
        logging.warning(f"cleanup xo8 error: {e}")

    # تنظيف غرف المبارزة
    try:
        from SCR.games.duel.game import duel_manager
        duel_to_del = [
            rid for rid, r in list(duel_manager.rooms.items())
            if r.creator.user_id == user_id
            or (r.opponent and r.opponent.user_id == user_id)
        ]
        for rid in duel_to_del:
            try: duel_manager.remove_room(rid)
            except Exception: pass
    except Exception as e:
        logging.warning(f"cleanup duel error: {e}")

    # تنظيف غرف الرسم السريع الجماعي
    try:
        from SCR.games.quickdraw.game import quickdraw_rooms
        qd_to_del = [rid for rid, r in list(quickdraw_rooms.items())
                     if r.get("player1") == user_id or r.get("player2") == user_id]
        for rid in qd_to_del:
            timer = quickdraw_rooms[rid].get("timeout_task")
            if timer and not timer.done():
                timer.cancel()
            quickdraw_rooms.pop(rid, None)
    except Exception as e:
        logging.warning(f"cleanup quickdraw error: {e}")

    # تنظيف ألعاب اللي برا السالفة
    try:
        from SCR.games.spy.game import spy_manager
        spy_to_del = [gid for gid, g in list(spy_manager.games.items())
                      if user_id in getattr(g, "players", {})]
        for gid in spy_to_del:
            spy_manager.games.pop(gid, None)
    except Exception as e:
        logging.warning(f"cleanup spy error: {e}")

    # 3. إزالة من قوائم الانتظار (Matchmaking)
    try:
        from SCR.games.matchmaking_manager import matchmaking_manager
        if matchmaking_manager.is_in_queue(user_id):
            matchmaking_manager.leave_queue(user_id)
    except Exception as e:
        logging.warning(f"cleanup matchmaking error: {e}")


async def cleanup_inactive_sessions():
    """تنظيف الجلسات غير النشطة + غرف الألعاب الجماعية المهجورة (يشتغل كل 5 دقائق)"""
    current_time = time.time()
    sessions_to_remove = []

    for sid, session in list(game_sessions.items()):
        start_time = session.get("start_time") or current_time
        if current_time - start_time > 600:  # أكثر من 10 دقائق
            timer = session.get("timer_task")
            if timer is not None and not timer.done():
                timer.cancel()
            sessions_to_remove.append(sid)

    for sid in sessions_to_remove:
        game_sessions.pop(sid, None)
        used_questions.pop(sid, None)  # تنظيف الأسئلة المرتبطة بالجلسة

    if sessions_to_remove:
        logging.info(f"تم تنظيف {len(sessions_to_remove)} جلسة غير نشطة")

    # ── تنظيف الغرف الجماعية المهجورة (RPS/TTT/Mahabis/Checkers/Quickdraw) ──
    abandoned = await _cleanup_abandoned_rooms(current_time)
    if abandoned:
        logging.info(f"تم تنظيف {abandoned} غرفة لعب جماعية مهجورة")


_ROOM_MAX_AGE = 1800  # 30 دقيقة كحدّ أقصى لأي غرفة لعب


def _room_age(room: dict, room_id: str, now: float) -> float:
    """يحسب عمر الغرفة بالاعتماد على أي حقل وقت متاح، أو من نهاية room_id."""
    ts = (room.get("created_at")
          or room.get("start_time")
          or room.get("round_start"))
    if not ts:
        # ID غالباً ينتهي بـ _<timestamp>
        try:
            ts = int(room_id.rsplit("_", 1)[-1])
        except Exception:
            ts = now
    try:
        return now - float(ts)
    except Exception:
        return 0.0


async def _cleanup_abandoned_rooms(now: float) -> int:
    """تنظيف الغرف المهجورة لكل الألعاب الجماعية. آمن ضد فشل أي وحدة منها."""
    total_removed = 0
    rooms_to_check = []

    # كل دالة (Lazy import) ترجع (الـ dict، اسم اللعبة، اسم تايمر اختياري)
    try:
        from SCR.games.rps.game import rps_rooms, cancel_room_timer as cancel_rps
        rooms_to_check.append((rps_rooms, "rps", cancel_rps))
    except Exception:
        pass
    try:
        from SCR.games.tictactoe.game import tictactoe_rooms, cancel_room_timer as cancel_ttt
        rooms_to_check.append((tictactoe_rooms, "tictactoe", cancel_ttt))
    except Exception:
        pass
    try:
        from SCR.games.mahabis.game import mahabis_rooms, cancel_room_timer as cancel_mhb
        rooms_to_check.append((mahabis_rooms, "mahabis", cancel_mhb))
    except Exception:
        pass
    try:
        from SCR.games.checkers.game import checkers_rooms, cancel_room_timer as cancel_chk
        rooms_to_check.append((checkers_rooms, "checkers", cancel_chk))
    except Exception:
        pass
    try:
        from SCR.games.xo8.game import xo8_rooms, cancel_room_timer as cancel_xo8
        rooms_to_check.append((xo8_rooms, "xo8", cancel_xo8))
    except Exception:
        pass
    try:
        from SCR.games.quickdraw.game import quickdraw_rooms
        rooms_to_check.append((quickdraw_rooms, "quickdraw", None))
    except Exception:
        pass

    for store, name, cancel_fn in rooms_to_check:
        try:
            stale = [rid for rid, r in list(store.items())
                     if _room_age(r, rid, now) > _ROOM_MAX_AGE]
            for rid in stale:
                # ألغِ التايمر إن وُجد
                if cancel_fn is not None:
                    try:
                        await cancel_fn(rid)
                    except Exception:
                        pass
                # ألغِ أي مهمة timeout مخزّنة في الغرفة نفسها
                room = store.get(rid, {})
                for k in ("timer_task", "lobby_timer", "turn_timer", "timeout_task"):
                    t = room.get(k)
                    if t is not None and hasattr(t, "done") and not t.done():
                        try: t.cancel()
                        except Exception: pass
                store.pop(rid, None)
                total_removed += 1
        except Exception as e:
            logging.warning(f"تنظيف غرف {name} فشل: {e}")

    # تنظيف طلبات الـ rematch القديمة (لا تنتهي تلقائياً)
    try:
        from SCR.handlers.rematch import (
            pending_rematch_requests, pending_other_game_requests,
            REMATCH_TTL,
        )
        for store in (pending_rematch_requests, pending_other_game_requests):
            stale = [k for k, v in list(store.items())
                     if isinstance(v, dict)
                     and now - v.get("created_at", now) > REMATCH_TTL]
            for k in stale:
                store.pop(k, None)
                total_removed += 1
    except Exception:
        pass

    return total_removed


async def game_timeout_handler(session_id: str, chat_id: int, message_id: int, game_type: str, state: FSMContext):
    from SCR.games._phrases import timeout_line, encouragement_line

    timeout = GAME_TIMEOUTS.get(game_type, 30)
    await asyncio.sleep(timeout)

    if session_id not in game_sessions:
        return

    session = game_sessions[session_id]

    if session.get("message_id") != message_id:
        return

    user_id = session["player_id"]
    session_data = session.copy()

    await update_game_stats(user_id, chat_id, game_type, False)
    game_sessions.pop(session_id, None)

    try:
        await state.clear()
    except Exception:
        pass

    try:
        bot = get_bot()
        game_name = get_game_name_arabic(game_type)

        try:
            await bot.delete_message(chat_id=chat_id, message_id=message_id)
        except Exception:
            try:
                await bot.edit_message_text(
                    chat_id=chat_id,
                    message_id=message_id,
                    text=f"{E.CLOCK} <b>انتهت المهلة</b>",
                    reply_markup=None,
                    parse_mode="HTML"
                )
            except Exception:
                pass

        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data=f"game_{game_type}", style="primary")],
            [InlineKeyboardButton(text="🏠 القائمة", callback_data=f"main_menu_{user_id}", style="danger")]
        ])

        timeout_msg = timeout_line()
        encourage_msg = encouragement_line()

        # ─── أكمل المثل ───
        if game_type == "proverbs" and session_data.get("prefix") and session_data.get("answer"):
            full_proverb = f"{session_data['prefix']} {session_data['answer']}"
            text = (
                f"{E.CLOCK} <b>انتهى الوقت!</b>\n"
                f"━━━━━━━━━━━━━━━\n\n"
                f"{E.BOOK2} المثل كاملاً:\n"
                f"<blockquote>{full_proverb}</blockquote>\n\n"
                f"<blockquote>{timeout_msg}</blockquote>"
            )

        # ─── الألعاز والأسئلة التي لها إجابة نصية ───
        elif session_data.get("answer"):
            answer = session_data["answer"]

            # ألعاب تعرض الإجابة الكاملة
            _SHOW_ANSWER_GAMES = {
                "riddle", "quiz", "translation", "scramble",
                "truefalse", "flag", "ghayma", "cups", "math",
                "speed_typing", "crossword", "matching", "memory",
            }

            if game_type in _SHOW_ANSWER_GAMES:
                text = (
                    f"{E.CLOCK} <b>انتهى الوقت!</b>\n"
                    f"━━━━━━━━━━━━━━━\n\n"
                    f"{E.CHECK} الجواب الصحيح:\n"
                    f"┃ {answer}\n\n"
                    f"<blockquote>{timeout_msg}</blockquote>"
                )
            else:
                text = (
                    f"{E.CLOCK} <b>انتهى الوقت!</b>\n"
                    f"━━━━━━━━━━━━━━━\n\n"
                    f"<blockquote>{timeout_msg}</blockquote>"
                )

        # ─── ألعاب بدون إجابة نصية (مثل tictactoe / rps) ───
        else:
            text = (
                f"{E.CLOCK} <b>انتهى الوقت!</b>\n"
                f"━━━━━━━━━━━━━━━\n\n"
                f"<blockquote>{timeout_msg}</blockquote>"
            )

        await bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=keyboard,
            parse_mode="HTML"
        )
    except TelegramForbiddenError:
        pass
    except Exception as e:
        logging.warning(f"Error in timeout handler: {e}")


def start_game_timer(session_id: str, chat_id: int, message_id: int, game_type: str, state: FSMContext):
    task = asyncio.create_task(game_timeout_handler(session_id, chat_id, message_id, game_type, state))
    if session_id in game_sessions:
        game_sessions[session_id]["timer_task"] = task
    return task


def get_game_name_arabic(game_type: str) -> str:
    names = {
        "quiz": "اختبار الذكاء",
        "scramble": "ترتيب الكلمات",
        "memory": "لعبة الذاكرة",
        "math": "تحدي الرياضيات",
        "translation": "ترجمة الكلمات",
        "riddle": "الألغاز",
        "truefalse": "صح أم خطأ",
        "speed_typing": "الأسرع",
        "millionaire": "من سيربح المليون",
        "snake": "لعبة الثعبان",
        "crossword": "الحروف المتقاطعة",
        "matching": "البطاقات المتطابقة",
        "tictactoe": "إكس أو",
        "rps": "حجر ورقة مقص",
        "mahabis": "المحيبس",
        "duel": "المبارزة",
        "treasure": "قرصان الكنوز",
        "spy": "برا السالفة",
        "quickdraw": "الهدف السريع",
        "flag": "خمن العلم",
        "cups": "تخمين الأكواب",
        "proverbs": "أكمل المثل",
        "checkers": "الدامة",
        "ghayma": "غيمة الإيموجي",
    }
    return names.get(game_type, game_type)


def create_back_keyboard(game_type: str = None, player_id: int = None):
    callback_data = f"main_menu_{player_id}" if player_id else "main_menu"
    if game_type:
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="جولة جديدة", callback_data=f"game_{game_type}", style="primary")],
            [InlineKeyboardButton(text="القائمة", callback_data=callback_data, style="primary")]
        ])
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="القائمة", callback_data=callback_data, style="primary")]
    ])


async def send_subscription_required(callback_or_message, user_mention: str = None):
    bot = get_bot()
    text = (
        f"{E.LOCK} <b>يجب عليك الاشتراك في قناتنا أولاً:</b>\n\n"
        f"{E.MEGAPHONE} {FORCE_CHANNEL}\n\n"
        f"<blockquote><b>ثم اضغط «تحقق من الاشتراك»</b></blockquote>"
    )
    
    if isinstance(callback_or_message, CallbackQuery):
        try:
            await callback_or_message.message.edit_text(
                text,
                reply_markup=create_subscription_keyboard()
            )
        except Exception:
            pass
        await callback_or_message.answer()
    else:
        await callback_or_message.answer(
            text,
            reply_markup=create_subscription_keyboard(),
            parse_mode="HTML"
        )


async def send_game_result_with_gif(
    chat_id: int,
    result_text: str,
    is_winner: bool,
    keyboard: InlineKeyboardMarkup,
    reply_to_message_id: int = None,
    user_id: int = None,
    player1_id: int = None,
    player2_id: int = None,
):
    """
    إرسال نتيجة اللعبة:
    - إذا توفّر player1_id و player2_id → صورة VS مع النص كـcaption
    - وإلا → رسالة نصية عادية
    """
    from SCR.services.vs_image import generate_vs_image
    from aiogram.types import BufferedInputFile
    bot = get_bot()

    async def _send_text():
        await bot.send_message(
            chat_id=chat_id,
            text=result_text,
            reply_markup=keyboard,
            parse_mode="HTML",
            reply_to_message_id=reply_to_message_id,
        )

    # إذا توفّر كلا اللاعبين → أرسل صورة VS
    if player1_id and player2_id and player2_id != 0:
        try:
            buf = await generate_vs_image(bot, player1_id, "", player2_id, "")
            if buf:
                # Telegram caption limit = 1024 chars
                caption = result_text[:1024]
                await bot.send_photo(
                    chat_id=chat_id,
                    photo=BufferedInputFile(buf.read(), filename="result.jpg"),
                    caption=caption,
                    reply_markup=keyboard,
                    parse_mode="HTML",
                    reply_to_message_id=reply_to_message_id,
                )
                return True
        except Exception:
            pass

    # fallback: رسالة نصية
    try:
        await _send_text()
    except Exception as e:
        from aiogram.exceptions import TelegramRetryAfter
        if isinstance(e, TelegramRetryAfter):
            await asyncio.sleep(e.retry_after + 1)
            try:
                await _send_text()
            except Exception:
                pass

    return False


async def safe_edit_msg_obj(msg, text: str, reply_markup=None, parse_mode: str = "HTML"):
    """تعديل رسالة نص أو صورة عبر كائن Message مباشرة"""
    try:
        return await msg.edit_caption(caption=text, reply_markup=reply_markup, parse_mode=parse_mode)
    except Exception:
        pass
    try:
        return await msg.edit_text(text, reply_markup=reply_markup, parse_mode=parse_mode)
    except Exception:
        pass
    return None


async def safe_edit_message(bot, *, chat_id: int, message_id: int, text: str, reply_markup=None, parse_mode: str = "HTML"):
    """تعديل رسالة نصية أو صورة (caption) تلقائياً حسب نوع الرسالة"""
    try:
        return await bot.edit_message_caption(
            chat_id=chat_id,
            message_id=message_id,
            caption=text,
            reply_markup=reply_markup,
            parse_mode=parse_mode,
        )
    except Exception:
        pass
    try:
        return await bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=text,
            reply_markup=reply_markup,
            parse_mode=parse_mode,
        )
    except Exception:
        pass
    return None


async def safe_edit_or_send(message, text: str, keyboard, parse_mode: str = "HTML"):
    """تعديل الرسالة أو إرسال رسالة جديدة إذا كانت الرسالة تحتوي على وسائط"""
    bot = get_bot()
    
    try:
        if message.animation or message.photo or message.video or message.sticker:
            try:
                await message.delete()
            except Exception:
                pass
            return await bot.send_message(
                chat_id=message.chat.id,
                text=text,
                reply_markup=keyboard,
                parse_mode=parse_mode
            )
        else:
            await message.edit_text(text, reply_markup=keyboard, parse_mode=parse_mode)
            return message
    except Exception:
        try:
            await message.delete()
        except Exception:
            pass
        return await bot.send_message(
            chat_id=message.chat.id,
            text=text,
            reply_markup=keyboard,
            parse_mode=parse_mode
        )
