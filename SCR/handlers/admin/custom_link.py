"""
🔗 تخصيص رابط صارحني — لوحة تحكم المالك
يتيح للمالك تغيير الرابط المخصص لأي مستخدم.
"""

import html
import logging
import re

from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
)

from SCR.utils.helpers import is_owner
from SCR.games.confession.game import (
    get_confession_box_by_owner,
    get_confession_box_by_username,
    set_custom_public_code,
    get_confession_box_link,
    get_or_create_confession_box,
)
from SCR.games.common import get_bot_username
from SCR.database import get_db_pool

logger = logging.getLogger(__name__)

_CODE_RE = re.compile(r'^[A-Za-z0-9_-]{1,50}$')


class CustomLinkStates(StatesGroup):
    waiting_for_user = State()
    waiting_for_code = State()


def _back_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ إلغاء", callback_data="custom_link_cancel", style="danger")]
    ])


def _confirm_kb(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ تأكيد التغيير", callback_data=f"custom_link_confirm_{user_id}")],
        [InlineKeyboardButton(text="❌ إلغاء", callback_data="custom_link_cancel", style="danger")],
    ])


async def _resolve_user(text: str) -> dict | None:
    """
    يحاول إيجاد المستخدم بـ ID أو @username.
    يُعيد dict فيه user_id, first_name, username, public_code أو None.
    """
    text = text.strip()
    pool = await get_db_pool()

    # ── بحث بالـ ID رقمياً ────────────────────────
    if text.lstrip("-").isdigit():
        uid = int(text)
        async with pool.write_connection() as conn:
            cur = await conn.execute(
                'SELECT user_id, first_name, username FROM users WHERE user_id = ?', (uid,)
            )
            row = await cur.fetchone()
        if row:
            box = await get_confession_box_by_owner(row[0])
            return {
                "user_id": row[0],
                "first_name": row[1] or "بدون اسم",
                "username": row[2],
                "public_code": box["public_code"] if box else None,
            }
        return None

    # ── بحث بالـ username ──────────────────────────
    clean = text.lstrip("@").lower()
    async with pool.write_connection() as conn:
        cur = await conn.execute(
            'SELECT user_id, first_name, username FROM users WHERE LOWER(username) = ?', (clean,)
        )
        row = await cur.fetchone()
    if row:
        box = await get_confession_box_by_owner(row[0])
        return {
            "user_id": row[0],
            "first_name": row[1] or "بدون اسم",
            "username": row[2],
            "public_code": box["public_code"] if box else None,
        }

    # ── بحث في جدول confession_boxes مباشرةً ──────
    box = await get_confession_box_by_username(clean)
    if box:
        return {
            "user_id": box["owner_user_id"],
            "first_name": box["owner_first_name"] or "بدون اسم",
            "username": box["owner_username"],
            "public_code": box["public_code"],
        }

    return None


