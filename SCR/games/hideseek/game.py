"""
لعبة الغميضة الجماعية — Hide and Seek
نظام 30 لاعباً مع 30 مربعاً رقمياً.
"""

import asyncio
import json
import logging
import os
import random
import secrets
import string
import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Dict, List, Optional, Set, Union

from aiogram import Router, types, F
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)

from SCR.games.common import (
    check_bot_admin,
    check_private_chat_access,
    check_subscription,
    create_user_mention,
    send_subscription_required,
    get_bot,
    get_bot_username,
    is_group_chat,
    update_game_stats,
)

logger = logging.getLogger(__name__)
router = Router()

HIDE_TIME = 45
SEEK_TIME = 120
MIN_PLAYERS = 2
MAX_PLAYERS = 30
TOTAL_SPOTS = 30
SPOT_COLS = 6
INITIAL_SEARCH_ATTEMPTS = 5
SEARCH_REWARD = 2
MAX_SEARCH_ATTEMPTS = 8
SEEKERS_THRESHOLD = 21
REQUIRED_FOUND = 5

GAMES_FILE = os.environ.get(
    "HIDESEEK_GAMES_FILE",
    os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
        "var",
        "hideseek_active_games.json",
    ),
)
os.makedirs(os.path.dirname(GAMES_FILE) or ".", exist_ok=True)


class HideSeekPhase(Enum):
    WAITING = "waiting"
    HIDING = "hiding"
    SEEKING = "seeking"
    FINISHED = "finished"


@dataclass
class HSPlayer:
    user_id: int
    first_name: str
    username: str
    spot_index: int = -1
    is_found: bool = False
    pm_msg_id: int = 0


class HideSeekGame:
    def __init__(self, chat_id: int, message_id: int, creator_id: int, creator_name: str):
        self.chat_id = chat_id
        self.message_id = message_id
        self.creator_id = creator_id
        self.creator_name = creator_name
        self.players: Dict[int, HSPlayer] = {}
        self.phase = HideSeekPhase.WAITING
        self.seeker_ids: List[int] = []
        self.hider_ids: List[int] = []
        self.spots: List[Dict] = []
        self.hider_spots: Dict[int, int] = {}
        self.searched_spots: Set[int] = set()
        self.found_hiders: Set[int] = set()
        self.search_attempts: Dict[int, int] = {}
        self.current_seeker_index: int = 0
        self.search_lock = asyncio.Lock()
        self.hide_task: Optional[asyncio.Task] = None
        self.seek_task: Optional[asyncio.Task] = None
        self.update_task: Optional[asyncio.Task] = None
        self.created_at = time.time()
        self.hide_started_at: float = 0.0
        self.seek_started_at: float = 0.0
        self.seek_cooldown_until: float = 0.0
        self.is_photo = False
        self.inline_msg_id: Optional[str] = None
        self.inline_key: str = ""
        self._player_list_expanded: Dict[int, bool] = {}

        self.players[creator_id] = HSPlayer(
            user_id=creator_id,
            first_name=creator_name,
            username="",
        )

    def add_player(self, user_id: int, first_name: str, username: str) -> bool:
        if self.phase != HideSeekPhase.WAITING:
            return False
        if user_id in self.players:
            return False
        if len(self.players) >= MAX_PLAYERS:
            return False
        self.players[user_id] = HSPlayer(
            user_id=user_id,
            first_name=first_name,
            username=username,
        )
        return True

    def can_start(self) -> bool:
        return len(self.players) >= MIN_PLAYERS

    def start_hiding(self):
        self.phase = HideSeekPhase.HIDING
        self.hide_started_at = time.time()
        player_ids = list(self.players.keys())
        num_seekers = 2 if len(player_ids) >= SEEKERS_THRESHOLD else 1
        self.seeker_ids = random.sample(player_ids, num_seekers)
        self.hider_ids = [uid for uid in player_ids if uid not in self.seeker_ids]
        self.spots = [{"id": i, "label": f"{i+1:02d}"} for i in range(TOTAL_SPOTS)]
        self.hider_spots = {}
        self.searched_spots = set()
        self.found_hiders = set()
        self.search_attempts = {sid: INITIAL_SEARCH_ATTEMPTS for sid in self.seeker_ids}
        self.current_seeker_index = 0
        for player in self.players.values():
            player.spot_index = -1
            player.is_found = False

    def hiders(self) -> List[HSPlayer]:
        return [p for uid, p in self.players.items() if uid in self.hider_ids]

    def all_hiders_chosen(self) -> bool:
        return all(
            self.hider_spots.get(uid, -1) >= 0
            for uid in self.hider_ids
        )

    def get_hider_by_spot(self, spot_idx: int) -> Optional[HSPlayer]:
        for uid, spot in self.hider_spots.items():
            if spot == spot_idx:
                return self.players.get(uid)
        return None

    def found_count(self) -> int:
        return len(self.found_hiders)

    def total_hiders(self) -> int:
        return len(self.hider_ids)

    def required_found(self) -> int:
        return min(REQUIRED_FOUND, self.total_hiders())

    def seekers_finished(self) -> bool:
        if not self.seeker_ids:
            return True
        return all(
            self.search_attempts.get(sid, 0) <= 0
            for sid in self.seeker_ids
        )

    def finish(self):
        self.phase = HideSeekPhase.FINISHED
        try:
            current_task = asyncio.current_task()
        except RuntimeError:
            current_task = None
        if self.hide_task and self.hide_task is not current_task and not self.hide_task.done():
            self.hide_task.cancel()
        if self.seek_task and self.seek_task is not current_task and not self.seek_task.done():
            self.seek_task.cancel()
        if self.update_task and self.update_task is not current_task and not self.update_task.done():
            self.update_task.cancel()


class HideSeekManager:
    def __init__(self):
        self.games: Dict[str, HideSeekGame] = {}
        self.inline_games: Dict[str, HideSeekGame] = {}

    def _key(self, chat_id: int, creator_id: int) -> str:
        return f"hs_{chat_id}_{creator_id}"

    def create(self, chat_id: int, message_id: int, creator_id: int, creator_name: str) -> HideSeekGame:
        k = self._key(chat_id, creator_id)
        if k in self.games:
            self.games[k].finish()
        game = HideSeekGame(chat_id, message_id, creator_id, creator_name)
        self.games[k] = game
        return game

    def create_inline(self, inline_msg_id: str, key: str, creator_id: int, creator_name: str) -> HideSeekGame:
        old = self.inline_games.pop(key, None)
        if old:
            old.finish()
        game = HideSeekGame(chat_id=0, message_id=0, creator_id=creator_id, creator_name=creator_name)
        game.inline_msg_id = inline_msg_id
        game.inline_key = key
        self.inline_games[key] = game
        return game

    def get(self, chat_id: int, creator_id: int) -> Optional[HideSeekGame]:
        return self.games.get(self._key(chat_id, creator_id))

    def get_inline(self, key: str) -> Optional[HideSeekGame]:
        return self.inline_games.get(key)

    def find_by_chat(self, chat_id: int) -> Optional[HideSeekGame]:
        for g in self.games.values():
            if g.chat_id == chat_id and g.phase != HideSeekPhase.FINISHED:
                return g
        return None

    def delete(self, chat_id: int, creator_id: int):
        k = self._key(chat_id, creator_id)
        self.games.pop(k, None)

    def delete_inline(self, key: str):
        self.inline_games.pop(key, None)

    def cleanup_old(self):
        now = time.time()
        old = [k for k, g in self.games.items() if now - g.created_at > 3600]
        for k in old:
            self.games[k].finish()
            del self.games[k]
        old_il = [k for k, g in self.inline_games.items() if now - g.created_at > 3600]
        for k in old_il:
            self.inline_games[k].finish()
            del self.inline_games[k]


hs_manager = HideSeekManager()


def bind_inline_message(game: HideSeekGame, inline_message_id: Optional[str]) -> bool:
    """Attach the Telegram message id when an inline callback provides it.

    Telegram can omit ``inline_message_id`` from ChosenInlineResult.  Inline
    callbacks do include it, so the first button press is a reliable fallback
    point for connecting the already-created lobby to its shared message.
    """
    if not inline_message_id:
        return False
    if game.inline_msg_id and game.inline_msg_id != inline_message_id:
        logger.warning(
            "Ignoring inline message id change for hide-and-seek game %s",
            game.inline_key,
        )
        return False
    game.inline_msg_id = inline_message_id
    return True


_game_locks: Dict[str, asyncio.Lock] = {}


def _get_game_lock(game: HideSeekGame) -> asyncio.Lock:
    key = game.inline_key if game.inline_key else f"{game.chat_id}_{game.creator_id}"
    if key not in _game_locks:
        _game_locks[key] = asyncio.Lock()
    return _game_locks[key]


def _next_seeker_with_attempts(game: HideSeekGame, start_idx: int) -> int:
    if not game.seeker_ids:
        return 0
    n = len(game.seeker_ids)
    for i in range(n):
        idx = (start_idx + i) % n
        sid = game.seeker_ids[idx]
        if game.search_attempts.get(sid, 0) > 0:
            return idx
    return start_idx


_inline_hsi_locks: Dict[str, asyncio.Lock] = {}


