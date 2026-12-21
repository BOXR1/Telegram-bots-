"""
معالجات البث الجماعي — لوحة تحكم الإدارة
يدعم البث مع حتى 10 أزرار مع إمكانية تعديل/حذف كل زر بشكل منفرد.
"""

from aiogram import types, F
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    WebAppInfo,
)
from aiogram.fsm.context import FSMContext
from aiogram.filters import StateFilter
from typing import List, Dict, Optional

from SCR.core.states import BroadcastStates, PollBroadcastStates
from SCR.utils.helpers import is_owner
from SCR.services.broadcast import (
    broadcast_to_users,
    broadcast_to_groups,
    broadcast_to_all,
    broadcast_poll_to_all,
    cancel_broadcast as stop_broadcast,
    get_broadcast_stats,
    is_broadcast_running,
)
from SCR.keyboards.menus import create_admin_panel
from SCR.utils.emojis import E

MAX_BUTTONS = 10


# ─── بناء لوحة مفاتيح الأزرار للرسالة المبثوثة ──────────────────────────────

def _build_reply_markup(buttons: List[Dict]) -> Optional[InlineKeyboardMarkup]:
    if not buttons:
        return None
    rows = []
    for btn in buttons:
        if btn.get("color") == "green":
            rows.append([InlineKeyboardButton(text=btn["text"], web_app=WebAppInfo(url=btn["url"]))])
        else:
            rows.append([InlineKeyboardButton(text=btn["text"], url=btn["url"])])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔙 إلغاء", callback_data="admin_cancel_operation", style="danger")]
    ])


_TELEGRAM_DOMAINS = ("t.me", "telegram.me", "telegram.org", "telesco.pe", "telegra.ph")


def _is_webapp_compatible(url: str) -> bool:
    try:
        from urllib.parse import urlparse
        host = urlparse(url).netloc.lower().lstrip("www.")
        return not any(host == d or host.endswith("." + d) for d in _TELEGRAM_DOMAINS)
    except Exception:
        return False


def _color_icon(color: str) -> str:
    return "🟢" if color == "green" else "🔵"


def _buttons_summary(buttons: List[Dict]) -> str:
    if not buttons:
        return "لا توجد أزرار"
    lines = []
    for i, b in enumerate(buttons, 1):
        icon = _color_icon(b.get("color", "normal"))
        lines.append(f"  {i}. {icon} <b>{b['text']}</b>\n     <code>{b['url']}</code>")
    return "\n".join(lines)


# ─── شاشة قائمة التعديل ──────────────────────────────────────────────────────

def _edit_list_keyboard(buttons: List[Dict]) -> InlineKeyboardMarkup:
    """
    صف لكل زر: [🔵/🟢 النص ✏️] [🗑️]
    ثم صف: [➕ إضافة] + [✅ حفظ]
    """
    rows = []
    for i, btn in enumerate(buttons):
        icon = _color_icon(btn.get("color", "normal"))
        short = btn["text"][:20] + ("…" if len(btn["text"]) > 20 else "")
        rows.append([
            InlineKeyboardButton(text=f"{icon} {short} ✏️", callback_data=f"bc_btn_edit_{i}"),
            InlineKeyboardButton(text="🗑️", callback_data=f"bc_btn_del_{i}"),
        ])
    bottom = []
    if len(buttons) < MAX_BUTTONS:
        bottom.append(InlineKeyboardButton(text="➕ إضافة زر جديد", callback_data="bc_add_from_edit"))
    bottom.append(InlineKeyboardButton(text="✅ حفظ والعودة", callback_data="bc_back_to_confirm", style="danger"))
    rows.append(bottom)
    rows.append([InlineKeyboardButton(text="❌ إلغاء الكل", callback_data="admin_cancel_operation", style="danger")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _edit_field_keyboard(idx: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="📝 تغيير النص", callback_data=f"bc_field_text_{idx}"),
            InlineKeyboardButton(text="تغيير الرابط", callback_data=f"bc_field_url_{idx}", icon_custom_emoji_id="5271604874419647061"),
        ],
        [InlineKeyboardButton(text="🎨 تغيير اللون", callback_data=f"bc_field_color_{idx}")],
        [InlineKeyboardButton(text="🔙 رجوع للقائمة", callback_data="bc_back_edit_list", style="danger")],
    ])


