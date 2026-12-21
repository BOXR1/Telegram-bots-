"""
لوحة إدارة الاشتراك الإجباري — تتيح للمالك:
  • تفعيل / تعطيل الاشتراك الإجباري مباشرةً بدون إعادة تشغيل
  • تغيير قناة الاشتراك ديناميكياً
"""

from aiogram import F
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from SCR.config import FORCE_CHANNEL
from SCR.utils.helpers import is_owner
from SCR.database.force_sub import (
    get_force_sub_channel, set_force_sub_channel, clear_force_sub_channel,
    get_force_sub_enabled, set_force_sub_enabled,
)


class ForceSubStates(StatesGroup):
    waiting_for_channel = State()


def _force_sub_keyboard(has_db_channel: bool, enabled: bool) -> InlineKeyboardMarkup:
    toggle_text = "🔴 تعطيل الاشتراك الإجباري" if enabled else "🟢 تفعيل الاشتراك الإجباري"
    rows = [
        [InlineKeyboardButton(text=toggle_text, callback_data="fsub_toggle")],
        [InlineKeyboardButton(text="✏️ تغيير القناة", callback_data="fsub_change")],
    ]
    if has_db_channel:
        rows.append([InlineKeyboardButton(text="🗑 استعادة القناة الافتراضية", callback_data="fsub_clear")])
    rows.append([InlineKeyboardButton(text="🔙 العودة للوحة التحكم", callback_data="admin_back", style="danger")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _panel_text() -> tuple[str, bool, bool]:
    """يُعيد (النص, has_db_channel, enabled)"""
    from SCR.config import FORCE_SUB_ENABLED as _cfg_default
    db_channel = await get_force_sub_channel()
    db_enabled = await get_force_sub_enabled()
    active_channel = db_channel or FORCE_CHANNEL
    channel_source = "⚡ مضبوطة يدوياً" if db_channel else "⚙️ من ملف الإعدادات"
    enabled = _cfg_default if db_enabled is None else db_enabled
    enabled_source = "⚡ مضبوط من لوحة التحكم" if db_enabled is not None else "⚙️ من ملف الإعدادات"
    status_icon = "🟢 مفعّل" if enabled else "🔴 معطّل"
    text = (
        f"📢 <b>إعدادات الاشتراك الإجباري</b>\n\n"
        f"الحالة: <b>{status_icon}</b>\n"
        f"المصدر: {enabled_source}\n\n"
        f"القناة النشطة:\n"
        f"<code>{active_channel}</code>\n"
        f"المصدر: {channel_source}\n\n"
        f"<i>استخدم الأزرار أدناه للتحكم الفوري.</i>"
    )
    return text, bool(db_channel), enabled


def register_force_sub_handlers(dp, bot):

    @dp.callback_query(F.data == "admin_force_sub")
    async def force_sub_panel(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔ هذا الأمر للمالك فقط", show_alert=True)
            return
        await state.clear()
        text, has_db_ch, enabled = await _panel_text()
        try:
            await callback.message.edit_text(
                text,
                reply_markup=_force_sub_keyboard(has_db_ch, enabled),
                parse_mode="HTML",
            )
        except Exception:
            pass
        await callback.answer()

    @dp.callback_query(F.data == "fsub_toggle")
    async def fsub_toggle(callback: CallbackQuery):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔ هذا الأمر للمالك فقط", show_alert=True)
            return
        from SCR.config import FORCE_SUB_ENABLED as _cfg_default
        db_enabled = await get_force_sub_enabled()
        current = _cfg_default if db_enabled is None else db_enabled
        new_state = not current
        await set_force_sub_enabled(new_state)
        # مسح كاش الاشتراك حتى يُعاد الفحص بالحالة الجديدة
        try:
            import SCR.utils.subscription as _sub
            _sub._sub_cache.clear()
        except Exception:
            pass
        text, has_db_ch, enabled = await _panel_text()
        label = "🟢 تم تفعيل الاشتراك الإجباري" if new_state else "🔴 تم تعطيل الاشتراك الإجباري"
        try:
            await callback.message.edit_text(
                text,
                reply_markup=_force_sub_keyboard(has_db_ch, enabled),
                parse_mode="HTML",
            )
        except Exception:
            pass
        await callback.answer(label, show_alert=True)

    @dp.callback_query(F.data == "fsub_change")
    async def fsub_change(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔ هذا الأمر للمالك فقط", show_alert=True)
            return
        await state.set_state(ForceSubStates.waiting_for_channel)
        await callback.answer()
        await callback.message.answer(
            "📩 أرسل معرّف القناة الجديدة (مثل <code>@channelname</code> أو الرقم السالب).\n\n"
            "أو أرسل /cancel للإلغاء.",
            parse_mode="HTML",
        )

    @dp.message(ForceSubStates.waiting_for_channel)
    async def fsub_receive_channel(message: Message, state: FSMContext):
        if not is_owner(message.from_user.id):
            return
        text = (message.text or "").strip()
        if text.lower() in ("/cancel", "إلغاء"):
            await state.clear()
            await message.answer("✅ تم الإلغاء")
            return
        if not text:
            await message.answer("⚠️ يرجى إرسال معرف القناة")
            return
        await set_force_sub_channel(text)
        await state.clear()
        import SCR.utils.subscription as _sub_mod
        _sub_mod._sub_cache.clear()
        _sub_mod._resolved_channel_id = None
        _sub_mod._resolved_channel_title = None
        _sub_mod._last_resolved_channel = ""
        await message.answer(
            f"✅ <b>تم تحديث قناة الاشتراك الإجباري</b>\n\n"
            f"القناة الجديدة: <code>{text}</code>\n\n"
            f"<i>سيسري التغيير فوراً.</i>",
            parse_mode="HTML",
        )

    @dp.callback_query(F.data == "fsub_clear")
    async def fsub_clear(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔ هذا الأمر للمالك فقط", show_alert=True)
            return
        await clear_force_sub_channel()
        await state.clear()
        import SCR.utils.subscription as _sub_mod
        _sub_mod._sub_cache.clear()
        _sub_mod._resolved_channel_id = None
        _sub_mod._resolved_channel_title = None
        _sub_mod._last_resolved_channel = ""
        text, has_db_ch, enabled = await _panel_text()
        try:
            await callback.message.edit_text(
                text,
                reply_markup=_force_sub_keyboard(has_db_ch, enabled),
                parse_mode="HTML",
            )
        except Exception:
            pass
        await callback.answer("✅ تمت الاستعادة للقناة الافتراضية")
