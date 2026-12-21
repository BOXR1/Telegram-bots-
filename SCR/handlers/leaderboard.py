import html
import logging
from aiogram import F, types
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from SCR.database import get_user_stats, get_user_rank, get_leaderboard_with_user_rank
from SCR.utils.helpers import create_user_mention
from SCR.utils.emojis import E
from SCR.handlers.donate import get_donor_ids


def register_leaderboard_handlers(dp, bot):

    def _build_leaderboard_text(top_leaderboard, rank_value, reset_text, donor_ids):
        text = f"{E.TROPHY} <b>أفضل 10 لاعبين</b>\n\n"
        if not top_leaderboard:
            text += "<blockquote>لا توجد بيانات حالياً</blockquote>\n"
        else:
            for i, user in enumerate(top_leaderboard[:10], 1):
                medal = E.MEDAL_GOLD if i == 1 else E.MEDAL_SIL if i == 2 else E.MEDAL_BRZ if i == 3 else E.PERSON
                safe_name = html.escape(user.get('name') or 'مستخدم')
                badge = f" {E.STAR}" if user.get('user_id') in donor_ids else ""
                text += f"{medal} <b>{i}. {safe_name}{badge}</b>\n"
                text += f"<blockquote>{user['points']} نقطة | {E.TROPHY} {user['wins']} فوز</blockquote>\n\n"
        text += f"{E.LINE}\n"
        text += f"{E.PIN} <b>ترتيبك:</b> <code>#{rank_value}</code>\n"
        try:
            reset_info = reset_text.split(': ', 1)[1] if ': ' in reset_text else reset_text
        except Exception:
            reset_info = reset_text
        text += f"{E.CLOCK1} <b>تصفير النقاط:</b> <code>بعد {reset_info}</code>\n"
        text += f"{E.LINE}"
        return text

    @dp.message(Command("leaderboard", "top"))
    async def leaderboard_command(message: types.Message):
        if not message.from_user:
            return
        top_leaderboard, user_rank_data, reset_text = await get_leaderboard_with_user_rank(message.from_user.id)
        donor_ids = await get_donor_ids()
        rank_value = user_rank_data.get('rank', 'غير معروف') if user_rank_data else 'غير معروف'
        text = _build_leaderboard_text(top_leaderboard, rank_value, reset_text, donor_ids)
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="📊 إحصائياتي", callback_data="my_stats", style="primary"),
                InlineKeyboardButton(text="🔙 القائمة الرئيسية", callback_data="main_menu", style="danger"),
            ]
        ])
        await message.answer(text, reply_markup=keyboard, parse_mode="HTML")

    @dp.callback_query(F.data == "my_stats")
    async def my_stats_callback(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        user_id = callback.from_user.id
        chat_id = callback.message.chat.id if isinstance(callback.message, Message) else user_id

        user_stats = await get_user_stats(user_id, chat_id)
        raw_rank = await get_user_rank(user_id)

        total_points = raw_rank.get('points', 0) if isinstance(raw_rank, dict) else 0
        total_wins = raw_rank.get('wins', 0) if isinstance(raw_rank, dict) else 0
        total_games = raw_rank.get('games', 0) if isinstance(raw_rank, dict) else 0
        total_losses = total_games - total_wins

        rank_value = raw_rank.get('rank', 'غير معروف') if isinstance(raw_rank, dict) else raw_rank

        user_mention = create_user_mention(callback.from_user.first_name, user_id)

        stats_text = (
            f"{E.CHART} <b>إحصائياتك</b>\n\n"
            f"{E.PERSON} {user_mention}\n"
            f"{E.SEARCH} <b>الآيدي:</b> <code>{user_id}</code>\n\n"
            f"<blockquote><b>{E.STAR} ملخص النشاط:</b>\n"
            f"{E.LINE}\n"
            f"{E.TROPHY} <b>الترتيب:</b> <code>#{rank_value}</code>\n"
            f"{E.DIAMOND} <b>النقاط:</b> <code>{total_points}</code>\n"
            f"{E.GAMEPAD} <b>الألعاب:</b> <code>{total_games}</code>\n"
            f"{E.CHECK} <b>الفوز:</b> <code>{total_wins}</code>\n"
            f"{E.CROSS} <b>الخسارات:</b> <code>{max(0, total_losses)}</code>\n"
            f"{E.LINE}</blockquote>\n\n"
            f"{E.BULB} <i>استمر في اللعب لتتصدر قائمة المتصدرين {E.ROCKET}</i>"
        )

        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="🏆 لوحة الترتيب", callback_data="leaderboard_menu", style="primary"),
                InlineKeyboardButton(text="🔙 القائمة الرئيسية", callback_data="main_menu", style="danger"),
            ]
        ])

        try:
            if isinstance(callback.message, Message):
                await callback.message.edit_text(stats_text, reply_markup=keyboard, parse_mode="HTML")
        except Exception as e:
            if "message is not modified" in str(e).lower():
                pass
            else:
                logging.error(f"Error in my_stats_callback: {e}")
                try:
                    await callback.answer(f"❌ حدث خطأ أثناء جلب البيانات")
                except Exception:
                    pass
                return

        try:
            await callback.answer()
        except Exception:
            pass

    @dp.callback_query(F.data == "leaderboard_menu")
    async def leaderboard_menu_callback(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        top_leaderboard, user_rank_data, reset_text = await get_leaderboard_with_user_rank(callback.from_user.id)
        donor_ids = await get_donor_ids()
        rank_value = user_rank_data.get('rank', 'غير معروف') if user_rank_data else 'غير معروف'
        text = _build_leaderboard_text(top_leaderboard, rank_value, reset_text, donor_ids)
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="📊 إحصائياتي", callback_data="my_stats", style="primary"),
                InlineKeyboardButton(text="🔙 القائمة الرئيسية", callback_data="main_menu", style="danger"),
            ]
        ])
        try:
            if isinstance(callback.message, Message):
                await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
        except Exception as e:
            logging.error(f"Error in leaderboard_menu_callback: {e}")
            await callback.answer("❌ حدث خطأ أثناء تحميل لوحة الترتيب", show_alert=True)
            return
        await callback.answer()
