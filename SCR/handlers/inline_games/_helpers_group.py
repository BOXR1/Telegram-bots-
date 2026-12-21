"""
ألعاب جماعية في الـ inline — أول إجابة صحيحة في الخاص تفوز
يعمل بنفس آلية «حيوان جماد» الإنلاين.
"""
import asyncio
import html
import json
import os
import random
import re
import time
from typing import Any, Dict, Optional, Tuple
from SCR.utils.emojis import E

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from SCR.games.common import get_bot
from SCR.games._phrases import timeout_line, win_line


router = Router()

ROUND_DURATION = 60
ROUND_TTL = ROUND_DURATION + 30
MAX_INLINE_GROUP_GAMES = 2000
inline_group_games: Dict[str, Dict[str, Any]] = {}
_cleanup_task: asyncio.Task | None = None

# قفل لكل جلسة لمنع سباق الإجابات (race condition)
_session_locks: Dict[str, asyncio.Lock] = {}


def _get_lock(token: str) -> asyncio.Lock:
    lock = _session_locks.get(token)
    if lock is None:
        lock = asyncio.Lock()
        _session_locks[token] = lock
    return lock


def _drop_lock(token: str):
    _session_locks.pop(token, None)


def _purge_expired_rounds(now: float | None = None) -> int:
    """Remove rounds that were never selected or already timed out."""
    now = time.time() if now is None else now
    removed = 0
    for token, game in list(inline_group_games.items()):
        started = game.get("start_time", now)
        try:
            expired = now - float(started) >= ROUND_TTL
        except (TypeError, ValueError):
            expired = True
        if not expired:
            continue
        timer = game.get("timer")
        if isinstance(timer, asyncio.Task) and not timer.done():
            timer.cancel()
        inline_group_games.pop(token, None)
        _drop_lock(token)
        removed += 1
    return removed


def _enforce_capacity() -> None:
    """Prevent inline-query traffic from creating an unbounded store."""
    while len(inline_group_games) >= MAX_INLINE_GROUP_GAMES:
        oldest_token, _ = min(
            inline_group_games.items(),
            key=lambda pair: pair[1].get("start_time", 0),
        )
        old_game = inline_group_games.pop(oldest_token, None)
        if old_game:
            timer = old_game.get("timer")
            if isinstance(timer, asyncio.Task) and not timer.done():
                timer.cancel()
        _drop_lock(oldest_token)


async def _cleanup_loop() -> None:
    while True:
        try:
            await asyncio.sleep(30)
            _purge_expired_rounds()
        except asyncio.CancelledError:
            return
        except Exception:
            # Cleanup must never interfere with inline game handlers.
            continue


def _ensure_cleanup_task() -> None:
    global _cleanup_task
    if _cleanup_task is not None and not _cleanup_task.done():
        return
    try:
        _cleanup_task = asyncio.create_task(
            _cleanup_loop(), name="inline_group_games_cleanup"
        )
    except RuntimeError:
        # The module can be imported before an event loop exists.
        _cleanup_task = None


def rearm_group_timers() -> int:
    """Drop stale rounds and restore selected-round timers after restart."""
    _ensure_cleanup_task()
    _purge_expired_rounds()
    restored = 0
    for token, game in list(inline_group_games.items()):
        if game.get("finished") or not game.get("inline_message_id"):
            continue
        timer = game.get("timer")
        if isinstance(timer, asyncio.Task) and not timer.done():
            continue
        game["timer"] = asyncio.create_task(
            _round_timeout(token), name=f"inline_group_timeout_{token}"
        )
        restored += 1
    return restored


def _norm(text: str) -> str:
    if not text:
        return ""
    s = text.strip().lower()
    s = re.sub(r"[\u064B-\u0652\u0670]", "", s)
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    s = s.replace("ة", "ه").replace("ى", "ي")
    s = s.replace("ؤ", "و").replace("ئ", "ي")
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"[^\w\s\u0600-\u06FF]", "", s)
    return s.strip()


# ─────────────────── pickers ───────────────────

def _pick_flag() -> Tuple[str, str, set, str]:
    from SCR.games.flag.data import flags_data
    item = random.choice(flags_data)
    display = f"{item['flag']}  ما اسم هذه الدولة؟"
    answers = {_norm(item["country"])}
    return display, item["country"], answers, "خمن العلم"


