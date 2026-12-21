"""
لعبة برا السالفة (Spy Game)
لعبة جماعية حيث يحاول اللاعبون اكتشاف اللي برا السالفة
"""

import asyncio
import random
import logging
import time
import html
from typing import Dict, Optional, Set
from enum import Enum
from dataclasses import dataclass

from aiogram import Router, types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext
from SCR.games.common import (
    check_subscription, check_bot_admin,
    is_group_chat, create_user_mention, create_subscription_keyboard,
    get_bot, get_bot_username, update_game_stats,
    check_private_chat_access, cleanup_user_sessions,
    send_subscription_required
)
from SCR.config import FORCE_CHANNEL
from SCR.games.spy.data import spy_word_pairs
from SCR.utils.emojis import E
from typing import Union

logger = logging.getLogger(__name__)

router = Router()


class SpyPhase(Enum):
    WAITING = "waiting"
    DISCUSSION = "discussion"
    VOTING = "voting"
    FINISHED = "finished"


@dataclass
class SpyPlayer:
    user_id: int
    username: str
    first_name: str
    word: str
    is_spy: bool
    votes: int = 0


LOBBY_TIMEOUT = 60  # ثانية لانتظار اللاعبين قبل إغلاق اللعبة تلقائياً


class SpyGame:
    def __init__(self, chat_id: int, message_id: int, creator_id: int, creator_name: str):
        self.chat_id = chat_id
        self.message_id = message_id
        self.creator_id = creator_id
        self.creator_name = creator_name
        self.players: Dict[int, SpyPlayer] = {}
        self.phase = SpyPhase.WAITING
        self.normal_word = ""
        self.spy_word = ""
        self.spy_user_id = 0
        self.created_at = time.time()
        self.min_players = 3
        self.max_players = 8
        self.discussion_time = 90
        self.voting_time = 45
        self.voting_timer: Optional[asyncio.Task] = None
        self.lobby_timer: Optional[asyncio.Task] = None
        self.voted_users: Set[int] = set()

    def add_player(self, user_id: int, username: str, first_name: str) -> bool:
        if user_id in self.players:
            return False
        if len(self.players) >= self.max_players:
            return False
        self.players[user_id] = SpyPlayer(
            user_id=user_id,
            username=username,
            first_name=first_name,
            word="",
            is_spy=False
        )
        return True

    def remove_player(self, user_id: int) -> bool:
        if user_id in self.players:
            del self.players[user_id]
            return True
        return False

    def can_start(self) -> bool:
        return len(self.players) >= self.min_players

    def start_game(self, normal_word: str, spy_word: str):
        if len(self.players) < self.min_players:
            return False
        self.normal_word = normal_word
        self.spy_word = spy_word
        player_ids = list(self.players.keys())
        self.spy_user_id = random.choice(player_ids)
        for user_id, player in self.players.items():
            if user_id == self.spy_user_id:
                player.word = spy_word
                player.is_spy = True
            else:
                player.word = normal_word
                player.is_spy = False
        self.phase = SpyPhase.DISCUSSION
        return True

    def start_voting(self):
        self.phase = SpyPhase.VOTING
        self.voted_users = set()
        for player in self.players.values():
            player.votes = 0

    def vote(self, voter_id: int, voted_id: int) -> bool:
        if voter_id not in self.players or voted_id not in self.players:
            return False
        if self.phase != SpyPhase.VOTING:
            return False
        if voter_id in self.voted_users:
            return False
        self.voted_users.add(voter_id)
        self.players[voted_id].votes += 1
        return True

    def get_voted_player(self) -> Optional[int]:
        if not self.players:
            return None
        max_votes = max(player.votes for player in self.players.values())
        players_with_max = [uid for uid, p in self.players.items() if p.votes == max_votes]
        if len(players_with_max) > 1:
            return None
        return players_with_max[0]

    def is_spy_caught(self, accused_id: int) -> bool:
        return accused_id == self.spy_user_id

    def finish_game(self):
        self.phase = SpyPhase.FINISHED
        if self.voting_timer and not self.voting_timer.done():
            self.voting_timer.cancel()


