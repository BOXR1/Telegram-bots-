"""Owner-only Telegram ID lookup for bot-owned profile and activity metadata."""

import html
import json
import logging
import re

from aiogram import F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from SCR.database.pool import get_db_pool
from SCR.utils.helpers import get_game_name_arabic, is_owner


logger = logging.getLogger(__name__)


class OwnerLookupStates(StatesGroup):
    waiting_for_user_id = State()


def _parse_user_id(value: str) -> int:
    user_id = int(value.strip())
    if user_id <= 0 or user_id > (2**63 - 1):
        raise ValueError
    return user_id


def _e(value) -> str:
    return html.escape(str(value if value not in (None, "") else "—"))


def _safe_tme_url(username: str | None) -> str | None:
    if username and re.fullmatch(r"[A-Za-z0-9_]{5,32}", username):
        return f"https://t.me/{username}"
    return None


def _search_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="🔙 العودة للوحة المالك",
            callback_data="admin_cancel_operation",
            style="danger",
        )]
    ])


def _report_keyboard(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="🎮 الألعاب والجولات",
                callback_data=f"admin_user_view:games:{user_id}",
            ),
            InlineKeyboardButton(
                text="👥 المجموعات والقنوات",
                callback_data=f"admin_user_view:chats:{user_id}",
            ),
        ],
        [
            InlineKeyboardButton(
                text="📊 النشاط",
                callback_data=f"admin_user_view:activity:{user_id}",
            ),
            InlineKeyboardButton(
                text="🔍 بحث آخر",
                callback_data="admin_user_lookup",
            ),
        ],
        [InlineKeyboardButton(
            text="🔙 لوحة المالك",
            callback_data="admin_back",
            style="danger",
        )],
    ])


def _view_keyboard(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="👤 الملف",
                callback_data=f"admin_user_view:profile:{user_id}",
            ),
            InlineKeyboardButton(
                text="🎮 الألعاب",
                callback_data=f"admin_user_view:games:{user_id}",
            ),
        ],
        [
            InlineKeyboardButton(
                text="👥 المجموعات والقنوات",
                callback_data=f"admin_user_view:chats:{user_id}",
            ),
            InlineKeyboardButton(
                text="📊 النشاط",
                callback_data=f"admin_user_view:activity:{user_id}",
            ),
        ],
        [
            InlineKeyboardButton(
                text="🔍 بحث آخر",
                callback_data="admin_user_lookup",
            ),
            InlineKeyboardButton(
                text="🔙 لوحة المالك",
                callback_data="admin_back",
                style="danger",
            ),
        ],
    ])