def _get_hsi_lock(key: str) -> asyncio.Lock:
    if key not in _inline_hsi_locks:
        _inline_hsi_locks[key] = asyncio.Lock()
    return _inline_hsi_locks[key]


def _encode_chat_id(chat_id: int) -> str:
    """Keep negative group ids intact inside underscore-delimited callbacks."""
    return f"m{abs(chat_id)}" if chat_id < 0 else str(chat_id)


def _decode_chat_id(value: str) -> int:
    return -int(value[1:]) if value.startswith("m") else int(value)


def _assign_missing_hiders(game: HideSeekGame, only_uid: Optional[int] = None) -> None:
    """Assign a private fallback spot to hiders who ran out of time.

    The fallback is server-side only and is never rendered on a shared board.
    Keeping the player object in sync also makes the private progress state
    and the persisted state agree.
    """
    occupied = set(game.hider_spots.values())
    target_ids = [only_uid] if only_uid is not None else game.hider_ids
    for uid in target_ids:
        if uid not in game.hider_ids:
            continue
        if uid in game.hider_spots:
            player = game.players.get(uid)
            if player:
                player.spot_index = game.hider_spots[uid]
            continue
        available = [i for i in range(TOTAL_SPOTS) if i not in occupied]
        if not available:
            break
        spot = random.choice(available)
        game.hider_spots[uid] = spot
        occupied.add(spot)
        player = game.players.get(uid)
        if player:
            player.spot_index = spot


def _gid(game: HideSeekGame) -> str:
    return f"{_encode_chat_id(game.chat_id)}_{game.creator_id}"


def _build_spot_keyboard(spots: List[Dict], disabled: Set[int] = None,
                          label_map: Dict[int, str] = None, callback_prefix: str = "hs_spot_",
                          callback_formatter: Optional[Callable[[int], str]] = None) -> InlineKeyboardMarkup:
    buttons: List[List[InlineKeyboardButton]] = []
    row: List[InlineKeyboardButton] = []
    for spot in spots:
        idx = spot["id"]
        if disabled and idx in disabled:
            text = (label_map or {}).get(idx, "❌")
            btn = InlineKeyboardButton(text=text, callback_data="hs_noop")
        else:
            cb = callback_formatter(idx) if callback_formatter else f"{callback_prefix}{idx}"
            btn = InlineKeyboardButton(text=spot["label"], callback_data=cb, style="primary")
        row.append(btn)
        if len(row) == SPOT_COLS:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _waiting_keyboard(game: HideSeekGame) -> InlineKeyboardMarkup:
    n = len(game.players)
    ready = "✅" if n >= MIN_PLAYERS else f"⏳ {MIN_PLAYERS - n} مطلوب"
    buttons: List[List[InlineKeyboardButton]] = [
        [InlineKeyboardButton(
            text=f"➕ انضم للعبة ({n}/{MAX_PLAYERS})",
            callback_data=f"hs_join_{_gid(game)}", style="success")],
        [
            InlineKeyboardButton(
                text=f"▶️ ابدأ اللعبة {ready}",
                callback_data=f"hs_start_{_gid(game)}", style="primary"),
            InlineKeyboardButton(
                text="❌ إلغاء",
                callback_data=f"hs_cancel_{_gid(game)}", style="danger"),
        ],
        [InlineKeyboardButton(
            text="🚪 مغادرة اللعبة",
            callback_data=f"hs_leave_{_gid(game)}", style="danger")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _hiding_keyboard(game: HideSeekGame) -> InlineKeyboardMarkup:
    """Private keyboard for one hider.

    Occupied spots are deliberately not disabled here.  This keyboard is sent
    to a single private chat, but disabling occupied spots would still reveal
    the other hiders' locations to that player.  Uniqueness is enforced by the
    callback handler instead.
    """
    gid = _gid(game)

    def formatter(idx: int) -> str:
        return f"hs_h_{gid}_{idx}"

    return _build_spot_keyboard(game.spots, callback_formatter=formatter)


def _seeking_keyboard(game: HideSeekGame) -> InlineKeyboardMarkup:
    label_map = {idx: "❌" for idx in game.searched_spots}
    for idx in game.searched_spots:
        if idx in game.hider_spots.values():
            label_map[idx] = "🔴"
    gid = _gid(game)

    def formatter(idx: int) -> str:
        return f"hs_s_{gid}_{idx}"

    return _build_spot_keyboard(game.spots, disabled=game.searched_spots, label_map=label_map, callback_formatter=formatter)


def _waiting_keyboard_inline(game: HideSeekGame) -> InlineKeyboardMarkup:
    n = len(game.players)
    ready = "✅" if n >= MIN_PLAYERS else f"⏳ {MIN_PLAYERS - n} مطلوب"
    key = game.inline_key
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"➕ انضم للعبة ({n}/{MAX_PLAYERS})", callback_data=f"hsi_join_{key}", style="success")],
        [
            InlineKeyboardButton(text=f"▶️ ابدأ اللعبة {ready}", callback_data=f"hsi_start_{key}", style="primary"),
            InlineKeyboardButton(text="❌ إلغاء", callback_data=f"hsi_cancel_{key}", style="danger"),
        ],
        [InlineKeyboardButton(text="🚪 مغادرة اللعبة", callback_data=f"hsi_leave_{key}", style="danger")],
    ])


def _hiding_keyboard_inline(game: HideSeekGame) -> InlineKeyboardMarkup:
    key = game.inline_key

    def formatter(idx: int) -> str:
        return f"hsi_h_{key}_{idx}"

    # This keyboard is sent only to the hider's private chat.  Never put it on
    # the shared inline message: its disabled buttons expose hidden locations.
    return _build_spot_keyboard(game.spots, callback_formatter=formatter)


def _seeking_keyboard_inline(game: HideSeekGame) -> InlineKeyboardMarkup:
    label_map = {idx: "❌" for idx in game.searched_spots}
    for idx in game.searched_spots:
        if idx in game.hider_spots.values():
            label_map[idx] = "🔴"
    key = game.inline_key

    def formatter(idx: int) -> str:
        return f"hsi_s_{key}_{idx}"

    return _build_spot_keyboard(game.spots, disabled=game.searched_spots, label_map=label_map, callback_formatter=formatter)


def _waiting_caption(game: HideSeekGame) -> str:
    loc_name = f"🟦🟥 لوحة {TOTAL_SPOTS} خانة"
    n = len(game.players)
    players_list = list(game.players.values())
    creator_id = game.creator_id
    player_lines = _player_list_spoiler(
        players_list,
        prefix="🎮",
        suffix_fn=lambda p: "👑" if p.user_id == creator_id else "",
    )
    need = MIN_PLAYERS - n
    status = f"⚠️ يلزم {need} لاعب إضافي على الأقل" if need > 0 else "✅ جاهزون للبدء!"
    return (
        f"🙈 <b>لعبة الغميضة</b>\n"
        f"━━━━━━━━━━━━━━━━\n"
        f"{loc_name}\n\n"
        f"👥 <b>اللاعبون ({n}/{MAX_PLAYERS}):</b>\n"
        f"{player_lines}\n"
        f"{status}\n\n"
        f"<i>💡 اضغط «انضم للعبة» للمشاركة — يبدأها المنشئ فقط</i>"
    )


def _hiding_caption(game: HideSeekGame) -> str:
    chosen = sum(1 for p in game.hiders() if p.spot_index >= 0)
    total = game.total_hiders()
    return (
        f"🏃 <b>مرحلة الاختباء بدأت!</b>\n"
        f"━━━━━━━━━━━━━━━━\n"
        f"⏰ <b>لديك {HIDE_TIME} ثانية فقط!</b>\n"
        f"📊 اختار مكانه: {chosen}/{total}\n\n"
        f"🔒 أماكن الاختباء سرية ولا تظهر على اللوحة العامة.\n"
        f"<i>📱 المختبئون: افتحوا الخاص مع البوت واختاروا أماكنكم.</i>"
    )


def _waiting_caption_inline(game: HideSeekGame, bot_username: str) -> str:
    loc_name = f"🟦🟥 لوحة {TOTAL_SPOTS} خانة"
    n = len(game.players)
    creator_id = game.creator_id
    player_lines = _player_list_spoiler(
        list(game.players.values()),
        prefix="🎮",
        suffix_fn=lambda p: "👑" if p.user_id == creator_id else "",
    )
    need = MIN_PLAYERS - n
    status = f"⚠️ يلزم {need} لاعب إضافي على الأقل" if need > 0 else "✅ جاهزون للبدء!"
    return (
        f"🙈 <b>لعبة الغميضة</b>\n"
        f"━━━━━━━━━━━━━━━━\n"
        f"{loc_name}\n\n"
        f"👥 <b>اللاعبون ({n}/{MAX_PLAYERS}):</b>\n"
        f"{player_lines}\n"
        f"{status}\n\n"
        f"<blockquote expandable>📱 <b>قبل الانضمام</b>\n"
        f"افتح محادثة خاصة مع @{bot_username} أولاً.\n"
        f"سيرسل لك البوت تعليمات دورك هناك.</blockquote>"
    )


