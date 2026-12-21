"""
معالجات وضع الـ Inline — دالة التسجيل الرئيسية
"""

import asyncio
import html
import logging
import random
import time
import uuid

from aiogram import F
from aiogram.exceptions import TelegramRetryAfter, TelegramBadRequest
from aiogram.types import (
    InlineQuery,
    InlineQueryResultArticle,
    InputTextMessageContent,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    ChosenInlineResult,
    CallbackQuery,
)

import re as _re
from aiogram.types import MessageEntity
from SCR.utils.emojis import E
from SCR.utils.emojis import strip_custom_emojis


def _utf16_len_inline(s: str) -> int:
    return sum(2 if ord(c) > 0xFFFF else 1 for c in s)


def _html_to_plain_and_entities(html_text: str) -> tuple[str, list[MessageEntity]]:
    """
    يحول HTML (مع <tg-emoji>, <b>, <i>, <u>, <s>, <blockquote>) إلى:
    - نص عادي بدون tags
    - قائمة MessageEntity صريحة
    مناسب لـ InputTextMessageContent الذي لا يدعم parse_mode+HTML بشكل موثوق للإيموجي البريميوم.
    """
    entities: list[MessageEntity] = []
    plain: list[str] = []
    pos = 0
    cur = 0  # UTF-16 offset في النص العادي
    tag_stack: list[tuple[str, int]] = []  # (entity_type, start_utf16)
    tg_emoji_pat = _re.compile(r'^tg-emoji\s+emoji-id="(\d+)"')
    html_ents = {"&lt;": "<", "&gt;": ">", "&amp;": "&", "&quot;": '"', "&#39;": "'"}

    while pos < len(html_text):
        if html_text[pos] != "<":
            # فك ترميز HTML entities بسيطة
            found_ent = False
            for esc, ch in html_ents.items():
                if html_text[pos:pos + len(esc)] == esc:
                    plain.append(ch)
                    cur += _utf16_len_inline(ch)
                    pos += len(esc)
                    found_ent = True
                    break
            if not found_ent:
                ch = html_text[pos]
                plain.append(ch)
                cur += _utf16_len_inline(ch)
                pos += 1
            continue

        close_bracket = html_text.find(">", pos)
        if close_bracket == -1:
            plain.append(html_text[pos:])
            break

        tag_inner = html_text[pos + 1:close_bracket].strip()
        pos = close_bracket + 1

        # tg-emoji: نعالجها بالكامل هنا (نبحث عن الـ fallback والـ closing tag)
        m = tg_emoji_pat.match(tag_inner)
        if m:
            emoji_id = m.group(1)
            close_tg = html_text.find("</tg-emoji>", pos)
            if close_tg == -1:
                continue
            fallback = html_text[pos:close_tg]
            # fallback قد يحتوي على HTML chars مُرمَّزة
            for esc, ch in html_ents.items():
                fallback = fallback.replace(esc, ch)
            fb_len = _utf16_len_inline(fallback)
            entities.append(MessageEntity(
                type="custom_emoji",
                offset=cur,
                length=fb_len,
                custom_emoji_id=emoji_id,
            ))
            plain.append(fallback)
            cur += fb_len
            pos = close_tg + len("</tg-emoji>")
            continue

        # opening tags
        lower = tag_inner.lower()
        if lower in ("b", "strong"):
            tag_stack.append(("bold", cur))
        elif lower in ("i", "em"):
            tag_stack.append(("italic", cur))
        elif lower == "u":
            tag_stack.append(("underline", cur))
        elif lower in ("s", "strike", "del"):
            tag_stack.append(("strikethrough", cur))
        elif lower == "blockquote" or lower.startswith("blockquote "):
            tag_stack.append(("blockquote", cur))
        elif lower == "code":
            tag_stack.append(("code", cur))
        elif lower in ("/b", "/strong"):
            for i in range(len(tag_stack) - 1, -1, -1):
                if tag_stack[i][0] == "bold":
                    _, start = tag_stack.pop(i)
                    if cur > start:
                        entities.append(MessageEntity(type="bold", offset=start, length=cur - start))
                    break
        elif lower in ("/i", "/em"):
            for i in range(len(tag_stack) - 1, -1, -1):
                if tag_stack[i][0] == "italic":
                    _, start = tag_stack.pop(i)
                    if cur > start:
                        entities.append(MessageEntity(type="italic", offset=start, length=cur - start))
                    break
        elif lower == "/u":
            for i in range(len(tag_stack) - 1, -1, -1):
                if tag_stack[i][0] == "underline":
                    _, start = tag_stack.pop(i)
                    if cur > start:
                        entities.append(MessageEntity(type="underline", offset=start, length=cur - start))
                    break
        elif lower in ("/s", "/strike", "/del"):
            for i in range(len(tag_stack) - 1, -1, -1):
                if tag_stack[i][0] == "strikethrough":
                    _, start = tag_stack.pop(i)
                    if cur > start:
                        entities.append(MessageEntity(type="strikethrough", offset=start, length=cur - start))
                    break
        elif lower in ("/blockquote",):
            for i in range(len(tag_stack) - 1, -1, -1):
                if tag_stack[i][0] == "blockquote":
                    _, start = tag_stack.pop(i)
                    if cur > start:
                        entities.append(MessageEntity(type="blockquote", offset=start, length=cur - start))
                    break
        elif lower == "/code":
            for i in range(len(tag_stack) - 1, -1, -1):
                if tag_stack[i][0] == "code":
                    _, start = tag_stack.pop(i)
                    if cur > start:
                        entities.append(MessageEntity(type="code", offset=start, length=cur - start))
                    break
        # باقي الـ tags تُتجاهل

    return "".join(plain), entities
from SCR.games.common import get_bot_username
from SCR.games.text_commands import normalize_command
from SCR.games.confession.game import get_or_create_confession_box, get_confession_box_link
from SCR.database.channels import get_user_confess_post_text
from SCR.games.channel_quiz.game import shuffle_question_options

from SCR.handlers.inline_games._state import (
    INLINE_GAMES,
    inline_pending_rooms, inline_active_games, inline_ms_games,
    inline_mill_games, inline_checkers_games, inline_xo8_games,
    inline_quiz_games, inline_multiquiz_games, inline_prepared_multiquiz,
    _TWEMOJI,
)
from SCR.handlers.inline_games._quiz_db import (
    _pick_inline_quiz_questions, _update_inline_quiz_score,
    _build_inline_quiz_global_top_text, _pick_millionaire_questions_for_user,
)
from SCR.handlers.inline_games._helpers_common import (
    _game_info, _waiting_keyboard, _started_keyboard, _waiting_text,
)
from SCR.handlers.inline_games._helpers_ms import (
    _IMS_ROWS, _IMS_COLS, _IMS_MINES,
    _ims_place_mines, _ims_flood, _ims_is_won,
    _ims_build_keyboard, _ims_text,
)
from SCR.handlers.inline_games._helpers_mill import (
    _imill_build_keyboard, _imill_text, _imill_safe_prize, _expire_mill_game,
)
from SCR.handlers.inline_games._helpers_checkers import (
    _ichk_board_keyboard, _ichk_status_text,
)
from SCR.handlers.inline_games._helpers_xo8 import (
    _XO8_SIZE, _XO8_EMPTY,
    _xo8_keyboard, _xo8_text, _xo8_winner, _xo8_final_text, _xo8_start_timeout,
)
from SCR.handlers.inline_games._helpers_rps import (
    _RPS_CHOICES, _rps_keyboard, _rps_text, _rps_result_text,
)
from SCR.handlers.inline_games._helpers_duel import (
    _DW, _duel_hp_bar,
    _duel_weapon_kb, _duel_fight_kb,
    _duel_weapon_select_text, _duel_fight_text, _duel_calc_attack,
    _mahabis_hide_keyboard, _mahabis_guess_keyboard,
    _mahabis_text_hide, _mahabis_text_guess, _mahabis_result_text,
    _expire_room,
)
from SCR.handlers.inline_games._helpers_quiz import (
    _IQUIZ_DURATION, _IQUIZ_OPTION_LABELS, _IQUIZ_RANK_MEDALS,
    _iquiz_calc_points, _iquiz_build_question_text,
    _iquiz_build_question_keyboard, _iquiz_build_result_text,
    _iquiz_done_keyboard, _iquiz_end_game,
)
from SCR.handlers.inline_games._helpers_multiquiz import (
    _IMQUIZ_LABELS, _IMQUIZ_MEDALS,
    _imquiz_clean_name, _imquiz_question_text, _imquiz_question_kb,
    _imquiz_calc_points, _imquiz_run_session,
)
from SCR.handlers.inline_games._helpers_roulette import (
    _iroul_keyboard, _iroul_text_open, _iroul_text_winner,
    _iroul_text_cancelled, _iroul_format_name,
)
from SCR.handlers.inline_games._state import inline_roulette_games, inline_ahkam_games
from SCR.handlers.inline_games._helpers_ahkam import (
    ahkam_keyboard, ahkam_text_open, ahkam_text_result,
    ahkam_text_cancelled, _ahkam_format_name, pick_verdict,
)
from SCR.handlers.inline_games._helpers_fun import (
    FUN_GAMES, FUN_BY_KIND, inline_fun_rooms,
    fun_intro_text, fun_play_keyboard, fun_replay_keyboard,
    fun_result_text, fun_inline_thumbnail, compute_fun_percent,
    _purge_old_fun_rooms,
)

