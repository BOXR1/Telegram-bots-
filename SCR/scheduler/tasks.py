import asyncio
import logging
import os
import signal
import time

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from SCR.config import OWNER_ID
from SCR.database import reset_monthly_leaderboard
from SCR.games.common import cleanup_inactive_sessions, cleanup_caches
from SCR.database.pool import get_db_pool

scheduler = AsyncIOScheduler(job_defaults={'max_instances': 1, 'coalesce': True})
log = logging.getLogger(__name__)

_bot = None

# ── Watchdog: تتبع آخر تحديث وصل ────────────────────────────────────────────
_last_update_ts: float = time.time()   # يُضبط عند الإقلاع، يُحدَّث عند كل update

def record_update() -> None:
    """يُستدعى من WatchdogMiddleware عند كل رسالة/callback/inline يصل."""
    global _last_update_ts
    _last_update_ts = time.time()


def set_bot(bot):
    global _bot
    _bot = bot


async def monthly_reset_task():
    # جلب بطل الموسم المنتهي قبل التصفير
    from SCR.database.stats import get_all_seasons_with_champions
    from SCR.database.groups import get_all_groups
    import html as _html

    # جلب إحصائيات الموسم المنتهي قبل التصفير
    seasons_before = await get_all_seasons_with_champions()

    result = await reset_monthly_leaderboard()
    if not result:
        return

    # جلب بيانات الموسم الذي انتهى للتو (آخر موسم)
    seasons_after = await get_all_seasons_with_champions()
    ended = seasons_after[-1] if seasons_after else None

    if _bot:
        # ── إشعار المالك ─────────────────────────────────────────
        try:
            await _bot.send_message(
                chat_id=OWNER_ID,
                text="🔄 <b>تصفير لوحة الترتيب</b>\n\n"
                     "تم تصفير لوحة الترتيب بنجاح 🎉\n"
                     "ابدأ الموسم الجديد من جديد 🚀",
                parse_mode="HTML"
            )
        except Exception:
            pass

        # ── إشعار المجموعات ───────────────────────────────────────
        if ended:
            season_num = ended["number"]
            champ = _html.escape(str(ended["champion_name"]))
            champ_wins = ended["champion_wins"]
            champ_pts  = ended["champion_points"]
            total_p    = ended["total_players"]

            announce = (
                f"🏆 <b>انتهى الموسم {season_num}!</b>\n\n"
                f"<blockquote>"
                f"🥇 <b>بطل الموسم:</b> {champ}\n"
                f"🏅 الانتصارات: {champ_wins}  •  💰 النقاط: {champ_pts}\n"
                f"👥 المشاركون: {total_p} لاعب"
                f"</blockquote>\n\n"
                f"🌟 الموسم {season_num + 1} بدأ الآن!\n"
                f"<i>المستويات والـ XP محفوظة — النقاط تبدأ من الصفر</i> 🚀"
            )

            groups = await get_all_groups()
            sent = 0
            for chat_id in groups:
                try:
                    await _bot.send_message(chat_id, announce, parse_mode="HTML")
                    sent += 1
                except Exception:
                    pass
            log.info(f"✅ إشعار الموسم {season_num} أُرسل لـ {sent}/{len(groups)} مجموعة")


def schedule_monthly_reset():
    scheduler.add_job(
        monthly_reset_task,
        'cron',
        day=1,
        hour=0,
        minute=0,
        id='monthly_leaderboard_reset'
    )


async def cleanup_inactive_sessions_task():
    await cleanup_inactive_sessions()


def cache_cleanup_task():
    cleanup_caches()