def _hiding_caption_inline(game: HideSeekGame, bot_username: str) -> str:
    chosen = sum(1 for p in game.hiders() if p.spot_index >= 0)
    total = game.total_hiders()
    return (
        f"🏃 <b>مرحلة الاختباء بدأت!</b>\n"
        f"━━━━━━━━━━━━━━━━\n"
        f"⏰ <b>لديك {HIDE_TIME} ثانية فقط!</b>\n"
        f"📊 اختار مكانه: {chosen}/{total}\n\n"
        f"🔒 أماكن الاختباء سرية ولا تظهر على اللوحة العامة.\n\n"
        f"<blockquote>📱 افتح محادثتك الخاصة مع @{bot_username}\n"
        f"اختر مكان اختبائك قبل انتهاء العد التنازلي ⏰</blockquote>"
    )


MAX_DISPLAY_NAME_CHARS = 18


def _short_display_name(name: Optional[str]) -> str:
    """Keep Telegram mention labels compact without breaking the HTML link."""
    clean = (name or "").replace("\u200b", "").replace("\u3164", "")
    clean = " ".join(clean.split()).strip() or "لاعب"
    if len(clean) <= MAX_DISPLAY_NAME_CHARS:
        return clean
    return clean[: MAX_DISPLAY_NAME_CHARS - 1].rstrip() + "…"


def _blockquote_lines(lines: List[str], expandable: bool = False) -> str:
    if not lines:
        return "<blockquote>لا يوجد</blockquote>"
    suffix = " expandable" if expandable else ""
    return f"<blockquote{suffix}>\n" + "\n".join(lines) + "\n</blockquote>"


def _player_list_spoiler(
    players: List["HSPlayer"], prefix: str = "🫣",
    suffix_fn=None, visible: int = 5,
) -> str:
    """Render compact, valid Telegram HTML; fold the whole list at five names."""
    del visible  # Kept for compatibility with older callers.
    if not players:
        return "<blockquote>لا يوجد</blockquote>"

    lines: List[str] = []
    for p in players:
        base = f"{prefix} {create_user_mention(_short_display_name(p.first_name), p.user_id)}"
        if suffix_fn:
            suf = suffix_fn(p)
            if suf:
                base = f"{base} {suf}"
        lines.append(base)
    return _blockquote_lines(lines, expandable=len(players) >= 5)

def _seeking_caption(game: HideSeekGame) -> str:
    found = game.found_count()
    required = game.required_found()

    found_players = [game.players[uid] for uid in game.found_hiders if uid in game.players]

    found_text = _player_list_spoiler(found_players)

    if game.seek_started_at > 0:
        elapsed = time.time() - game.seek_started_at
        time_left = max(0, int(SEEK_TIME - elapsed))
        m, s = divmod(time_left, 60)
        timer_line = f"⏱️ <b>الوقت المتبقي:</b> {m}:{s:02d}\n"
    else:
        timer_line = f"⏱️ <b>الوقت المتاح:</b> {SEEK_TIME} ثانية\n"

    found_block = found_text

    return (
        f"🔍 <b>بدأ البحث!</b>\n"
        f"━━━━━━━━━━━━━━━━\n"
        f"🕵️ <b>عدد الباحثين:</b> {len(game.seeker_ids)}\n"
        f"📊 <b>النتيجة:</b> {found}/{required}\n"
        f"{timer_line}"
        f"🔒 أماكن المختبئين غير المكتشفة تبقى سرية.\n"
        f"👤 <b>المختبئون المتبقون:</b> {game.total_hiders() - found}\n"
        f"🔎 <b>من تم العثور عليهم:</b>\n"
        f"{found_block}"
    )


def _results_caption(game: HideSeekGame) -> str:
    found = game.found_count()
    required = game.required_found()
    total = game.total_hiders()
    seeker_names = [
        create_user_mention(_short_display_name(game.players[sid].first_name), sid)
        for sid in game.seeker_ids
        if sid in game.players
    ]

    if found >= required:
        outcome = (
            f"🏆 <b>فاز الباحثون!</b>\n"
            f"عثروا على {found} من أصل {total} مختبئين 🎯"
        )
    elif game.seekers_finished():
        outcome = (
            f"🎉 <b>فاز المختبئون!</b>\n"
            f"لم يعثر الباحثون على العدد المطلوب — فاز المختبئون 🫣"
        )
    else:
        outcome = (
            f"⏰ <b>انتهى الوقت!</b>\n"
            f"النتيجة النهائية: {found}/{required} — نجا المختبئون 🫣"
        )

    hider_result_lines = []
    for p in game.hiders():
        status = "✅ اكتُشف" if p.user_id in game.found_hiders else "🫣 نجا"
        hider_result_lines.append(
            f"{status} {create_user_mention(_short_display_name(p.first_name), p.user_id)}"
        )
    hider_results_block = _blockquote_lines(
        hider_result_lines,
        expandable=len(hider_result_lines) >= 5,
    )

    return (
        f"🙈 <b>نتائج الغميضة</b>\n"
        f"━━━━━━━━━━━━━━━━\n"
        f"{outcome}\n\n"
        f"🕵️ الباحثون: {' و '.join(seeker_names)}\n\n"
        + hider_results_block
    )


def _results_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_hideseek", style="primary")],
        [InlineKeyboardButton(text="🏠 القائمة الرئيسية", callback_data="main_menu", style="danger")],
    ])


async def _update_game_msg(game: HideSeekGame, text: str, kb: Optional[InlineKeyboardMarkup] = None):
    bot = get_bot()
    if game.inline_msg_id:
        try:
            await bot.edit_message_text(
                inline_message_id=game.inline_msg_id,
                text=text,
                reply_markup=kb,
                parse_mode="HTML",
            )
        except TelegramBadRequest:
            pass
        except Exception as e:
            logger.debug(f"update_inline_msg error: {e}")
        return
    if game.inline_key and game.chat_id == 0:
        # An inline callback should always provide inline_message_id. Avoid
        # sending an invalid chat_id=0 request if Telegram sends a malformed
        # callback instead.
        logger.warning("Inline hide-and-seek game has no inline_message_id: %s", game.inline_key)
        return
    try:
        if game.is_photo:
            await bot.edit_message_caption(
                chat_id=game.chat_id,
                message_id=game.message_id,
                caption=text,
                reply_markup=kb,
                parse_mode="HTML",
            )
        else:
            await bot.edit_message_text(
                chat_id=game.chat_id,
                message_id=game.message_id,
                text=text,
                reply_markup=kb,
                parse_mode="HTML",
            )
    except TelegramBadRequest:
        pass
    except Exception as e:
        logger.debug(f"update_game_msg error: {e}")


