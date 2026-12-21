"""
لعبة حيوان جماد — وضعان:

1) المجموعات (شات): أحد الأعضاء يكتب «حيوان جماد». البوت يختار فئة وحرفاً
   عشوائياً ويرسل السؤال. أول من يجيب صحيحاً في نفس الشات يفوز،
   ويرد البوت فقط على الإجابة الصحيحة (يتجاهل الإجابات الخاطئة).

2) القنوات (زر): البوت ينشر السؤال مع زر «📨 أرسل الإجابة» يفتح خاص
   البوت عبر deep link. كل مستخدم يرسل إجابته في الخاص. أول إجابة
   صحيحة تفوز، ويُحدِّث البوت رسالة القناة معلناً الفائز بمنشن.
"""
import asyncio
import html
import logging
import random
import re
import time
import uuid
from typing import Dict, Any

from aiogram import Router, F, types
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    CallbackQuery,
)

from SCR.games.animaljamad.data import ANSWERS, CATEGORIES, letters_with_answers
from SCR.games.common import get_bot, get_bot_username, update_game_stats
from SCR.utils.emojis import E

logger = logging.getLogger(__name__)
router = Router(name="animaljamad")


# مدة كل جولة بالثواني
ROUND_DURATION = 60

# معرّف اللعبة في إحصائيات قاعدة البيانات
GAME_KEY = "animaljamad"

# المجموعات النشطة: chat_id -> game data
_group_games: Dict[int, Dict[str, Any]] = {}

# قنوات نشطة: token -> game data
_channel_games: Dict[str, Dict[str, Any]] = {}

# أوقات تبريد لكل شات لمنع السبام
_cooldowns: Dict[int, float] = {}
COOLDOWN_SECONDS = 3


# ─────────────────────────────────────────────────────────────
# أدوات تطبيع النص العربي للمقارنة
# ─────────────────────────────────────────────────────────────

_DIACRITICS = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]")


def normalize(text: str) -> str:
    """تطبيع نص عربي للمقارنة: إزالة الحركات والتطويل وتوحيد الحروف المتشابهة."""
    if not text:
        return ""
    s = _DIACRITICS.sub("", text)
    s = s.replace("ـ", "")
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا")
    s = s.replace("ؤ", "و").replace("ئ", "ي")
    s = s.replace("ة", "ه")
    s = s.replace("ى", "ي")
    s = re.sub(r"[^\w\s]", "", s, flags=re.UNICODE)
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


def _build_normalized_answer_set(category: str, letter: str) -> set[str]:
    return {normalize(a) for a in ANSWERS.get(letter, {}).get(category, [])}


# تتبّع الأسئلة المستخدمة لكل شات/قناة لتجنّب التكرار خلال نفس الجلسة
_used_rounds: dict[int, set[tuple[str, str]]] = {}
_used_answers: dict[int, dict[tuple[str, str], set[str]]] = {}


def _all_pairs() -> list[tuple[str, str]]:
    """جميع أزواج (الفئة، الحرف) التي لديها إجابات."""
    pairs = []
    for cat in CATEGORIES:
        for letter in letters_with_answers(cat):
            pairs.append((cat, letter))
    return pairs


def _pick_round(chat_id: int | None = None) -> tuple[str, str]:
    """يختار فئة وحرفاً جديدَين (لم يُستخدما في هذا الشات)."""
    all_pairs = _all_pairs()
    used = _used_rounds.setdefault(chat_id, set()) if chat_id is not None else set()

    available = [p for p in all_pairs if p not in used]
    if not available:
        # استُنفدت كل الأسئلة → نبدأ دورة جديدة
        used.clear()
        available = list(all_pairs)

    category, letter = random.choice(available)
    if chat_id is not None:
        used.add((category, letter))
    return category, letter


def _pick_answer_for_round(chat_id: int | None, category: str, letter: str) -> tuple[str, str]:
    raw_answers = ANSWERS.get(letter, {}).get(category, [])
    if not raw_answers:
        fallback = ANSWERS["ا"]["حيوان"][0]
        return fallback, normalize(fallback)

    used_map = _used_answers.setdefault(chat_id, {}) if chat_id is not None else {}
    used = used_map.setdefault((category, letter), set()) if chat_id is not None else set()
    fresh = [a for a in raw_answers if normalize(a) not in used]
    if not fresh:
        if chat_id is not None:
            used.clear()
        fresh = list(raw_answers)
    answer = random.choice(fresh)
    norm = normalize(answer)
    if chat_id is not None:
        used.add(norm)
    return answer, norm


