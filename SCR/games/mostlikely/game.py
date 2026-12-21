"""
لعبة من منا (Most Likely To)
لعبة جماعية — يُطرح سؤال والكل يصوت لمن يناسبه أكثر في المجموعة
"""

import asyncio
import logging
import random
import time
import html
from dataclasses import dataclass, field
from typing import Dict, Optional, Set

from aiogram import Router, types, F
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)

from SCR.games.common import (
    check_bot_admin,
    check_subscription,
    create_subscription_keyboard,
    create_user_mention,
    get_bot,
    is_group_chat,
    update_game_stats,
    send_subscription_required,
)
from SCR.config import FORCE_CHANNEL
from SCR.utils.emojis import E

log = logging.getLogger(__name__)
router = Router()

# ═══════════════════════════════════════════════════════
# قائمة الأسئلة
# ═══════════════════════════════════════════════════════
QUESTIONS = [
    # ── شخصية ──────────────────────────────────────────────
    "من هو الأكثر نسياناً في المجموعة؟ 🤔",
    "من هو الأكثر تأخيراً في المواعيد؟ ⏰",
    "من هو الأكثر ثرثرة وكلاماً؟ 🗣️",
    "من هو الأكثر خجلاً؟ 😳",
    "من هو الأكثر شجاعة؟ 💪",
    "من هو الأكثر نوماً وكسلاً؟ 😴",
    "من هو الأكثر ذكاءً؟ 🧠",
    "من هو الأكثر مرحاً وضحكاً؟ 😂",
    "من هو الأكثر حظاً؟ 🍀",
    "من هو الأكثر كرماً؟ 🎁",
    "من هو الأكثر تفاؤلاً؟ 😊",
    "من هو الأكثر تشاؤماً؟ 😟",
    "من هو الأكثر صبراً؟ 🕊️",
    "من هو الأكثر إبداعاً؟ 🎨",
    "من يغضب بسرعة؟ 😤",
    "من هو الأكثر عاطفية؟ 💖",
    "من هو الأكثر هدوءاً؟ 🧘",
    "من لديه أكثر الأسرار؟ 🤫",
    "من هو الأكثر انتقاداً للآخرين؟ 🤨",
    "من يبكي أكثر في الأفلام؟ 😢",
    "من يغضب إذا خسر في اللعب؟ 🎮",
    "من هو الأكثر غيرة؟ 😒",
    "من هو الأكثر تواضعاً؟ 🙏",
    "من هو الأكثر غروراً؟ 😎",
    "من هو الأكثر حساسية؟ 💧",
    "من هو الأكثر جدية في الحياة؟ 💼",
    "من هو الأكثر عفوية وتلقائية؟ 🌈",
    "من هو الأكثر تنظيماً؟ 📋",
    "من هو الأكثر فوضى في حياته؟ 🌀",
    "من يعترف بأخطائه بسرعة؟ ✅",

    # ── مستقبل ومال ─────────────────────────────────────────
    "من يمكنه أن يصبح مليونيراً؟ 💰",
    "من سيصبح مشهوراً يوماً ما؟ 🌟",
    "من يستطيع أن يكون رئيساً للوزراء؟ 🏛️",
    "من سيكتشف علاجاً لمرض؟ 🔬",
    "من سيكون أب أو أم مثالية؟ 👨‍👩‍👧",
    "من سيكتب كتاباً يوماً ما؟ 📖",
    "من سيفتح مشروعه الخاص؟ 🏢",
    "من سيعيش في الخارج؟ 🌍",
    "من سيتقاعد مبكراً؟ 🏖️",
    "من سيصبح مؤثراً على السوشيال ميديا؟ 📸",
    "من سيتبرع بثروته للفقراء؟ ❤️",
    "من سيكون ثري جداً وبخيل؟ 💸",
    "من يستطيع العيش بـ 100 ريال شهرياً؟ 🪙",
    "من هو الأوفر حظاً في الحياة؟ ⭐",

    # ── عادات يومية ──────────────────────────────────────────
    "من هو الأكثر دراسةً وجداً؟ 📚",
    "من لا ينام على الوقت أبداً؟ 🌙",
    "من يأكل أكثر من الجميع؟ 🍕",
    "من هو الأكثر اعتماداً على الهاتف؟ 📱",
    "من هو الأسرع في الرد على الرسائل؟ ⚡",
    "من هو الأبطأ في الرد على الرسائل؟ 🐢",
    "من يمكنه البقاء بدون إنترنت أسبوعاً؟ 🌐",
    "من هو الأكثر بخلاً بالطعام؟ 🍔",
    "من يشتري أشياء لا يحتاجها؟ 🛍️",
    "من ينسى يشحن هاتفه دائماً؟ 🔋",
    "من لديه أكثر تطبيقات في هاتفه؟ 📲",
    "من ينام بعد الفجر؟ 🌅",
    "من يصحى باكر بدون منبه؟ ⏰",
    "من يأكل وهو نائم تقريباً؟ 😪",
    "من لا يرد على المكالمات؟ 📵",
    "من يحفظ أرقام الهواتف عن ظهر قلب؟ 📞",

    # ── اجتماعي وترفيه ────────────────────────────────────────
    "من هو أكثر شخص يحب السفر؟ ✈️",
    "من هو الأكثر مغامرة؟ 🏄",
    "من هو الأكثر حباً للحيوانات؟ 🐾",
    "من يمكنه الغناء أمام الجمهور؟ 🎤",
    "من يمكنه الفوز في مسابقة طبخ؟ 👨‍🍳",
    "من هو الأكثر رياضة وصحة؟ 🏃",
    "من هو أول من سيتزوج؟ 💍",
    "من يمكنه البقاء صامتاً يوماً كاملاً؟ 🤐",
    "من يمكنه الفوز في برنامج مسابقات؟ 🏆",
    "من سيشارك في ماراثون؟ 🏅",
    "من يعرف كيف يرقص؟ 💃",
    "من يحفظ أكثر الأغاني؟ 🎵",
    "من يمكنه التمثيل في مسلسل؟ 🎬",
    "من هو المصوّر الأفضل بينكم؟ 📷",
    "من يتابع أكثر حسابات على تويتر؟ 🐦",
    "من لديه أكثر أصدقاء في الحياة الواقعية؟ 👫",
    "من يمكنه تعلم لغة جديدة في 3 أشهر؟ 🌐",

    # ── مواقف طريفة ──────────────────────────────────────────
    "من سيضحك في موقف لا يجب الضحك فيه؟ 🤭",
    "من يصطدم بالأشياء دائماً؟ 💥",
    "من ينسى اسم شخص قابله للتو؟ 🤦",
    "من يتكلم أثناء النوم؟ 💬",
    "من يضحك على نكاته هو؟ 😆",
    "من يفقد هاتفه مرة كل أسبوع؟ 📱",
    "من يحكي قصة ولا يكملها؟ 🔚",
    "من يوصف الطريق غلط دائماً؟ 🗺️",
    "من يطلب من الجرسون يبدّل الطلب؟ 🍽️",
    "من ينسى هدية أعياد الميلاد؟ 🎂",
    "من يشتري هدايا بدون مناسبة؟ 🎀",
    "من يشرح النكتة بعد ما تنتهي؟ 😐",
    "من يقول 'جي' ويتأخر ساعة؟ 🕐",
    "من يعيد نفس القصة في كل تجمع؟ 🔄",
    "من يرفع صوت الموسيقى في السيارة؟ 🎶",

    # ── تحديات وأسئلة صعبة ────────────────────────────────────
    "من يمكنه الصيام عن السوشيال ميديا شهراً؟ 🚫",
    "من يستطيع العيش في جزيرة منعزلة شهراً؟ 🏝️",
    "من سيتطوع في مستشفى؟ 🏥",
    "من سيتبرع بكليته؟ 💉",
    "من سيقفز من الطائرة (باراشوت)؟ 🪂",
    "من سيأكل حشرة مقابل مليون؟ 🦗",
    "من سيظل مستيقظاً 48 ساعة؟ ⚡",
    "من يمكنه الركض 10 كيلو الآن؟ 🏃",
    "من يمكنه إعداد وجبة كاملة في 15 دقيقة؟ ⏱️",
    "من سيبكي أول في فيلم حزين؟ 😭",
    "من سيضحك آخر في موقف محرج؟ 😶",
    "من سيعتذر أول في خلاف؟ 🤝",

    # ── خاص بالمجموعة ─────────────────────────────────────────
    "من هو النجم الأكثر إضاءة في المجموعة؟ ⭐",
    "من هو الأكثر تفاعلاً في المجموعة؟ 🔥",
    "من يتصفح المجموعة بدون ما يكتب؟ 👻",
    "من هو الأكثر غياباً عن المجموعة؟ 🚶",
    "من هو المضحك الأول في المجموعة؟ 😂",
    "من يرسل أطول رسالة في المجموعة؟ 📜",
    "من يرسل الستيكرات أكثر من الكلام؟ 🎭",
    "من دائماً عنده رأي في كل موضوع؟ 💬",
    "من هو الأكثر حكمة في المجموعة؟ 🦉",
    "من يمكنه أن يكون مشرفاً عادلاً للمجموعة؟ ⚖️",
]

