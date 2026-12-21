"""
🎡 معالجات روليت القناة المتكامل
— نشر، ضبط، اشتراك إجباري، سحب تلقائي، سجل
"""
import html
import logging
import random
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery, Message,
    InlineKeyboardMarkup, InlineKeyboardButton,
)

from SCR.database.channels import get_channel_info
from SCR.database.roulette import (
    ensure_roulette_columns,
    get_roulette_settings, update_roulette_setting,
    create_roulette_session, save_roulette_message_id,
    get_roulette_session, add_roulette_participant,
    remove_roulette_participant, close_roulette_session,
    get_roulette_history, get_open_roulette_session,
    DEFAULT_ROULETTE_TITLE, DEFAULT_ROULETTE_OPEN_TEXT,
    DEFAULT_ROULETTE_WINNER_TEXT, DEFAULT_ROULETTE_CANCEL_TEXT,
)
from SCR.core.states import RouletteStates

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────
# أدوات بناء الواجهة
# ─────────────────────────────────────────────────────────

def _btn(text: str, **kwargs) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, **kwargs)


def _roulette_panel_text(ch: dict, cfg: dict) -> str:
    name  = ch.get("title") or "القناة"
    draw  = _minutes_label(cfg["draw_minutes"])
    sub   = f"@{cfg['force_sub'].lstrip('@')}" if cfg["force_sub"] else "لا يوجد"
    min_p = cfg["min_parts"]
    max_p = str(cfg["max_parts"]) if cfg["max_parts"] else "♾️ غير محدود"
    pin   = "✅ مفعّل" if cfg["pin_msg"] else "❌ معطّل"
    return (
        f"🎡 <b>روليت القناة</b>\n"
        f"<blockquote><b>{html.escape(name)}</b></blockquote>\n\n"
        f"⚙️ <b>الإعدادات الحالية:</b>\n"
        f"<blockquote>"
        f"📌 العنوان: <b>{html.escape(cfg['title'])}</b>\n"
        f"⏱ وقت السحب: <b>{draw}</b>\n"
        f"🔒 اشتراك إجباري: <b>{html.escape(sub)}</b>\n"
        f"👥 المشاركون: <b>{min_p}</b> كحد أدنى | <b>{max_p}</b> كحد أقصى\n"
        f"📌 تثبيت الرسالة: <b>{pin}</b>"
        f"</blockquote>"
    )


def _roulette_panel_kb(channel_id: int, cfg: dict) -> InlineKeyboardMarkup:
    pin_icon = "📌 تثبيت: ✅" if cfg["pin_msg"] else "📌 تثبيت: ❌"
    pin_style = "success" if cfg["pin_msg"] else "primary"
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            _btn("📢 نشر روليت جديد",     style="primary", callback_data=f"chm_roul_publish_{channel_id}"),
            _btn("✏️ تعديل النصوص",       style="primary", callback_data=f"chm_roul_texts_{channel_id}"),
        ],
        [
            _btn("⏱ وقت السحب التلقائي", style="primary", callback_data=f"chm_roul_timer_{channel_id}"),
            _btn("🔒 الاشتراك الإجباري",  style="primary", callback_data=f"chm_roul_forcesub_{channel_id}"),
        ],
        [
            _btn("👥 حدود المشاركين",     style="primary", callback_data=f"chm_roul_limits_{channel_id}"),
            _btn(pin_icon,                style=pin_style,  callback_data=f"chm_roul_pin_{channel_id}"),
        ],
        [
            _btn("📋 سجل السحوبات",       style="primary", callback_data=f"chm_roul_history_{channel_id}"),
            _btn("🔙 رجوع للقائمة",       style="danger",  callback_data=f"chm_manage_{channel_id}"),
        ],
    ])


def _texts_panel_kb(channel_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            _btn("✏️ عنوان الروليت",      style="primary", callback_data=f"chm_roul_title_{channel_id}"),
            _btn("📝 نص الانضمام",        style="primary", callback_data=f"chm_roul_opentext_{channel_id}"),
        ],
        [
            _btn("🏆 نص إعلان الفائز",    style="primary", callback_data=f"chm_roul_wintext_{channel_id}"),
            _btn("🚫 نص الإلغاء",         style="primary", callback_data=f"chm_roul_canceltext_{channel_id}"),
        ],
        [
            _btn("🔄 استعادة الافتراضي",  style="primary", callback_data=f"chm_roul_resettexts_{channel_id}"),
            _btn("🔙 رجوع",               style="danger",  callback_data=f"chm_roul_{channel_id}"),
        ],
    ])


def _timer_panel_kb(channel_id: int, current: int) -> InlineKeyboardMarkup:
    def v(m: int) -> str:
        return "✅ " if current == m else ""
    def s(m: int) -> str:
        return "success" if current == m else "primary"
    return InlineKeyboardMarkup(inline_keyboard=[
        [_btn(f"{v(0)}⛔ يدوي فقط",      style=s(0),    callback_data=f"chm_roul_settime_0_{channel_id}")],
        [
            _btn(f"{v(15)}⏱ 15 دقيقة",   style=s(15),   callback_data=f"chm_roul_settime_15_{channel_id}"),
            _btn(f"{v(30)}⏱ 30 دقيقة",   style=s(30),   callback_data=f"chm_roul_settime_30_{channel_id}"),
        ],
        [
            _btn(f"{v(60)}🕐 ساعة واحدة", style=s(60),   callback_data=f"chm_roul_settime_60_{channel_id}"),
            _btn(f"{v(120)}🕑 ساعتان",    style=s(120),  callback_data=f"chm_roul_settime_120_{channel_id}"),
        ],
        [
            _btn(f"{v(360)}🕕 6 ساعات",   style=s(360),  callback_data=f"chm_roul_settime_360_{channel_id}"),
            _btn(f"{v(720)}🕛 12 ساعة",   style=s(720),  callback_data=f"chm_roul_settime_720_{channel_id}"),
        ],
        [
            _btn(f"{v(1440)}📅 24 ساعة",  style=s(1440), callback_data=f"chm_roul_settime_1440_{channel_id}"),
            _btn("🔙 رجوع",               style="danger", callback_data=f"chm_roul_{channel_id}"),
        ],
    ])