async def _load_report(user_id: int) -> dict:
    pool = await get_db_pool()
    report = {
        "user_id": user_id,
        "user": None,
        "profile": None,
        "leaderboard": None,
        "games": [],
        "game_total": {"played": 0, "won": 0, "types": 0, "chats": 0},
        "recent_games": [],
        "achievements": [],
        "installations": [],
        "installation_total": 0,
        "installation_events_total": 0,
        "channels": [],
        "channel_total": 0,
        "game_chats": [],
        "activity": [],
        "activity_total": 0,
        "warrior": None,
    }

    async with pool.connection() as conn:
        async with conn.execute(
            """
            SELECT user_id, username, first_name, last_name, is_bot,
                   is_blocked, first_seen, last_seen
            FROM users WHERE user_id = ?
            """,
            (user_id,),
        ) as cur:
            row = await cur.fetchone()
        if row:
            report["user"] = {
                "user_id": row[0], "username": row[1],
                "first_name": row[2], "last_name": row[3],
                "is_bot": row[4], "is_blocked": row[5],
                "first_seen": row[6], "last_seen": row[7],
            }

        async with conn.execute(
            """
            SELECT COALESCE(SUM(played), 0), COALESCE(SUM(won), 0),
                   COUNT(DISTINCT game_type), COUNT(DISTINCT chat_id)
            FROM game_stats WHERE user_id = ?
            """,
            (user_id,),
        ) as cur:
            row = await cur.fetchone()
        report["game_total"] = {
            "played": int(row[0] or 0),
            "won": int(row[1] or 0),
            "types": int(row[2] or 0),
            "chats": int(row[3] or 0),
        }

        async with conn.execute(
            """
            SELECT game_type, COALESCE(SUM(played), 0),
                   COALESCE(SUM(won), 0), COUNT(DISTINCT chat_id)
            FROM game_stats
            WHERE user_id = ?
            GROUP BY game_type
            ORDER BY SUM(played) DESC, game_type
            """,
            (user_id,),
        ) as cur:
            rows = await cur.fetchall()
        report["games"] = [
            {"game_type": r[0], "played": int(r[1] or 0),
             "won": int(r[2] or 0), "chats": int(r[3] or 0)}
            for r in rows
        ]

        async with conn.execute(
            """
            SELECT game_type, chat_id, won, played_at
            FROM recent_sessions
            WHERE user_id = ?
            ORDER BY played_at DESC
            LIMIT 12
            """,
            (user_id,),
        ) as cur:
            rows = await cur.fetchall()
        report["recent_games"] = [
            {"game_type": r[0], "chat_id": r[1],
             "won": bool(r[2]), "played_at": r[3]}
            for r in rows
        ]

        async with conn.execute(
            """
            SELECT xp, level, current_streak, best_streak, last_win_at
            FROM user_profiles WHERE user_id = ?
            """,
            (user_id,),
        ) as cur:
            row = await cur.fetchone()
        if row:
            report["profile"] = {
                "xp": row[0] or 0, "level": row[1] or 1,
                "current_streak": row[2] or 0,
                "best_streak": row[3] or 0, "last_win_at": row[4],
            }

        async with conn.execute(
            "SELECT code, unlocked_at FROM user_achievements "
            "WHERE user_id = ? ORDER BY unlocked_at DESC",
            (user_id,),
        ) as cur:
            rows = await cur.fetchall()
        report["achievements"] = [
            {"code": r[0], "unlocked_at": r[1]} for r in rows
        ]

        async with conn.execute(
            """
            SELECT total_points, total_wins, total_games,
                   (SELECT COUNT(*) + 1 FROM global_leaderboard AS other
                    WHERE other.total_points > own.total_points),
                   first_name, username
            FROM global_leaderboard AS own
            WHERE user_id = ?
            """,
            (user_id,),
        ) as cur:
            row = await cur.fetchone()
        if row:
            report["leaderboard"] = {
                "points": row[0] or 0, "wins": row[1] or 0,
                "games": row[2] or 0, "rank": row[3] or 1,
            }
            if report["user"] is None:
                report["user"] = {
                    "user_id": user_id, "username": row[5],
                    "first_name": row[4], "last_name": None,
                    "is_bot": None, "is_blocked": None,
                    "first_seen": None, "last_seen": None,
                }

        async with conn.execute(
            """
            SELECT COUNT(DISTINCT chat_id), COUNT(*)
            FROM bot_installation_history
            WHERE added_by_user_id = ?
              AND chat_type IN ('group', 'supergroup')
            """,
            (user_id,),
        ) as cur:
            row = await cur.fetchone()
        report["installation_total"] = int(row[0] or 0)
        report["installation_events_total"] = int(row[1] or 0)

        async with conn.execute(
            """
            SELECT chat_id, chat_type, title, username,
                   CASE WHEN removed_at IS NULL THEN 1 ELSE 0 END,
                   added_at, removed_at
            FROM bot_installation_history
            WHERE added_by_user_id = ?
              AND chat_type IN ('group', 'supergroup')
            ORDER BY added_at DESC, id DESC
            LIMIT 25
            """,
            (user_id,),
        ) as cur:
            rows = await cur.fetchall()
        report["installations"] = [
            {"chat_id": r[0], "chat_type": r[1], "title": r[2],
             "username": r[3], "is_active": bool(r[4]),
             "added_at": r[5], "removed_at": r[6]}
            for r in rows
        ]

        async with conn.execute(
            "SELECT COUNT(*) FROM user_channels WHERE user_id = ?",
            (user_id,),
        ) as cur:
            row = await cur.fetchone()
        report["channel_total"] = int(row[0] or 0)

        async with conn.execute(
            """
            SELECT uc.channel_id, uc.title, uc.username, uc.linked_at,
                   bi.is_active
            FROM user_channels AS uc
            LEFT JOIN bot_installations AS bi ON bi.chat_id = uc.channel_id
            WHERE uc.user_id = ?
            ORDER BY uc.linked_at DESC
            LIMIT 25
            """,
            (user_id,),
        ) as cur:
            rows = await cur.fetchall()
        report["channels"] = [
            {"chat_id": r[0], "title": r[1], "username": r[2],
             "linked_at": r[3],
             "is_active": None if r[4] is None else bool(r[4])}
            for r in rows
        ]

        async with conn.execute(
            """
            SELECT gs.chat_id,
                   COALESCE(
                       g.title,
                       CASE WHEN gs.chat_id > 0
                            THEN 'محادثة خاصة'
                            ELSE 'مجموعة غير مسجلة'
                       END
                   ),
                   bi.username, SUM(gs.played), SUM(gs.won)
            FROM game_stats AS gs
            LEFT JOIN groups AS g ON g.chat_id = gs.chat_id
             LEFT JOIN bot_installations AS bi ON bi.chat_id = gs.chat_id
            WHERE gs.user_id = ?
             GROUP BY gs.chat_id, g.title, bi.username
            ORDER BY SUM(gs.played) DESC
            LIMIT 15
            """,
            (user_id,),
        ) as cur:
            rows = await cur.fetchall()
        report["game_chats"] = [
            {"chat_id": r[0], "title": r[1], "username": r[2],
             "played": int(r[3] or 0), "won": int(r[4] or 0)}
            for r in rows
        ]

        async with conn.execute(
            """
            SELECT ma.chat_id, COALESCE(g.title, CAST(ma.chat_id AS TEXT)),
                   bi.username, SUM(ma.count), COUNT(DISTINCT ma.date),
                   MAX(ma.date)
            FROM message_activity AS ma
            LEFT JOIN groups AS g ON g.chat_id = ma.chat_id
            LEFT JOIN bot_installations AS bi ON bi.chat_id = ma.chat_id
            WHERE ma.user_id = ? AND ma.date >= date('now', '-6 days')
             GROUP BY ma.chat_id, g.title, bi.username
            ORDER BY SUM(ma.count) DESC
            LIMIT 15
            """,
            (user_id,),
        ) as cur:
            rows = await cur.fetchall()
        report["activity"] = [
            {"chat_id": r[0], "title": r[1], "username": r[2],
             "messages": int(r[3] or 0), "days": int(r[4] or 0),
             "last_date": r[5]}
            for r in rows
        ]
        async with conn.execute(
            """
            SELECT COALESCE(SUM(count), 0)
            FROM message_activity
            WHERE user_id = ? AND date >= date('now', '-6 days')
            """,
            (user_id,),
        ) as cur:
            row = await cur.fetchone()
        report["activity_total"] = int(row[0] or 0)

        async with conn.execute(
            """
            SELECT warrior_name, level, xp, gold, stats
            FROM warriors WHERE user_id = ?
            """,
            (user_id,),
        ) as cur:
            row = await cur.fetchone()
        if row:
            try:
                warrior_stats = json.loads(row[4] or "{}")
            except (TypeError, ValueError):
                warrior_stats = {}
            if not isinstance(warrior_stats, dict):
                warrior_stats = {}
            report["warrior"] = {
                "name": row[0], "level": row[1], "xp": row[2],
                "gold": row[3],
                "battles": warrior_stats.get("battles", 0),
                "wins": warrior_stats.get("wins", 0),
                "losses": warrior_stats.get("losses", 0),
            }

    return report