# ═══════════════════════════════════════════════════════
# هيكل اللعبة
# ═══════════════════════════════════════════════════════
LOBBY_TIMEOUT   = 60   # ثانية لانتظار اللاعبين
VOTING_TIMEOUT  = 45   # ثانية للتصويت
MIN_PLAYERS     = 2    # حد أدنى لاعبان


@dataclass
class MLPlayer:
    user_id: int
    first_name: str
    votes: int = 0


@dataclass
class MLGame:
    chat_id: int
    message_id: int
    creator_id: int
    question: str
    players: Dict[int, MLPlayer] = field(default_factory=dict)
    voted_users: Set[int] = field(default_factory=set)
    phase: str = "lobby"          # lobby | voting | done
    created_at: float = field(default_factory=time.time)
    lobby_task: Optional[asyncio.Task] = None
    voting_task: Optional[asyncio.Task] = None


# مخزن الألعاب النشطة  {chat_id: MLGame}
active_games: Dict[int, MLGame] = {}


# ═══════════════════════════════════════════════════════
# مساعدات لوحة المفاتيح
# ═══════════════════════════════════════════════════════

def _lobby_keyboard(game: MLGame) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text="✋ انضم للتصويت", callback_data="ml_join", style="primary")],
    ]
    if game.creator_id in game.players and len(game.players) >= MIN_PLAYERS:
        rows.append([InlineKeyboardButton(
            text="🚀 ابدأ التصويت الآن", callback_data="ml_start", style="primary")])
    rows.append([InlineKeyboardButton(text="❌ إلغاء اللعبة", callback_data="ml_cancel", style="danger")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _lobby_text(game: MLGame) -> str:
    players_list = "\n".join(
        f"  • {html.escape(p.first_name)}"
        for p in game.players.values()
    ) or "  <i>لا يوجد لاعبون بعد...</i>"

    return (
        f"{E.CHAT} <b>من منا؟</b>\n\n"
        f"❓ <b>{game.question}</b>\n\n"
        f"{E.PEOPLE} <b>اللاعبون ({len(game.players)}):</b>\n"
        f"{players_list}\n\n"
        f"{E.PIN} <i>اضغط «انضم» ثم يبدأ المنشئ التصويت أو ينطلق تلقائياً بعد {LOBBY_TIMEOUT}ث</i>"
    )


def _voting_keyboard(game: MLGame, voter_id: int) -> InlineKeyboardMarkup:
    """لوحة أزرار التصويت — كل لاعب زر"""
    rows = []
    for pid, player in game.players.items():
        if pid == voter_id:
            continue  # لا تصوت لنفسك
        rows.append([InlineKeyboardButton(
            text=f"👤 {html.escape(player.first_name)}",
            callback_data=f"ml_vote_{pid}", style="primary")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _voting_text(game: MLGame) -> str:
    voted_count   = len(game.voted_users)
    total_players = len(game.players)
    return (
        f"{E.VOTE} <b>التصويت جارٍ...</b>\n\n"
        f"❓ <b>{game.question}</b>\n\n"
        f"✅ صوّت: {voted_count}/{total_players}\n"
        f"{E.CLOCK} الوقت المتبقي: {VOTING_TIMEOUT} ثانية\n\n"
        f"<i>كل عضو يصوت بشكل سري عبر الزر أدناه</i>"
    )


def _vote_button() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🗳️ صوّت الآن", callback_data="ml_open_vote", style="primary")]
    ])


# ═══════════════════════════════════════════════════════
# نتائج اللعبة
# ═══════════════════════════════════════════════════════

def _results_text(game: MLGame) -> str:
    if not game.players:
        return "❌ لا يوجد نتائج."

    sorted_players = sorted(
        game.players.values(), key=lambda p: p.votes, reverse=True
    )

    lines = [
        f"{E.TROPHY} <b>نتيجة السؤال:</b>",
        f"❓ <b>{game.question}</b>\n",
    ]

    medals = ["🥇", "🥈", "🥉"]
    for i, p in enumerate(sorted_players):
        medal = medals[i] if i < 3 else f"{i+1}."
        mention = create_user_mention(p.first_name, p.user_id)
        bar = "█" * p.votes + "░" * (max(p.votes for p in sorted_players) - p.votes)
        lines.append(f"{medal} {mention}  — {p.votes} صوت  {bar}")

    winner = sorted_players[0]
    winner_mention = create_user_mention(winner.first_name, winner.user_id)

    if winner.votes == 0:
        lines.append("\n🤷 لم يصوت أحد")
    elif all(p.votes == winner.votes for p in sorted_players if p.votes > 0) and len(sorted_players) > 1:
        lines.append("\n🤝 <b>تعادل الجميع متساوون</b>")
    else:
        lines.append(f"\n{E.PARTY} <b>الفائز: {winner_mention} بـ {winner.votes} صوت</b>")

    return "\n".join(lines)


async def _finish_game(chat_id: int, reason: str = ""):
    game = active_games.get(chat_id)
    if not game or game.phase == "done":
        return

    game.phase = "done"

    if game.lobby_task and not game.lobby_task.done():
        game.lobby_task.cancel()
    if game.voting_task and not game.voting_task.done():
        game.voting_task.cancel()

    bot = get_bot()
    result_text = _results_text(game)

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="جولة جديدة", callback_data="ml_new", style="primary")],
    ])

    try:
        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=game.message_id,
            text=result_text + (f"\n\n<i>{reason}</i>" if reason else ""),
            parse_mode="HTML",
            reply_markup=keyboard,
        )
    except Exception as e:
        log.warning(f"[mostlikely] finish edit failed: {e}")
        try:
            await bot.send_message(
                chat_id=chat_id,
                text=result_text,
                parse_mode="HTML",
                reply_markup=keyboard,
            )
        except Exception:
            pass

    active_games.pop(chat_id, None)


