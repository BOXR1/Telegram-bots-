"""
ملف اللاعب الشخصي — يُعرض عبر كلمة «ملفي» أو «بروفايلي»
يشمل: الرتبة · المستوى · شريط XP · الإحصائيات · الشارات
"""
import html
import logging
import re
import unicodedata

from aiogram import F, types

from SCR.core.xp import (
    get_profile, xp_for_level_start, xp_needed_for_level, RANK_TIERS
)
from SCR.core.achievements import (
    get_user_achievements, ACHIEVEMENTS, TOTAL_ACHIEVEMENTS,
)
from SCR.database.stats import get_user_rank, get_user_seasons_count, get_user_season_history
from SCR.database.pool import get_db_pool
from SCR.utils.helpers import is_group_chat
from SCR.utils.subscription import check_subscription, get_channel_mention
from SCR.keyboards.menus import create_subscription_keyboard
from SCR.utils.emojis import E, strip_custom_emojis

log = logging.getLogger(__name__)

_PROFILE_KW = re.compile(
    r"^(ملفي|بروفايلي|بروفايل|ملف لاعبي|إحصائياتي|احصائياتي)\s*$",
    re.I | re.UNICODE,
)

_SEP = "─" * 24

# أحرف خفية/فراغات زائفة معروفة في تيليجرام
_INVISIBLE = re.compile(
    r"[\u3164\u115F\u1160\uFFA0"        # Hangul fillers
    r"\u200B-\u200F\u2060-\u2064"       # Zero-width
    r"\uFEFF\u00AD\u034F\u061C"         # BOM, soft-hyphen, etc.
    r"\u180E\uFFA0\u00A0\u2000-\u200A"  # various spaces
    r"]"
)


def _clean_name(raw: str | None) -> str:
    """يُنظّف الاسم من الأحرف الخفية ويُعيد اسماً قابلاً للعرض."""
    if not raw:
        return "لاعب"
    cleaned = _INVISIBLE.sub("", raw).strip()
    # تحقق أن هناك حرف مرئي فعلي
    if not cleaned or not re.search(r"\w", cleaned, re.UNICODE):
        return "لاعب"
    return html.escape(cleaned)


# ─── جلب الإجماليات ──────────────────────────────────────────────────────────
async def _get_totals(user_id: int) -> dict:
    try:
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            async with conn.execute(
                "SELECT COALESCE(SUM(played),0), COALESCE(SUM(won),0) "
                "FROM game_stats WHERE user_id = ?",
                (user_id,),
            ) as cur:
                row = await cur.fetchone()
        played = int(row[0]) if row else 0
        won    = int(row[1]) if row else 0
        return {"played": played, "won": won}
    except Exception:
        return {"played": 0, "won": 0}


# ─── اختيار أذكى للشارات القادمة ────────────────────────────────────────────
def _next_achievements(earned_codes: set, profile: dict, totals: dict) -> list[str]:
    """
    يُحدّد الشارات الأقرب للاكتساب بناءً على وضع اللاعب الفعلي.
    يتجاهل الشارات التي يستحقها اللاعب فعلاً (بدون تسجيل).
    """
    level       = profile["level"]
    xp          = profile["xp"]
    streak      = profile["best_streak"]   # نستخدم best_streak للتوقع
    total_wins  = totals["won"]

    candidates: list[tuple[float, str]] = []   # (نسبة التقدم, code)

    for code, meta in ACHIEVEMENTS.items():
        if code in earned_codes:
            continue
        cat = meta["cat"]
        progress = 0.0

        if cat == "مستويات":
            n = int(code.split("_")[1])
            if level >= n:
                progress = 1.0          # يستحقها فعلاً → أعطها أولوية عالية
            else:
                progress = level / n

        elif cat == "انتصارات":
            if code == "first_win":
                n = 1
            else:
                n = int(code.split("_")[1])
            progress = min(total_wins / n, 1.0)

        elif cat == "سلاسل":
            n = int(code.split("_")[1])
            progress = min(streak / n, 1.0)

        elif cat == "مراحل XP":
            n = int(code.split("_")[1])
            progress = min(xp / n, 1.0)

        # تنوع وألعاب محددة — أضف بنسبة 0 (سيُعرض آخراً)
        candidates.append((progress, code))

    # رتّب تنازلياً حسب نسبة التقدم (الأقرب أولاً)
    candidates.sort(key=lambda x: -x[0])
    return [code for _, code in candidates[:3]]