def _user_mention(user) -> str:
    name = html.escape((user.first_name or "لاعب")[:32])
    return f'<a href="tg://user?id={user.id}">{name}</a>'


# ─────────────────────────────────────────────────────────────
# نمط المجموعات (شات)
# ─────────────────────────────────────────────────────────────

GROUP_TRIGGERS = {
    "حيوان جماد", "حيوان جماد نبات", "حيوان جماد نبات بلاد",
    "حيوان_جماد",
}
_GROUP_TRIGGERS_NORM = {normalize(t) for t in GROUP_TRIGGERS}


async def _aj_group_filter(message: Message) -> bool:
    """فلتر يُطابق فقط: (أ) كلمة تشغيل اللعبة، أو (ب) وجود جولة نشطة في الشات.
    أي رسالة أخرى لا تُطابق فيتركها aiogram لتمر للمعالجات التالية."""
    if not message.text or not message.from_user:
        return False
    if message.chat.id in _group_games and not _group_games[message.chat.id].get("finished"):
        return True
    return normalize(message.text) in _GROUP_TRIGGERS_NORM


async def _group_round_timeout(chat_id: int, game_id: str):
    try:
        await asyncio.sleep(ROUND_DURATION)
    except asyncio.CancelledError:
        return
    game = _group_games.get(chat_id)
    if not game or game.get("game_id") != game_id or game.get("finished"):
        return
    game["finished"] = True
    correct = ", ".join(game["raw_answers"][:8])
    text = (
        f"⏰ انتهى الوقت\n\n"
        f"السؤال كان: <b>{game['category']}</b> بحرف الـ <b>«{game['letter']}»</b>\n"
        f"<blockquote>من الإجابات الصحيحة: {correct}</blockquote>\n\n"
        f"😅 لم يجب أحد بشكل صحيح. حاولوا مرة أخرى"
    )
    try:
        bot = get_bot()
        await bot.send_message(chat_id, text, parse_mode="HTML")
    except Exception as e:
        logger.debug(f"timeout send fail: {e}")
    _group_games.pop(chat_id, None)


@router.message(F.chat.type.in_({"group", "supergroup", "private"}), _aj_group_filter)
async def group_message_handler(message: Message):
    """معالج الرسائل في المجموعات: يُشغِّل اللعبة عند كلمة التشغيل، أو يفحص الإجابة إن كانت هناك جولة نشطة."""
    if not message.text:
        return

    text_norm = normalize(message.text)

    # 1) فحص الإجابة إن كانت هناك جولة جارية في هذا الشات
    game = _group_games.get(message.chat.id)
    if game and not game.get("finished"):
        if text_norm in game["answers"]:
            game["finished"] = True
            timer = game.get("timer")
            if timer:
                timer.cancel()
            elapsed = time.time() - game["start_time"]
            mention = _user_mention(message.from_user)
            try:
                await update_game_stats(message.from_user.id, message.chat.id, GAME_KEY, True)
            except Exception:
                pass
            try:
                await message.reply(
                    f"🏆 <b>الفائز:</b> {mention}\n\n"
                    f"✅ <b>الإجابة:</b> <code>{html.escape(message.text.strip())}</code>\n"
                    f"⏱ <b>الوقت:</b> {elapsed:.1f} ثانية\n\n"
                    f"<i>اكتب «حيوان جماد» لجولة جديدة</i>",
                    parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"reply winner fail: {e}")
            _group_games.pop(message.chat.id, None)
            return
        # إجابة خاطئة → تجاهل صامت
        return

    # 2) محاولة بدء جولة جديدة
    if text_norm in {normalize(t) for t in GROUP_TRIGGERS}:
        # تبريد بسيط
        last = _cooldowns.get(message.chat.id, 0)
        if time.time() - last < COOLDOWN_SECONDS:
            return
        _cooldowns[message.chat.id] = time.time()

        if message.chat.id in _group_games:
            return  # جولة جارية بالفعل

        category, letter = _pick_round(message.chat.id)
        raw_answers = ANSWERS[letter][category]
        ans_set = _build_normalized_answer_set(category, letter)
        game_id = uuid.uuid4().hex[:8]
        game = {
            "game_id": game_id,
            "category": category,
            "letter": letter,
            "answers": ans_set,
            "raw_answers": raw_answers,
            "start_time": time.time(),
            "finished": False,
            "timer": None,
        }
        _group_games[message.chat.id] = game

        try:
            await message.answer(
                f"🎮 <b>لعبة حيوان جماد</b>\n\n"
                f"<blockquote>📌 <b>{category}</b> بحرف الـ «<b>{letter}</b>»</blockquote>\n\n"
                f"⚡ <b>أول من يجيب الإجابة الصحيحة يفوز</b>\n"
                f"⏱ {ROUND_DURATION} ثانية",
                parse_mode="HTML",
            )
        except Exception as e:
            logger.debug(f"start round send fail: {e}")
            _group_games.pop(message.chat.id, None)
            return

        game["timer"] = asyncio.create_task(_group_round_timeout(message.chat.id, game_id))