def register_custom_link_handlers(dp, bot):

    # ── فتح لوحة التخصيص ──────────────────────────
    @dp.callback_query(F.data == "admin_custom_link")
    async def custom_link_panel(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔ هذا الأمر للمالك فقط", show_alert=True)
            return
        await state.clear()
        await state.set_state(CustomLinkStates.waiting_for_user)
        text = (
            '<tg-emoji emoji-id="5271604874419647061">🔗</tg-emoji> <b>تخصيص رابط صارحني</b>\n'
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "أرسل <b>ID</b> المستخدم أو <b>@يوزره</b>\n\n"
            "<i>مثال: 123456789 أو @ahmed</i>"
        )
        try:
            await callback.message.edit_text(text, reply_markup=_back_kb(), parse_mode="HTML")
        except Exception:
            await callback.message.answer(text, reply_markup=_back_kb(), parse_mode="HTML")
        await callback.answer()

    # ── استقبال المستخدم ──────────────────────────
    @dp.message(CustomLinkStates.waiting_for_user)
    async def receive_user(message: Message, state: FSMContext):
        if not is_owner(message.from_user.id):
            return
        inp = (message.text or "").strip()
        if inp.lower() in ("/cancel", "إلغاء"):
            await state.clear()
            await message.answer("✅ تم الإلغاء")
            return

        user = await _resolve_user(inp)
        if not user:
            await message.answer(
                "⚠️ لم أجد هذا المستخدم في قاعدة البيانات.\n\n"
                "تأكد من صحة الـ ID أو اليوزر وأن المستخدم سبق واستخدم البوت.",
                reply_markup=_back_kb(),
                parse_mode="HTML",
            )
            return

        # إذا لم يكن عنده صندوق ننشئ له واحداً
        if not user["public_code"]:
            box = await get_or_create_confession_box(
                user["user_id"], user["username"], user["first_name"]
            )
            user["public_code"] = box["public_code"]

        bot_username = await get_bot_username()
        current_link = get_confession_box_link(bot_username, user["public_code"])
        uname_display = f"@{user['username']}" if user["username"] else "بدون يوزر"

        await state.update_data(
            target_user_id=user["user_id"],
            target_name=user["first_name"],
            target_username=uname_display,
            old_code=user["public_code"],
        )
        await state.set_state(CustomLinkStates.waiting_for_code)

        await message.answer(
            f"👤 <b>{html.escape(user['first_name'])}</b>  ({html.escape(uname_display)})\n"
            f"🆔 <code>{user['user_id']}</code>\n"
            f'<tg-emoji emoji-id="5271604874419647061">🔗</tg-emoji> الرابط الحالي:\n<code>{html.escape(current_link)}</code>\n\n'
            "━━━━━━━━━━━━━━━━━━━━\n"
            "✏️ أرسل الاسم المخصص الجديد للرابط:",
            reply_markup=_back_kb(),
            parse_mode="HTML",
        )

    # ── استقبال الرابط المخصص ─────────────────────
    @dp.message(CustomLinkStates.waiting_for_code)
    async def receive_code(message: Message, state: FSMContext):
        if not is_owner(message.from_user.id):
            return
        code = (message.text or "").strip()
        if code.lower() in ("/cancel", "إلغاء"):
            await state.clear()
            await message.answer("✅ تم الإلغاء")
            return

        # ── التحقق من الصيغة ──
        if not _CODE_RE.match(code):
            await message.answer(
                "⚠️ <b>الاسم غير صالح!</b>\n\n"
                "تيليغرام يدعم في الروابط فقط:\n"
                "• أحرف إنجليزية <code>a-z A-Z</code>\n"
                "• أرقام <code>0-9</code>\n"
                "• شرطة سفلية <code>_</code> أو عادية <code>-</code>\n\n"
                "الأحرف العربية لا تعمل في روابط تيليغرام.",
                parse_mode="HTML",
            )
            return

        data = await state.get_data()
        target_id = data["target_user_id"]
        target_name = data["target_name"]
        target_uname = data["target_username"]
        old_code = data["old_code"]

        # ── التطبيق ──
        result = await set_custom_public_code(target_id, code)

        if not result["ok"]:
            if result["reason"] == "already_taken":
                await message.answer(
                    f"❌ <b>الرابط <code>{html.escape(code)}</code> مستخدم بالفعل!</b>\n\n"
                    "جرّب اسماً آخر.",
                    parse_mode="HTML",
                )
                return
            else:
                await message.answer(
                    "❌ حدث خطأ غير متوقع. حاول مجدداً.",
                    parse_mode="HTML",
                )
                await state.clear()
                return

        bot_username = await get_bot_username()
        new_link = get_confession_box_link(bot_username, code)
        old_link = get_confession_box_link(bot_username, old_code)

        await state.clear()

        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="تخصيص رابط آخر", callback_data="admin_custom_link", icon_custom_emoji_id="5271604874419647061")],
            [InlineKeyboardButton(text="🔙 العودة للوحة التحكم", callback_data="admin_back", style="danger")],
        ])

        await message.answer(
            "✅ <b>تم تغيير الرابط بنجاح!</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            f"👤 <b>{html.escape(target_name)}</b>  ({html.escape(target_uname)})\n"
            f"🆔 <code>{target_id}</code>\n\n"
            f"🔴 القديم:\n<code>{html.escape(old_link)}</code>\n\n"
            f"🟢 الجديد:\n<code>{html.escape(new_link)}</code>",
            reply_markup=kb,
            parse_mode="HTML",
        )
        logger.info(f"[CustomLink] المالك غيّر رابط {target_id} من {old_code} إلى {code}")

    # ── إلغاء العملية ─────────────────────────────
    @dp.callback_query(F.data == "custom_link_cancel")
    async def custom_link_cancel(callback: CallbackQuery, state: FSMContext):
        if not is_owner(callback.from_user.id):
            await callback.answer("⛔", show_alert=True)
            return
        await state.clear()
        from SCR.services.broadcast import get_broadcast_stats
        from SCR.handlers.admin import _build_admin_text
        from SCR.keyboards.menus import create_admin_panel
        stats = await get_broadcast_stats()
        status = "🟢 يوجد بث جاري" if stats["is_running"] else "⚪ لا يوجد بث"
        try:
            await callback.message.edit_text(
                _build_admin_text(stats, status),
                reply_markup=create_admin_panel(),
                parse_mode="HTML",
            )
        except Exception:
            pass
        await callback.answer("✅ تم الإلغاء")