def _forcesub_panel_kb(channel_id: int, current_sub: str) -> InlineKeyboardMarkup:
    rows = []
    if current_sub:
        rows.append([
            _btn(f"📢 @{current_sub.lstrip('@')}", style="primary", callback_data="chroul_noop"),
            _btn("🗑 إزالة الاشتراك",              style="danger",  callback_data=f"chm_roul_rmsub_{channel_id}"),
        ])
        rows.append([
            _btn("🔄 تغيير القناة",                style="primary", callback_data=f"chm_roul_addsub_{channel_id}"),
            _btn("🔙 رجوع",                        style="danger",  callback_data=f"chm_roul_{channel_id}"),
        ])
    else:
        rows.append([
            _btn("➕ تعيين قناة إجبارية",          style="primary", callback_data=f"chm_roul_addsub_{channel_id}"),
            _btn("🔙 رجوع",                        style="danger",  callback_data=f"chm_roul_{channel_id}"),
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _limits_panel_kb(channel_id: int, min_p: int, max_p: int) -> InlineKeyboardMarkup:
    def vm(v: int) -> str:
        return "✅" if min_p == v else str(v)
    def vx(v: int) -> str:
        return "✅" if max_p == v else (str(v) if v else "♾️")
    def sm(v: int) -> str:
        return "success" if min_p == v else "primary"
    def sx(v: int) -> str:
        return "success" if max_p == v else "primary"
    return InlineKeyboardMarkup(inline_keyboard=[
        [_btn("━━ الحد الأدنى للمشاركين ━━", callback_data="chroul_noop")],
        [
            _btn(vm(1),  style=sm(1),  callback_data=f"chm_roul_min_1_{channel_id}"),
            _btn(vm(2),  style=sm(2),  callback_data=f"chm_roul_min_2_{channel_id}"),
            _btn(vm(3),  style=sm(3),  callback_data=f"chm_roul_min_3_{channel_id}"),
            _btn(vm(5),  style=sm(5),  callback_data=f"chm_roul_min_5_{channel_id}"),
            _btn(vm(10), style=sm(10), callback_data=f"chm_roul_min_10_{channel_id}"),
        ],
        [_btn("━━ الحد الأقصى للمشاركين ━━", callback_data="chroul_noop")],
        [
            _btn(vx(0),   style=sx(0),   callback_data=f"chm_roul_max_0_{channel_id}"),
            _btn(vx(10),  style=sx(10),  callback_data=f"chm_roul_max_10_{channel_id}"),
            _btn(vx(25),  style=sx(25),  callback_data=f"chm_roul_max_25_{channel_id}"),
            _btn(vx(50),  style=sx(50),  callback_data=f"chm_roul_max_50_{channel_id}"),
            _btn(vx(100), style=sx(100), callback_data=f"chm_roul_max_100_{channel_id}"),
        ],
        [_btn("🔙 رجوع", style="danger", callback_data=f"chm_roul_{channel_id}")],
    ])


def _roulette_msg_kb(session_id: str, count: int = 0, drawn: bool = False) -> InlineKeyboardMarkup:
    """أزرار رسالة الروليت داخل القناة."""
    if drawn:
        # switch_inline_query غير مدعوم في رسائل القنوات (Telegram restriction)
        # نستخدم زر noop بديلاً
        return InlineKeyboardMarkup(inline_keyboard=[[
            _btn("✅ اكتمل السحب", style="success", callback_data="chroul_noop"),
        ]])
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            _btn(f"✅ انضمام للروليت", style="success", callback_data=f"chroul_join_{session_id}"),
            _btn(f"👥 {count} مشارك", style="primary", callback_data=f"chroul_count_{session_id}"),
        ],
        [
            _btn("🚪 انسحاب",          style="danger",  callback_data=f"chroul_leave_{session_id}"),
            _btn("🎯 سحب الفائز",      style="success", callback_data=f"chroul_draw_{session_id}"),
        ],
        [
            _btn("❌ إلغاء الروليت",   style="danger",  callback_data=f"chroul_cancel_{session_id}"),
        ],
    ])


def _safe_format(template: str, **kwargs) -> Optional[str]:
    """يُطبّق `.format()` بشكل آمن، يُرجع None عند أي خطأ."""
    try:
        return template.format(**kwargs)
    except Exception:
        return None


def _build_open_text(cfg: dict, creator_name: str, participants: dict) -> str:
    count  = len(participants)
    kwargs = dict(
        title=html.escape(cfg["title"]),
        creator=html.escape(creator_name),
        count=count,
        channel="",
    )
    text = (
        _safe_format(cfg["open_text"], **kwargs)
        or _safe_format(DEFAULT_ROULETTE_OPEN_TEXT, **kwargs)
        or f"🎡 <b>{html.escape(cfg['title'])}</b>\n\n👥 المشاركون: <b>{count}</b>"
    )
    if participants:
        visible = list(participants.values())[:20]
        names   = "\n".join(f"• {html.escape(n)}" for n in visible)
        suffix  = f"\n<i>و{count - 20} آخرين...</i>" if count > 20 else ""
        text   += f"\n\n<blockquote>{names}{suffix}</blockquote>"
    return text


def _build_winner_text(cfg: dict, winner_name: str, winner_id: int, count: int) -> str:
    winner_link = f'<a href="tg://user?id={winner_id}">{html.escape(winner_name)}</a>'
    kwargs = dict(
        title=html.escape(cfg["title"]),
        winner=winner_link,
        count=count,
        channel="",
    )
    return (
        _safe_format(cfg["winner_text"], **kwargs)
        or _safe_format(DEFAULT_ROULETTE_WINNER_TEXT, **kwargs)
        or f"🏆 الفائز: {winner_link}"
    )


def _build_cancel_text(cfg: dict) -> str:
    kwargs = dict(title=html.escape(cfg["title"]), channel="")
    return (
        _safe_format(cfg["cancel_text"], **kwargs)
        or _safe_format(DEFAULT_ROULETTE_CANCEL_TEXT, **kwargs)
        or f"🎡 <b>{html.escape(cfg['title'])}</b>\n\n❌ تم إلغاء الروليت."
    )