# ─────────────────────────────────────────────────────────────
# نمط القنوات (زر يُفتح في الخاص)
# ─────────────────────────────────────────────────────────────

async def _channel_round_timeout(token: str, delay: float | None = None):
    try:
        timeout = ROUND_DURATION + 30 if delay is None else max(0.0, delay)
        await asyncio.sleep(timeout)  # وقت أطول لأن الإجابة في الخاص
    except asyncio.CancelledError:
        return
    game = _channel_games.get(token)
    if not game:
        return
    if game.get("finished"):
        _channel_games.pop(token, None)
        return
    game["finished"] = True
    correct = ", ".join(game["raw_answers"][:8])
    text = (
        f"⏰ <b>انتهت اللعبة</b>\n\n"
        f"📌 <b>{game['category']}</b> بحرف الـ «<b>{game['letter']}</b>»\n"
        f"<blockquote>من الإجابات الصحيحة: {correct}</blockquote>\n\n"
        f"😅 لم يفز أحد هذه المرة."
    )
    _replay_kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🎮 العب مرة أخرى", switch_inline_query="", style="primary")
    ]])
    try:
        bot = get_bot()
        if game.get("inline_message_id"):
            await bot.edit_message_text(
                inline_message_id=game["inline_message_id"],
                text=text,
                reply_markup=_replay_kb,
                parse_mode="HTML",
            )
        elif game.get("channel_id") and game.get("message_id"):
            await bot.edit_message_text(
                chat_id=game["channel_id"],
                message_id=game["message_id"],
                text=text,
                reply_markup=_replay_kb,
                parse_mode="HTML",
            )
    except Exception as e:
        logger.debug(f"channel/inline timeout edit fail: {e}")
    _channel_games.pop(token, None)


async def start_channel_round(channel_id: int) -> bool:
    """يبدأ جولة في قناة (يُستدعى من معالج رسائل القنوات أو أمر إداري)."""
    bot = get_bot()
    bot_username = await get_bot_username()
    category, letter = _pick_round(channel_id)
    raw_answers = ANSWERS[letter][category]
    ans_set = _build_normalized_answer_set(category, letter)
    token = uuid.uuid4().hex[:10]

    text = (
        f"🎮 <b>لعبة حيوان جماد</b>\n\n"
        f"<blockquote>📌 <b>{category}</b> بحرف الـ «<b>{letter}</b>»</blockquote>\n\n"
        f"📨 اضغط الزر أدناه وأرسل إجابتك في الخاص.\n"
        f"⚡ <b>أول إجابة صحيحة تفوز</b>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="📨 أرسل الإجابة",
            url=f"https://t.me/{bot_username}?start=aj_{token}", style="primary")
    ]])
    try:
        sent = await bot.send_message(channel_id, text, parse_mode="HTML", reply_markup=kb)
    except Exception as e:
        logger.warning(f"channel post fail {channel_id}: {e}")
        return False

    game = {
        "token": token,
        "channel_id": channel_id,
        "message_id": sent.message_id,
        "category": category,
        "letter": letter,
        "answers": ans_set,
        "raw_answers": raw_answers,
        "start_time": time.time(),
        "finished": False,
        "timer": None,
    }
    _channel_games[token] = game
    game["timer"] = asyncio.create_task(_channel_round_timeout(token))
    return True


