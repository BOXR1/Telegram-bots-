"""أمر /mystats: إحصائيات الهمسة الشخصية"""
import html
import logging
import time

import SCR.config as cfg
from aiogram.filters import Command
from SCR.utils.emojis import E
from aiogram.types import Message

from SCR.database import get_db_pool

logger = logging.getLogger(__name__)


async def get_whisper_stats(user_id: int) -> dict:
    pool = await get_db_pool()
    now = int(time.time())
    async with pool.write_connection() as conn:

        cur = await conn.execute(
            "SELECT COUNT(*) FROM inline_whispers WHERE sender_id=? AND sent=1",
            (user_id,)
        )
        total_sent = (await cur.fetchone())[0]

        cur = await conn.execute(
            "SELECT COUNT(*) FROM inline_whispers WHERE sender_id=? AND sent=1 AND read_by IS NOT NULL",
            (user_id,)
        )
        total_read = (await cur.fetchone())[0]

        cur = await conn.execute(
            """SELECT COUNT(*) FROM inline_whispers
               WHERE sender_id=? AND sent=1 AND read_by IS NULL
                 AND (expires_at IS NULL OR expires_at > ?)""",
            (user_id, now)
        )
        unread = (await cur.fetchone())[0]

        cur = await conn.execute(
            """SELECT reader_name, COUNT(*) as cnt
               FROM inline_whispers
               WHERE sender_id=? AND sent=1 AND reader_name IS NOT NULL
               GROUP BY reader_name ORDER BY cnt DESC LIMIT 5""",
            (user_id,)
        )
        top_readers = await cur.fetchall()

        cur = await conn.execute(
            "SELECT COUNT(*) FROM inline_whispers WHERE read_by=? AND sender_id!=? AND sent=1",
            (user_id, user_id)
        )
        read_by_me = (await cur.fetchone())[0]

        cur = await conn.execute(
            """SELECT whisper_type, COUNT(*) FROM inline_whispers
               WHERE sender_id=? AND sent=1 GROUP BY whisper_type""",
            (user_id,)
        )
        types_map = {row[0]: row[1] for row in await cur.fetchall()}

    return {
        "total_sent": total_sent,
        "total_read": total_read,
        "unread": unread,
        "top_readers": top_readers,
        "read_by_me": read_by_me,
        "types": types_map,
    }


_TYPE_LABELS = {
    "public":  f"{E.UNLOCK} للجميع",
    "secret":  f"{E.LOCK} سرية",
    "private": f"{E.KEY_LOCK} خاصة",
    "temp":    f"{E.CLOCK} مؤقتة",
}


def _build_stats_text(name: str, s: dict) -> str:
    name_safe   = html.escape(name.strip())
    bot_uname   = cfg.BOT_USERNAME or "bot"
    total_sent  = s["total_sent"]
    total_read  = s["total_read"]
    unread      = s["unread"]

    if total_sent == 0 and s["read_by_me"] == 0:
        return (
            f"{E.CHART} <b>إحصائياتك</b> — <b>{name_safe}</b>\n\n"
            f"<blockquote>لم ترسل أو تقرأ أي همسة بعد!\n"
            f"جرّب الهمسة في أي محادثة:\n"
            f"<code>@{bot_uname} نص همستك هنا</code></blockquote>"
        )

    parts = [f"{E.CHART} <b>إحصائياتك</b> — <b>{name_safe}</b>"]

    # ── الإرسال ──
    if total_sent:
        pct = round(total_read / total_sent * 100)
        send_block = (
            f"<blockquote>{E.BROADCAST} <b>الهمسات المُرسَلة:</b> {total_sent}\n"
            f"{E.CHECK} قُرئت: {total_read} ({pct}%)\n"
            f"{E.CLOCK} لم تُقرأ: {unread}</blockquote>"
        )
        parts.append(send_block)

    # ── أنواع الهمسات ──
    if s["types"]:
        rows = "\n".join(
            f"  {_TYPE_LABELS.get(t, t)}: {cnt}"
            for t, cnt in sorted(s["types"].items(), key=lambda x: -x[1])
        )
        parts.append(f"<blockquote>{E.FOLDER} <b>توزيع الأنواع</b>\n{rows}</blockquote>")

    # ── أكثر من قرأ ──
    if s["top_readers"]:
        medals = [E.MEDAL_GOLD, E.MEDAL_SIL, E.MEDAL_BRZ, E.N4, E.N5]
        rows = "\n".join(
            f"  {medals[i] if i < len(medals) else '•'} "
            f"<b>{html.escape((rname or '').strip())}</b> — "
            f"{cnt} {'مرة' if cnt == 1 else 'مرات'}"
            for i, (rname, cnt) in enumerate(s["top_readers"])
        )
        parts.append(f"<blockquote>{E.TROPHY} <b>أكثر من قرأ همساتك</b>\n{rows}</blockquote>")

    # ── القراءة ──
    if s["read_by_me"]:
        parts.append(
            f"<blockquote>{E.INBOX} <b>قرأت</b> {s['read_by_me']} همسة من الآخرين</blockquote>"
        )

    return "\n\n".join(parts)


def register_whisper_stats_handlers(dp, bot):

    @dp.message(Command("mystats"))
    async def mystats_command(message: Message):
        user = message.from_user
        if not user:
            return
        try:
            stats = await get_whisper_stats(user.id)
            name  = (user.first_name or user.username or "مستخدم")
            text  = _build_stats_text(name, stats)
            await message.answer(text, parse_mode="HTML")
        except Exception as e:
            logger.warning(f"mystats error: {e}")
            await message.answer(f"{E.WARNING} تعذّر جلب الإحصائيات، حاول مرة أخرى.")
