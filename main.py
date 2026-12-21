import asyncio
try:
    import uvloop
    uvloop.install()
except ImportError:
    pass

import logging
import os
import signal
import sys

# إنشاء مجلد logs قبل أي استيراد يحتاجه
os.makedirs(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs"), exist_ok=True)

from SCR.bot import bot, dp, logger
from SCR.database import init_database, run_migrations
from SCR.games.common import init_common, cleanup_inactive_sessions
from SCR.handlers import register_all_handlers, register_late_handlers
from SCR.scheduler import setup_scheduler
from SCR.games.registry import register_all_games
from SCR.games.channel_quiz.db import init_channel_quiz_tables
from SCR.database.roulette import ensure_roulette_columns
from SCR.handlers.channel_roulette import recover_roulette_sessions
from SCR.core.health import start_health_server
from SCR.core import metrics as _metrics


def _free_disk_space():
    """
    يتحقق من المساحة المتاحة على القرص قبل الإقلاع.
    إذا كانت المساحة أقل من 50MB يقوم بـ:
      1. حذف ملفات السجلات القديمة (الـ backup)
      2. تفريغ ملفات WAL وSHM لقاعدة البيانات
      3. تقليص ملفات السجلات الحالية إذا كانت كبيرة
    """
    import shutil
    import glob as _glob

    _log = logging.getLogger("STARTUP.disk")
    base_dir = os.path.dirname(os.path.abspath(__file__))

    try:
        check_path = os.path.dirname(os.path.abspath(__file__))
        stat = shutil.disk_usage(check_path)
        free_mb = stat.free / (1024 * 1024)
        total_mb = stat.total / (1024 * 1024)
        _log.info(f"💾 مساحة القرص: {free_mb:.1f} MB متاح من {total_mb:.1f} MB")

        if free_mb >= 100:
            return  # كافية — لا حاجة للتنظيف

        _log.warning(f"⚠️ مساحة القرص منخفضة ({free_mb:.1f} MB) — بدء التنظيف التلقائي...")
        freed = 0.0

        # ── 1. حذف ملفات السجلات القديمة (backup) ─────────────────────
        log_patterns = [
            os.path.join(base_dir, "SCR", "logs", "*.log.*"),
            os.path.join(base_dir, "logs", "*.log.*"),
        ]
        for pattern in log_patterns:
            for f in _glob.glob(pattern):
                try:
                    size = os.path.getsize(f) / (1024 * 1024)
                    os.remove(f)
                    freed += size
                    _log.warning(f"🗑️ حُذف سجل قديم: {f} ({size:.2f} MB)")
                except Exception:
                    pass

        # ── 2. تقليص ملفات السجلات الحالية إذا تجاوزت 5MB ────────────
        current_logs = [
            os.path.join(base_dir, "SCR", "logs", "all.log"),
            os.path.join(base_dir, "SCR", "logs", "errors.log"),
            os.path.join(base_dir, "logs", "all.log"),
            os.path.join(base_dir, "logs", "errors.log"),
        ]
        for f in current_logs:
            if os.path.exists(f):
                size = os.path.getsize(f) / (1024 * 1024)
                if size > 2:
                    try:
                        with open(f, "w", encoding="utf-8") as fh:
                            fh.write(f"[تم تقليص السجل تلقائياً - {size:.2f} MB محذوف]\n")
                        freed += size
                        _log.warning(f"✂️ قُلّص: {f} ({size:.2f} MB)")
                    except Exception:
                        pass

        # ── 3. لا تحذف WAL يدوياً ─────────────────────────────────────
        # ملف WAL جزء من قاعدة SQLite. تفريغه بـ open(..., "w") أثناء
        # وجود قاعدة مفتوحة قد يقطع معاملات صحيحة ويتسبب في تلف البيانات.
        # SQLite/DatabasePool يتولى checkpoint الآمن عند التهيئة والصيانة.
        wal_patterns = [
            os.path.join(base_dir, "SCR", "var", "db", "*.db-wal"),
            os.path.join(base_dir, "SCR", "var", "db", "*.db-shm"),
        ]
        for pattern in wal_patterns:
            for f in _glob.glob(pattern):
                try:
                    size = os.path.getsize(f) / (1024 * 1024)
                    _log.info(
                        f"ترك ملف SQLite الجانبي كما هو ليُعالج بأمان: "
                        f"{os.path.basename(f)} ({size:.2f} MB)"
                    )
                except Exception:
                    pass

        # ── 4. حذف pip cache ─────────────────────────────────────────────
        pip_cache_dirs = [
            os.path.expanduser("~/.cache/pip"),
            os.path.join(os.path.expanduser("~/.cache"), "pip"),
            "/tmp/pip-*",
        ]
        for d in pip_cache_dirs:
            if os.path.isdir(d):
                try:
                    size = sum(
                        os.path.getsize(os.path.join(r, f))
                        for r, _, fs in os.walk(d) for f in fs
                    ) / (1024 * 1024)
                    shutil.rmtree(d, ignore_errors=True)
                    freed += size
                    _log.warning(f"🗑️ pip cache حُذف: {d} ({size:.2f} MB)")
                except Exception:
                    pass

        stat_after = shutil.disk_usage("/")
        free_after = stat_after.free / (1024 * 1024)
        _log.warning(f"✅ تم تحرير ≈{freed:.1f} MB — المساحة الآن: {free_after:.1f} MB")

        if free_after < 10:
            _log.error(
                f"🚨 القرص شبه ممتلئ ({free_after:.1f} MB فقط)! "
                "البوت قد يتوقف. يُرجى تفريغ مساحة يدوياً."
            )

    except Exception as e:
        logging.getLogger("STARTUP.disk").warning(f"فحص القرص فشل: {e}")


def _kill_old_instances():
    """ينهي أي نسخ قديمة بإشارة TERM (مع مهلة) ثم KILL كملاذ أخير."""
    import time as _t
    my_pid = os.getpid()
    try:
        import subprocess
        result = subprocess.run(
            ["pgrep", "-f", "python.*main.py"],
            capture_output=True, text=True
        )
        old_pids = []
        for line in result.stdout.strip().splitlines():
            try:
                pid = int(line.strip())
                if pid != my_pid:
                    old_pids.append(pid)
            except ValueError:
                continue
        # أولاً: SIGTERM للسماح بالإغلاق الآمن
        for pid in old_pids:
            try:
                os.kill(pid, signal.SIGTERM)
                logging.getLogger(__name__).info(f"إنهاء (TERM) نسخة قديمة: PID={pid}")
            except Exception:
                pass
        # مهلة ثانية للسماح بالخروج الآمن
        _t.sleep(2)
        # ثانياً: SIGKILL لما لم يستجب
        for pid in old_pids:
            try:
                os.kill(pid, 0)  # هل ما زال حيّاً؟
                os.kill(pid, signal.SIGKILL)
                logging.getLogger(__name__).warning(f"إجبار إغلاق (KILL) PID={pid}")
            except ProcessLookupError:
                pass
            except Exception:
                pass
    except Exception:
        pass


def register_game_modules():
    """تسجيل جميع وحدات الألعاب تلقائياً عبر نظام الاكتشاف."""
    registered = register_all_games(dp)
    logger.info(f"تم تسجيل {registered} لعبة بنجاح")


async def on_startup():
    """إجراءات عند بدء تشغيل البوت"""
    logger.info("Bot is starting up...")

    try:
        bot_info = await bot.get_me()
        logger.info(f"Bot: @{bot_info.username} (ID: {bot_info.id})")
        logger.info("Bot API 9.3 features supported")

        import SCR.config as cfg
        cfg.BOT_USERNAME = bot_info.username or ""
        logger.info(f"BOT_USERNAME updated to: {bot_info.username}")
    except Exception as e:
        logger.error(f"خطأ أثناء startup: {e}", exc_info=True)
        raise

    try:
        from SCR.utils.subscription import resolve_channel_id
        channel_id = await resolve_channel_id()
        logger.info(f"✅ قناة الاشتراك الإجباري جاهزة: ID={channel_id}")
    except Exception as e:
        logger.warning(f"⚠️ لم يتم تحليل ID القناة عند البدء: {e}")

    try:
        await init_channel_quiz_tables()
        logger.info("✅ جداول channel_quiz جاهزة")
    except Exception as e:
        logger.warning(f"⚠️ فشل تهيئة جداول channel_quiz: {e}")

    try:
        from aiogram.types import (
            BotCommand,
            BotCommandScopeDefault,
            BotCommandScopeAllPrivateChats,
            BotCommandScopeAllGroupChats,
            BotCommandScopeAllChatAdministrators,
        )
        commands = [
            BotCommand(command="start",         description="🏠 القائمة الرئيسية"),
            BotCommand(command="help",          description="❓ المساعدة وقائمة الأوامر"),
            BotCommand(command="connectfour",   description="🎯 لعبة أربعة على التوالي"),
            BotCommand(command="wouldrather",   description="🤔 لعبة لو خيروك الجماعية"),
            BotCommand(command="admin",         description="⚙️ لوحة المشرف"),
        ]
        for scope in (
            BotCommandScopeDefault(),
            BotCommandScopeAllPrivateChats(),
            BotCommandScopeAllGroupChats(),
            BotCommandScopeAllChatAdministrators(),
        ):
            try:
                await bot.delete_my_commands(scope=scope)
            except Exception:
                pass

        await bot.set_my_commands(commands, scope=BotCommandScopeDefault())
        await bot.set_my_commands(commands, scope=BotCommandScopeAllPrivateChats())
        await bot.set_my_commands(commands, scope=BotCommandScopeAllGroupChats())
        await bot.set_my_commands(commands, scope=BotCommandScopeAllChatAdministrators())
        logger.info(f"✅ تم تسجيل {len(commands)} أمر في قائمة Telegram (جميع النطاقات)")
    except Exception as e:
        logger.warning(f"تحذير: فشل تسجيل أوامر البوت: {e}")

    try:
        from SCR.games.hideseek.game import load_games, restore_game_tasks
        load_games()
        from SCR.core.game_state import (
            restore_game_state,
            rearm_game_timers,
            start_game_state_persistence,
            state_store_count,
        )
        restored = await restore_game_state()
        rearmed = await rearm_game_timers()
        start_game_state_persistence()
        logger.info(
            "✅ تم استعادة حالة الألعاب: "
            f"{restored['stores']} مخزناً / {restored['records']} سجلاً "
            f"وإعادة تشغيل {rearmed} مؤقتاً "
            f"(إجمالي المخازن المسجلة: {state_store_count()})"
        )
        await restore_game_tasks(bot)
        from SCR.bot import logger as _hs_logger
        _hs_logger.info("✅ تم استعادة الألعاب النشطة")
    except Exception as e:
        try:
            from SCR.bot import logger as _hs_logger
            _hs_logger.warning(f"⚠️ فشل استعادة الألعاب: {e}")
        except Exception:
            pass


async def on_shutdown():
    """إجراءات عند إيقاف البوت — حفظ الحالة قبل إغلاق الموارد."""
    logger.info("Bot is shutting down...")

    try:
        # لا ننظف الجلسات هنا: الإيقاف/إعادة التشغيل ليس انتهاءً للعبة.
        # التنظيف الدوري هو المسؤول عن الألعاب التي انتهت صلاحيتها فعلاً.
        from SCR.core.game_state import stop_game_state_persistence
        await stop_game_state_persistence()
        logger.info("تم حفظ حالة الألعاب وإيقاف مراقب اللقطات")
    except Exception as e:
        logger.warning(f"خطأ أثناء حفظ حالة الألعاب: {e}")

    try:
        await bot.session.close()
        logger.info("تم إغلاق جلسة البوت")
    except Exception as e:
        logger.warning(f"خطأ أثناء إغلاق الجلسة: {e}")


_handlers_registered = False


async def main():
    """نقطة الدخول الرئيسية للبوت"""
    global _handlers_registered
    try:
        _free_disk_space()
        await init_database()
        logger.info("Database initialized")

        # تطبيق الترحيلات (XP، إنجازات، FSM، metrics، …)
        await run_migrations()
        logger.info("Migrations applied")

        # تهيئة أعمدة وجدول روليت القناة
        await ensure_roulette_columns()
        logger.info("Roulette columns initialized")

        # استرداد جلسات الروليت المفتوحة بعد إعادة التشغيل
        await recover_roulette_sessions(bot)
        logger.info("Roulette sessions recovered")

        # تشغيل خادم health/metrics في الخلفية
        health_port = int(os.environ.get("HEALTH_PORT", "8000"))
        try:
            await start_health_server(health_port)
        except Exception as e:
            logger.warning(f"تخطّينا health server: {e}")

        if not _handlers_registered:
            init_common(bot, dp)

            register_all_handlers(dp, bot)

            register_game_modules()

            register_late_handlers(dp, bot)

            setup_scheduler(bot)
            logger.info("Scheduler setup complete")

            dp.startup.register(on_startup)
            dp.shutdown.register(on_shutdown)

            _handlers_registered = True
        else:
            logger.info("Handlers already registered, skipping re-registration")

        # افتراضياً لا نُسقط التحديثات المعلّقة لتفادي ضياع رسائل المستخدمين
        drop_pending = os.environ.get("DROP_PENDING_UPDATES", "0") in ("1", "true", "yes")
        await bot.delete_webhook(drop_pending_updates=drop_pending)

        allowed = [
            "message", "edited_message", "callback_query", "inline_query",
            "chosen_inline_result", "chat_member", "my_chat_member",
            "chat_join_request", "channel_post", "message_reaction",
            "message_reaction_count", "pre_checkout_query", "shipping_query",
        ]

        # وضع webhook (اختياري) — مفعَّل إذا ضُبط WEBHOOK_URL
        webhook_url = os.environ.get("WEBHOOK_URL", "").strip()
        if webhook_url:
            from aiohttp import web
            from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

            secret = os.environ.get("WEBHOOK_SECRET", "")
            path = os.environ.get("WEBHOOK_PATH", "/telegram/webhook")
            port = int(os.environ.get("WEBHOOK_PORT", "8443"))

            await bot.set_webhook(
                url=webhook_url.rstrip("/") + path,
                drop_pending_updates=drop_pending,
                secret_token=secret or None,
                allowed_updates=allowed,
            )

            app = web.Application()
            handler = SimpleRequestHandler(dispatcher=dp, bot=bot, secret_token=secret or None)
            handler.register(app, path=path)
            setup_application(app, dp, bot=bot)

            logger.info(f"Starting webhook on :{port}{path} → {webhook_url}")
            runner = web.AppRunner(app)
            await runner.setup()
            site = web.TCPSite(runner, host="0.0.0.0", port=port)
            await site.start()
            # ابقَ حيّاً
            while True:
                await asyncio.sleep(3600)
        else:
            logger.info(f"Starting polling... (drop_pending={drop_pending})")
            await dp.start_polling(
                bot,
                allowed_updates=allowed,
                polling_timeout=30,       # مهلة long-polling (ثانية) — يمنع التجميد
            )
    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=True)
        raise


