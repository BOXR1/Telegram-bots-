"""
نظام تسجيل الأخطاء - يرصد جميع الأخطاء ويحفظها في ملفات محلية.
"""

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from datetime import datetime

LOGS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "logs"
)
os.makedirs(LOGS_DIR, exist_ok=True)

ALL_LOG_FILE   = os.path.join(LOGS_DIR, "all.log")
ERROR_LOG_FILE = os.path.join(LOGS_DIR, "errors.log")
CRASH_LOG_FILE = os.path.join(LOGS_DIR, "crashes.log")

LOG_FORMAT = (
    "%(asctime)s | %(levelname)-8s | %(name)s | %(funcName)s:%(lineno)d\n"
    "  ➤ %(message)s\n"
)

ERROR_FORMAT = (
    "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
    "⏰ %(asctime)s\n"
    "🔴 المستوى : %(levelname)s\n"
    "📦 الموديول: %(name)s\n"
    "📍 المكان  : %(funcName)s (سطر %(lineno)d)\n"
    "❌ الخطأ   : %(message)s\n"
)

# ─── الرسائل المعتادة التي لا تستحق التسجيل في errors.log ───────────────────
_NOISE_MESSAGES = (
    # إيقاف / تشغيل طبيعي
    "Received SIGTERM signal",
    "Received SIGINT signal",
    "Polling was stopped",
    "Session closed",
    # أخطاء Telegram المتوقعة
    "bot was blocked by the user",
    "message is not modified",
    "user is deactivated",
    "chat not found",
    "message to delete not found",
    "message to edit not found",
    "MESSAGE_ID_INVALID",
    "have no rights to send a message",
    "bot is not a member",
    # callback قديم أو رسالة محذوفة
    "query is too old and response timeout expired or query ID is invalid",
    "message to be replied not found",
    "bot can't initiate conversation with a user",
    "message to forward not found",
    "poll has already been closed",
    "not enough rights",
    "bot was kicked",
    # Flood control — يُعالج تلقائياً بـ retry
    "Too Many Requests",
    "Flood control exceeded",
    "retry after",
    "flood control",
    "flood-control",
    # Pool / DB — مُعالجة داخلياً في pool.py وstorage.py
    "Pool exhausted",
    "Database pool exhausted",
    "can't start new thread",
    "DB overloaded",
    "DB timeout",
    "FSM get_state failed",
    "FSM set_state failed",
    "FSM get_data failed",
    "FSM set_data failed",
    "database is locked",
    "database table is locked",
    "WAL checkpoint",
    "Fallback connection",
    # شبكة مؤقتة
    "ServerDisconnectedError",
    "Server disconnected",
    "TimeoutError",
    "Connection reset",
    "Cannot connect to host",
    # أخطاء DNS وانقطاع الشبكة المؤقتة — البوت يُعيد المحاولة تلقائياً
    "TelegramNetworkError",
    "ClientConnectorDNSError",
    "Temporary failure in name resolution",
    "Name or service not known",
    "Failed to fetch updates",
    "Sleep for",
    "tryings =",
    "try again",
)


class ExceptionFormatter(logging.Formatter):
    """Formatter يضيف traceback كاملاً عند وجود استثناء."""

    def formatException(self, exc_info):
        import traceback
        lines = traceback.format_exception(*exc_info)
        return "".join(lines).rstrip()

    def format(self, record):
        s = super().format(record)
        if record.exc_info and record.exc_info[0]:
            s += "\n" + "📋 Stack Trace:\n" + self.formatException(record.exc_info)
        return s


class OnlyErrorsFilter(logging.Filter):
    """يمرر فقط WARNING وما فوق مع تصفية الرسائل المعتادة."""

    def filter(self, record):
        if record.levelno < logging.WARNING:
            return False
        msg = record.getMessage()
        if any(noise in msg for noise in _NOISE_MESSAGES):
            return False
        return True


