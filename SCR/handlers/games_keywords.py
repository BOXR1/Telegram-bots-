"""
كشف الكلمات المفتاحية وتشغيل الميزات المقابلة:
  - العاب / الاعاب / ألعاب / الألعاب  ← القائمة الرئيسية
  - ابدأ                               ← القائمة الرئيسية
  - مساعدة                             ← قائمة المساعدة
  - لوحة الترتيب                       ← لوحة الترتيب
  (جميع الحالات تعمل في المجموعات والخاص، والقناة تحصل على زر الفيديو)
"""
import re
import html
import logging

from aiogram import F, types
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from SCR.keyboards.menus import create_main_menu, create_help_menu
from SCR.database import get_user_channels as _get_user_channels


async def _user_has_channel(user_id: int) -> bool:
    try:
        return bool(await _get_user_channels(user_id))
    except Exception:
        return False
from SCR.utils.helpers import create_user_mention, is_group_chat
from SCR.utils.subscription import check_subscription, get_channel_mention
from SCR.keyboards.menus import create_subscription_keyboard
from SCR.database import get_leaderboard_with_user_rank
from SCR.handlers.donate import get_donor_ids
from SCR.utils.emojis import E

log = logging.getLogger(__name__)

# ─── أنماط الكلمات المُشغِّلة ─────────────────────────────────────────────────
_GAMES_KW = re.compile(
    r"^(العاب|الاعاب|ألعاب|الألعاب)\s*$",
    re.I | re.UNICODE,
)

_START_KW = re.compile(
    r"^(ابدأ|ابدا|ابداء)\s*$",
    re.I | re.UNICODE,
)

_HELP_KW = re.compile(
    r"^(مساعدة|مساعده|هيلب|مساعد)\s*$",
    re.I | re.UNICODE,
)

_LEADERBOARD_KW = re.compile(
    r"^(لوحة الترتيب|لوحه الترتيب|الترتيب|ترتيب|المتصدرين|متصدرين)\s*$",
    re.I | re.UNICODE,
)

# ─── مساعدة مشتركة: فحص اشتراك في الخاص ─────────────────────────────────────
async def _check_sub_private(msg: types.Message, user_id: int, is_private: bool) -> bool:
    """يُعيد True إذا يمكن المتابعة، False إذا أُرسل تحذير الاشتراك."""
    if is_private:
        if not await check_subscription(user_id):
            await msg.reply(
                f"{E.LOCK} اشترك في القناة لاستخدام البوت:\n{E.MEGAPHONE} {get_channel_mention()}",
                reply_markup=create_subscription_keyboard(),
                parse_mode="HTML"
            )
            return False
    return True

# ─── بناء نص لوحة الترتيب ────────────────────────────────────────────────────
async def _leaderboard_text(user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    top_leaderboard, user_rank_data, reset_text = await get_leaderboard_with_user_rank(user_id)
    donor_ids = await get_donor_ids()
    rank_value = user_rank_data.get('rank', 'غير معروف') if user_rank_data else 'غير معروف'

    text = f"{E.TROPHY} <b>أفضل 10 لاعبين</b>\n\n<blockquote>"
    if not top_leaderboard:
        text += "لا توجد بيانات حالياً"
    else:
        for i, user in enumerate(top_leaderboard[:10], 1):
            medal = E.MEDAL_GOLD if i == 1 else E.MEDAL_SIL if i == 2 else E.MEDAL_BRZ if i == 3 else E.PERSON
            safe_name = html.escape(user.get('name') or 'مستخدم')
            badge = " ⭐" if user.get('user_id') in donor_ids else ""
            text += f"{medal} <b>{i}. {safe_name}{badge}</b>\n"
            text += f"   └── {E.DIAMOND} {user['points']} نقطة | {E.TROPHY} {user['wins']} فوز\n\n"
    text += "</blockquote>\n"
    text += "━━━━━━━━━━━━━━━\n"
    text += f"{E.PIN} <b>ترتيبك:</b> <code>#{rank_value}</code>\n"
    try:
        reset_info = reset_text.split(': ', 1)[1] if ': ' in reset_text else reset_text
    except Exception:
        reset_info = reset_text
    text += f"{E.CLOCK1} <b>تصفير النقاط:</b> <code>بعد {reset_info}</code>\n"
    text += "━━━━━━━━━━━━━━━\n\n"
    text += f"{E.ZAP} <i>يتم تحديث القائمة بشكل فوري عند كل فوز</i>"

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 إحصائياتي", callback_data="my_stats", style="primary")],
        [InlineKeyboardButton(text="🔙 العودة للقائمة", callback_data="main_menu", style="danger")]
    ])
    return text, keyboard