# ═══════════════════════════════════════════════════════
# مؤقتات
# ═══════════════════════════════════════════════════════

async def _lobby_timer(chat_id: int):
    await asyncio.sleep(LOBBY_TIMEOUT)
    game = active_games.get(chat_id)
    if not game or game.phase != "lobby":
        return
    if len(game.players) < MIN_PLAYERS:
        await _cancel_game(chat_id, "⏰ انتهى الوقت ولم ينضم عدد كافٍ من اللاعبين.")
    else:
        await _begin_voting(chat_id)


async def _voting_timer(chat_id: int):
    await asyncio.sleep(VOTING_TIMEOUT)
    game = active_games.get(chat_id)
    if not game or game.phase != "voting":
        return
    await _finish_game(chat_id, "⏰ انتهى وقت التصويت")


async def _cancel_game(chat_id: int, reason: str = ""):
    game = active_games.pop(chat_id, None)
    if not game:
        return

    if game.lobby_task and not game.lobby_task.done():
        game.lobby_task.cancel()
    if game.voting_task and not game.voting_task.done():
        game.voting_task.cancel()

    bot = get_bot()
    try:
        await bot.delete_message(chat_id=chat_id, message_id=game.message_id)
    except Exception:
        pass
    try:
        await bot.send_message(
            chat_id=chat_id,
            text=f"❌ <b>تم إلغاء لعبة «من منا»</b>\n{reason}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_mostlikely", style="primary")],
                [InlineKeyboardButton(text="🏠 القائمة", callback_data="main_menu", style="danger")]
            ]),
            parse_mode="HTML",
        )
    except Exception:
        pass