class SpyGameManager:
    def __init__(self):
        self.games: Dict[str, SpyGame] = {}

    def _key(self, chat_id: int, creator_id: int) -> str:
        return f"spy_{chat_id}_{creator_id}"

    def create_game(self, chat_id: int, message_id: int, creator_id: int, creator_name: str) -> SpyGame:
        key = self._key(chat_id, creator_id)
        if key in self.games:
            old = self.games[key]
            if old.voting_timer and not old.voting_timer.done():
                old.voting_timer.cancel()
            if old.lobby_timer and not old.lobby_timer.done():
                old.lobby_timer.cancel()
            del self.games[key]
        game = SpyGame(chat_id, message_id, creator_id, creator_name)
        game.add_player(creator_id, "", creator_name)
        self.games[key] = game
        logger.info(f"تم إنشاء لعبة برا السالفة: {key}")
        return game

    def get_game_by_creator(self, chat_id: int, creator_id: int) -> Optional[SpyGame]:
        return self.games.get(self._key(chat_id, creator_id))

    def delete_game_by_creator(self, chat_id: int, creator_id: int):
        key = self._key(chat_id, creator_id)
        if key in self.games:
            del self.games[key]
            logger.info(f"تم حذف اللعبة: {key}")

    def cleanup_old_games(self):
        current_time = time.time()
        to_remove = [k for k, g in self.games.items() if current_time - g.created_at > 1800]
        for k in to_remove:
            del self.games[k]
            logger.info(f"تم حذف لعبة قديمة: {k}")

    def get_active_games_count(self) -> int:
        return len(self.games)


spy_manager = SpyGameManager()


