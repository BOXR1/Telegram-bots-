"""
لوحة الصحة التقنية للمالك:
وقت التشغيل، استهلاك الذاكرة، حجم القاعدة، حالة الكاش،
ملخص ملفات السجل، عدد الأخطاء، إصدارات المكتبات.
"""

import os
import sys
import time
import platform
from aiogram import F
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message, InlineKeyboardButton, InlineKeyboardMarkup

from SCR.utils.helpers import is_owner
from SCR.config import DB_PATH
from SCR.utils.cache import subscription_cache, admin_cache, private_access_cache
from SCR.database.pool import get_db_pool, _cache as db_cache

START_TIME = time.time()


def _fmt_uptime(seconds: float) -> str:
    seconds = int(seconds)
    d, r = divmod(seconds, 86400)
    h, r = divmod(r, 3600)
    m, s = divmod(r, 60)
    parts = []
    if d: parts.append(f"{d}ي")
    if h: parts.append(f"{h}س")
    if m: parts.append(f"{m}د")
    parts.append(f"{s}ث")
    return " ".join(parts)


def _fmt_size(num_bytes: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if num_bytes < 1024:
            return f"{num_bytes:.1f} {unit}"
        num_bytes /= 1024
    return f"{num_bytes:.1f} TB"


def _read_memory_rss() -> int:
    try:
        with open("/proc/self/status", "r") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    kb = int(line.split()[1])
                    return kb * 1024
    except Exception:
        pass
    return 0


def _aiogram_version() -> str:
    try:
        import aiogram
        return aiogram.__version__
    except Exception:
        return "?"


def _get_log_summary_fast() -> dict:
    """قراءة سريعة لملفات السجل بدون تحميل الملف كاملاً للذاكرة."""
    from SCR.core.logging.error_logger import ALL_LOG_FILE, ERROR_LOG_FILE, CRASH_LOG_FILE
    summary = {}
    for label, path in [("all", ALL_LOG_FILE), ("errors", ERROR_LOG_FILE), ("crashes", CRASH_LOG_FILE)]:
        if not os.path.exists(path):
            summary[label] = {"exists": False}
            continue
        size_bytes = os.path.getsize(path)
        size_kb = round(size_bytes / 1024, 2)
        total_lines = 0
        error_lines = 0
        if size_bytes == 0:
            summary[label] = {"size_kb": size_kb, "total_lines": 0, "error_lines": 0}
            continue
        keywords = ("ERROR", "CRITICAL", "WARNING", "💥", "🔴")
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for ln in f:
                    total_lines += 1
                    if any(kw in ln for kw in keywords):
                        error_lines += 1
        except Exception:
            pass
        summary[label] = {
            "size_kb": size_kb,
            "total_lines": total_lines,
            "error_lines": error_lines,
        }
    return summary


async def _build_health_text() -> str:
    uptime = time.time() - START_TIME
    rss = _read_memory_rss()

    db_size = os.path.getsize(DB_PATH) if os.path.exists(DB_PATH) else 0
    wal_path = DB_PATH + "-wal"
    wal_size = os.path.getsize(wal_path) if os.path.exists(wal_path) else 0

    # مفاتيح pool.stats() الصحيحة: pool_size, available, active, peak_active, waiters, timeouts, total
    pool_stats = {
        "pool_size": "?", "available": "?", "active": "?",
        "peak_active": "?", "waiters": 0, "timeouts": 0, "total": 0,
    }
    try:
        pool = await get_db_pool()
        pool_stats = pool.stats()
    except Exception:
        pass

    pool_lines = (
        f"   ├ الحجم الكلي: <code>{pool_stats['pool_size']}</code>\n"
        f"   ├ متاح الآن: <code>{pool_stats['available']}</code>\n"
        f"   ├ قيد الاستخدام: <code>{pool_stats['active']}</code>\n"
        f"   ├ ذروة الاستخدام: <code>{pool_stats['peak_active']}</code>\n"
        f"   ├ منتظرون: <code>{pool_stats['waiters']}</code>\n"
        f"   ├ مهلات منتهية: <code>{pool_stats['timeouts']}</code>\n"
        f"   └ إجمالي العمليات: <code>{pool_stats['total']}</code>"
    )

    cache_lines = (
        f"   ├ الاشتراك: <code>{len(subscription_cache)}</code>\n"
        f"   ├ المشرفين: <code>{len(admin_cache)}</code>\n"
        f"   ├ الوصول الخاص: <code>{len(private_access_cache)}</code>\n"
        f"   └ كاش القاعدة: <code>{len(db_cache)}</code>"
    )

    logs = _get_log_summary_fast()
    log_lines = []
    labels = {"all": "📘 الكل", "errors": "🔴 الأخطاء", "crashes": "💥 الانهيارات"}
    for key, label in labels.items():
        info = logs.get(key, {})
        if info.get("exists") is False:
            log_lines.append(f"   • {label}: <i>غير موجود</i>")
        else:
            log_lines.append(
                f"   • {label}: <code>{info.get('size_kb', 0)} KB</code>"
                f" | أسطر: <code>{info.get('total_lines', 0)}</code>"
                f" | تنبيهات: <code>{info.get('error_lines', 0)}</code>"
            )
    logs_block = "\n".join(log_lines)

    return (
        f"🩺 <b>الصحة التقنية للبوت</b>\n"
        f"━━━━━━━━━━━━━━━\n"
        f"⏱️ <b>وقت التشغيل:</b> <code>{_fmt_uptime(uptime)}</code>\n"
        f"💾 <b>الذاكرة (RSS):</b> <code>{_fmt_size(rss) if rss else 'غير متاح'}</code>\n"
        f"🗄️ <b>حجم القاعدة:</b> <code>{_fmt_size(db_size)}</code>"
        f" (WAL: <code>{_fmt_size(wal_size)}</code>)\n"
        f"━━━━━━━━━━━━━━━\n"
        f"🔌 <b>اتصالات القاعدة (Pool):</b>\n{pool_lines}\n"
        f"━━━━━━━━━━━━━━━\n"
        f"⚡ <b>الكاش (عدد المفاتيح):</b>\n{cache_lines}\n"
        f"━━━━━━━━━━━━━━━\n"
        f"📜 <b>السجلات:</b>\n{logs_block}\n"
        f"━━━━━━━━━━━━━━━\n"
        f"🐍 Python: <code>{platform.python_version()}</code>\n"
        f"🤖 aiogram: <code>{_aiogram_version()}</code>\n"
        f"💻 النظام: <code>{platform.system()} {platform.machine()}</code>"
    )


def _health_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="تحديث", callback_data="admin_health", icon_custom_emoji_id="6028469998505167677")],
        [InlineKeyboardButton(text="🧹 تنظيف الكاش", callback_data="admin_health_clear_cache")],
        [InlineKeyboardButton(text="🔙 العودة للوحة التحكم", callback_data="admin_back", style="danger")],
    ])