async def hideseek_command(event: Union[types.Message, types.CallbackQuery], state=None):
    is_cb = isinstance(event, types.CallbackQuery)
    message = event.message if is_cb else event
    user = event.from_user
    bot = get_bot()

    if is_cb and message is None:
        inline_msg_id = event.inline_message_id
        if not inline_msg_id:
            await event.answer("❌ خطأ: لا يمكن إنشاء اللعبة هنا", show_alert=True)
            return
        if not await check_subscription(user.id):
            await event.answer("🔒 يجب الاشتراك في القناة الإجبارية أولاً", show_alert=True)
            return
        if not await check_private_chat_access(user.id):
            bot_username = await get_bot_username()
            await event.answer(
                f"📱 افتح محادثة خاصة مع @{bot_username} أولاً ثم أعد إنشاء اللعبة.",
                show_alert=True,
            )
            return
        existing = next(
            (g for g in hs_manager.inline_games.values() if g.inline_msg_id == inline_msg_id),
            None,
        )
        if existing:
            await event.answer("⚠️ اللعبة موجودة بالفعل — انضم عبر الأزرار", show_alert=True)
            return
        key = ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(8))
        game = hs_manager.create_inline(inline_msg_id, key, user.id, user.first_name)
        try:
            await bot.edit_message_text(
                inline_message_id=inline_msg_id,
                text=_waiting_caption_inline(game, await get_bot_username()),
                reply_markup=_waiting_keyboard_inline(game),
                parse_mode="HTML",
            )
        except Exception as e:
            logger.warning(f"Inline game start failed: {e}")
            hs_manager.delete_inline(key)
            await event.answer("❌ فشل إنشاء اللعبة. تأكد من تفعيل البوت في خاصك أولاً.", show_alert=True)
            return
        await event.answer("✅ تم إنشاء لعبة الغميضة! اضغط انضم للمشاركة 🙈")
        return

    if not is_group_chat(message.chat.id, user.id):
        bot_username = await get_bot_username()
        add_url = f"https://t.me/{bot_username}?startgroup=true"
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ أضف البوت لمجموعتك", url=add_url)],
            [InlineKeyboardButton(text="🏠 القائمة", callback_data="main_menu")],
        ])
        text = (
            "🙈 <b>لعبة الغميضة الجماعية</b>\n\n"
            "هذه لعبة جماعية مثيرة! تحتاج مجموعة للعب 👥\n\n"
            "📌 <b>كيف تلعب:</b>\n"
            "① أضف البوت لمجموعتك\n"
            "② اكتب <code>الغميضة</code> لبدء اللعبة\n"
            "③ انضم الأصدقاء (2 - 30 لاعبين)\n"
            "④ ابدأ اللعبة!\n\n"
            "🕵️ <b>هدف اللعبة:</b>\n"
            "• البوت يختار <b>باحثاً</b> عشوائياً\n"
            "• الباقون <b>يختبئون</b> سرياً في رسائلهم الخاصة\n"
            "• الباحث يحاول إيجادهم عبر أزرار الأماكن\n"
            "• 30 مكاناً مختلفاً — كل جولة مفاجأة جديدة! 🎲"
        )
        if is_cb:
            try:
                await message.edit_text(text, reply_markup=kb, parse_mode="HTML")
            except Exception:
                await message.answer(text, reply_markup=kb, parse_mode="HTML")
            await event.answer()
        else:
            await message.answer(text, reply_markup=kb, parse_mode="HTML")
        return

    if not await check_private_chat_access(user.id, message.chat.id):
        user_mention = create_user_mention(user.first_name, user.id)
        await send_private_block_required(event if is_cb else message, user_mention)
        if is_cb:
            await event.answer()
        return

    is_admin = await check_bot_admin(message.chat.id)
    if not is_admin:
        msg = "⚠️ يجب تعيين البوت مشرفاً في المجموعة أولاً!"
        if is_cb:
            await event.answer(msg, show_alert=True)
        else:
            await message.answer(msg)
        return

    is_subscribed = await check_subscription(user.id)
    if not is_subscribed:
        user_mention = create_user_mention(user.first_name, user.id)
        text = (
            f"🔒 {user_mention}\n\n"
            f"اشترك في القناة لاستخدام البوت:\n"
            f"📢 {FORCE_CHANNEL}\n\n"
            "ثم اضغط «تحقق من الاشتراك»"
        )
        if is_cb:
            try:
                await message.edit_text(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
            except Exception:
                pass
            await event.answer()
        else:
            await message.answer(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
        return

    existing = hs_manager.find_by_chat(message.chat.id)
    if existing:
        msg = "⚠️ هناك لعبة جارية بالفعل! انتظر انتهاءها."
        if is_cb:
            await event.answer(msg, show_alert=True)
        else:
            await message.answer(msg)
        return

    placeholder = await message.answer("🙈 جاري إنشاء لعبة الغميضة...")
    game = hs_manager.create(message.chat.id, placeholder.message_id, user.id, user.first_name)

    caption = _waiting_caption(game)
    kb = _waiting_keyboard(game)

    try:
        await placeholder.delete()
        text_msg = await bot.send_message(
            chat_id=game.chat_id,
            text=caption,
            reply_markup=kb,
            parse_mode="HTML",
        )
        game.message_id = text_msg.message_id
        game.is_photo = False
    except Exception as e:
        logger.error(f"hideseek send failed: {e}")

    if is_cb:
        await event.answer()


async def hs_join_handler(callback: CallbackQuery):
    parts = callback.data.split("_")
    if len(parts) < 4:
        await callback.answer("❌ خطأ", show_alert=True)
        return
    try:
        chat_id = _decode_chat_id(parts[2])
        creator_id = int(parts[3])
    except (ValueError, IndexError):
        await callback.answer("❌ خطأ", show_alert=True)
        return

    game = hs_manager.get(chat_id, creator_id)
    if not game or game.phase != HideSeekPhase.WAITING:
        await callback.answer("❌ اللعبة غير متاحة أو بدأت بالفعل", show_alert=True)
        return

    if not await check_subscription(callback.from_user.id):
        await send_subscription_required(callback)
        return

    if not await check_private_chat_access(callback.from_user.id, chat_id):
        await callback.answer(
            "📱 يجب بدء محادثة مع البوت أولاً!\nافتح البوت في الخاص ثم حاول مجدداً",
            show_alert=True,
        )
        return

    success = game.add_player(
        callback.from_user.id,
        callback.from_user.first_name,
        callback.from_user.username or "",
    )
    if not success:
        if callback.from_user.id in game.players:
            await callback.answer("⚠️ أنت منضم بالفعل!", show_alert=True)
        else:
            await callback.answer("⚠️ اللعبة مكتملة العدد!", show_alert=True)
        return

    await _update_game_msg(game, _waiting_caption(game), _waiting_keyboard(game))
    await callback.answer(f"✅ انضممت للعبة! ({len(game.players)}/{MAX_PLAYERS})")
    save_games()


async def hs_leave_handler(callback: CallbackQuery):
    parts = callback.data.split("_")
    if len(parts) < 4:
        await callback.answer("❌ خطأ", show_alert=True)
        return
    try:
        chat_id = _decode_chat_id(parts[2])
        creator_id = int(parts[3])
    except (ValueError, IndexError):
        await callback.answer("❌ خطأ", show_alert=True)
        return

    game = hs_manager.get(chat_id, creator_id)
    if not game or game.phase != HideSeekPhase.WAITING:
        await callback.answer("❌ اللعبة غير متاحة أو بدأت بالفعل", show_alert=True)
        return
    if callback.from_user.id == game.creator_id:
        await callback.answer("⚠️ منشئ اللعبة لا يغادر — استخدم «إلغاء»", show_alert=True)
        return
    if callback.from_user.id not in game.players:
        await callback.answer("⚠️ أنت غير منضم للعبة", show_alert=True)
        return

    del game.players[callback.from_user.id]
    await _update_game_msg(game, _waiting_caption(game), _waiting_keyboard(game))
    await callback.answer("✅ غادرت اللعبة")
    save_games()


async def hs_start_handler(callback: CallbackQuery):
    parts = callback.data.split("_")
    if len(parts) < 4:
        await callback.answer("❌ خطأ", show_alert=True)
        return
    try:
        chat_id = _decode_chat_id(parts[2])
        creator_id = int(parts[3])
    except (ValueError, IndexError):
        await callback.answer("❌ خطأ", show_alert=True)
        return

    game = hs_manager.get(chat_id, creator_id)
    if not game:
        await callback.answer("❌ اللعبة غير موجودة", show_alert=True)
        return
    if game.phase != HideSeekPhase.WAITING:
        await callback.answer("⚠️ اللعبة بدأت بالفعل", show_alert=True)
        return
    if callback.from_user.id != game.creator_id:
        await callback.answer("⚠️ فقط منشئ اللعبة يمكنه البدء", show_alert=True)
        return
    if not game.can_start():
        need = MIN_PLAYERS - len(game.players)
        await callback.answer(f"⚠️ تحتاج {need} لاعبين إضافيين على الأقل!", show_alert=True)
        return

    async with _get_game_lock(game):
        if game.phase != HideSeekPhase.WAITING:
            await callback.answer("⚠️ اللعبة بدأت بالفعل", show_alert=True)
            return
        if not game.can_start():
            await callback.answer("⚠️ لا يمكن بدء اللعبة قبل اكتمال الحد الأدنى", show_alert=True)
            return
        game.start_hiding()
    save_games()
    await _update_game_msg(game, _hiding_caption(game), None)
    await callback.answer("🎮 بدأت اللعبة! تحقق من رسائلك الخاصة 📱")

    bot = get_bot()
    bot_username = await get_bot_username()
    no_pm_players: list = []

    for uid, player in game.players.items():
        if uid in game.seeker_ids:
            continue
        try:
            hide_kb = _hiding_keyboard(game)
            msg = await bot.send_message(
                chat_id=uid,
                text=(
                    f"🫣 <b>اختبئ الآن!</b>\n\n"
                    f"⏰ <b>لديك {HIDE_TIME} ثانية فقط!</b>\n"
                    f"اختر مكان اختبائك 👇\n\n"
                    f"<i>💡 يمكن لشخص واحد فقط الاختباء في نفس المكان</i>"
                ),
                reply_markup=hide_kb,
                parse_mode="HTML",
            )
            player.pm_msg_id = msg.message_id
        except Exception as e:
            logger.warning(f"Cannot notify hider {uid}: {e}")
            no_pm_players.append(player)
            _assign_missing_hiders(game, uid)

    if not game.inline_msg_id:
        try:
            await bot.send_message(
                chat_id=game.chat_id,
                text="📩 <b>أُرسلت تعليمات الأدوار في الخاص!</b>\n\n"
                     "<i>افتح محادثتك مع البوت واتبع التعليمات قبل انتهاء الوقت 👆</i>",
                parse_mode="HTML",
            )
        except Exception as e:
            logger.warning(f"Cannot send group notification: {e}")

    if no_pm_players:
        blocked_mentions = " ".join(
            create_user_mention(p.first_name, p.user_id)
            for p in no_pm_players
        )
        deeplink_url = f"https://t.me/{bot_username}?start=play"
        no_pm_kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(
                text="📱 افتح خاص البوت وشارك في اللعبة",
                url=deeplink_url,
            )
        ]])
        if not game.inline_msg_id:
            try:
                await bot.send_message(
                    chat_id=game.chat_id,
                    text=(
                        f"⚠️ <b>تنبيه!</b>\n\n"
                        f"هؤلاء اللاعبين لم يفعّلوا البوت بعد:\n"
                        f"{blocked_mentions}\n\n"
                        f"يجب فتح خاص البوت أولاً لإكمال اللعبة واختيار دورك 👇"
                    ),
                    reply_markup=no_pm_kb,
                    parse_mode="HTML",
                )
            except Exception as e:
                logger.warning(f"Cannot send no-pm warning: {e}")

    async def _hide_timer():
        await asyncio.sleep(HIDE_TIME)
        if game.phase != HideSeekPhase.HIDING:
            return
        _assign_missing_hiders(game)
        await _start_seeking(game)

    game.hide_task = asyncio.create_task(_hide_timer())


