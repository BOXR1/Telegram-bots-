"""
كلمة "المطور" أو "مطور" — تُظهر صورة المالك مع spoiler تيليجرام وزر بروفايل ديناميكي
"""
import logging
import re

from aiogram import F, types
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from SCR.config import OWNER_ID

log = logging.getLogger(__name__)

# ─── الكلمة المُشغِّلة ────────────────────────────────────────────────────────
_DEV_KW = re.compile(
    r"^(المطور|مطور)\s*$",
    re.I | re.UNICODE,
)

# إيمجي البريميو الخاص بالمالك
OWNER_EMOJI_ID = "5388790256772331442"


def register_developer_handlers(dp, bot):

    @dp.message(F.text.regexp(_DEV_KW))
    async def developer_keyword(message: types.Message):

        # ── جلب اسم المالك ديناميكياً من تيليجرام ───────────────────────────
        try:
            owner = await bot.get_chat(OWNER_ID)
            owner_name = owner.full_name or "المالك"
        except Exception as e:
            log.warning(f"[Developer] فشل جلب بيانات المالك: {e}")
            owner_name = "المالك"

        # ── الزر باسم المالك الحقيقي ─────────────────────────────────────────
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="Dev",
                        url=f"tg://user?id={OWNER_ID}",
                    )
                ]
            ]
        )

        # ── النص: النص القديم مع إيمجي بريميو في نهاية كل سطر ──────────────
        caption = (
            f"<blockquote>"
            f'تم صناعة البوت بكل حب لكم <tg-emoji emoji-id="{OWNER_EMOJI_ID}">⭐</tg-emoji>'
            f"</blockquote>"
        )

        # ── إرسال صورة المالك بتشويش تيليجرام الأصلي (Spoiler) ──────────────
        try:
            photos = await bot.get_user_profile_photos(OWNER_ID, limit=1)
            if photos.photos:
                file_id = photos.photos[0][-1].file_id
                await message.answer_photo(
                    photo=file_id,
                    caption=caption,
                    reply_markup=kb,
                    parse_mode="HTML",
                    has_spoiler=True,   # ← هذا هو تشويش تيليجرام الأصلي
                )
                return
        except Exception as e:
            log.warning(f"[Developer] فشل جلب صورة المالك: {e}")

        # ── fallback إذا لا توجد صورة: نص فقط ───────────────────────────────
        await message.answer(
            caption,
            reply_markup=kb,
            parse_mode="HTML",
        )
