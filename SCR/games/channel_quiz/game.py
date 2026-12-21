"""
سؤال اليوم التفاعلي للقنوات — نظام متعدد الجولات
المنشئ يحدد عدد الجولات ويختار الأسئلة، ثم تنطلق المسابقة تلقائياً
"""
import asyncio
import html
import logging
import random
import re
import time
from typing import Dict, Any, Optional, List

from aiogram import Router, types, F, Bot
from aiogram.filters import Command
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    CallbackQuery,
)

from SCR.config import CHANNEL_ID, OWNER_ID
from SCR.games.channel_quiz.data import CHANNEL_QUIZ_QUESTIONS
from SCR.utils.emojis import E
from SCR.games.channel_quiz.db import (
    init_channel_quiz_tables,
    get_channel_round_num,
    increment_channel_round,
    get_channel_question_history_ids,
    update_player_score,
    save_round_history,
    get_channel_leaderboard,
    get_player_rank,
)

logger = logging.getLogger(__name__)

router = Router()

# ألعاب نشطة:  channel_id -> game_data (الجولة الحالية)
_active_games: Dict[int, Dict[str, Any]] = {}

# جلسات متعددة الجولات: channel_id -> session_data
_sessions: Dict[int, Dict[str, Any]] = {}

# إعدادات قيد التجهيز: owner_id -> setup_data
_pending_setups: Dict[int, Dict[str, Any]] = {}

# مدة كل سؤال بالثواني
QUESTION_DURATION = 40

# نقاط تحديث المؤقت داخل الرسالة
LIVE_UPDATE_MARKS = (35, 30, 25, 20, 15, 10, 5, 3, 2, 1)

# فترة الانتظار بين الجولات بالثواني
BETWEEN_ROUNDS_DELAY = 7

# عدد الأسئلة لكل صفحة في قائمة الاختيار
QUESTIONS_PER_PAGE = 20

# رموز الأحرف الجميلة للخيارات
OPTION_LABELS = {"A": "أ", "B": "ب", "C": "ج", "D": "د"}

RANK_MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}

_MESSAGE_NOT_MODIFIED_HINTS = (
    "message is not modified",
)

_secure_random = random.SystemRandom()


def _now() -> float:
    return time.monotonic()


def clean_player_name(name: str, max_len: int = 26) -> str:
    name = re.sub(r"\s+", " ", (name or "مجهول").replace("\n", " ")).strip()
    if not name:
        name = "مجهول"
    if len(name) > max_len:
        name = name[: max_len - 1].rstrip() + "…"
    return name


def user_link(user_id: int, name: str, max_len: int = 26) -> str:
    return f'<a href="tg://user?id={user_id}">{html.escape(clean_player_name(name, max_len))}</a>'


def shuffle_question_options(q: dict) -> dict:
    """خلط خيارات السؤال عشوائياً مع تحديث مفتاح الإجابة الصحيحة"""
    opts = q["options"]
    keys = list(opts.keys())
    values = [opts[k] for k in keys]
    _secure_random.shuffle(values)
    new_opts = {keys[i]: values[i] for i in range(len(keys))}
    original_correct_text = opts[q["answer"]]
    new_answer = next(k for k, v in new_opts.items() if v == original_correct_text)
    return {**q, "options": new_opts, "answer": new_answer}


def sort_session_scores(session_scores: dict) -> list:
    return sorted(
        session_scores.items(),
        key=lambda item: (
            -item[1].get("points", 0),
        ),
    )


async def pick_fresh_random_question_ids(channel_id: int, needed: int, excluded_ids: set[int]) -> tuple[list[int], int, int]:
    all_question_ids = [q["id"] for q in CHANNEL_QUIZ_QUESTIONS if q["id"] not in excluded_ids]
    if needed <= 0 or not all_question_ids:
        return [], 0, len(all_question_ids)

    history_ids = await get_channel_question_history_ids(channel_id)
    recently_used = [q_id for q_id in history_ids if q_id in all_question_ids]
    recent_set = set(recently_used)

    fresh_pool = [q_id for q_id in all_question_ids if q_id not in recent_set]
    picked: list[int] = []

    if fresh_pool:
        picked.extend(_secure_random.sample(fresh_pool, min(needed, len(fresh_pool))))

    if len(picked) < needed:
        remaining_needed = needed - len(picked)
        picked_set = set(picked)
        fallback_pool = [q_id for q_id in reversed(recently_used) if q_id not in picked_set]
        if fallback_pool:
            picked.extend(_secure_random.sample(fallback_pool, min(remaining_needed, len(fallback_pool))))

    return picked, len(fresh_pool), len(all_question_ids)


async def safe_edit_or_send(
    bot: Bot,
    chat_id: int,
    message_id: int,
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
    context: str = "",
) -> int:
    try:
        await bot.edit_message_text(
            text=text,
            chat_id=chat_id,
            message_id=message_id,
            parse_mode="HTML",
            reply_markup=reply_markup,
            disable_web_page_preview=True,
        )
        return message_id
    except Exception as e:
        err = str(e).lower()
        if any(hint in err for hint in _MESSAGE_NOT_MODIFIED_HINTS):
            return message_id
        logger.warning(f"تعذر تعديل رسالة channel_quiz ({context}): {e}")
        try:
            sent = await bot.send_message(
                chat_id,
                text,
                parse_mode="HTML",
                reply_markup=reply_markup,
                disable_web_page_preview=True,
            )
            return sent.message_id
        except Exception as e2:
            logger.error(f"فشل إرسال رسالة بديلة channel_quiz ({context}): {e2}")
            return message_id


# ─────────────────────────────────────────────────────────────
# حساب النقاط
# ─────────────────────────────────────────────────────────────