def cleanup_inline_games_task():
    """تنظيف جلسات ألعاب الـ Inline القديمة — يُشغَّل كل 15 دقيقة."""
    try:
        from SCR.handlers.inline_games._state import (
            inline_pending_rooms, inline_active_games,
            inline_ms_games, inline_mill_games,
            inline_checkers_games, inline_xo8_games,
            inline_quiz_games, inline_multiquiz_games,
        )
    except ImportError:
        return

    now = time.time()
    MAX_AGE = 1800  # 30 دقيقة

    removed = 0

    for store, name_field in [
        (inline_pending_rooms, "created_at"),
        (inline_active_games,  "created_at"),
    ]:
        stale = [k for k, v in store.items()
                 if now - v.get(name_field, now) > MAX_AGE]
        for k in stale:
            store.pop(k, None)
            removed += 1

    for store in (inline_ms_games, inline_mill_games,
                  inline_xo8_games, inline_quiz_games,
                  inline_multiquiz_games):
        stale = [k for k, v in store.items()
                 if now - v.get("start_time", v.get("round_start", now)) > MAX_AGE]
        for k in stale:
            store.pop(k, None)
            removed += 1

    for k, v in list(inline_checkers_games.items()):
        if now - v.get("start_time", now) > MAX_AGE:
            inline_checkers_games.pop(k, None)
            removed += 1

    if removed:
        log.info(f"تنظيف inline games: حُذفت {removed} جلسة قديمة")


async def metrics_flush_task():
    """يحفظ عدّادات metrics من الذاكرة إلى DB كل 5 دقائق."""
    try:
        from SCR.core import metrics
        await metrics.flush_to_db()
    except Exception as e:
        log.debug(f"metrics flush: {e}")


async def db_maintenance_task():
    """
    صيانة دورية للقاعدة كل 60 دقيقة:
      • PRAGMA optimize — يُحسّن خطط الاستعلامات.
      • WAL PASSIVE checkpoint — يُنجز ما يستطيع دون انتظار.
      • يطبع إحصائيات الـPool للمراقبة.
    """
    try:
        pool = await get_db_pool()

        stats = pool.stats()
        log.info(
            f"📊 Pool stats — active={stats['active']} | "
            f"waiters={stats['waiters']} | "
            f"available={stats['available']}/{stats['pool_size']} | "
            f"timeouts={stats['timeouts']} | "
            f"total={stats['total']}"
        )

        result = await pool.maintenance()
        ckpt = result.get("checkpoint")
        if ckpt:
            if ckpt[0] == 1 and ckpt[1] == -1 and ckpt[2] == -1:
                log.debug(
                    "🛠️ DB maintenance: WAL checkpoint مشغول — طبيعي عند تشغيل البوت"
                )
            else:
                log.info(
                    f"🛠️ DB maintenance: optimize={result['optimized']}, "
                    f"checkpoint(busy={ckpt[0]}, log={ckpt[1]}, done={ckpt[2]})"
                )
    except Exception as e:
        log.warning(f"DB maintenance failed: {e}")