def _pick_scramble() -> Tuple[str, str, set, str]:
    from SCR.games.scramble.data import words_list
    word = random.choice(words_list)
    letters = list(word)
    random.shuffle(letters)
    while "".join(letters) == word and len(set(letters)) > 1:
        random.shuffle(letters)
    scrambled = " ".join(letters)
    display = f"رتّب الحروف لتكوين كلمة:\n<b>{scrambled}</b>"
    return display, word, {_norm(word)}, "ترتيب الحروف"


def _pick_math() -> Tuple[str, str, set, str]:
    a = random.randint(1, 50)
    b = random.randint(1, 50)
    op = random.choice(["+", "-", "×"])
    if op == "+":
        ans = a + b
    elif op == "-":
        ans = a - b
    else:
        ans = a * b
    display = f"كم يساوي:\n<b>{a} {op} {b} = ؟</b>"
    return display, str(ans), {str(ans)}, "الرياضيات"


def _pick_speed() -> Tuple[str, str, set, str]:
    from SCR.games.speed_typing.data import speed_typing_words
    phrase = random.choice(speed_typing_words)
    display = f"اكتب هذه الجملة بسرعة:\n<b>{phrase}</b>"
    return display, phrase, {_norm(phrase)}, "الكتابة السريعة"


def _pick_translation() -> Tuple[str, str, set, str]:
    from SCR.games.translation.data import translation_data
    item = random.choice(translation_data)
    display = f"ترجم إلى العربية:\n<b>{item['english']}</b>"
    return display, item["arabic"], {_norm(item["arabic"])}, "الترجمة"


_PROVERBS_CACHE: list = []


def _load_proverbs() -> list:
    """يُحمِّل المثل من القرص مرّة واحدة فقط ويُخزِّنه في الذاكرة."""
    global _PROVERBS_CACHE
    if _PROVERBS_CACHE:
        return _PROVERBS_CACHE
    path = os.path.join(
        os.path.dirname(__file__), "..", "..", "games", "proverbs", "proverbs.json"
    )
    try:
        with open(path, "r", encoding="utf-8") as f:
            _PROVERBS_CACHE = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        import logging
        logging.getLogger(__name__).error(f"فشل تحميل proverbs.json: {e}")
        _PROVERBS_CACHE = []
    return _PROVERBS_CACHE


def _pick_proverbs() -> Tuple[str, str, set, str]:
    data = _load_proverbs()
    if not data:
        # احتياطي عند فشل التحميل
        return ("⚠️ لا يمكن تحميل بنك الأمثال", "—", {"—"}, "أكمل المثل")
    item = random.choice(data)
    display = f"أكمل المثل:\n<b>{item['prefix']} ...</b>"
    return display, item["suffix"], {_norm(item["suffix"])}, "أكمل المثل"


def _pick_odd_word() -> Tuple[str, str, set, str]:
    from SCR.games.odd_word.data import ODD_WORD_QUESTIONS
    q = random.choice(ODD_WORD_QUESTIONS)
    words = q["words"][:]
    random.shuffle(words)
    answer = q["answer"]
    hint = q.get("hint", "")
    words_line = "  ·  ".join(words)
    display = (
        f"أيّ كلمة لا تنتمي للمجموعة؟\n"
        f"<i>({hint})</i>\n\n"
        f"<blockquote expandable>{words_line}</blockquote>"
    )
    return display, answer, {answer}, "الكلمة المختلفة"


def _pick_guess_dish() -> Tuple[str, str, set, str]:
    from SCR.games.guess_dish.data import DISHES
    import re as _re

    def _n(t: str) -> str:
        s = t.strip().lower()
        s = _re.sub(r"[\u064B-\u0652\u0670]", "", s)
        s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
        s = s.replace("ة", "ه").replace("ى", "ي")
        s = s.replace("ؤ", "و").replace("ئ", "ي")
        return _re.sub(r"\s+", " ", s).strip()

    dish = random.choice(DISHES)
    bullets = "\n".join(f"• {ing}" for ing in dish["ingredients"])
    display = (
        f"ما هذه الطبخة؟\n\n"
        f"<blockquote expandable>🧂 المكونات:\n{bullets}</blockquote>"
    )
    answer = dish["answer"]
    answers = {_n(answer), _n(answer.strip())}
    for a in dish.get("aliases", []):
        answers.add(_n(a))
    return display, answer, answers, "خمّن الطبخة"