async def _start_seeking(game: HideSeekGame):
    if game.phase != HideSeekPhase.HIDING:
        return
    game.phase = HideSeekPhase.SEEKING
    game.seek_started_at = time.time()
    game.current_seeker_index = 0
    bot = get_bot()

    seek_kb = _seeking_keyboard_inline(game) if game.inline_msg_id else _seeking_keyboard(game)
    seek_text = _seeking_caption(game)

    try:
        await _update_game_msg(game, seek_text, seek_kb)
    except Exception as e:
        logger.warning(f"Cannot update seeking board: {e}")

    # Role notifications are private.  The shared board does not list role
    # identities, so unsearched locations cannot be inferred from it.
    for uid, player in game.players.items():
        if uid in game.seeker_ids:
            try:
                await bot.send_message(
                    chat_id=uid,
                    text=(
                        "🕵️ <b>أنت الباحث في هذه الجولة!</b>\n\n"
                        "انتظر انتهاء وقت الاختباء، ثم استخدم لوحة اللعبة "
                        f"لفحص الأماكن. لديك {game.search_attempts.get(uid, 0)} محاولات."
                    ),
                    parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"Cannot notify seeker {uid}: {e}")
            continue
        try:
            hider_text = (
                f"🫣 <b>اختبأت!</b>\n\n"
                f"🕵️ الباحث بدأ البحث عنك...\n"
                f"<i>تنفس بهدوء وانتظر النتيجة 🤞</i>"
            )
            if player.pm_msg_id:
                await bot.edit_message_text(
                    chat_id=uid,
                    message_id=player.pm_msg_id,
                    text=hider_text,
                    parse_mode="HTML",
                )
            else:
                await bot.send_message(chat_id=uid, text=hider_text, parse_mode="HTML")
        except Exception as e:
            logger.debug(f"Cannot update hider {uid}: {e}")

    async def _seek_timer():
        await asyncio.sleep(SEEK_TIME)
        if game.phase == HideSeekPhase.SEEKING:
            await _finish_game(game)

    async def _live_timer_update():
        intervals = [30, 60, 90]
        for sec in intervals:
            await asyncio.sleep(30)
            if game.phase != HideSeekPhase.SEEKING:
                return
            try:
                seek_kb = _seeking_keyboard_inline(game) if game.inline_msg_id else _seeking_keyboard(game)
                await _update_game_msg(game, _seeking_caption(game), seek_kb)
            except Exception:
                pass

    game.seek_task = asyncio.create_task(_seek_timer())
    game.update_task = asyncio.create_task(_live_timer_update())
    save_games()


async def _finish_game(game: HideSeekGame):
    if game.phase == HideSeekPhase.FINISHED:
        return
    game.finish()

    bot = get_bot()
    found = game.found_count()
    required = game.required_found()

    results_text = _results_caption(game)
    if game.inline_msg_id:
        inline_end_kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🎮 العب مرة أخرى", switch_inline_query="")
        ]])
        try:
            await bot.edit_message_text(
                inline_message_id=game.inline_msg_id,
                text=results_text,
                reply_markup=inline_end_kb,
                parse_mode="HTML",
            )
        except Exception as e:
            logger.debug(f"inline finish edit error: {e}")
    else:
        try:
            await bot.delete_message(chat_id=game.chat_id, message_id=game.message_id)
        except Exception:
            pass
        try:
            await bot.send_message(
                chat_id=game.chat_id,
                text=results_text,
                reply_markup=_results_keyboard(),
                parse_mode="HTML",
            )
        except Exception as e:
            logger.debug(f"finish game send error: {e}")

    seekers_won = found >= required
    try:
        for sid in game.seeker_ids:
            await update_game_stats(sid, game.chat_id, "hideseek", seekers_won)
    except Exception:
        pass
    for uid, player in game.players.items():
        if uid in game.seeker_ids:
            continue
        try:
            await update_game_stats(uid, game.chat_id, "hideseek", not player.user_id in game.found_hiders)
        except Exception:
            pass

    if game.inline_key:
        hs_manager.delete_inline(game.inline_key)
    else:
        hs_manager.delete(game.chat_id, game.creator_id)
    hs_manager.cleanup_old()
    save_games()


async def hs_hide_handler(callback: CallbackQuery):
    parts = callback.data.split("_")
    if len(parts) < 5:
        await callback.answer("❌ خطأ", show_alert=True)
        return
    try:
        chat_id = _decode_chat_id(parts[2])
        creator_id = int(parts[3])
        spot_idx = int(parts[4])
    except (ValueError, IndexError):
        await callback.answer("❌ خطأ", show_alert=True)
        return

    game = hs_manager.get(chat_id, creator_id)
    if not game or game.phase != HideSeekPhase.HIDING:
        await callback.answer("⏰ انتهى وقت الاختباء!", show_alert=True)
        return

    async with _get_game_lock(game):
        if game.phase != HideSeekPhase.HIDING:
            await callback.answer("⏰ انتهى وقت الاختباء!", show_alert=True)
            return
        player = game.players.get(callback.from_user.id)
        if not player:
            await callback.answer("❌ أنت لست في هذه اللعبة", show_alert=True)
            return
        if callback.from_user.id in game.seeker_ids:
            await callback.answer("🕵️ أنت الباحث — لا يمكنك الاختباء!", show_alert=True)
            return
        if spot_idx < 0 or spot_idx >= TOTAL_SPOTS:
            await callback.answer("❌ مكان غير صالح", show_alert=True)
            return
        if player.spot_index == spot_idx:
            await callback.answer("⚠️ هذا هو مكانك الحالي بالفعل!", show_alert=True)
            return
        occupied_by_other = any(
            uid != callback.from_user.id and spot == spot_idx
            for uid, spot in game.hider_spots.items()
        )
        if occupied_by_other:
            await callback.answer("⚠️ هذا المكان اختاره لاعب آخر!", show_alert=True)
            return

        if player.spot_index >= 0:
            game.hider_spots.pop(callback.from_user.id, None)
        game.hider_spots[callback.from_user.id] = spot_idx
        player.spot_index = spot_idx

        kb = _hiding_keyboard(game)
        spot_label = game.spots[spot_idx]["label"]
        try:
            await callback.message.edit_text(
                f"🫣 <b>اخترت مكانك!</b>\n\n"
                f"مكانك السري: {spot_label}\n\n"
                f"⏰ انتظر انتهاء وقت الاختباء...\n"
                f"<i>يمكنك تغيير مكانك قبل انتهاء الوقت 👇</i>",
                reply_markup=kb,
                parse_mode="HTML",
            )
        except TelegramBadRequest:
            pass

    await callback.answer(f"✅ اختبأت في: {spot_label}!")
    await _update_game_msg(game, _hiding_caption(game), None)
    save_games()

    if game.all_hiders_chosen():
        if game.hide_task and not game.hide_task.done():
            game.hide_task.cancel()
        await _start_seeking(game)


