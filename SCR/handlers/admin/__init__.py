"""
لوحة تحكم الإدارة — نقطة الدخول الرئيسية
تجمع جميع معالجات الإدارة من الملفات الفرعية
"""

from aiogram import types, F
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.fsm.context import FSMContext

from SCR.keyboards.menus import create_admin_panel
from SCR.utils.helpers import is_owner, get_game_name_arabic
from SCR.database.stats import get_global_game_stats, get_all_seasons_with_champions
from SCR.services.broadcast import get_broadcast_stats, is_broadcast_running
from SCR.utils.emojis import E

from SCR.handlers.admin.broadcast import register_broadcast_handlers
from SCR.handlers.admin.settings import register_settings_handlers
from SCR.handlers.admin.logs import register_logs_handlers
from SCR.handlers.admin.health import register_health_handlers
from SCR.handlers.admin.force_sub import register_force_sub_handlers
from SCR.handlers.admin.custom_link import register_custom_link_handlers
from SCR.handlers.admin.emoji_extractor import register_emoji_extractor_handlers
from SCR.handlers.admin.user_lookup import register_user_lookup_handlers


def _build_admin_text(stats: dict, status: str) -> str:
    return (
        f"🔐 <b>لوحة تحكم المالك</b>\n\n"
        f"{E.CHART} <b>الإحصائيات:</b>\n"
        f"━━━━━━━━━━━━━━━\n"
        f"{E.PERSON} المستخدمين النشطين: <code>{stats['users']}</code>\n"
        f"{E.PEOPLE} المجموعات النشطة: <code>{stats['groups']}</code>\n"
        f"📣 القنوات المرتبطة: <code>{stats.get('channels', 0)}</code>\n"
        f"{E.NO} المحظورين: <code>{stats['blocked']}</code>\n"
        f"📈 الإجمالي الكلي: <code>{stats.get('total_users', stats['users'])} مستخدم</code>\n"
        f"━━━━━━━━━━━━━━━\n"
        f"📡 <b>الوصول الفعلي:</b> <code>{stats['total']}</code>\n\n"
        f"حالة البث: {status}\n\n"
        f"استخدم الأزرار أدناه للتحكم في البوت"
    )