# ═══════════════════════════════════════════════════════
# بدء مرحلة التصويت
# ═══════════════════════════════════════════════════════

async def _begin_voting(chat_id: int):
    game = active_games.get(chat_id)
    if not game or game.phase != "lobby":
        return

    game.phase = "voting"
    bot = get_bot()

    try:
        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=game.message_id,
            text=_voting_text(game),
            parse_mode="HTML",
            reply_markup=_vote_button(),
        )
    except Exception as e:
        log.warning(f"[mostlikely] begin_voting edit error: {e}")

    game.voting_task = asyncio.create_task(_voting_timer(chat_id))


# ═══════════════════════════════════════════════════════
# Handlers
# ═══════════════════════════════════════════════════════

async def cmd_mostlikely(message: types.Message, user=None):
    chat_id = message.chat.id
    creator = user or message.from_user

    if not is_group_chat(chat_id, creator.id):
        from SCR.games.common import get_bot_username
        text = (
            "🤔 <b>لعبة من منا (Most Likely To)</b>\n\n"
            "لعبة جماعية مرحة تكشف شخصيات أعضاء المجموعة "
            "من خلال أسئلة ممتعة ومحرجة\n\n"
            "<b>📍 طريقة اللعب في المجموعات:</b>\n"
            "أضف البوت لمجموعتك واكتب: <code>من منا</code>\n"
            "البوت يطرح سؤالاً مثل «من منا أكثر شخص...» "
            "والكل يصوّت لمن يناسبه أكثر من بين الأعضاء.\n\n"
            "<b>🏆 النتيجة:</b>\n"
            "بعد انتهاء التصويت، يكشف البوت الفائز "
            "ويُظهر عدد الأصوات لكل لاعب."
        )
        bot_username = await get_bot_username()
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ أضف البوت لمجموعة", url=f"https://t.me/{bot_username}?startgroup=true", style="primary")],
            
            [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")],
        ])
        await message.answer(text, reply_markup=kb, parse_mode="HTML")
        return

    is_subscribed = await check_subscription(creator.id)
    if not is_subscribed:
        mention = create_user_mention(creator.first_name, creator.id)
        await message.answer(
            f"{E.LOCK} {mention}\n\nللاستمتاع بالألعاب، يجب الاشتراك في قناتنا أولاً:\n"
            f"{E.MEGAPHONE} {FORCE_CHANNEL}\n\nبعد الاشتراك اضغط «تحقق»",
            reply_markup=create_subscription_keyboard(),
            parse_mode="HTML",
        )
        return

    if chat_id in active_games:
        await message.answer("⚠️ هناك لعبة «من منا» تعمل بالفعل في هذه المجموعة")
        return

    question = random.choice(QUESTIONS)

    sent = await message.answer(
        f"{E.CHAT} <b>من منا؟</b>\n\n❓ <b>{question}</b>\n\n"
        f"{E.PEOPLE} <b>اللاعبون (0):</b>\n  <i>لا يوجد لاعبون بعد...</i>\n\n"
        f"{E.PIN} <i>اضغط «انضم» ثم يبدأ المنشئ التصويت أو ينطلق تلقائياً بعد {LOBBY_TIMEOUT}ث</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✋ انضم للتصويت", callback_data="ml_join", style="primary")],
            [InlineKeyboardButton(text="❌ إلغاء اللعبة",  callback_data="ml_cancel", style="danger")],
        ]),
    )

    game = MLGame(
        chat_id=chat_id,
        message_id=sent.message_id,
        creator_id=creator.id,
        question=question,
    )
    active_games[chat_id] = game

    # اللاعب المنشئ ينضم تلقائياً
    game.players[creator.id] = MLPlayer(
        user_id=creator.id, first_name=creator.first_name
    )

    try:
        await sent.edit_text(_lobby_text(game), parse_mode="HTML", reply_markup=_lobby_keyboard(game))
    except Exception:
        pass

    game.lobby_task = asyncio.create_task(_lobby_timer(chat_id))