def _minutes_label(mins: int) -> str:
    if not mins:
        return "⛔ يدوي فقط"
    if mins < 60:
        return f"{mins} دقيقة"
    h = mins // 60
    labels = {1: "ساعة واحدة", 2: "ساعتان", 6: "6 ساعات",
              12: "12 ساعة", 24: "24 ساعة"}
    return labels.get(h, f"{h} ساعة")


async def _check_owner(cb: CallbackQuery, channel_id: int) -> Optional[dict]:
    """يتحقق أن المستخدم مالك القناة ويُرجع معلوماتها أو None."""
    ch = await get_channel_info(channel_id)
    if not ch or ch["user_id"] != cb.from_user.id:
        await cb.answer("❌ ليس لديك صلاحية إدارة هذه القناة", show_alert=True)
        return None
    return ch


async def _check_session_owner(cb: CallbackQuery, session: dict) -> bool:
    """يتحقق أن المستخدم هو منشئ الجلسة."""
    if cb.from_user.id != session["creator_id"]:
        await cb.answer("⛔ هذا الزر للمنشئ فقط", show_alert=True)
        return False
    return True


async def _do_draw(bot, session: dict, cfg: dict, channel_id: int):
    """ينفّذ السحب ويعدّل الرسالة في القناة."""
    parts = session["participants"]
    if not parts:
        return
    winner_id   = int(random.choice(list(parts.keys())))
    winner_name = parts[str(winner_id)]

    await close_roulette_session(
        session["session_id"], "drawn",
        winner_id=winner_id, winner_name=winner_name
    )

    text = _build_winner_text(cfg, winner_name, winner_id, len(parts))
    kb   = _roulette_msg_kb(session["session_id"], drawn=True)

    try:
        await bot.edit_message_text(
            chat_id=channel_id,
            message_id=session["message_id"],
            text=text,
            reply_markup=kb,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
    except Exception as e:
        logger.warning(f"خطأ في تعديل رسالة الروليت بعد السحب: {e}")


# ─────────────────────────────────────────────────────────
# تسجيل المعالجات
# ─────────────────────────────────────────────────────────

def register_channel_roulette_handlers(dp, bot):

    # ── أزرار صامتة ──────────────────────────────────────
    @dp.callback_query(F.data.in_({"chroul_noop", "chm_roul_noop"}))
    async def _noop(cb: CallbackQuery):
        await cb.answer()

    @dp.callback_query(F.data.startswith("chroul_count_"))
    async def _count(cb: CallbackQuery):
        sid     = cb.data[len("chroul_count_"):]
        session = await get_roulette_session(sid)
        count   = len(session["participants"]) if session else 0
        await cb.answer(f"👥 عدد المشاركين حالياً: {count}", show_alert=False)

    # ══════════════════════════════════════════════════════
    # أزرار رسالة الروليت داخل القناة
    # ══════════════════════════════════════════════════════

    @dp.callback_query(F.data.startswith("chroul_join_"))
    async def chroul_join(cb: CallbackQuery):
        if not cb.from_user:
            await cb.answer()
            return
        sid = cb.data[len("chroul_join_"):]

        session = await get_roulette_session(sid)
        if not session or session["status"] != "open":
            await cb.answer("⚠️ هذا الروليت لم يعد متاحاً.", show_alert=True)
            return

        channel_id = session["channel_id"]
        cfg        = await get_roulette_settings(channel_id)

        # ── تحقق الاشتراك الإجباري ──
        if cfg["force_sub"]:
            sub_channel = cfg["force_sub"].strip()
            if not sub_channel.startswith("@"):
                sub_channel = f"@{sub_channel}"
            is_subscribed = False
            try:
                member = await bot.get_chat_member(sub_channel, cb.from_user.id)
                if member.status not in ("left", "kicked", "banned"):
                    is_subscribed = True
            except Exception as check_err:
                err_str = str(check_err).lower()
                # إذا كان البوت غير مشرف → نتجاوز التحقق بدل رفض الجميع
                if "bot is not a member" in err_str or "forbidden" in err_str or "chat not found" in err_str:
                    logger.warning(f"تعذّر التحقق من اشتراك {sub_channel}: {check_err}")
                    is_subscribed = True  # نتساهل لأن الخطأ من إعداد خاطئ وليس من المستخدم
                else:
                    is_subscribed = False
            if not is_subscribed:
                link = f"https://t.me/{sub_channel.lstrip('@')}"
                try:
                    invite = await bot.create_chat_invite_link(sub_channel)
                    link   = invite.invite_link
                except Exception:
                    pass
                await cb.answer(
                    f"⛔ يجب الاشتراك في {sub_channel} أولاً للانضمام.\n"
                    f"🔗 {link}",
                    show_alert=True,
                )
                return

        user_name = (cb.from_user.first_name or "مشارك").strip()
        result    = await add_roulette_participant(
            sid, cb.from_user.id, user_name, max_parts=cfg["max_parts"]
        )

        if result == "already":
            await cb.answer("✅ أنت مشارك بالفعل في هذا الروليت.", show_alert=False)
            return
        if result == "full":
            await cb.answer(f"🚫 وصل الروليت للحد الأقصى ({cfg['max_parts']} مشارك).", show_alert=True)
            return
        if result == "closed":
            await cb.answer("⚠️ هذا الروليت أُغلق.", show_alert=True)
            return

        # أعِد جلب الجلسة لتحديث القائمة
        session = await get_roulette_session(sid)
        parts   = session["participants"]
        text    = _build_open_text(cfg, session["creator_name"], parts)
        kb      = _roulette_msg_kb(sid, len(parts))

        try:
            await bot.edit_message_text(
                chat_id=channel_id,
                message_id=session["message_id"],
                text=text,
                reply_markup=kb,
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except Exception as e:
            if "not modified" not in str(e).lower():
                logger.debug(f"chroul_join edit error: {e}")

        await cb.answer("🎉 تم انضمامك إلى الروليت!", show_alert=False)

    @dp.callback_query(F.data.startswith("chroul_leave_"))
    async def chroul_leave(cb: CallbackQuery):
        if not cb.from_user:
            await cb.answer()
            return
        sid = cb.data[len("chroul_leave_"):]

        session = await get_roulette_session(sid)
        if not session or session["status"] != "open":
            await cb.answer("⚠️ هذا الروليت لم يعد متاحاً.", show_alert=True)
            return

        channel_id = session["channel_id"]
        result     = await remove_roulette_participant(sid, cb.from_user.id)

        if result == "not_found":
            await cb.answer("ℹ️ أنت لست مشاركاً في هذا الروليت.", show_alert=False)
            return
        if result == "closed":
            await cb.answer("⚠️ انتهى الروليت بالفعل.", show_alert=True)
            return

        session = await get_roulette_session(sid)
        cfg     = await get_roulette_settings(channel_id)
        parts   = session["participants"]
        text    = _build_open_text(cfg, session["creator_name"], parts)
        kb      = _roulette_msg_kb(sid, len(parts))

        try:
            await bot.edit_message_text(
                chat_id=channel_id,
                message_id=session["message_id"],
                text=text,
                reply_markup=kb,
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except Exception as e:
            if "not modified" not in str(e).lower():
                logger.debug(f"chroul_leave edit error: {e}")

        await cb.answer("🚪 تم انسحابك من الروليت.")

    @dp.callback_query(F.data.startswith("chroul_draw_"))
    async def chroul_draw(cb: CallbackQuery):
        if not cb.from_user:
            await cb.answer()
            return
        sid = cb.data[len("chroul_draw_"):]

        session = await get_roulette_session(sid)
        if not session or session["status"] != "open":
            await cb.answer("⚠️ تم إغلاق هذا الروليت بالفعل.", show_alert=True)
            return

        if not await _check_session_owner(cb, session):
            return

        parts = session["participants"]
        channel_id = session["channel_id"]
        cfg = await get_roulette_settings(channel_id)

        if len(parts) < cfg["min_parts"]:
            await cb.answer(
                f"👥 يجب أن يكون هناك {cfg['min_parts']} مشاركين على الأقل.",
                show_alert=True
            )
            return

        await cb.answer("🎰 جاري سحب الفائز...")
        await _do_draw(bot, session, cfg, channel_id)

    @dp.callback_query(F.data.startswith("chroul_cancel_"))
    async def chroul_cancel(cb: CallbackQuery):
        if not cb.from_user:
            await cb.answer()
            return
        sid = cb.data[len("chroul_cancel_"):]

        session = await get_roulette_session(sid)
        if not session or session["status"] != "open":
            await cb.answer("⚠️ تم إغلاق هذا الروليت بالفعل.", show_alert=True)
            return

        if not await _check_session_owner(cb, session):
            return

        channel_id = session["channel_id"]
        cfg        = await get_roulette_settings(channel_id)

        await close_roulette_session(sid, "cancelled")

        text = _build_cancel_text(cfg)
        kb   = _roulette_msg_kb(sid, drawn=True)

        try:
            await bot.edit_message_text(
                chat_id=channel_id,
                message_id=session["message_id"],
                text=text,
                reply_markup=kb,
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except Exception as e:
            logger.debug(f"chroul_cancel edit error: {e}")

        await cb.answer("❌ تم إلغاء الروليت.")

    # ══════════════════════════════════════════════════════
    # لوحة الإدارة — نشر روليت
    # ══════════════════════════════════════════════════════

    @dp.callback_query(F.data.startswith("chm_roul_publish_"))
    async def chm_roul_publish(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return

        ch = await _check_owner(cb, channel_id)
        if not ch:
            return

        # تحقق من وجود جلسة مفتوحة
        existing = await get_open_roulette_session(channel_id)
        if existing:
            await cb.answer(
                "⚠️ يوجد روليت مفعّل بالفعل في هذه القناة.\n"
                "قم بإغلاقه أو انتظر انتهاءه قبل نشر آخر.",
                show_alert=True,
            )
            return

        cfg        = await get_roulette_settings(channel_id)
        session_id = uuid.uuid4().hex[:12]
        creator_id = cb.from_user.id
        creator_nm = (cb.from_user.first_name or "المنشئ").strip()

        # حساب وقت السحب التلقائي
        draw_at = None
        if cfg["draw_minutes"]:
            draw_at = (
                datetime.now(tz=timezone.utc)
                + timedelta(minutes=cfg["draw_minutes"])
            ).strftime("%Y-%m-%d %H:%M:%S")

        # بناء نص الرسالة الأولي أولاً قبل أي عملية DB
        text = _build_open_text(cfg, creator_nm, {})
        kb   = _roulette_msg_kb(session_id, 0)

        # أرسل الرسالة أولاً — إذا فشلت لا نُنشئ جلسة وهمية
        try:
            msg = await bot.send_message(
                chat_id=channel_id,
                text=text,
                reply_markup=kb,
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except Exception as e:
            logger.error(f"فشل إرسال رسالة الروليت للقناة {channel_id}: {e}")
            await cb.answer(
                "❌ فشل النشر في القناة. تأكد أن البوت مشرف فيها.",
                show_alert=True,
            )
            return

        # نُنشئ الجلسة بعد نجاح الإرسال مباشرة، مع message_id
        ok = await create_roulette_session(
            channel_id, session_id, creator_id, creator_nm, draw_at
        )
        if not ok:
            # فشل DB — حاول حذف الرسالة لتجنب رسالة بدون جلسة
            try:
                await bot.delete_message(channel_id, msg.message_id)
            except Exception:
                pass
            await cb.answer("❌ فشل إنشاء الجلسة. حاول مجدداً.", show_alert=True)
            return

        await save_roulette_message_id(session_id, msg.message_id)

        # تثبيت الرسالة إن كان مفعّلاً
        if cfg["pin_msg"]:
            try:
                await bot.pin_chat_message(channel_id, msg.message_id, disable_notification=True)
            except Exception as e:
                logger.warning(f"فشل تثبيت رسالة الروليت: {e}")

        # جدولة السحب التلقائي
        if cfg["draw_minutes"]:
            _schedule_auto_draw(bot, session_id, channel_id, cfg["draw_minutes"])

        await cb.answer(
            f"✅ تم نشر الروليت في القناة!\n"
            f"{'⏱ سيتم السحب تلقائياً بعد ' + _minutes_label(cfg['draw_minutes']) if cfg['draw_minutes'] else ''}",
            show_alert=True,
        )

    # ══════════════════════════════════════════════════════
    # لوحة الإدارة — تعديل النصوص
    # ══════════════════════════════════════════════════════

    @dp.callback_query(F.data.startswith("chm_roul_texts_"))
    async def chm_roul_texts(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return

        ch = await _check_owner(cb, channel_id)
        if not ch:
            return

        cfg = await get_roulette_settings(channel_id)
        text = (
            f"✏️ <b>تعديل نصوص الروليت</b>\n\n"
            f"<blockquote>"
            f"📌 العنوان الحالي:\n<b>{html.escape(cfg['title'])}</b>\n\n"
            f"📝 نص الانضمام:\n<i>(يدعم: {{title}}, {{creator}}, {{count}})</i>\n\n"
            f"🏆 نص الفائز:\n<i>(يدعم: {{title}}, {{winner}}, {{count}})</i>\n\n"
            f"❌ نص الإلغاء:\n<i>(يدعم: {{title}})</i>"
            f"</blockquote>"
        )
        try:
            await cb.message.edit_text(text, reply_markup=_texts_panel_kb(channel_id), parse_mode="HTML")
        except Exception:
            pass
        await cb.answer()

    @dp.callback_query(F.data.startswith("chm_roul_title_"))
    async def chm_roul_edit_title(cb: CallbackQuery, state: FSMContext):
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return
        if not await _check_owner(cb, channel_id):
            return
        await state.set_state(RouletteStates.waiting_title)
        await state.update_data(channel_id=channel_id)
        try:
            await cb.message.edit_text(
                "✏️ <b>أرسل العنوان الجديد للروليت:</b>\n\n"
                "<blockquote>مثال: 🎁 روليت الجوائز الكبرى</blockquote>\n\n"
                "أو أرسل /cancel للإلغاء",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                    _btn("❌ إلغاء", style="danger", callback_data=f"chm_roul_texts_{channel_id}")
                ]]),
                parse_mode="HTML",
            )
        except Exception:
            pass
        await cb.answer()

    @dp.message(RouletteStates.waiting_title)
    async def roul_recv_title(msg: Message, state: FSMContext):
        data = await state.get_data()
        channel_id = data.get("channel_id")
        await state.clear()
        if not channel_id:
            return
        text = (msg.text or "").strip()
        if not text or text == "/cancel":
            await msg.answer(
                "❌ تم الإلغاء.",
                reply_markup=_texts_panel_kb(channel_id),
            )
            return
        if len(text) > 200:
            await msg.answer("⚠️ العنوان طويل جداً (الحد الأقصى 200 حرف). حاول مجدداً.")
            return
        await update_roulette_setting(channel_id, "roulette_title", text)
        await msg.answer(
            f"✅ تم تحديث عنوان الروليت:\n<b>{html.escape(text)}</b>",
            parse_mode="HTML",
            reply_markup=_texts_panel_kb(channel_id),
        )

    @dp.callback_query(F.data.startswith("chm_roul_opentext_"))
    async def chm_roul_edit_opentext(cb: CallbackQuery, state: FSMContext):
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return
        if not await _check_owner(cb, channel_id):
            return
        await state.set_state(RouletteStates.waiting_open_text)
        await state.update_data(channel_id=channel_id)
        try:
            await cb.message.edit_text(
                "📝 <b>أرسل نص رسالة الانضمام للروليت:</b>\n\n"
                "<blockquote>المتغيرات المتاحة:\n"
                "• <code>{title}</code> — عنوان الروليت\n"
                "• <code>{creator}</code> — اسم المنشئ\n"
                "• <code>{count}</code> — عدد المشاركين</blockquote>\n\n"
                "أو أرسل /cancel للإلغاء",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                    _btn("❌ إلغاء", style="danger", callback_data=f"chm_roul_texts_{channel_id}")
                ]]),
                parse_mode="HTML",
            )
        except Exception:
            pass
        await cb.answer()

    @dp.message(RouletteStates.waiting_open_text)
    async def roul_recv_opentext(msg: Message, state: FSMContext):
        data = await state.get_data()
        channel_id = data.get("channel_id")
        await state.clear()
        if not channel_id:
            return
        text = (msg.text or "").strip()
        if not text or text == "/cancel":
            await msg.answer("❌ تم الإلغاء.", reply_markup=_texts_panel_kb(channel_id))
            return
        if len(text) > 2000:
            await msg.answer("⚠️ النص طويل جداً (الحد الأقصى 2000 حرف). حاول مجدداً.")
            return
        await update_roulette_setting(channel_id, "roulette_open_text", text)
        await msg.answer("✅ تم تحديث نص الانضمام بنجاح.", reply_markup=_texts_panel_kb(channel_id))

    @dp.callback_query(F.data.startswith("chm_roul_wintext_"))
    async def chm_roul_edit_wintext(cb: CallbackQuery, state: FSMContext):
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return
        if not await _check_owner(cb, channel_id):
            return
        await state.set_state(RouletteStates.waiting_winner_text)
        await state.update_data(channel_id=channel_id)
        try:
            await cb.message.edit_text(
                "🏆 <b>أرسل نص إعلان الفائز:</b>\n\n"
                "<blockquote>المتغيرات المتاحة:\n"
                "• <code>{title}</code> — عنوان الروليت\n"
                "• <code>{winner}</code> — اسم الفائز (رابط)\n"
                "• <code>{count}</code> — عدد المشاركين</blockquote>\n\n"
                "أو أرسل /cancel للإلغاء",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                    _btn("❌ إلغاء", style="danger", callback_data=f"chm_roul_texts_{channel_id}")
                ]]),
                parse_mode="HTML",
            )
        except Exception:
            pass
        await cb.answer()

    @dp.message(RouletteStates.waiting_winner_text)
    async def roul_recv_wintext(msg: Message, state: FSMContext):
        data = await state.get_data()
        channel_id = data.get("channel_id")
        await state.clear()
        if not channel_id:
            return
        text = (msg.text or "").strip()
        if not text or text == "/cancel":
            await msg.answer("❌ تم الإلغاء.", reply_markup=_texts_panel_kb(channel_id))
            return
        if len(text) > 2000:
            await msg.answer("⚠️ النص طويل جداً (الحد الأقصى 2000 حرف). حاول مجدداً.")
            return
        await update_roulette_setting(channel_id, "roulette_winner_text", text)
        await msg.answer("✅ تم تحديث نص إعلان الفائز بنجاح.", reply_markup=_texts_panel_kb(channel_id))

    @dp.callback_query(F.data.startswith("chm_roul_canceltext_"))
    async def chm_roul_edit_canceltext(cb: CallbackQuery, state: FSMContext):
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return
        if not await _check_owner(cb, channel_id):
            return
        await state.set_state(RouletteStates.waiting_cancel_text)
        await state.update_data(channel_id=channel_id)
        try:
            await cb.message.edit_text(
                "❌ <b>أرسل نص رسالة الإلغاء:</b>\n\n"
                "<blockquote>المتغيرات المتاحة:\n"
                "• <code>{title}</code> — عنوان الروليت</blockquote>\n\n"
                "أو أرسل /cancel للإلغاء",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                    _btn("❌ إلغاء", style="danger", callback_data=f"chm_roul_texts_{channel_id}")
                ]]),
                parse_mode="HTML",
            )
        except Exception:
            pass
        await cb.answer()

    @dp.message(RouletteStates.waiting_cancel_text)
    async def roul_recv_canceltext(msg: Message, state: FSMContext):
        data = await state.get_data()
        channel_id = data.get("channel_id")
        await state.clear()
        if not channel_id:
            return
        text = (msg.text or "").strip()
        if not text or text == "/cancel":
            await msg.answer("❌ تم الإلغاء.", reply_markup=_texts_panel_kb(channel_id))
            return
        if len(text) > 2000:
            await msg.answer("⚠️ النص طويل جداً (الحد الأقصى 2000 حرف). حاول مجدداً.")
            return
        await update_roulette_setting(channel_id, "roulette_cancel_text", text)
        await msg.answer("✅ تم تحديث نص الإلغاء بنجاح.", reply_markup=_texts_panel_kb(channel_id))

    @dp.callback_query(F.data.startswith("chm_roul_resettexts_"))
    async def chm_roul_resettexts(cb: CallbackQuery):
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return
        if not await _check_owner(cb, channel_id):
            return
        for field, val in [
            ("roulette_title",       DEFAULT_ROULETTE_TITLE),
            ("roulette_open_text",   DEFAULT_ROULETTE_OPEN_TEXT),
            ("roulette_winner_text", DEFAULT_ROULETTE_WINNER_TEXT),
            ("roulette_cancel_text", DEFAULT_ROULETTE_CANCEL_TEXT),
        ]:
            await update_roulette_setting(channel_id, field, val)
        await cb.answer("🔄 تم استعادة النصوص الافتراضية.", show_alert=True)

    # ══════════════════════════════════════════════════════
    # لوحة الإدارة — وقت السحب
    # ══════════════════════════════════════════════════════

    @dp.callback_query(F.data.startswith("chm_roul_timer_"))
    async def chm_roul_timer(cb: CallbackQuery):
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return
        if not await _check_owner(cb, channel_id):
            return
        cfg = await get_roulette_settings(channel_id)
        text = (
            f"⏱ <b>وقت السحب التلقائي</b>\n\n"
            f"<blockquote>الوقت الحالي: <b>{_minutes_label(cfg['draw_minutes'])}</b>\n\n"
            f"عند اختيار وقت، سيتم سحب الفائز تلقائياً بعد انتهاء المدة\n"
            f"من لحظة نشر الروليت في القناة.</blockquote>"
        )
        try:
            await cb.message.edit_text(
                text,
                reply_markup=_timer_panel_kb(channel_id, cfg["draw_minutes"]),
                parse_mode="HTML",
            )
        except Exception:
            pass
        await cb.answer()

    @dp.callback_query(F.data.startswith("chm_roul_settime_"))
    async def chm_roul_settime(cb: CallbackQuery):
        parts = cb.data.split("_")
        # chm_roul_settime_{minutes}_{channel_id}
        # parts: ["chm","roul","settime","{minutes}","{channel_id}"]
        try:
            minutes    = int(parts[3])
            channel_id = int(parts[4])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return
        if not await _check_owner(cb, channel_id):
            return
        await update_roulette_setting(channel_id, "roulette_draw_minutes", minutes)
        cfg = await get_roulette_settings(channel_id)
        try:
            await cb.message.edit_reply_markup(
                reply_markup=_timer_panel_kb(channel_id, cfg["draw_minutes"])
            )
        except Exception:
            pass
        label = _minutes_label(minutes)
        await cb.answer(f"✅ تم ضبط وقت السحب: {label}", show_alert=False)

    # ══════════════════════════════════════════════════════
    # لوحة الإدارة — الاشتراك الإجباري
    # ══════════════════════════════════════════════════════

    @dp.callback_query(F.data.startswith("chm_roul_forcesub_"))
    async def chm_roul_forcesub(cb: CallbackQuery):
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return
        if not await _check_owner(cb, channel_id):
            return
        cfg = await get_roulette_settings(channel_id)
        sub = cfg["force_sub"]
        text = (
            f"🔒 <b>الاشتراك الإجباري</b>\n\n"
            f"<blockquote>"
            f"{'القناة الحالية: <b>@' + sub.lstrip('@') + '</b>' if sub else 'لا يوجد اشتراك إجباري حالياً'}\n\n"
            f"عند تفعيله، يجب على المشارك الاشتراك في القناة\n"
            f"المحددة قبل الانضمام للروليت.</blockquote>"
        )
        try:
            await cb.message.edit_text(
                text,
                reply_markup=_forcesub_panel_kb(channel_id, sub),
                parse_mode="HTML",
            )
        except Exception:
            pass
        await cb.answer()

    @dp.callback_query(F.data.startswith("chm_roul_addsub_"))
    async def chm_roul_addsub(cb: CallbackQuery, state: FSMContext):
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return
        if not await _check_owner(cb, channel_id):
            return
        await state.set_state(RouletteStates.waiting_force_sub)
        await state.update_data(channel_id=channel_id)
        try:
            await cb.message.edit_text(
                "🔒 <b>أرسل يوزرنيم القناة الإجبارية:</b>\n\n"
                "<blockquote>مثال: @mychannel\n\n"
                "تأكد أن البوت مشرف في تلك القناة\n"
                "حتى يتمكن من التحقق من الاشتراك.</blockquote>\n\n"
                "أو أرسل /cancel للإلغاء",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                    _btn("❌ إلغاء", style="danger", callback_data=f"chm_roul_forcesub_{channel_id}")
                ]]),
                parse_mode="HTML",
            )
        except Exception:
            pass
        await cb.answer()

    @dp.message(RouletteStates.waiting_force_sub)
    async def roul_recv_forcesub(msg: Message, state: FSMContext):
        data = await state.get_data()
        channel_id = data.get("channel_id")
        await state.clear()
        if not channel_id:
            return
        text = (msg.text or "").strip()
        if not text or text == "/cancel":
            await msg.answer(
                "❌ تم الإلغاء.",
                reply_markup=_forcesub_panel_kb(channel_id, ""),
            )
            return
        username = text.lstrip("@").strip()
        if not username or len(username) > 32 or " " in username:
            await msg.answer(
                "⚠️ يوزرنيم غير صحيح. يجب أن يبدأ بـ @ وبدون مسافات.\n"
                "مثال: <code>@mychannel</code>",
                parse_mode="HTML",
            )
            return
        await update_roulette_setting(channel_id, "roulette_force_sub", username)
        await msg.answer(
            f"✅ تم تعيين الاشتراك الإجباري:\n<b>@{html.escape(username)}</b>\n\n"
            f"<blockquote>⚠️ تأكد أن البوت مشرف في القناة <b>@{html.escape(username)}</b>\n"
            f"حتى يعمل التحقق بشكل صحيح.</blockquote>",
            parse_mode="HTML",
            reply_markup=_forcesub_panel_kb(channel_id, username),
        )

    @dp.callback_query(F.data.startswith("chm_roul_rmsub_"))
    async def chm_roul_rmsub(cb: CallbackQuery):
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return
        if not await _check_owner(cb, channel_id):
            return
        await update_roulette_setting(channel_id, "roulette_force_sub", "")
        cfg = await get_roulette_settings(channel_id)
        try:
            await cb.message.edit_reply_markup(
                reply_markup=_forcesub_panel_kb(channel_id, "")
            )
        except Exception:
            pass
        await cb.answer("🗑 تم إزالة الاشتراك الإجباري.", show_alert=True)

    # ══════════════════════════════════════════════════════
    # لوحة الإدارة — حدود المشاركين
    # ══════════════════════════════════════════════════════

    @dp.callback_query(F.data.startswith("chm_roul_limits_"))
    async def chm_roul_limits(cb: CallbackQuery):
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return
        if not await _check_owner(cb, channel_id):
            return
        cfg = await get_roulette_settings(channel_id)
        max_label = f"{cfg['max_parts']}" if cfg["max_parts"] else "♾️ غير محدود"
        text = (
            f"👥 <b>حدود المشاركين</b>\n\n"
            f"<blockquote>"
            f"الحد الأدنى الحالي: <b>{cfg['min_parts']}</b>\n"
            f"الحد الأقصى الحالي: <b>{max_label}</b>"
            f"</blockquote>"
        )
        try:
            await cb.message.edit_text(
                text,
                reply_markup=_limits_panel_kb(channel_id, cfg["min_parts"], cfg["max_parts"]),
                parse_mode="HTML",
            )
        except Exception:
            pass
        await cb.answer()

    @dp.callback_query(F.data.startswith("chm_roul_min_"))
    async def chm_roul_min(cb: CallbackQuery):
        parts = cb.data.split("_")
        # chm_roul_min_{count}_{channel_id}
        # parts: ["chm","roul","min","{count}","{channel_id}"]
        try:
            count      = int(parts[3])
            channel_id = int(parts[4])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return
        if not await _check_owner(cb, channel_id):
            return
        await update_roulette_setting(channel_id, "roulette_min_parts", count)
        cfg = await get_roulette_settings(channel_id)
        try:
            await cb.message.edit_reply_markup(
                reply_markup=_limits_panel_kb(channel_id, cfg["min_parts"], cfg["max_parts"])
            )
        except Exception:
            pass
        await cb.answer(f"✅ الحد الأدنى: {count} مشاركين")

    @dp.callback_query(F.data.startswith("chm_roul_max_"))
    async def chm_roul_max(cb: CallbackQuery):
        parts = cb.data.split("_")
        # chm_roul_max_{count}_{channel_id}
        # parts: ["chm","roul","max","{count}","{channel_id}"]
        try:
            count      = int(parts[3])
            channel_id = int(parts[4])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return
        if not await _check_owner(cb, channel_id):
            return
        await update_roulette_setting(channel_id, "roulette_max_parts", count)
        cfg = await get_roulette_settings(channel_id)
        try:
            await cb.message.edit_reply_markup(
                reply_markup=_limits_panel_kb(channel_id, cfg["min_parts"], cfg["max_parts"])
            )
        except Exception:
            pass
        label = f"{count}" if count else "♾️ غير محدود"
        await cb.answer(f"✅ الحد الأقصى: {label}")

    # ══════════════════════════════════════════════════════
    # لوحة الإدارة — تثبيت الرسالة (toggle)
    # ══════════════════════════════════════════════════════

    @dp.callback_query(F.data.startswith("chm_roul_pin_"))
    async def chm_roul_pin(cb: CallbackQuery):
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return
        ch = await _check_owner(cb, channel_id)
        if not ch:
            return
        cfg     = await get_roulette_settings(channel_id)
        new_val = not cfg["pin_msg"]
        await update_roulette_setting(channel_id, "roulette_pin_msg", int(new_val))
        cfg = await get_roulette_settings(channel_id)
        label = "✅ مفعّل" if new_val else "❌ معطّل"
        try:
            await cb.message.edit_reply_markup(
                reply_markup=_roulette_panel_kb(channel_id, cfg)
            )
        except Exception:
            pass
        await cb.answer(f"📌 تثبيت الرسالة: {label}", show_alert=False)

    # ══════════════════════════════════════════════════════
    # لوحة الإدارة — سجل السحوبات
    # ══════════════════════════════════════════════════════

    @dp.callback_query(F.data.startswith("chm_roul_history_"))
    async def chm_roul_history(cb: CallbackQuery):
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return
        ch = await _check_owner(cb, channel_id)
        if not ch:
            return

        history = await get_roulette_history(channel_id, limit=10)
        name    = ch.get("title") or "القناة"

        if not history:
            text = (
                f"📋 <b>سجل السحوبات</b>\n"
                f"<blockquote><b>{html.escape(name)}</b></blockquote>\n\n"
                f"<i>لا توجد سحوبات سابقة بعد.</i>"
            )
        else:
            lines = [
                f"📋 <b>سجل السحوبات</b>\n"
                f"<blockquote><b>{html.escape(name)}</b></blockquote>\n"
            ]
            for i, entry in enumerate(history, 1):
                winner = html.escape(entry["winner_name"] or "—")
                count  = entry["count"]
                date   = str(entry["drawn_at"] or entry["created_at"])[:10]
                lines.append(f"{i}. 🏆 <b>{winner}</b>  —  👥 {count} مشارك  —  📅 {date}")
            text = "\n".join(lines)

        kb = InlineKeyboardMarkup(inline_keyboard=[[
            _btn("🔙 رجوع للإعدادات", style="danger", callback_data=f"chm_roul_{channel_id}"),
        ]])
        try:
            await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        except Exception:
            pass
        await cb.answer()

    # ══════════════════════════════════════════════════════
    # لوحة الإدارة — الرئيسية (LAST — أعم من كلها)
    # ══════════════════════════════════════════════════════

    @dp.callback_query(F.data.startswith("chm_roul_"))
    async def chm_roul_panel(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        raw = cb.data[len("chm_roul_"):]
        try:
            channel_id = int(raw)
        except ValueError:
            # ليس اللوحة الرئيسية — تجاهل (Handler آخر يتعامل معه)
            await cb.answer()
            return

        ch = await _check_owner(cb, channel_id)
        if not ch:
            return

        await ensure_roulette_columns()
        cfg = await get_roulette_settings(channel_id)

        try:
            await cb.message.edit_text(
                _roulette_panel_text(ch, cfg),
                reply_markup=_roulette_panel_kb(channel_id, cfg),
                parse_mode="HTML",
            )
        except Exception as e:
            logger.debug(f"chm_roul_panel edit error: {e}")
        await cb.answer()


# ─────────────────────────────────────────────────────────
# السحب التلقائي (APScheduler)
# ─────────────────────────────────────────────────────────

async def _auto_draw_job(bot, session_id: str, channel_id: int):
    """تنفيذ السحب التلقائي — يُستدعى من المجدول أو عند الاسترداد."""
    session = await get_roulette_session(session_id)
    if not session or session["status"] != "open":
        return
    cfg   = await get_roulette_settings(channel_id)
    parts = session["participants"]
    if len(parts) < cfg["min_parts"]:
        await close_roulette_session(session_id, "cancelled")
        try:
            text = (
                f"🎡 <b>{html.escape(cfg['title'])}</b>\n\n"
                f"<blockquote>⏱ انتهى وقت الروليت ولم يصل لحد المشاركين ({cfg['min_parts']}).\n"
                f"❌ تم إلغاؤه تلقائياً.</blockquote>"
            )
            await bot.edit_message_text(
                chat_id=channel_id,
                message_id=session["message_id"],
                text=text,
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                    _btn("🎡 أنشئ روليت جديد", style="primary", switch_inline_query=""),
                ]]),
                parse_mode="HTML",
            )
        except Exception:
            pass
        return
    await _do_draw(bot, session, cfg, channel_id)


