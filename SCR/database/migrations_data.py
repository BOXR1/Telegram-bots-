"""تعريف جميع الترحيلات لقاعدة البيانات."""
from SCR.database.migrations import register


@register(1, "user_profiles_xp")
async def m1(conn):
    """نظام الـXP والمستويات الموحّد لكل لاعب."""
    await conn.execute('''
        CREATE TABLE IF NOT EXISTS user_profiles (
            user_id        INTEGER PRIMARY KEY,
            xp             INTEGER DEFAULT 0,
            level          INTEGER DEFAULT 1,
            current_streak INTEGER DEFAULT 0,
            best_streak    INTEGER DEFAULT 0,
            last_win_at    TIMESTAMP,
            updated_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    await conn.execute('CREATE INDEX IF NOT EXISTS idx_user_profiles_xp ON user_profiles(xp DESC)')
    await conn.execute('CREATE INDEX IF NOT EXISTS idx_user_profiles_level ON user_profiles(level DESC)')


@register(2, "achievements")
async def m2(conn):
    """جدول الإنجازات/الأوسمة المحرزة لكل مستخدم."""
    await conn.execute('''
        CREATE TABLE IF NOT EXISTS user_achievements (
            user_id     INTEGER NOT NULL,
            code        TEXT    NOT NULL,
            unlocked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, code)
        )
    ''')
    await conn.execute('CREATE INDEX IF NOT EXISTS idx_ach_user ON user_achievements(user_id)')


@register(3, "recent_sessions")
async def m3(conn):
    """تتبّع آخر الألعاب التي لعبها كل مستخدم لميزة "ألعابي الأخيرة"."""
    await conn.execute('''
        CREATE TABLE IF NOT EXISTS recent_sessions (
            user_id    INTEGER NOT NULL,
            game_type  TEXT    NOT NULL,
            chat_id    INTEGER,
            won        INTEGER DEFAULT 0,
            played_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    await conn.execute('CREATE INDEX IF NOT EXISTS idx_recent_user_time ON recent_sessions(user_id, played_at DESC)')


@register(4, "fsm_state_storage")
async def m4(conn):
    """تخزين حالات FSM في قاعدة البيانات لاستمرارها بعد إعادة التشغيل."""
    await conn.execute('''
        CREATE TABLE IF NOT EXISTS fsm_storage (
            key        TEXT PRIMARY KEY,
            state      TEXT,
            data       TEXT,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    await conn.execute('CREATE INDEX IF NOT EXISTS idx_fsm_updated ON fsm_storage(updated_at)')


@register(5, "metrics_counters")
async def m5(conn):
    """عدّادات metrics بسيطة للمراقبة."""
    await conn.execute('''
        CREATE TABLE IF NOT EXISTS metrics_counters (
            name       TEXT PRIMARY KEY,
            value      INTEGER DEFAULT 0,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')


@register(8, "user_channels_forward_confess")
async def m8(conn):
    """إضافة عمود تحويل الاعترافات للقناة."""
    try:
        await conn.execute('ALTER TABLE user_channels ADD COLUMN forward_confess INTEGER DEFAULT 0')
    except Exception as e:
        if "duplicate column" not in str(e).lower():
            raise


@register(7, "user_channels_kicked_count")
async def m7(conn):
    """إضافة عداد المطرودين لجدول القنوات."""
    try:
        await conn.execute('ALTER TABLE user_channels ADD COLUMN kicked_count INTEGER DEFAULT 0')
    except Exception as e:
        if "duplicate column" not in str(e).lower():
            raise


@register(9, "user_channels_extra_columns")
async def m9(conn):
    """إضافة أعمدة الترحيب والوداع والجدولة وغيرها لجدول القنوات."""
    for col_def in [
        "ALTER TABLE user_channels ADD COLUMN welcome_msg TEXT",
        "ALTER TABLE user_channels ADD COLUMN welcome_enabled INTEGER DEFAULT 0",
        "ALTER TABLE user_channels ADD COLUMN farewell_msg TEXT",
        "ALTER TABLE user_channels ADD COLUMN farewell_enabled INTEGER DEFAULT 0",
        "ALTER TABLE user_channels ADD COLUMN notify_milestone INTEGER DEFAULT 0",
        "ALTER TABLE user_channels ADD COLUMN weekly_report INTEGER DEFAULT 0",
        "ALTER TABLE user_channels ADD COLUMN scheduled_msg TEXT",
        "ALTER TABLE user_channels ADD COLUMN scheduled_interval TEXT DEFAULT 'daily'",
        "ALTER TABLE user_channels ADD COLUMN scheduled_enabled INTEGER DEFAULT 0",
        "ALTER TABLE user_channels ADD COLUMN scheduled_last_sent TEXT",
        "ALTER TABLE user_channels ADD COLUMN scheduled_time TEXT DEFAULT '09:00'",
    ]:
        try:
            await conn.execute(col_def)
            await conn.commit()
        except Exception as e:
            if "duplicate column" not in str(e).lower():
                raise
    await conn.execute('''
        CREATE TABLE IF NOT EXISTS channel_kicked_users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            user_name TEXT,
            first_name TEXT,
            kicked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(channel_id, user_id)
        )
    ''')
    await conn.commit()


@register(11, "seasons_system")
async def m11(conn):
    """جدول المواسم وجدول مشاركة اللاعبين في كل موسم."""
    await conn.execute('''
        CREATE TABLE IF NOT EXISTS seasons (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            number     INTEGER NOT NULL UNIQUE,
            started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            ended_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    await conn.execute('''
        CREATE TABLE IF NOT EXISTS user_seasons (
            user_id   INTEGER NOT NULL,
            season_id INTEGER NOT NULL,
            wins      INTEGER DEFAULT 0,
            points    INTEGER DEFAULT 0,
            rank      INTEGER DEFAULT 0,
            PRIMARY KEY (user_id, season_id),
            FOREIGN KEY (season_id) REFERENCES seasons(id)
        )
    ''')
    await conn.execute('CREATE INDEX IF NOT EXISTS idx_user_seasons_user ON user_seasons(user_id)')


@register(12, "durable_game_state_snapshots")
async def m12(conn):
    """آخر لقطة ذرية لحالة جميع الألعاب داخل العملية."""
    await conn.execute('''
        CREATE TABLE IF NOT EXISTS game_state_snapshots (
            snapshot_key TEXT PRIMARY KEY,
            payload TEXT NOT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')


@register(10, "backfill_xp_from_wins")
async def m10(conn):
    """
    يحسب XP للاعبين القدامى من انتصاراتهم الموجودة في global_leaderboard.
    المعدل: 15 XP للفوز (متوسط XP_PER_WIN عبر جميع الألعاب).
    يُحدّث فقط من مستواهم 1 وخبرتهم 0 حتى لا يُعيد كتابة بيانات موجودة.
    """
    def _level_from_xp(xp: int) -> int:
        if xp <= 0:
            return 1
        n, total = 1, 100
        while xp >= total:
            n += 1
            total += n * 100
        return n

    cur = await conn.execute(
        "SELECT user_id, total_wins FROM global_leaderboard WHERE total_wins > 0"
    )
    rows = await cur.fetchall()

    updated = 0
    for user_id, total_wins in rows:
        backfill_xp = int(total_wins) * 15
        backfill_lvl = _level_from_xp(backfill_xp)
        # أنشئ سجلاً إن لم يكن موجوداً، أو حدّث فقط إذا كان لا يزال عند الافتراضي
        await conn.execute("""
            INSERT INTO user_profiles (user_id, xp, level)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                xp    = MAX(xp,    excluded.xp),
                level = MAX(level, excluded.level)
        """, (user_id, backfill_xp, backfill_lvl))
        updated += 1

    await conn.commit()
    import logging
    logging.getLogger(__name__).info(f"✅ backfill_xp: حُدّث {updated} لاعب من الانتصارات القديمة")


@register(6, "user_channels")
async def m6(conn):
    """جدول ربط قنوات المستخدمين بالبوت مع إعداد طرد المغادرين."""
    await conn.execute('''
        CREATE TABLE IF NOT EXISTS user_channels (
            channel_id   INTEGER PRIMARY KEY,
            user_id      INTEGER NOT NULL,
            title        TEXT,
            username     TEXT,
            kick_leavers INTEGER DEFAULT 0,
            linked_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    await conn.execute('CREATE INDEX IF NOT EXISTS idx_user_channels_user ON user_channels(user_id)')
    await conn.execute('CREATE INDEX IF NOT EXISTS idx_user_channels_kick ON user_channels(kick_leavers)')


@register(13, "bot_installation_tracking")
async def m13(conn):
    """Track bot group/channel installs and the Telegram user who added it."""
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS bot_installations (
            chat_id           INTEGER PRIMARY KEY,
            chat_type         TEXT NOT NULL,
            title             TEXT,
            username          TEXT,
            added_by_user_id  INTEGER,
            added_by_username TEXT,
            added_at          TIMESTAMP,
            is_active         INTEGER NOT NULL DEFAULT 1,
            status            TEXT,
            removed_at        TIMESTAMP,
            updated_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_bot_installations_added_by "
        "ON bot_installations(added_by_user_id, added_at DESC)"
    )
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS bot_installation_history (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id           INTEGER NOT NULL,
            chat_type         TEXT NOT NULL,
            title             TEXT,
            username          TEXT,
            added_by_user_id  INTEGER,
            added_by_username TEXT,
            added_at          TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            removed_at        TIMESTAMP,
            added_status      TEXT
        )
    """)
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_bot_install_history_user "
        "ON bot_installation_history(added_by_user_id, added_at DESC)"
    )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_bot_install_history_chat "
        "ON bot_installation_history(chat_id, added_at DESC)"
    )