async def cb_join(callback: CallbackQuery):
    if not await check_subscription(callback.from_user.id):
        await send_subscription_required(callback)
        return

    chat_id = callback.message.chat.id
    user    = callback.from_user
    game    = active_games.get(chat_id)

    if not game:
        await callback.answer("لا توجد لعبة نشطة", show_alert=True)
        return
    if game.phase != "lobby":
        await callback.answer("التصويت بدأ بالفعل", show_alert=True)
        return
    if user.id in game.players:
        await callback.answer("أنت منضم بالفعل 😄", show_alert=False)
        return

    game.players[user.id] = MLPlayer(user_id=user.id, first_name=user.first_name)
    await callback.answer(f"✅ انضممت للعبة يا {user.first_name}")

    try:
        await callback.message.edit_text(
            _lobby_text(game), parse_mode="HTML", reply_markup=_lobby_keyboard(game)
        )
    except Exception:
        pass


async def cb_start(callback: CallbackQuery):
    chat_id = callback.message.chat.id
    game    = active_games.get(chat_id)

    if not game:
        await callback.answer("لا توجد لعبة", show_alert=True)
        return
    if callback.from_user.id != game.creator_id:
        await callback.answer("فقط المنشئ يمكنه البدء", show_alert=True)
        return
    if len(game.players) < MIN_PLAYERS:
        await callback.answer(
            f"يجب أن ينضم {MIN_PLAYERS} لاعبين على الأقل", show_alert=True
        )
        return

    await callback.answer()
    if game.lobby_task and not game.lobby_task.done():
        game.lobby_task.cancel()

    await _begin_voting(chat_id)