def calculate_points(elapsed: float, streak: int) -> int:
    if elapsed <= 3:
        base = 20
    elif elapsed <= 6:
        base = 17
    elif elapsed <= 10:
        base = 15
    elif elapsed <= 20:
        base = 13
    elif elapsed <= 40:
        base = 11
    else:
        base = 10
    streak_bonus = min(streak * 2, 10)
    return base + streak_bonus


# ─────────────────────────────────────────────────────────────
# بناء رسالة السؤال
# ─────────────────────────────────────────────────────────────

def build_question_message(
    q: dict,
    round_num: int,
    participant_count: int,
    seconds_left: int,
    session_round: int = 1,
    total_rounds: int = 1,
) -> str:
    cat = q.get("category", "")
    diff = q.get("difficulty", "")
    question_text = html.escape(q["question"])
    quote = html.escape(q.get("quote", ""))
    author = html.escape(q.get("quote_author", ""))
    diff_star = {"سهل": "⭐", "متوسط": "⭐⭐", "صعب": "⭐⭐⭐"}.get(diff, "⭐")

    lines = [
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        f"📖 <b>سؤال اليوم</b>  ·  <b>الجولة #{round_num}</b>",
    ]
    if total_rounds > 1:
        lines.append(f"{E.NUMBERS} <b>السؤال {session_round} من {total_rounds}</b>")
    lines += [
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        "",
        f"<blockquote>❓  {question_text}\n\n🏷 {cat}   ·   {diff_star} {diff}</blockquote>",
        "",
    ]
    if quote:
        lines.append(
            f'<blockquote expandable>{E.CHAT} <i>«{quote}»</i>\n                            — {author}</blockquote>'
        )
        lines.append("")
    lines += [
        f"⏱ <b>الوقت المتبقي:</b>  <code>{seconds_left}</code> ثانية",
        f"👥 <b>المشاركون:</b>  <code>{participant_count}</code>",
        "",
        "<i>اختر إجابتك بالضغط على أحد الأزرار أدناه 👇</i>",
    ]
    return "\n".join(lines)


def build_question_keyboard(game_id: str, q: dict) -> InlineKeyboardMarkup:
    buttons = []
    opts = q["options"]
    keys = list(opts.keys())
    for i in range(0, len(keys), 2):
        row = []
        for k in keys[i: i + 2]:
            label = OPTION_LABELS.get(k, k)
            row.append(InlineKeyboardButton(
                text=f"🔵 {label}  {opts[k]}",
                callback_data=f"cquiz_ans:{game_id}:{k}",
                style="primary",
            ))
        buttons.append(row)
    buttons.append([InlineKeyboardButton(
        text="🏆 المتصدرون",
        callback_data=f"cquiz_lb:{game_id}", style="primary")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


# ─────────────────────────────────────────────────────────────
# بناء رسالة النتائج
# ─────────────────────────────────────────────────────────────

def build_result_message(
    q: dict,
    game: dict,
    round_num: int,
    session_round: int = 1,
    total_rounds: int = 1,
    is_final: bool = False,
    session_scores: dict = None,
) -> str:
    correct_key = q["answer"]
    correct_text = q["options"][correct_key]
    correct_label = OPTION_LABELS.get(correct_key, correct_key)
    question_text = html.escape(q["question"])

    winners = [
        (uid, info)
        for uid, info in game["answers"].items()
        if info["answer"] == correct_key
    ]
    winners.sort(key=lambda x: x[1]["time"])
    losers = [
        (uid, info)
        for uid, info in game["answers"].items()
        if info["answer"] != correct_key
    ]

    total = len(game["answers"])
    correct_count = len(winners)
    wrong_count = len(losers)

    lines = [
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        f"🏆 <b>نتائج سؤال اليوم</b>  ·  <b>الجولة #{round_num}</b>",
    ]
    if total_rounds > 1:
        lines.append(f"{E.NUMBERS} <b>السؤال {session_round} من {total_rounds}</b>")
    lines += [
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        "",
        f"<blockquote>❓  {question_text}\n\n✅  <b>الإجابة الصحيحة:</b>  {correct_label}) {html.escape(correct_text)}</blockquote>",
        "",
    ]

    if winners:
        lines.append("🎯 <b>المتصدرون:</b>")
        for rank, (uid, info) in enumerate(winners[:10], 1):
            medal = RANK_MEDALS.get(rank, f"{rank}️⃣")
            elapsed = info["time"]
            pts = info["points"]
            speed_icon = "⚡" if elapsed <= 5 else "🕐"
            lines.append(
                f'{medal} {user_link(uid, info["name"])}'
                f'  —  {speed_icon} <code>{elapsed:.1f}</code>ث'
                f'  <b>(+{pts} نقطة)</b>'
            )
        lines.append("")
    else:
        lines.append("😔 <b>لم يُجب أحد بشكل صحيح هذه الجولة</b>")
        lines.append("")

    if losers:
        if len(losers) <= 3:
            loser_names = "  •  ".join(
                user_link(uid, info["name"])
                for uid, info in losers
            )
            lines.append(f"❌ <b>أخطأ:</b>  {loser_names}")
        else:
            loser_list = "\n".join(
                f'• {user_link(uid, info["name"])}'
                for uid, info in losers[:20]
            )
            extra = f"\n<i>... و{len(losers) - 20} آخرون</i>" if len(losers) > 20 else ""
            lines.append(
                f'<blockquote expandable>❌ <b>أخطأ ({wrong_count}):</b>\n{loser_list}{extra}</blockquote>'
            )

    lines += [
        "",
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        f"{E.CHART}  ✅ <b>{correct_count}</b> صواب"
        f"   ·   ❌ <b>{wrong_count}</b> خطأ"
        f"   ·   {E.PEOPLE} <b>{total}</b> مشاركين",
    ]

    # نتائج الجلسة التراكمية إذا كانت متعددة الجولات
    if total_rounds > 1 and session_scores:
        sorted_session = sort_session_scores(session_scores)
        if sorted_session:
            lines += ["", "📈 <b>ترتيب المسابقة حتى الآن:</b>"]
            for rank, (uid, info) in enumerate(sorted_session[:5], 1):
                medal = RANK_MEDALS.get(rank, f"{rank}.")
                lines.append(
                    f'{medal} {user_link(uid, info["name"])}'
                    f'  —  <b>{info["points"]}</b> نقطة · ✅ <b>{info.get("correct", 0)}/{session_round}</b>'
                )

    if not is_final and total_rounds > 1 and session_round < total_rounds:
        lines += [
            "",
            f"⏭ <i>السؤال التالي خلال {BETWEEN_ROUNDS_DELAY} ثانية...</i>",
        ]
    elif is_final:
        lines += ["", "🏁 <b>انتهت المسابقة</b>"]

    return "\n".join(lines)


def build_result_keyboard(game_id: str, is_final: bool = False) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="🏆 المتصدرون الكل",
            callback_data=f"cquiz_lb:{game_id}", style="primary")
    ]])


