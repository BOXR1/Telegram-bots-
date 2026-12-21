"""
قاعدة بيانات سؤال اليوم للقنوات
"""
import asyncio
import logging
from typing import Optional, List, Dict
from SCR.database import get_db_pool

logger = logging.getLogger(__name__)

_CHANNEL_QUIZ_TABLES_READY = False
_CHANNEL_QUIZ_TABLES_LOCK = asyncio.Lock()


async def init_channel_quiz_tables():
    """إنشاء جداول سؤال اليوم في قاعدة البيانات"""
    global _CHANNEL_QUIZ_TABLES_READY
    if _CHANNEL_QUIZ_TABLES_READY:
        return
    async with _CHANNEL_QUIZ_TABLES_LOCK:
        if _CHANNEL_QUIZ_TABLES_READY:
            return
        pool = await get_db_pool()
        try:
            async with pool.write_connection() as conn:
                await conn.execute('''
                    CREATE TABLE IF NOT EXISTS channel_quiz_scores (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL,
                        channel_id INTEGER NOT NULL,
                        first_name TEXT DEFAULT '',
                        username TEXT DEFAULT '',
                        total_correct INTEGER DEFAULT 0,
                        total_wrong INTEGER DEFAULT 0,
                        total_played INTEGER DEFAULT 0,
                        total_points INTEGER DEFAULT 0,
                        best_speed REAL DEFAULT 9999.0,
                        current_streak INTEGER DEFAULT 0,
                        best_streak INTEGER DEFAULT 0,
                        last_played TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE(user_id, channel_id)
                    )
                ''')
                await conn.execute('''
                    CREATE INDEX IF NOT EXISTS idx_cquiz_scores_channel
                    ON channel_quiz_scores(channel_id, total_points DESC)
                ''')
                await conn.execute('''
                    CREATE TABLE IF NOT EXISTS channel_quiz_history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        channel_id INTEGER NOT NULL,
                        round_num INTEGER NOT NULL,
                        question_id INTEGER NOT NULL,
                        question_text TEXT,
                        correct_answer TEXT,
                        total_participants INTEGER DEFAULT 0,
                        correct_count INTEGER DEFAULT 0,
                        wrong_count INTEGER DEFAULT 0,
                        fastest_user_id INTEGER,
                        fastest_time REAL,
                        played_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                ''')
                await conn.execute('''
                    CREATE INDEX IF NOT EXISTS idx_cquiz_history_channel_question
                    ON channel_quiz_history(channel_id, question_id, played_at DESC)
                ''')
                await conn.execute('''
                    CREATE TABLE IF NOT EXISTS channel_quiz_config (
                        channel_id INTEGER PRIMARY KEY,
                        round_num INTEGER DEFAULT 0,
                        total_questions_played INTEGER DEFAULT 0,
                        last_played TIMESTAMP
                    )
                ''')
                await conn.commit()
            logger.info("✅ تم تهيئة جداول channel_quiz بنجاح")
            _CHANNEL_QUIZ_TABLES_READY = True
        except Exception as e:
            logger.error(f"❌ خطأ في تهيئة جداول channel_quiz: {e}")


async def get_channel_question_history_ids(channel_id: int) -> List[int]:
    """إرجاع الأسئلة التي ظهرت سابقاً في القناة، من الأحدث إلى الأقدم"""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute('''
            SELECT question_id
            FROM channel_quiz_history
            WHERE channel_id = ?
            GROUP BY question_id
            ORDER BY MAX(played_at) DESC, MAX(round_num) DESC
        ''', (channel_id,)) as cursor:
            rows = await cursor.fetchall()
            return [r[0] for r in rows]


async def get_channel_round_num(channel_id: int) -> int:
    """الحصول على رقم الجولة الحالي للقناة"""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute(
            "SELECT round_num FROM channel_quiz_config WHERE channel_id = ?",
            (channel_id,)
        ) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else 0


async def increment_channel_round(channel_id: int) -> int:
    """زيادة رقم الجولة وإعادة الجديد"""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('''
            INSERT INTO channel_quiz_config (channel_id, round_num, last_played)
            VALUES (?, 1, CURRENT_TIMESTAMP)
            ON CONFLICT(channel_id) DO UPDATE SET
                round_num = round_num + 1,
                total_questions_played = total_questions_played + 1,
                last_played = CURRENT_TIMESTAMP
        ''', (channel_id,))
        await conn.commit()
        async with conn.execute(
            "SELECT round_num FROM channel_quiz_config WHERE channel_id = ?",
            (channel_id,)
        ) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else 1


