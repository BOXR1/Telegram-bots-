"""
معالجات السجلات والأخطاء — لوحة تحكم الإدارة
"""

import os

from aiogram import types
from aiogram.filters import Command

from SCR.utils.helpers import is_owner
from SCR.utils.emojis import E


def register_logs_handlers(dp, bot):

    @dp.message(Command("errors"))
    async def cmd_errors(message: types.Message):
        if not is_owner(message.from_user.id):
            await message.answer("⛔ هذا الأمر للمالك فقط")
            return

        from SCR.core.logging.error_logger import ERROR_LOG_FILE, get_log_summary

        if not os.path.exists(ERROR_LOG_FILE):
            await message.answer("✅ لا توجد أخطاء مسجلة حتى الآن.")
            return

        summary = get_log_summary()
        err_info = summary.get("errors", {})

        with open(ERROR_LOG_FILE, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()

        last_lines = lines[-40:] if len(lines) > 40 else lines
        content = "".join(last_lines).strip()

        if not content:
            await message.answer("✅ ملف الأخطاء فارغ.")
            return

        header = (
            f"{E.RED_DOT} <b>آخر الأخطاء المسجلة</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📁 الملف: <code>logs/errors.log</code>\n"
            f"📏 الحجم: <code>{err_info.get('size_kb', 0)} KB</code>\n"
            f"{E.NUMBERS} إجمالي الأسطر: <code>{err_info.get('total_lines', len(lines))}</code>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
        )

        if len(content) > 3500:
            content = "...(مختصر)...\n" + content[-3200:]

        await message.answer(
            header + f"<pre>{content}</pre>",
            parse_mode="HTML"
        )

    @dp.message(Command("logs"))
    async def cmd_logs(message: types.Message):
        if not is_owner(message.from_user.id):
            await message.answer("⛔ هذا الأمر للمالك فقط")
            return

        from aiogram.types import FSInputFile
        from SCR.core.logging.error_logger import ERROR_LOG_FILE, ALL_LOG_FILE, get_log_summary

        summary = get_log_summary()

        lines = []
        for label, info in summary.items():
            exists = info.get("size_kb") is not None
            if exists:
                lines.append(
                    f"{E.NOTE} <b>{label}.log</b>: "
                    f"{info['size_kb']} KB | "
                    f"{info['total_lines']} سطر | "
                    f"{E.RED_DOT} {info['error_lines']} خطأ"
                )
            else:
                lines.append(f"{E.NOTE} <b>{label}.log</b>: غير موجود")

        text = (
            E.CLIP + " <b>ملخص ملفات السجل</b>\n━━━━━━━━━━━━━━━━━━━━\n"
            + "\n".join(lines)
            + "\n\n⬇️ يتم إرسال ملف الأخطاء..."
        )
        await message.answer(text, parse_mode="HTML")

        if os.path.exists(ERROR_LOG_FILE) and os.path.getsize(ERROR_LOG_FILE) > 0:
            await message.answer_document(
                FSInputFile(ERROR_LOG_FILE, filename="errors.log"),
                caption="🔴 ملف أخطاء البوت"
            )
        else:
            await message.answer("✅ ملف الأخطاء فارغ — لا توجد أخطاء.")

    @dp.message(Command("clearlogs"))
    async def cmd_clearlogs(message: types.Message):
        if not is_owner(message.from_user.id):
            await message.answer("⛔ هذا الأمر للمالك فقط")
            return

        from SCR.core.logging.error_logger import ERROR_LOG_FILE, ALL_LOG_FILE, CRASH_LOG_FILE

        cleared = []
        for label, path in [
            ("errors", ERROR_LOG_FILE),
            ("crashes", CRASH_LOG_FILE),
            ("all", ALL_LOG_FILE)
        ]:
            if os.path.exists(path):
                open(path, "w").close()
                cleared.append(label)

        if cleared:
            await message.answer(
                f"🗑 تم مسح: <code>{', '.join(cleared)}</code>",
                parse_mode="HTML"
            )
        else:
            await message.answer("ℹ️ لا توجد ملفات للمسح.")