# ─── بناء بطاقة الملف (مضغوطة وأنيقة) ──────────────────────────────────────
async def _build_profile_card(user: types.User) -> str:
    uid  = user.id
    name = _clean_name(user.first_name)

    profile  = await get_profile(uid)
    totals   = await _get_totals(uid)
    rank_row = await get_user_rank(uid)
    achieved = await get_user_achievements(uid)
    seasons  = await get_user_seasons_count(uid)
    season_history = await get_user_season_history(uid) if seasons > 0 else []

    level      = profile["level"]
    xp         = profile["xp"]
    streak     = profile["current_streak"]
    best       = profile["best_streak"]
    rank_emoji = profile["rank_emoji"]
    rank_title = profile["rank_title"]

    # شريط XP
    lvl_start = xp_for_level_start(level)
    lvl_need  = xp_needed_for_level(level)
    xp_in     = xp - lvl_start
    pct       = min(int(xp_in / lvl_need * 100), 100)
    filled    = max(0, min(int(xp_in / lvl_need * 10), 10))
    bar       = "█" * filled + "░" * (10 - filled)
    xp_left   = lvl_need - xp_in

    played    = totals["played"]
    won       = totals["won"]
    win_pct   = round(won / played * 100) if played > 0 else 0
    g_rank    = rank_row["rank"] if rank_row else "—"
    pts       = rank_row["points"] if rank_row else 0

    earned_codes = {a["code"] for a in achieved}
    count        = len(earned_codes)

    # ── بناء قسم المواسم ─────────────────────────────────────────────────────
    seasons_block = ""
    if season_history:
        medals = [E.MEDAL_GOLD, E.MEDAL_SIL, E.MEDAL_BRZ]
        s_lines = []
        for s in season_history:
            rank_icon = medals[s["rank"] - 1] if s["rank"] <= 3 else E.MEDAL
            date = str(s["ended_at"])[:7] if s["ended_at"] else "—"
            s_lines.append(
                f"{E.STAR_GLOW} الموسم {s['number']}  ({date})\n"
                f"{rank_icon} #{s['rank']}  •  {E.TROPHY} {s['wins']}  •  {E.MONEY} {s['points']}"
            )
        seasons_block = (
            f"\n<blockquote>"
            f"{E.CALENDAR2} <b>المواسم ({seasons})</b>\n"
            + "\n\n".join(s_lines)
            + f"</blockquote>"
        )

    return (
        f"{rank_emoji} <b>{name}</b>\n"
        f"\n"
        f"<blockquote>"
        f"{E.GAMEPAD} المستوى: {level} ({rank_title})\n"
        f"{E.STAR} الخبرة: {xp:,} XP\n"
        f"\n"
        f"<code>{bar}</code> {pct}%\n"
        f"{E.RIGHT_ARROW} {xp_left:,} XP للمستوى القادم"
        f"</blockquote>\n"
        f"\n"
        f"<blockquote>"
        f"{E.TROPHY} الانتصارات: {won:,}\n"
        f"{E.DICE} الألعاب: {played:,}\n"
        f"{E.CHART_UP} نسبة الفوز: {win_pct}%"
        f"</blockquote>\n"
        f"\n"
        f"<blockquote>"
        f"{E.MONEY} النقاط: {pts:,}\n"
        f"{E.MEDAL} الترتيب: #{g_rank}"
        f"</blockquote>\n"
        f"\n"
        f"<blockquote>"
        f"{E.FIRE} سلسلة الفوز: {streak}\n"
        f"{E.DIZZY} أفضل سلسلة: {best}"
        f"</blockquote>\n"
        f"\n"
        f"<blockquote>"
        f"{E.MILITARY} الشارات: {count} / {TOTAL_ACHIEVEMENTS}"
        f"</blockquote>"
        + seasons_block
        + f"\n\n<i>━━ استمر باللعب لرفع مستواك وجمع المزيد من الشارات ━━</i>"
    )