async def _maintenance_loop():
    while True:
        try:
            await asyncio.sleep(300)
            await _metrics.flush_to_db()
            await _metrics.snapshot_and_reset()
            pool = await __import__("SCR.database.pool", fromlist=["get_db_pool"]).get_db_pool()
            await pool.maintenance()
        except Exception as e:
            logger.warning(f"Maintenance loop skipped: {e}")


async def run_forever():
    delay = 2
    max_delay = 60
    maintenance_task = None
    while True:
        try:
            if maintenance_task is None or maintenance_task.done():
                maintenance_task = asyncio.create_task(_maintenance_loop())
            await main()
            return
        except KeyboardInterrupt:
            raise
        except Exception as e:
            logger.error(f"Bot stopped unexpectedly, restarting in {delay}s: {e}", exc_info=True)
            if maintenance_task and not maintenance_task.done():
                maintenance_task.cancel()
            _free_disk_space()
            await asyncio.sleep(delay)
            delay = min(max_delay, delay * 2)


if __name__ == "__main__":
    _kill_old_instances()
    try:
        asyncio.run(run_forever())
    except KeyboardInterrupt:
        logger.info("Bot stopped by user")
    except Exception as e:
        logger.error(f"Bot crashed: {e}", exc_info=True)
        sys.exit(1)