def create_spy_waiting_keyboard(game: SpyGame) -> InlineKeyboardMarkup:
    buttons = []
    buttons.append([InlineKeyboardButton(
        text=f"➕ انضم للعبة ({len(game.players)}/{game.max_players})",
        callback_data=f"spy_join_{game.chat_id}_{game.creator_id}"
    )])
    buttons.append([InlineKeyboardButton(
        text=f"✅ ابدأ اللعبة ({len(game.players)}/{game.max_players})",
        callback_data=f"spy_start_{game.chat_id}_{game.creator_id}"
    )])
    buttons.append([InlineKeyboardButton(
        text="❌ إلغاء",
        callback_data=f"spy_cancel_{game.chat_id}_{game.creator_id}", style="danger")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def create_spy_voting_keyboard(game: SpyGame) -> InlineKeyboardMarkup:
    buttons = []
    for user_id, player in game.players.items():
        safe_name = html.escape(player.first_name)
        buttons.append([InlineKeyboardButton(
            text=f"👤 {safe_name}",
            callback_data=f"spy_vote_{game.chat_id}_{game.creator_id}_{user_id}", style="primary")])
    buttons.append([InlineKeyboardButton(
        text="القائمة",
        callback_data="main_menu", style="danger")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_spy_waiting_text(game: SpyGame) -> str:
    player_list = "\n".join([
        f"{E.PERSON} {create_user_mention(p.first_name, p.user_id)}"
        for p in game.players.values()
    ])
    return (
        f"{E.SPY} <b>برا السالفة</b>\n\n"
        f"{E.PEOPLE} اللاعبون ({len(game.players)}/{game.max_players}):\n"
        f"{player_list}\n\n"
        f"{E.CLOCK} بانتظار المزيد من اللاعبين...\n"
        f"الحد الأدنى: {game.min_players} لاعبين"
    )


def get_spy_discussion_text() -> str:
    return (
        f"{E.SPY} <b>برا السالفة؟</b>\n\n"
        f"{E.CHAT} <b>مرحلة النقاش</b>\n\n"
        f"{E.SEARCH} تم إرسال الكلمات لجميع اللاعبين في رسائل خاصة.\n\n"
        f"{E.NOTE} الآن:\n"
        "• كل لاعب يشرح كلمته بشكل غامض\n"
        "• حاولوا اكتشاف من هو اللي برا السالفة\n"
        "• اللي برا السالفة يجب أن يتظاهر أنه يعرف الكلمة\n\n"
        f"{E.TIMER} لديكم 90 ثانية للنقاش...\n\n"
        f"{E.WARNING} لا تقل الكلمة كاملة وإلا ستكشف نفسك"
    )


def get_spy_voting_text(game: SpyGame) -> str:
    return (
        f"{E.SPY} <b>برا السالفة؟</b>\n\n"
        f"{E.VOTE} <b>مرحلة التصويت</b>\n\n"
        f"{E.POINT_DOWN} صوّت على اللاعب الذي تعتقد أنه اللي برا السالفة:\n"
        f"{E.TIMER} لديك 45 ثانية"
    )


def get_spy_result_text(game: SpyGame, voted_player_id: int, is_spy_caught: bool) -> str:
    voted_player = game.players.get(voted_player_id)
    if not voted_player:
        return f"{E.CROSS} حدث خطأ في التصويت"
    spy = game.players.get(game.spy_user_id)
    if not spy:
        return f"{E.CROSS} حدث خطأ في اللعبة"
    voted_mention = create_user_mention(voted_player.first_name, voted_player.user_id)
    spy_mention = create_user_mention(spy.first_name, spy.user_id)
    votes_text = "\n".join([
        f"{create_user_mention(p.first_name, p.user_id)}: {p.votes} {'صوت' if p.votes == 1 else 'أصوات'}"
        for p in sorted(game.players.values(), key=lambda x: x.votes, reverse=True)
    ])
    if is_spy_caught:
        return (
            f"{E.PARTY} <b>فاز اللاعبون</b>\n"
            f"{E.SPY} اللي برا السالفة المكشوف: {voted_mention}\n"
            f"{E.CHECK} أحسنتم لقد اكتشفتم اللي برا السالفة\n\n"
            f"{E.CHART} الأصوات:\n{votes_text}\n\n"
            f"{E.CHAT} الكلمات:\n"
            f"• اللاعبون: {html.escape(game.normal_word)}\n"
            f"• اللي برا السالفة: {html.escape(game.spy_word)}"
        )
    else:
        return (
            f"{E.FUNNY} <b>فاز اللي برا السالفة</b>\n\n"
            f"{E.CROSS} اللاعب المتهم: {voted_mention}\n"
            f"{E.SPY} اللي برا السالفة الحقيقي: {spy_mention}\n"
            f"{E.BULB} لقد خدعكم اللي برا السالفة\n\n"
            f"{E.CHART} الأصوات:\n{votes_text}\n\n"
            f"{E.CHAT} الكلمات:\n"
            f"• اللاعبون: {html.escape(game.normal_word)}\n"
            f"• اللي برا السالفة: {html.escape(game.spy_word)}"
        )


def create_finished_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="جولة جديدة", callback_data="game_spy", style="primary")],
        [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
    ])


async def _spy_lobby_timeout(chat_id: int, creator_id: int):
    await asyncio.sleep(LOBBY_TIMEOUT)

    game = spy_manager.get_game_by_creator(chat_id, creator_id)
    if not game or game.phase != SpyPhase.WAITING:
        return

    bot = get_bot()
    spy_manager.delete_game_by_creator(chat_id, creator_id)

    try:
        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=game.message_id,
            text=f"{E.CLOCK} انتهى وقت الانتظار ولم ينضم عدد كافٍ من اللاعبين، تم إغلاق اللعبة تلقائياً.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🎮 لعبة جديدة", callback_data="game_spy", style="primary")],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
            ])
        )
    except Exception as e:
        logger.debug(f"خطأ في إغلاق لعبة برا السالفة تلقائياً: {e}")


def _start_spy_lobby_timer(game: "SpyGame"):
    from SCR.core.bg_tasks import bg_task
    if game.lobby_timer and not game.lobby_timer.done():
        game.lobby_timer.cancel()
    game.lobby_timer = bg_task(
        _spy_lobby_timeout(game.chat_id, game.creator_id),
        name=f"spy_lobby_{game.chat_id}_{game.creator_id}"
    )


async def create_add_to_group_keyboard():
    bot_username = await get_bot_username()
    add_url = f"https://t.me/{bot_username}?startgroup=true"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ أضف البوت لمجموعة", url=add_url, style="primary")],
        [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
    ])


def create_multiplayer_game_message(game_name: str) -> str:
    return (
        f"{E.SPY} <b>{game_name}</b>\n\n"
        f"{E.N1} أضف البوت إلى مجموعة\n"
        f"{E.N2} اجعله مشرفاً في المجموعة\n"
        f"{E.N3} ابدأ البحث عن اللي برا السالفة\n\n"
        f"<blockquote>'الشك هو أول طريق اليقين، فمن هو اللي برا السالفة بينكم؟'</blockquote>"
    )