async def db_cleanup_task():
    """
    تنظيف دوري لقاعدة البيانات يومياً لمنع تضخّمها:
      • recent_sessions: يحذف الجلسات الأقدم من 7 أيام
      • millionaire_history: يبقي آخر 500 سجل فقط
      • inline_quiz_history: يبقي آخر 500 سجل فقط
      • confession_reply_links: يبقي آخر 1000 سجل فقط
      • fsm_storage: يحذف الحالات الأقدم من 3 أيام
      • message_activity: يحذف الأقدم من 30 يوم
      • VACUUM لاسترجاع المساحة
    """
    try:
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            await conn.execute("PRAGMA journal_mode=WAL")

            # channel_roulette_sessions — جلسات منتهية أقدم من 30 يوم (نستخدم نفس conn لتجنب deadlock)
            try:
                cur_roul = await conn.execute(
                    """DELETE FROM channel_roulette_sessions
                       WHERE status IN ('drawn', 'cancelled')
                       AND created_at < datetime('now', '-30 days')"""
                )
                roul_deleted = cur_roul.rowcount
                if roul_deleted:
                    log.info(f"🗑 roulette cleanup: حذف {roul_deleted} جلسة منتهية")
            except Exception as e:
                log.warning(f"roulette cleanup failed: {e}")

            # recent_sessions — احذف ما هو أقدم من 7 أيام
            cur = await conn.execute(
                "DELETE FROM recent_sessions WHERE played_at < datetime('now', '-7 days')"
            )
            rs_deleted = cur.rowcount

            # millionaire_history — احتفظ بآخر 500 سجل
            cur = await conn.execute("""
                DELETE FROM millionaire_history
                WHERE id NOT IN (
                    SELECT id FROM millionaire_history ORDER BY id DESC LIMIT 500
                )
            """)
            mh_deleted = cur.rowcount

            # inline_quiz_history — احتفظ بآخر 500 سجل
            cur = await conn.execute("""
                DELETE FROM inline_quiz_history
                WHERE id NOT IN (
                    SELECT id FROM inline_quiz_history ORDER BY id DESC LIMIT 500
                )
            """)
            iqh_deleted = cur.rowcount

            # inline_quiz_global_history — احتفظ بآخر 500 سجل
            cur = await conn.execute("""
                DELETE FROM inline_quiz_global_history
                WHERE id NOT IN (
                    SELECT id FROM inline_quiz_global_history ORDER BY id DESC LIMIT 500
                )
            """)
            iqgh_deleted = cur.rowcount

            # confession_reply_links — احذف الأقدم من 30 يوماً
            cur = await conn.execute(
                "DELETE FROM confession_reply_links WHERE created_at < datetime('now', '-30 days')"
            )
            crl_deleted = cur.rowcount

            # fsm_storage — احذف الحالات الأقدم من 3 أيام
            cur = await conn.execute(
                "DELETE FROM fsm_storage WHERE updated_at < datetime('now', '-3 days')"
            )
            fsm_deleted = cur.rowcount if cur.rowcount >= 0 else 0

            # message_activity — احذف الأقدم من 30 يوماً
            cur = await conn.execute(
                "DELETE FROM message_activity WHERE date < date('now', '-30 days')"
            )
            ma_deleted = cur.rowcount

            await conn.commit()

            log.info(
                f"🗑️ DB Cleanup: recent_sessions={rs_deleted} | "
                f"millionaire_history={mh_deleted} | "
                f"inline_quiz_history={iqh_deleted} | "
                f"inline_quiz_global_history={iqgh_deleted} | "
                f"confession_reply_links={crl_deleted} | "
                f"fsm_storage={fsm_deleted} | "
                f"message_activity={ma_deleted}"
            )

            # VACUUM لاسترجاع المساحة من القرص
            try:
                await conn.execute("VACUUM")
                log.info("✅ VACUUM اكتمل — تم استرجاع مساحة القرص")
            except Exception as ve:
                log.warning(f"VACUUM تخطّي: {ve}")

    except Exception as e:
        log.warning(f"DB cleanup failed: {e}")


async def pool_health_task():
    """
    يراقب صحة الـPool كل دقيقة ويُنبّه إن اقترب من الحد.
    لا يُرسل إشعاراً إن كان كل شيء طبيعياً.
    """
    try:
        pool = await get_db_pool()
        stats = pool.stats()
        usage_pct = (stats['active'] / stats['pool_size']) * 100 if stats['pool_size'] else 0
        if usage_pct > 80:
            log.warning(
                f"⚠️ Pool عالي الاستخدام: {usage_pct:.0f}% "
                f"({stats['active']}/{stats['pool_size']}), "
                f"منتظرون={stats['waiters']}"
            )
    except Exception:
        pass


async def disk_monitor_task():
    """
    يراقب مساحة القرص كل 6 ساعات ويُنبّه المالك إذا اقتربت من الامتلاء.
    إذا انخفضت عن 100MB يبدأ التنظيف التلقائي.
    """
    import shutil
    try:
        stat = shutil.disk_usage("/")
        free_mb = stat.free / (1024 * 1024)
        total_mb = stat.total / (1024 * 1024)
        used_pct = (stat.used / stat.total) * 100

        log.info(f"💾 مساحة القرص: {free_mb:.0f} MB متاح ({used_pct:.0f}% مستخدم)")

        if free_mb < 100:
            log.warning(f"⚠️ مساحة القرص منخفضة: {free_mb:.0f} MB فقط — جاري التنظيف...")
            await db_cleanup_task()

            if _bot:
                try:
                    from SCR.config import OWNER_ID
                    await _bot.send_message(
                        chat_id=OWNER_ID,
                        text=(
                            f"⚠️ <b>تحذير: مساحة القرص منخفضة</b>\n\n"
                            f"💾 المتاح: <b>{free_mb:.0f} MB</b> من {total_mb:.0f} MB\n"
                            f"📊 المستخدم: <b>{used_pct:.0f}%</b>\n\n"
                            f"تم تشغيل التنظيف التلقائي للسجلات وقاعدة البيانات."
                        ),
                        parse_mode="HTML"
                    )
                except Exception:
                    pass
    except Exception as e:
        log.debug(f"disk monitor: {e}")


