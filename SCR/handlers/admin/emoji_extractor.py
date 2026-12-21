"""
استخراج ID الإيموجيات والملصقات البريميوم — لوحة تحكم الإدارة
أرسل أي إيموجي بريميوم أو ملصق وسيعطيك الـ ID الجاهز للنسخ
"""

from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from SCR.utils.helpers import is_owner


class EmojiExtractorStates(StatesGroup):
    waiting_for_emoji = State()


def _back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔙 العودة للوحة التحكم", callback_data="admin_back", style="danger")]
    ])


def _result_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔍 استخراج آخر", callback_data="admin_emoji_extractor")],
        [InlineKeyboardButton(text="🔙 العودة للوحة التحكم", callback_data="admin_back", style="danger")],
    ])


def register_emoji_extractor_handlers(dp, bot):

    @dp.callback_query(F.data == "admin_emoji_extractor")
    async def emoji_extractor_start(callback: CallbackQuery, state: FSMContext):
        if callback.from_user is None or not is_owner(callback.from_user.id):
            await callback.answer("⛔ هذا الأمر للمالك فقط", show_alert=True)
            return

        await state.set_state(EmojiExtractorStates.waiting_for_emoji)

        text = (
            "🎨 <b>استخراج ID الإيموجي أو الملصق البريميوم</b>\n\n"
            "أرسل لي الآن:\n"
            "• <b>إيموجي بريميوم</b> متحرك من لوحة المفاتيح\n"
            "• <b>ملصق</b> (sticker) عادي أو بريميوم\n\n"
            "⚡ سأعطيك الـ ID فوراً جاهزاً للنسخ"
        )

        if isinstance(callback.message, Message):
            try:
                await callback.message.edit_text(text, reply_markup=_back_keyboard(), parse_mode="HTML")
            except Exception:
                await callback.message.answer(text, reply_markup=_back_keyboard(), parse_mode="HTML")
        await callback.answer()

    @dp.message(EmojiExtractorStates.waiting_for_emoji)
    async def emoji_extractor_receive(message: Message, state: FSMContext):
        if message.from_user is None or not is_owner(message.from_user.id):
            return

        results = []

        # ── ملصق (sticker) ────────────────────────────────────────────
        if message.sticker:
            s = message.sticker
            lines = [
                "🎴 <b>ملصق</b>",
                f"• <b>file_id:</b>\n<code>{s.file_id}</code>",
                f"• <b>file_unique_id:</b>\n<code>{s.file_unique_id}</code>",
            ]
            if s.custom_emoji_id:
                lines.append(f"• <b>custom_emoji_id:</b>\n<code>{s.custom_emoji_id}</code>")
            if s.set_name:
                lines.append(f"• <b>الباقة:</b> <code>{s.set_name}</code>")
            premium_tag = "✅ بريميوم متحرك" if s.is_video else ("✅ بريميوم" if s.premium_animation else "🔹 عادي")
            lines.append(f"• <b>النوع:</b> {premium_tag}")
            results.append("\n".join(lines))

        # ── إيموجيات بريميوم في نص الرسالة ───────────────────────────
        if message.entities:
            emoji_ids = []
            for entity in message.entities:
                if entity.type == "custom_emoji" and entity.custom_emoji_id:
                    if entity.custom_emoji_id not in emoji_ids:
                        emoji_ids.append(entity.custom_emoji_id)

            for eid in emoji_ids:
                results.append(
                    f"✨ <b>إيموجي بريميوم</b>\n"
                    f"• <b>custom_emoji_id:</b>\n<code>{eid}</code>"
                )

        # ── إيموجيات في caption ───────────────────────────────────────
        if message.caption_entities:
            for entity in message.caption_entities:
                if entity.type == "custom_emoji" and entity.custom_emoji_id:
                    results.append(
                        f"✨ <b>إيموجي بريميوم (في الوصف)</b>\n"
                        f"• <b>custom_emoji_id:</b>\n<code>{entity.custom_emoji_id}</code>"
                    )

        await state.clear()

        if not results:
            text = (
                "⚠️ <b>لم أجد إيموجي بريميوم أو ملصق</b>\n\n"
                "تأكد أنك ترسل:\n"
                "• إيموجي بريميوم متحرك (من باقة Telegram Premium)\n"
                "• أو ملصق (sticker)\n\n"
                "<i>الإيموجيات العادية مثل 😊 لا تملك custom_emoji_id</i>"
            )
        else:
            body = "\n\n──────────────\n\n".join(results)
            text = (
                f"✅ <b>تم الاستخراج بنجاح</b>\n\n"
                f"{body}\n\n"
                f"──────────────\n"
                f"💡 <i>انسخ الـ ID وضعه في ملف pe.py أو أينما تحتاجه</i>"
            )

        await message.answer(text, reply_markup=_result_keyboard(), parse_mode="HTML")