# ─────────────────────────────────────────────────────────────
# رسالة اللوحة الختامية
# ─────────────────────────────────────────────────────────────

def build_final_session_message(session_scores: dict, total_rounds: int) -> str:
    sorted_scores = sort_session_scores(session_scores)
    participants = len(sorted_scores)
    lines = [
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        "🏁 <b>انتهت المسابقة</b>",
        f"{E.NUMBERS} <b>{total_rounds}</b> جولات · {E.PEOPLE} <b>{participants}</b> مشاركين",
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        "",
        "🏆 <b>الترتيب النهائي:</b>",
        "",
    ]
    if sorted_scores:
        for rank, (uid, info) in enumerate(sorted_scores[:10], 1):
            medal = RANK_MEDALS.get(rank, f"<b>{rank}.</b>")
            correct = info.get("correct", 0)
            points = info.get("points", 0)
            accuracy = int((correct / total_rounds) * 100) if total_rounds else 0
            best_time = info.get("best_time")
            speed_part = f" · {E.ZAP} <code>{best_time:.1f}</code>ث" if best_time is not None and best_time < 999999 else ""
            lines.append(
                f'{medal} {user_link(uid, info["name"])}\n'
                f'   <b>{points}</b> نقطة · <b>{correct}/{total_rounds}</b> صحيحة · <code>{accuracy}%</code>{speed_part}'
            )
    else:
        lines.append("لم يشارك أحد في هذه المسابقة.")
    lines += [
        "",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        "ℹ️ <i>التعادل يُحسم بعدد الإجابات الصحيحة ثم أفضل سرعة.</i>",
        "🔔 <i>تابعونا للمسابقة القادمة.</i>",
    ]
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────
# لوحة المتصدرين
# ─────────────────────────────────────────────────────────────

async def build_leaderboard_message(channel_id: int) -> str:
    board = await get_channel_leaderboard(channel_id, limit=15)
    if not board:
        return "📊 <b>لوحة المتصدرين</b>\n\nلا توجد بيانات بعد — شارك في أسئلة اليوم لتظهر هنا"
    lines = [
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        "🏆 <b>لوحة المتصدرين — سؤال اليوم</b>",
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        "",
    ]
    for rank, player in enumerate(board, 1):
        medal = RANK_MEDALS.get(rank, f"<b>{rank}.</b>")
        pts = player["total_points"]
        correct = player["total_correct"]
        played = player["total_played"]
        streak = player["best_streak"]
        acc = int((correct / played * 100)) if played > 0 else 0
        lines.append(
            f'{medal}  {user_link(player["user_id"], player["first_name"])}\n'
            f'     {E.TARGET} <code>{pts}</code> نقطة'
            f'  ·  ✅ <code>{correct}/{played}</code>'
            f'  ·  📈 <code>{acc}%</code>'
            f'  ·  {E.FIRE} <code>{streak}</code> تسلسل'
        )
    lines += [
        "",
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        "💡 <i>النقاط تُحسب حسب دقة وسرعة الإجابة</i>",
        "🔥 <i>التسلسل يزيد نقاطك — لا تنقطع</i>",
    ]
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────
# بناء واجهة اختيار الأسئلة
# ─────────────────────────────────────────────────────────────

def build_selection_message(setup: dict, page: int) -> str:
    total_q = len(CHANNEL_QUIZ_QUESTIONS)
    total_pages = (total_q + QUESTIONS_PER_PAGE - 1) // QUESTIONS_PER_PAGE
    start = page * QUESTIONS_PER_PAGE
    end = min(start + QUESTIONS_PER_PAGE, total_q)
    page_questions = CHANNEL_QUIZ_QUESTIONS[start:end]

    selected = setup["selected"]
    needed = setup["rounds"] - len(selected)
    rounds = setup["rounds"]

    lines = [
        f"{E.TARGET} <b>اختيار الأسئلة للمسابقة</b>",
        f"{E.NUMBERS} عدد الجولات: <b>{rounds}</b>",
        f"✅ تم الاختيار: <b>{len(selected)}</b> / <b>{rounds}</b>",
        f"{E.CLIP} الصفحة <b>{page + 1}</b> / <b>{total_pages}</b>",
        "",
    ]
    if needed > 0:
        lines.append(f"⬇️ اختر <b>{needed}</b> سؤال إضافي من القائمة:")
    else:
        lines.append("✅ <b>اكتمل الاختيار اضغط 'ابدأ المسابقة' للبدء.</b>")
    lines.append("")

    for q in page_questions:
        q_id = q["id"]
        cat = q.get("category", "")
        diff = q.get("difficulty", "")
        check = "✅ " if q_id in selected else ""
        short_q = q["question"][:45] + ("..." if len(q["question"]) > 45 else "")
        lines.append(f"{check}<b>#{q_id}</b> {cat} — {short_q} ({diff})")

    return "\n".join(lines)