async def cb_cancel(callback: CallbackQuery):
    chat_id = callback.message.chat.id
    game    = active_games.get(chat_id)

    if not game:
        await callback.answer("لا توجد لعبة", show_alert=True)
        return
    if callback.from_user.id != game.creator_id:
        await callback.answer("فقط المنشئ يمكنه الإلغاء", show_alert=True)
        return

    await callback.answer()
    await _cancel_game(chat_id, "تم الإلغاء بواسطة المنشئ.")


async def cb_open_vote(callback: CallbackQuery):
    """يُرسل للاعب لوحة التصويت الخاصة به"""
    chat_id = callback.message.chat.id
    user    = callback.from_user
    game    = active_games.get(chat_id)

    if not game:
        await callback.answer("اللعبة انتهت", show_alert=True)
        return
    if game.phase != "voting":
        await callback.answer("التصويت لم يبدأ بعد", show_alert=True)
        return
    if user.id not in game.players:
        await callback.answer("أنت لست في هذه اللعبة", show_alert=True)
        return
    if user.id in game.voted_users:
        await callback.answer("لقد صوّتت بالفعل ✅", show_alert=True)
        return

    # أرسل لوحة التصويت في رسالة مؤقتة (answer الفورية مع show_alert يعرضها كـ popup)
    # نستخدم رسالة مباشرة في الدردشة لأن الـ alert لا يقبل أزرار
    keyboard = _voting_keyboard(game, user.id)
    if not keyboard.inline_keyboard:
        await callback.answer("لا يوجد لاعبون آخرون للتصويت عليهم", show_alert=True)
        return

    await callback.answer()

    bot = get_bot()
    try:
        await bot.send_message(
            chat_id=user.id,
            text=f"🗳️ <b>صوّت الآن</b>\n\n❓ {game.question}\n\nاختر شخصاً:",
            parse_mode="HTML",
            reply_markup=keyboard,
        )
    except Exception:
        # إذا حظر البوت في الخاص، صوّت مباشرة في المجموعة
        await callback.message.answer(
            f"{E.VOTE} {create_user_mention(user.first_name, user.id)} اضغط على اسم من تختاره:",
            parse_mode="HTML",
            reply_markup=keyboard,
        )


