"""
معالجات إعدادات التحميل — لوحة تحكم الإدارة
"""

from aiogram import F
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

import SCR.download_settings as dl_cfg
from SCR.utils.helpers import is_owner
from SCR.utils.emojis import E


def _dl_keyboard() -> InlineKeyboardMarkup:
    s = dl_cfg.all_settings()

    def sw(key: str) -> str:
        return "✅" if s.get(key, True) else "❌"

    def btn_toggle(label: str, key: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(
            text=f"{sw(key)} {label}",
            callback_data=f"dl_toggle:{key}",
        )

    rows = [
        [
            InlineKeyboardButton(text="✅ تفعيل الكل",  callback_data="dl_all_on"),
            InlineKeyboardButton(text="❌ تعطيل الكل", callback_data="dl_all_off"),
        ],
        [InlineKeyboardButton(text="─────────────────", callback_data="dl_noop", style="danger")],
        [btn_toggle("⬇️ التحميل بالكامل", "all")],
        [InlineKeyboardButton(text="─────────────────", callback_data="dl_noop", style="danger")],
        [btn_toggle("▶️ يوتيوب", "youtube")],
        [
            btn_toggle("🎬 فيديو يوتيوب", "youtube_video"),
            btn_toggle("🎵 صوت يوتيوب", "youtube_audio"),
        ],
        [InlineKeyboardButton(text="─────────────────", callback_data="dl_noop", style="danger")],
        [btn_toggle("🎵 تيك توك (كل)", "tiktok")],
        [
            btn_toggle("📹 فيديو تيك توك", "tiktok_video"),
            btn_toggle("🖼 ألبوم تيك توك", "tiktok_album"),
        ],
        [InlineKeyboardButton(text="─────────────────", callback_data="dl_noop", style="danger")],
        [
            btn_toggle("📸 انستغرام", "instagram"),
            btn_toggle("🐦 تويتر/X",  "twitter"),
        ],
        [
            btn_toggle("👤 فيسبوك", "facebook"),
            btn_toggle("🔴 ريديت", "reddit"),
        ],
        [btn_toggle("🌐 منصات أخرى", "other")],
        [InlineKeyboardButton(text="─────────────────", callback_data="dl_noop", style="danger")],
        [InlineKeyboardButton(text="🔙 العودة للوحة التحكم", callback_data="admin_back", style="danger")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _dl_text() -> str:
    s = dl_cfg.all_settings()

    def ico(k: str) -> str:
        return "🟢" if s.get(k, True) else "🔴"

    def stat(k: str) -> str:
        return "مفعّل ✅" if s.get(k, True) else "معطّل ❌"

    return (
        "⬇️ <b>إعدادات التحميل</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        f"{ico('all')} <b>التحميل بالكامل:</b> {stat('all')}\n\n"
        f"<b>▶️ يوتيوب</b>  {ico('youtube')}\n"
        f"   ├ 🎬 فيديو: {stat('youtube_video')}\n"
        f"   └ {E.MUSIC} صوت: {stat('youtube_audio')}\n\n"
        f"<b>{E.MUSIC} تيك توك</b>  {ico('tiktok')}\n"
        f"   ├ 📹 فيديو:      {stat('tiktok_video')}\n"
        f"   └ 🖼 ألبوم صور: {stat('tiktok_album')}\n\n"
        f"<b>📸 انستغرام:</b> {stat('instagram')}\n"
        f"<b>🐦 تويتر/X:</b>  {stat('twitter')}\n"
        f"<b>{E.PERSON} فيسبوك:</b>  {stat('facebook')}\n"
        f"<b>🔴 ريديت:</b>  {stat('reddit')}\n"
        f"<b>🌐 منصات أخرى:</b>  {stat('other')}\n\n"
        "اضغط أي زر للتبديل بين التفعيل والتعطيل 👇"
    )


def register_settings_handlers(dp, bot):

    @dp.callback_query(F.data == "dl_settings")
    async def dl_settings_show(call: CallbackQuery):
        if not is_owner(call.from_user.id):
            await call.answer("⛔ للمالك فقط", show_alert=True)
            return
        try:
            await call.message.edit_text(
                _dl_text(), reply_markup=_dl_keyboard(), parse_mode="HTML"
            )
        except Exception:
            pass
        await call.answer()

    @dp.callback_query(F.data.startswith("dl_toggle:"))
    async def dl_toggle(call: CallbackQuery):
        if not is_owner(call.from_user.id):
            await call.answer("⛔ للمالك فقط", show_alert=True)
            return
        key = call.data[len("dl_toggle:"):]
        new = dl_cfg.toggle(key)
        word = "مفعّل ✅" if new else "معطّل ❌"
        await call.answer(f"تم التغيير: {word}", show_alert=False)
        try:
            await call.message.edit_text(
                _dl_text(), reply_markup=_dl_keyboard(), parse_mode="HTML"
            )
        except Exception:
            pass

    @dp.callback_query(F.data == "dl_all_on")
    async def dl_all_on(call: CallbackQuery):
        if not is_owner(call.from_user.id):
            await call.answer("⛔ للمالك فقط", show_alert=True)
            return
        dl_cfg.enable_all()
        await call.answer("✅ تم تفعيل جميع خدمات التحميل")
        try:
            await call.message.edit_text(
                _dl_text(), reply_markup=_dl_keyboard(), parse_mode="HTML"
            )
        except Exception:
            pass

    @dp.callback_query(F.data == "dl_all_off")
    async def dl_all_off(call: CallbackQuery):
        if not is_owner(call.from_user.id):
            await call.answer("⛔ للمالك فقط", show_alert=True)
            return
        dl_cfg.disable_all()
        await call.answer("❌ تم تعطيل جميع خدمات التحميل")
        try:
            await call.message.edit_text(
                _dl_text(), reply_markup=_dl_keyboard(), parse_mode="HTML"
            )
        except Exception:
            pass

    @dp.callback_query(F.data == "dl_noop")
    async def dl_noop(call: CallbackQuery):
        await call.answer()