@router.channel_post(F.text)
async def channel_post_handler(message: Message):
    """عند نشر «حيوان جماد» في القناة، البوت ينشر سؤالاً جديداً."""
    if not message.text:
        return
    text_norm = normalize(message.text)
    if text_norm in {normalize(t) for t in GROUP_TRIGGERS}:
        last = _cooldowns.get(message.chat.id, 0)
        if time.time() - last < COOLDOWN_SECONDS:
            return
        _cooldowns[message.chat.id] = time.time()
        await start_channel_round(message.chat.id)


async def handle_animaljamad_start(message: Message, state: FSMContext, token: str):
    """يُستدعى من SCR/handlers/start.py عند فتح رابط aj_<token>."""
    game = _channel_games.get(token)
    if not game:
        await message.answer(
            "⌛ هذه الجولة انتهت أو لم تعد متاحة.\n"
            "ابحث عن جولة جديدة في القناة"
        )
        return
    if game.get("finished"):
        await message.answer("⌛ هذه الجولة انتهت بالفعل.")
        return

    # خزّن للمستخدم رمز الجولة الذي ينتظر إجابته
    await state.update_data(animaljamad_token=token)
    await message.answer(
        f"🎯 <b>أرسل إجابتك الآن:</b>\n\n"
        f"<blockquote>📌 <b>{game['category']}</b> بحرف الـ «<b>{game['letter']}</b>»</blockquote>\n\n"
        f"✏️ اكتب إجابتك في رسالة واحدة. أول إجابة صحيحة تفوز",
        parse_mode="HTML",
    )


async def _aj_private_filter(message: Message, state: FSMContext) -> bool:
    """يُطابق فقط إذا كان المستخدم في جلسة جواب لعبة حيوان جماد نشطة."""
    if not message.text or message.text.startswith("/"):
        return False
    # اترك كلمات تشغيل اللعبة تمر إلى معالج بدء جولة خاصة
    if normalize(message.text) in _GROUP_TRIGGERS_NORM:
        return False
    try:
        data = await state.get_data()
    except Exception:
        return False
    token = data.get("animaljamad_token")
    if not token:
        return False
    game = _channel_games.get(token)
    return bool(game and not game.get("finished"))


@router.message(F.chat.type == "private", _aj_private_filter)
async def private_answer_handler(message: Message, state: FSMContext):
    """يلتقط إجابات لعبة حيوان جماد المُرسَلة في الخاص ضمن جولة قناة."""
    data = await state.get_data()
    token = data.get("animaljamad_token")
    if not token:
        return
    game = _channel_games.get(token)
    if not game:
        await state.update_data(animaljamad_token=None)
        return
    if game.get("finished"):
        await message.answer("⌛ هذه الجولة انتهت — لم تعد إجابتك مقبولة.")
        await state.update_data(animaljamad_token=None)
        return

    answer_norm = normalize(message.text)
    if answer_norm in game["answers"]:
        # فوز
        game["finished"] = True
        timer = game.get("timer")
        if timer:
            timer.cancel()
        await state.update_data(animaljamad_token=None)
        elapsed = time.time() - game["start_time"]
        mention = _user_mention(message.from_user)

        try:
            await update_game_stats(message.from_user.id, 0, GAME_KEY, True)
        except Exception:
            pass

        # عدّل رسالة القناة أو رسالة الـ inline
        new_text = (
            f"🏁 <b>انتهت الجولة</b>\n\n"
            f"<blockquote>📌 <b>{game['category']}</b> بحرف الـ «<b>{game['letter']}</b>»</blockquote>\n\n"
            f"🏆 <b>الفائز:</b> {mention}\n"
            f"✅ <b>الإجابة:</b> <code>{html.escape(message.text.strip())}</code>\n"
            f"⏱ <b>الوقت:</b> {elapsed:.1f} ثانية"
        )
        _replay_kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🎮 العب مرة أخرى", switch_inline_query="", style="primary")
        ]])
        try:
            bot = get_bot()
            if game.get("inline_message_id"):
                await bot.edit_message_text(
                    inline_message_id=game["inline_message_id"],
                    text=new_text,
                    reply_markup=_replay_kb,
                    parse_mode="HTML",
                )
            elif game.get("channel_id") and game.get("message_id"):
                await bot.edit_message_text(
                    chat_id=game["channel_id"],
                    message_id=game["message_id"],
                    text=new_text,
                    reply_markup=_replay_kb,
                    parse_mode="HTML",
                )
        except Exception as e:
            logger.debug(f"edit channel/inline winner fail: {e}")

        await message.answer(
            f"🎉 <b>فزت بالجولة</b>\n\n"
            f"تم تحديث منشور القناة وإعلان فوزك للجميع. 🏆",
            parse_mode="HTML",
        )
        _channel_games.pop(token, None)
    else:
        # إجابة خاطئة → نخبر اللاعب فقط (لا يُرى في القناة)
        try:
            await message.reply("❌ إجابة خاطئة، حاول مرة أخرى")
        except Exception:
            pass