def _schedule_auto_draw(bot, session_id: str, channel_id: int, minutes: int):
    """جدولة سحب تلقائي بعد عدد محدد من الدقائق (in-memory task)."""
    import asyncio

    async def _delayed():
        await asyncio.sleep(max(minutes * 60, 1))
        await _auto_draw_job(bot, session_id, channel_id)

    asyncio.create_task(_delayed())
    logger.info(f"جُدِّل سحب تلقائي للجلسة {session_id} بعد {minutes} دقيقة")


async def recover_roulette_sessions(bot):
    """
    يُستدعى عند إقلاع البوت:
    - جلسات فات موعد سحبها  → تُسحب فوراً.
    - جلسات موعدها في المستقبل → تُجدَّل من جديد.
    - جلسات بدون draw_at     → تُترك مفتوحة (سحب يدوي).
    """
    from SCR.database.pool import get_db_pool
    import asyncio

    try:
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            cur = await conn.execute(
                "SELECT session_id, channel_id, draw_at FROM channel_roulette_sessions "
                "WHERE status = 'open' AND draw_at IS NOT NULL"
            )
            rows = await cur.fetchall()

        now = datetime.now(tz=timezone.utc)
        for session_id, channel_id, draw_at_str in rows:
            try:
                draw_at = datetime.strptime(draw_at_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            except Exception:
                continue

            delay_sec = (draw_at - now).total_seconds()
            if delay_sec <= 0:
                # فات الموعد — نسحب مباشرة في مهمة منفصلة
                asyncio.create_task(_auto_draw_job(bot, session_id, channel_id))
                logger.info(f"استرداد جلسة روليت منتهية: {session_id}")
            else:
                # موعد مستقبلي — نعيد الجدولة
                async def _make_delayed(sid, cid, delay):
                    await asyncio.sleep(delay)
                    await _auto_draw_job(bot, sid, cid)

                asyncio.create_task(_make_delayed(session_id, channel_id, delay_sec))
                logger.info(
                    f"إعادة جدولة جلسة روليت: {session_id} "
                    f"بعد {delay_sec:.0f}ث"
                )
    except Exception as e:
        logger.warning(f"خطأ في استرداد جلسات الروليت: {e}")