def register_admin_handlers(dp, bot):

    @dp.message(Command("admin"))
    async def admin_panel_command(message: types.Message):
        if not is_owner(message.from_user.id):
            await message.answer("⛔ هذا الأمر للمالك فقط")
            return
        stats = await get_broadcast_stats()
        status = "🟢 يوجد بث جاري" if stats["is_running"] else "⚪ لا يوجد بث"
        await message.answer(
            _build_admin_text(stats, status),
            reply_markup=create_admin_panel(),
            parse_mode="HTML"
        )

    @dp.callback_query(F.data == "admin_stats")
    async def admin_stats_callback(callback: CallbackQuery):
        if callback.from_user is None or not is_owner(callback.from_user.id):
            await callback.answer("⛔ هذا الأمر للمالك فقط", show_alert=True)
            return
        stats = await get_broadcast_stats()
        status = "🟢 يوجد بث جاري" if stats["is_running"] else "⚪ لا يوجد بث"
        stats_text = (
            f"{E.CHART} <b>إحصائيات البوت التفصيلية</b>\n\n"
            f"{E.PERSON} <b>المستخدمين:</b>\n"
            f"   ├ النشطين: <code>{stats['users']}</code>\n"
            f"   ├ المحظورين: <code>{stats['blocked']}</code>\n"
            f"   └ الإجمالي: <code>{stats.get('total_users', stats['users'])}</code>\n\n"
            f"{E.PEOPLE} <b>المجموعات:</b>\n"
            f"   └ النشطة: <code>{stats['groups']}</code>\n\n"
            f"📣 <b>القنوات المرتبطة:</b> <code>{stats.get('channels', 0)}</code>\n\n"
            f"📡 <b>الوصول الفعلي:</b> <code>{stats['total']}</code>\n"
            f"   <i>(المستخدمين النشطين + المجموعات)</i>\n\n"
            f"━━━━━━━━━━━━━━━\n"
            f"حالة البث: {status}"
        )
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="🔄 تحديث", callback_data="admin_stats"),
                InlineKeyboardButton(text="🔙 لوحة التحكم",     callback_data="admin_back", style="danger"),
            ]
        ])
        try:
            await callback.message.edit_text(stats_text, reply_markup=keyboard, parse_mode="HTML")
            await callback.answer("✅ تم تحديث الإحصائيات")
        except Exception:
            await callback.answer("✅ الإحصائيات محدثة")

    @dp.callback_query(F.data == "admin_help")
    async def admin_help_callback(callback: CallbackQuery):
        if callback.from_user is None or not is_owner(callback.from_user.id):
            await callback.answer("⛔ هذا الأمر للمالك فقط", show_alert=True)
            return
        help_text = (
            "📚 <b>مساعدة لوحة التحكم</b>\n\n"
            "🔹 <b>البحث عن مستخدم بالـ ID</b>\n"
            "   • عرض الملف والإحصاءات والألعاب والقنوات/المجموعات المسجلة\n"
            "   • متاح من زر البحث أو الأمر <code>/userlookup</code>\n\n"
            "🔹 <b>الإحصائيات</b>\n"
            "   • عرض عدد المستخدمين والمجموعات\n\n"
            "🔹 <b>بث للمستخدمين</b>\n"
            "   • إرسال رسالة لجميع المستخدمين\n\n"
            "🔹 <b>بث للمجموعات</b>\n"
            "   • إرسال رسالة لجميع المجموعات\n\n"
            "🔹 <b>بث + تثبيت</b>\n"
            "   • إرسال وتثبيت في المجموعات\n\n"
            "🔹 <b>بث للجميع</b>\n"
            "   • إرسال لجميع المستخدمين والمجموعات\n\n"
            "🔹 <b>إلغاء البث</b>\n"
            "   • إيقاف البث الجاري\n\n"
            "💡 <b>يمكنك إرسال أي نوع من المحتوى:</b>\n"
            "نصوص، صور، فيديوهات، ملفات، صوت، ملصقات، وغيرها"
        )
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="👥 مجموعة الدعم", url="https://t.me/AGLB_0"),
                InlineKeyboardButton(text="🔙 العودة",        callback_data="admin_back", style="danger"),
            ]
        ])
        if isinstance(callback.message, Message):
            try:
                await callback.message.edit_text(help_text, reply_markup=keyboard, parse_mode="HTML")
            except Exception:
                pass
        await callback.answer()

    @dp.callback_query(F.data == "admin_back")
    async def admin_back_callback(callback: CallbackQuery):
        if callback.from_user is None or not is_owner(callback.from_user.id):
            await callback.answer("⛔ هذا الأمر للمالك فقط", show_alert=True)
            return
        stats = await get_broadcast_stats()
        status = "🟢 يوجد بث جاري" if stats["is_running"] else "⚪ لا يوجد بث"
        if isinstance(callback.message, Message):
            try:
                await callback.message.edit_text(
                    _build_admin_text(stats, status),
                    reply_markup=create_admin_panel(),
                    parse_mode="HTML"
                )
            except Exception:
                pass
        await callback.answer()

    @dp.callback_query(F.data == "admin_cancel_operation")
    async def admin_cancel_operation_callback(callback: CallbackQuery, state: FSMContext):
        if callback.from_user is None or not is_owner(callback.from_user.id):
            await callback.answer("⛔ هذا الأمر للمالك فقط", show_alert=True)
            return
        await state.clear()
        stats = await get_broadcast_stats()
        status = "🟢 يوجد بث جاري" if stats["is_running"] else "⚪ لا يوجد بث"
        if isinstance(callback.message, Message):
            try:
                await callback.message.edit_text(
                    _build_admin_text(stats, status),
                    reply_markup=create_admin_panel(),
                    parse_mode="HTML"
                )
            except Exception:
                pass
        await callback.answer("✅ تم الإلغاء")

    @dp.callback_query(F.data == "admin_games_stats")
    async def admin_games_stats_callback(callback: CallbackQuery):
        if callback.from_user is None or not is_owner(callback.from_user.id):
            await callback.answer("⛔ هذا الأمر للمالك فقط", show_alert=True)
            return

        rows = await get_global_game_stats(limit=100)

        if not rows:
            text = (
                f"🎮 <b>إحصائيات الألعاب الأكثر لعباً</b>\n\n"
                f"⚠️ لا توجد بيانات حتى الآن.\n"
                f"<i>ستظهر الإحصائيات بمجرد بدء اللاعبين باللعب.</i>"
            )
        else:
            total_plays_all = sum(r["total_plays"] for r in rows)
            total_wins_all  = sum(r["total_wins"] for r in rows)

            medals = ["🥇", "🥈", "🥉"]
            lines = []
            max_plays = rows[0]["total_plays"] or 1
            for i, r in enumerate(rows):
                rank_icon = medals[i] if i < 3 else f"<code>{i+1:>2}.</code>"
                name = get_game_name_arabic(r["game_type"])
                # نسبة المساهمة من إجمالي اللعب
                pct = (r["total_plays"] / total_plays_all * 100) if total_plays_all else 0
                # شريط بصري نسبي للأكثر لعباً
                bar_w = 8
                filled = round((r["total_plays"] / max_plays) * bar_w) if max_plays else 0
                bar = "▰" * filled + "▱" * (bar_w - filled)
                win_rate = (r["total_wins"] / r["total_plays"] * 100) if r["total_plays"] else 0
                lines.append(
                    f"{rank_icon} <b>{name}</b>\n"
                    f"     <code>{bar}</code> {pct:.1f}%\n"
                    f"     🎯 {r['total_plays']} لعبة | "
                    f"🏆 {r['total_wins']} فوز ({win_rate:.0f}%)\n"
                    f"     👥 {r['unique_players']} لاعب | "
                    f"💬 {r['unique_chats']} مجموعة"
                )

            body = "\n\n".join(lines)
            text = (
                f"🎮 <b>إحصائيات الألعاب الأكثر لعباً</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"📊 <b>الإجمالي العام:</b>\n"
                f"   • عدد الألعاب: <code>{len(rows)}</code>\n"
                f"   • إجمالي الجولات: <code>{total_plays_all:,}</code>\n"
                f"   • إجمالي الانتصارات: <code>{total_wins_all:,}</code>\n"
                f"━━━━━━━━━━━━━━━\n\n"
                f"{body}"
            )

        # تيليجرام يقطع عند 4096 — نقص لو زاد
        if len(text) > 3900:
            text = text[:3850] + "\n\n<i>… (تم اختصار القائمة)</i>"

        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="🔄 تحديث",        callback_data="admin_games_stats"),
                InlineKeyboardButton(text="🔙 لوحة التحكم",  callback_data="admin_back", style="danger"),
            ]
        ])
        try:
            await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
            await callback.answer("✅ تم التحديث")
        except Exception:
            await callback.answer("✅ الإحصائيات محدثة")

    @dp.callback_query(F.data == "admin_seasons_log")
    async def admin_seasons_log_callback(callback: CallbackQuery):
        if callback.from_user is None or not is_owner(callback.from_user.id):
            await callback.answer("⛔ هذا الأمر للمالك فقط", show_alert=True)
            return

        seasons = await get_all_seasons_with_champions()
        if not seasons:
            text = "🗓️ <b>سجل المواسم</b>\n\n<i>لا توجد مواسم منتهية بعد.</i>"
        else:
            medals = ["🥇", "🥈", "🥉"]
            lines = [f"🗓️ <b>سجل المواسم ({len(seasons)} موسم)</b>\n"]
            for s in seasons:
                date = str(s["ended_at"])[:10] if s["ended_at"] else "—"
                champ = s["champion_name"] or "—"
                lines.append(
                    f"<blockquote>"
                    f"🌟 <b>الموسم {s['number']}</b>  —  {date}\n"
                    f"🥇 البطل: <b>{champ}</b>\n"
                    f"🏆 {s['champion_wins']} فوز  •  💰 {s['champion_points']} نقطة\n"
                    f"👥 {s['total_players']} لاعب شارك"
                    f"</blockquote>"
                )
            text = "\n".join(lines)
            if len(text) > 3900:
                text = text[:3850] + "\n\n<i>… (تم اختصار القائمة)</i>"

        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="🔄 تحديث",        callback_data="admin_seasons_log"),
                InlineKeyboardButton(text="🔙 لوحة التحكم",  callback_data="admin_back", style="danger"),
            ]
        ])
        try:
            await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
            await callback.answer()
        except Exception:
            await callback.answer("✅ محدّث")

    register_broadcast_handlers(dp, bot)
    register_settings_handlers(dp, bot)
    register_logs_handlers(dp, bot)
    register_health_handlers(dp, bot)
    register_force_sub_handlers(dp, bot)
    register_custom_link_handlers(dp, bot)
    register_emoji_extractor_handlers(dp, bot)
    register_user_lookup_handlers(dp, bot)