def _pick_ghayma() -> Tuple[str, str, set, str]:
    from SCR.games.ghayma.data import ghayma_data
    from SCR.games.common import used_questions
    import re as _re

    def _n(t: str) -> str:
        s = t.strip().lower()
        s = _re.sub(r"[\u064B-\u0652\u0670]", "", s)
        s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
        s = s.replace("ة", "ه").replace("ى", "ي")
        s = s.replace("ؤ", "و").replace("ئ", "ي")
        return _re.sub(r"\s+", " ", s).strip()

    _TOTAL = len(ghayma_data)
    _key = "ghayma_inline"
    if _key not in used_questions:
        used_questions[_key] = []
    seen = used_questions[_key]
    if len(seen) >= _TOTAL:
        used_questions[_key] = []
        seen = []
    available = [i for i in range(_TOTAL) if i not in seen]
    idx = random.choice(available)
    used_questions[_key].append(idx)
    item = ghayma_data[idx]

    answers = {_n(item["answer"])}
    for v in item.get("variants", []):
        answers.add(_n(v))
    display = (
        f"<b>{item['emojis']}</b>\n\n"
        f"ما معنى هذه الإيموجيات؟"
    )
    return display, item["answer"], answers, "غيمة الإيموجي"


GAME_DEFS: Dict[str, Dict[str, Any]] = {
    "flag":        {"picker": _pick_flag,        "title": "🏳️ خمن العلم",       "thumb": "1f3f3.png"},
    "scramble":    {"picker": _pick_scramble,    "title": "🔤 ترتيب الحروف",     "thumb": "1f524.png"},
    "math":        {"picker": _pick_math,        "title": f"{E.SEARCH} تحدي الرياضيات",   "thumb": "1f522.png"},
    "speed":       {"picker": _pick_speed,       "title": f"{E.ZAP} تحدي السرعة",       "thumb": "26a1.png"},
    "translation": {"picker": _pick_translation, "title": f"{E.GLOBE2} الترجمة",          "thumb": "1f310.png"},
    "proverbs":    {"picker": _pick_proverbs,    "title": f"{E.CHAT} أكمل المثل",       "thumb": "1f4ac.png"},
    "ghayma":      {"picker": _pick_ghayma,      "title": "☁️ غيمة الإيموجي",    "thumb": "2601.png"},
    "odd_word":    {"picker": _pick_odd_word,    "title": f"{E.SEARCH} الكلمة المختلفة",  "thumb": "1f50d.png"},
    "guess_dish":  {"picker": _pick_guess_dish,  "title": "🍽 خمّن الطبخة",      "thumb": "1f37d.png"},
}

GAME_DESCRIPTIONS = {
    "flag":        "اعرض علم دولة وأرسل إجابتك في الخاص — أول إجابة تفوز",
    "scramble":    "اعرض حروفاً مبعثرة وأرسل الكلمة في الخاص — أول إجابة تفوز",
    "math":        "اعرض مسألة حسابية وأرسل الإجابة في الخاص — أول إجابة تفوز",
    "speed":       "اعرض جملة وأرسلها كما هي في الخاص — أول إجابة تفوز",
    "translation": "اعرض كلمة إنجليزية وأرسل ترجمتها في الخاص — أول إجابة تفوز",
    "proverbs":    "اعرض بداية مثل وأرسل تكملته في الخاص — أول إجابة تفوز",
}