def build_selection_keyboard(setup: dict, page: int) -> InlineKeyboardMarkup:
    total_q = len(CHANNEL_QUIZ_QUESTIONS)
    total_pages = (total_q + QUESTIONS_PER_PAGE - 1) // QUESTIONS_PER_PAGE
    start = page * QUESTIONS_PER_PAGE
    end = min(start + QUESTIONS_PER_PAGE, total_q)
    page_questions = CHANNEL_QUIZ_QUESTIONS[start:end]
    selected = setup["selected"]
    owner_id = setup["owner_id"]
    needed = setup["rounds"] - len(selected)

    buttons = []
    row = []
    for i, q in enumerate(page_questions):
        q_id = q["id"]
        label = f"✅{q_id}" if q_id in selected else f"#{q_id}"
        if q_id in selected:
            cb = f"cquiz_deselect:{owner_id}:{q_id}:{page}"
        else:
            cb = f"cquiz_select:{owner_id}:{q_id}:{page}"
        row.append(InlineKeyboardButton(text=label, callback_data=cb, style="primary"))
        if len(row) == 5 or i == len(page_questions) - 1:
            buttons.append(row)
            row = []

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️ السابق", callback_data=f"cquiz_page:{owner_id}:{page - 1}", style="primary"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton(text="التالي ▶️", callback_data=f"cquiz_page:{owner_id}:{page + 1}", style="primary"))
    if nav:
        buttons.append(nav)

    action_row = []
    if needed > 0:
        action_row.append(InlineKeyboardButton(
            text=f"🎲 عشوائي ({needed} متبقي)",
            callback_data=f"cquiz_random:{owner_id}", style="primary"))
    else:
        action_row.append(InlineKeyboardButton(
            text="🚀 ابدأ المسابقة",
            callback_data=f"cquiz_start:{owner_id}", style="primary"))
    action_row.append(InlineKeyboardButton(
        text="❌ إلغاء",
        callback_data=f"cquiz_cancel:{owner_id}", style="danger"))
    buttons.append(action_row)

    return InlineKeyboardMarkup(inline_keyboard=buttons)


# ─────────────────────────────────────────────────────────────
# منطق اللعبة
# ─────────────────────────────────────────────────────────────

async def _live_update_task(bot: Bot, channel_id: int, game_id: str):
    try:
        for mark in LIVE_UPDATE_MARKS:
            game = _active_games.get(channel_id)
            if not game or game.get("finished") or game.get("game_id") != game_id:
                return
            deadline = game.get("deadline", game["start_time"] + QUESTION_DURATION)
            wait = max(0, deadline - _now() - mark)
            if wait:
                await asyncio.sleep(wait)
            game = _active_games.get(channel_id)
            if not game or game.get("finished") or game.get("game_id") != game_id:
                return
            seconds_left = max(0, int(deadline - _now()))
            participant_count = len(game["answers"])
            q = game["question"]
            round_num = game["round_num"]
            session_round = game.get("session_round", 1)
            total_rounds = game.get("total_rounds", 1)

            msg = build_question_message(q, round_num, participant_count, seconds_left, session_round, total_rounds)
            kb = build_question_keyboard(game_id, q)
            new_message_id = await safe_edit_or_send(
                bot,
                channel_id,
                game["message_id"],
                msg,
                kb,
                context=f"live_update:{game_id}:{seconds_left}",
            )
            if new_message_id != game["message_id"]:
                game["message_id"] = new_message_id
                session = _sessions.get(channel_id)
                if session:
                    session["message_id"] = new_message_id
    except asyncio.CancelledError:
        pass
    except Exception as e:
        logger.warning(f"خطأ في live_update_task: {e}")


