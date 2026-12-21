"""
🗂 إدارة قنوات المستخدمين
- ربط القنوات بالبوت
- تفعيل/إيقاف حظر المغادرين
- رابط صندوق صارحني للقناة
"""
import html
import logging
from aiogram import F, Router
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
)
from aiogram.fsm.context import FSMContext

from SCR.database.channels import (
    get_user_channels, get_channel_info,
    set_kick_leavers, unlink_channel, set_forward_confess,
    link_channel, set_confess_post_text, get_confess_post_text,
    DEFAULT_CONFESS_POST_TEXT,
    set_welcome_msg, set_welcome_enabled, clear_welcome_msg,
    set_farewell_msg, set_farewell_enabled, clear_farewell_msg,
    set_notify_milestone,
    set_weekly_report,
    set_scheduled_post, set_scheduled_enabled,
    set_scheduled_msg_only, set_scheduled_interval_only,
    set_scheduled_time, clear_scheduled_post,
    get_kicked_users, get_kicked_users_count, remove_kicked_user,
)
from SCR.games.confession.game import (
    get_confession_blocked_types, toggle_confession_blocked_type,
    get_confession_block_links, toggle_confession_block_links,
)
from SCR.core.states import ChannelStates
from SCR.utils.emojis import E, strip_custom_emojis
import SCR.config as cfg

logger = logging.getLogger(__name__)
router = Router()

_FILTER_TYPES = [
    ("sticker",     "🎭 الملصقات"),
    ("voice",       "🎤 الصوتيات"),
    ("audio",       "🎵 الملفات الصوتية"),
    ("video",       "🎬 الفيديوهات"),
    ("photo",       "🖼️ الصور"),
    ("document",    "📁 الملفات"),
    ("animation",   "🎞️ GIF"),
    ("video_note",  "🔵 الفيديو الدائري"),
]


# ─────────────────────────────────────────────
# أدوات مساعدة للأزرار
# ─────────────────────────────────────────────

def _btn(text: str, style: str | None = None, **kwargs) -> InlineKeyboardButton:
    if style is not None:
        kwargs["style"] = style
    return InlineKeyboardButton(text=text, **kwargs)


def _back(label: str, cb: str) -> list:
    return [_btn(label, style="danger", callback_data=cb)]


def _add_channel_url() -> str:
    perms = (
        "post_messages+edit_messages+delete_messages"
        "+invite_users+restrict_members+manage_chat"
    )
    return f"https://t.me/{cfg.BOT_USERNAME}?startchannel=true&admin={perms}"


# ─────────────────────────────────────────────
# لوحة القنوات الرئيسية
# ─────────────────────────────────────────────