def register_health_handlers(dp, bot):

    @dp.message(Command("health", "diag", "صحة"))
    async def health_command(message: Message):
        user = message.from_user
        if user is None or not is_owner(user.id):
            await message.answer("⛔ هذا الأمر للمالك فقط")
            return
        await message.answer(
            await _build_health_text(),
            reply_markup=_health_keyboard(),
            parse_mode="HTML",
        )

    @dp.callback_query(F.data == "admin_health")
    async def health_callback(callback: CallbackQuery):
        user = callback.from_user
        if user is None or not is_owner(user.id):
            await callback.answer("⛔ هذا الأمر للمالك فقط", show_alert=True)
            return
        try:
            text = await _build_health_text()
            if isinstance(callback.message, Message):
                await callback.message.edit_text(
                    text,
                    reply_markup=_health_keyboard(),
                    parse_mode="HTML",
                )
            await callback.answer("✅ تم التحديث")
        except Exception as e:
            err = str(e)
            if "message is not modified" in err.lower():
                await callback.answer("✅ لا يوجد تغيير")
            else:
                await callback.answer(f"⚠️ خطأ: {err[:60]}", show_alert=True)

    @dp.callback_query(F.data == "admin_health_clear_cache")
    async def health_clear_cache(callback: CallbackQuery):
        user = callback.from_user
        if user is None or not is_owner(user.id):
            await callback.answer("⛔ هذا الأمر للمالك فقط", show_alert=True)
            return
        before = len(subscription_cache) + len(admin_cache) + len(private_access_cache)
        subscription_cache.clear()
        admin_cache.clear()
        private_access_cache.clear()
        try:
            text = await _build_health_text()
            if isinstance(callback.message, Message):
                await callback.message.edit_text(
                    text,
                    reply_markup=_health_keyboard(),
                    parse_mode="HTML",
                )
        except Exception:
            pass
        await callback.answer(f"🧹 تم تنظيف {before} مفتاحاً من الكاش", show_alert=True)
