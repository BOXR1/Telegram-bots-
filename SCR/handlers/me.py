"""أمر /me: ملف اللاعب الشخصي مع XP والإنجازات وآخر الألعاب."""
import html
import logging

from aiogram import F
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton

from SCR.core.xp import get_profile, get_xp_leaderboard
from SCR.core.achievements import get_user_achievements
from SCR.core.recent_sessions import get_recent
from SCR.utils.helpers import get_game_name_arabic
from SCR.utils.emojis import E

logger = logging.getLogger(__name__)


def _game_label(g: str) -> str:
    """يُعيد اسم اللعبة بالعربي مع الإيموجي."""
    return get_game_name_arabic(g)


def register_me_handlers(dp, bot):

    @dp.message(F.text.regexp(r"^/(me|profile|انا|أنا|ملفي)(@\w+)?$"))
    async def me_cmd(message: Message):
        if message.from_user is None:
            return
        uid = message.from_user.id
        name = html.escape(message.from_user.first_name or "لاعب")

        prof = await get_profile(uid)
        achs = await get_user_achievements(uid)
        recent = await get_recent(uid, limit=5)

        next_in = prof["next_level_in"]
        cur_level_total = next_in + prof["xp"] - sum(
            (i + 1) * 100 for i in range(prof["level"])
        )
        progress = max(0, min(10, int(((prof["xp"] - sum((i + 1) * 100 for i in range(prof["level"] - 1))) / (prof["level"] * 100)) * 10)))
        bar = "▰" * progress + "▱" * (10 - progress)

        ach_text = ""
        if achs:
            ach_text = "\n\n{medal} <b>الإنجازات ({{n}}):</b>\n".format(medal=E.MEDAL, n=len(achs)).format(n=len(achs))
            ach_text += "  ".join(a["emoji"] for a in achs[:15])
        else:
            ach_text = f"\n\n{E.MEDAL} <i>لا إنجازات بعد — العب لتحصل عليها</i>"

        recent_text = ""
        if recent:
            recent_text = f"\n\n{E.GAMEPAD} <b>آخر الألعاب:</b>\n"
            for r in recent:
                mark = E.CHECK if r["won"] else "▫️"
                recent_text += f"  {mark} {_game_label(r['game_type'])}\n"

        text = (
            f"{E.PERSON} <b>{name}</b>\n\n"
            f"{E.STAR} المستوى: <b>{prof['level']}</b>\n"
            f"{E.TARGET} نقاط الخبرة: <b>{prof['xp']:,}</b>\n"
            f"<code>{bar}</code> ({prof['next_level_in']} للمستوى التالي)\n\n"
            f"{E.FIRE} السلسلة الحالية: <b>{prof['current_streak']}</b>\n"
            f"{E.VOLCANO} أعلى سلسلة: <b>{prof['best_streak']}</b>"
            f"{ach_text}"
            f"{recent_text}"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🏆 لوحة الترتيب", callback_data="leaderboard_menu", style="primary")],
            [InlineKeyboardButton(text="🏠 القائمة الرئيسية", callback_data="main_menu", style="danger")],
        ])
        await message.reply(text, reply_markup=kb, parse_mode="HTML")

    @dp.message(F.text.regexp(r"^/(top|toplevel|الترتيب|ترتيب)(@\w+)?$"))
    async def top_cmd(message: Message):
        if message.from_user is None:
            return
        rows = await get_xp_leaderboard(limit=10)
        if not rows:
            await message.reply(f"{E.CHART} لا توجد بيانات بعد")
            return
        lines = [f"{E.TROPHY} <b>أفضل 10 لاعبين (XP)</b>\n"]
        medals = [E.MEDAL_GOLD, E.MEDAL_SIL, E.MEDAL_BRZ] + [E.SMALL_DIAMOND] * 7
        for i, (uid, fname, xp, lvl) in enumerate(rows):
            nm = html.escape((fname or "لاعب")[:20])
            lines.append(f"{medals[i]} <b>{nm}</b> — مستوى {lvl} · {xp:,} XP")
        await message.reply("\n".join(lines), parse_mode="HTML")