async def spy_command(event: Union[types.Message, types.CallbackQuery], user_id: int = None):
    is_callback = isinstance(event, types.CallbackQuery)
    message = event.message if is_callback else event
    user = event.from_user
    actual_user_id = user_id or user.id

    await cleanup_user_sessions(actual_user_id, message.chat.id)

    if is_group_chat(message.chat.id, actual_user_id):
        if not await check_private_chat_access(actual_user_id, message.chat.id):
            user_mention = create_user_mention(user.first_name, actual_user_id)
            from SCR.games.common import send_private_block_required
            await send_private_block_required(message, user_mention)
            return

    if not is_group_chat(message.chat.id, user.id):
        text = (
            f"{E.SPY} <b>لعبة برا السالفة</b>\n\n"
            "لعبة جماعية مثيرة تعتمد على الذكاء والتمثيل والملاحظة، "
            "تُلعب بين 3 لاعبين أو أكثر.\n\n"
            f"<b>{E.PIN} طريقة اللعب في المجموعات:</b>\n"
            "أضف البوت لمجموعتك واكتب: <code>برا السالفة</code>\n"
            "البوت يختار كلمة سرية ويرسلها لجميع اللاعبين في الخاص، "
            "ما عدا اللي برا السالفة الذي يحصل على كلمة مختلفة.\n"
            "يبدأ اللاعبون بطرح أسئلة على بعضهم لمحاولة كشف اللي برا السالفة.\n\n"
            f"<b>{E.TROPHY} شروط الفوز:</b>\n"
            "• إذا كشف اللاعبون اللي برا السالفة → فاز الفريق\n"
            "• إذا لم يُكتشَف → فاز اللي برا السالفة"
        )
        add_to_group_keyboard = await create_add_to_group_keyboard()
        if is_callback:
            try:
                await message.edit_text(text, reply_markup=add_to_group_keyboard, parse_mode="HTML")
            except Exception:
                await message.answer(text, reply_markup=add_to_group_keyboard, parse_mode="HTML")
            await event.answer()
        else:
            await message.answer(text, reply_markup=add_to_group_keyboard, parse_mode="HTML")
        return

    is_admin = await check_bot_admin(message.chat.id)
    if not is_admin:
        if is_callback:
            await event.answer("يجب رفع البوت مشرفاً في المجموعة أولاً", show_alert=True)
        else:
            await message.answer("يجب رفع البوت مشرفاً في المجموعة أولاً")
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
        if is_callback:
            try:
                await message.edit_text(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
            except Exception:
                pass
            await event.answer()
        else:
            await message.answer(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
        return

    if is_callback:
        sent_msg = message
        game = spy_manager.create_game(
            message.chat.id,
            message.message_id,
            user.id,
            user.first_name
        )
        try:
            await message.edit_text(
                get_spy_waiting_text(game),
                reply_markup=create_spy_waiting_keyboard(game),
                parse_mode="HTML"
            )
        except Exception:
            sent = await message.answer(
                get_spy_waiting_text(game),
                reply_markup=create_spy_waiting_keyboard(game),
                parse_mode="HTML"
            )
            game.message_id = sent.message_id
        _start_spy_lobby_timer(game)
        await event.answer()
    else:
        sent_msg = await message.answer(
            "🕵️ جاري إنشاء اللعبة...",
        )
        game = spy_manager.create_game(
            message.chat.id,
            sent_msg.message_id,
            user.id,
            user.first_name
        )
        try:
            await sent_msg.edit_text(
                get_spy_waiting_text(game),
                reply_markup=create_spy_waiting_keyboard(game),
                parse_mode="HTML"
            )
        except Exception:
            pass
        _start_spy_lobby_timer(game)


async def start_spy_game(callback: CallbackQuery):
    if not await check_private_chat_access(callback.from_user.id, callback.message.chat.id):
        await callback.answer()
        return

    if not is_group_chat(callback.message.chat.id, callback.from_user.id):
        add_to_group_keyboard = await create_add_to_group_keyboard()
        try:
            await callback.message.edit_text(
                create_multiplayer_game_message("برا السالفة؟ 🕵️"),
                reply_markup=add_to_group_keyboard,
                parse_mode="HTML"
            )
        except Exception:
            pass
        await callback.answer()
        return

    is_admin = await check_bot_admin(callback.message.chat.id)
    if not is_admin:
        await callback.answer("يجب رفع البوت مشرفاً في المجموعة أولاً", show_alert=True)
        return

    is_subscribed = await check_subscription(callback.from_user.id)
    if not is_subscribed:
        try:
            await callback.message.edit_text(
                f"{E.LOCK} يجب عليك الاشتراك في قناتنا أولاً:\n"
                f"{E.MEGAPHONE} {FORCE_CHANNEL}",
                reply_markup=create_subscription_keyboard()
            )
        except Exception:
            pass
        await callback.answer()
        return

    sent_msg = callback.message
    game = spy_manager.create_game(
        callback.message.chat.id,
        callback.message.message_id,
        callback.from_user.id,
        callback.from_user.first_name
    )
    try:
        await callback.message.edit_text(
            get_spy_waiting_text(game),
            reply_markup=create_spy_waiting_keyboard(game),
            parse_mode="HTML"
        )
    except Exception:
        pass
    _start_spy_lobby_timer(game)
    await callback.answer("🕵️ لعبة برا السالفة بدأت")


async def spy_join_game(callback: CallbackQuery):
    parts = callback.data.split("_")
    if len(parts) < 4:
        await callback.answer("❌ خطأ في البيانات", show_alert=True)
        return

    try:
        chat_id = int(parts[2])
        creator_id = int(parts[3])
    except (ValueError, IndexError):
        await callback.answer("❌ خطأ في البيانات", show_alert=True)
        return

    game = spy_manager.get_game_by_creator(chat_id, creator_id)
    if not game:
        await callback.answer("❌ اللعبة غير موجودة أو انتهت", show_alert=True)
        return

    if game.phase != SpyPhase.WAITING:
        await callback.answer("⚠️ اللعبة بدأت بالفعل", show_alert=True)
        return

    is_subscribed = await check_subscription(callback.from_user.id)
    if not is_subscribed:
        await send_subscription_required(callback)
        return

    success = game.add_player(
        callback.from_user.id,
        callback.from_user.username or "",
        callback.from_user.first_name
    )

    if not success:
        if callback.from_user.id in game.players:
            await callback.answer("⚠️ أنت مشترك بالفعل", show_alert=True)
        else:
            await callback.answer("⚠️ اللعبة ممتلئة", show_alert=True)
        return

    try:
        await callback.message.edit_text(
            get_spy_waiting_text(game),
            reply_markup=create_spy_waiting_keyboard(game),
            parse_mode="HTML"
        )
    except Exception:
        pass

    await callback.answer(f"✅ انضممت للعبة")


async def spy_start_actual_game(callback: CallbackQuery):
    bot = get_bot()

    parts = callback.data.split("_")
    if len(parts) < 4:
        await callback.answer("❌ خطأ في البيانات", show_alert=True)
        return

    try:
        chat_id = int(parts[2])
        creator_id = int(parts[3])
    except (ValueError, IndexError):
        await callback.answer("❌ خطأ في البيانات", show_alert=True)
        return

    game = spy_manager.get_game_by_creator(chat_id, creator_id)
    if not game:
        await callback.answer("❌ اللعبة غير موجودة أو انتهت", show_alert=True)
        return

    if callback.from_user.id != game.creator_id:
        await callback.answer("⚠️ فقط منشئ اللعبة يمكنه البدء", show_alert=True)
        return

    if not game.can_start():
        await callback.answer(
            f"{E.WARNING} يجب أن يكون هناك {game.min_players} لاعبين على الأقل",
            show_alert=True
        )
        return

    if game.lobby_timer and not game.lobby_timer.done():
        game.lobby_timer.cancel()

    word_pair = random.choice(spy_word_pairs)
    success = game.start_game(word_pair["normal"], word_pair["spy"])
    if not success:
        await callback.answer("❌ خطأ في بدء اللعبة", show_alert=True)
        return

    for user_id, player in game.players.items():
        try:
            safe_word = html.escape(player.word)
            if player.is_spy:
                role_line = f"{E.SPY} أنت اللي برا السالفة — حاول الاندماج مع المجموعة"
            else:
                role_line = f"{E.PERSON} أنت لاعب عادي — اكتشف اللي برا السالفة"
            await bot.send_message(
                user_id,
                f"🕵️ <b>برا السالفة</b>\n\n"
                f"{E.CHAT} كلمتك: <b>{safe_word}</b>\n\n"
                f"{role_line}\n\n"
                f"{E.WARNING} لا تكشف الكلمة مباشرة",
                parse_mode="HTML"
            )
        except Exception as e:
            logger.debug(f"خطأ في إرسال الكلمة للاعب {user_id}: {e}")

    try:
        await callback.message.edit_text(
            get_spy_discussion_text(),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
            ]),
            parse_mode="HTML"
        )
    except Exception:
        pass

    await callback.answer("🕵️ تم إرسال الكلمات — ابدأ النقاش")

    async def _voting_phase():
        await asyncio.sleep(game.discussion_time)

        current_game = spy_manager.get_game_by_creator(chat_id, creator_id)
        if not current_game or current_game.phase != SpyPhase.DISCUSSION:
            return

        current_game.start_voting()

        try:
            voting_msg = await bot.send_message(
                chat_id=chat_id,
                text=get_spy_voting_text(current_game),
                reply_markup=create_spy_voting_keyboard(current_game),
                parse_mode="HTML"
            )
            current_game.message_id = voting_msg.message_id
        except Exception as e:
            logger.error(f"خطأ في بدء التصويت: {e}")
            spy_manager.delete_game_by_creator(chat_id, creator_id)
            return

        await asyncio.sleep(current_game.voting_time)

        final_game = spy_manager.get_game_by_creator(chat_id, creator_id)
        if not final_game or final_game.phase != SpyPhase.VOTING:
            return

        voted_player_id = final_game.get_voted_player()

        if voted_player_id is None:
            spy_player = final_game.players.get(final_game.spy_user_id)
            spy_mention_timeout = create_user_mention(spy_player.first_name, spy_player.user_id) if spy_player else "؟"
            try:
                await bot.send_message(
                    chat_id=chat_id,
                    text=f"⏰ انتهى وقت التصويت\n\n🤝 لا يوجد أغلبية واضحة.\n\n😎 <b>فاز اللي برا السالفة: {spy_mention_timeout}</b>",
                    reply_markup=create_finished_keyboard(),
                    parse_mode="HTML"
                )
            except Exception:
                pass
            final_game.finish_game()
            spy_manager.delete_game_by_creator(chat_id, creator_id)
            return

        is_spy_caught = final_game.is_spy_caught(voted_player_id)

        if is_spy_caught:
            for pid in final_game.players:
                if pid != final_game.spy_user_id:
                    await update_game_stats(pid, chat_id, "spy", True)
            await update_game_stats(final_game.spy_user_id, chat_id, "spy", False)
        else:
            await update_game_stats(final_game.spy_user_id, chat_id, "spy", True)
            for pid in final_game.players:
                if pid != final_game.spy_user_id:
                    await update_game_stats(pid, chat_id, "spy", False)

        try:
            await bot.send_message(
                chat_id=chat_id,
                text=f"⏰ انتهى وقت التصويت\n\n{get_spy_result_text(final_game, voted_player_id, is_spy_caught)}",
                reply_markup=create_finished_keyboard(),
                parse_mode="HTML"
            )
        except Exception as e:
            logger.error(f"خطأ في عرض النتيجة: {e}")

        final_game.finish_game()
        spy_manager.delete_game_by_creator(chat_id, creator_id)

    from SCR.core.bg_tasks import bg_task
    game.voting_timer = bg_task(_voting_phase(), name=f"spy_voting_{chat_id}_{creator_id}")