def _channels_panel_kb(channels: list) -> InlineKeyboardMarkup:
    rows = []
    for ch in channels:
        label = ch["title"] or f"ID: {ch['channel_id']}"
        rows.append([_btn(label, style="primary", callback_data=f"chm_manage_{ch['channel_id']}",
                          icon_custom_emoji_id="5424818078833715060")])

    rows.append([_btn("ربط قناة جديدة", style="success", url=_add_channel_url(),
                      icon_custom_emoji_id="5397916757333654639")])
    rows.append([_btn("ربط قناة موجودة", style="success", callback_data="chm_link_existing",
                      icon_custom_emoji_id="5271604874419647061")])
    rows.append([_btn("رجوع", style="danger", callback_data="main_menu",
                      icon_custom_emoji_id="5253997076169115797")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _channels_panel_text(channels: list) -> str:
    if not channels:
        return (
            f"{E.SATELLITE} <b>إدارة قناتي</b>\n\n"
            "<blockquote>"
            "لم تقم بربط أي قناة بعد.\n"
            "اربط قناتك لتتمكن من إدارتها وتفعيل الميزات."
            "</blockquote>\n\n"
            f"{E.LINK} <b>كيف تربط قناتك؟</b>\n\n"
            f"  {E.N1} اضغط <b>«ربط قناة جديدة»</b> أدناه\n"
            f"  {E.N2} اختر قناتك من القائمة\n"
            f"  {E.N3} امنح البوت صلاحيات المشرف الكاملة\n"
            f"  {E.N4} ستظهر قناتك هنا تلقائياً {E.CHECK}\n\n"
            f"<blockquote>{E.BULB} يحتاج البوت إلى صلاحية <b>نشر الرسائل</b> و<b>حظر الأعضاء</b> ليعمل بشكل كامل.</blockquote>"
        )

    lines = [f"{E.SATELLITE} <b>إدارة قناتي</b>\n\n", "<b>قنواتك المربوطة:</b>\n\n"]
    for ch in channels:
        name = ch["title"] or "بدون اسم"
        uname = f"@{ch['username']}" if ch.get("username") else "بدون يوزر"
        kick = "🟢 مفعّل" if ch["kick_leavers"] else "🔴 معطّل"
        fwd = "🟢 مفعّل" if ch.get("forward_confess") else "🔴 معطّل"
        lines.append(
            f"<blockquote>"
            f"{E.LOUDSPEAKER} <b>{name}</b>  {uname}\n"
            f"{E.NO} حظر المغادرين: {kick}\n"
            f"{E.BROADCAST} تحويل الاعترافات: {fwd}"
            f"</blockquote>\n\n"
        )

    lines.append(f"{E.POINT_DOWN} <i>اختر قناة لإدارتها:</i>")
    return "".join(lines)


# ─────────────────────────────────────────────
# لوحة إدارة قناة واحدة
# ─────────────────────────────────────────────

def _toggle_row(label: str, is_on: bool, cb_on: str, cb_off: str) -> list:
    check = "✅ ✓" if is_on  else "✓"
    cross = "✗"   if is_on  else "❌ ✗"
    return [
        _btn(label, style="primary", callback_data="chm_noop"),
        _btn(check, style="success", callback_data=cb_on),
        _btn(cross, style="danger",  callback_data=cb_off),
    ]


def _channel_manage_kb(ch: dict) -> InlineKeyboardMarkup:
    channel_id = ch["channel_id"]
    rows = [
        [_btn("إعدادات صارحني", style="primary", callback_data=f"chm_confsettings_{channel_id}",
              icon_custom_emoji_id="5472019095106886003")],
        [_btn("⚙️ إعدادات التحكم بالقناة", style="primary", callback_data=f"chm_ctrl_{channel_id}")],
        [_btn("🎡 روليت القناة", style="primary", callback_data=f"chm_roul_{channel_id}")],
        [_btn("رجوع", style="danger", callback_data="chm_panel",
              icon_custom_emoji_id="5253997076169115797")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _channel_manage_text(ch: dict) -> str:
    name  = ch["title"] or "بدون اسم"
    uname = f"@{ch['username']}" if ch.get("username") else "بدون يوزر"
    kick  = "🟢 مفعّل" if ch["kick_leavers"]          else "🔴 معطّل"
    fwd   = "🟢 مفعّل" if ch.get("forward_confess")   else "🔴 معطّل"

    return (
        f"{E.LOUDSPEAKER} <b>إدارة القناة</b>\n"
        f"<blockquote><b>{name}</b>  {uname}</blockquote>\n\n"

        f"{E.MAIL} <b>إعدادات صارحني</b>\n"
        "<blockquote>"
        f"صندوق الاعترافات المجهولة\n"
        f"التحويل للقناة: {fwd}"
        "</blockquote>\n\n"

        f"{E.SETTINGS} <b>إعدادات التحكم بالقناة</b>\n"
        "<blockquote>"
        f"حظر المغادرين: {kick}\n"
        "إحصائيات، ربط / إلغاء ربط"
        "</blockquote>"
    )


# ─────────────────────────────────────────────
# شاشة إعدادات صارحني
# ─────────────────────────────────────────────

def _confession_settings_kb(ch: dict) -> InlineKeyboardMarkup:
    channel_id = ch["channel_id"]
    fwd = ch.get("forward_confess", False)

    rows = [
        _toggle_row(
            "📤 تحويل للقناة", fwd,
            f"chm_fwdconf_on_{channel_id}",
            f"chm_fwdconf_off_{channel_id}",
        ),
        [
            _btn("الإحصائيات", style="primary", callback_data=f"chm_cst_{channel_id}",
                 icon_custom_emoji_id="5431577498364158238"),
            _btn("📋 المحظورين", style="primary", callback_data=f"chm_cbl_{channel_id}"),
        ],
        [
            _btn("⏸️ تشغيل/إيقاف", style="primary", callback_data=f"chm_ctg_{channel_id}"),
            _btn("رابط الصندوق", style="primary", callback_data="conf_link_panel",
                 icon_custom_emoji_id="5271604874419647061"),
        ],
        [
            _btn("✏️ تعديل نص المنشور", style="primary", callback_data=f"chm_edit_post_{channel_id}"),
            _btn("انشر في القناة", style="primary", callback_data=f"chm_publish_confess_{channel_id}",
                 icon_custom_emoji_id="5433614747381538714"),
        ],
        [_btn("فلترة المحتوى المقبول", style="primary", callback_data=f"chm_filter_{channel_id}",
              icon_custom_emoji_id="5462882007451185227")],
        [_btn("رجوع", style="danger", callback_data=f"chm_manage_{channel_id}",
              icon_custom_emoji_id="5253997076169115797")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _confession_settings_text(ch: dict) -> str:
    name      = ch["title"] or "بدون اسم"
    uname     = f"@{ch['username']}" if ch.get("username") else "بدون يوزر"
    fwd_status = "🟢 مفعّل" if ch.get("forward_confess") else "🔴 معطّل"

    return (
        f"{E.MAIL} <b>إعدادات صارحني</b>\n"
        f"<blockquote>{E.LOUDSPEAKER} <b>{name}</b>  {uname}</blockquote>\n\n"

        f"{E.BROADCAST} <b>تحويل الاعترافات للقناة</b>\n"
        "<blockquote>"
        "كل اعتراف يصلك يُنشر تلقائياً في قناتك بشكل مجهول.\n"
        f"الحالة: {fwd_status}"
        "</blockquote>\n\n"

        f"{E.CHART} <b>الإحصائيات والمحظورين</b>\n"
        "<blockquote>"
        "تابع عدد الاعترافات الواردة وأدر قائمة المحظورين من صندوقك."
        "</blockquote>\n\n"

        f"{E.BELL} <b>تشغيل / إيقاف الصندوق</b>\n"
        "<blockquote>"
        "إيقاف الصندوق مؤقتاً يمنع استقبال أي اعترافات جديدة."
        "</blockquote>\n\n"

        f"{E.LINK} <b>رابط الصندوق</b>\n"
        "<blockquote>"
        "رابط صندوقك الشخصي — شاركه في قناتك أو ثبّته كمنشور."
        "</blockquote>\n\n"

        f"{E.PENCIL} <b>تعديل نص المنشور</b>\n"
        "<blockquote>"
        "خصّص الرسالة التي تظهر مع رابط صندوقك عند النشر.\n"
        "تنطبق أيضاً على نتيجة الإنلاين عند مشاركة الصندوق."
        "</blockquote>\n\n"

        f"{E.MEGAPHONE} <b>انشر الصندوق في القناة</b>\n"
        "<blockquote>"
        "ينشر منشوراً جاهزاً في قناتك بزر مباشر لصندوقك."
        "</blockquote>\n\n"

        f"{E.NO} <b>فلترة المحتوى المقبول</b>\n"
        "<blockquote>"
        "تحكم بأنواع الرسائل التي يقبلها صندوقك:\n"
        "ملصقات، صوتيات، فيديوهات، صور، ملفات، GIF، وأكثر."
        "</blockquote>\n\n"

        f"{E.LINK} <b>فلترة الروابط</b>\n"
        "<blockquote>"
        "منع إرسال أي رابط أو يوزر أو موقع ضمن الاعترافات النصية."
        "</blockquote>"
    )


def _confession_filter_text(ch: dict, blocked: set, block_links: bool = False) -> str:
    name  = ch["title"] or "بدون اسم"
    uname = f"@{ch['username']}" if ch.get("username") else "بدون يوزر"
    lines = []
    for type_key, type_name in _FILTER_TYPES:
        status = "🔴 مقفل" if type_key in blocked else "🟢 مفتوح"
        lines.append(f"{type_name}  —  {status}")
    link_status = "🔴 مقفل" if block_links else "🟢 مفتوح"
    lines.append(f'<tg-emoji emoji-id="5271604874419647061">🔗</tg-emoji> الروابط واليوزرات  —  {link_status}')
    types_block = "\n".join(lines)
    return (
        f"🚫 <b>فلترة المحتوى المقبول</b>\n"
        f"<blockquote>📣 <b>{name}</b>  {uname}</blockquote>\n\n"
        "<blockquote>"
        f"{types_block}"
        "</blockquote>\n\n"
        "اضغط على أي نوع لتفعيل أو إيقاف قبوله.\n"
        "🟢 مفتوح = يُقبل  |  🔴 مقفل = يُرفض"
    )


def _confession_filter_kb(channel_id: int, blocked: set, block_links: bool = False) -> InlineKeyboardMarkup:
    all_types = list(_FILTER_TYPES) + [("links", "الروابط واليوزرات")]
    rows = []
    pair = []
    for type_key, type_name in all_types:
        if type_key == "links":
            icon = "🔴" if block_links else "🟢"
            cb = f"chm_flt_links_{channel_id}"
            style = "danger" if block_links else "success"
            pair.append(_btn(f"{icon} {type_name}", style=style, callback_data=cb,
                             icon_custom_emoji_id="5271604874419647061"))
        else:
            icon = "🔴" if type_key in blocked else "🟢"
            cb = f"chm_flt_{type_key}_{channel_id}"
            style = "danger" if type_key in blocked else "success"
            pair.append(_btn(f"{icon} {type_name}", style=style, callback_data=cb))
        if len(pair) == 2:
            rows.append(pair)
            pair = []
    if pair:
        rows.append(pair)
    rows.append([_btn("🔙 رجوع", style="danger", callback_data=f"chm_confsettings_{channel_id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ─────────────────────────────────────────────
# شاشة إعدادات التحكم بالقناة
# ─────────────────────────────────────────────

def _channel_control_kb(ch: dict) -> InlineKeyboardMarkup:
    channel_id = ch["channel_id"]
    kick = ch["kick_leavers"]
    welcome_enabled = ch.get("welcome_enabled", False)
    farewell_enabled = ch.get("farewell_enabled", False)
    weekly_report = ch.get("weekly_report", False)
    scheduled_enabled = ch.get("scheduled_enabled", False)
    milestone = ch.get("notify_milestone", 0)
    milestone_label = f"🔔 إشعار عند {milestone:,}" if milestone else "🔔 إشعار المشتركين"

    rows = [
        _toggle_row("🚫 حظر المغادرين", kick,
                    f"chm_kick_on_{channel_id}", f"chm_kick_off_{channel_id}"),
        _toggle_row("👋 رسالة الترحيب", welcome_enabled,
                    f"chm_wel_on_{channel_id}", f"chm_wel_off_{channel_id}"),
        [
            _btn("✏️ تعديل رسالة الترحيب", style="primary", callback_data=f"chm_wel_edit_{channel_id}"),
            _btn("🗑 مسح", style="danger", callback_data=f"chm_wel_del_{channel_id}"),
        ],
        _toggle_row("🚪 رسالة الوداع", farewell_enabled,
                    f"chm_far_on_{channel_id}", f"chm_far_off_{channel_id}"),
        [
            _btn("✏️ تعديل رسالة الوداع", style="primary", callback_data=f"chm_far_edit_{channel_id}"),
            _btn("🗑 مسح", style="danger", callback_data=f"chm_far_del_{channel_id}"),
        ],
        _toggle_row("📈 تقرير أسبوعي", weekly_report,
                    f"chm_wrep_on_{channel_id}", f"chm_wrep_off_{channel_id}"),
        _toggle_row("📅 نشر مجدول", scheduled_enabled,
                    f"chm_sch_on_{channel_id}", f"chm_sch_off_{channel_id}"),
        [_btn("⚙️ إدارة النشر المجدول", style="primary", callback_data=f"chm_sch_manage_{channel_id}")],
        [
            _btn(milestone_label, style="primary", callback_data=f"chm_mile_{channel_id}"),
            _btn("📋 المحظورون", style="primary", callback_data=f"chm_banned_{channel_id}"),
        ],
        [_btn("إحصائيات القناة", style="primary", callback_data=f"chm_stats_{channel_id}",
              icon_custom_emoji_id="5431577498364158238")],
        [_btn("🗑 إلغاء ربط القناة", style="danger", callback_data=f"chm_unlink_{channel_id}")],
        [_btn("رجوع", style="danger", callback_data=f"chm_manage_{channel_id}",
              icon_custom_emoji_id="5253997076169115797")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _channel_control_text(ch: dict) -> str:
    name  = ch["title"] or "بدون اسم"
    uname = f"@{ch['username']}" if ch.get("username") else "بدون يوزر"
    kick_s     = "🟢 مفعّل" if ch["kick_leavers"]         else "🔴 معطّل"
    welcome_s  = "🟢 مفعّل" if ch.get("welcome_enabled")  else "🔴 معطّل"
    farewell_s = "🟢 مفعّل" if ch.get("farewell_enabled") else "🔴 معطّل"
    weekly_s   = "🟢 مفعّل" if ch.get("weekly_report")    else "🔴 معطّل"
    sched_s    = "🟢 مفعّل" if ch.get("scheduled_enabled") else "🔴 معطّل"
    milestone  = ch.get("notify_milestone", 0)
    mile_line  = f"{milestone:,} مشترك" if milestone else "غير محدد"
    sched_int  = {"daily": "يومياً", "weekly": "أسبوعياً", "monthly": "شهرياً"}.get(
        ch.get("scheduled_interval", "daily"), "يومياً"
    )

    return (
        f"{E.SETTINGS} <b>إعدادات التحكم بالقناة</b>\n"
        f"<blockquote>{E.LOUDSPEAKER} <b>{name}</b>  {uname}</blockquote>\n\n"

        f"{E.NO} <b>حظر المغادرين:</b> " + kick_s + "\n"
        "<blockquote>يحظر تلقائياً كل من يغادر القناة.</blockquote>\n\n"

        f"{E.WAVE} <b>رسالة الترحيب:</b> " + welcome_s + "\n"
        "<blockquote>رسالة خاصة تلقائية للمشتركين الجدد.</blockquote>\n\n"

        f"{E.DOOR} <b>رسالة الوداع:</b> " + farewell_s + "\n"
        "<blockquote>رسالة تُنشر في القناة عند مغادرة أحد.</blockquote>\n\n"

        f"{E.CHART_UP} <b>تقرير أسبوعي:</b> " + weekly_s + "\n"
        "<blockquote>تقرير إحصائيات يُرسل لك كل أسبوع.</blockquote>\n\n"

        f"{E.CALENDAR} <b>نشر مجدول:</b> " + sched_s + f"  ({sched_int})\n"
        "<blockquote>ينشر رسالة في القناة بشكل دوري تلقائياً.</blockquote>\n\n"

        f"{E.BELL} <b>إشعار المشتركين — الهدف:</b> " + mile_line
    )


# ─────────────────────────────────────────────
# معالجات الأحداث
# ─────────────────────────────────────────────

def _scheduled_manage_text(ch: dict) -> str:
    name = ch.get("title") or "القناة"
    uname = f"  @{ch['username']}" if ch.get("username") else ""
    msg_raw = ch.get("scheduled_msg") or ""
    msg_preview = msg_raw[:280] if msg_raw else "لم تُعيَّن بعد"
    interval_label = {"daily": "📆 يومياً", "weekly": "📅 أسبوعياً", "monthly": "🗓 شهرياً"}.get(
        ch.get("scheduled_interval", "daily"), "📆 يومياً"
    )
    sch_time = ch.get("scheduled_time", "09:00")
    status = "🟢 مفعّل" if ch.get("scheduled_enabled") else "🔴 معطّل"
    return (
        f"📅 <b>إدارة النشر المجدول</b>\n"
        f"<blockquote>📣 <b>{name}</b>{uname}</blockquote>\n\n"
        f"<b>الحالة:</b> {status}\n"
        f"<b>التكرار:</b> {interval_label}\n"
        f"<b>الوقت:</b> 🕐 {sch_time}\n\n"
        f"<b>📝 الرسالة:</b>\n"
        f"<blockquote>{msg_preview if msg_preview else 'لم تُعيَّن بعد'}</blockquote>\n\n"
        "👇 <i>اضغط على أي زر لتعديل الإعداد المطلوب</i>"
    )


def _scheduled_manage_kb(ch: dict) -> InlineKeyboardMarkup:
    channel_id = ch["channel_id"]
    cur_int = ch.get("scheduled_interval", "daily")
    cur_time = ch.get("scheduled_time", "09:00")

    def v(cond: bool) -> str:
        return "✅ " if cond else ""

    hours = [("06", "06:00"), ("08", "08:00"), ("10", "10:00"), ("12", "12:00"),
             ("14", "14:00"), ("16", "16:00"), ("18", "18:00"), ("20", "20:00"),
             ("22", "22:00")]

    def _sch_style(active: bool) -> str:
        return "success" if active else "primary"

    rows = [
        [_btn("✏️ تعديل نص الرسالة", style="primary", callback_data=f"chm_sch_msg_{channel_id}")],
        [
            _btn(f"{v(cur_int=='daily')}📆 يومياً",    style=_sch_style(cur_int=='daily'),   callback_data=f"chm_sch_int_daily_{channel_id}"),
            _btn(f"{v(cur_int=='weekly')}📅 أسبوعياً", style=_sch_style(cur_int=='weekly'),  callback_data=f"chm_sch_int_weekly_{channel_id}"),
            _btn(f"{v(cur_int=='monthly')}🗓 شهرياً",  style=_sch_style(cur_int=='monthly'), callback_data=f"chm_sch_int_monthly_{channel_id}"),
        ],
        [
            _btn(f"{v(cur_time==f'{h}:00')}🕐 {lbl}", style=_sch_style(cur_time==f'{h}:00'), callback_data=f"chm_sch_time_{h}_{channel_id}")
            for h, lbl in hours[:3]
        ],
        [
            _btn(f"{v(cur_time==f'{h}:00')}🕐 {lbl}", style=_sch_style(cur_time==f'{h}:00'), callback_data=f"chm_sch_time_{h}_{channel_id}")
            for h, lbl in hours[3:6]
        ],
        [
            _btn(f"{v(cur_time==f'{h}:00')}🕐 {lbl}", style=_sch_style(cur_time==f'{h}:00'), callback_data=f"chm_sch_time_{h}_{channel_id}")
            for h, lbl in hours[6:]
        ],
        [_btn("🗑 حذف إعداد النشر المجدول", style="danger", callback_data=f"chm_sch_del_{channel_id}")],
        [_btn("رجوع", style="danger", callback_data=f"chm_ctrl_{channel_id}",
              icon_custom_emoji_id="5253997076169115797")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def register_channel_manager_handlers(dp, bot):

    # ── زر التسمية (لا يفعل شيئاً) ───────────
    @dp.callback_query(F.data == "chm_noop")
    async def chm_noop(cb: CallbackQuery):
        await cb.answer()

    # ── ربط قناة موجودة ───────────────────────
    @dp.callback_query(F.data == "chm_link_existing")
    async def chm_link_existing(cb: CallbackQuery, state: FSMContext):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        await state.set_state(ChannelStates.waiting_channel_input)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [_btn("❌ إلغاء", style="danger", callback_data="chm_link_cancel")]
        ])
        try:
            await cb.message.edit_text(
                '<tg-emoji emoji-id="5271604874419647061">🔗</tg-emoji> <b>ربط قناة موجودة</b>\n\n'
                "<blockquote>"
                "أرسل <b>@username</b> للقناة التي أضفت البوت إليها مسبقاً،\n"
                "أو أرسل <b>معرّفها الرقمي</b> (يبدأ بـ -100).\n\n"
                "مثال: <code>@mychannel</code>"
                "</blockquote>",
                reply_markup=kb,
                parse_mode="HTML"
            )
        except Exception:
            await cb.message.answer(
                '<tg-emoji emoji-id="5271604874419647061">🔗</tg-emoji> <b>ربط قناة موجودة</b>\n\n'
                "أرسل @username للقناة أو معرّفها الرقمي.",
                reply_markup=kb,
                parse_mode="HTML"
            )
        await cb.answer()

    @dp.callback_query(F.data == "chm_link_cancel")
    async def chm_link_cancel(cb: CallbackQuery, state: FSMContext):
        await state.clear()
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        channels = await get_user_channels(cb.from_user.id)
        try:
            await cb.message.edit_text(
                _channels_panel_text(channels),
                reply_markup=_channels_panel_kb(channels),
                parse_mode="HTML"
            )
        except Exception:
            pass
        await cb.answer()

    @dp.message(ChannelStates.waiting_channel_input)
    async def chm_receive_channel(msg: Message, state: FSMContext):
        if not msg.from_user or not msg.text:
            return

        user_id = msg.from_user.id
        raw = msg.text.strip()

        # تحديد معرف القناة — نعالج جميع الصيغ الممكنة
        def _parse_channel_ref(text: str) -> str:
            import re
            # https://t.me/username أو https://t.me/+hash
            m = re.match(r"https?://t\.me/([^\s/?]+)", text)
            if m:
                slug = m.group(1)
                if slug.startswith("+"):
                    return text  # رابط دعوة — نتركه كما هو
                return f"@{slug}"
            # tg://chat?id=123456 أو tg://resolve?domain=username
            m = re.match(r"tg://chat\?id=(-?\d+)", text)
            if m:
                cid = int(m.group(1))
                return str(cid) if cid < 0 else f"-100{cid}"
            m = re.match(r"tg://resolve\?domain=([^\s&]+)", text)
            if m:
                return f"@{m.group(1)}"
            # معرف رقمي سالب كامل مثل -1002645898557
            if re.match(r"^-100\d+$", text):
                return text
            # معرف رقمي موجب فقط مثل 2645898557 (قناة خاصة)
            if re.match(r"^\d+$", text):
                return f"-100{text}"
            # معرف رقمي سالب بدون بادئة -100 مثل -2645898557
            if re.match(r"^-\d+$", text):
                return text
            # @username
            if text.startswith("@"):
                return text
            # username بدون @
            return f"@{text}"

        channel_ref = _parse_channel_ref(raw)

        wait_msg = await msg.answer("⏳ جاري التحقق من القناة...")

        try:
            chat = await bot.get_chat(channel_ref)
        except Exception as e:
            logger.warning(f"[LINK CHANNEL] get_chat({channel_ref!r}) failed: {e}")
            # إذا كان المعرف رقمياً فمعناه البوت غير مشرف أو القناة غير موجودة
            is_numeric = channel_ref.lstrip("-").isdigit()
            if is_numeric:
                hint = (
                    "• تأكد أن البوت <b>مشرف</b> في القناة\n"
                    "• تأكد أن المعرف الرقمي صحيح (يبدأ بـ -100 للقنوات)\n"
                    f"• المعرف الذي جُرِّب: <code>{channel_ref}</code>"
                )
            else:
                hint = (
                    "• تأكد أن @username صحيح وأن القناة عامة\n"
                    "• أو أرسل المعرف الرقمي للقناة (يبدأ بـ -100)\n"
                    f"• المعرف الذي جُرِّب: <code>{channel_ref}</code>"
                )
            await wait_msg.edit_text(
                "❌ <b>لم يتم العثور على القناة</b>\n\n"
                f"<blockquote>{hint}\n\nأرسل مجدداً أو اضغط إلغاء.</blockquote>",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [_btn("❌ إلغاء", style="danger", callback_data="chm_link_cancel")]
                ]),
                parse_mode="HTML"
            )
            return

        if chat.type != "channel":
            await wait_msg.edit_text(
                "❌ هذا ليس قناة. أرسل @username لقناة تيليغرام.",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [_btn("❌ إلغاء", style="danger", callback_data="chm_link_cancel")]
                ]),
                parse_mode="HTML"
            )
            return

        # التحقق أن البوت مشرف في القناة
        try:
            bot_me = await bot.get_me()
            bot_member = await bot.get_chat_member(chat.id, bot_me.id)
            is_admin = bot_member.status == "administrator"
        except Exception as e:
            logger.warning(f"[LINK CHANNEL] get_chat_member failed for {chat.id}: {e}")
            is_admin = False

        if not is_admin:
            await wait_msg.edit_text(
                "⚠️ <b>البوت ليس مشرفاً في هذه القناة</b>\n\n"
                "<blockquote>"
                "يجب إضافة البوت كمشرف في القناة أولاً.\n\n"
                "① اضغط الزر أدناه لإضافته\n"
                "② امنحه صلاحية <b>نشر الرسائل</b> و<b>حظر الأعضاء</b>\n"
                "③ أرسل @username أو المعرف الرقمي مجدداً"
                "</blockquote>",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [_btn("➕ إضافة البوت كمشرف", style="success", url=_add_channel_url())],
                    [_btn("❌ إلغاء", style="danger", callback_data="chm_link_cancel")],
                ]),
                parse_mode="HTML"
            )
            return

        # تسجيل القناة
        await link_channel(user_id, chat.id, chat.title or "", chat.username)
        await state.clear()

        ch = {
            "user_id": user_id,
            "channel_id": chat.id,
            "title": chat.title or "",
            "username": chat.username,
            "kick_leavers": False,
            "forward_confess": False,
        }
        await wait_msg.edit_text(
            "✅ <b>تم ربط القناة بنجاح!</b>\n\n"
            + _channel_manage_text(ch),
            reply_markup=_channel_manage_kb(ch),
            parse_mode="HTML"
        )

    # ── فتح لوحة القنوات ─────────────────────
    @dp.callback_query(F.data == "chm_panel")
    async def chm_panel(cb: CallbackQuery, state: FSMContext):
        await state.clear()
        if not cb.from_user or not cb.message:
            await cb.answer()
            return

        channels = await get_user_channels(cb.from_user.id)
        text = _channels_panel_text(channels)
        kb = _channels_panel_kb(channels)

        try:
            await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        except Exception:
            await cb.message.answer(text, reply_markup=kb, parse_mode="HTML")
        await cb.answer()

    # ── إدارة قناة محددة ──────────────────────
    @dp.callback_query(F.data.startswith("chm_manage_"))
    async def chm_manage(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return

        try:
            channel_id = int(cb.data.split("_", 2)[2])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return

        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            await cb.answer("❌ لا تملك صلاحية إدارة هذه القناة", show_alert=True)
            return

        try:
            await cb.message.edit_text(
                _channel_manage_text(ch),
                reply_markup=_channel_manage_kb(ch),
                parse_mode="HTML"
            )
        except Exception as _e:
            _txt = _channel_manage_text(ch)
            _kb  = _channel_manage_kb(ch)
            if "DOCUMENT_INVALID" in str(_e):
                _txt = strip_custom_emojis(_txt)
            try:
                await cb.message.edit_text(_txt, reply_markup=_kb, parse_mode="HTML")
            except Exception:
                try:
                    await cb.message.answer(_txt, reply_markup=_kb, parse_mode="HTML")
                except Exception:
                    pass
        await cb.answer()

    # ── شاشة إعدادات التحكم بالقناة ──────────
    @dp.callback_query(F.data.startswith("chm_ctrl_"))
    async def chm_ctrl(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 2)[2])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return

        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            await cb.answer("❌ لا تملك صلاحية إدارة هذه القناة", show_alert=True)
            return

        try:
            await cb.message.edit_text(
                _channel_control_text(ch),
                reply_markup=_channel_control_kb(ch),
                parse_mode="HTML"
            )
        except Exception:
            await cb.message.answer(
                _channel_control_text(ch),
                reply_markup=_channel_control_kb(ch),
                parse_mode="HTML"
            )
        await cb.answer()

    # ── شاشة إعدادات صارحني ───────────────────
    @dp.callback_query(F.data.startswith("chm_confsettings_"))
    async def chm_confsettings(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 2)[2])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return

        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            await cb.answer("❌ لا تملك صلاحية إدارة هذه القناة", show_alert=True)
            return

        try:
            await cb.message.edit_text(
                _confession_settings_text(ch),
                reply_markup=_confession_settings_kb(ch),
                parse_mode="HTML"
            )
        except Exception:
            await cb.message.answer(
                _confession_settings_text(ch),
                reply_markup=_confession_settings_kb(ch),
                parse_mode="HTML"
            )
        await cb.answer()

    # ── تعديل نص منشور صارحني ─────────────────
    @dp.callback_query(F.data.startswith("chm_edit_post_"))
    async def chm_edit_post(cb: CallbackQuery, state: FSMContext):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return

        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            await cb.answer("❌ لا تملك صلاحية", show_alert=True)
            return

        current_text = await get_confess_post_text(channel_id)
        await state.set_state(ChannelStates.waiting_confess_post_text)
        await state.update_data(edit_post_channel_id=channel_id)

        cancel_kb = InlineKeyboardMarkup(inline_keyboard=[
            [_btn("🔄 استعادة النص الافتراضي", style="primary", callback_data=f"chm_reset_post_{channel_id}")],
            [_btn("❌ إلغاء", style="danger", callback_data=f"chm_confsettings_{channel_id}")],
        ])

        try:
            await cb.message.edit_text(
                "✏️ <b>تعديل نص صندوق صارحني</b>\n\n"
                "هذا هو النص الذي يظهر عند مشاركة صندوقك في المجموعات والقنوات.\n\n"
                "<b>النص الحالي:</b>\n"
                f"{current_text}\n\n"
                "─────────────────\n"
                '<tg-emoji emoji-id="5253742260054409879">💬</tg-emoji> <b>أرسل النص الجديد الآن</b>\n\n'
                "✨ <b>التنسيق المدعوم:</b>\n"
                "نسّق نصك مباشرةً من التطبيق (عريض، مائل، مسطّر، اقتباس…) وسيُحفظ تلقائياً.\n\n"
                "⭐ <b>الرموز التعبيرية المتحركة مدعومة!</b>\n"
                "<i>أضف رموزاً متحركة مميزة وستظهر بشكل صحيح عند النشر.</i>",
                reply_markup=cancel_kb,
                parse_mode="HTML",
            )
        except Exception:
            await cb.message.answer(
                "✏️ <b>تعديل نص صندوق صارحني</b>\n\n"
                "هذا هو النص الذي يظهر عند مشاركة صندوقك في المجموعات والقنوات.\n\n"
                "<b>النص الحالي:</b>\n"
                f"{current_text}\n\n"
                "─────────────────\n"
                '<tg-emoji emoji-id="5253742260054409879">💬</tg-emoji> <b>أرسل النص الجديد الآن</b>\n\n'
                "✨ <b>التنسيق المدعوم:</b>\n"
                "نسّق نصك مباشرةً من التطبيق (عريض، مائل، مسطّر، اقتباس…) وسيُحفظ تلقائياً.\n\n"
                "⭐ <b>الرموز التعبيرية المتحركة مدعومة!</b>\n"
                "<i>أضف رموزاً متحركة مميزة وستظهر بشكل صحيح عند النشر.</i>",
                reply_markup=cancel_kb,
                parse_mode="HTML",
            )
        await cb.answer()

    @dp.message(ChannelStates.waiting_confess_post_text)
    async def chm_receive_post_text(msg: Message, state: FSMContext):
        if not msg.from_user or not (msg.text or msg.html_text):
            return
        data = await state.get_data()
        channel_id = data.get("edit_post_channel_id")
        if not channel_id:
            await state.clear()
            return

        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != msg.from_user.id:
            await state.clear()
            return

        # html_text يحفظ الإيموجيات المميزة (<tg-emoji>) والاقتباس القابل للطي (<blockquote expandable>)
        new_text = (msg.html_text or msg.text or "").strip()
        # الحد بناءً على النص العادي بدون tags
        if len(msg.text or "") > 1000:
            await msg.answer("❌ النص طويل جداً، الحد الأقصى 1000 حرف. أرسل نصاً أقصر.")
            return

        await set_confess_post_text(channel_id, new_text)
        await state.clear()

        confirm_kb = InlineKeyboardMarkup(inline_keyboard=[
            [_btn("🔙 رجوع لإعدادات صارحني", style="danger", callback_data=f"chm_confsettings_{channel_id}")],
        ])
        await msg.answer(
            "✅ <b>تم حفظ النص الجديد!</b>\n\n"
            "<b>معاينة المنشور:</b>\n"
            f"{new_text}",
            reply_markup=confirm_kb,
            parse_mode="HTML",
        )

    @dp.callback_query(F.data.startswith("chm_reset_post_"))
    async def chm_reset_post(cb: CallbackQuery, state: FSMContext):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer()
            return

        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            await cb.answer("❌ لا تملك صلاحية", show_alert=True)
            return

        await set_confess_post_text(channel_id, DEFAULT_CONFESS_POST_TEXT)
        await state.clear()
        await cb.answer("✅ تم استعادة النص الافتراضي", show_alert=True)

        try:
            await cb.message.edit_text(
                _confession_settings_text(ch),
                reply_markup=_confession_settings_kb(ch),
                parse_mode="HTML",
            )
        except Exception:
            pass

    # ── نشر صندوق صارحني في القناة ────────────
    @dp.callback_query(F.data.startswith("chm_publish_confess_"))
    async def chm_publish_confess(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer("❌ بيانات غير صحيحة", show_alert=True)
            return

        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            await cb.answer("❌ لا تملك صلاحية إدارة هذه القناة", show_alert=True)
            return

        from SCR.games.confession.game import (
            get_or_create_confession_box,
            get_confession_box_link,
        )
        from SCR.games.common import get_bot_username

        try:
            box = await get_or_create_confession_box(
                cb.from_user.id,
                cb.from_user.username,
                cb.from_user.first_name,
            )
            bot_username = await get_bot_username()
            link = get_confession_box_link(bot_username, box["public_code"])

            post_text = await get_confess_post_text(channel_id)

            post_kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(
                    text="💌 أرسل رسالة مجهولة",
                    url=link
                )]
            ])

            await bot.send_message(
                channel_id,
                post_text,
                parse_mode="HTML",
                reply_markup=post_kb,
            )

            await cb.answer("✅ تم نشر الصندوق في القناة بنجاح!", show_alert=True)

        except Exception as e:
            logger.error(f"[PUBLISH CONFESS] فشل نشر الصندوق في القناة {channel_id}: {e}")
            await cb.answer(
                "❌ فشل النشر. تأكد أن البوت مشرف في القناة وله صلاحية نشر الرسائل.",
                show_alert=True,
            )

    # ── شرح ميزة صارحني (قديم - للتوافق) ──────
    @dp.callback_query(F.data.startswith("chm_conf_"))
    async def chm_conf(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return

        try:
            channel_id = int(cb.data.split("_", 2)[2])
        except (ValueError, IndexError):
            await cb.answer()
            return

        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            await cb.answer("❌ لا تملك صلاحية", show_alert=True)
            return

        bot_info = await bot.get_me()
        box_link = (
            f"https://t.me/{bot_info.username}"
            f"?start={cb.from_user.id}"
        )

        text = (
            "💌 <b>إعداد صندوق صارحني لقناتك</b>\n\n"
            "صارحني يسمح لمتابعي قناتك بإرسال رسائل\n"
            "مجهولة تصلك مباشرة عبر البوت.\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "<b>📌 خطوات الإعداد:</b>\n\n"
            "① انسخ الرابط أدناه\n"
            "② أضفه في وصف قناتك أو ثبّته كمنشور\n"
            "③ سيتمكن متابعوك من الإرسال بشكل مجهول\n\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f'<tg-emoji emoji-id="5271604874419647061">🔗</tg-emoji> <b>رابط صارحني الخاص بك:</b>\n'
            f"<code>{box_link}</code>\n\n"
            "📥 ستصلك الرسائل هنا في المحادثة الخاصة مع البوت."
        )

        kb = InlineKeyboardMarkup(inline_keyboard=[
            [_btn("فتح رابط صارحني", style="primary", url=box_link, icon_custom_emoji_id="5271604874419647061")],
            [_btn("🔙 رجوع", style="danger", callback_data=f"chm_manage_{channel_id}")],
        ])

        try:
            await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        except Exception:
            await cb.message.answer(text, reply_markup=kb, parse_mode="HTML")
        await cb.answer()

    # ── إحصائيات القناة ───────────────────────
    @dp.callback_query(F.data.startswith("chm_stats_"))
    async def chm_stats(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 2)[2])
        except (ValueError, IndexError):
            await cb.answer()
            return

        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            await cb.answer("❌ لا تملك صلاحية", show_alert=True)
            return

        await cb.answer("⏳ جاري التحميل…")

        member_count = None
        try:
            member_count = await bot.get_chat_member_count(channel_id)
        except Exception:
            pass

        kicked = ch.get("kicked_count", 0)
        name = ch.get("title") or "القناة"
        uname = f"@{ch['username']}" if ch.get("username") else "بدون يوزر"
        linked_at = ch.get("linked_at", "—")

        members_line = f"{member_count:,} مشترك" if member_count is not None else "غير متاح"

        text = (
            f"📊 <b>إحصائيات القناة</b>\n"
            f"<blockquote>📣 <b>{name}</b>  {uname}</blockquote>\n\n"
            "<blockquote>"
            f"👥 <b>المشتركون:</b>  {members_line}\n"
            f"🚫 <b>المحظورون:</b>  {kicked:,} عضو\n"
            f"🗓 <b>تاريخ الربط:</b>  {str(linked_at)[:10]}"
            "</blockquote>"
        )

        kb = InlineKeyboardMarkup(inline_keyboard=[
            [_btn("🔙 رجوع", style="danger", callback_data=f"chm_manage_{channel_id}")]
        ])

        try:
            await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        except Exception:
            await cb.message.answer(text, reply_markup=kb, parse_mode="HTML")

    # ── عرض رابط صندوق صارحني ─────────────────
    @dp.callback_query(F.data == "conf_link_panel")
    async def conf_link_panel_handler(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        from SCR.games.confession.game import (
            get_or_create_confession_box,
            get_confession_box_link,
        )
        from SCR.games.common import get_bot_username
        box = await get_or_create_confession_box(
            cb.from_user.id,
            cb.from_user.username,
            cb.from_user.first_name,
        )
        bot_username = await get_bot_username()
        link = get_confession_box_link(bot_username, box["public_code"])
        text = (
            '<tg-emoji emoji-id="5271604874419647061">🔗</tg-emoji> <b>رابط صندوق صارحني:</b>\n\n'
            f"<code>{html.escape(link)}</code>\n\n"
            "انسخ الرابط وشاركه مع متابعيك ليرسلوا لك رسائل مجهولة."
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📤 مشاركة أونلاين", style="primary", switch_inline_query="")],
            [InlineKeyboardButton(text="🔙 رجوع", style="danger", callback_data="conf_owner_panel")],
        ])
        try:
            await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)
        except Exception:
            await cb.message.answer(text, reply_markup=kb, parse_mode="HTML", disable_web_page_preview=True)
        await cb.answer()

    # ── إحصائيات صارحني (من مدير القناة) ────────
    @dp.callback_query(F.data.startswith("chm_cst_"))
    async def chm_conf_stats(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 2)[2])
        except (ValueError, IndexError):
            await cb.answer()
            return
        from SCR.games.confession.game import (
            get_or_create_confession_box,
            send_confession_stats,
        )
        await get_or_create_confession_box(
            cb.from_user.id, cb.from_user.username, cb.from_user.first_name
        )
        await send_confession_stats(
            cb.message, cb.from_user.id,
            edit=True,
            back_callback=f"chm_confsettings_{channel_id}",
        )
        await cb.answer()

    # ── قائمة المحظورين (من مدير القناة) ─────────
    @dp.callback_query(F.data.startswith("chm_cbl_"))
    async def chm_conf_blocked(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 2)[2])
        except (ValueError, IndexError):
            await cb.answer()
            return
        from SCR.games.confession.game import (
            get_or_create_confession_box,
            send_blocked_users_list,
        )
        await get_or_create_confession_box(
            cb.from_user.id, cb.from_user.username, cb.from_user.first_name
        )
        await send_blocked_users_list(
            cb.message, cb.from_user.id,
            edit=True,
            back_callback=f"chm_confsettings_{channel_id}",
        )
        await cb.answer()

    # ── تشغيل/إيقاف الصندوق (من مدير القناة) ────
    @dp.callback_query(F.data.startswith("chm_ctg_"))
    async def chm_conf_toggle(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 2)[2])
        except (ValueError, IndexError):
            await cb.answer()
            return
        from SCR.games.confession.game import get_confession_box_by_owner, set_confession_box_enabled
        box = await get_confession_box_by_owner(cb.from_user.id)
        if not box:
            await cb.answer("لا يوجد لديك صندوق اعترافات بعد.", show_alert=True)
            return
        new_state = not box["is_enabled"]
        await set_confession_box_enabled(cb.from_user.id, new_state)
        status = "✅ تم تشغيل الصندوق" if new_state else "⏸️ تم إيقاف الصندوق مؤقتاً"
        await cb.answer(status, show_alert=True)
        ch = await get_channel_info(channel_id)
        if ch:
            try:
                await cb.message.edit_text(
                    _confession_settings_text(ch),
                    reply_markup=_confession_settings_kb(ch),
                    parse_mode="HTML",
                )
            except Exception:
                pass

    # ── تفعيل تحويل الاعترافات للقناة ─────────
    @dp.callback_query(F.data.startswith("chm_fwdconf_on_"))
    async def chm_fwdconf_on(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer()
            return

        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            await cb.answer("❌ لا تملك صلاحية", show_alert=True)
            return

        await set_forward_confess(channel_id, True)
        ch["forward_confess"] = True

        await cb.answer("✅ تم تفعيل تحويل الاعترافات للقناة", show_alert=True)
        try:
            await cb.message.edit_text(
                _confession_settings_text(ch),
                reply_markup=_confession_settings_kb(ch),
                parse_mode="HTML"
            )
        except Exception:
            pass

    # ── إيقاف تحويل الاعترافات للقناة ─────────
    @dp.callback_query(F.data.startswith("chm_fwdconf_off_"))
    async def chm_fwdconf_off(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer()
            return

        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            await cb.answer("❌ لا تملك صلاحية", show_alert=True)
            return

        await set_forward_confess(channel_id, False)
        ch["forward_confess"] = False

        await cb.answer("🔴 تم إيقاف تحويل الاعترافات للقناة", show_alert=True)
        try:
            await cb.message.edit_text(
                _confession_settings_text(ch),
                reply_markup=_confession_settings_kb(ch),
                parse_mode="HTML"
            )
        except Exception:
            pass

    # ── تفعيل حظر المغادرين ───────────────────
    @dp.callback_query(F.data.startswith("chm_kick_on_"))
    async def chm_kick_on(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer()
            return

        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            await cb.answer("❌ لا تملك صلاحية", show_alert=True)
            return

        await set_kick_leavers(channel_id, True)
        ch["kick_leavers"] = True

        await cb.answer("✅ تم تفعيل حظر المغادرين", show_alert=True)
        try:
            await cb.message.edit_text(
                _channel_control_text(ch),
                reply_markup=_channel_control_kb(ch),
                parse_mode="HTML"
            )
        except Exception:
            pass

    # ── إيقاف حظر المغادرين ───────────────────
    @dp.callback_query(F.data.startswith("chm_kick_off_"))
    async def chm_kick_off(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer()
            return

        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            await cb.answer("❌ لا تملك صلاحية", show_alert=True)
            return

        await set_kick_leavers(channel_id, False)
        ch["kick_leavers"] = False

        await cb.answer("🔴 تم إيقاف حظر المغادرين", show_alert=True)
        try:
            await cb.message.edit_text(
                _channel_control_text(ch),
                reply_markup=_channel_control_kb(ch),
                parse_mode="HTML"
            )
        except Exception:
            pass

    # ── إلغاء ربط قناة ────────────────────────
    @dp.callback_query(F.data.startswith("chm_unlink_") & ~F.data.startswith("chm_unlink_confirm_"))
    async def chm_unlink(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 2)[2])
        except (ValueError, IndexError):
            await cb.answer()
            return

        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            await cb.answer("❌ لا تملك صلاحية", show_alert=True)
            return

        name = ch.get("title") or "القناة"
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [_btn("✅ نعم، إلغاء الربط", style="danger", callback_data=f"chm_unlink_confirm_{channel_id}")],
            [_btn("❌ لا، تراجع", style="primary", callback_data=f"chm_manage_{channel_id}")],
        ])
        try:
            await cb.message.edit_text(
                f"⚠️ <b>تأكيد إلغاء الربط</b>\n\n"
                f"<blockquote>📣 <b>{name}</b></blockquote>\n\n"
                "سيتوقف البوت عن إدارة هذه القناة وستُحذف جميع إعداداتها نهائياً.",
                reply_markup=kb,
                parse_mode="HTML"
            )
        except Exception:
            pass
        await cb.answer()

    @dp.callback_query(F.data.startswith("chm_unlink_confirm_"))
    async def chm_unlink_confirm(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer()
            return

        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            await cb.answer("❌ لا تملك صلاحية", show_alert=True)
            return

        await unlink_channel(cb.from_user.id, channel_id)
        await cb.answer("✅ تم إلغاء ربط القناة بنجاح", show_alert=True)

        channels = await get_user_channels(cb.from_user.id)
        try:
            await cb.message.edit_text(
                _channels_panel_text(channels),
                reply_markup=_channels_panel_kb(channels),
                parse_mode="HTML"
            )
        except Exception:
            pass

    # ── شاشة فلترة المحتوى ────────────────────
    @dp.callback_query(F.data.startswith("chm_filter_") & ~F.data.func(lambda d: len(d.split("_")) > 2 and d.split("_")[2] in [t[0] for t in _FILTER_TYPES]))
    async def chm_filter_screen(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 2)[2])
        except (ValueError, IndexError):
            await cb.answer()
            return

        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            await cb.answer("❌ لا تملك صلاحية", show_alert=True)
            return

        blocked = await get_confession_blocked_types(cb.from_user.id)
        block_links = await get_confession_block_links(cb.from_user.id)
        try:
            await cb.message.edit_text(
                _confession_filter_text(ch, blocked, block_links),
                reply_markup=_confession_filter_kb(channel_id, blocked, block_links),
                parse_mode="HTML"
            )
        except Exception:
            await cb.message.answer(
                _confession_filter_text(ch, blocked, block_links),
                reply_markup=_confession_filter_kb(channel_id, blocked, block_links),
                parse_mode="HTML"
            )
        await cb.answer()

    # ── تبديل فلترة الروابط (من داخل شاشة فلترة المحتوى) ──
    @dp.callback_query(F.data.startswith("chm_flt_links_"))
    async def chm_flt_links_toggle(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            channel_id = int(cb.data.split("_", 3)[3])
        except (ValueError, IndexError):
            await cb.answer()
            return

        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            await cb.answer("❌ لا تملك صلاحية", show_alert=True)
            return

        now_blocked = await toggle_confession_block_links(cb.from_user.id)
        if now_blocked:
            await cb.answer("🔴 تم قفل الروابط واليوزرات", show_alert=False)
        else:
            await cb.answer("🟢 تم فتح الروابط واليوزرات", show_alert=False)

        blocked = await get_confession_blocked_types(cb.from_user.id)
        try:
            await cb.message.edit_text(
                _confession_filter_text(ch, blocked, now_blocked),
                reply_markup=_confession_filter_kb(channel_id, blocked, now_blocked),
                parse_mode="HTML"
            )
        except Exception:
            pass

    # ── تبديل حالة نوع محتوى ──────────────────
    @dp.callback_query(F.data.startswith("chm_flt_"))
    async def chm_filter_toggle(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            await cb.answer()
            return
        try:
            parts = cb.data.split("_")
            # format: chm_flt_{type}_{channel_id}
            # type may contain underscore (video_note), channel_id is last
            channel_id = int(parts[-1])
            type_key   = "_".join(parts[2:-1])
        except (ValueError, IndexError):
            await cb.answer()
            return

        valid_keys = {t[0] for t in _FILTER_TYPES}
        if type_key not in valid_keys:
            await cb.answer("❌ نوع غير صالح", show_alert=True)
            return

        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            await cb.answer("❌ لا تملك صلاحية", show_alert=True)
            return

        now_blocked = await toggle_confession_blocked_type(cb.from_user.id, type_key)
        type_name = next((n for k, n in _FILTER_TYPES if k == type_key), type_key)

        if now_blocked:
            await cb.answer(f"🔴 تم قفل {type_name}", show_alert=False)
        else:
            await cb.answer(f"🟢 تم فتح {type_name}", show_alert=False)

        blocked = await get_confession_blocked_types(cb.from_user.id)
        block_links = await get_confession_block_links(cb.from_user.id)
        try:
            await cb.message.edit_text(
                _confession_filter_text(ch, blocked, block_links),
                reply_markup=_confession_filter_kb(channel_id, blocked, block_links),
                parse_mode="HTML"
            )
        except Exception:
            pass

    # ══════════════════════════════════════════
    # 👋 رسالة الترحيب
    # ══════════════════════════════════════════

    async def _refresh_ctrl(cb: CallbackQuery, ch: dict):
        try:
            await cb.message.edit_text(_channel_control_text(ch),
                                       reply_markup=_channel_control_kb(ch), parse_mode="HTML")
        except Exception:
            pass

    @dp.callback_query(F.data.startswith("chm_wel_on_"))
    async def chm_wel_on(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        channel_id = int(cb.data.split("_", 3)[3])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        if not ch.get("welcome_msg"):
            return await cb.answer("⚠️ أضف رسالة الترحيب أولاً قبل التفعيل", show_alert=True)
        await set_welcome_enabled(channel_id, True)
        ch["welcome_enabled"] = True
        await cb.answer("👋 تم تفعيل رسالة الترحيب", show_alert=True)
        await _refresh_ctrl(cb, ch)

    @dp.callback_query(F.data.startswith("chm_wel_off_"))
    async def chm_wel_off(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        channel_id = int(cb.data.split("_", 3)[3])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        await set_welcome_enabled(channel_id, False)
        ch["welcome_enabled"] = False
        await cb.answer("🔴 تم إيقاف رسالة الترحيب")
        await _refresh_ctrl(cb, ch)

    @dp.callback_query(F.data.startswith("chm_wel_edit_"))
    async def chm_wel_edit(cb: CallbackQuery, state: FSMContext):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        channel_id = int(cb.data.split("_", 3)[3])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        await state.set_state(ChannelStates.waiting_welcome_msg)
        await state.update_data(chm_channel_id=channel_id)
        current = ch.get("welcome_msg") or "لم يتم تعيينها بعد"
        cancel_kb = InlineKeyboardMarkup(inline_keyboard=[
            [_btn("❌ إلغاء", style="danger", callback_data=f"chm_ctrl_{channel_id}")]
        ])
        try:
            await cb.message.edit_text(
                "👋 <b>تعديل رسالة الترحيب</b>\n\n"
                f"<b>الرسالة الحالية:</b>\n<blockquote>{current}</blockquote>\n\n"
                "📝 أرسل رسالة الترحيب الجديدة.\n"
                "<i>يمكنك استخدام {name} لاسم المشترك</i>",
                reply_markup=cancel_kb, parse_mode="HTML"
            )
        except Exception:
            await cb.message.answer(
                "👋 <b>تعديل رسالة الترحيب</b>\n\nأرسل الرسالة الجديدة:",
                reply_markup=cancel_kb, parse_mode="HTML"
            )
        await cb.answer()

    @dp.message(ChannelStates.waiting_welcome_msg)
    async def chm_receive_welcome(msg: Message, state: FSMContext):
        if not msg.from_user or not msg.text:
            return
        data = await state.get_data()
        channel_id = data.get("chm_channel_id")
        if not channel_id:
            return await state.clear()
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != msg.from_user.id:
            return await state.clear()
        text = msg.text.strip()
        if len(text) > 500:
            return await msg.answer("❌ النص طويل جداً، الحد الأقصى 500 حرف.")
        await set_welcome_msg(channel_id, text)
        await state.clear()
        await msg.answer(
            "✅ <b>تم حفظ رسالة الترحيب!</b>\n\n"
            f"<blockquote>{text}</blockquote>\n\n"
            "<i>فعّل الميزة من لوحة التحكم حتى تعمل.</i>",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [_btn("🔙 رجوع لإعدادات القناة", style="danger", callback_data=f"chm_ctrl_{channel_id}")]
            ]), parse_mode="HTML"
        )

    # ══════════════════════════════════════════
    # 🚪 رسالة الوداع
    # ══════════════════════════════════════════

    @dp.callback_query(F.data.startswith("chm_far_on_"))
    async def chm_far_on(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        channel_id = int(cb.data.split("_", 3)[3])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        if not ch.get("farewell_msg"):
            return await cb.answer("⚠️ أضف رسالة الوداع أولاً قبل التفعيل", show_alert=True)
        await set_farewell_enabled(channel_id, True)
        ch["farewell_enabled"] = True
        await cb.answer("🚪 تم تفعيل رسالة الوداع", show_alert=True)
        await _refresh_ctrl(cb, ch)

    @dp.callback_query(F.data.startswith("chm_far_off_"))
    async def chm_far_off(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        channel_id = int(cb.data.split("_", 3)[3])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        await set_farewell_enabled(channel_id, False)
        ch["farewell_enabled"] = False
        await cb.answer("🔴 تم إيقاف رسالة الوداع")
        await _refresh_ctrl(cb, ch)

    @dp.callback_query(F.data.startswith("chm_far_edit_"))
    async def chm_far_edit(cb: CallbackQuery, state: FSMContext):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        channel_id = int(cb.data.split("_", 3)[3])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        await state.set_state(ChannelStates.waiting_farewell_msg)
        await state.update_data(chm_channel_id=channel_id)
        current = ch.get("farewell_msg") or "لم يتم تعيينها بعد"
        cancel_kb = InlineKeyboardMarkup(inline_keyboard=[
            [_btn("❌ إلغاء", style="danger", callback_data=f"chm_ctrl_{channel_id}")]
        ])
        try:
            await cb.message.edit_text(
                "🚪 <b>تعديل رسالة الوداع</b>\n\n"
                f"<b>الرسالة الحالية:</b>\n<blockquote>{current}</blockquote>\n\n"
                "📝 أرسل رسالة الوداع الجديدة.\n"
                "<i>يمكنك استخدام {name} لاسم العضو المغادر</i>",
                reply_markup=cancel_kb, parse_mode="HTML"
            )
        except Exception:
            await cb.message.answer(
                "🚪 <b>تعديل رسالة الوداع</b>\n\nأرسل الرسالة الجديدة:",
                reply_markup=cancel_kb, parse_mode="HTML"
            )
        await cb.answer()

    @dp.message(ChannelStates.waiting_farewell_msg)
    async def chm_receive_farewell(msg: Message, state: FSMContext):
        if not msg.from_user or not msg.text:
            return
        data = await state.get_data()
        channel_id = data.get("chm_channel_id")
        if not channel_id:
            return await state.clear()
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != msg.from_user.id:
            return await state.clear()
        text = msg.text.strip()
        if len(text) > 500:
            return await msg.answer("❌ النص طويل جداً، الحد الأقصى 500 حرف.")
        await set_farewell_msg(channel_id, text)
        await state.clear()
        await msg.answer(
            "✅ <b>تم حفظ رسالة الوداع!</b>\n\n"
            f"<blockquote>{text}</blockquote>\n\n"
            "<i>فعّل الميزة من لوحة التحكم حتى تعمل.</i>",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [_btn("🔙 رجوع لإعدادات القناة", style="danger", callback_data=f"chm_ctrl_{channel_id}")]
            ]), parse_mode="HTML"
        )

    # ══════════════════════════════════════════
    # 📈 التقرير الأسبوعي
    # ══════════════════════════════════════════

    @dp.callback_query(F.data.startswith("chm_wrep_on_"))
    async def chm_wrep_on(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        channel_id = int(cb.data.split("_", 3)[3])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        await set_weekly_report(channel_id, True)
        ch["weekly_report"] = True
        await cb.answer("📈 تم تفعيل التقرير الأسبوعي", show_alert=True)
        await _refresh_ctrl(cb, ch)

    @dp.callback_query(F.data.startswith("chm_wrep_off_"))
    async def chm_wrep_off(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        channel_id = int(cb.data.split("_", 3)[3])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        await set_weekly_report(channel_id, False)
        ch["weekly_report"] = False
        await cb.answer("🔴 تم إيقاف التقرير الأسبوعي")
        await _refresh_ctrl(cb, ch)

    # ══════════════════════════════════════════
    # 🔔 إشعار بلوغ عدد المشتركين
    # ══════════════════════════════════════════

    @dp.callback_query(F.data.startswith("chm_mile_") & ~F.data.startswith("chm_mile_reset_"))
    async def chm_mile(cb: CallbackQuery, state: FSMContext):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        channel_id = int(cb.data.split("_", 2)[2])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        await state.set_state(ChannelStates.waiting_milestone)
        await state.update_data(chm_channel_id=channel_id)
        current = ch.get("notify_milestone", 0)
        current_line = f"الهدف الحالي: <b>{current:,}</b> مشترك" if current else "لم يتم تحديد هدف بعد"
        cancel_kb = InlineKeyboardMarkup(inline_keyboard=[
            [_btn("🗑 إلغاء الهدف", style="danger", callback_data=f"chm_mile_reset_{channel_id}")],
            [_btn("❌ إلغاء", style="danger", callback_data=f"chm_ctrl_{channel_id}")],
        ])
        try:
            await cb.message.edit_text(
                "🔔 <b>إشعار عند بلوغ عدد المشتركين</b>\n\n"
                f"<blockquote>{current_line}</blockquote>\n\n"
                "📝 أرسل الرقم الذي تريد الوصول إليه.\n"
                "<i>مثال: 1000</i>",
                reply_markup=cancel_kb, parse_mode="HTML"
            )
        except Exception:
            await cb.message.answer(
                "🔔 <b>إشعار عند بلوغ المشتركين</b>\n\nأرسل الرقم المستهدف:",
                reply_markup=cancel_kb, parse_mode="HTML"
            )
        await cb.answer()

    @dp.callback_query(F.data.startswith("chm_mile_reset_"))
    async def chm_mile_reset(cb: CallbackQuery, state: FSMContext):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        channel_id = int(cb.data.split("_", 3)[3])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        await set_notify_milestone(channel_id, 0)
        await state.clear()
        ch["notify_milestone"] = 0
        await cb.answer("🗑 تم إلغاء الهدف", show_alert=True)
        await _refresh_ctrl(cb, ch)

    @dp.message(ChannelStates.waiting_milestone)
    async def chm_receive_milestone(msg: Message, state: FSMContext):
        if not msg.from_user or not msg.text:
            return
        data = await state.get_data()
        channel_id = data.get("chm_channel_id")
        if not channel_id:
            return await state.clear()
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != msg.from_user.id:
            return await state.clear()
        try:
            target = int(msg.text.strip().replace(",", "").replace("،", ""))
            if target <= 0 or target > 10_000_000:
                raise ValueError
        except ValueError:
            return await msg.answer("❌ أرسل رقماً صحيحاً بين 1 و 10,000,000")
        await set_notify_milestone(channel_id, target)
        await state.clear()
        await msg.answer(
            f"✅ <b>تم تحديد الهدف: {target:,} مشترك</b>\n\n"
            "سيصلك إشعار فور وصول قناتك لهذا العدد 🎉",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [_btn("🔙 رجوع لإعدادات القناة", style="danger", callback_data=f"chm_ctrl_{channel_id}")]
            ]), parse_mode="HTML"
        )

    # ══════════════════════════════════════════
    # 📅 النشر المجدول
    # ══════════════════════════════════════════

    @dp.callback_query(F.data.startswith("chm_sch_on_"))
    async def chm_sch_on(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        channel_id = int(cb.data.split("_", 3)[3])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        if not ch.get("scheduled_msg"):
            return await cb.answer("⚠️ أعدّ النشر المجدول أولاً", show_alert=True)
        await set_scheduled_enabled(channel_id, True)
        ch["scheduled_enabled"] = True
        await cb.answer("📅 تم تفعيل النشر المجدول", show_alert=True)
        await _refresh_ctrl(cb, ch)

    @dp.callback_query(F.data.startswith("chm_sch_off_"))
    async def chm_sch_off(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        channel_id = int(cb.data.split("_", 3)[3])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        await set_scheduled_enabled(channel_id, False)
        ch["scheduled_enabled"] = False
        await cb.answer("🔴 تم إيقاف النشر المجدول")
        await _refresh_ctrl(cb, ch)

    # ─── شاشة إدارة النشر المجدول ────────────────
    @dp.callback_query(F.data.startswith("chm_sch_manage_"))
    async def chm_sch_manage(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        channel_id = int(cb.data.split("_", 3)[3])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        try:
            await cb.message.edit_text(
                _scheduled_manage_text(ch),
                reply_markup=_scheduled_manage_kb(ch),
                parse_mode="HTML"
            )
        except Exception:
            await cb.message.answer(
                _scheduled_manage_text(ch),
                reply_markup=_scheduled_manage_kb(ch),
                parse_mode="HTML"
            )
        await cb.answer()

    # ─── تعديل نص الرسالة المجدولة (يبدأ FSM) ────
    @dp.callback_query(F.data.startswith("chm_sch_msg_"))
    async def chm_sch_msg(cb: CallbackQuery, state: FSMContext):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        channel_id = int(cb.data.split("_", 3)[3])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        await state.set_state(ChannelStates.waiting_scheduled_msg)
        await state.update_data(chm_channel_id=channel_id)
        current = ch.get("scheduled_msg") or ""
        current_line = f"\n<b>الرسالة الحالية:</b>\n<blockquote>{current[:250]}</blockquote>\n" if current else ""
        cancel_kb = InlineKeyboardMarkup(inline_keyboard=[
            [_btn("❌ إلغاء", style="danger", callback_data=f"chm_sch_manage_{channel_id}")]
        ])
        try:
            await cb.message.edit_text(
                f"📝 <b>تعديل نص الرسالة المجدولة</b>\n{current_line}\n"
                "أرسل النص الجديد الذي تريد نشره دورياً في القناة:",
                reply_markup=cancel_kb, parse_mode="HTML"
            )
        except Exception:
            await cb.message.answer(
                "📝 <b>تعديل نص الرسالة المجدولة</b>\n\nأرسل النص الجديد:",
                reply_markup=cancel_kb, parse_mode="HTML"
            )
        await cb.answer()

    @dp.message(ChannelStates.waiting_scheduled_msg)
    async def chm_receive_scheduled_msg(msg: Message, state: FSMContext):
        if not msg.from_user or not msg.text:
            return
        data = await state.get_data()
        channel_id = data.get("chm_channel_id")
        if not channel_id:
            return await state.clear()
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != msg.from_user.id:
            return await state.clear()
        text = msg.text.strip()
        if len(text) > 2000:
            return await msg.answer("❌ النص طويل جداً، الحد الأقصى 2000 حرف.")
        await set_scheduled_msg_only(channel_id, text)
        await state.clear()
        ch = await get_channel_info(channel_id)
        await msg.answer(
            "✅ <b>تم حفظ نص الرسالة بنجاح!</b>\n\n" + _scheduled_manage_text(ch),
            reply_markup=_scheduled_manage_kb(ch),
            parse_mode="HTML"
        )

    # ─── تغيير التكرار (من شاشة الإدارة) ─────────
    @dp.callback_query(F.data.startswith("chm_sch_int_"))
    async def chm_sch_int(cb: CallbackQuery, state: FSMContext):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        parts = cb.data.split("_")
        interval = parts[3]
        channel_id = int(parts[4])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        await state.clear()
        await set_scheduled_interval_only(channel_id, interval)
        label_map = {"daily": "يومياً", "weekly": "أسبوعياً", "monthly": "شهرياً"}
        await cb.answer(f"✅ التكرار: {label_map.get(interval, interval)}")
        ch = await get_channel_info(channel_id)
        try:
            await cb.message.edit_text(
                _scheduled_manage_text(ch),
                reply_markup=_scheduled_manage_kb(ch),
                parse_mode="HTML"
            )
        except Exception:
            pass

    # ─── تغيير وقت النشر (من شاشة الإدارة) ──────
    @dp.callback_query(F.data.startswith("chm_sch_time_"))
    async def chm_sch_time(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        parts = cb.data.split("_")
        hour = parts[3]
        channel_id = int(parts[4])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        time_str = f"{hour}:00"
        await set_scheduled_time(channel_id, time_str)
        await cb.answer(f"✅ الوقت: {time_str}")
        ch = await get_channel_info(channel_id)
        try:
            await cb.message.edit_text(
                _scheduled_manage_text(ch),
                reply_markup=_scheduled_manage_kb(ch),
                parse_mode="HTML"
            )
        except Exception:
            pass

    # ─── حذف إعداد النشر المجدول بالكامل ─────────
    @dp.callback_query(F.data.startswith("chm_sch_del_"))
    async def chm_sch_del(cb: CallbackQuery, state: FSMContext):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        channel_id = int(cb.data.split("_", 3)[3])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        await clear_scheduled_post(channel_id)
        await state.clear()
        await cb.answer("🗑 تم حذف إعداد النشر المجدول", show_alert=True)
        ch = await get_channel_info(channel_id)
        try:
            await cb.message.edit_text(
                _scheduled_manage_text(ch),
                reply_markup=_scheduled_manage_kb(ch),
                parse_mode="HTML"
            )
        except Exception:
            pass

    # ─── مسح رسالة الترحيب ───────────────────────
    @dp.callback_query(F.data.startswith("chm_wel_del_"))
    async def chm_wel_del(cb: CallbackQuery, state: FSMContext):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        channel_id = int(cb.data.split("_", 3)[3])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        await clear_welcome_msg(channel_id)
        await state.clear()
        await cb.answer("🗑 تم مسح رسالة الترحيب", show_alert=True)
        ch = await get_channel_info(channel_id)
        await _refresh_ctrl(cb, ch)

    # ─── مسح رسالة الوداع ────────────────────────
    @dp.callback_query(F.data.startswith("chm_far_del_"))
    async def chm_far_del(cb: CallbackQuery, state: FSMContext):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        channel_id = int(cb.data.split("_", 3)[3])
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        await clear_farewell_msg(channel_id)
        await state.clear()
        await cb.answer("🗑 تم مسح رسالة الوداع", show_alert=True)
        ch = await get_channel_info(channel_id)
        await _refresh_ctrl(cb, ch)

    # ══════════════════════════════════════════
    # 📋 قائمة المحظورين
    # ══════════════════════════════════════════

    @dp.callback_query(F.data.startswith("chm_banned_"))
    async def chm_banned_list(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        try:
            channel_id = int(cb.data.split("_", 2)[2])
        except (ValueError, IndexError):
            return await cb.answer()
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        await cb.answer("⏳ جاري التحميل…")
        users = await get_kicked_users(channel_id, limit=15)
        total = await get_kicked_users_count(channel_id)
        name = ch.get("title") or "القناة"

        if not users:
            text = (
                f"📋 <b>قائمة المحظورين — {name}</b>\n\n"
                "<blockquote>لا يوجد أعضاء محظورون بعد.</blockquote>"
            )
            rows = [[_btn("🔙 رجوع", style="danger", callback_data=f"chm_ctrl_{channel_id}")]]
        else:
            lines = [f"📋 <b>قائمة المحظورين — {name}</b>\n",
                     f"<blockquote>الإجمالي: {total:,} محظور</blockquote>\n\n"]
            rows = []
            for u in users:
                fname = u["first_name"] or "مجهول"
                uname = f"@{u['user_name']}" if u["user_name"] else ""
                date = str(u["kicked_at"])[:10] if u["kicked_at"] else ""
                lines.append(f"🚫 <b>{fname}</b> {uname}  <i>{date}</i>\n")
                rows.append([
                    _btn(f"🔓 رفع الحظر عن {fname[:15]}", callback_data=f"chm_unban_{u['user_id']}_{channel_id}")
                ])
            rows.append([_btn("🔙 رجوع", style="danger", callback_data=f"chm_ctrl_{channel_id}")])
            text = "".join(lines)

        try:
            await cb.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows), parse_mode="HTML")
        except Exception:
            await cb.message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows), parse_mode="HTML")

    @dp.callback_query(F.data.startswith("chm_unban_"))
    async def chm_unban(cb: CallbackQuery):
        if not cb.from_user or not cb.message:
            return await cb.answer()
        try:
            parts = cb.data.split("_")
            user_id = int(parts[2])
            channel_id = int(parts[3])
        except (ValueError, IndexError):
            return await cb.answer()
        ch = await get_channel_info(channel_id)
        if not ch or ch["user_id"] != cb.from_user.id:
            return await cb.answer("❌ لا تملك صلاحية", show_alert=True)
        try:
            await bot.unban_chat_member(channel_id, user_id, only_if_banned=True)
            await remove_kicked_user(channel_id, user_id)
            await cb.answer("✅ تم رفع الحظر بنجاح", show_alert=True)
        except Exception as e:
            logger.warning(f"[UNBAN] فشل رفع الحظر عن {user_id} في {channel_id}: {e}")
            await cb.answer("❌ فشل رفع الحظر", show_alert=True)
        users = await get_kicked_users(channel_id, limit=15)
        total = await get_kicked_users_count(channel_id)
        name = ch.get("title") or "القناة"
        if not users:
            text = f"📋 <b>قائمة المحظورين — {name}</b>\n\n<blockquote>لا يوجد أعضاء محظورون.</blockquote>"
            rows = [[_btn("🔙 رجوع", style="danger", callback_data=f"chm_ctrl_{channel_id}")]]
        else:
            lines = [f"📋 <b>قائمة المحظورين — {name}</b>\n",
                     f"<blockquote>الإجمالي: {total:,} محظور</blockquote>\n\n"]
            rows = []
            for u in users:
                fname = u["first_name"] or "مجهول"
                uname = f"@{u['user_name']}" if u["user_name"] else ""
                date = str(u["kicked_at"])[:10] if u["kicked_at"] else ""
                lines.append(f"🚫 <b>{fname}</b> {uname}  <i>{date}</i>\n")
                rows.append([
                    _btn(f"🔓 رفع الحظر عن {fname[:15]}", callback_data=f"chm_unban_{u['user_id']}_{channel_id}")
                ])
            rows.append([_btn("🔙 رجوع", style="danger", callback_data=f"chm_ctrl_{channel_id}")])
            text = "".join(lines)
        try:
            await cb.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows), parse_mode="HTML")
        except Exception:
            pass