async def _end_game(bot: Bot, channel_id: int, game_id: str):
    game = _active_games.get(channel_id)
    if not game or game.get("game_id") != game_id:
        return
    await asyncio.sleep(max(0, game.get("deadline", game["start_time"] + QUESTION_DURATION) - _now()))
    game = _active_games.get(channel_id)
    if not game or game.get("finished") or game.get("game_id") != game_id:
        return

    async with game["lock"]:
        if game.get("finished"):
            return
        game["finished"] = True
        game["state"] = "finishing"

    if game.get("update_task") and not game["update_task"].done():
        game["update_task"].cancel()

    q = game["question"]
    round_num = game["round_num"]
    session_round = game.get("session_round", 1)
    total_rounds = game.get("total_rounds", 1)
    correct_key = q["answer"]

    winners = [(uid, info) for uid, info in game["answers"].items() if info["answer"] == correct_key]
    losers  = [(uid, info) for uid, info in game["answers"].items() if info["answer"] != correct_key]
    winners.sort(key=lambda x: x[1]["time"])

    fastest_uid  = winners[0][0] if winners else None
    fastest_time = winners[0][1]["time"] if winners else None

    session = _sessions.get(channel_id, {})
    session_scores = session.get("scores", {})

    # تحديث النقاط التراكمية للجلسة
    for uid, info in game["answers"].items():
        is_correct = info["answer"] == correct_key
        pts = info.get("points", 0)
        if uid not in session_scores:
            session_scores[uid] = {
                "name": info["name"],
                "points": 0,
                "correct": 0,
                "wrong": 0,
                "streak": 0,
                "best_time": None,
            }
        session_scores[uid]["name"] = info["name"]
        if is_correct:
            session_scores[uid]["points"] += pts
            session_scores[uid]["correct"] += 1
            session_scores[uid]["streak"] = session_scores[uid].get("streak", 0) + 1
            best_time = session_scores[uid].get("best_time")
            session_scores[uid]["best_time"] = info["time"] if best_time is None else min(best_time, info["time"])
        else:
            session_scores[uid]["wrong"] = session_scores[uid].get("wrong", 0) + 1
            session_scores[uid]["streak"] = 0

    if session:
        session["scores"] = session_scores

    # حفظ في قاعدة البيانات
    for uid, info in game["answers"].items():
        is_correct = info["answer"] == correct_key
        await update_player_score(
            user_id=uid,
            channel_id=channel_id,
            first_name=info["name"],
            username=info.get("username", ""),
            correct=is_correct,
            speed=info["time"],
            points=info.get("points", 0),
        )

    await save_round_history(
        channel_id=channel_id,
        round_num=round_num,
        question_id=q["id"],
        question_text=q["question"],
        correct_answer=correct_key,
        participants=len(game["answers"]),
        correct_count=len(winners),
        wrong_count=len(losers),
        fastest_user_id=fastest_uid,
        fastest_time=fastest_time,
    )

    # هل توجد جولات قادمة؟
    questions_left = session.get("questions_left", []) if session else []
    is_final = len(questions_left) == 0 or session_round >= total_rounds

    result_msg = build_result_message(
        q=q,
        game=game,
        round_num=round_num,
        session_round=session_round,
        total_rounds=total_rounds,
        is_final=is_final,
        session_scores=session_scores if total_rounds > 1 else None,
    )
    result_kb = build_result_keyboard(game_id, is_final=is_final)

    game["message_id"] = await safe_edit_or_send(
        bot,
        channel_id,
        game["message_id"],
        result_msg,
        result_kb,
        context=f"round_result:{game_id}",
    )

    msg_id = game["message_id"]
    _active_games.pop(channel_id, None)

    if is_final:
        # تعديل نفس الرسالة بالنتائج النهائية بعد لحظة
        if total_rounds > 1 and session_scores:
            final_msg = build_final_session_message(session_scores, total_rounds)
            try:
                await asyncio.sleep(4)
                msg_id = await safe_edit_or_send(
                    bot,
                    channel_id,
                    msg_id,
                    final_msg,
                    None,
                    context=f"final_result:{game_id}",
                )
            except Exception as e:
                logger.error(f"فشل تعديل الرسالة النهائية: {e}")
        _sessions.pop(channel_id, None)
    else:
        # الانتقال التلقائي للسؤال التالي في نفس الرسالة
        from SCR.core.bg_tasks import bg_task
        bg_task(_run_next_round(bot, channel_id, msg_id), name=f"chq_round_{channel_id}")


async def _run_next_round(bot: Bot, channel_id: int, message_id: int):
    """تشغيل الجولة التالية تلقائياً بعد الانتظار — في نفس الرسالة"""
    await asyncio.sleep(BETWEEN_ROUNDS_DELAY)

    session = _sessions.get(channel_id)
    if not session:
        return

    questions_left = session.get("questions_left", [])
    if not questions_left:
        _sessions.pop(channel_id, None)
        return

    next_question = questions_left.pop(0)
    session["current_round"] += 1
    session_round = session["current_round"]
    total_rounds = session["total_rounds"]

    round_num = await increment_channel_round(channel_id)
    game_id = f"{channel_id}_{round_num}"

    msg_text = build_question_message(next_question, round_num, 0, QUESTION_DURATION, session_round, total_rounds)
    kb = build_question_keyboard(game_id, next_question)

    message_id = await safe_edit_or_send(
        bot,
        channel_id,
        message_id,
        msg_text,
        kb,
        context=f"next_round:{game_id}",
    )
    session["message_id"] = message_id

    game_data: Dict[str, Any] = {
        "game_id": game_id,
        "question": shuffle_question_options(next_question),
        "round_num": round_num,
        "session_round": session_round,
        "total_rounds": total_rounds,
        "message_id": message_id,
        "answers": {},
        "start_time": _now(),
        "deadline": _now() + QUESTION_DURATION,
        "finished": False,
        "state": "running",
        "lock": asyncio.Lock(),
    }
    _active_games[channel_id] = game_data

    game_data["update_task"] = asyncio.create_task(
        _live_update_task(bot, channel_id, game_id)
    )
    game_data["end_task"] = asyncio.create_task(
        _end_game(bot, channel_id, game_id)
    )


# ─────────────────────────────────────────────────────────────
# أوامر البوت
# ─────────────────────────────────────────────────────────────