# ─── تسجيل الهاندلر ───────────────────────────────────────────────────────────
def register_profile_handlers(dp, bot):
    GROUPS_AND_PRIVATE = F.chat.type.in_({"group", "supergroup", "private"})

    @dp.message(GROUPS_AND_PRIVATE, F.text.regexp(_PROFILE_KW))
    async def profile_handler(msg: types.Message):
        if msg.from_user is None:
            return
        uid = msg.from_user.id
        is_private = not is_group_chat(msg.chat.id, uid)

        if is_private:
            if not await check_subscription(uid):
                await msg.reply(
                    f"{E.LOCK} اشترك في القناة لاستخدام البوت:\n{E.MEGAPHONE} {get_channel_mention()}",
                    reply_markup=create_subscription_keyboard(),
                    parse_mode="HTML",
                )
                return

        try:
            card = await _build_profile_card(msg.from_user)
            await msg.reply(card, parse_mode="HTML")
        except Exception as e:
            log.warning(f"profile_handler error uid={uid}: {e}")
            await msg.reply(f"{E.WARNING} تعذّر تحميل ملفك، حاول مرة أخرى.")

    @dp.callback_query(F.data == "my_profile")
    async def profile_callback(call: types.CallbackQuery):
        if call.from_user is None:
            return
        uid = call.from_user.id
        try:
            card = await _build_profile_card(call.from_user)
            from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
            back_kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="تحديث", style="primary", callback_data="my_profile", icon_custom_emoji_id="6028469998505167677")],
                [InlineKeyboardButton(text="🔙 القائمة الرئيسية", style="danger", callback_data="main_menu")],
            ])
            try:
                await call.message.edit_text(card, parse_mode="HTML", reply_markup=back_kb)
            except Exception as edit_err:
                err_str = str(edit_err)
                if "message is not modified" in err_str.lower():
                    await call.answer("✅ ملفك محدّث بالفعل", show_alert=False)
                    return
                if "DOCUMENT_INVALID" in err_str:
                    # إيموجي مخصص غير صالح — أعد المحاولة بدون tg-emoji
                    try:
                        await call.message.edit_text(strip_custom_emojis(card), parse_mode="HTML", reply_markup=back_kb)
                        return
                    except Exception:
                        pass
                    return
                raise
            await call.answer()
        except Exception as e:
            log.warning(f"profile_callback error uid={uid}: {e}")
            await call.answer("⚠️ تعذّر تحميل ملفك، حاول مرة أخرى.", show_alert=True)  # popup - no HTML

    @dp.callback_query(F.data == "my_seasons")
    async def seasons_callback(call: types.CallbackQuery):
        if call.from_user is None:
            return
        uid = call.from_user.id
        try:
            history = await get_user_season_history(uid)
            name = _clean_name(call.from_user.first_name)

            if not history:
                text = f"{E.CALENDAR2} <b>{name}</b>\n\n<i>لم تشارك في أي موسم بعد.</i>"
            else:
                lines = [f"{E.CALENDAR2} <b>مواسم {name}</b>\n"]
                medals = [E.MEDAL_GOLD, E.MEDAL_SIL, E.MEDAL_BRZ]
                for s in history:
                    num     = s["number"]
                    wins    = s["wins"]
                    points  = s["points"]
                    rank    = s["rank"]
                    date    = str(s["ended_at"])[:10] if s["ended_at"] else "—"
                    top_ico = medals[rank - 1] if rank <= 3 else E.MEDAL
                    lines.append(
                        f"<blockquote>"
                        f"{E.STAR_GLOW} <b>الموسم {num}</b>  —  {date}\n"
                        f"{top_ico} المركز: #{rank}\n"
                        f"{E.TROPHY} الانتصارات: {wins}  •  {E.MONEY} النقاط: {points}"
                        f"</blockquote>"
                    )
                text = "\n".join(lines)

            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔙 ملفي", callback_data="my_profile", style="danger")],
            ])
            try:
                await call.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
            except Exception as edit_err:
                if "message is not modified" not in str(edit_err).lower():
                    raise
            await call.answer()
        except Exception as e:
            log.warning(f"seasons_callback error uid={uid}: {e}")
            await call.answer("⚠️ تعذّر تحميل المواسم.", show_alert=True)