def _identity_line(report: dict) -> tuple[str, str]:
    user = report["user"] or {}
    user_id = report["user_id"]
    first = (user.get("first_name") or "").strip()
    last = (user.get("last_name") or "").strip()
    name = (first + " " + last).strip() or "مستخدم غير مسجل الاسم"
    mention = f'<a href="tg://user?id={user_id}">{_e(name)}</a>'
    username = user.get("username")
    if username:
        mention += f" · @{_e(username.lstrip('@'))}"
    return mention, _e(user_id)


def _build_profile_text(report: dict) -> str:
    user = report["user"] or {}
    profile = report["profile"]
    total = report["game_total"]
    mention, user_id = _identity_line(report)
    achievements = report["achievements"]
    try:
        from SCR.core.achievements import ACHIEVEMENTS
        badge_names = [
            f"{ACHIEVEMENTS.get(a['code'], {}).get('emoji', '🏅')} "
            f"{_e(ACHIEVEMENTS.get(a['code'], {}).get('title', a['code']))}"
            for a in achievements[:5]
        ]
    except Exception:
        badge_names = [_e(a["code"]) for a in achievements[:5]]

    if user.get("is_blocked") is None:
        state = "غير معروف"
    else:
        state = "محظور من البوت" if user.get("is_blocked") else "غير محظور"
    if user.get("is_bot") is None:
        bot_status = "غير معروف"
    else:
        bot_status = "نعم" if user.get("is_bot") else "لا"
    first_seen = _e(user.get("first_seen"))
    last_seen = _e(user.get("last_seen"))
    lines = [
        "🔎 <b>ملف المستخدم</b>",
        "━━━━━━━━━━━━━━━",
        f"👤 {mention}",
        f"🆔 <code>{user_id}</code>",
        f"🤖 حساب بوت: {bot_status}",
        f"🚦 الحالة: {state}",
        f"🗓 أول ظهور مسجل: <code>{first_seen}</code>",
        f"🕒 آخر ظهور مسجل: <code>{last_seen}</code>",
        "",
        "🎮 <b>ملخص الألعاب</b>",
        f"• الجولات المسجلة: <b>{total['played']}</b> · الانتصارات: <b>{total['won']}</b>",
        f"• ألعاب مختلفة: <b>{total['types']}</b> · محادثات لعب: <b>{total['chats']}</b>",
    ]
    if profile:
        lines.extend([
            "",
            "⭐ <b>التقدم والإنجازات</b>",
            f"• المستوى: <b>{profile['level']}</b> · XP: <b>{profile['xp']}</b>",
            f"• سلسلة الفوز الحالية/الأفضل: <b>{profile['current_streak']}</b>"
            f"/<b>{profile['best_streak']}</b>",
            f"• إنجازات مفتوحة: <b>{len(achievements)}</b>"
            + (f" — {'، '.join(badge_names)}" if badge_names else ""),
        ])
    if report["leaderboard"]:
        rank = report["leaderboard"]
        lines.append(
            f"🏅 ترتيب النقاط الحالي: <b>#{rank['rank']}</b> · "
            f"{rank['points']} نقطة · {rank['wins']} فوز"
        )
    if report["warrior"]:
        warrior = report["warrior"]
        lines.extend([
            "",
            f"⚔️ <b>ملف المحارب:</b> {_e(warrior['name'])} · "
            f"مستوى {warrior['level']} · {warrior['xp']} XP",
            f"• ذهب اللعبة: {warrior['gold']} · معارك {warrior['battles']} "
            f"(فوز {warrior['wins']} / خسارة {warrior['losses']})",
        ])
    lines.extend([
        "",
        f"📣 قنوات مرتبطة به: <b>{report['channel_total']}</b> · "
        f"مجموعات أضاف فيها البوت (مسجلة منذ تفعيل التتبع): "
        f"<b>{report['installation_total']}</b>",
        "",
        "<i>يعرض هذا التقرير سجلات البوت فقط. لا يعرض نصوص الرسائل الخاصة "
        "أو الاعترافات المجهولة، ولا يكشف عضوية الشخص في مجموعات Telegram "
        "غير المسجلة لدى البوت.</i>",
    ])
    return "\n".join(lines)