def register_games_keywords_handlers(dp, bot):

    GROUPS_AND_PRIVATE = F.chat.type.in_({"group", "supergroup", "private"})

    # ══════════════════════════════════════════════════════════════════════════
    # 🎮 القائمة الرئيسية — العاب / الاعاب / ألعاب / الألعاب
    # ══════════════════════════════════════════════════════════════════════════
    @dp.message(GROUPS_AND_PRIVATE, F.text.regexp(_GAMES_KW))
    async def games_keyword_handler(msg: types.Message):
        if msg.from_user is None:
            return
        user_id = msg.from_user.id
        is_private = not is_group_chat(msg.chat.id, user_id)
        if not await _check_sub_private(msg, user_id, is_private):
            return
        user_mention = create_user_mention(msg.from_user.first_name, user_id)
        welcome_text = (
            f"أهلاً {user_mention} {E.WAVE}\n\n"
            f"{E.GAMEPAD} <b>بوت الألعاب</b>\n\n"
            f"{E.DOT} <b>28 لعبة</b> فردية وجماعية\n"
            f"{E.DOT} نافس أصدقاءك وتصدّر لوحة الترتيب\n"
            f"{E.DOT} العب، تعلّم، واستمتع بلا حدود\n\n"
            f"اختر ما يعجبك من القائمة {E.POINT_DOWN}"
        )
        has_ch = await _user_has_channel(user_id) if is_private else False
        await msg.reply(welcome_text, reply_markup=create_main_menu(is_private, has_channel=has_ch), parse_mode="HTML")

    # ══════════════════════════════════════════════════════════════════════════
    # 🏠 القائمة الرئيسية — ابدأ
    # ══════════════════════════════════════════════════════════════════════════
    @dp.message(GROUPS_AND_PRIVATE, F.text.regexp(_START_KW))
    async def start_keyword_handler(msg: types.Message):
        if msg.from_user is None:
            return
        user_id = msg.from_user.id
        is_private = not is_group_chat(msg.chat.id, user_id)
        if not await _check_sub_private(msg, user_id, is_private):
            return
        user_mention = create_user_mention(msg.from_user.first_name, user_id)
        welcome_text = (
            f"أهلاً {user_mention} {E.WAVE}\n\n"
            f"{E.GAMEPAD} <b>بوت الألعاب</b>\n\n"
            f"{E.DOT} <b>28 لعبة</b> فردية وجماعية\n"
            f"{E.DOT} نافس أصدقاءك وتصدّر لوحة الترتيب\n"
            f"{E.DOT} العب، تعلّم، واستمتع بلا حدود\n\n"
            f"اختر ما يعجبك من القائمة {E.POINT_DOWN}"
        )
        has_ch = await _user_has_channel(user_id) if is_private else False
        await msg.reply(welcome_text, reply_markup=create_main_menu(is_private, has_channel=has_ch), parse_mode="HTML")

    # ══════════════════════════════════════════════════════════════════════════
    # ❓ قائمة المساعدة — مساعدة
    # ══════════════════════════════════════════════════════════════════════════
    @dp.message(GROUPS_AND_PRIVATE, F.text.regexp(_HELP_KW))
    async def help_keyword_handler(msg: types.Message):
        if msg.from_user is None:
            return
        user_id = msg.from_user.id
        is_private = not is_group_chat(msg.chat.id, user_id)
        if not await _check_sub_private(msg, user_id, is_private):
            return
        help_text = (
            f"{E.INFO} <b>كيف تستخدم البوت</b>\n\n"
            "• اختر لعبة من القائمة وابدأ فوراً\n"
            "• أضف البوت إلى مجموعتك للعب مع أصدقائك\n"
            "• اجمع النقاط للصعود في لوحة الترتيب\n\n"
            "اضغط «الأوامر والتحكم» لعرض كل الأوامر"
        )
        await msg.reply(help_text, reply_markup=create_help_menu(), parse_mode="HTML")

    # ══════════════════════════════════════════════════════════════════════════
    # 🏆 لوحة الترتيب — لوحة الترتيب / الترتيب / المتصدرين
    # ══════════════════════════════════════════════════════════════════════════
    @dp.message(GROUPS_AND_PRIVATE, F.text.regexp(_LEADERBOARD_KW))
    async def leaderboard_keyword_handler(msg: types.Message):
        if msg.from_user is None:
            return
        user_id = msg.from_user.id
        is_private = not is_group_chat(msg.chat.id, user_id)
        if not await _check_sub_private(msg, user_id, is_private):
            return
        try:
            text, keyboard = await _leaderboard_text(user_id)
            await msg.reply(text, reply_markup=keyboard, parse_mode="HTML")
        except Exception as e:
            log.warning(f"leaderboard_keyword_handler error: {e}")
            await msg.reply(f"{E.WARNING} تعذّر تحميل لوحة الترتيب، حاول مرة أخرى.")