@router.message(Command("cquiz", "channel_quiz"))
async def cmd_channel_quiz(message: types.Message, bot: Bot):
    """بدء إعداد مسابقة السؤال اليومي — للمالك فقط"""
    if not message.from_user or message.from_user.id != OWNER_ID:
        await message.answer("⛔ هذا الأمر للمالك فقط.")
        return

    parts = message.text.split()
    rounds = 1
    target = CHANNEL_ID

    # تحليل الوسائط: /cquiz [عدد الجولات] [القناة]
    args = parts[1:]
    for arg in args:
        if arg.lstrip("-").isdigit():
            if arg.startswith("-") or not arg.isdigit():
                target = arg
            else:
                val = int(arg)
                if val >= 1:
                    rounds = min(val, 50)
        else:
            target = arg

    # التحقق من القناة
    try:
        chat = await bot.get_chat(target)
        channel_id = chat.id
    except Exception as e:
        await message.answer(f"❌ لا أستطيع الوصول إلى القناة: <code>{e}</code>", parse_mode="HTML")
        return

    if channel_id in _active_games:
        await message.answer("⚠️ يوجد سؤال جارٍ في هذه القناة الآن، انتظر حتى ينتهي.")
        return

    owner_id = message.from_user.id
    _pending_setups[owner_id] = {
        "owner_id": owner_id,
        "rounds": rounds,
        "target_channel": channel_id,
        "channel_name": chat.title or str(channel_id),
        "selected": [],
        "page": 0,
    }

    setup = _pending_setups[owner_id]
    text = build_selection_message(setup, 0)
    kb = build_selection_keyboard(setup, 0)

    await message.answer(
        f"{E.GAMEPAD} <b>إعداد المسابقة</b>\n"
        f"{E.MEGAPHONE} القناة: <b>{html.escape(setup['channel_name'])}</b>\n"
        f"{E.NUMBERS} عدد الجولات: <b>{rounds}</b>\n\n"
        f"اختر الأسئلة من القائمة أدناه، أو اضغط <b>عشوائي</b> لاختيار أسئلة تلقائياً:\n\n"
        + text,
        reply_markup=kb,
        parse_mode="HTML",
    )


# ─────────────────────────────────────────────────────────────
# معالجات اختيار الأسئلة
# ─────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("cquiz_page:"))
async def on_page_change(callback: CallbackQuery):
    parts = callback.data.split(":")
    owner_id = int(parts[1])
    page = int(parts[2])

    if callback.from_user.id != owner_id:
        await callback.answer("⛔ هذا الأمر للمنشئ فقط.", show_alert=True)
        return

    setup = _pending_setups.get(owner_id)
    if not setup:
        await callback.answer("❌ انتهت الجلسة. أعد تشغيل /cquiz", show_alert=True)
        return

    setup["page"] = page
    text = build_selection_message(setup, page)
    kb = build_selection_keyboard(setup, page)
    try:
        await callback.message.edit_text(
            f"{E.GAMEPAD} <b>إعداد المسابقة</b>\n"
            f"{E.MEGAPHONE} القناة: <b>{html.escape(setup['channel_name'])}</b>\n"
            f"{E.NUMBERS} عدد الجولات: <b>{setup['rounds']}</b>\n\n"
            + text,
            reply_markup=kb,
            parse_mode="HTML",
        )
    except Exception:
        pass
    await callback.answer()


@router.callback_query(F.data.startswith("cquiz_select:"))
async def on_select_question(callback: CallbackQuery):
    parts = callback.data.split(":")
    owner_id = int(parts[1])
    q_id = int(parts[2])
    page = int(parts[3])

    if callback.from_user.id != owner_id:
        await callback.answer("⛔ هذا الأمر للمنشئ فقط.", show_alert=True)
        return

    setup = _pending_setups.get(owner_id)
    if not setup:
        await callback.answer("❌ انتهت الجلسة. أعد تشغيل /cquiz", show_alert=True)
        return

    if len(setup["selected"]) >= setup["rounds"]:
        await callback.answer(f"✋ اكتمل الاختيار اضغط 'ابدأ المسابقة'.", show_alert=True)
        return

    if q_id not in setup["selected"]:
        setup["selected"].append(q_id)
        await callback.answer(f"✅ تم اختيار السؤال #{q_id}")
    else:
        await callback.answer(f"السؤال #{q_id} محدد بالفعل.")

    text = build_selection_message(setup, page)
    kb = build_selection_keyboard(setup, page)
    try:
        await callback.message.edit_text(
            f"{E.GAMEPAD} <b>إعداد المسابقة</b>\n"
            f"{E.MEGAPHONE} القناة: <b>{html.escape(setup['channel_name'])}</b>\n"
            f"{E.NUMBERS} عدد الجولات: <b>{setup['rounds']}</b>\n\n"
            + text,
            reply_markup=kb,
            parse_mode="HTML",
        )
    except Exception:
        pass


@router.callback_query(F.data.startswith("cquiz_deselect:"))
async def on_deselect_question(callback: CallbackQuery):
    parts = callback.data.split(":")
    owner_id = int(parts[1])
    q_id = int(parts[2])
    page = int(parts[3])

    if callback.from_user.id != owner_id:
        await callback.answer("⛔ هذا الأمر للمنشئ فقط.", show_alert=True)
        return

    setup = _pending_setups.get(owner_id)
    if not setup:
        await callback.answer("❌ انتهت الجلسة. أعد تشغيل /cquiz", show_alert=True)
        return

    if q_id in setup["selected"]:
        setup["selected"].remove(q_id)
        await callback.answer(f"❎ تم إلغاء اختيار السؤال #{q_id}")

    text = build_selection_message(setup, page)
    kb = build_selection_keyboard(setup, page)
    try:
        await callback.message.edit_text(
            f"{E.GAMEPAD} <b>إعداد المسابقة</b>\n"
            f"{E.MEGAPHONE} القناة: <b>{html.escape(setup['channel_name'])}</b>\n"
            f"{E.NUMBERS} عدد الجولات: <b>{setup['rounds']}</b>\n\n"
            + text,
            reply_markup=kb,
            parse_mode="HTML",
        )
    except Exception:
        pass