async def spy_vote(callback: CallbackQuery):
    parts = callback.data.split("_")
    if len(parts) < 5:
        await callback.answer("❌ خطأ في البيانات", show_alert=True)
        return

    try:
        chat_id = int(parts[2])
        creator_id = int(parts[3])
        voted_id = int(parts[4])
    except (ValueError, IndexError):
        await callback.answer("❌ خطأ في البيانات", show_alert=True)
        return

    game = spy_manager.get_game_by_creator(chat_id, creator_id)
    if not game:
        await callback.answer("❌ اللعبة غير موجودة أو انتهت", show_alert=True)
        return

    if game.phase != SpyPhase.VOTING:
        await callback.answer("⚠️ مرحلة التصويت انتهت", show_alert=True)
        return

    if callback.from_user.id not in game.players:
        await callback.answer("⚠️ أنت لست في اللعبة", show_alert=True)
        return

    success = game.vote(callback.from_user.id, voted_id)
    if not success:
        if callback.from_user.id in game.voted_users:
            await callback.answer("⚠️ لقد صوّت بالفعل", show_alert=True)
        else:
            await callback.answer("❌ خطأ في التصويت", show_alert=True)
        return

    await callback.answer("✅ تم تسجيل صوتك")

    total_votes = sum(player.votes for player in game.players.values())
    if total_votes >= len(game.players):
        voted_player_id = game.get_voted_player()

        if voted_player_id is None:
            spy_player_tie = game.players.get(game.spy_user_id)
            spy_mention_tie = create_user_mention(spy_player_tie.first_name, spy_player_tie.user_id) if spy_player_tie else "؟"
            try:
                await callback.message.edit_text(
                    f"🤝 تعادل في الأصوات\n\nلم يتم اكتشاف اللي برا السالفة.\n\n😎 <b>فاز اللي برا السالفة: {spy_mention_tie}</b>",
                    reply_markup=create_finished_keyboard(),
                    parse_mode="HTML"
                )
            except Exception:
                pass
            game.finish_game()
            spy_manager.delete_game_by_creator(chat_id, creator_id)
            return

        is_spy_caught = game.is_spy_caught(voted_player_id)

        if is_spy_caught:
            for pid in game.players:
                if pid != game.spy_user_id:
                    await update_game_stats(pid, chat_id, "spy", True)
            await update_game_stats(game.spy_user_id, chat_id, "spy", False)
        else:
            await update_game_stats(game.spy_user_id, chat_id, "spy", True)
            for pid in game.players:
                if pid != game.spy_user_id:
                    await update_game_stats(pid, chat_id, "spy", False)

        try:
            await callback.message.edit_text(
                get_spy_result_text(game, voted_player_id, is_spy_caught),
                reply_markup=create_finished_keyboard(),
                parse_mode="HTML"
            )
        except Exception as e:
            logger.error(f"خطأ في عرض نتيجة اللعبة: {e}")

        game.finish_game()
        spy_manager.delete_game_by_creator(chat_id, creator_id)