def _build_games_text(report: dict) -> str:
    total = report["game_total"]
    lines = [
        "🎮 <b>الألعاب والجولات المسجلة</b>",
        f"الإجمالي: <b>{total['played']}</b> جولة · "
        f"<b>{total['won']}</b> فوز",
        "━━━━━━━━━━━━━━━",
    ]
    games = report["games"]
    if not games:
        lines.append("لا توجد إحصاءات ألعاب مسجلة لهذا الرقم.")
    else:
        for game in games[:28]:
            name = _e(get_game_name_arabic(game["game_type"]))
            lines.append(
                f"• {name}: لعب <b>{game['played']}</b>، "
                f"فاز <b>{game['won']}</b> "
                f"({game['chats']} محادثات)"
            )
        if len(games) > 28:
            lines.append(f"… توجد {len(games) - 28} ألعاب أخرى.")

    lines.extend(["", "🕘 <b>آخر الجولات المسجلة</b>"])
    if not report["recent_games"]:
        lines.append("لا يوجد سجل حديث.")
    else:
        for game in report["recent_games"][:10]:
            name = _e(get_game_name_arabic(game["game_type"]))
            result = "فوز 🏆" if game["won"] else "مشاركة"
            lines.append(
                f"• {_e(game['played_at'])} — {name} · {result} "
                f"(محادثة <code>{_e(game['chat_id'])}</code>)"
            )
    return "\n".join(lines)


