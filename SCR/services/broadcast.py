import asyncio
import logging
from aiogram import Bot
from aiogram.types import Message, InlineKeyboardMarkup
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from SCR.database import (
    get_all_users, get_all_groups, get_users_count, get_groups_count,
    mark_user_blocked, get_blocked_users_count, get_active_groups_count,
    get_channels_count,
)
from SCR.core.flood_safe import safe_call
from typing import List, Dict, Any, Optional

logger = logging.getLogger(__name__)

broadcast_running: bool = False
# السرعة السابقة كانت تقترب من 160 طلباً/ثانية (8 عمّال × 0.05ث)،
# وهذا يتجاوز حد Telegram العام ويؤدي إلى Flood Control متكرر.
CONCURRENT_WORKERS: int = 4
RATE_LIMIT_DELAY: float = 0.20


# ─── نسخ الرسالة مع الحفاظ على التنسيق ─────────────────────────────────────

async def _copy_message(
    bot: Bot,
    recipient_id: int,
    from_chat_id: int,
    from_message_id: int,
    pin: bool,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> Dict[str, Any]:
    """
    ينسخ الرسالة للمستلم مع الحفاظ على جميع الـ entities (بما فيها الإيموجيات البريميوم).
    يقبل reply_markup اختيارياً لإرفاق الأزرار بالرسالة المنسوخة.
    يعيد {"success": bool, "blocked": bool, "pinned": bool}
    """
    result = {
        "success": False, "blocked": False, "pinned": False,
        "reason": None,
    }
    try:
        copy_kwargs: Dict[str, Any] = {
            "chat_id": recipient_id,
            "from_chat_id": from_chat_id,
            "message_id": from_message_id,
        }
        if reply_markup is not None:
            copy_kwargs["reply_markup"] = reply_markup

        sent = await safe_call(
            lambda: bot.copy_message(**copy_kwargs),
            label=f"copy→{recipient_id}",
            swallow_forbidden=False,
            max_retries=3,
        )
        if sent:
            result["success"] = True
            if pin:
                pinned = await safe_call(
                    lambda: bot.pin_chat_message(
                        chat_id=recipient_id,
                        message_id=sent.message_id,
                        disable_notification=True,
                    ),
                    label=f"pin→{recipient_id}",
                    swallow_bad_request=True,
                )
                result["pinned"] = bool(pinned)
        else:
            result["reason"] = "flood_retry_exhausted"

    except TelegramForbiddenError as e:
        result["blocked"] = True
        if "blocked by the user" in str(e).lower():
            await mark_user_blocked(recipient_id)
        logger.debug(f"Forbidden {recipient_id}: {e}")

    except TelegramBadRequest as e:
        err = str(e).lower()
        if "user is deactivated" in err:
            result["blocked"] = True
        else:
            result["reason"] = "bad_request"
            logger.debug(f"BadRequest {recipient_id}: {e}")

    except Exception as e:
        result["reason"] = type(e).__name__
        logger.debug(f"send error {recipient_id}: {e}")

    return result


# ─── عامل البث ──────────────────────────────────────────────────────────────

async def _worker(
    queue: asyncio.Queue,
    bot: Bot,
    from_chat_id: int,
    from_message_id: int,
    pin: bool,
    stats: Dict[str, int],
    reply_markup: Optional[InlineKeyboardMarkup] = None,
):
    while broadcast_running:
        try:
            item = queue.get_nowait()
        except asyncio.QueueEmpty:
            break

        if isinstance(item, tuple):
            recipient_id, is_group = item
        else:
            recipient_id = item
            is_group = False

        result = await _copy_message(
            bot, recipient_id, from_chat_id, from_message_id,
            pin and is_group, reply_markup,
        )

        if result["success"]:
            stats["success"] += 1
        elif result["blocked"]:
            stats["blocked"] += 1
        else:
            stats["failed"] += 1
            if result.get("reason") == "flood_retry_exhausted":
                stats["retry_exhausted"] += 1

        if result.get("pinned"):
            stats["pinned"] += 1

        queue.task_done()
        await asyncio.sleep(RATE_LIMIT_DELAY)


# ─── تحديث رسالة الحالة ──────────────────────────────────────────────────────

async def _progress_updater(
    status_msg: Message,
    total: int,
    queue: asyncio.Queue,
    stats: Dict[str, int],
    workers: List[asyncio.Task],
    label: str,
    has_pin: bool,
):
    """يحدّث رسالة التقدم كل ثانيتين حتى ينتهي جميع العمال."""
    while any(not w.done() for w in workers):
        if not broadcast_running:
            break
        processed = total - queue.qsize()
        pin_line = f"📌 مثبت: {stats['pinned']}\n" if has_pin else ""
        try:
            await status_msg.edit_text(
                f"📤 جاري البث {label}... ({processed}/{total})\n\n"
                f"✅ نجح: {stats['success']}\n"
                f"❌ فشل: {stats['failed']}\n"
                f"🚫 محظور: {stats['blocked']}\n"
                f"{pin_line}"
            )
        except Exception:
            pass
        await asyncio.sleep(2)


# ─── البث للمستخدمين ─────────────────────────────────────────────────────────

async def broadcast_to_users(
    bot: Bot,
    message: Message,
    pin: bool = False,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
    source_chat_id: Optional[int] = None,
    source_message_id: Optional[int] = None,
):
    global broadcast_running
    if broadcast_running:
        await message.answer("⚠️ يوجد بث جاري بالفعل أوقفه أولاً من لوحة التحكم.")
        return
    broadcast_running = True
    fc = source_chat_id    or message.chat.id
    fm = source_message_id or message.message_id
    try:
        users = await get_all_users()
        if not users:
            await message.answer("❌ لا يوجد مستخدمين في قاعدة البيانات")
            return

        total = len(users)
        stats = {
            "success": 0, "failed": 0, "blocked": 0,
            "retry_exhausted": 0, "pinned": 0,
        }
        status_msg = await message.answer(
            f"📤 جاري بدء البث للمستخدمين...\n"
            f"👤 الإجمالي: {total}\n"
            f"✅ نجح: 0 | ❌ فشل: 0 | 🚫 محظور: 0"
        )

        queue: asyncio.Queue = asyncio.Queue()
        for uid in users:
            queue.put_nowait(uid)

        workers = [
            asyncio.create_task(_worker(queue, bot, fc, fm, False, stats, reply_markup))
            for _ in range(min(CONCURRENT_WORKERS, max(1, total // 5 + 1)))
        ]
        updater = asyncio.create_task(
            _progress_updater(status_msg, total, queue, stats, workers, "للمستخدمين", False)
        )

        await asyncio.gather(*workers, return_exceptions=True)
        updater.cancel()
        try:
            await updater
        except asyncio.CancelledError:
            pass

        done_label = "✅ اكتمل البث" if broadcast_running else "⏸️ تم إيقاف البث"
        try:
            await status_msg.edit_text(
                f"{done_label}\n\n"
                f"👤 إجمالي المستخدمين: {total}\n"
                f"✅ نجح: {stats['success']}\n"
                f"❌ فشل: {stats['failed']}\n"
                f"🚫 محظور: {stats['blocked']}\n"
                f"⏳ انتهت إعادة المحاولة: {stats['retry_exhausted']}"
            )
        except Exception:
            pass
        logger.info(
            "Broadcast users finished: total=%s success=%s blocked=%s failed=%s retry_exhausted=%s",
            total, stats["success"], stats["blocked"],
            stats["failed"], stats["retry_exhausted"],
        )
        return stats
    finally:
        broadcast_running = False


# ─── البث للمجموعات ──────────────────────────────────────────────────────────

async def broadcast_to_groups(
    bot: Bot,
    message: Message,
    pin: bool = False,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
    source_chat_id: Optional[int] = None,
    source_message_id: Optional[int] = None,
):
    global broadcast_running
    if broadcast_running:
        await message.answer("⚠️ يوجد بث جاري بالفعل أوقفه أولاً من لوحة التحكم.")
        return
    broadcast_running = True
    fc = source_chat_id    or message.chat.id
    fm = source_message_id or message.message_id
    try:
        groups = await get_all_groups()
        if not groups:
            await message.answer("❌ لا يوجد مجموعات في قاعدة البيانات")
            return

        total = len(groups)
        stats = {
            "success": 0, "failed": 0, "blocked": 0,
            "retry_exhausted": 0, "pinned": 0,
        }
        status_msg = await message.answer(
            f"📤 جاري بدء البث للمجموعات...\n"
            f"👥 الإجمالي: {total}\n"
            f"✅ نجح: 0 | ❌ فشل: 0 | 📌 مثبت: 0"
        )

        queue: asyncio.Queue = asyncio.Queue()
        for gid in groups:
            queue.put_nowait((gid, True))

        workers = [
            asyncio.create_task(_worker(queue, bot, fc, fm, pin, stats, reply_markup))
            for _ in range(min(CONCURRENT_WORKERS, max(1, total // 5 + 1)))
        ]
        updater = asyncio.create_task(
            _progress_updater(status_msg, total, queue, stats, workers, "للمجموعات", pin)
        )

        await asyncio.gather(*workers, return_exceptions=True)
        updater.cancel()
        try:
            await updater
        except asyncio.CancelledError:
            pass

        done_label = "✅ اكتمل البث للمجموعات" if broadcast_running else "⏸️ تم إيقاف البث"
        try:
            await status_msg.edit_text(
                f"{done_label}\n\n"
                f"👥 إجمالي المجموعات: {total}\n"
                f"✅ نجح: {stats['success']}\n"
                f"❌ فشل: {stats['failed']}\n"
                f"🚫 محظور: {stats['blocked']}\n"
                f"📌 مثبت: {stats['pinned']}\n"
                f"⏳ انتهت إعادة المحاولة: {stats['retry_exhausted']}"
            )
        except Exception:
            pass
    finally:
        broadcast_running = False


# ─── البث للجميع ─────────────────────────────────────────────────────────────

async def broadcast_to_all(
    bot: Bot,
    message: Message,
    pin: bool = False,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
    source_chat_id: Optional[int] = None,
    source_message_id: Optional[int] = None,
):
    global broadcast_running
    if broadcast_running:
        await message.answer("⚠️ يوجد بث جاري بالفعل أوقفه أولاً من لوحة التحكم.")
        return
    broadcast_running = True
    fc = source_chat_id    or message.chat.id
    fm = source_message_id or message.message_id
    try:
        users  = await get_all_users()
        groups = await get_all_groups()
        if not users and not groups:
            await message.answer("❌ لا يوجد مستخدمين أو مجموعات")
            return

        total = len(users) + len(groups)
        stats = {
            "success": 0, "failed": 0, "blocked": 0,
            "retry_exhausted": 0, "pinned": 0,
        }
        status_msg = await message.answer(
            f"📤 جاري بدء البث للجميع...\n"
            f"📊 الإجمالي: {total} ({len(users)} مستخدم + {len(groups)} مجموعة)\n"
            f"✅ نجح: 0 | ❌ فشل: 0 | 🚫 محظور: 0"
        )

        queue: asyncio.Queue = asyncio.Queue()
        for uid in users:
            queue.put_nowait((uid, False))
        for gid in groups:
            queue.put_nowait((gid, True))

        workers = [
            asyncio.create_task(_worker(queue, bot, fc, fm, pin, stats, reply_markup))
            for _ in range(min(CONCURRENT_WORKERS, max(1, total // 5 + 1)))
        ]
        updater = asyncio.create_task(
            _progress_updater(status_msg, total, queue, stats, workers, "للجميع", pin)
        )

        await asyncio.gather(*workers, return_exceptions=True)
        updater.cancel()
        try:
            await updater
        except asyncio.CancelledError:
            pass

        done_label = "✅ اكتمل البث للجميع" if broadcast_running else "⏸️ تم إيقاف البث"
        try:
            await status_msg.edit_text(
                f"{done_label}\n\n"
                f"📊 إجمالي: {total} ({len(users)} مستخدم + {len(groups)} مجموعة)\n"
                f"✅ نجح: {stats['success']}\n"
                f"❌ فشل: {stats['failed']}\n"
                f"🚫 محظور: {stats['blocked']}\n"
                f"📌 مثبت: {stats['pinned']}\n"
                f"⏳ انتهت إعادة المحاولة: {stats['retry_exhausted']}"
            )
        except Exception:
            pass
    finally:
        broadcast_running = False


# ─── إلغاء البث ──────────────────────────────────────────────────────────────

def cancel_broadcast():
    global broadcast_running
    broadcast_running = False


def is_broadcast_running() -> bool:
    return broadcast_running


# ─── إحصائيات ────────────────────────────────────────────────────────────────

async def get_broadcast_stats() -> Dict:
    active_users  = await get_users_count(active_only=True)
    total_users   = await get_users_count(active_only=False)
    groups_count  = await get_active_groups_count()
    blocked_count = await get_blocked_users_count()
    channels_count = await get_channels_count()
    return {
        "users":       active_users,
        "total_users": total_users,
        "groups":      groups_count,
        "channels":    channels_count,
        "blocked":     blocked_count,
        "total":       active_users + groups_count,
        "is_running":  broadcast_running,
    }


# ─── بث الاستطلاع ────────────────────────────────────────────────────────────

async def _send_poll(
    bot: Bot,
    recipient_id: int,
    question: str,
    options: List[str],
    is_anonymous: bool,
    allows_multiple: bool,
) -> Dict[str, Any]:
    result = {"success": False, "blocked": False}
    try:
        sent = await safe_call(
            lambda: bot.send_poll(
                chat_id=recipient_id,
                question=question,
                options=options,
                is_anonymous=is_anonymous,
                allows_multiple_answers=allows_multiple,
            ),
            label=f"poll→{recipient_id}",
            swallow_forbidden=False,
        )
        result["success"] = bool(sent)
    except TelegramForbiddenError as e:
        result["blocked"] = True
        if "blocked by the user" in str(e).lower():
            await mark_user_blocked(recipient_id)
        logger.debug(f"Forbidden (poll) {recipient_id}: {e}")
    except TelegramBadRequest as e:
        err = str(e).lower()
        if "user is deactivated" in err:
            result["blocked"] = True
        else:
            logger.debug(f"BadRequest (poll) {recipient_id}: {e}")
    except Exception as e:
        logger.debug(f"send error (poll) {recipient_id}: {e}")
    return result


async def broadcast_poll_to_all(
    bot: Bot,
    message: Message,
    question: str,
    options: List[str],
    is_anonymous: bool = True,
    allows_multiple_answers: bool = False,
):
    global broadcast_running
    if broadcast_running:
        await message.answer("⚠️ يوجد بث جاري بالفعل أوقفه أولاً من لوحة التحكم.")
        return
    broadcast_running = True
    try:
        users  = await get_all_users()
        groups = await get_all_groups()
        all_recipients = [(uid, False) for uid in users] + [(gid, True) for gid in groups]
        if not all_recipients:
            await message.answer("❌ لا يوجد مستلمين")
            return

        total = len(all_recipients)
        stats = {"success": 0, "failed": 0, "blocked": 0}
        status_msg = await message.answer(
            f"📊 جاري بث الاستطلاع...\n"
            f"❓ السؤال: {question[:50]}\n"
            f"👥 الإجمالي: {total}\n"
            f"✅ نجح: 0 | ❌ فشل: 0 | 🚫 محظور: 0"
        )

        queue: asyncio.Queue = asyncio.Queue()
        for item in all_recipients:
            queue.put_nowait(item)

        async def poll_worker():
            while broadcast_running:
                try:
                    recipient_id, _ = queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
                res = await _send_poll(
                    bot, recipient_id, question, options,
                    is_anonymous, allows_multiple_answers,
                )
                if res["success"]:
                    stats["success"] += 1
                elif res["blocked"]:
                    stats["blocked"] += 1
                else:
                    stats["failed"] += 1
                queue.task_done()
                await asyncio.sleep(RATE_LIMIT_DELAY)

        workers = [
            asyncio.create_task(poll_worker())
            for _ in range(min(CONCURRENT_WORKERS, max(1, total // 5 + 1)))
        ]

        async def poll_updater():
            while any(not w.done() for w in workers):
                if not broadcast_running:
                    break
                try:
                    await status_msg.edit_text(
                        f"📊 جاري بث الاستطلاع... ({total - queue.qsize()}/{total})\n"
                        f"❓ السؤال: {question[:50]}\n"
                        f"✅ نجح: {stats['success']}\n"
                        f"❌ فشل: {stats['failed']}\n"
                        f"🚫 محظور: {stats['blocked']}"
                    )
                except Exception:
                    pass
                await asyncio.sleep(2)

        upd = asyncio.create_task(poll_updater())
        await asyncio.gather(*workers, return_exceptions=True)
        upd.cancel()
        try:
            await upd
        except asyncio.CancelledError:
            pass

        done_label = "✅ اكتمل بث الاستطلاع" if broadcast_running else "⏸️ تم إيقاف البث"
        try:
            await status_msg.edit_text(
                f"{done_label}\n\n"
                f"❓ السؤال: {question[:50]}\n"
                f"👥 إجمالي: {total}\n"
                f"✅ نجح: {stats['success']}\n"
                f"❌ فشل: {stats['failed']}\n"
                f"🚫 محظور: {stats['blocked']}"
            )
        except Exception:
            pass
    finally:
        broadcast_running = False