# ─── قوالب مخصّصة لكل لعبة (سؤال / فوز / انتهاء وقت) ───
GAME_TEMPLATES: Dict[str, Dict[str, str]] = {
    "flag": {
        "header":       f"{E.GLOBE} <b>خمن العلم</b>",
        "cta":          f"{E.SEARCH} <i>تعرّف على هذه الدولة · أرسل اسمها في الخاص · {E.TIMER} {{sec}}ث</i>",
        "win_header":   f"{E.TROPHY} <b>عرف العلم!</b>",
        "win_label":    f"{E.GLOBE} الدولة كانت:",
        "timeout":      "⏰ <b>العلم بقي مجهولاً — لم يتعرّف عليه أحد</b>",
        "timeout_label":f"{E.GLOBE} الدولة كانت:",
    },
    "scramble": {
        "header":       "🔤 <b>ترتيب الحروف</b>",
        "cta":          f"🧩 <i>رتّب الحروف وكوّن الكلمة · أرسلها في الخاص · {E.TIMER} {{sec}}ث</i>",
        "win_header":   f"{E.TARGET} <b>فكّ الشيفرة!</b>",
        "win_label":    f"{E.NOTE} الكلمة كانت:",
        "timeout":      "⏰ <b>الكلمة ظلت مبعثرة — لم يرتبها أحد</b>",
        "timeout_label":f"{E.NOTE} الكلمة كانت:",
    },
    "math": {
        "header":       f"{E.SEARCH} <b>تحدي الرياضيات</b>",
        "cta":          f"{E.BRAIN} <i>احسبها بسرعة وأرسل الجواب في الخاص · {E.TIMER} {{sec}}ث</i>",
        "win_header":   "🧮 <b>حاسبة بشرية!</b>",
        "win_label":    "🟰 الناتج الصحيح:",
        "timeout":      "⏰ <b>المسألة ظلت بلا حل — لم يحلها أحد</b>",
        "timeout_label":"🟰 الناتج الصحيح كان:",
    },
    "speed": {
        "header":       f"{E.ZAP} <b>تحدي السرعة</b>",
        "cta":          f"⌨️ <i>انسخ الجملة بالضبط في الخاص · الأسرع بلا أخطاء يفوز · {E.TIMER} {{sec}}ث</i>",
        "win_header":   f"{E.ZAP} <b>أصابع تلمع!</b>",
        "win_label":    "📜 الجملة كانت:",
        "timeout":      "⏰ <b>الجملة انتظرت ولا أحد كتبها</b>",
        "timeout_label":"📜 الجملة كانت:",
    },
    "translation": {
        "header":       f"{E.GLOBE2} <b>ترجمة الكلمات</b>",
        "cta":          f"🗣️ <i>ترجم الكلمة للعربية وأرسلها في الخاص · {E.TIMER} {{sec}}ث</i>",
        "win_header":   f"{E.STAR_GLOW} <b>مترجم محترف!</b>",
        "win_label":    "🇸🇦 المعنى بالعربي:",
        "timeout":      "⏰ <b>الكلمة ظلت إنجليزية — ما ترجمها أحد</b>",
        "timeout_label":"🇸🇦 الترجمة الصحيحة كانت:",
    },
    "proverbs": {
        "header":       f"{E.CHAT} <b>أكمل المثل</b>",
        "cta":          f"{E.BOOK2} <i>أكمل حكمة الأجداد وأرسلها في الخاص · {E.TIMER} {{sec}}ث</i>",
        "win_header":   f"{E.BOOK} <b>عارف بحكم الأجداد!</b>",
        "win_label":    f"{E.CHAT} المثل كاملاً:",
        "timeout":      "⏰ <b>المثل بقي ناقصاً — لم يكمله أحد</b>",
        "timeout_label":f"{E.CHAT} التكملة الصحيحة كانت:",
    },
    "ghayma": {
        "header":       "☁️ <b>غيمة الإيموجي</b>",
        "cta":          f"🤔 <i>خمّن معنى هذه الإيموجيات وأرسله في الخاص · {E.TIMER} {{sec}}ث</i>",
        "win_header":   f"{E.TARGET} <b>شاف من وراء الغيمة!</b>",
        "win_label":    "☁️ المعنى كان:",
        "timeout":      "⏰ <b>الغيمة مرّت ولم يخترق أحد سرها</b>",
        "timeout_label":"☁️ المعنى الصحيح كان:",
    },
    "odd_word": {
        "header":       f"{E.SEARCH} <b>الكلمة المختلفة</b>",
        "cta":          f"{E.BRAIN} <i>اكتشف الكلمة التي لا تنتمي وأرسلها في الخاص · أول إجابة تفوز · {E.TIMER} {{sec}}ث</i>",
        "win_header":   f"{E.TROPHY} <b>اكتشف المختلفة!</b>",
        "win_label":    f"{E.SEARCH} الكلمة المختلفة كانت:",
        "timeout":      "⏰ <b>انتهى الوقت — لم يكتشف أحد الكلمة المختلفة</b>",
        "timeout_label":f"{E.SEARCH} الكلمة المختلفة كانت:",
    },
    "guess_dish": {
        "header":       "🍽 <b>خمّن الطبخة</b>",
        "cta":          f"🍳 <i>خمّن اسم الطبخة من مكوناتها وأرسله في الخاص · أول إجابة تفوز · {E.TIMER} {{sec}}ث</i>",
        "win_header":   "👨‍🍳 <b>طباخ محترف!</b>",
        "win_label":    "🍽 الطبخة كانت:",
        "timeout":      "⏰ <b>انتهى الوقت — الطبخة ظلت مجهولة</b>",
        "timeout_label":"🍽 الطبخة الصحيحة كانت:",
    },
}