async def hs_seek_handler(callback: CallbackQuery):
    parts = callback.data.split("_")
    if len(parts) < 5:
        await callback.answer("❌ خطأ", show_alert=True)
        return
    try:
        chat_id = _decode_chat_id(parts[2])
        creator_id = int(parts[3])
        spot_idx = int(parts[4])
    except (ValueError, IndexError):
        await callback.answer("❌ خطأ", show_alert=True)
        return

    game = hs_manager.get(chat_id, creator_id)
    if not game or game.phase != HideSeekPhase.SEEKING:
        await callback.answer("⚠️ اللعبة انتهت أو لم تبدأ بعد", show_alert=True)
        return

    async with _get_game_lock(game):
        if game.phase != HideSeekPhase.SEEKING:
            await callback.answer("⚠️ اللعبة انتهت أو لم تبدأ بعد", show_alert=True)
            return

        if not game.seeker_ids:
            await callback.answer("❌ لا يوجد باحث!", show_alert=True)
            return

        seeker_id = callback.from_user.id

        if seeker_id not in game.seeker_ids:
            await callback.answer("🕵️ أنت لست الباحث في هذه الجولة!", show_alert=True)
            return

        remaining = game.search_attempts.get(seeker_id, 0)
        if remaining <= 0:
            if game.seekers_finished():
                await _finish_game(game)
            await callback.answer("⏳ انتهت محاولات بحثك!", show_alert=True)
            return

        if spot_idx in game.searched_spots:
            await callback.answer("⚠️ بحثت في هذا المكان بالفعل!", show_alert=True)
            return
        if spot_idx < 0 or spot_idx >= TOTAL_SPOTS:
            await callback.answer("❌ مكان غير صالح", show_alert=True)
            return

        game.searched_spots.add(spot_idx)
        found_here = game.get_hider_by_spot(spot_idx)
        bot = get_bot()

        if found_here:
            game.found_hiders.add(found_here.user_id)
            found_here.is_found = True
            game.search_attempts[seeker_id] = min(
                game.search_attempts.get(seeker_id, 0) + SEARCH_REWARD,
                MAX_SEARCH_ATTEMPTS,
            )
            names = create_user_mention(found_here.first_name, found_here.user_id)
            await callback.answer(f"🎯 وجدت {found_here.first_name} هنا!", show_alert=True)
            if not game.inline_msg_id:
                try:
                    await bot.send_message(
                        chat_id=game.chat_id,
                        text=f"🎯 <b>وجد الباحث!</b> {names} 🎯",
                        parse_mode="HTML",
                    )
                except Exception:
                    pass
            try:
                await bot.send_message(
                    chat_id=found_here.user_id,
                    text=f"😱 <b>تم اكتشافك!</b>\n\n"
                         f"وجدك الباحث في المربع {spot_idx + 1:02d}!\n\n"
                         f"<i>حظ أوفر في الجولة القادمة 😅</i>",
                    parse_mode="HTML",
                )
            except Exception:
                pass
        else:
            game.search_attempts[seeker_id] = max(
                game.search_attempts.get(seeker_id, 0) - 1,
                0,
            )
            await callback.answer(f"🔍 لا أحد في المربع {spot_idx + 1:02d}!", show_alert=False)
            if not game.inline_msg_id:
                try:
                    await bot.send_message(
                        chat_id=game.chat_id,
                        text=f"🔍 <b>الباحث فحص:</b> المربع {spot_idx + 1:02d}\n😮‍💨 لا أحد هنا...",
                        parse_mode="HTML",
                    )
                except Exception:
                    pass

    seek_kb = _seeking_keyboard_inline(game) if game.inline_msg_id else _seeking_keyboard(game)
    await _update_game_msg(game, _seeking_caption(game), seek_kb)

    if game.found_count() >= game.required_found():
        await _finish_game(game)
        return

    if game.seekers_finished():
        try:
            await _update_game_msg(
                game,
                f"🔒 <b>انتهت محاولات الجميع!</b>\n\n"
                f"✅ وجدت: <b>{game.found_count()}/{game.required_found()}</b>\n"
                f"🫣 نجا: <b>{game.total_hiders() - game.found_count()}</b> مختبئ\n\n"
                f"<i>اللعبة انتهت...</i>",
                None,
            )
        except TelegramBadRequest:
            pass
        await _finish_game(game)
        return

    save_games()


async def hs_cancel_handler(callback: CallbackQuery):
    parts = callback.data.split("_")
    if len(parts) < 4:
        await callback.answer("❌ خطأ", show_alert=True)
        return
    try:
        chat_id = _decode_chat_id(parts[2])
        creator_id = int(parts[3])
    except (ValueError, IndexError):
        await callback.answer("❌ خطأ", show_alert=True)
        return

    game = hs_manager.get(chat_id, creator_id)
    if not game:
        await callback.answer("❌ اللعبة غير موجودة", show_alert=True)
        return
    if callback.from_user.id != game.creator_id:
        await callback.answer("⚠️ فقط منشئ اللعبة يمكنه الإلغاء", show_alert=True)
        return
    if game.phase != HideSeekPhase.WAITING:
        await callback.answer("⚠️ لا يمكن إلغاء اللعبة بعد أن تبدأ!", show_alert=True)
        return

    game.finish()
    hs_manager.delete(chat_id, creator_id)

    cancel_text = "❌ <b>تم إلغاء لعبة الغميضة</b>"
    try:
        await callback.message.delete()
    except Exception:
        pass
    try:
        await callback.bot.send_message(
            chat_id=chat_id,
            text=cancel_text,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_hideseek")],
                [InlineKeyboardButton(text="🏠 القائمة", callback_data="main_menu")]
            ]),
            parse_mode="HTML"
        )
    except Exception:
        pass

    await callback.answer("✅ تم إلغاء اللعبة")


async def hsi_init_handler(callback: CallbackQuery):
    try:
        creator_id = int(callback.data[len("hsi_init_"):])
    except (ValueError, IndexError):
        await callback.answer("❌ خطأ", show_alert=True)
        return

    if callback.from_user.id != creator_id:
        await callback.answer("⚠️ فقط من أرسل اللعبة يمكنه إنشاؤها", show_alert=True)
        return

    if not await check_subscription(callback.from_user.id):
        await callback.answer("🔒 يجب الاشتراك في القناة الإجبارية أولاً", show_alert=True)
        return

    if not await check_private_chat_access(callback.from_user.id):
        bot_username = await get_bot_username()
        await callback.answer(
            f"📱 افتح محادثة خاصة مع @{bot_username} أولاً ثم أعد إنشاء اللعبة.",
            show_alert=True,
        )
        return

    inline_msg_id = callback.inline_message_id
    if not inline_msg_id:
        await callback.answer("❌ خطأ: لا يمكن تحديد الرسالة", show_alert=True)
        return

    existing = next(
        (g for g in hs_manager.inline_games.values() if g.inline_msg_id == inline_msg_id),
        None,
    )
    if existing:
        await callback.answer("✅ اللعبة موجودة بالفعل — انضم عبر الأزرار!")
        return

    key = ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(8))
    game = hs_manager.create_inline(inline_msg_id, key, creator_id, callback.from_user.first_name)
    bot = get_bot()
    bot_username = await get_bot_username()
    try:
        await bot.edit_message_text(
            inline_message_id=inline_msg_id,
            text=_waiting_caption_inline(game, bot_username),
            reply_markup=_waiting_keyboard_inline(game),
            parse_mode="HTML",
        )
    except Exception as e:
        logger.warning(f"hsi_init edit failed: {e}")
        hs_manager.delete_inline(key)
        await callback.answer("❌ فشل إنشاء اللعبة. تأكد من تفعيل البوت في خاصك أولاً.", show_alert=True)
        return

    await callback.answer("✅ تم إنشاء اللعبة! اضغط انضم للمشاركة 🙈")


async def hsi_join_handler(callback: CallbackQuery):
    key = callback.data[len("hsi_join_"):]
    game = hs_manager.get_inline(key)
    if game:
        bind_inline_message(game, callback.inline_message_id)
    if not game or game.phase != HideSeekPhase.WAITING:
        await callback.answer("❌ اللعبة غير متاحة أو بدأت بالفعل", show_alert=True)
        return
    if not await check_subscription(callback.from_user.id):
        await send_subscription_required(callback)
        return

    bot_username = await get_bot_username()
    if not await check_private_chat_access(callback.from_user.id):
        bot_url = f"https://t.me/{bot_username}?start=hs_pm"
        await callback.answer(
            f"📱 يجب فتح محادثة خاصة مع @{bot_username} أولاً حتى يرسل لك موقع اختبائك!\n"
            f"اضغط هنا: {bot_url}",
            show_alert=True,
        )
        return

    async with _get_hsi_lock(key):
        game = hs_manager.get_inline(key)
        if not game or game.phase != HideSeekPhase.WAITING:
            await callback.answer("❌ اللعبة غير متاحة أو بدأت بالفعل", show_alert=True)
            return
        success = game.add_player(
            callback.from_user.id,
            callback.from_user.first_name,
            callback.from_user.username or "",
        )
        if not success:
            if callback.from_user.id in game.players:
                await callback.answer("⚠️ أنت منضم بالفعل!", show_alert=True)
            else:
                await callback.answer("⚠️ اللعبة مكتملة العدد!", show_alert=True)
            return
        await _update_game_msg(game, _waiting_caption_inline(game, bot_username), _waiting_keyboard_inline(game))
    await callback.answer(f"✅ انضممت للعبة! ({len(game.players)}/{MAX_PLAYERS})")
    save_games()


async def hsi_start_handler(callback: CallbackQuery):
    key = callback.data[len("hsi_start_"):]
    game = hs_manager.get_inline(key)
    if game:
        bind_inline_message(game, callback.inline_message_id)
    if not game:
        await callback.answer("❌ اللعبة غير موجودة", show_alert=True)
        return
    if game.phase != HideSeekPhase.WAITING:
        await callback.answer("⚠️ اللعبة بدأت بالفعل", show_alert=True)
        return
    if callback.from_user.id != game.creator_id:
        await callback.answer("⚠️ فقط منشئ اللعبة يمكنه البدء", show_alert=True)
        return
    if not await check_subscription(callback.from_user.id):
        await callback.answer("🔒 يجب الاشتراك في القناة الإجبارية أولاً", show_alert=True)
        return
    if not await check_private_chat_access(callback.from_user.id):
        bot_username = await get_bot_username()
        await callback.answer(
            f"📱 افتح محادثة خاصة مع @{bot_username} أولاً ثم حاول مجدداً.",
            show_alert=True,
        )
        return
    if not game.can_start():
        need = MIN_PLAYERS - len(game.players)
        await callback.answer(f"⚠️ تحتاج {need} لاعبين إضافيين على الأقل!", show_alert=True)
        return

    async with _get_hsi_lock(key):
        game = hs_manager.get_inline(key)
        if not game or game.phase != HideSeekPhase.WAITING:
            await callback.answer("⚠️ اللعبة بدأت بالفعل", show_alert=True)
            return
        if not game.can_start():
            await callback.answer("⚠️ لا يمكن بدء اللعبة قبل اكتمال الحد الأدنى", show_alert=True)
            return
        game.start_hiding()
    save_games()
    bot_username = await get_bot_username()
    # The inline message is shared with every participant.  Only the private
    # hider messages may contain the location-selection keyboard.
    await _update_game_msg(game, _hiding_caption_inline(game, bot_username), None)
    await callback.answer("🎮 بدأت اللعبة! تحقق من رسائلك الخاصة 📱")
    bot = get_bot()
    no_pm_players: list = []

    for uid, player in game.players.items():
        if uid in game.seeker_ids:
            continue
        try:
            hide_kb = _hiding_keyboard_inline(game)
            msg = await bot.send_message(
                chat_id=uid,
                text=(
                    f"🫣 <b>اختبئ الآن!</b>\n\n"
                    f"⏰ <b>لديك {HIDE_TIME} ثانية فقط!</b>\n"
                    f"اختر مكان اختبائك 👇\n\n"
                    f"<i>💡 يمكن لشخص واحد فقط الاختباء في نفس المكان</i>"
                ),
                reply_markup=hide_kb,
                parse_mode="HTML",
            )
            player.pm_msg_id = msg.message_id
        except Exception as e:
            logger.warning(f"Cannot notify inline hider {uid}: {e}")
            no_pm_players.append(player)
            _assign_missing_hiders(game, uid)

    async def _hide_timer_inline():
        await asyncio.sleep(HIDE_TIME)
        if game.phase != HideSeekPhase.HIDING:
            return
        _assign_missing_hiders(game)
        await _start_seeking(game)

    game.hide_task = asyncio.create_task(_hide_timer_inline())


