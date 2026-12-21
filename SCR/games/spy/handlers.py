import html
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from SCR.utils.emojis import E
from SCR.utils.helpers import create_user_mention


def create_spy_waiting_keyboard(game):
    buttons = []
    
    for user_id, player in game.players.items():
        safe_name = html.escape(player.first_name)
        buttons.append([InlineKeyboardButton(
            text=f"👤 {safe_name}",
            callback_data=f"spy_noop", style="danger")])
    
    buttons.append([InlineKeyboardButton(
        text=f"➕ انضم للعبة ({len(game.players)}/{game.max_players})",
        callback_data=f"spy_join_{game.chat_id}_{game.message_id}"
    )])
    
    buttons.append([InlineKeyboardButton(
        text=f"✅ ابدأ اللعبة ({len(game.players)}/{game.max_players})",
        callback_data=f"spy_start_{game.chat_id}_{game.message_id}"
    )])
    
    buttons.append([InlineKeyboardButton(
        text="❌ إلغاء",
        callback_data=f"spy_cancel_{game.chat_id}_{game.creator_id}", style="danger")])
    
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def create_spy_voting_keyboard(game):
    buttons = []
    
    for user_id, player in game.players.items():
        safe_name = html.escape(player.first_name)
        buttons.append([InlineKeyboardButton(
            text=f"👤 {safe_name}",
            callback_data=f"spy_vote_{game.chat_id}_{game.message_id}_{user_id}", style="primary")])
    
    buttons.append([InlineKeyboardButton(
        text="القائمة",
        callback_data="main_menu", style="danger")])
    
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_spy_waiting_text(game):
    player_list = "\n".join([
        f"{E.SPY if p.is_spy else E.PERSON} {create_user_mention(p.first_name, p.user_id)}"
        for p in game.players.values()
    ])
    
    return (
        f"🕵️ <b>برا السالفة</b>\n\n"
        f"{E.PEOPLE} اللاعبون ({len(game.players)}/{game.max_players}):\n"
        f"{player_list}\n\n"
        f"{E.CLOCK} بانتظار المزيد من اللاعبين...\n"
        f"الحد الأدنى: {game.min_players} لاعبين"
    )


def get_spy_discussion_text():
    return (
        "🕵️ <b>برا السالفة؟</b>\n\n"
        "💭 <b>مرحلة النقاش</b>\n\n"
        "🔍 تم إرسال الكلمات لجميع اللاعبين في رسائل خاصة.\n\n"
        "📝 الآن:\n"
        "• كل لاعب يشرح كلمته بشكل غامض\n"
        "• حاولوا اكتشاف من هو اللي برا السالفة\n"
        "• اللي برا السالفة يجب أن يتظاهر أنه يعرف الكلمة\n\n"
        "⏱️ لديكم 90 ثانية للنقاش...\n\n"
        "⚠️ لا تقل الكلمة كاملة وإلا ستكشف نفسك"
    )


def get_spy_voting_text(game):
    return (
        "🕵️ <b>برا السالفة؟</b>\n\n"
        "🗳️ <b>مرحلة التصويت</b>\n\n"
        "👇 صوّت على اللاعب الذي تعتقد أنه اللي برا السالفة:\n"
        "⏱️ لديك 45 ثانية"
    )


def get_spy_result_text(game, voted_player_id, is_spy_caught):
    voted_player = game.players.get(voted_player_id)
    if not voted_player:
        return "❌ حدث خطأ في التصويت"
    
    spy = game.players.get(game.spy_user_id)
    if not spy:
        return "❌ حدث خطأ في اللعبة"
    
    voted_mention = create_user_mention(voted_player.first_name, voted_player.user_id)
    spy_mention = create_user_mention(spy.first_name, spy.user_id)
    
    votes_text = "\n".join([
        f"{create_user_mention(p.first_name, p.user_id)}: {p.votes} {'صوت' if p.votes == 1 else 'أصوات'}"
        for p in sorted(game.players.values(), key=lambda x: x.votes, reverse=True)
    ])
    
    if is_spy_caught:
        try:
            from SCR.games.common import get_bot
            from aiogram import types
            import asyncio
            bot = get_bot()
            async def _react_win():
                try:
                    await bot.set_message_reaction(chat_id=game.chat_id, message_id=game.message_id, reaction=[types.ReactionTypeEmoji(emoji="🎉")])
                except Exception:
                    pass
            from SCR.core.bg_tasks import bg_task
            bg_task(_react_win(), name="spy_react_win")
        except Exception:
            pass
        return (
            f"🎉 <b>فاز اللاعبون</b>\n"
            f"{E.SPY} اللي برا السالفة المكشوف: {voted_mention}\n"
            f"✅ أحسنتم لقد اكتشفتم اللي برا السالفة\n\n"
            f"📊 الأصوات:\n{votes_text}\n\n"
            f"💬 الكلمات:\n"
            f"• اللاعبون: {html.escape(game.normal_word)}\n"
            f"• اللي برا السالفة: {html.escape(game.spy_word)}"
        )
    else:
        try:
            from SCR.games.common import get_bot
            from aiogram import types
            import asyncio
            bot = get_bot()
            async def _react_spy():
                try:
                    await bot.set_message_reaction(chat_id=game.chat_id, message_id=game.message_id, reaction=[types.ReactionTypeEmoji(emoji="😎")])
                except Exception:
                    pass
            from SCR.core.bg_tasks import bg_task
            bg_task(_react_spy(), name="spy_react_spy")
        except Exception:
            pass
        return (
            f"😎 <b>فاز اللي برا السالفة</b>\n\n"
            f"❌ اللاعب المتهم: {voted_mention}\n"
            f"{E.SPY} اللي برا السالفة الحقيقي: {spy_mention}\n"
            f"{E.BULB} لقد خدعكم اللي برا السالفة\n\n"
            f"📊 الأصوات:\n{votes_text}\n\n"
            f"💬 الكلمات:\n"
            f"• اللاعبون: {html.escape(game.normal_word)}\n"
            f"• اللي برا السالفة: {html.escape(game.spy_word)}"
        )


def create_finished_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="جولة جديدة", callback_data="game_spy", style="primary")],
        [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
    ])