async def spy_noop_handler(callback: CallbackQuery):
    await callback.answer()


async def spy_cancel_game(callback: CallbackQuery):
    parts = callback.data.split("_")
    if len(parts) < 4:
        await callback.answer("❌ خطأ في البيانات", show_alert=True)
        return

    try:
        chat_id = int(parts[2])
        creator_id = int(parts[3])
    except (ValueError, IndexError):
        await callback.answer("❌ خطأ في البيانات", show_alert=True)
        return

    if callback.from_user.id != creator_id:
        await callback.answer("⛔ فقط منشئ اللعبة يستطيع الإلغاء", show_alert=True)
        return

    game = spy_manager.get_game_by_creator(chat_id, creator_id)
    if game and game.voting_timer and not game.voting_timer.done():
        game.voting_timer.cancel()
    if game and game.lobby_timer and not game.lobby_timer.done():
        game.lobby_timer.cancel()
    spy_manager.delete_game_by_creator(chat_id, creator_id)

    try:
        await callback.message.edit_text(
            "❌ تم إلغاء لعبة برا السالفة.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🎮 لعبة جديدة", callback_data="game_spy", style="primary")],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
            ])
        )
    except Exception:
        pass
    await callback.answer("تم الإلغاء")


def register(dp):
    router.message.register(spy_command, F.text.in_(["برا السالفة", "برا", "السالفة", "جاسوس"]))
    router.callback_query.register(spy_command, F.data == "game_spy")
    router.callback_query.register(start_spy_game, F.data == "start_spy_game")
    router.callback_query.register(spy_join_game, F.data.startswith("spy_join_"))
    router.callback_query.register(spy_start_actual_game, F.data.startswith("spy_start_"))
    router.callback_query.register(spy_vote, F.data.startswith("spy_vote_"))
    router.callback_query.register(spy_noop_handler, F.data == "spy_noop")
    router.callback_query.register(spy_cancel_game, F.data.startswith("spy_cancel_"))
    dp.include_router(router)