def _edit_color_keyboard(idx: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🟢 أخضر (Web App)", callback_data=f"bc_ecolor_green_{idx}"),
            InlineKeyboardButton(text="🔵 عادي (URL)", callback_data=f"bc_ecolor_normal_{idx}"),
        ],
        [InlineKeyboardButton(text="🔙 رجوع للقائمة", callback_data="bc_back_edit_list", style="danger")],
    ])


# ─── تسجيل المعالجات ─────────────────────────────────────────────────────────

def register_broadcast_handlers(dp, bot):

    # ── مدخل البث ─────────────────────────────────────────────────────────────

    async def _start_broadcast(callback: CallbackQuery, state: FSMContext, broadcast_type: str, pin: bool, label: str):
        if callback.from_user is None or not is_owner(callback.from_user.id):
            await callback.answer("⛔ هذا الأمر للمالك فقط", show_alert=True)
            return
        await state.set_state(BroadcastStates.waiting_message)
        await state.update_data(broadcast_type=broadcast_type, pin=pin, buttons=[])
        if isinstance(callback.message, Message):
            try:
                await callback.message.edit_text(
                    f"📤 {label}\n\n"
                    "أرسل الآن الرسالة التي تريد بثها:\n"
                    "• نص، صورة، فيديو، ملف، صوت، أي مرفق\n"
                    "• الإيموجيات البريميوم ✨ تُحفظ كما هي",
                    reply_markup=_cancel_keyboard()
                )
            except Exception:
                pass
        await callback.answer()

    @dp.callback_query(F.data == "admin_broadcast_users")
    async def _cb_users(callback: CallbackQuery, state: FSMContext):
        await _start_broadcast(callback, state, "users", False, "البث للمستخدمين 👤")

    @dp.callback_query(F.data == "admin_broadcast_groups")
    async def _cb_groups(callback: CallbackQuery, state: FSMContext):
        await _start_broadcast(callback, state, "groups", False, "البث للمجموعات 👥")

    @dp.callback_query(F.data == "admin_broadcast_groups_pin")
    async def _cb_groups_pin(callback: CallbackQuery, state: FSMContext):
        await _start_broadcast(callback, state, "groups", True, "البث للمجموعات مع التثبيت 📌")

    @dp.callback_query(F.data == "admin_broadcast_all")
    async def _cb_all(callback: CallbackQuery, state: FSMContext):
        await _start_broadcast(callback, state, "all", False, "البث للجميع 📢")

    @dp.callback_query(F.data == "admin_broadcast_all_pin")
    async def _cb_all_pin(callback: CallbackQuery, state: FSMContext):
        await _start_broadcast(callback, state, "all", True, "البث للجميع مع التثبيت 📢📌")

    # ── استلام الرسالة ─────────────────────────────────────────────────────────

    @dp.message(BroadcastStates.waiting_message)
    async def handle_broadcast_message(message: types.Message, state: FSMContext):
        if not is_owner(message.from_user.id):
            return
        await state.update_data(msg_chat_id=message.chat.id, msg_message_id=message.message_id)
        await state.set_state(BroadcastStates.waiting_button_choice)
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ نعم، أضف أزراراً", callback_data="bc_add_button"),
                InlineKeyboardButton(text="🚀 لا، ابدأ البث", callback_data="bc_no_button"),
            ],
            [InlineKeyboardButton(text="🔙 إلغاء", callback_data="admin_cancel_operation", style="danger")],
        ])
        await message.answer(
            f"✅ تم حفظ الرسالة.\n\nهل تريد إضافة <b>أزرار</b>؟ (حتى {MAX_BUTTONS})",
            reply_markup=keyboard, parse_mode="HTML",
        )

    # ── لا يريد أزراراً ────────────────────────────────────────────────────────

    @dp.callback_query(F.data == "bc_no_button", BroadcastStates.waiting_button_choice)
    async def bc_no_button(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔", show_alert=True); return
        data = await state.get_data()
        await state.clear()
        await callback.answer()
        await _do_broadcast(bot, callback.message, data, reply_markup=None)

    # ── يريد أزراراً → اطلب نص الزر ──────────────────────────────────────────

    async def _ask_button_text(target: Message, btn_num: int):
        await target.answer(
            f"✏️ <b>الخطوة 1/3 — نص الزر {btn_num}</b>\n\n"
            "أرسل النص الذي سيظهر على الزر:\n\nمثال: <code>اضغط هنا 🔗</code>",
            reply_markup=_cancel_keyboard(), parse_mode="HTML",
        )

    @dp.callback_query(F.data == "bc_add_button", BroadcastStates.waiting_button_choice)
    async def bc_add_button_choice(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔", show_alert=True); return
        await state.set_state(BroadcastStates.waiting_button_text)
        await callback.answer()
        if isinstance(callback.message, Message):
            try: await callback.message.edit_reply_markup(reply_markup=None)
            except Exception: pass
            data = await state.get_data()
            await _ask_button_text(callback.message, len(data.get("buttons", [])) + 1)

    @dp.callback_query(F.data == "bc_add_more", BroadcastStates.waiting_add_more)
    async def bc_add_more(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔", show_alert=True); return
        await state.set_state(BroadcastStates.waiting_button_text)
        await callback.answer()
        if isinstance(callback.message, Message):
            try: await callback.message.edit_reply_markup(reply_markup=None)
            except Exception: pass
            data = await state.get_data()
            await _ask_button_text(callback.message, len(data.get("buttons", [])) + 1)

    @dp.callback_query(F.data == "bc_add_from_edit", BroadcastStates.waiting_edit_list)
    async def bc_add_from_edit(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔", show_alert=True); return
        await state.set_state(BroadcastStates.waiting_button_text)
        await callback.answer()
        if isinstance(callback.message, Message):
            try: await callback.message.edit_reply_markup(reply_markup=None)
            except Exception: pass
            data = await state.get_data()
            await _ask_button_text(callback.message, len(data.get("buttons", [])) + 1)

    # ── استلام نص الزر ────────────────────────────────────────────────────────

    @dp.message(BroadcastStates.waiting_button_text)
    async def handle_button_text(message: types.Message, state: FSMContext):
        if not is_owner(message.from_user.id): return
        text = (message.text or "").strip()
        if not text:
            await message.answer("❌ النص لا يمكن أن يكون فارغاً."); return
        if len(text) > 64:
            await message.answer("❌ النص يجب ألا يتجاوز 64 حرفاً."); return
        await state.update_data(current_btn_text=text)
        await state.set_state(BroadcastStates.waiting_button_url)
        data = await state.get_data()
        btn_num = len(data.get("buttons", [])) + 1
        await message.answer(
            f"✅ النص محفوظ: <b>{text}</b>\n\n"
            f'<tg-emoji emoji-id="5271604874419647061">🔗</tg-emoji> <b>الخطوة 2/3 — رابط الزر {btn_num}</b>\n\n'
            "أرسل الرابط:\n\nمثال: <code>https://t.me/BOT_BO_X</code>",
            reply_markup=_cancel_keyboard(), parse_mode="HTML",
        )

    # ── استلام رابط الزر ──────────────────────────────────────────────────────

    @dp.message(BroadcastStates.waiting_button_url)
    async def handle_button_url(message: types.Message, state: FSMContext):
        if not is_owner(message.from_user.id): return
        url = (message.text or "").strip()
        if not url.startswith("https://") and not url.startswith("http://"):
            await message.answer(
                "❌ الرابط غير صحيح.\nيجب أن يبدأ بـ <code>https://</code>\n\nأرسل مرة أخرى:",
                parse_mode="HTML",
            ); return
        await state.update_data(current_btn_url=url)
        await state.set_state(BroadcastStates.waiting_button_color)
        data = await state.get_data()
        btn_num = len(data.get("buttons", [])) + 1
        webapp_note = "\n         ⚠️ رابطك لا يدعم الأخضر → سيتحول لعادي" if not _is_webapp_compatible(url) else ""
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="🟢 أخضر (Web App)", callback_data="bc_color_green"),
                InlineKeyboardButton(text="🔵 عادي (URL)", callback_data="bc_color_normal"),
            ],
            [InlineKeyboardButton(text="🔙 إلغاء", callback_data="admin_cancel_operation", style="danger")],
        ])
        await message.answer(
            f"✅ الرابط محفوظ.\n\n🎨 <b>الخطوة 3/3 — لون الزر {btn_num}</b>\n\n"
            f"🟢 <b>أخضر</b> — زر تطبيق ويب (يظهر أخضر){webapp_note}\n"
            f"🔵 <b>عادي</b> — زر رابط افتراضي",
            reply_markup=keyboard, parse_mode="HTML",
        )

    # ── اختيار اللون → حفظ الزر ──────────────────────────────────────────────

    @dp.callback_query(F.data.in_({"bc_color_green", "bc_color_normal"}), BroadcastStates.waiting_button_color)
    async def handle_button_color(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔", show_alert=True); return
        data = await state.get_data()
        url   = data.get("current_btn_url", "")
        text  = data.get("current_btn_text", "")
        want_green = callback.data == "bc_color_green"
        color = "green" if (want_green and _is_webapp_compatible(url)) else "normal"
        auto_switched = want_green and color == "normal"

        buttons: list = data.get("buttons", [])
        buttons.append({"text": text, "url": url, "color": color})
        await state.update_data(buttons=buttons, current_btn_text="", current_btn_url="")
        await callback.answer()

        notice = "⚠️ رابط تيليجرام لا يدعم الأخضر، تم التحويل لعادي.\n\n" if auto_switched else ""
        color_label = _color_icon(color) + (" أخضر" if color == "green" else " عادي")
        cnt = len(buttons)
        summary = _buttons_summary(buttons)

        if isinstance(callback.message, Message):
            try: await callback.message.edit_reply_markup(reply_markup=None)
            except Exception: pass

        if cnt >= MAX_BUTTONS:
            await state.set_state(BroadcastStates.waiting_confirm)
            if isinstance(callback.message, Message):
                await callback.message.answer(
                    f"{notice}✅ الزر {cnt}: <b>{text}</b> {color_label}\n\n"
                    f"📊 وصلت للحد الأقصى ({MAX_BUTTONS}).\n\n"
                    f"<b>الأزرار:</b>\n{summary}",
                    parse_mode="HTML",
                )
                await _send_confirm_screen(callback.message, data, buttons)
        else:
            await state.set_state(BroadcastStates.waiting_add_more)
            remaining = MAX_BUTTONS - cnt
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [
                    InlineKeyboardButton(text=f"➕ إضافة زر آخر ({cnt}/{MAX_BUTTONS})", callback_data="bc_add_more"),
                    InlineKeyboardButton(text="🚀 انتهيت", callback_data="bc_done_adding"),
                ],
                [InlineKeyboardButton(text="🔙 إلغاء", callback_data="admin_cancel_operation", style="danger")],
            ])
            if isinstance(callback.message, Message):
                await callback.message.answer(
                    f"{notice}✅ الزر {cnt}: <b>{text}</b> {color_label}\n\n"
                    f"<b>الأزرار ({cnt}/{MAX_BUTTONS}):</b>\n{summary}\n\n"
                    f"هل تريد إضافة زر آخر؟ (متبقي {remaining})",
                    reply_markup=keyboard, parse_mode="HTML",
                )

    # ── انتهى من الإضافة ───────────────────────────────────────────────────────

    @dp.callback_query(F.data == "bc_done_adding", BroadcastStates.waiting_add_more)
    async def bc_done_adding(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔", show_alert=True); return
        await state.set_state(BroadcastStates.waiting_confirm)
        await callback.answer()
        data = await state.get_data()
        if isinstance(callback.message, Message):
            try: await callback.message.edit_reply_markup(reply_markup=None)
            except Exception: pass
            await _send_confirm_screen(callback.message, data, data.get("buttons", []))

    # ── شاشة التأكيد ──────────────────────────────────────────────────────────

    async def _send_confirm_screen(msg: Message, data: dict, buttons: list):
        bl = _broadcast_type_label(data.get("broadcast_type", "all"), data.get("pin", False))
        summary = _buttons_summary(buttons)
        confirm_kb = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="🚀 ابدأ البث", callback_data="bc_confirm_send"),
                InlineKeyboardButton(text="✏️ تعديل الأزرار", callback_data="bc_open_edit_list"),
            ],
            [InlineKeyboardButton(text="❌ إلغاء", callback_data="admin_cancel_operation", style="danger")],
        ])
        await msg.answer(
            f"👁️ <b>معاينة البث:</b>\n\nالنوع: {bl}\nعدد الأزرار: {len(buttons)}\n\n"
            f"<b>الأزرار:</b>\n{summary}",
            parse_mode="HTML",
        )
        if buttons:
            await msg.answer("📌 <b>شكل الأزرار:</b>",
                             reply_markup=_build_reply_markup(buttons), parse_mode="HTML")
        await msg.answer("هل تبدأ البث؟", reply_markup=confirm_kb)

    # ── تأكيد البث ────────────────────────────────────────────────────────────

    @dp.callback_query(F.data == "bc_confirm_send", BroadcastStates.waiting_confirm)
    async def bc_confirm_send(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔", show_alert=True); return
        data = await state.get_data()
        await state.clear()
        await callback.answer("🚀 جاري البث...")
        buttons = data.get("buttons", [])
        await _do_broadcast(bot, callback.message, data, reply_markup=_build_reply_markup(buttons))

    # ══════════════════════════════════════════════════════════════════════════
    # ── شاشة قائمة التعديل (edit list) ────────────────────────────────────────
    # ══════════════════════════════════════════════════════════════════════════

    async def _show_edit_list(msg: Message, buttons: list):
        summary = _buttons_summary(buttons)
        await msg.answer(
            f"✏️ <b>تعديل الأزرار</b>\n\nاضغط على اسم الزر لتعديله، أو 🗑️ لحذفه:\n\n"
            f"{summary}",
            reply_markup=_edit_list_keyboard(buttons),
            parse_mode="HTML",
        )

    @dp.callback_query(F.data == "bc_open_edit_list", BroadcastStates.waiting_confirm)
    async def bc_open_edit_list(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔", show_alert=True); return
        await state.set_state(BroadcastStates.waiting_edit_list)
        await callback.answer()
        data = await state.get_data()
        if isinstance(callback.message, Message):
            try: await callback.message.edit_reply_markup(reply_markup=None)
            except Exception: pass
            await _show_edit_list(callback.message, data.get("buttons", []))

    # ── حذف زر معين ──────────────────────────────────────────────────────────

    @dp.callback_query(F.data.startswith("bc_btn_del_"), BroadcastStates.waiting_edit_list)
    async def bc_btn_del(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔", show_alert=True); return
        try:
            idx = int(callback.data.split("_")[-1])
        except (ValueError, IndexError):
            await callback.answer("خطأ", show_alert=True); return

        data = await state.get_data()
        buttons: list = data.get("buttons", [])
        if idx < 0 or idx >= len(buttons):
            await callback.answer("الزر غير موجود", show_alert=True); return

        deleted_text = buttons[idx]["text"]
        buttons.pop(idx)
        await state.update_data(buttons=buttons)
        await callback.answer(f"🗑️ تم حذف: {deleted_text}")

        if isinstance(callback.message, Message):
            try: await callback.message.edit_reply_markup(reply_markup=None)
            except Exception: pass

        if not buttons:
            # لا يوجد أزرار → ارجع لسؤال "هل تريد أزرار؟"
            await state.set_state(BroadcastStates.waiting_button_choice)
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [
                    InlineKeyboardButton(text="✅ نعم، أضف أزراراً", callback_data="bc_add_button"),
                    InlineKeyboardButton(text="🚀 لا، ابدأ البث", callback_data="bc_no_button"),
                ],
                [InlineKeyboardButton(text="🔙 إلغاء", callback_data="admin_cancel_operation", style="danger")],
            ])
            if isinstance(callback.message, Message):
                await callback.message.answer(
                    "⚠️ تم حذف جميع الأزرار.\nهل تريد إضافة أزرار جديدة؟",
                    reply_markup=keyboard,
                )
        else:
            if isinstance(callback.message, Message):
                await _show_edit_list(callback.message, buttons)

    # ── اختيار زر للتعديل → اعرض خيارات الحقول ──────────────────────────────

    @dp.callback_query(F.data.startswith("bc_btn_edit_"), BroadcastStates.waiting_edit_list)
    async def bc_btn_edit(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔", show_alert=True); return
        try:
            idx = int(callback.data.split("_")[-1])
        except (ValueError, IndexError):
            await callback.answer("خطأ", show_alert=True); return

        data = await state.get_data()
        buttons: list = data.get("buttons", [])
        if idx < 0 or idx >= len(buttons):
            await callback.answer("الزر غير موجود", show_alert=True); return

        btn = buttons[idx]
        await state.update_data(editing_index=idx)
        await state.set_state(BroadcastStates.waiting_edit_field)
        await callback.answer()

        icon = _color_icon(btn.get("color", "normal"))
        if isinstance(callback.message, Message):
            try: await callback.message.edit_reply_markup(reply_markup=None)
            except Exception: pass
            await callback.message.answer(
                f"✏️ <b>تعديل الزر {idx + 1}</b>\n\n"
                f"النص الحالي: <b>{btn['text']}</b>\n"
                f"الرابط الحالي: <code>{btn['url']}</code>\n"
                f"اللون الحالي: {icon}\n\n"
                "ماذا تريد تغيير؟",
                reply_markup=_edit_field_keyboard(idx),
                parse_mode="HTML",
            )

    # ── رجوع لقائمة التعديل ───────────────────────────────────────────────────

    @dp.callback_query(
        F.data == "bc_back_edit_list",
        StateFilter(
            BroadcastStates.waiting_edit_field,
            BroadcastStates.waiting_edit_color,
            BroadcastStates.waiting_edit_text,
            BroadcastStates.waiting_edit_url,
        ),
    )
    async def bc_back_edit_list(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔", show_alert=True); return
        await state.set_state(BroadcastStates.waiting_edit_list)
        await callback.answer()
        data = await state.get_data()
        if isinstance(callback.message, Message):
            try: await callback.message.edit_reply_markup(reply_markup=None)
            except Exception: pass
            await _show_edit_list(callback.message, data.get("buttons", []))

    # ── رجوع لشاشة التأكيد من قائمة التعديل ──────────────────────────────────

    @dp.callback_query(F.data == "bc_back_to_confirm", BroadcastStates.waiting_edit_list)
    async def bc_back_to_confirm(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔", show_alert=True); return
        await state.set_state(BroadcastStates.waiting_confirm)
        await callback.answer()
        data = await state.get_data()
        if isinstance(callback.message, Message):
            try: await callback.message.edit_reply_markup(reply_markup=None)
            except Exception: pass
            await _send_confirm_screen(callback.message, data, data.get("buttons", []))

    # ── تعديل النص ────────────────────────────────────────────────────────────

    @dp.callback_query(F.data.startswith("bc_field_text_"), BroadcastStates.waiting_edit_field)
    async def bc_field_text(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔", show_alert=True); return
        try:
            idx = int(callback.data.split("_")[-1])
        except (ValueError, IndexError):
            await callback.answer("خطأ في البيانات", show_alert=True); return
        await state.update_data(editing_index=idx)
        await state.set_state(BroadcastStates.waiting_edit_text)
        await callback.answer()
        if isinstance(callback.message, Message):
            try: await callback.message.edit_reply_markup(reply_markup=None)
            except Exception: pass
            await callback.message.answer(
                f"📝 أرسل <b>النص الجديد</b> للزر {idx + 1}:",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🔙 رجوع", callback_data="bc_back_edit_list", style="danger")]
                ]),
                parse_mode="HTML",
            )

    @dp.message(BroadcastStates.waiting_edit_text)
    async def handle_edit_text(message: types.Message, state: FSMContext):
        if not is_owner(message.from_user.id): return
        new_text = (message.text or "").strip()
        if not new_text:
            await message.answer("❌ النص لا يمكن أن يكون فارغاً."); return
        if len(new_text) > 64:
            await message.answer("❌ النص يجب ألا يتجاوز 64 حرفاً."); return
        data = await state.get_data()
        idx = data.get("editing_index", 0)
        buttons: list = data.get("buttons", [])
        if 0 <= idx < len(buttons):
            buttons[idx]["text"] = new_text
            await state.update_data(buttons=buttons)
        await state.set_state(BroadcastStates.waiting_edit_list)
        await message.answer(f"✅ تم تحديث نص الزر {idx + 1}: <b>{new_text}</b>", parse_mode="HTML")
        await _show_edit_list(message, buttons)

    # ── تعديل الرابط ──────────────────────────────────────────────────────────

    @dp.callback_query(F.data.startswith("bc_field_url_"), BroadcastStates.waiting_edit_field)
    async def bc_field_url(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔", show_alert=True); return
        try:
            idx = int(callback.data.split("_")[-1])
        except (ValueError, IndexError):
            await callback.answer("خطأ في البيانات", show_alert=True); return
        await state.update_data(editing_index=idx)
        await state.set_state(BroadcastStates.waiting_edit_url)
        await callback.answer()
        if isinstance(callback.message, Message):
            try: await callback.message.edit_reply_markup(reply_markup=None)
            except Exception: pass
            await callback.message.answer(
                f'<tg-emoji emoji-id="5271604874419647061">🔗</tg-emoji> أرسل <b>الرابط الجديد</b> للزر {idx + 1}:',
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🔙 رجوع", callback_data="bc_back_edit_list", style="danger")]
                ]),
                parse_mode="HTML",
            )

    @dp.message(BroadcastStates.waiting_edit_url)
    async def handle_edit_url(message: types.Message, state: FSMContext):
        if not is_owner(message.from_user.id): return
        url = (message.text or "").strip()
        if not url.startswith("https://") and not url.startswith("http://"):
            await message.answer(
                "❌ الرابط غير صحيح. يجب أن يبدأ بـ <code>https://</code>\n\nأرسل مرة أخرى:",
                parse_mode="HTML",
            ); return
        data = await state.get_data()
        idx = data.get("editing_index", 0)
        buttons: list = data.get("buttons", [])
        if 0 <= idx < len(buttons):
            old_color = buttons[idx].get("color", "normal")
            # إن كان الرابط غير متوافق مع WebApp وكان اللون أخضر → حوّل لعادي
            if old_color == "green" and not _is_webapp_compatible(url):
                buttons[idx]["color"] = "normal"
                await message.answer("⚠️ الرابط لا يدعم الأخضر، تم تحويل اللون لعادي تلقائياً.")
            buttons[idx]["url"] = url
            await state.update_data(buttons=buttons)
        await state.set_state(BroadcastStates.waiting_edit_list)
        await message.answer(f"✅ تم تحديث رابط الزر {idx + 1}.", parse_mode="HTML")
        await _show_edit_list(message, buttons)

    # ── تعديل اللون ───────────────────────────────────────────────────────────

    @dp.callback_query(F.data.startswith("bc_field_color_"), BroadcastStates.waiting_edit_field)
    async def bc_field_color(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔", show_alert=True); return
        try:
            idx = int(callback.data.split("_")[-1])
        except (ValueError, IndexError):
            await callback.answer("خطأ في البيانات", show_alert=True); return
        await state.update_data(editing_index=idx)
        await state.set_state(BroadcastStates.waiting_edit_color)
        await callback.answer()
        if isinstance(callback.message, Message):
            try: await callback.message.edit_reply_markup(reply_markup=None)
            except Exception: pass
            data = await state.get_data()
            buttons = data.get("buttons", [])
            btn = buttons[idx] if 0 <= idx < len(buttons) else {}
            url = btn.get("url", "")
            webapp_note = "\n⚠️ رابطك لا يدعم الأخضر → سيتحول لعادي" if not _is_webapp_compatible(url) else ""
            await callback.message.answer(
                f"🎨 اختر <b>اللون الجديد</b> للزر {idx + 1}:{webapp_note}",
                reply_markup=_edit_color_keyboard(idx),
                parse_mode="HTML",
            )

    @dp.callback_query(F.data.startswith("bc_ecolor_"), BroadcastStates.waiting_edit_color)
    async def handle_edit_color(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔", show_alert=True); return
        # callback.data = "bc_ecolor_green_0" or "bc_ecolor_normal_0"
        try:
            parts = callback.data.split("_")
            want_color = parts[2]   # "green" or "normal"
            idx = int(parts[3])
            if want_color not in ("green", "normal"):
                raise ValueError("invalid color")
        except (ValueError, IndexError):
            await callback.answer("خطأ في البيانات", show_alert=True); return
        data = await state.get_data()
        buttons: list = data.get("buttons", [])
        if 0 <= idx < len(buttons):
            url = buttons[idx].get("url", "")
            if want_color == "green" and not _is_webapp_compatible(url):
                want_color = "normal"
                await callback.answer("⚠️ الرابط لا يدعم الأخضر، تم تعيين عادي", show_alert=True)
            else:
                await callback.answer()
            buttons[idx]["color"] = want_color
            await state.update_data(buttons=buttons)
        else:
            await callback.answer()
        await state.set_state(BroadcastStates.waiting_edit_list)
        icon = _color_icon(want_color)
        if isinstance(callback.message, Message):
            try: await callback.message.edit_reply_markup(reply_markup=None)
            except Exception: pass
            await callback.message.answer(
                f"✅ تم تحديث لون الزر {idx + 1}: {icon}", parse_mode="HTML"
            )
            await _show_edit_list(callback.message, buttons)

    # ══════════════════════════════════════════════════════════════════════════
    # ── إلغاء البث الجاري ────────────────────────────────────────────────────
    # ══════════════════════════════════════════════════════════════════════════

    @dp.callback_query(F.data == "admin_cancel_broadcast")
    async def admin_cancel_broadcast_callback(callback: CallbackQuery):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔ هذا الأمر للمالك فقط", show_alert=True); return
        if not is_broadcast_running():
            await callback.answer("ℹ️ لا يوجد بث جاري.", show_alert=True); return
        stop_broadcast()
        await callback.answer("⏸️ تم إلغاء البث", show_alert=True)
        stats = await get_broadcast_stats()
        admin_text = _build_admin_text(stats, "⚪ لا يوجد بث")
        if isinstance(callback.message, Message):
            try:
                await callback.message.edit_text(admin_text, reply_markup=create_admin_panel(), parse_mode="HTML")
            except Exception:
                pass

    # ── بث الاستطلاع ──────────────────────────────────────────────────────────

    @dp.callback_query(F.data == "admin_broadcast_poll")
    async def admin_broadcast_poll_callback(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔ هذا الأمر للمالك فقط", show_alert=True); return
        await state.set_state(PollBroadcastStates.waiting_question)
        if isinstance(callback.message, Message):
            try:
                await callback.message.edit_text(
                    "📊 <b>بث استطلاع رأي</b>\n\nأرسل <b>سؤال الاستطلاع</b>:",
                    reply_markup=_cancel_keyboard(), parse_mode="HTML"
                )
            except Exception:
                pass
        await callback.answer()

    @dp.message(PollBroadcastStates.waiting_question)
    async def handle_poll_question(message: types.Message, state: FSMContext):
        if not is_owner(message.from_user.id): return
        question = message.text
        if not question or len(question) > 300:
            await message.answer("❌ السؤال يجب أن يكون نصاً لا يتجاوز 300 حرف"); return
        await state.update_data(poll_question=question)
        await state.set_state(PollBroadcastStates.waiting_options)
        await message.answer(
            f"✅ السؤال:\n<blockquote>{question}</blockquote>\n\n"
            "أرسل <b>الخيارات</b> (كل خيار في سطر) — 2 إلى 10 خيارات:",
            reply_markup=_cancel_keyboard(), parse_mode="HTML"
        )

    @dp.message(PollBroadcastStates.waiting_options)
    async def handle_poll_options(message: types.Message, state: FSMContext):
        if not is_owner(message.from_user.id): return
        options_text = message.text
        if not options_text:
            await message.answer("❌ يرجى إرسال الخيارات كنص"); return
        options = [o.strip() for o in options_text.split('\n') if o.strip()]
        if len(options) < 2:
            await message.answer("❌ يجب إرسال خيارين على الأقل"); return
        if len(options) > 10:
            await message.answer("❌ الحد الأقصى 10 خيارات"); return
        for opt in options:
            if len(opt) > 100:
                await message.answer("❌ كل خيار يجب ألا يتجاوز 100 حرف"); return
        data = await state.get_data()
        question = data.get("poll_question", "")
        await state.clear()
        await broadcast_poll_to_all(bot, message, question, options)


# ─── دوال مساعدة ─────────────────────────────────────────────────────────────

async def _do_broadcast(bot, trigger_message: Message, data: dict, reply_markup):
    broadcast_type    = data.get("broadcast_type", "users")
    pin               = data.get("pin", False)
    source_chat_id    = data.get("msg_chat_id")
    source_message_id = data.get("msg_message_id")
    kwargs = dict(
        bot=bot, message=trigger_message, pin=pin,
        reply_markup=reply_markup,
        source_chat_id=source_chat_id,
        source_message_id=source_message_id,
    )
    if broadcast_type == "users":
        await broadcast_to_users(**kwargs)
    elif broadcast_type == "groups":
        await broadcast_to_groups(**kwargs)
    elif broadcast_type == "all":
        await broadcast_to_all(**kwargs)


def _broadcast_type_label(broadcast_type: str, pin: bool) -> str:
    pin_tag = " + تثبيت 📌" if pin else ""
    return {"users": "المستخدمون 👤", "groups": f"المجموعات 👥{pin_tag}", "all": f"الجميع 📢{pin_tag}"}.get(broadcast_type, broadcast_type)


def _build_admin_text(stats: dict, status: str) -> str:
    return (
        f"🔐 <b>لوحة تحكم المالك</b>\n\n"
        f"{E.CHART} <b>الإحصائيات:</b>\n━━━━━━━━━━━━━━━\n"
        f"{E.PERSON} المستخدمين النشطين: <code>{stats['users']}</code>\n"
        f"{E.PEOPLE} المجموعات النشطة: <code>{stats['groups']}</code>\n"
        f"📣 القنوات المرتبطة: <code>{stats.get('channels', 0)}</code>\n"
        f"{E.NO} المحظورين: <code>{stats['blocked']}</code>\n"
        f"📈 الإجمالي: <code>{stats.get('total_users', stats['users'])} مستخدم</code>\n"
        f"━━━━━━━━━━━━━━━\n"
        f"📡 <b>الوصول الفعلي:</b> <code>{stats['total']}</code>\n\n"
        f"حالة البث: {status}\n\nاستخدم الأزرار أدناه للتحكم"
    )