async def cb_vote(callback: CallbackQuery):
    user    = callback.from_user
    chat_id = callback.message.chat.id

    # قد تكون الرسالة في الخاص — نحاول إيجاد اللعبة من معرّف اللاعب
    game: Optional[MLGame] = None
    target_chat_id: Optional[int] = None

    # إذا كانت الرسالة في الخاص نبحث عن اللعبة بالمشارك
    for cid, g in active_games.items():
        if user.id in g.players:
            game = g
            target_chat_id = cid
            break

    if not game:
        await callback.answer("اللعبة انتهت", show_alert=True)
        return
    if game.phase != "voting":
        await callback.answer("وقت التصويت انتهى", show_alert=True)
        return
    if user.id in game.voted_users:
        await callback.answer("لقد صوّتت بالفعل ✅", show_alert=True)
        return

    voted_for_id = int(callback.data.split("_")[2])

    if voted_for_id not in game.players:
        await callback.answer("هذا اللاعب غير موجود", show_alert=True)
        return
    if voted_for_id == user.id:
        await callback.answer("لا يمكنك التصويت لنفسك 😄", show_alert=True)
        return

    game.players[voted_for_id].votes += 1
    game.voted_users.add(user.id)

    voted_for_name = game.players[voted_for_id].first_name
    await callback.answer(f"✅ صوّتت لـ {voted_for_name}", show_alert=False)

    # احذف رسالة التصويت الخاصة
    try:
        await callback.message.delete()
    except Exception:
        pass

    # حدّث عداد التصويت في المجموعة
    bot = get_bot()
    try:
        await bot.edit_message_text(
            chat_id=target_chat_id,
            message_id=game.message_id,
            text=_voting_text(game),
            parse_mode="HTML",
            reply_markup=_vote_button(),
        )
    except Exception:
        pass

    # إذا صوّت الجميع أنهِ اللعبة فوراً
    if len(game.voted_users) >= len(game.players):
        await _finish_game(target_chat_id)


async def cb_new_game(callback: CallbackQuery):
    await callback.answer()
    # أعِد تشغيل اللعبة بإرسال رسالة جديدة
    await cmd_mostlikely(callback.message)


# ═══════════════════════════════════════════════════════
# التسجيل
# ═══════════════════════════════════════════════════════

async def cb_game_mostlikely(callback: CallbackQuery):
    """معالج زر القائمة الرئيسية"""
    await callback.answer()
    await cmd_mostlikely(callback.message, user=callback.from_user)


def register(dp):
    from aiogram.filters import Command
    COMMANDS = ["من منا", "من فينا", "منو منا", "من_منا"]

    router.message.register(cmd_mostlikely,      F.text.in_(COMMANDS))
    router.message.register(cmd_mostlikely,      Command("منا"))
    router.callback_query.register(cb_game_mostlikely, F.data == "game_mostlikely")
    router.callback_query.register(cb_join,      F.data == "ml_join")
    router.callback_query.register(cb_start,     F.data == "ml_start")
    router.callback_query.register(cb_cancel,    F.data == "ml_cancel")
    router.callback_query.register(cb_open_vote, F.data == "ml_open_vote")
    router.callback_query.register(cb_vote,      F.data.startswith("ml_vote_"))
    router.callback_query.register(cb_new_game,  F.data == "ml_new")

    dp.include_router(router)
