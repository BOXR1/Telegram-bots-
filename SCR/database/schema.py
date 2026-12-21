"""
مخطط قاعدة البيانات: إنشاء الجداول والـ indexes
"""

import logging

from SCR.database.pool import get_db_pool


async def init_database():
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS game_stats (
                user_id INTEGER,
                chat_id INTEGER,
                game_type TEXT,
                played INTEGER DEFAULT 0,
                won INTEGER DEFAULT 0,
                PRIMARY KEY (user_id, chat_id, game_type)
            )
        ''')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_game_stats_user ON game_stats(user_id)')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_game_stats_chat ON game_stats(chat_id)')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                last_name TEXT,
                is_bot INTEGER DEFAULT 0,
                is_blocked INTEGER DEFAULT 0,
                first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_users_is_bot ON users(is_bot)')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS groups (
                chat_id INTEGER PRIMARY KEY,
                title TEXT,
                type TEXT,
                first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS suggestions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT,
                first_name TEXT,
                owner_message_id INTEGER NOT NULL,
                suggestion_text TEXT,
                media_type TEXT,
                media_file_id TEXT,
                caption TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                replied INTEGER DEFAULT 0
            )
        ''')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_suggestions_user ON suggestions(user_id)')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_suggestions_owner_msg ON suggestions(owner_message_id)')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS warriors (
                user_id INTEGER PRIMARY KEY,
                warrior_name TEXT NOT NULL,
                level INTEGER DEFAULT 1,
                xp INTEGER DEFAULT 0,
                gold INTEGER DEFAULT 500,
                hp_max INTEGER DEFAULT 100,
                hp_current INTEGER DEFAULT 100,
                base_attack INTEGER DEFAULT 10,
                base_defense INTEGER DEFAULT 5,
                base_speed INTEGER DEFAULT 5,
                active_weapon_id INTEGER DEFAULT NULL,
                inventory TEXT DEFAULT '[]',
                quests TEXT DEFAULT '{}',
                stats TEXT DEFAULT '{"kills":0,"wins":0,"losses":0,"total_damage":0,"battles":0}',
                stat_points INTEGER DEFAULT 0,
                first_join TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_warriors_level ON warriors(level)')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_warriors_gold ON warriors(gold)')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS warrior_weapons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                weapon_code TEXT NOT NULL,
                level INTEGER DEFAULT 1,
                acquired_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES warriors(user_id)
            )
        ''')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_warrior_weapons_user ON warrior_weapons(user_id)')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_warrior_weapons_code ON warrior_weapons(weapon_code)')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS arena_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                state TEXT DEFAULT 'waiting',
                players TEXT DEFAULT '[]',
                player_states TEXT DEFAULT '{}',
                turn_index INTEGER DEFAULT 0,
                winner_id INTEGER DEFAULT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                started_at TIMESTAMP DEFAULT NULL,
                finished_at TIMESTAMP DEFAULT NULL
            )
        ''')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_arena_chat ON arena_sessions(chat_id)')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_arena_state ON arena_sessions(state)')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS warrior_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                type TEXT NOT NULL,
                amount INTEGER NOT NULL,
                meta TEXT DEFAULT '{}',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES warriors(user_id)
            )
        ''')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_warrior_trans_user ON warrior_transactions(user_id)')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS weapons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                type TEXT NOT NULL,
                rarity TEXT NOT NULL,
                base_atk INTEGER NOT NULL,
                base_def INTEGER NOT NULL,
                speed INTEGER NOT NULL,
                crit INTEGER NOT NULL,
                special TEXT,
                price INTEGER NOT NULL,
                upgrades TEXT NOT NULL,
                description TEXT
            )
        ''')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_weapons_code ON weapons(code)')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_weapons_type ON weapons(type)')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_weapons_rarity ON weapons(rarity)')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_weapons_price ON weapons(price)')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS warrior_quests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                quest_id TEXT NOT NULL,
                quest_type TEXT NOT NULL,
                target INTEGER NOT NULL,
                progress INTEGER DEFAULT 0,
                completed INTEGER DEFAULT 0,
                reward_gold INTEGER NOT NULL,
                reward_xp INTEGER NOT NULL,
                assigned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES warriors(user_id)
            )
        ''')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_warrior_quests_user ON warrior_quests(user_id)')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_warrior_quests_completed ON warrior_quests(completed)')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_warrior_quests_quest_id ON warrior_quests(quest_id)')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS global_leaderboard (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                total_points INTEGER DEFAULT 0,
                total_wins INTEGER DEFAULT 0,
                total_games INTEGER DEFAULT 0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_leaderboard_points ON global_leaderboard(total_points DESC)')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_leaderboard_wins ON global_leaderboard(total_wins DESC)')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS leaderboard_resets (
                id INTEGER PRIMARY KEY,
                last_reset TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                next_reset TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS game_leaderboard (
                user_id INTEGER,
                game_type TEXT,
                points INTEGER DEFAULT 0,
                wins INTEGER DEFAULT 0,
                games_played INTEGER DEFAULT 0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (user_id, game_type)
            )
        ''')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_game_leaderboard_game ON game_leaderboard(game_type)')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_game_leaderboard_points ON game_leaderboard(points DESC)')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS group_settings (
                chat_id          INTEGER PRIMARY KEY,
                welcome_enabled  INTEGER DEFAULT 1,
                report_enabled   INTEGER DEFAULT 1,
                updated_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS message_activity (
                user_id    INTEGER NOT NULL,
                chat_id    INTEGER NOT NULL,
                date       TEXT    NOT NULL,
                count      INTEGER DEFAULT 0,
                first_name TEXT,
                username   TEXT,
                PRIMARY KEY (user_id, chat_id, date)
            )
        ''')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_msg_act_chat_date ON message_activity(chat_id, date)')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS confession_boxes (
                owner_user_id INTEGER PRIMARY KEY,
                public_code TEXT UNIQUE NOT NULL,
                owner_username TEXT,
                owner_first_name TEXT,
                is_enabled INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        try:
            await conn.execute('ALTER TABLE confession_boxes ADD COLUMN is_enabled INTEGER DEFAULT 1')
        except Exception as e:
            if "duplicate column" not in str(e).lower():
                raise
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_confession_boxes_code ON confession_boxes(public_code)')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS confession_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_user_id INTEGER NOT NULL,
                sender_user_id INTEGER NOT NULL,
                content_type TEXT NOT NULL,
                text TEXT,
                file_id TEXT,
                owner_message_id INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        try:
            await conn.execute('ALTER TABLE confession_messages ADD COLUMN owner_message_id INTEGER')
        except Exception as e:
            if "duplicate column" not in str(e).lower():
                raise
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_confession_messages_owner ON confession_messages(owner_user_id, created_at DESC)')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_confession_messages_sender ON confession_messages(sender_user_id)')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_confession_messages_owner_msg ON confession_messages(owner_user_id, owner_message_id)')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS confession_reply_links (
                user_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                confession_id INTEGER NOT NULL,
                target_user_id INTEGER NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (user_id, message_id)
            )
        ''')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_confession_reply_links_confession ON confession_reply_links(confession_id)')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS confession_blocks (
                owner_user_id INTEGER NOT NULL,
                blocked_user_id INTEGER NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (owner_user_id, blocked_user_id)
            )
        ''')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_confession_blocks_blocked ON confession_blocks(blocked_user_id)')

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

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS user_profiles (
                user_id         INTEGER PRIMARY KEY,
                xp              INTEGER DEFAULT 0,
                level           INTEGER DEFAULT 1,
                current_streak  INTEGER DEFAULT 0,
                best_streak     INTEGER DEFAULT 0,
                last_win_at     TIMESTAMP,
                updated_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_user_profiles_xp ON user_profiles(xp DESC)')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_user_profiles_level ON user_profiles(level DESC)')

        await conn.execute('''
            CREATE TABLE IF NOT EXISTS user_achievements (
                user_id      INTEGER NOT NULL,
                code         TEXT NOT NULL,
                unlocked_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (user_id, code)
            )
        ''')
        await conn.execute('CREATE INDEX IF NOT EXISTS idx_user_achievements_user ON user_achievements(user_id)')

        await conn.commit()
        logging.info("✅ تم تهيئة قاعدة البيانات بنجاح")