async def wal_checkpoint_task():
    """WAL checkpoint سريع كل 30 دقيقة لمنع تضخّم ملف WAL."""
    try:
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            cur = await conn.execute('PRAGMA wal_checkpoint(PASSIVE)')
            row = await cur.fetchone()
            if row and row[1] > 0:
                log.debug(f"WAL checkpoint: log={row[1]}, done={row[2]}")
    except Exception as e:
        log.debug(f"wal_checkpoint_task: {e}")


async def weekly_report_task():
    """ترسل تقريراً أسبوعياً لأصحاب القنوات الذين فعّلوا هذه الميزة."""
    if not _bot:
        return
    try:
        import datetime
        from SCR.database.channels import get_channels_with_weekly_report
        channels = await get_channels_with_weekly_report()
        for ch in channels:
            channel_id = ch["channel_id"]
            user_id = ch["user_id"]
            title = ch["title"] or "القناة"
            try:
                member_count = await _bot.get_chat_member_count(channel_id)
                members_line = f"{member_count:,}"
            except Exception:
                members_line = "غير متاح"
            text = (
                f"📈 <b>التقرير الأسبوعي — {title}</b>\n\n"
                f"<blockquote>"
                f"👥 <b>المشتركون:</b>  {members_line}\n"
                f"📅 <b>التاريخ:</b>  {datetime.date.today()}"
                f"</blockquote>"
            )
            try:
                await _bot.send_message(user_id, text, parse_mode="HTML")
            except Exception as e:
                log.warning(f"weekly_report: فشل إرسال تقرير {channel_id}: {e}")
    except Exception as e:
        log.error(f"weekly_report_task: {e}")


async def scheduled_post_task():
    """ينشر الرسائل المجدولة في القنوات عند حلول الوقت المحدد."""
    if not _bot:
        return
    try:
        import datetime
        from SCR.database.channels import get_channels_with_scheduled_posts, update_scheduled_last_sent
        channels = await get_channels_with_scheduled_posts()
        now_utc = datetime.datetime.utcnow()
        current_hour_str = f"{now_utc.hour:02d}:00"
        for ch in channels:
            scheduled_time = ch.get("scheduled_time", "09:00")
            # تحقق أن الساعة الحالية تطابق الوقت المحدد
            if scheduled_time != current_hour_str:
                continue
            interval = ch.get("scheduled_interval", "daily")
            last_sent_str = ch.get("scheduled_last_sent", "")
            if last_sent_str:
                try:
                    last_sent = datetime.datetime.fromisoformat(last_sent_str)
                    delta = now_utc - last_sent
                    min_gap = {"daily": 82800, "weekly": 604800, "monthly": 86400 * 28}
                    if delta.total_seconds() < min_gap.get(interval, 82800):
                        continue
                except Exception:
                    pass
            try:
                await _bot.send_message(ch["channel_id"], ch["scheduled_msg"], parse_mode="HTML")
                await update_scheduled_last_sent(ch["channel_id"])
                log.info(f"scheduled_post: ✅ نشرت رسالة مجدولة في {ch['channel_id']} ({interval} @ {scheduled_time})")
            except Exception as e:
                log.warning(f"scheduled_post: فشل نشر في {ch['channel_id']}: {e}")
    except Exception as e:
        log.error(f"scheduled_post_task: {e}")


async def milestone_check_task():
    """يفحص عدد المشتركين ويرسل إشعاراً عند بلوغ الهدف المحدد."""
    if not _bot:
        return
    try:
        from SCR.database.channels import get_channels_with_milestone, set_notify_milestone
        channels = await get_channels_with_milestone()
        for ch in channels:
            channel_id = ch["channel_id"]
            user_id = ch["user_id"]
            target = ch["notify_milestone"]
            try:
                count = await _bot.get_chat_member_count(channel_id)
                if count >= target:
                    title = ch["title"] or "القناة"
                    await _bot.send_message(
                        user_id,
                        f"🎉 <b>تهانينا! وصلت قناة {title} إلى {count:,} مشترك!</b>\n\n"
                        f"لقد تجاوزت هدفك المحدد وهو {target:,} مشترك 🏆",
                        parse_mode="HTML"
                    )
                    await set_notify_milestone(channel_id, 0)
                    log.info(f"milestone_check: أُرسل إشعار الهدف للقناة {channel_id}")
            except Exception as e:
                err_str = str(e).lower()
                # القناة محذوفة أو البوت مُقال — أوقف التنبيه حتى لا يتكرر كل 30 دقيقة
                if any(k in err_str for k in ("forbidden", "chat not found", "kicked", "not a member", "deactivated")):
                    log.info(f"milestone_check: قناة غير نشطة {channel_id}، إيقاف التنبيه تلقائياً")
                    try:
                        await set_notify_milestone(channel_id, 0)
                    except Exception:
                        pass
                else:
                    log.warning(f"milestone_check: خطأ في القناة {channel_id}: {e}")
    except Exception as e:
        log.error(f"milestone_check_task: {e}")