def _replay_keyboard() -> InlineKeyboardMarkup:
    """زر «العب مرة أخرى» يفتح قائمة الـinline لاختيار جولة جديدة."""
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🎮 العب مرة أخرى", switch_inline_query="",
            style="primary"),
    ]])


def _question_text(kind: str, display: str) -> str:
    tpl = GAME_TEMPLATES.get(kind, {})
    header = tpl.get("header", f"{E.GAMEPAD} <b>تحدّي</b>")
    cta = tpl.get("cta", "📨 <i>أرسل إجابتك في الخاص · أول إجابة تفوز · {{sec}}ث</i>").format(sec=ROUND_DURATION)
    # إذا كان الـ display يحتوي على blockquote لا نضيف آخر فوقه
    if "<blockquote>" in display:
        return f"{header}\n\n{display}\n\n{cta}"
    return f"{header}\n\n<blockquote>{display}</blockquote>\n\n{cta}"


def _win_text(kind: str, display: str, raw_answer: str, mention: str, elapsed: float) -> str:
    tpl = GAME_TEMPLATES.get(kind, {})
    win_header = tpl.get("win_header", f"{E.TROPHY} <b>إجابة صحيحة</b>")
    win_label = tpl.get("win_label", f"{E.CHECK} الإجابة:")
    phrase = win_line(mention)
    return (
        f"{win_header}\n\n"
        f"{display}\n\n"
        f"{win_label} <b>{html.escape(raw_answer)}</b>\n\n"
        f"{E.TROPHY} <b>الفائز:</b> {mention}\n"
        f"{E.TIMER} {elapsed:.1f} ثانية\n\n"
        f"<blockquote>{phrase}</blockquote>"
    )


def _timeout_text(kind: str, display: str, raw_answer: str) -> str:
    tpl = GAME_TEMPLATES.get(kind, {})
    timeout_header = tpl.get("timeout", "⏰ <b>انتهى الوقت</b>")
    timeout_label = tpl.get("timeout_label", f"{E.CHECK} الإجابة:")
    phrase = timeout_line()
    return (
        f"{timeout_header}\n\n"
        f"{display}\n\n"
        f"{timeout_label} <b>{html.escape(raw_answer)}</b>\n\n"
        f"<blockquote>{phrase}</blockquote>"
    )


def build_inline_message(kind: str, display: str) -> Tuple[str, InlineKeyboardMarkup, str]:
    """Returns (text, keyboard, token) for inline message."""
    from SCR.games.common import get_bot_username  # lazy
    text = _question_text(kind, display)
    return text


def make_keyboard(kind: str, token: str, bot_username: str) -> InlineKeyboardMarkup:
    # الرابط يحتوي على التوكن مباشرة (التوكن يبدأ بـ kind_ بالفعل)
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="📨 أرسل الإجابة",
            url=f"https://t.me/{bot_username}?start=gg_{token}",
            style="primary")
    ]])


def create_inline_round(kind: str) -> Tuple[str, str, str]:
    """Generates a fresh round; returns (text, token, raw_answer).
    Caller must build keyboard separately with make_keyboard(kind, token, bot_username)."""
    if kind not in GAME_DEFS:
        raise ValueError(f"unknown game kind: {kind}")
    _ensure_cleanup_task()
    _purge_expired_rounds()
    _enforce_capacity()
    display, raw_answer, ans_set, _label = GAME_DEFS[kind]["picker"]()
    token = f"{kind}_{int(time.time()*1000)}_{random.randint(1000, 9999)}"
    inline_group_games[token] = {
        "kind": kind,
        "token": token,
        "display": display,
        "raw_answer": raw_answer,
        "answers": ans_set,
        "start_time": time.time(),
        "finished": False,
        "inline_message_id": None,
        "timer": None,
    }
    text = _question_text(kind, display)
    return text, token, raw_answer