def _chat_link(title: str, username: str | None) -> str:
    url = _safe_tme_url(username)
    if url:
        return f'<a href="{url}">{_e(title)}</a>'
    return _e(title)


def _build_chats_text(report: dict) -> str:
    lines = [
        "👥 <b>المجموعات والقنوات المرتبطة</b>",
        "<i>سجل من أضاف البوت يبدأ من تفعيل هذه الميزة؛ لا يمكن استرجاع "
        "من أضافه قبل ذلك.</i>",
        "",
        "➕ <b>محادثات أضاف فيها المستخدم البوت</b>",
    ]
    installs = report["installations"]
    if not report["installation_total"]:
        lines.append("لا توجد إضافات مسجلة لهذا المستخدم حتى الآن.")
    else:
        for item in installs[:12]:
            title = item["title"] or f"ID {item['chat_id']}"
            link = _chat_link(title, item["username"])
            kind = "قناة" if item["chat_type"] == "channel" else "مجموعة"
            status = "البوت موجود" if item["is_active"] else "غادرها البوت"
            lines.append(
                f"• {kind}: {link} · {status} · "
                f"<code>{_e(item['added_at'])}</code> · "
                f"<code>{_e(item['chat_id'])}</code>"
            )
        if len(installs) > 12:
            lines.append(
                f"… عُرضت أحدث 12 من "
                f"{report['installation_events_total']} إضافة مسجلة."
            )
        elif report["installation_events_total"] > len(installs):
            lines.append(
                f"… المعروض أحدث {len(installs)} من أصل "
                f"{report['installation_events_total']} إضافة."
            )

    lines.extend(["", "📣 <b>القنوات المرتبطة بحسابه</b>"])
    channels = report["channels"]
    if not report["channel_total"]:
        lines.append("لا توجد قناة مرتبطة بهذا المستخدم.")
    else:
        for channel in channels[:12]:
            title = channel["title"] or f"ID {channel['chat_id']}"
            link = _chat_link(title, channel["username"])
            if channel["is_active"] is True:
                status = "البوت موجود"
            elif channel["is_active"] is False:
                status = "البوت غادرها"
            else:
                status = "حالة البوت غير مسجلة"
            lines.append(
                f"• {link} · {status} · "
                f"<code>{_e(channel['linked_at'])}</code> · "
                f"<code>{_e(channel['chat_id'])}</code>"
            )
        if len(channels) > 12:
            lines.append(
                f"… عُرضت أحدث 12 من {report['channel_total']} قناة مرتبطة."
            )
        elif report["channel_total"] > len(channels):
            lines.append(
                f"… المعروض أحدث {len(channels)} من أصل "
                f"{report['channel_total']} قناة."
            )

    lines.extend(["", "🎲 <b>محادثات لعب فيها</b>"])
    chats = report["game_chats"]
    if not chats:
        lines.append("لا توجد محادثات لعب مسجلة.")
    else:
        for chat in chats[:10]:
            link = _chat_link(chat["title"], chat["username"])
            lines.append(
                f"• {link} · {chat['played']} جولة · {chat['won']} فوز "
                f"(<code>{_e(chat['chat_id'])}</code>)"
            )
    return "\n".join(lines)