@router.callback_query(F.data.startswith("cquiz_random:"))
async def on_random_select(callback: CallbackQuery):
    owner_id = int(callback.data.split(":")[1])

    if callback.from_user.id != owner_id:
        await callback.answer("⛔ هذا الأمر للمنشئ فقط.", show_alert=True)
        return

    setup = _pending_setups.get(owner_id)
    if not setup:
        await callback.answer("❌ انتهت الجلسة. أعد تشغيل /cquiz", show_alert=True)
        return

    needed = setup["rounds"] - len(setup["selected"])
    if needed <= 0:
        await callback.answer("✅ الاختيار مكتمل، اضغط ابدأ المسابقة.", show_alert=True)
        return

    already_selected = set(setup["selected"])
    channel_id = setup["target_channel"]
    random_picks, fresh_available, total_available = await pick_fresh_random_question_ids(
        channel_id,
        needed,
        already_selected,
    )
    setup["selected"].extend(random_picks)

    if not random_picks:
        await callback.answer("⚠️ لا توجد أسئلة متاحة للاختيار.", show_alert=True)
        return

    if fresh_available >= needed:
        await callback.answer(f"{E.DICE} تم اختيار {len(random_picks)} سؤال جديد لم يظهر سابقاً")
    elif fresh_available > 0:
        await callback.answer(
            f"{E.DICE} تم اختيار {len(random_picks)} سؤال — منها {fresh_available} جديدة والباقي من الأقدم.",
            show_alert=True,
        )
    else:
        await callback.answer(
            f"♻️ تم استخدام كل الأسئلة سابقاً، لذلك اخترت {len(random_picks)} من أقدم الأسئلة.",
            show_alert=True,
        )

    page = setup.get("page", 0)
    text = build_selection_message(setup, page)
    kb = build_selection_keyboard(setup, page)
    try:
        await callback.message.edit_text(
            f"{E.GAMEPAD} <b>إعداد المسابقة</b>\n"
            f"{E.MEGAPHONE} القناة: <b>{html.escape(setup['channel_name'])}</b>\n"
            f"{E.NUMBERS} عدد الجولات: <b>{setup['rounds']}</b>\n\n"
            + text,
            reply_markup=kb,
            parse_mode="HTML",
        )
    except Exception:
        pass


@router.callback_query(F.data.startswith("cquiz_cancel:"))
async def on_cancel_setup(callback: CallbackQuery):
    owner_id = int(callback.data.split(":")[1])

    if callback.from_user.id != owner_id:
        await callback.answer("⛔ هذا الأمر للمنشئ فقط.", show_alert=True)
        return

    _pending_setups.pop(owner_id, None)
    try:
        await callback.message.edit_text("❌ <b>تم إلغاء إعداد المسابقة.</b>", parse_mode="HTML")
    except Exception:
        pass
    await callback.answer("تم الإلغاء.")


@router.callback_query(F.data.startswith("cquiz_start:"))
async def on_start_game(callback: CallbackQuery, bot: Bot):
    owner_id = int(callback.data.split(":")[1])

    if callback.from_user.id != owner_id:
        await callback.answer("⛔ هذا الأمر للمنشئ فقط.", show_alert=True)
        return

    setup = _pending_setups.get(owner_id)
    if not setup:
        await callback.answer("❌ انتهت الجلسة. أعد تشغيل /cquiz", show_alert=True)
        return

    if len(setup["selected"]) < setup["rounds"]:
        remaining = setup["rounds"] - len(setup["selected"])
        await callback.answer(f"{E.WARNING} تحتاج اختيار {remaining} سؤال إضافي.", show_alert=True)
        return

    channel_id = setup["target_channel"]
    total_rounds = setup["rounds"]
    selected_ids = setup["selected"][:total_rounds]

    if channel_id in _active_games:
        await callback.answer("⚠️ يوجد سؤال جارٍ في القناة الآن", show_alert=True)
        return

    # بناء قائمة الأسئلة المختارة بالترتيب
    id_to_q = {q["id"]: q for q in CHANNEL_QUIZ_QUESTIONS}
    questions = [id_to_q[q_id] for q_id in selected_ids if q_id in id_to_q]

    if not questions:
        await callback.answer("❌ خطأ في بيانات الأسئلة.", show_alert=True)
        return

    _pending_setups.pop(owner_id, None)

    first_question = questions[0]
    questions_left = questions[1:]

    round_num = await increment_channel_round(channel_id)
    game_id = f"{channel_id}_{round_num}"

    msg_text = build_question_message(first_question, round_num, 0, QUESTION_DURATION, 1, total_rounds)
    kb = build_question_keyboard(game_id, first_question)

    try:
        sent = await bot.send_message(
            channel_id, msg_text,
            parse_mode="HTML",
            reply_markup=kb,
            disable_web_page_preview=True,
        )
    except Exception as e:
        await callback.message.edit_text(
            f"❌ فشل إرسال السؤال إلى القناة: <code>{e}</code>",
            parse_mode="HTML",
        )
        await callback.answer()
        return

    game_data: Dict[str, Any] = {
        "game_id": game_id,
        "question": shuffle_question_options(first_question),
        "round_num": round_num,
        "session_round": 1,
        "total_rounds": total_rounds,
        "message_id": sent.message_id,
        "answers": {},
        "start_time": _now(),
        "deadline": _now() + QUESTION_DURATION,
        "finished": False,
        "state": "running",
        "lock": asyncio.Lock(),
    }
    _active_games[channel_id] = game_data

    _sessions[channel_id] = {
        "session_id": game_id,
        "questions_left": questions_left,
        "current_round": 1,
        "total_rounds": total_rounds,
        "scores": {},
        "owner_id": owner_id,
        "message_id": sent.message_id,
    }

    game_data["update_task"] = asyncio.create_task(
        _live_update_task(bot, channel_id, game_id)
    )
    game_data["end_task"] = asyncio.create_task(
        _end_game(bot, channel_id, game_id)
    )

    q_ids_text = "، ".join(f"#{q['id']}" for q in questions)
    try:
        await callback.message.edit_text(
            f"✅ <b>انطلقت المسابقة</b>\n\n"
            f"{E.MEGAPHONE} القناة: <b>{html.escape(setup['channel_name'])}</b>\n"
            f"{E.NUMBERS} عدد الجولات: <b>{total_rounds}</b>\n"
            f"{E.CLIP} الأسئلة: <b>{q_ids_text}</b>\n\n"
            f"⏱ مدة كل سؤال: <b>{QUESTION_DURATION}</b> ثانية\n"
            f"⏭ فترة الانتظار بين الجولات: <b>{BETWEEN_ROUNDS_DELAY}</b> ثانية",
            parse_mode="HTML",
        )
    except Exception:
        pass
    await callback.answer("🚀 انطلقت المسابقة")