async def hsi_leave_handler(callback: CallbackQuery):
    key = callback.data[len("hsi_leave_"):]
    game = hs_manager.get_inline(key)
    if game:
        bind_inline_message(game, callback.inline_message_id)
    if not game or game.phase != HideSeekPhase.WAITING:
        await callback.answer("❌ اللعبة غير متاحة أو بدأت بالفعل", show_alert=True)
        return
    if callback.from_user.id == game.creator_id:
        await callback.answer("⚠️ منشئ اللعبة لا يغادر — استخدم «إلغاء»", show_alert=True)
        return

    async with _get_hsi_lock(key):
        game = hs_manager.get_inline(key)
        if not game or game.phase != HideSeekPhase.WAITING:
            await callback.answer("❌ اللعبة غير متاحة أو بدأت بالفعل", show_alert=True)
            return
        if callback.from_user.id not in game.players:
            await callback.answer("⚠️ أنت غير منضم للعبة", show_alert=True)
            return
        del game.players[callback.from_user.id]
        bot_username = await get_bot_username()
        await _update_game_msg(
            game,
            _waiting_caption_inline(game, bot_username),
            _waiting_keyboard_inline(game),
        )
    await callback.answer("✅ غادرت اللعبة")
    save_games()


async def hsi_hide_handler(callback: CallbackQuery):
    parts = callback.data.split("_")
    if len(parts) < 4:
        await callback.answer("❌ خطأ", show_alert=True)
        return
    try:
        key = parts[2]
        spot_idx = int(parts[3])
    except (ValueError, IndexError):
        await callback.answer("❌ خطأ", show_alert=True)
        return

    game = hs_manager.get_inline(key)
    if game:
        bind_inline_message(game, callback.inline_message_id)
    if not game or game.phase != HideSeekPhase.HIDING:
        await callback.answer("⏰ انتهى وقت الاختباء!", show_alert=True)
        return

    async with _get_game_lock(game):
        if game.phase != HideSeekPhase.HIDING:
            await callback.answer("⏰ انتهى وقت الاختباء!", show_alert=True)
            return
        player = game.players.get(callback.from_user.id)
        if not player:
            await callback.answer("❌ أنت لست في هذه اللعبة", show_alert=True)
            return
        if callback.from_user.id in game.seeker_ids:
            await callback.answer("🕵️ أنت الباحث — لا يمكنك الاختباء!", show_alert=True)
            return
        if spot_idx < 0 or spot_idx >= TOTAL_SPOTS:
            await callback.answer("❌ مكان غير صالح", show_alert=True)
            return
        if player.spot_index == spot_idx:
            await callback.answer("⚠️ هذا هو مكانك الحالي بالفعل!", show_alert=True)
            return
        occupied_by_other = any(
            uid != callback.from_user.id and spot == spot_idx
            for uid, spot in game.hider_spots.items()
        )
        if occupied_by_other:
            await callback.answer("⚠️ هذا المكان اختاره لاعب آخر!", show_alert=True)
            return

        if player.spot_index >= 0:
            game.hider_spots.pop(callback.from_user.id, None)
        game.hider_spots[callback.from_user.id] = spot_idx
        player.spot_index = spot_idx

        kb = _hiding_keyboard_inline(game)
        spot_label = game.spots[spot_idx]["label"]
        try:
            await callback.message.edit_text(
                f"🫣 <b>اخترت مكانك!</b>\n\n"
                f"مكانك السري: {spot_label}\n\n"
                f"⏰ انتظر انتهاء وقت الاختباء...\n"
                f"<i>يمكنك تغيير مكانك قبل انتهاء الوقت 👇</i>",
                reply_markup=kb,
                parse_mode="HTML",
            )
        except TelegramBadRequest:
            pass

    await callback.answer(f"✅ اختبأت في: {spot_label}!")
    bot_username = await get_bot_username()
    await _update_game_msg(game, _hiding_caption_inline(game, bot_username), None)
    save_games()

    if game.all_hiders_chosen():
        if game.hide_task and not game.hide_task.done():
            game.hide_task.cancel()
        await _start_seeking(game)


async def hsi_seek_handler(callback: CallbackQuery):
    parts = callback.data.split("_")
    if len(parts) < 4:
        await callback.answer("❌ خطأ", show_alert=True)
        return
    try:
        key = parts[2]
        spot_idx = int(parts[3])
    except (ValueError, IndexError):
        await callback.answer("❌ خطأ", show_alert=True)
        return

    game = hs_manager.get_inline(key)
    if game:
        bind_inline_message(game, callback.inline_message_id)
    if not game or game.phase != HideSeekPhase.SEEKING:
        await callback.answer("⚠️ اللعبة انتهت أو لم تبدأ بعد", show_alert=True)
        return

    async with _get_game_lock(game):
        if game.phase != HideSeekPhase.SEEKING:
            await callback.answer("⚠️ اللعبة انتهت أو لم تبدأ بعد", show_alert=True)
            return

        if not game.seeker_ids:
            await callback.answer("❌ لا يوجد باحث!", show_alert=True)
            return

        seeker_id = callback.from_user.id

        if seeker_id not in game.seeker_ids:
            await callback.answer("🕵️ أنت لست الباحث في هذه الجولة!", show_alert=True)
            return

        remaining = game.search_attempts.get(seeker_id, 0)
        if remaining <= 0:
            if game.seekers_finished():
                await _finish_game(game)
            await callback.answer("⏳ انتهت محاولات بحثك!", show_alert=True)
            return

        if spot_idx in game.searched_spots:
            await callback.answer("⚠️ بحثت في هذا المكان بالفعل!", show_alert=True)
            return
        if spot_idx < 0 or spot_idx >= TOTAL_SPOTS:
            await callback.answer("❌ مكان غير صالح", show_alert=True)
            return

        game.searched_spots.add(spot_idx)
        found_here = game.get_hider_by_spot(spot_idx)
        bot = get_bot()

        if found_here:
            game.found_hiders.add(found_here.user_id)
            found_here.is_found = True
            game.search_attempts[seeker_id] = min(
                game.search_attempts.get(seeker_id, 0) + SEARCH_REWARD,
                MAX_SEARCH_ATTEMPTS,
            )
            await callback.answer(f"🎯 وجدت {found_here.first_name} هنا!", show_alert=True)
            try:
                await bot.send_message(
                    chat_id=found_here.user_id,
                    text=f"😱 <b>تم اكتشافك!</b>\n\n"
                         f"وجدك الباحث في المربع {spot_idx + 1:02d}!\n\n"
                         f"<i>حظ أوفر في الجولة القادمة 😅</i>",
                    parse_mode="HTML",
                )
            except Exception:
                pass
        else:
            game.search_attempts[seeker_id] = max(
                game.search_attempts.get(seeker_id, 0) - 1,
                0,
            )
            await callback.answer(f"🔍 لا أحد في المربع {spot_idx + 1:02d}!", show_alert=False)

    seek_kb = _seeking_keyboard_inline(game) if game.inline_msg_id else _seeking_keyboard(game)
    await _update_game_msg(game, _seeking_caption(game), seek_kb)

    if game.found_count() >= game.required_found():
        await _finish_game(game)
        return

    if game.seekers_finished():
        await _finish_game(game)
        return

    save_games()


async def hsi_cancel_handler(callback: CallbackQuery):
    key = callback.data[len("hsi_cancel_"):]
    game = hs_manager.get_inline(key)
    if game:
        bind_inline_message(game, callback.inline_message_id)
    if not game:
        await callback.answer("❌ اللعبة غير موجودة", show_alert=True)
        return
    if callback.from_user.id != game.creator_id:
        await callback.answer("⚠️ فقط منشئ اللعبة يمكنه الإلغاء", show_alert=True)
        return
    if game.phase != HideSeekPhase.WAITING:
        await callback.answer("⚠️ لا يمكن إلغاء اللعبة بعد أن تبدأ!", show_alert=True)
        return
    game.finish()
    hs_manager.delete_inline(key)
    try:
        bot = get_bot()
        await bot.edit_message_text(
            inline_message_id=game.inline_msg_id,
            text="❌ <b>تم إلغاء لعبة الغميضة</b>",
            parse_mode="HTML",
        )
    except Exception:
        pass
    await callback.answer("✅ تم إلغاء اللعبة")