async def watchdog_task():
    """
    Watchdog: يكتشف تجمّد الـ polling ويُعيد التشغيل تلقائياً.

    الخوارزمية:
      1. إذا لم يصل أي تحديث منذ أكثر من IDLE_THRESHOLD ثانية
         → نُجرّب ping للـ Telegram API (get_me) بمهلة 10 ثواني
      2. إذا نجح الـ ping → البوت ساكت فقط (لا مستخدمين) → لا إجراء
      3. إذا فشل/تجمد الـ ping → البوت حقاً متجمد → SIGTERM لإعادة التشغيل النظيفة
    """
    IDLE_THRESHOLD = 300   # 5 دقائق بدون أي تحديث قبل التحقق
    PING_TIMEOUT   = 10    # مهلة get_me (ثانية)

    if not _bot:
        return

    idle = time.time() - _last_update_ts
    if idle <= IDLE_THRESHOLD:
        return   # البوت نشط — لا شيء

    # ── تجربة ping للـ API لتأكيد التجمّد ───────────────────────────────────
    try:
        await asyncio.wait_for(_bot.get_me(), timeout=PING_TIMEOUT)
        # API يستجيب → البوت بخير، فقط لا يوجد مستخدمون نشطون
        return
    except asyncio.TimeoutError:
        reason = f"get_me جمد ({PING_TIMEOUT}ث)"
    except Exception as e:
        reason = str(e)

    # ── تأكّد: هل نجح آخر ping من قبل؟ (تجنّب restart عند انقطاع مؤقت) ────
    log.error(
        f"🐕 Watchdog: البوت متجمد منذ {idle:.0f}ث — {reason}\n"
        "→ إرسال SIGTERM لإعادة التشغيل النظيفة عبر run_forever()..."
    )

    try:
        await _bot.send_message(
            chat_id=OWNER_ID,
            text=(
                f"🐕 <b>Watchdog تنبيه</b>\n\n"
                f"⚠️ البوت متجمد منذ <b>{idle:.0f} ثانية</b>\n"
                f"📡 السبب: <code>{reason}</code>\n\n"
                "🔄 جاري إعادة التشغيل التلقائية الآن..."
            ),
            parse_mode="HTML",
        )
    except Exception:
        pass   # لو فشل الإشعار لا نوقف عملية الـ restart

    os.kill(os.getpid(), signal.SIGTERM)


def setup_scheduler(bot):
    set_bot(bot)
    scheduler.add_job(cleanup_inactive_sessions_task,  'interval', minutes=15)
    scheduler.add_job(cleanup_inline_games_task,       'interval', minutes=15)
    scheduler.add_job(db_maintenance_task,            'interval', minutes=60)
    scheduler.add_job(metrics_flush_task,             'interval', minutes=30)
    scheduler.add_job(pool_health_task,               'interval', minutes=10)
    scheduler.add_job(wal_checkpoint_task,            'interval', minutes=30)
    scheduler.add_job(db_cleanup_task,                'interval', hours=24)
    scheduler.add_job(disk_monitor_task,              'interval', hours=6)
    scheduler.add_job(scheduled_post_task,            'interval', hours=1)
    scheduler.add_job(milestone_check_task,           'interval', minutes=30)
    scheduler.add_job(watchdog_task,                  'interval', minutes=1)
    scheduler.add_job(weekly_report_task,             'cron',     day_of_week='sun', hour=9, minute=0)
    schedule_monthly_reset()

    if not scheduler.running:
        scheduler.start()