logger = logging.getLogger(__name__)

# البحث من خلال Inline له نطاقان مستقلان:
# - الاستعلام الفارغ/أزرار مشاركة الألعاب: يعرض الألعاب كلها.
# - كلمة لعبة إنجليزية محددة: يعرض اللعبة المطابقة فقط.
# أي استعلام آخر يذهب للهمسات، ولا يجوز أن يطابق لعبة بالصدفة.
_ENGLISH_INLINE_KEYWORD_RE = _re.compile(r"^[a-z0-9]+(?:[ _-][a-z0-9]+)*$")


def _english_inline_keyword(value: str | None) -> str | None:
    """يعيد الكلمة الإنجليزية المطبّعة، ويرفض الكلمات العربية أو الرموز."""
    normalized = normalize_command(value)
    if not normalized or not _ENGLISH_INLINE_KEYWORD_RE.fullmatch(normalized):
        return None
    return normalized


def _game_matches_inline_query(
    search_q: str,
    game_id: str,
    game_keywords: list[str],
) -> bool:
    """مطابقة دقيقة لكلمات الألعاب؛ لا نستخدم matching جزئياً داخل الهمسة."""
    if not search_q:
        return True
    if search_q == game_id:
        return True
    if game_id == "wouldrather" and search_q in {"لو خيروك", "لوخيروك", "اختر", "اختار"}:
        return True
    english_keywords = {
        keyword
        for raw_keyword in game_keywords
        if (keyword := _english_inline_keyword(raw_keyword)) is not None
    }
    return search_q in english_keywords