def _build_activity_text(report: dict) -> str:
    activity = report["activity"]
    lines = [
        "📊 <b>النشاط المسجل خلال آخر 7 أيام</b>",
        f"عدد الرسائل المحتسبة: <b>{report['activity_total']}</b>",
        "<i>هذه أعداد فقط؛ لا يُخزّن هذا التقرير نص الرسائل.</i>",
        "",
    ]
    if not activity:
        lines.append(
            "لا توجد بيانات نشاط حديثة. يحتفظ النظام بعدّادات المجموعات "
            "لفترة محدودة فقط."
        )
    else:
        for item in activity[:12]:
            link = _chat_link(item["title"], item["username"])
            lines.append(
                f"• {link}: <b>{item['messages']}</b> رسالة في "
                f"{item['days']} أيام · آخر يوم {_e(item['last_date'])}"
            )
    return "\n".join(lines)


def _build_view(report: dict, section: str) -> str:
    if section == "games":
        text = _build_games_text(report)
    elif section == "chats":
        text = _build_chats_text(report)
    elif section == "activity":
        text = _build_activity_text(report)
    else:
        text = _build_profile_text(report)
    if len(text) > 3900:
        text = text[:3800] + "\n\n<i>تم اختصار النص لتوافق حد Telegram.</i>"
    return text


async def _show_report(message: Message, user_id: int, section: str = "profile"):
    try:
        report = await _load_report(user_id)
    except Exception:
        logger.exception("Owner user lookup failed for user_id=%s", user_id)
        await message.answer(
            "تعذّر قراءة بيانات المستخدم. سُجّل الخطأ للمراجعة.",
            reply_markup=_search_keyboard(),
        )
        return

    known = (
        report["user"] is not None
        or report["game_total"]["played"] > 0
        or report["profile"] is not None
        or report["leaderboard"] is not None
        or report["channel_total"] > 0
        or report["installation_total"] > 0
        or report["activity"]
        or report["warrior"]
    )
    if not known:
        await message.answer(
            f"لم أجد سجلاً محفوظاً للرقم <code>{user_id}</code>.",
            reply_markup=_search_keyboard(),
            parse_mode="HTML",
        )
        return
    await message.answer(
        _build_view(report, section),
        reply_markup=(
            _report_keyboard(user_id)
            if section == "profile" else _view_keyboard(user_id)
        ),
        parse_mode="HTML",
        disable_web_page_preview=True,
    )