async def _round_timeout(token: str):
    try:
        game = inline_group_games.get(token)
        if not game:
            return
        started = float(game.get("start_time", time.time()))
        remaining = max(0.0, ROUND_TTL - (time.time() - started))
        await asyncio.sleep(remaining)
    except asyncio.CancelledError:
        return
    game = inline_group_games.get(token)
    if not game or game.get("finished"):
        return
    game["finished"] = True
    raw = game["raw_answer"]
    new_text = _timeout_text(game["kind"], game["display"], raw)
    try:
        bot = get_bot()
        if game.get("inline_message_id"):
            await bot.edit_message_text(
                inline_message_id=game["inline_message_id"],
                text=new_text,
                parse_mode="HTML",
                reply_markup=_replay_keyboard(),
            )
    except Exception:
        pass
    inline_group_games.pop(token, None)
    _drop_lock(token)


async def handle_group_game_start(message: Message, state: FSMContext, token: str):
    """يُستدعى من start.py عند فتح gg_<token> — التوكن هو المفتاح المباشر في inline_group_games."""
    game = inline_group_games.get(token)
    if not game or game.get("finished"):
        await message.answer(f"⌛ هذه الجولة انتهت أو لم تعد متاحة")
        return

    await state.update_data(inline_group_token=token)
    await message.answer(
        f"{E.TARGET} <b>أرسل إجابتك الآن:</b>\n\n"
        f"{game['display']}\n\n"
        f"✏️ اكتب إجابتك في رسالة واحدة · أول إجابة صحيحة تفوز",
        parse_mode="HTML",
    )


async def _private_filter(message: Message, state: FSMContext) -> bool:
    if not message.text or message.text.startswith("/"):
        return False
    try:
        data = await state.get_data()
    except Exception:
        return False
    token = data.get("inline_group_token")
    if not token:
        return False
    game = inline_group_games.get(token)
    return bool(game and not game.get("finished"))


@router.message(F.chat.type == "private", _private_filter)
async def private_answer_handler(message: Message, state: FSMContext):
    data = await state.get_data()
    token = data.get("inline_group_token")
    if not token:
        return
    game = inline_group_games.get(token)
    if not game:
        await state.update_data(inline_group_token=None)
        return
    if game.get("finished"):
        await message.answer(f"⌛ انتهت الجولة — لم تعد إجابتك مقبولة")
        await state.update_data(inline_group_token=None)
        return

    answer_norm = _norm(message.text)
    # القفل يضمن عدم وجود فائزَين متزامنَين (race condition)
    async with _get_lock(token):
        # إعادة تحميل بعد القفل
        game = inline_group_games.get(token)
        if not game or game.get("finished"):
            await state.update_data(inline_group_token=None)
            return
        if answer_norm in game["answers"]:
            game["finished"] = True
            timer = game.get("timer")
            if timer:
                timer.cancel()
            await state.update_data(inline_group_token=None)
            elapsed = time.time() - game["start_time"]

            from SCR.utils.helpers import create_user_mention
            mention = create_user_mention(message.from_user.first_name, message.from_user.id)

            new_text = _win_text(
                game["kind"], game["display"], game["raw_answer"], mention, elapsed
            )
            try:
                bot = get_bot()
                if game.get("inline_message_id"):
                    await bot.edit_message_text(
                        inline_message_id=game["inline_message_id"],
                        text=new_text,
                        parse_mode="HTML",
                        reply_markup=_replay_keyboard(),
                    )
            except Exception:
                pass

            try:
                from SCR.database import update_game_stats
                await update_game_stats(message.from_user.id, 0, game["kind"], True)
            except Exception:
                pass

            await message.answer(
                f"{E.PARTY} فزت بالجولة\nتم إعلان فوزك في الرسالة الأصلية",
                parse_mode="HTML",
            )
            inline_group_games.pop(token, None)
            _drop_lock(token)
        else:
            try:
                await message.reply(f"{E.CROSS} إجابة غير صحيحة، حاول مرة أخرى")
            except Exception:
                pass


def register(dp):
    _ensure_cleanup_task()
    dp.include_router(router)