def register_inline_games_handlers(dp, bot):
    # أزرار لوحة Connect Four تمر عبر نظام اللوبي العام، بينما حركات اللوحة
    # تسجّل هنا قبل المعالج العام لأنها تحمل بادئة مختلفة.
    from SCR.handlers.inline_connectfour import register_inline_connectfour_callbacks
    register_inline_connectfour_callbacks(dp, bot)
    from SCR.handlers.inline_wouldrather import register_inline_wouldrather_callbacks
    register_inline_wouldrather_callbacks(dp, bot)

    from SCR.handlers.inline_games._helpers_group import register as _register_group_games
    _register_group_games(dp)

    # ── 1. معالج inline_query ──
    @dp.inline_query()
    async def inline_games_query(query: InlineQuery):
        q = normalize_command(query.query)
        show_all_queries = {
            "", "online", "inline", "games", "game",
        }
        if q in show_all_queries:
            q = ""

        if q in {"top", "tops"}:
            top_text = await _build_inline_quiz_global_top_text()
            top_result = InlineQueryResultArticle(
                id="inline_quiz_global_top",
                title=f"{E.GLOBE} المتصدرون العالميون",
                description="ترتيب لاعبي كويز الإنلاين حسب النقاط والإجابات الصحيحة",
                input_message_content=InputTextMessageContent(
                    message_text=top_text,
                    parse_mode="HTML",
                    disable_web_page_preview=True,
                ),
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(text="🎮 ابدأ مسابقة", switch_inline_query="",
            style="primary")
                ]]),
                thumbnail_url=f"{_TWEMOJI}/1f3c6.png",
                thumbnail_width=72,
                thumbnail_height=72,
            )
            await query.answer([top_result], cache_time=0, is_personal=True)
            return

        results = []
        keywords = {
            "tictactoe":    ["xo", "tictactoe", "ttt", "xoxo"],
            "connectfour":  ["connectfour", "connect", "c4", "4inarow"],
            "wouldrather":  ["wouldrather", "would", "choice"],
            "xo8":          ["xo", "xo8", "8x8"],
            "duel":          ["duel"],
            "rps":           ["rps"],
            "mahabis":       ["mahabis"],
            "checkers":      ["checkers", "dame"],
            "millionaire":   ["millionaire"],
            "minesweeper":  ["minesweeper", "mines", "bomb"],
            "mquiz3":       ["3", "quiz"],
            "mquiz5":       ["5", "quiz"],
            "mquiz10":      ["10", "quiz"],
            "confession":   ["confession", "confess"],
            "animaljamad":  ["animaljamad", "animal"],
            "gg_flag":      ["flag"],
            "gg_scramble":  ["scramble"],
            "gg_math":      ["math"],
            "gg_speed":     ["speed", "type"],
            "gg_translation": ["english", "translation"],
            "gg_proverbs":  ["proverbs"],
            "gg_ghayma":    ["emoji", "ghayma"],
            "roulette":     ["roulette", "draw", "lottery", "rolet"],
            "ahkam":        ["ahkam", "judge", "verdict", "punishment"],
            "hideseek":     ["hideseek", "hide", "seek"],
            "gg_odd_word":  ["odd", "odd_word", "oddword"],
            "gg_guess_dish": ["dish", "guess_dish"],
        }
        for _fg in FUN_GAMES:
            keywords[f"fun_{_fg['kind']}"] = list(_fg.get("keywords", []))
        # إذا كان النص كلمة مفتاحية للألعاب → ابحث فيها، وإلا → همسة فقط
        search_attempts = [q] if q else [""]
        for search_q in search_attempts:
            results = []
            for game in INLINE_GAMES:
                gid = game["id"]
                # تخطّى الألعاب المخفية من البحث (مثل روليت القناة)
                if game.get("hidden"):
                    continue
                if not _game_matches_inline_query(
                    search_q, gid, keywords.get(gid, [])
                ):
                    continue

                if gid == "animaljamad":
                    from SCR.games.animaljamad.game import (
                        _pick_round, _channel_games, ROUND_DURATION,
                        _build_normalized_answer_set, ANSWERS,
                    )
                    bot_username = await get_bot_username()
                    category, letter = _pick_round()
                    raw_answers = ANSWERS.get(letter, {}).get(category, [])
                    ans_set = _build_normalized_answer_set(category, letter)
                    token = uuid.uuid4().hex[:10]
                    _channel_games[token] = {
                        "token": token,
                        "channel_id": None,           # سيُضبط لاحقاً (None = inline)
                        "message_id": None,
                        "inline_message_id": None,    # سيُضبط في chosen_inline_result
                        "category": category,
                        "letter": letter,
                        "answers": ans_set,
                        "raw_answers": raw_answers,
                        "start_time": time.time(),
                        "finished": False,
                        "timer": None,
                        "is_inline": True,
                    }
                    aj_text = (
                        f"🐾 <b>حيوان جماد</b>\n\n"
                        f"<blockquote>📌 <b>{category}</b> بحرف الـ «<b>{letter}</b>»</blockquote>\n\n"
                        f"📨 اضغط الزر وأرسل إجابتك في الخاص\n"
                        f"{E.ZAP} <b>أول إجابة صحيحة تفوز</b> · {E.TIMER} {ROUND_DURATION}ث"
                    )
                    aj_kb = InlineKeyboardMarkup(inline_keyboard=[[
                        InlineKeyboardButton(
                            text="📨 أرسل الإجابة",
                            url=f"https://t.me/{bot_username}?start=aj_{token}",
            style="primary")
                    ]])
                    results.append(InlineQueryResultArticle(
                        id=f"animaljamad_{token}",
                        title=game["title"],
                        description=f"{category} بحرف «{letter}» — أول إجابة صحيحة تفوز",
                        input_message_content=InputTextMessageContent(
                            message_text=aj_text,
                            parse_mode="HTML",
                            disable_web_page_preview=True,
                        ),
                        reply_markup=aj_kb,
                        thumbnail_url=game.get("thumbnail_url"),
                        thumbnail_width=72,
                        thumbnail_height=72,
                    ))
                    continue

                if gid.startswith("gg_"):
                    from SCR.handlers.inline_games._helpers_group import (
                        create_inline_round, make_keyboard, GAME_DEFS, ROUND_DURATION,
                    )
                    kind = gid[len("gg_"):]
                    if kind not in GAME_DEFS:
                        continue
                    bot_username = await get_bot_username()
                    text, token, _raw = create_inline_round(kind)
                    kb = make_keyboard(kind, token, bot_username)
                    results.append(InlineQueryResultArticle(
                        id=f"gg_{token}",
                        title=game["title"],
                        description=game["description"],
                        input_message_content=InputTextMessageContent(
                            message_text=text,
                            parse_mode="HTML",
                            disable_web_page_preview=True,
                        ),
                        reply_markup=kb,
                        thumbnail_url=game.get("thumbnail_url"),
                        thumbnail_width=72,
                        thumbnail_height=72,
                    ))
                    continue

                if gid == "confession":
                    bot_username = await get_bot_username()
                    box = await get_or_create_confession_box(
                        query.from_user.id,
                        query.from_user.username,
                        query.from_user.first_name,
                    )
                    box_link = get_confession_box_link(bot_username, box["public_code"])
                    confession_html = await get_user_confess_post_text(query.from_user.id)
                    # تحويل HTML إلى entities صريحة لضمان ظهور الإيموجي البريميوم في الإنلاين
                    confession_plain, confession_ents = _html_to_plain_and_entities(confession_html)
                    results.append(InlineQueryResultArticle(
                        id=f"confession_{box['public_code']}",
                        title=game["title"],
                        description=game["description"],
                        input_message_content=InputTextMessageContent(
                            message_text=confession_plain,
                            parse_mode=None,
                            entities=confession_ents if confession_ents else None,
                            disable_web_page_preview=True,
                        ),
                        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                            [InlineKeyboardButton(text="💌 صارحني", url=box_link,
            style="primary")]
                        ]),
                        thumbnail_url=game.get("thumbnail_url"),
                        thumbnail_width=72,
                        thumbnail_height=72,
                    ))
                    continue

                room_id = f"{gid}_{uuid.uuid4().hex[:10]}"

                if gid == "wouldrather":
                    from SCR.handlers.inline_wouldrather import build_inline_wouldrather_result

                    results.append(
                        build_inline_wouldrather_result(
                            room_id,
                            creator_id=query.from_user.id,
                        )
                    )
                    continue

                if gid == "roulette":
                    sid = room_id[len("roulette_"):]
                    creator_name = (query.from_user.first_name or "؟").strip()
                    # نسجّل الغرفة مسبقاً حتى تكون جاهزة قبل وصول chosen_inline_result
                    inline_roulette_games[sid] = {
                        "imid": None,   # سيُضبط في chosen_inline_result
                        "creator_id": query.from_user.id,
                        "creator_name": creator_name,
                        "participants": {},
                        "drawn": False,
                        "winner": None,
                        "created_at": time.time(),
                    }
                    placeholder_text = (
                        f"{E.PARTY} <b>روليت السحب</b>\n\n"
                        f"<blockquote>{E.CROWN} <b>{html.escape(creator_name)}</b> أطلق الروليت\n"
                        f"{E.PEOPLE} المشاركون: <b>0</b>\n\n"
                        "اضغط «انضم» قبل أن يبدأ السحب\n"
                        "<i>القدر وحده يختار من يفوز 🎰</i></blockquote>"
                    )
                    results.append(InlineQueryResultArticle(
                        id=room_id,
                        title=game["title"],
                        description=game["description"],
                        input_message_content=InputTextMessageContent(
                            message_text=placeholder_text,
                            parse_mode="HTML",
                            disable_web_page_preview=True,
                        ),
                        reply_markup=_iroul_keyboard(sid),
                        thumbnail_url=game.get("thumbnail_url"),
                        thumbnail_width=72,
                        thumbnail_height=72,
                    ))
                    continue

                if gid == "ahkam":
                    sid = room_id[len("ahkam_"):]
                    creator_name = (query.from_user.first_name or "؟").strip()
                    placeholder_text = (
                        f"{E.VOTE} <b>روليت الأحكام</b>\n\n"
                        f"<blockquote>{E.CROWN} <b>{html.escape(creator_name)}</b> جلس على كرسي القضاء\n"
                        f"{E.PEOPLE} المشاركون: <b>0</b>\n\n"
                        "اضغط «انضم» قبل أن يُسدل الستار\n"
                        "<i>الفائز يحكم والخاسر ينفّذ 😂</i></blockquote>"
                    )
                    results.append(InlineQueryResultArticle(
                        id=room_id,
                        title=game["title"],
                        description=game["description"],
                        input_message_content=InputTextMessageContent(
                            message_text=placeholder_text,
                            parse_mode="HTML",
                            disable_web_page_preview=True,
                        ),
                        reply_markup=ahkam_keyboard(sid),
                        thumbnail_url=game.get("thumbnail_url"),
                        thumbnail_width=72,
                        thumbnail_height=72,
                    ))
                    continue

                if gid.startswith("fun_"):
                    fkind = gid[len("fun_"):]
                    fgame = FUN_BY_KIND.get(fkind)
                    if not fgame:
                        continue
                    fun_room_id = f"fun_{fkind}_{uuid.uuid4().hex[:10]}"
                    creator_first_name = (query.from_user.first_name or "؟").strip()
                    intro_text = fun_intro_text(fgame, creator_first_name)
                    # تحويل HTML إلى entities صريحة لضمان ظهور الإيموجي البريميوم في الإنلاين
                    intro_plain, intro_ents = _html_to_plain_and_entities(intro_text)
                    results.append(InlineQueryResultArticle(
                        id=fun_room_id,
                        title=strip_custom_emojis(fgame["title"]),
                        description=fgame["description"],
                        input_message_content=InputTextMessageContent(
                            message_text=intro_plain,
                            parse_mode=None,
                            entities=intro_ents if intro_ents else None,
                            disable_web_page_preview=True,
                        ),
                        reply_markup=fun_play_keyboard(fun_room_id, fkind),
                        thumbnail_url=fun_inline_thumbnail(fgame),
                        thumbnail_width=72,
                        thumbnail_height=72,
                    ))
                    continue

                if gid == "hideseek":
                    # Create the lobby before Telegram sends the chosen result
                    # update. That update is not guaranteed to contain
                    # inline_message_id, while the buttons below still
                    # produce callbacks with the shared message id.
                    from SCR.games.hideseek.game import (
                        hs_manager,
                        _waiting_caption_inline,
                        _waiting_keyboard_inline,
                    )
                    hs_key = uuid.uuid4().hex[:8]
                    hs_game = hs_manager.create_inline(
                        inline_msg_id="",
                        key=hs_key,
                        creator_id=query.from_user.id,
                        creator_name=query.from_user.first_name or "لاعب",
                    )
                    bot_username = await get_bot_username()
                    results.append(InlineQueryResultArticle(
                        id=f"hs_{hs_key}",
                        title=game["title"],
                        description=game["description"],
                        input_message_content=InputTextMessageContent(
                            message_text=_waiting_caption_inline(hs_game, bot_username),
                            parse_mode="HTML",
                            disable_web_page_preview=True,
                        ),
                        reply_markup=_waiting_keyboard_inline(hs_game),
                        thumbnail_url=game.get("thumbnail_url"),
                        thumbnail_width=72,
                        thumbnail_height=72,
                    ))
                    continue

                if gid in ("millionaire", "minesweeper", "mquiz3", "mquiz5", "mquiz10"):
                    rounds_map = {"mquiz3": "3", "mquiz5": "5", "mquiz10": "10"}
                    if gid.startswith("mquiz"):
                        rounds_count = int(rounds_map[gid])
                        sid = room_id[len(gid) + 1:]
                        try:
                            questions = await _pick_inline_quiz_questions(
                                query.from_user.id, rounds_count
                            )
                        except Exception as _qe:
                            logger.warning(f"تعذّر تجهيز المسابقة الثقافية مباشرةً: {_qe}")
                            questions = []

                        if questions:
                            questions = [shuffle_question_options(q) for q in questions]
                            # تنظيف الجلسات التي بقيت في وضع البحث أكثر من 10 دقائق.
                            _now = time.time()
                            for _key, _prepared in list(inline_prepared_multiquiz.items()):
                                if _now - _prepared.get("created_at", _now) > 600:
                                    inline_prepared_multiquiz.pop(_key, None)

                            preview_game = {
                                "total_rounds": len(questions),
                                "current_round": 1,
                                "questions": questions,
                                "current_answers": {},
                            }
                            inline_prepared_multiquiz[room_id] = {
                                "questions": questions,
                                "creator_id": query.from_user.id,
                                "created_at": _now,
                            }
                            results.append(InlineQueryResultArticle(
                                id=room_id,
                                title=game["title"],
                                description=game["description"],
                                input_message_content=InputTextMessageContent(
                                    message_text=_imquiz_question_text(preview_game),
                                    parse_mode="HTML",
                                    disable_web_page_preview=True,
                                ),
                                reply_markup=_imquiz_question_kb(sid, questions[0]),
                                thumbnail_url=game.get("thumbnail_url"),
                                thumbnail_width=72,
                                thumbnail_height=72,
                            ))
                            continue

                    _player = html.escape(query.from_user.first_name)
                    _loading_templates = {
                        "millionaire": (
                            f"{E.MONEY} <b>من سيربح المليون</b>\n\n"
                            f"<blockquote>{E.PERSON} <b>{_player}</b> جلس على الكرسي الساخن\n"
                            f"15 سؤالاً متصاعداً تنتظره — 3 مساعدات معه\n\n"
                            f"<i>{E.CLOCK} جاري تحضير الأسئلة...</i></blockquote>"
                        ),
                        "minesweeper": (
                            f"{E.BOMB} <b>كاشف الألغام</b>\n\n"
                            f"<blockquote>{E.PERSON} <b>{_player}</b> دخل حقل الألغام\n"
                            f"كل خطوة إما نجاة أو انفجار\n\n"
                            f"<i>{E.CLOCK} جاري رسم الخريطة...</i></blockquote>"
                        ),
                        "mquiz3": (
                            f"{E.TROPHY} <b>مسابقة ثقافية — 3 جولات</b>\n\n"
                            f"<blockquote>{E.PERSON} <b>{_player}</b> أطلق المسابقة\n"
                            f"3 أسئلة سريعة — أسرع الحضور في الإجابة يتصدر\n\n"
                            f"<i>{E.CLOCK} جاري تحضير الأسئلة...</i></blockquote>"
                        ),
                        "mquiz5": (
                            f"{E.TARGET} <b>مسابقة ثقافية — 5 جولات</b>\n\n"
                            f"<blockquote>{E.PERSON} <b>{_player}</b> أطلق المسابقة\n"
                            f"5 جولات ثقافية — من يحافظ على تركيزه حتى النهاية؟\n\n"
                            f"<i>{E.CLOCK} جاري تحضير الأسئلة...</i></blockquote>"
                        ),
                        "mquiz10": (
                            f"{E.STAR_GLOW} <b>مسابقة ثقافية — 10 جولات</b>\n\n"
                            f"<blockquote>{E.PERSON} <b>{_player}</b> أطلق المسابقة الكبرى\n"
                            f"10 جولات مكثفة — المتصدر الحقيقي هو من يصمد للنهاية\n\n"
                            f"<i>{E.CLOCK} جاري تحضير الأسئلة...</i></blockquote>"
                        ),
                    }
                    loading_text = _loading_templates.get(
                        gid,
                        f"{game['emoji']} <b>{html.escape(game['title'].replace(game['emoji'], '').strip())}</b>\n\n"
                        f"<blockquote>{E.PERSON} أطلقها: <b>{_player}</b>\n\n<i>{E.CLOCK} جاري التحميل...</i></blockquote>"
                    )
                    loading_kb = InlineKeyboardMarkup(inline_keyboard=[[
                        InlineKeyboardButton(text="⏳ جاري التحميل...", callback_data="noop_loading",
            style="primary")
                    ]])
                    results.append(InlineQueryResultArticle(
                        id=room_id,
                        title=game["title"],
                        description=game["description"],
                        input_message_content=InputTextMessageContent(
                            message_text=loading_text,
                            parse_mode="HTML",
                        ),
                        reply_markup=loading_kb,
                        thumbnail_url=game.get("thumbnail_url"),
                        thumbnail_width=72,
                        thumbnail_height=72,
                    ))
                else:
                    results.append(InlineQueryResultArticle(
                        id=room_id,
                        title=game["title"],
                        description=game["description"],
                        input_message_content=InputTextMessageContent(
                            message_text=_waiting_text(game, query.from_user.first_name),
                            parse_mode="HTML",
                        ),
                        reply_markup=_waiting_keyboard(room_id, gid),
                        thumbnail_url=game.get("thumbnail_url"),
                        thumbnail_width=72,
                        thumbnail_height=72,
                    ))
            if results or not search_q:
                break

        # ── همسة إنلاين: تُضاف فقط إذا لم تتطابق أي لعبة مع النص ──
        if q and not results:
            try:
                from SCR.handlers.inline_whisper import build_whisper_inline_results
                _sender_name = query.from_user.first_name or query.from_user.username or "مستخدم"
                _bot_uname = await get_bot_username()
                _whisper_results = await build_whisper_inline_results(
                    text=q,
                    sender_id=query.from_user.id,
                    sender_name=_sender_name,
                    bot_username=_bot_uname,
                )
                results = _whisper_results + results
            except Exception as _we:
                logger.warning(f"whisper inline results failed: {_we}")

        try:
            await query.answer(results=results, cache_time=0, is_personal=True)
        except TelegramBadRequest as _qe:
            _qe_msg = str(_qe)
            if "query is too old" in _qe_msg or "query ID is invalid" in _qe_msg:
                logger.debug(f"inline_query منتهي الصلاحية — تم تجاهله: {_qe}")
            else:
                logger.warning(f"inline_query خطأ غير متوقع: {_qe}")

    # ── 2. معالج chosen_inline_result ──
    @dp.chosen_inline_result()
    async def on_chosen_inline_result(chosen: ChosenInlineResult):
        room_id = chosen.result_id
        inline_message_id = chosen.inline_message_id

        if not inline_message_id:
            logger.warning(f"chosen_inline_result بدون inline_message_id: {room_id}")
            # Hide-and-seek is created while answering inline_query. Its first
            # button callback will bind the message id, so this incomplete
            # update must not discard the lobby.
            return

        game_type = room_id.split("_")[0]

        if game_type == "tictactoe":
            from SCR.games.tictactoe.game import (
                inline_ttt_rooms,
                _build_inline_waiting_keyboard,
                _start_inline_lobby_timer,
            )
            if room_id not in inline_ttt_rooms:
                # المنشئ لا يُصبح لاعباً تلقائياً — يقدر يضغط "انضم" بنفسه
                inline_ttt_rooms[room_id] = {
                    "creator_id": chosen.from_user.id,
                    "player1": None,
                    "player1_name": None,
                    "player2": None,
                    "player2_name": None,
                    "board": ["⬜"] * 9,
                    "current_turn": None,
                    "inline_message_id": inline_message_id,
                    "lobby_timer": None,
                    "turn_timer": None,
                    "created_at": time.time(),
                }
                _start_inline_lobby_timer(room_id, inline_message_id)
                logger.info(
                    f"إنشاء غرفة inline إكس أو — المنشئ ({chosen.from_user.id}) "
                    f"ينتظر الانضمام يدوياً: {room_id}"
                )
            else:
                # تكرار نادر — حدّث inline_message_id فقط
                inline_ttt_rooms[room_id]["inline_message_id"] = inline_message_id
                logger.debug(f"chosen_inline_result مكرر لـ {room_id} — تحديث inline_message_id")

        elif game_type == "minesweeper":
            sid = room_id[len("minesweeper_"):]
            inline_ms_games[sid] = {
                "imid": inline_message_id,
                "player_id": chosen.from_user.id,
                "player_name": chosen.from_user.first_name,
                "mines": set(),
                "revealed": set(),
                "flagged": set(),
                "flag_mode": False,
                "game_over": False,
                "won": False,
                "start_time": time.time(),
            }
            g = inline_ms_games[sid]
            init_text = (
                f"{E.BOMB} <b>كاشف الألغام</b>\n\n"
                f"{E.PERSON} <b>{html.escape(g['player_name'])}</b>\n"
                f"{E.CHART} {_IMS_ROWS}×{_IMS_COLS} | {E.BOMB} ألغام: {_IMS_MINES}\n\n"
                f"🟦 = مخفي  |  {E.FLAG2} = علامة\n"
                f"⬜ = آمن  |  {E.BOMB} = لغم\n\n"
                f"{E.BULB} <i>اضغط على أي خلية للبدء</i>"
            )
            _init_ok = False
            for _attempt in range(3):
                try:
                    await bot.edit_message_text(
                        inline_message_id=inline_message_id,
                        text=init_text,
                        reply_markup=_ims_build_keyboard(sid, g),
                        parse_mode="HTML",
                    )
                    _init_ok = True
                    break
                except TelegramRetryAfter as _ra:
                    await asyncio.sleep(_ra.retry_after + 1)
                except Exception as _e:
                    _es = str(_e).lower()
                    if "message_id_invalid" in _es or "message to edit not found" in _es:
                        inline_ms_games.pop(sid, None)
                        logger.warning(f"ims init: رسالة منتهية ({sid})")
                        return
                    if "message is not modified" in _es:
                        _init_ok = True
                        break
                    await asyncio.sleep(1.5)
            if not _init_ok:
                inline_ms_games.pop(sid, None)
                logger.warning(f"ims init: فشل تحديث الرسالة ({sid}) — إلغاء")
                return
            logger.info(f"inline minesweeper بدأت: {sid}")

        elif game_type == "millionaire":
            sid = room_id[len("millionaire_"):]
            try:
                questions = await _pick_millionaire_questions_for_user(chosen.from_user.id)
            except Exception as e:
                logger.error(f"خطأ في تحميل أسئلة المليون: {e}")
                try:
                    from SCR.games.millionaire.data import get_random_millionaire_questions
                    questions = get_random_millionaire_questions()
                except Exception as e2:
                    logger.error(f"فشل الاحتياطي للمليون: {e2}")
                    return
            inline_mill_games[sid] = {
                "imid": inline_message_id,
                "player_id": chosen.from_user.id,
                "player_name": chosen.from_user.first_name,
                "level": 1,
                "questions": questions,
                "used_lifelines": [],
                "removed_options": [],
                "start_time": time.time(),
                "expiry_task": None,
            }
            from SCR.core.bg_tasks import bg_task
            inline_mill_games[sid]["expiry_task"] = bg_task(
                _expire_mill_game(sid, bot), name=f"expire_mill_{sid}"
            )
            g = inline_mill_games[sid]
            _init_ok = False
            for _attempt in range(3):
                try:
                    await bot.edit_message_text(
                        inline_message_id=inline_message_id,
                        text=_imill_text(g, f"{E.BULB} <i>اختر الإجابة الصحيحة</i>"),
                        reply_markup=_imill_build_keyboard(sid, g),
                        parse_mode="HTML",
                    )
                    _init_ok = True
                    break
                except TelegramRetryAfter as _ra:
                    await asyncio.sleep(_ra.retry_after + 1)
                except Exception as _e:
                    _es = str(_e).lower()
                    if "message_id_invalid" in _es or "message to edit not found" in _es:
                        _et = inline_mill_games.pop(sid, {}).get("expiry_task")
                        if _et:
                            _et.cancel()
                        logger.warning(f"imill init: رسالة منتهية ({sid})")
                        return
                    if "message is not modified" in _es:
                        _init_ok = True
                        break
                    await asyncio.sleep(1.5)
            if not _init_ok:
                _et = inline_mill_games.pop(sid, {}).get("expiry_task")
                if _et:
                    _et.cancel()
                logger.warning(f"imill init: فشل تحديث الرسالة ({sid}) — إلغاء")
                return
            logger.info(f"inline millionaire بدأت: {sid}")

        elif game_type == "quiz":
            sid = room_id[len("quiz_"):]
            questions = await _pick_inline_quiz_questions(chosen.from_user.id, 1)
            if not questions:
                logger.error("لا توجد أسئلة متاحة للـ inline quiz")
                return
            question = shuffle_question_options(questions[0])
            inline_quiz_games[sid] = {
                "imid": inline_message_id,
                "question": question,
                "answers": {},
                "start_time": time.time(),
                "finished": False,
            }
            init_text = _iquiz_build_question_text(question, 0, 60)
            init_kb   = _iquiz_build_question_keyboard(sid, question)
            try:
                await bot.edit_message_text(
                    inline_message_id=inline_message_id,
                    text=init_text,
                    reply_markup=init_kb,
                    parse_mode="HTML",
                    disable_web_page_preview=True,
                )
            except Exception as e:
                _e = str(e).lower()
                if "message_id_invalid" not in _e and "message is not modified" not in _e and "message to edit not found" not in _e:
                    logger.warning(f"iquiz init edit error: {e}")
            inline_quiz_games[sid]["timer_task"] = asyncio.create_task(
                _iquiz_end_game(sid, bot)
            )
            logger.info(f"inline quiz بدأت: {sid}")

        elif game_type in ("mquiz3", "mquiz5", "mquiz10"):
            rounds_count = {"mquiz3": 3, "mquiz5": 5, "mquiz10": 10}[game_type]
            sid = room_id[len(game_type) + 1:]
            prepared = inline_prepared_multiquiz.pop(room_id, None)
            if prepared:
                questions = prepared.get("questions", [])
            else:
                try:
                    questions = await _pick_inline_quiz_questions(
                        chosen.from_user.id, rounds_count
                    )
                except Exception as _qe:
                    logger.error(f"خطأ في تحميل أسئلة imquiz: {_qe}")
                    questions = []
            if not questions:
                logger.error("لا توجد أسئلة متاحة للـ inline multiquiz")
                try:
                    await bot.edit_message_text(
                        inline_message_id=inline_message_id,
                        text=f"{E.WARNING} <b>تعذّر تحميل الأسئلة</b>\n\n<i>حاول مرة أخرى لاحقاً</i>",
                        parse_mode="HTML",
                    )
                except Exception:
                    pass
                return
            if not prepared:
                questions = [shuffle_question_options(q) for q in questions]
            g = {
                "imid": inline_message_id,
                "total_rounds": len(questions),
                "current_round": 1,
                "questions": questions,
                "current_answers": {},
                "scores": {},
                "finished": False,
                "host_name": chosen.from_user.first_name,
                "round_start": time.time(),
            }
            inline_multiquiz_games[sid] = g
            # عند تجهيزها أثناء البحث تكون الرسالة قد بدأت بالسؤال مباشرةً.
            # أما المسارات القديمة/الاحتياطية فتحتاج أول تعديل بعد النشر.
            _init_ok = bool(prepared)
            if not prepared:
                for _attempt in range(3):
                    try:
                        await bot.edit_message_text(
                            inline_message_id=inline_message_id,
                            text=_imquiz_question_text(g),
                            reply_markup=_imquiz_question_kb(sid, questions[0]),
                            parse_mode="HTML",
                        )
                        _init_ok = True
                        break
                    except TelegramRetryAfter as _ra:
                        await asyncio.sleep(_ra.retry_after + 1)
                    except Exception as _e:
                        _es = str(_e).lower()
                        if "message_id_invalid" in _es or "message to edit not found" in _es:
                            inline_multiquiz_games.pop(sid, None)
                            logger.warning(f"imquiz init: رسالة منتهية ({sid})")
                            return
                        if "message is not modified" in _es:
                            _init_ok = True
                            break
                        await asyncio.sleep(1.5)
            if not _init_ok:
                inline_multiquiz_games.pop(sid, None)
                logger.warning(f"imquiz init: فشل تحديث الرسالة ({sid}) — إلغاء الجلسة")
                return
            g["timer_task"] = asyncio.create_task(_imquiz_run_session(sid, bot))
            logger.info(f"inline mquiz ({rounds_count} جولات) بدأت: {sid}")

        elif game_type == "confession":
            logger.info(f"نشر صندوق اعترافات inline: {room_id}")
            # نُعدّل الرسالة فوراً بـ entities صريحة لضمان ظهور الإيموجي البريميوم
            try:
                confession_html = await get_user_confess_post_text(chosen.from_user.id)
                confession_plain, confession_ents = _html_to_plain_and_entities(confession_html)
                bot_username = await get_bot_username()
                # نستخرج public_code من room_id (confession_<code>)
                public_code = room_id[len("confession_"):]
                box_link = get_confession_box_link(bot_username, public_code)
                await bot.edit_message_text(
                    inline_message_id=inline_message_id,
                    text=confession_plain,
                    parse_mode=None,
                    entities=confession_ents if confession_ents else None,
                    reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                        [InlineKeyboardButton(text="💌 صارحني", url=box_link,
            style="primary")]
                    ]),
                    disable_web_page_preview=True,
                )
                logger.info(f"confession inline edited with {len(confession_ents)} entities")
            except Exception as e:
                _e_str = str(e)
                if "message is not modified" in _e_str or "MESSAGE_ID_INVALID" in _e_str:
                    logger.debug(f"confession inline edit skipped: {e}")
                else:
                    logger.warning(f"confession inline edit error: {e}")

        elif game_type == "roulette":
            sid = room_id[len("roulette_"):]
            if sid in inline_roulette_games:
                # الغرفة أُنشئت مسبقاً في inline_query — حدّث imid فقط
                inline_roulette_games[sid]["imid"] = inline_message_id
                logger.debug(f"iroul chosen: حدّثنا imid للغرفة الموجودة {sid}")
            else:
                # احتياطي: أنشئ الغرفة من الصفر
                inline_roulette_games[sid] = {
                    "imid": inline_message_id,
                    "creator_id": chosen.from_user.id,
                    "creator_name": chosen.from_user.first_name or "؟",
                    "participants": {},
                    "drawn": False,
                    "winner": None,
                    "created_at": time.time(),
                }
                logger.info(f"iroul chosen: أنشأنا غرفة جديدة (fallback) {sid}")
            try:
                await bot.edit_message_text(
                    inline_message_id=inline_message_id,
                    text=_iroul_text_open(inline_roulette_games[sid]),
                    reply_markup=_iroul_keyboard(sid),
                    parse_mode="HTML",
                    disable_web_page_preview=True,
                )
            except Exception as e:
                _e_str = str(e)
                if "MESSAGE_ID_INVALID" in _e_str or "message is not modified" in _e_str:
                    logger.debug(f"iroul init edit skipped: {e}")
                else:
                    logger.warning(f"iroul init edit error: {e}")
            logger.info(f"inline roulette جاهزة: {sid}")

        elif game_type == "ahkam":
            sid = room_id[len("ahkam_"):]
            inline_ahkam_games[sid] = {
                "imid": inline_message_id,
                "creator_id": chosen.from_user.id,
                "creator_name": chosen.from_user.first_name or "؟",
                "participants": {chosen.from_user.id: chosen.from_user.first_name or "؟"},
                "finished": False,
                "spinning": False,
                "winner_id": None,
                "winner_name": None,
                "target_id": None,
                "target_name": None,
                "verdict": None,
                "created_at": time.time(),
            }
            try:
                await bot.edit_message_text(
                    inline_message_id=inline_message_id,
                    text=ahkam_text_open(inline_ahkam_games[sid]),
                    reply_markup=ahkam_keyboard(sid),
                    parse_mode="HTML",
                    disable_web_page_preview=True,
                )
            except Exception as e:
                _e = str(e).lower()
                if "message_id_invalid" not in _e and "message is not modified" not in _e and "message to edit not found" not in _e:
                    logger.warning(f"iahk init edit error: {e}")
            logger.info(f"inline ahkam بدأت: {sid}")

            # تنظيف دوري للجلسات القديمة (>3 ساعات) لمنع تضخّم الذاكرة
            if len(inline_ahkam_games) > 50:
                _now = time.time()
                _stale = [k for k, v in inline_ahkam_games.items()
                          if _now - v.get("created_at", _now) > 10800]
                for k in _stale:
                    inline_ahkam_games.pop(k, None)

        elif game_type == "fun":
            # room_id = "fun_<kind>_<short>"
            parts_fun = room_id.split("_", 2)
            if len(parts_fun) >= 3:
                fkind = parts_fun[1]
                if fkind in FUN_BY_KIND:
                    inline_fun_rooms[room_id] = {
                        "kind": fkind,
                        "creator_id": chosen.from_user.id,
                        "creator_name": chosen.from_user.first_name or "؟",
                        "inline_message_id": inline_message_id,
                        "created_at": time.time(),
                        "finished": False,
                    }
                    _purge_old_fun_rooms()
                    logger.info(f"inline fun {fkind} بدأت: {room_id}")

        elif game_type == "animaljamad":
            from SCR.games.animaljamad.game import _channel_games, _channel_round_timeout
            token = room_id[len("animaljamad_"):]
            game = _channel_games.get(token)
            if game:
                game["inline_message_id"] = inline_message_id
                game["timer"] = asyncio.create_task(_channel_round_timeout(token))
                logger.info(f"inline حيوان جماد بدأت: {token}")

        elif game_type == "gg":
            from SCR.handlers.inline_games._helpers_group import (
                inline_group_games, _round_timeout,
            )
            token = room_id[3:]  # أزل "gg_" فقط — التوكن يبدأ بـ kind_ بالفعل
            game = inline_group_games.get(token)
            if game:
                game["inline_message_id"] = inline_message_id
                game["timer"] = asyncio.create_task(_round_timeout(token))
                logger.info(f"inline لعبة جماعية بدأت: {token}")

        elif game_type == "iw":
            # همسة إنلاين — نحفظ inline_message_id حتى نقدر نعدّل الزر لاحقاً
            # صيغة الـ ID: iw_pub_WID أو iw_sec_WID أو iw_prv_WID أو iw_tmp_5m_WID
            # الـ WID دائماً هو الجزء الأخير بعد آخر _
            wid = room_id.rsplit("_", 1)[-1]
            if wid:
                try:
                    from SCR.handlers.inline_whisper import update_inline_msg_id
                    await update_inline_msg_id(wid, inline_message_id)
                    logger.info(f"inline whisper جاهز: {wid}")
                except Exception as _iwe:
                    logger.warning(f"whisper update_inline_msg_id failed: {_iwe}")

        elif game_type == "xo8":
            # المنشئ لا يُصبح لاعباً تلقائياً — يقدر يضغط "انضم" بنفسه
            if room_id not in inline_pending_rooms:
                inline_pending_rooms[room_id] = {
                    "game_type": "xo8",
                    "creator_id": chosen.from_user.id,
                    "player1_id": None,
                    "player1_name": None,
                    "player1_username": "",
                    "player1_confirmed": False,
                    "inline_message_id": inline_message_id,
                    "created_at": time.time(),
                }
                from SCR.core.bg_tasks import bg_task
                bg_task(_expire_room(room_id, bot), name=f"expire_room_{room_id}")
                logger.info(
                    f"إنشاء غرفة xo8 inline — المنشئ ({chosen.from_user.id}) "
                    f"ينتظر الانضمام يدوياً: {room_id}"
                )
            else:
                inline_pending_rooms[room_id]["inline_message_id"] = inline_message_id
                logger.debug(f"chosen_inline_result مكرر لـ xo8 {room_id} — تحديث imid")

        elif game_type == "hs":
            # The lobby is normally created in inline_query. Keep a fallback
            # for older/cached results, then bind the message id if Telegram
            # supplied it here.
            from SCR.games.common import check_private_chat_access, check_subscription
            from SCR.games.hideseek.game import (
                _waiting_caption_inline,
                _waiting_keyboard_inline,
                hs_manager,
                bind_inline_message,
            )

            creator_id = chosen.from_user.id
            if not await check_subscription(creator_id):
                try:
                    await bot.edit_message_text(
                        inline_message_id=inline_message_id,
                        text=(
                            f"{E.GHOST} <b>لعبة الغميضة الجماعية</b>\n\n"
                            "🔒 يجب الاشتراك في القناة الإجبارية أولاً ثم إعادة مشاركة اللعبة."
                        ),
                        parse_mode="HTML",
                    )
                except Exception as e:
                    logger.warning(f"تعذر عرض تنبيه الاشتراك للغميضة: {e}")
                return

            if not await check_private_chat_access(creator_id):
                bot_username = await get_bot_username()
                try:
                    await bot.edit_message_text(
                        inline_message_id=inline_message_id,
                        text=(
                            f"{E.GHOST} <b>لعبة الغميضة الجماعية</b>\n\n"
                            f"📱 افتح محادثة خاصة مع @{bot_username} أولاً، "
                            "ثم أعد مشاركة اللعبة من الإنلاين."
                        ),
                        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                            InlineKeyboardButton(
                                text="📱 افتح الخاص مع البوت",
                                url=f"https://t.me/{bot_username}?start=hs_pm",
                                style="primary",
                            )
                        ]]),
                        parse_mode="HTML",
                    )
                except Exception as e:
                    logger.warning(f"تعذر عرض تنبيه الخاص للغميضة: {e}")
                return

            key = room_id[len("hs_"):] if room_id.startswith("hs_") else ""
            game = hs_manager.get_inline(key) if key else None
            if game is None:
                key = key or uuid.uuid4().hex[:8]
                game = hs_manager.create_inline(
                    inline_message_id,
                    key,
                    creator_id,
                    chosen.from_user.first_name or "لاعب",
                )
            else:
                bind_inline_message(game, inline_message_id)

            bot_username = await get_bot_username()
            try:
                await bot.edit_message_text(
                    inline_message_id=inline_message_id,
                    text=_waiting_caption_inline(game, bot_username),
                    reply_markup=_waiting_keyboard_inline(game),
                    parse_mode="HTML",
                )
                logger.info(f"inline غميضة جاهزة مباشرة: {key}")
            except TelegramBadRequest as e:
                # The lobby is already rendered by InputTextMessageContent.
                # Telegram reports "message is not modified" when the
                # chosen-result handler repeats the exact same content and
                # keyboard. The game is valid in this case; never delete it.
                if "message is not modified" in str(e).lower():
                    logger.info(f"inline غميضة جاهزة مسبقاً: {key}")
                else:
                    logger.warning(f"فشل تجهيز لوحة الغميضة inline: {e}")
                    hs_manager.delete_inline(key)
            except Exception as e:
                logger.warning(f"فشل تجهيز لوحة الغميضة inline: {e}")
                hs_manager.delete_inline(key)
            return

        else:
            if room_id in inline_pending_rooms:
                logger.debug(f"غرفة inline {game_type} موجودة مسبقاً: {room_id} — تجاهل التكرار")
                return
            inline_pending_rooms[room_id] = {
                "game_type": game_type,
                "player1_id": chosen.from_user.id,
                "player1_name": chosen.from_user.first_name or "لاعب",
                "player1_username": chosen.from_user.username or "",
                "player1_confirmed": False,
                "inline_message_id": inline_message_id,
                "created_at": time.time(),
            }
            from SCR.core.bg_tasks import bg_task
            bg_task(_expire_room(room_id, bot), name=f"expire_room_{room_id}")
            logger.info(f"إنشاء غرفة inline {game_type}: {room_id}")

    # ── 3. معالج الانضمام ──
    @dp.callback_query(F.data.startswith("ig_join_"))
    async def join_inline_game(callback: CallbackQuery):
        room_id = callback.data[len("ig_join_"):]

        if room_id not in inline_pending_rooms:
            inline_message_id = callback.inline_message_id
            extracted_game_type = room_id.split("_")[0] if "_" in room_id else None
            game_info_obj = _game_info(extracted_game_type) if extracted_game_type else None
            single_player_types = {"minesweeper", "millionaire", "quiz", "mquiz3", "mquiz5", "mquiz10", "confession"}
            if not inline_message_id or not extracted_game_type or extracted_game_type in single_player_types or not game_info_obj:
                await callback.answer("⚠️ اللعبة غير موجودة أو انتهى وقتها", show_alert=True)
                return
            inline_pending_rooms[room_id] = {
                "game_type": extracted_game_type,
                "player1_id": callback.from_user.id,
                "player1_name": callback.from_user.first_name or "لاعب",
                "player1_username": callback.from_user.username or "",
                "player1_confirmed": True,
                "inline_message_id": inline_message_id,
                "created_at": time.time(),
            }
            from SCR.core.bg_tasks import bg_task
            bg_task(_expire_room(room_id, bot), name=f"expire_room_{room_id}")
            try:
                await bot.edit_message_text(
                    inline_message_id=inline_message_id,
                    text=(
                        f"{game_info_obj.get('emoji', f'{E.GAMEPAD}')} <b>{html.escape(game_info_obj.get('title', extracted_game_type))}</b>\n\n"
                        f"<blockquote>{E.PERSON} اللاعب الأول: <b>{html.escape(callback.from_user.first_name)}</b>\n"
                        f"{E.PEOPLE} في انتظار لاعب ثانٍ للانضمام...\n\n"
                        f"اضغط <b>انضم للعبة</b> للمنافسة {E.GAMEPAD}</blockquote>"
                    ),
                    reply_markup=_waiting_keyboard(room_id, extracted_game_type),
                    parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"inline channel join room create error: {e}")
            await callback.answer(f"✅ تم تسجيلك كلاعب أول، بانتظار لاعب ثاني")
            return

        room = inline_pending_rooms[room_id]
        game_type = room["game_type"]

        # ── معالجة خاصة لأربعة على التوالي ──
        # إنشاء اللوحة يتم بعد انضمام اللاعب الثاني، مثل بقية ألعاب اللوبي.
        if game_type == "connectfour":
            if callback.from_user.id == room["player1_id"]:
                room["player1_confirmed"] = True
                await callback.answer("✅ تم تسجيلك كلاعب أول، بانتظار لاعب ثانٍ")
                return

            from SCR.handlers.inline_connectfour import (
                _create_room,
                _edit,
                _start_turn_timer,
                inline_c4_rooms,
            )

            p1_id = room["player1_id"]
            p1_name = room["player1_name"] or "لاعب"
            p2_id = callback.from_user.id
            p2_name = callback.from_user.first_name or "لاعب"
            imid = room["inline_message_id"]
            inline_pending_rooms.pop(room_id, None)

            c4_room = _create_room(room_id, imid)
            c4_room.update(
                {
                    "player1": p1_id,
                    "player1_name": p1_name,
                    "player2": p2_id,
                    "player2_name": p2_name,
                    "status": "playing",
                    "current_player": 1,
                }
            )
            inline_c4_rooms[room_id] = c4_room
            _start_turn_timer(c4_room, bot)
            await _edit(c4_room, bot)
            await callback.answer("🎉 انضممت! بدأت اللعبة — الدور للأحمر")
            return

        # ── معالجة خاصة لـ XO8 ──
        if game_type == "xo8":
            uid = callback.from_user.id
            imid = room["inline_message_id"]

            game_info_xo8 = next((g for g in INLINE_GAMES if g["id"] == "xo8"),
                                 {"emoji": "❎", "title": "إكس أو 8×8"})

            # المقعد الأول لا يزال شاغراً
            if room.get("player1_id") is None:
                room["player1_id"]       = uid
                room["player1_name"]     = callback.from_user.first_name or "لاعب"
                room["player1_username"] = callback.from_user.username or ""
                room["player1_confirmed"] = True
                try:
                    await bot.edit_message_text(
                        inline_message_id=imid,
                        text=(
                            f"{game_info_xo8.get('emoji')} "
                            f"<b>{html.escape(game_info_xo8.get('title', 'إكس أو 8×8'))}</b>\n\n"
                            f"<blockquote>{E.PERSON} اللاعب الأول: "
                            f"<b>{html.escape(room['player1_name'])}</b>\n"
                            f"{E.PEOPLE} في انتظار لاعب ثانٍ للانضمام...\n\n"
                            f"اضغط <b>انضم للعبة</b> للمنافسة {E.GAMEPAD}</blockquote>"
                        ),
                        reply_markup=_waiting_keyboard(room_id, "xo8"),
                        parse_mode="HTML",
                    )
                except Exception as _xe:
                    logger.debug(f"xo8 player1-join edit error: {_xe}")
                await callback.answer("✅ تم تسجيلك كلاعب أول — بانتظار لاعب ثانٍ")
                return

            # اللاعب الأول موجود — منع انضمام نفس الشخص مرتين
            if uid == room["player1_id"]:
                await callback.answer(
                    "⏳ أنت اللاعب الأول بالفعل — في انتظار لاعب ثانٍ",
                    show_alert=True
                )
                return

            # اللاعب الثاني ينضم — ابدأ اللعبة الآن
            p1_id   = room["player1_id"]
            p1_name = room["player1_name"] or "لاعب"
            p2_id   = uid
            p2_name = callback.from_user.first_name or "لاعب"
            inline_pending_rooms.pop(room_id, None)

            _xo8_short_id = room_id[-8:]
            inline_xo8_games[_xo8_short_id] = {
                "board":        [_XO8_EMPTY] * (_XO8_SIZE * _XO8_SIZE),
                "p1_id":        p1_id,
                "p1_name":      p1_name,
                "p2_id":        p2_id,
                "p2_name":      p2_name,
                "imid":         imid,
                "current_turn": p1_id,
                "moves":        0,
                "start_time":   time.time(),
                "timeout_task": None,
            }
            _xo8_start_timeout(_xo8_short_id, bot)

            try:
                await callback.answer("🎉 انضممت! اللعبة بدأت")
            except Exception:
                pass

            from SCR.core.flood_safe import safe_call

            async def _xo8_start_edit() -> None:
                _st = inline_xo8_games.get(_xo8_short_id)
                if not _st:
                    return
                await bot.edit_message_text(
                    inline_message_id=imid,
                    text=_xo8_text(_st, f"بدأت اللعبة — اللاعب الأول يبدأ بـ {E.CROSS}"),
                    reply_markup=_xo8_keyboard(_xo8_short_id, _st["board"]),
                    parse_mode="HTML",
                )

            try:
                await safe_call(
                    _xo8_start_edit,
                    label="xo8/join2",
                    max_retries=2,
                    swallow_bad_request=True,
                )
            except Exception as _e2:
                logger.error(f"خطأ في بدء xo8 بعد انضمام اللاعب الثاني: {_e2}")
            return
        # ── نهاية المعالجة الخاصة لـ XO8 ──

        if callback.from_user.id == room["player1_id"]:
            room["player1_confirmed"] = True
            imid = room["inline_message_id"]
            try:
                game_info = next((g for g in INLINE_GAMES if g["id"] == game_type), {"emoji": f"{E.GAMEPAD}", "title": game_type})
                await bot.edit_message_text(
                    inline_message_id=imid,
                    text=(
                        f"{game_info.get('emoji', f'{E.GAMEPAD}')} <b>{html.escape(game_info.get('title', game_type))}</b>\n\n"
                        f"<blockquote>{E.PERSON} اللاعب الأول: <b>{html.escape(callback.from_user.first_name)}</b>\n"
                        f"{E.PEOPLE} في انتظار لاعب ثانٍ للانضمام...\n\n"
                        f"اضغط <b>انضم للعبة</b> للمنافسة {E.GAMEPAD}</blockquote>"
                    ),
                    reply_markup=_waiting_keyboard(room_id, game_type),
                    parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"inline self-join waiting update error: {e}")
            await callback.answer(f"✅ تم تسجيلك كلاعب أول، بانتظار لاعب ثاني")
            return

        inline_pending_rooms.pop(room_id, None)

        p1_id   = room["player1_id"]
        p1_name = room["player1_name"] or "لاعب"
        p2_id   = callback.from_user.id
        p2_name = callback.from_user.first_name or "لاعب"
        imid    = room["inline_message_id"]

        base = {
            "game_type": game_type,
            "p1_id": p1_id, "p1_name": p1_name,
            "p2_id": p2_id, "p2_name": p2_name,
            "imid": imid,
            "p1_choice": None, "p2_choice": None,
        }
        if game_type == "duel":
            base.update({
                "phase": "weapon_selection",
                "p1_weapon": None, "p2_weapon": None,
                "p1_hp": 100, "p2_hp": 100,
                "p1_defending": False, "p2_defending": False,
                "current_turn": p1_id,
                "last_log": "",
            })
        inline_active_games[room_id] = base

        await callback.answer(f"🎉 انضممت اختر في الرسالة 👆")

        # ── إعداد حالة الألعاب ذات المتطلبات الخاصة قبل التحديث ──
        # يجب أن يحدث هذا خارج safe_call حتى لا تُعاد هيئة اللوح عند إعادة المحاولة.
        _chk_board = None
        _chk_selectable: set = set()
        _chk_short_id: str = ""
        _xo8_short_id: str = ""

        if game_type == "checkers":
            from SCR.games.checkers.game import CheckersBoard
            _chk_short_id = room_id[-8:]
            _chk_board = CheckersBoard()
            _chk_selectable = {(r, c) for r, c, _ in _chk_board.get_all_valid_moves_for_player("white")}
            inline_checkers_games[_chk_short_id] = {
                "board":      _chk_board,
                "p1_id":      p1_id,
                "p1_name":    p1_name,
                "p2_id":      p2_id,
                "p2_name":    p2_name,
                "imid":       imid,
                "selected":   None,
                "start_time": time.time(),
            }
        elif game_type == "xo8":
            _xo8_short_id = room_id[-8:]
            inline_xo8_games[_xo8_short_id] = {
                "board":        [_XO8_EMPTY] * (_XO8_SIZE * _XO8_SIZE),
                "p1_id":        p1_id,
                "p1_name":      p1_name,
                "p2_id":        p2_id,
                "p2_name":      p2_name,
                "imid":         imid,
                "current_turn": p1_id,
                "moves":        0,
                "start_time":   time.time(),
                "timeout_task": None,   # يُحدَّث عبر _xo8_start_timeout
            }
            # بدء مؤقت التنظيف (10 دقائق خمول)
            _xo8_start_timeout(_xo8_short_id, bot)

        # ── دالة التحديث — تُستدعى عبر safe_call مع إعادة محاولة عند Flood ──
        async def _do_join_edit() -> None:
            if game_type == "rps":
                await bot.edit_message_text(
                    inline_message_id=imid,
                    text=_rps_text({}, p1_name, p2_name, {}),
                    reply_markup=_rps_keyboard(room_id),
                    parse_mode="HTML",
                )
            elif game_type == "duel":
                await bot.edit_message_text(
                    inline_message_id=imid,
                    text=_duel_weapon_select_text(p1_name, p2_name, base),
                    reply_markup=_duel_weapon_kb(room_id),
                    parse_mode="HTML",
                )
            elif game_type == "mahabis":
                await bot.edit_message_text(
                    inline_message_id=imid,
                    text=_mahabis_text_hide(p1_name, p2_name),
                    reply_markup=_mahabis_hide_keyboard(room_id),
                    parse_mode="HTML",
                )
            elif game_type == "checkers":
                await bot.edit_message_text(
                    inline_message_id=imid,
                    text=_ichk_status_text(p1_name, p2_name, _chk_board, f"{E.GAMEPAD} بدأت اللعبة {html.escape(p1_name)} يلعب أولاً ⚪"),
                    reply_markup=_ichk_board_keyboard(_chk_short_id, _chk_board, selectable=_chk_selectable),
                    parse_mode="HTML",
                )
            elif game_type == "xo8":
                # الحالة قد تُحذف بشكل متزامن — تحقق قبل الوصول
                _xo8_state = inline_xo8_games.get(_xo8_short_id)
                if not _xo8_state:
                    logger.debug(f"[xo8] لعبة {_xo8_short_id} غير موجودة عند التحديث — تجاهل")
                    return
                await bot.edit_message_text(
                    inline_message_id=imid,
                    text=_xo8_text(_xo8_state, f"بدأت اللعبة اللاعب الأول يبدأ بـ {E.CROSS}"),
                    reply_markup=_xo8_keyboard(_xo8_short_id, _xo8_state["board"]),
                    parse_mode="HTML",
                )

        # safe_call يعيد المحاولة حتى max_retries=2 عند TelegramRetryAfter
        # ويبتلع TelegramBadRequest (message is not modified) بصمت.
        from SCR.core.flood_safe import safe_call
        try:
            await safe_call(
                _do_join_edit,
                label=f"join/{game_type}",
                max_retries=2,
                swallow_bad_request=True,
            )
        except Exception as e:
            _e_str = str(e)
            if "MESSAGE_ID_INVALID" in _e_str or "message is not modified" in _e_str:
                logger.debug(f"تحديث inline بعد الانضمام ({game_type}) - رسالة منتهية: {e}")
            else:
                logger.error(f"خطأ في تحديث رسالة inline بعد الانضمام ({game_type}): {e}")

    # ── تسجيل معالجات الألعاب من وحدات منفصلة ──
    from SCR.handlers.inline_games import (
        _h_rps, _h_duel, _h_mahabis, _h_xo8, _h_checkers,
        _h_minesweeper, _h_mill, _h_quiz, _h_multiquiz,
        _h_roulette, _h_ahkam, _h_fun,
    )
    _h_rps.register(dp, bot)
    _h_duel.register(dp, bot)
    _h_mahabis.register(dp, bot)
    _h_xo8.register(dp, bot)
    _h_checkers.register(dp, bot)
    _h_minesweeper.register(dp, bot)
    _h_mill.register(dp, bot)
    _h_quiz.register(dp, bot)
    _h_multiquiz.register(dp, bot)
    _h_roulette.register(dp, bot)
    _h_ahkam.register(dp, bot)
    _h_fun.register(dp, bot)

    from SCR.handlers.inline_whisper import register_inline_whisper_callbacks
    register_inline_whisper_callbacks(dp, bot)