async def _start_search_from_callback(callback: CallbackQuery, state: FSMContext):
    if callback.from_user is None or not is_owner(callback.from_user.id):
        await callback.answer("⛔ هذا الزر للمالك فقط", show_alert=True)
        return
    if callback.message is None or callback.message.chat.type != "private":
        await callback.answer(
            "لحماية بيانات المستخدمين، افتح لوحة المالك في الخاص مع البوت.",
            show_alert=True,
        )
        return
    await state.clear()
    await state.set_state(OwnerLookupStates.waiting_for_user_id)
    prompt = (
        "🔍 أرسل رقم Telegram ID للبحث.\n"
        "سأعرض فقط البيانات التي سجّلها البوت، مثل الألعاب والقنوات "
        "والإضافات المسجلة."
    )
    try:
        await callback.message.edit_text(
            prompt, reply_markup=_search_keyboard()
        )
    except Exception:
        await callback.message.answer(prompt, reply_markup=_search_keyboard())
    await callback.answer()


def register_user_lookup_handlers(dp, bot):
    @dp.callback_query(F.data == "admin_user_lookup")
    async def user_lookup_button(callback: CallbackQuery, state: FSMContext):
        await _start_search_from_callback(callback, state)

    @dp.message(Command("userlookup"))
    async def user_lookup_command(message: Message, state: FSMContext):
        if message.from_user is None or not is_owner(message.from_user.id):
            await message.answer("⛔ هذا الأمر للمالك فقط")
            return
        if message.chat.type != "private":
            await message.answer(
                "لحماية بيانات المستخدمين، استخدم /userlookup في الخاص مع البوت."
            )
            return
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) == 2:
            try:
                user_id = _parse_user_id(parts[1])
            except ValueError:
                await message.answer("أرسل رقم Telegram ID موجباً.")
                return
            await state.clear()
            await _show_report(message, user_id)
            return
        await state.clear()
        await state.set_state(OwnerLookupStates.waiting_for_user_id)
        await message.answer(
            "🔍 أرسل رقم Telegram ID للبحث.",
            reply_markup=_search_keyboard(),
        )

    @dp.message(OwnerLookupStates.waiting_for_user_id)
    async def receive_user_id(message: Message, state: FSMContext):
        if message.from_user is None or not is_owner(message.from_user.id):
            return
        if message.chat.type != "private":
            await state.clear()
            await message.answer(
                "لحماية بيانات المستخدمين، افتح الخاص مع البوت وابدأ البحث هناك."
            )
            return
        raw = (message.text or "").strip()
        try:
            user_id = _parse_user_id(raw)
        except ValueError:
            await message.answer(
                "رقم غير صالح. أرسل Telegram ID رقميّاً موجباً.",
                reply_markup=_search_keyboard(),
            )
            return
        await state.clear()
        await _show_report(message, user_id)

    @dp.callback_query(F.data.startswith("admin_user_view:"))
    async def user_lookup_view(callback: CallbackQuery):
        if callback.from_user is None or not is_owner(callback.from_user.id):
            await callback.answer("⛔ هذا العرض للمالك فقط", show_alert=True)
            return
        if callback.message is None or callback.message.chat.type != "private":
            await callback.answer(
                "لحماية بيانات المستخدمين، افتح التقرير في الخاص.",
                show_alert=True,
            )
            return
        try:
            _, section, raw_id = callback.data.split(":", 2)
            user_id = _parse_user_id(raw_id)
            if section not in {
                "profile", "games", "chats", "activity"
            }:
                raise ValueError
            report = await _load_report(user_id)
            await callback.message.edit_text(
                _build_view(report, section),
                reply_markup=(
                    _report_keyboard(user_id)
                    if section == "profile" else _view_keyboard(user_id)
                ),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
            await callback.answer()
        except Exception:
            logger.exception("Owner user lookup view failed")
            await callback.answer("تعذّر عرض بيانات المستخدم.", show_alert=True)