async def update_player_score(
    user_id: int,
    channel_id: int,
    first_name: str,
    username: str,
    correct: bool,
    speed: float,
    points: int
):
    """تحديث نقاط اللاعب"""
    pool = await get_db_pool()
    try:
        async with pool.write_connection() as conn:
            if correct:
                await conn.execute('''
                    INSERT INTO channel_quiz_scores
                        (user_id, channel_id, first_name, username, total_correct, total_played,
                         total_points, best_speed, current_streak, best_streak, last_played)
                    VALUES (?, ?, ?, ?, 1, 1, ?, ?, 1, 1, CURRENT_TIMESTAMP)
                    ON CONFLICT(user_id, channel_id) DO UPDATE SET
                        first_name = excluded.first_name,
                        username = excluded.username,
                        total_correct = total_correct + 1,
                        total_played = total_played + 1,
                        total_points = total_points + excluded.total_points,
                        best_speed = MIN(best_speed, excluded.best_speed),
                        current_streak = current_streak + 1,
                        best_streak = MAX(best_streak, current_streak + 1),
                        last_played = CURRENT_TIMESTAMP
                ''', (user_id, channel_id, first_name, username, points, speed))
            else:
                await conn.execute('''
                    INSERT INTO channel_quiz_scores
                        (user_id, channel_id, first_name, username, total_wrong, total_played,
                         current_streak, last_played)
                    VALUES (?, ?, ?, ?, 1, 1, 0, CURRENT_TIMESTAMP)
                    ON CONFLICT(user_id, channel_id) DO UPDATE SET
                        first_name = excluded.first_name,
                        username = excluded.username,
                        total_wrong = total_wrong + 1,
                        total_played = total_played + 1,
                        current_streak = 0,
                        last_played = CURRENT_TIMESTAMP
                ''', (user_id, channel_id, first_name, username))
            await conn.commit()
    except Exception as e:
        logger.error(f"خطأ في تحديث نقاط اللاعب: {e}")


async def save_round_history(
    channel_id: int,
    round_num: int,
    question_id: int,
    question_text: str,
    correct_answer: str,
    participants: int,
    correct_count: int,
    wrong_count: int,
    fastest_user_id: Optional[int],
    fastest_time: Optional[float]
):
    """حفظ سجل الجولة"""
    pool = await get_db_pool()
    try:
        async with pool.write_connection() as conn:
            await conn.execute('''
                INSERT INTO channel_quiz_history
                    (channel_id, round_num, question_id, question_text, correct_answer,
                     total_participants, correct_count, wrong_count, fastest_user_id, fastest_time)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (channel_id, round_num, question_id, question_text, correct_answer,
                  participants, correct_count, wrong_count, fastest_user_id, fastest_time))
            await conn.commit()
    except Exception as e:
        logger.error(f"خطأ في حفظ سجل الجولة: {e}")


async def get_channel_leaderboard(channel_id: int, limit: int = 10) -> List[Dict]:
    """الحصول على قائمة المتصدرين للقناة"""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute('''
            SELECT user_id, first_name, username, total_points, total_correct,
                   total_played, best_speed, best_streak
            FROM channel_quiz_scores
            WHERE channel_id = ? AND total_played > 0
            ORDER BY total_points DESC
            LIMIT ?
        ''', (channel_id, limit)) as cursor:
            rows = await cursor.fetchall()
            return [
                {
                    "user_id": r[0],
                    "first_name": r[1] or "مجهول",
                    "username": r[2],
                    "total_points": r[3],
                    "total_correct": r[4],
                    "total_played": r[5],
                    "best_speed": r[6],
                    "best_streak": r[7],
                }
                for r in rows
            ]


async def get_player_rank(user_id: int, channel_id: int) -> Optional[int]:
    """الحصول على مرتبة اللاعب"""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute('''
            SELECT COUNT(*) + 1 FROM channel_quiz_scores
            WHERE channel_id = ? AND total_points > (
                SELECT COALESCE(total_points, 0) FROM channel_quiz_scores
                WHERE user_id = ? AND channel_id = ?
            )
        ''', (channel_id, user_id, channel_id)) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else None