def register(dp):
    router.callback_query.register(hideseek_command, F.data == "game_hideseek")
    router.callback_query.register(hs_join_handler, F.data.startswith("hs_join_"))
    router.callback_query.register(hs_leave_handler, F.data.startswith("hs_leave_"))
    router.callback_query.register(hs_start_handler, F.data.startswith("hs_start_"))
    router.callback_query.register(hs_cancel_handler, F.data.startswith("hs_cancel_"))
    router.callback_query.register(hs_hide_handler, F.data.startswith("hs_h_"))
    router.callback_query.register(hs_seek_handler, F.data.startswith("hs_s_"))
    router.callback_query.register(lambda cb: cb.answer(), F.data == "hs_noop")
    router.callback_query.register(hsi_init_handler, F.data.startswith("hsi_init_"))
    router.callback_query.register(hsi_join_handler, F.data.startswith("hsi_join_"))
    router.callback_query.register(hsi_leave_handler, F.data.startswith("hsi_leave_"))
    router.callback_query.register(hsi_start_handler, F.data.startswith("hsi_start_"))
    router.callback_query.register(hsi_cancel_handler, F.data.startswith("hsi_cancel_"))
    router.callback_query.register(hsi_hide_handler, F.data.startswith("hsi_h_"))
    router.callback_query.register(hsi_seek_handler, F.data.startswith("hsi_s_"))
    # Inline results are initialized through the public hsi_init button after
    # Telegram has supplied inline_message_id.  Registering a second chosen
    # result handler would create a duplicate game before that button is used.
    dp.include_router(router)


def _game_to_dict(game: HideSeekGame) -> dict:
    return {
        "phase": game.phase.value,
        "chat_id": game.chat_id,
        "message_id": game.message_id,
        "creator_id": game.creator_id,
        "creator_name": game.creator_name,
        "players": {
            str(uid): {
                "user_id": p.user_id,
                "first_name": p.first_name,
                "username": p.username,
                "spot_index": p.spot_index,
                "is_found": p.is_found,
                "pm_msg_id": p.pm_msg_id,
            }
            for uid, p in game.players.items()
        },
        "seeker_ids": game.seeker_ids,
        "hider_ids": game.hider_ids,
        "spots": game.spots,
        "hider_spots": {str(k): v for k, v in game.hider_spots.items()},
        "searched_spots": list(game.searched_spots),
        "found_hiders": list(game.found_hiders),
        "search_attempts": game.search_attempts,
        "current_seeker_index": game.current_seeker_index,
        "created_at": game.created_at,
        "hide_started_at": game.hide_started_at,
        "seek_started_at": game.seek_started_at,
        "is_photo": game.is_photo,
        "inline_msg_id": game.inline_msg_id,
        "inline_key": game.inline_key,
    }


def _game_from_dict(data: dict) -> HideSeekGame:
    game = HideSeekGame(
        chat_id=data["chat_id"],
        message_id=data["message_id"],
        creator_id=data["creator_id"],
        creator_name=data["creator_name"],
    )
    game.phase = HideSeekPhase(data["phase"])
    game.players = {
        int(uid): HSPlayer(
            user_id=p["user_id"],
            first_name=p["first_name"],
            username=p["username"],
            spot_index=p.get("spot_index", -1),
            is_found=p.get("is_found", False),
            pm_msg_id=p.get("pm_msg_id", 0),
        )
        for uid, p in data.get("players", {}).items()
    }
    game.seeker_ids = data.get("seeker_ids", [])
    game.hider_ids = data.get("hider_ids", [])
    game.spots = data.get("spots", [])
    game.hider_spots = {int(k): v for k, v in data.get("hider_spots", {}).items()}
    game.searched_spots = set(data.get("searched_spots", []))
    game.found_hiders = set(data.get("found_hiders", []))
    game.search_attempts = {
        int(uid): int(attempts)
        for uid, attempts in data.get("search_attempts", {}).items()
    }
    game.current_seeker_index = data.get("current_seeker_index", 0)
    game.created_at = data.get("created_at", time.time())
    game.hide_started_at = data.get("hide_started_at", 0.0)
    game.seek_started_at = data.get("seek_started_at", 0.0)
    game.is_photo = data.get("is_photo", False)
    game.inline_msg_id = data.get("inline_msg_id")
    game.inline_key = data.get("inline_key", "")
    for uid, spot in game.hider_spots.items():
        if uid in game.players:
            game.players[uid].spot_index = spot
    for uid in game.found_hiders:
        if uid in game.players:
            game.players[uid].is_found = True
    return game


def save_games():
    try:
        data = {
            "group": {},
            "inline": {},
        }
        for key, game in hs_manager.games.items():
            if game.phase in (HideSeekPhase.HIDING, HideSeekPhase.SEEKING):
                data["group"][key] = _game_to_dict(game)
        for key, game in hs_manager.inline_games.items():
            if game.phase in (HideSeekPhase.HIDING, HideSeekPhase.SEEKING):
                data["inline"][key] = _game_to_dict(game)
        tmp = GAMES_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, GAMES_FILE)
    except Exception as e:
        logger.warning(f"Failed to save games: {e}")


def load_games() -> tuple[list, list]:
    if not os.path.exists(GAMES_FILE):
        return [], []
    try:
        with open(GAMES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        restored_group = []
        restored_inline = []
        for key, gd in data.get("group", {}).items():
            game = _game_from_dict(gd)
            hs_manager.games[key] = game
            restored_group.append(game)
        for key, gd in data.get("inline", {}).items():
            game = _game_from_dict(gd)
            hs_manager.inline_games[key] = game
            restored_inline.append(game)
        return restored_group, restored_inline
    except Exception as e:
        logger.warning(f"Failed to load games: {e}")
        return [], []


async def restore_game_tasks(bot):
    now = time.time()

    def _restored_phase(game):
        """Read phase safely, including snapshots made by the old encoder."""
        phase = getattr(game, "phase", None)
        if isinstance(phase, HideSeekPhase):
            return phase
        # Older snapshots could omit a shared Enum value. Infer the safest
        # active phase from its timestamps and repair the object in memory.
        if getattr(game, "seek_started_at", 0):
            phase = HideSeekPhase.SEEKING
        elif getattr(game, "hide_started_at", 0):
            phase = HideSeekPhase.HIDING
        else:
            phase = HideSeekPhase.WAITING
        game.phase = phase
        logger.warning("تم إصلاح phase مفقودة في لعبة غميضة مستعادة")
        return phase

    async def _restart_hide_timer(game):
        if game.phase != HideSeekPhase.HIDING:
            return
        elapsed = now - game.hide_started_at if game.hide_started_at else 0
        remaining = max(0.0, HIDE_TIME - elapsed)
        if remaining <= 0:
            _assign_missing_hiders(game)
            await _start_seeking(game)
            return
        game.hide_task = asyncio.create_task(_run_hide_timer(game, remaining))

    async def _restart_seek_timer(game):
        if game.phase != HideSeekPhase.SEEKING:
            return
        elapsed = now - game.seek_started_at if game.seek_started_at else 0
        remaining = max(0.0, SEEK_TIME - elapsed)
        if remaining <= 0:
            await _finish_game(game)
            return
        game.seek_task = asyncio.create_task(_run_seek_timer(game, remaining))
        game.update_task = asyncio.create_task(_run_live_updates(game, remaining))

    for game in hs_manager.games.values():
        phase = _restored_phase(game)
        if phase == HideSeekPhase.HIDING:
            await _restart_hide_timer(game)
        elif phase == HideSeekPhase.SEEKING:
            await _restart_seek_timer(game)

    for game in hs_manager.inline_games.values():
        phase = _restored_phase(game)
        if phase == HideSeekPhase.HIDING:
            await _restart_hide_timer(game)
        elif phase == HideSeekPhase.SEEKING:
            await _restart_seek_timer(game)


async def _run_hide_timer(game: HideSeekGame, timeout: float):
    await asyncio.sleep(timeout)
    if game.phase != HideSeekPhase.HIDING:
        return
    _assign_missing_hiders(game)
    await _start_seeking(game)


async def _run_seek_timer(game: HideSeekGame, timeout: float):
    await asyncio.sleep(timeout)
    if game.phase == HideSeekPhase.SEEKING:
        await _finish_game(game)


async def _run_live_updates(game: HideSeekGame, timeout: float):
    start = time.time()
    while True:
        await asyncio.sleep(30)
        if game.phase != HideSeekPhase.SEEKING:
            return
        if time.time() - start >= timeout:
            return
        try:
            seek_kb = _seeking_keyboard_inline(game) if game.inline_msg_id else _seeking_keyboard(game)
            await _update_game_msg(game, _seeking_caption(game), seek_kb)
        except Exception:
            pass