def setup_error_logging():
    """
    يضبط نظام التسجيل الكامل:
      • all.log    ← كل شيء (INFO فما فوق) مع دوران 5MB × 3 نسخ
      • errors.log ← WARNING/ERROR/CRITICAL (بعد تصفية الضجيج) مع دوران 2MB × 5 نسخ
      • crashes.log← الاستثناءات غير المعالجة
    """
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)
    if getattr(root_logger, "_scr_logging_ready", False):
        return root_logger

    all_formatter   = ExceptionFormatter(LOG_FORMAT,   datefmt="%Y-%m-%d %H:%M:%S")
    error_formatter = ExceptionFormatter(ERROR_FORMAT,  datefmt="%Y-%m-%d %H:%M:%S")

    # ── 1. ملف all.log ─────────────────────────────────────────────────
    all_handler = RotatingFileHandler(
        ALL_LOG_FILE,
        maxBytes=512 * 1024,   # 512 KB فقط
        backupCount=1,
        encoding="utf-8",
    )
    all_handler.setLevel(logging.INFO)
    all_handler.setFormatter(all_formatter)
    root_logger.addHandler(all_handler)

    # ── 2. ملف errors.log (أخطاء حقيقية فقط) ──────────────────────────
    error_handler = RotatingFileHandler(
        ERROR_LOG_FILE,
        maxBytes=256 * 1024,   # 256 KB فقط
        backupCount=2,
        encoding="utf-8",
    )
    error_handler.setLevel(logging.WARNING)
    error_handler.addFilter(OnlyErrorsFilter())
    error_handler.setFormatter(error_formatter)
    root_logger.addHandler(error_handler)

    # ── 3. ملف crashes.log (استثناءات غير معالجة) ──────────────────────
    _setup_crash_logger()
    _log_startup_banner()
    root_logger._scr_logging_ready = True
    return root_logger


def _setup_crash_logger():
    crash_formatter = ExceptionFormatter(
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "💥 CRASH  %(asctime)s\n"
        "  %(message)s\n",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    crash_handler = RotatingFileHandler(
        CRASH_LOG_FILE,
        maxBytes=512 * 1024,
        backupCount=1,
        encoding="utf-8",
    )
    crash_handler.setLevel(logging.CRITICAL)
    crash_handler.setFormatter(crash_formatter)

    crash_logger = logging.getLogger("BOT_CRASH")
    crash_logger.setLevel(logging.CRITICAL)
    crash_logger.addHandler(crash_handler)
    crash_logger.propagate = False

    def _excepthook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        crash_logger.critical(
            f"{exc_type.__name__}: {exc_value}",
            exc_info=(exc_type, exc_value, exc_tb),
        )

    sys.excepthook = _excepthook


def _log_startup_banner():
    banner_logger = logging.getLogger("STARTUP")
    banner_logger.info(
        "\n"
        "╔══════════════════════════════════════════════╗\n"
        f"║  🤖 Bot Logger Started — {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  ║\n"
        f"║  📁 All logs  : logs/all.log                 ║\n"
        f"║  🔴 Errors    : logs/errors.log              ║\n"
        f"║  💥 Crashes   : logs/crashes.log             ║\n"
        "╚══════════════════════════════════════════════╝"
    )


def get_log_summary() -> dict:
    summary = {}
    for label, path in [("all", ALL_LOG_FILE), ("errors", ERROR_LOG_FILE), ("crashes", CRASH_LOG_FILE)]:
        if os.path.exists(path):
            size_kb = os.path.getsize(path) / 1024
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
            error_count = sum(
                1 for ln in lines
                if any(kw in ln for kw in ("ERROR", "CRITICAL", "WARNING", "💥", "🔴"))
            )
            summary[label] = {
                "path":        path,
                "size_kb":     round(size_kb, 2),
                "total_lines": len(lines),
                "error_lines": error_count,
            }
        else:
            summary[label] = {"path": path, "exists": False}
    return summary