# ─────────────────────────────────────────────────────────────
# تسجيل
# ─────────────────────────────────────────────────────────────

@router.callback_query(F.data == "game_animaljamad")
async def animaljamad_button(callback: CallbackQuery):
    """زر «حيوان جماد» من القائمة الرئيسية."""
    chat = callback.message.chat
    if chat.type in ("group", "supergroup"):
        # ابدأ جولة فعلية في المجموعة
        if chat.id in _group_games and not _group_games[chat.id].get("finished"):
            await callback.answer("⚠️ هناك جولة جارية بالفعل", show_alert=True)
            return
        category, letter = _pick_round(chat.id)
        raw_answers = ANSWERS[letter][category]
        ans_set = _build_normalized_answer_set(category, letter)
        game_id = uuid.uuid4().hex[:8]
        _group_games[chat.id] = {
            "game_id": game_id,
            "category": category,
            "letter": letter,
            "answers": ans_set,
            "raw_answers": raw_answers,
            "start_time": time.time(),
            "finished": False,
            "timer": None,
        }
        try:
            await callback.message.answer(
                f"🎮 <b>لعبة حيوان جماد</b>\n\n"
                f"<blockquote>📌 <b>{category}</b> بحرف الـ «<b>{letter}</b>»</blockquote>\n\n"
                f"⚡ <b>أول من يجيب الإجابة الصحيحة يفوز</b>\n"
                f"⏱ {ROUND_DURATION} ثانية",
                parse_mode="HTML",
            )
        except Exception:
            _group_games.pop(chat.id, None)
            await callback.answer("تعذّر بدء الجولة", show_alert=True)
            return
        if chat.id in _group_games:
            _group_games[chat.id]["timer"] = asyncio.create_task(
                _group_round_timeout(chat.id, game_id)
            )
        await callback.answer()
    else:
        # في الخاص: ابدأ جولة فردية مباشرةً
        if chat.id in _group_games and not _group_games[chat.id].get("finished"):
            await callback.answer("⚠️ لديك جولة جارية بالفعل", show_alert=True)
            return
        category, letter = _pick_round(chat.id)
        raw_answers = ANSWERS[letter][category]
        ans_set = _build_normalized_answer_set(category, letter)
        game_id = uuid.uuid4().hex[:8]
        _group_games[chat.id] = {
            "game_id": game_id,
            "category": category,
            "letter": letter,
            "answers": ans_set,
            "raw_answers": raw_answers,
            "start_time": time.time(),
            "finished": False,
            "timer": None,
        }
        try:
            await callback.message.answer(
                f"🎮 <b>لعبة حيوان جماد</b>\n\n"
                f"<blockquote>📌 <b>{category}</b> بحرف الـ «<b>{letter}</b>»</blockquote>\n\n"
                f"⚡ <b>اكتب إجابة صحيحة لتفوز</b>\n"
                f"⏱ {ROUND_DURATION} ثانية",
                parse_mode="HTML",
            )
        except Exception:
            _group_games.pop(chat.id, None)
            await callback.answer("تعذّر بدء الجولة", show_alert=True)
            return
        if chat.id in _group_games:
            _group_games[chat.id]["timer"] = asyncio.create_task(
                _group_round_timeout(chat.id, game_id)
            )
        await callback.answer()


def register(dp):
    dp.include_router(router)