# ─────────────────────────────────────────────────────────────
# معالج الإجابات
# ─────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("cquiz_ans:"))
async def on_answer(callback: CallbackQuery, bot: Bot):
    _, game_id, chosen = callback.data.split(":")
    user = callback.from_user

    game = None
    channel_id = None
    for cid, g in _active_games.items():
        if g.get("game_id") == game_id:
            game = g
            channel_id = cid
            break

    if not game:
        await callback.answer("⌛ انتهت الجولة", show_alert=False)
        return

    uid = user.id

    async with game["lock"]:
        if game.get("finished") or game.get("state") != "running":
            await callback.answer("⌛ انتهت الجولة", show_alert=False)
            return

        elapsed = _now() - game["start_time"]
        if elapsed >= QUESTION_DURATION:
            await callback.answer("⌛ انتهى وقت الجولة", show_alert=False)
            return

        if uid in game["answers"]:
            prev = game["answers"][uid]["answer"]
            prev_label = OPTION_LABELS.get(prev, prev)
            await callback.answer(
                f"✋ لقد أجبت بالفعل بـ ({prev_label}) — لا يمكن التغيير.",
                show_alert=True,
            )
            return

        correct_key = game["question"]["answer"]
        is_correct = chosen == correct_key
        session = _sessions.get(channel_id, {})
        previous_score = session.get("scores", {}).get(uid, {})
        current_streak = previous_score.get("streak", 0)
        points = calculate_points(elapsed, current_streak) if is_correct else 0

        game["answers"][uid] = {
            "answer": chosen,
            "time": round(elapsed, 2),
            "name": clean_player_name(user.first_name or user.full_name or "مجهول", 40),
            "username": user.username or "",
            "points": points,
        }

    chosen_label = OPTION_LABELS.get(chosen, chosen)
    chosen_text = game["question"]["options"].get(chosen, chosen)

    if is_correct:
        rank = sum(1 for info in game["answers"].values() if info["answer"] == correct_key)
        rank_emoji = RANK_MEDALS.get(rank, f"#{rank}")
        speed_msg = (
            "⚡ سريع جداً" if elapsed <= 5
            else "🎯 ممتاز" if elapsed <= 15
            else "👍 جيد"
        )
        await callback.answer(
            f"✅ إجابة صحيحة {speed_msg}\n"
            f"{rank_emoji} أنت في المرتبة {rank}\n"
            f"+{points} نقطة",
            show_alert=True,
        )
    else:
        await callback.answer(
            f"❌ إجابة خاطئة\n"
            f"اخترت: {chosen_label}) {chosen_text}",
            show_alert=True,
        )


@router.callback_query(F.data.startswith("cquiz_lb:"))
async def on_leaderboard(callback: CallbackQuery, bot: Bot):
    _, game_id = callback.data.split(":", 1)

    channel_id = None
    for cid, g in _active_games.items():
        if g.get("game_id") == game_id:
            channel_id = cid
            break

    if channel_id is None and callback.message:
        channel_id = callback.message.chat.id

    if not channel_id:
        await callback.answer("لا يمكن تحديد القناة.", show_alert=True)
        return

    lb_msg = await build_leaderboard_message(channel_id)
    await callback.answer()
    try:
        await callback.message.reply(
            lb_msg,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
    except Exception:
        board = await get_channel_leaderboard(channel_id, limit=5)
        if board:
            short = "\n".join(
                f"{RANK_MEDALS.get(i+1, str(i+1))} {html.escape(p['first_name'])} — {p['total_points']} نقطة"
                for i, p in enumerate(board)
            )
            await callback.answer(f"🏆 المتصدرون:\n{short}", show_alert=True)
        else:
            await callback.answer("لا توجد بيانات بعد.", show_alert=True)


# ─────────────────────────────────────────────────────────────
# أمر لوحة المتصدرين
# ─────────────────────────────────────────────────────────────

@router.message(Command("cquiz_lb", "channel_leaderboard"))
async def cmd_channel_leaderboard(message: types.Message, bot: Bot):
    if not message.from_user or message.from_user.id != OWNER_ID:
        await message.answer("⛔ هذا الأمر للمالك فقط.")
        return

    parts = message.text.split(maxsplit=1)
    target = parts[1].strip() if len(parts) > 1 else CHANNEL_ID

    try:
        chat = await bot.get_chat(target)
        channel_id = chat.id
    except Exception as e:
        await message.answer(f"❌ لا أستطيع الوصول إلى القناة: <code>{e}</code>", parse_mode="HTML")
        return

    lb_msg = await build_leaderboard_message(channel_id)
    await message.answer(lb_msg, parse_mode="HTML", disable_web_page_preview=True)


def register(dp):
    dp.include_router(router)
