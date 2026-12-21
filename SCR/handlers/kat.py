import html
import json
import logging
import os
import random
from pathlib import Path

from aiogram import F, types
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import ReplyParameters

from SCR.data.kat_questions import QUESTIONS

_logger = logging.getLogger(__name__)

_QUESTIONS = list(dict.fromkeys(QUESTIONS))
# مسار مطلق بجانب هذا الملف → لا يتأثر بمجلد التشغيل الحالي
_STORAGE_PATH = Path(__file__).resolve().parent.parent.parent / "logs" / "kat_used_questions.json"
_USED_QUESTIONS: dict[int, set[int]] = {}
_STORAGE_LOADED = False
_LAST_MESSAGE_BY_CHAT: dict[int, int] = {}
_DECORATIONS = [
    "✦", "❖", "◈", "⟡", "✧", "◆", "❃",
    "✿", "❈", "⬥", "◉", "✻", "❋", "✾", "◇",
]


def _load_used_questions() -> None:
    global _STORAGE_LOADED
    if _STORAGE_LOADED:
        return

    _STORAGE_LOADED = True
    if not _STORAGE_PATH.exists():
        return

    try:
        data = json.loads(_STORAGE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return

    if not isinstance(data, dict):
        return

    for chat_id, indexes in data.items():
        try:
            numeric_chat_id = int(chat_id)
        except (TypeError, ValueError):
            continue

        if not isinstance(indexes, list):
            continue

        valid_indexes = {
            index for index in indexes
            if isinstance(index, int) and 0 <= index < len(_QUESTIONS)
        }
        if valid_indexes:
            _USED_QUESTIONS[numeric_chat_id] = valid_indexes


def _save_used_questions() -> None:
    try:
        _STORAGE_PATH.parent.mkdir(parents=True, exist_ok=True)
        data = {
            str(chat_id): sorted(indexes)
            for chat_id, indexes in _USED_QUESTIONS.items()
            if indexes
        }
        temp_path = _STORAGE_PATH.with_suffix(".tmp")
        temp_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(temp_path, _STORAGE_PATH)
    except OSError as e:
        _logger.warning(f"تعذّر حفظ أسئلة كت (يتابع البوت بدونها): {e}")


def _get_random_question(chat_id: int) -> str:
    _load_used_questions()
    used = _USED_QUESTIONS.setdefault(chat_id, set())

    if len(used) >= len(_QUESTIONS):
        used.clear()

    available_indexes = [index for index in range(len(_QUESTIONS)) if index not in used]
    question_index = random.choice(available_indexes)
    used.add(question_index)
    _save_used_questions()
    return _QUESTIONS[question_index]


def _get_user_mention(user: types.User | None) -> str:
    if not user:
        return ""
    if user.username:
        return f"@{html.escape(user.username)}"
    name = user.first_name + (f" {user.last_name}" if user.last_name else "")
    return f'<a href="tg://user?id={user.id}">{html.escape(name)}</a>'


def _format_response(question: str, mention: str) -> str:
    decoration = random.choice(_DECORATIONS)
    question_block = f"<blockquote><b>{html.escape(question)}</b></blockquote>"

    if mention:
        formats = [
            f"{decoration} {mention}\n\n{question_block}",
            f"{mention} {decoration}\n\n{question_block}",
            f"{decoration}\n{mention}\n\n{question_block}",
            f"{mention}\n\n{question_block}",
            f"{decoration} {mention} {decoration}\n\n{question_block}",
        ]
        return random.choice(formats)

    return f"{decoration}\n\n{question_block}"


def _is_kat_text(text: str | None) -> bool:
    return bool(text and text.strip() == "كت")


async def _send_kat_question(bot, message: types.Message, mention_user: types.User | None = None) -> None:
    chat_id = message.chat.id
    question = _get_random_question(chat_id)
    mention = _get_user_mention(mention_user)
    response = _format_response(question, mention)

    try:
        sent = await bot.send_message(
            chat_id=chat_id,
            text=response,
            parse_mode="HTML",
            reply_parameters=ReplyParameters(message_id=message.message_id),
        )
        _LAST_MESSAGE_BY_CHAT[chat_id] = sent.message_id
    except TelegramBadRequest as e:
        err = str(e)
        if "administrator" in err or "need administrator rights" in err:
            _logger.debug(f"[KAT] البوت ليس مشرفاً في القناة {chat_id} — تجاهل")
        elif "TOPIC_ID_REQUIRED" in err:
            _logger.debug(f"[KAT] مجموعة مواضيع بدون thread_id في {chat_id} — تجاهل")
        else:
            _logger.warning(f"[KAT] فشل إرسال السؤال في {chat_id}: {e}")


def register_kat_handlers(dp, bot):
    @dp.message(Command("skip"))
    async def skip_question(message: types.Message):
        await _send_kat_question(bot, message, message.from_user)

    @dp.message(F.text.func(_is_kat_text) | F.caption.func(_is_kat_text))
    async def kat_message(message: types.Message):
        await _send_kat_question(bot, message, message.from_user)

    @dp.channel_post(F.text.func(_is_kat_text) | F.caption.func(_is_kat_text))
    async def kat_channel_post(message: types.Message):
        await _send_kat_question(bot, message)
