"""
إحصائيات الألعاب ولوحات الترتيب
"""

import logging
from datetime import datetime
from typing import Dict, List, Optional

from SCR.database.pool import db_retry, get_db_pool, get_from_cache, set_cache, clear_cache
from SCR.core import metrics as _metrics
from SCR.database.users import get_user_info


@db_retry(max_retries=3, base_delay=0.3)
async def update_game_stats(user_id: int, chat_id: int, game_type: str, won: bool = False):
    from SCR.config import GAME_POINTS

    if not isinstance(user_id, int) or not isinstance(chat_id, int):
        logging.error(f"Invalid user_id or chat_id in update_game_stats: {user_id}, {chat_id}")
        return

    points = GAME_POINTS.get(game_type, 10) if won else 0

    _metrics.incr("games_played_total")
    _metrics.incr(f"game_played:{game_type}")
    if won:
        _metrics.incr("games_won_total")
        _metrics.incr(f"game_won:{game_type}")

    user_info = await get_user_info(user_id)
    username = user_info['username'] if user_info else None
    raw_name = user_info['first_name'] if user_info else None
    first_name = raw_name if raw_name and raw_name != 'مستخدم' else None

    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('''
            INSERT INTO game_stats (user_id, chat_id, game_type, played, won)
            VALUES (?, ?, ?, 1, ?)
            ON CONFLICT(user_id, chat_id, game_type) DO UPDATE SET
                played = played + 1,
                won = won + ?
        ''', (user_id, chat_id, game_type, 1 if won else 0, 1 if won else 0))

        await conn.execute('''
            INSERT INTO global_leaderboard (user_id, username, first_name, total_points, total_wins, total_games, updated_at)
            VALUES (?, ?, ?, ?, ?, 1, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id) DO UPDATE SET
                username = excluded.username,
                first_name = COALESCE(excluded.first_name, first_name),
                total_points = total_points + ?,
                total_wins = total_wins + ?,
                total_games = total_games + 1,
                updated_at = CURRENT_TIMESTAMP
        ''', (user_id, username, first_name, points, 1 if won else 0, points, 1 if won else 0))

        await conn.execute('''
            INSERT INTO game_leaderboard (user_id, game_type, points, wins, games_played, updated_at)
            VALUES (?, ?, ?, ?, 1, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id, game_type) DO UPDATE SET
                points = points + ?,
                wins = wins + ?,
                games_played = games_played + 1,
                updated_at = CURRENT_TIMESTAMP
        ''', (user_id, game_type, points, 1 if won else 0, points, 1 if won else 0))

        await conn.commit()
        clear_cache(f"stats_{user_id}_{chat_id}")
        clear_cache("leaderboard_")

    # ─── دمج نظام XP/الإنجازات/الجلسات الأخيرة (يتم بعد commit الإحصائيات) ───
    try:
        from SCR.core import xp as _xp, achievements as _ach, recent_sessions as _rs, metrics as _m
        _m.incr("games_played")
        if won:
            _m.incr("games_won")
        await _rs.record_session(user_id, game_type, chat_id, won)

        if won:
            res = await _xp.award_xp(user_id, game_type, won)
            if res:
                new_xp, new_level, cur_streak, leveled_up = res
                pool2 = await get_db_pool()
                async with pool2.write_connection() as conn2:
                    async with conn2.execute(
                        "SELECT total_wins FROM global_leaderboard WHERE user_id = ?",
                        (user_id,),
                    ) as cur2:
                        row = await cur2.fetchone()
                    total_wins = int(row[0]) if row else 1
                distinct   = await _rs.get_distinct_games_won(user_id)
                game_wins  = await _ach.get_game_wins_by_type(user_id)
                await _ach.check_and_grant(
                    user_id, total_wins, cur_streak, new_level,
                    distinct, xp=new_xp, game_wins=game_wins,
                )
                # ── إشعار ترقية المستوى في المجموعة ──────────────────────
                if leveled_up and chat_id < 0:
                    try:
                        from SCR.bot import bot as _bot
                        rank_emoji, rank_title = _xp.get_rank_title(new_level)
                        display = first_name or (f"@{username}" if username else "لاعب")
                        mention = f'<a href="tg://user?id={user_id}">{display}</a>'
                        await _bot.send_message(
                            chat_id,
                            f"🎉 {mention} وصل للمستوى <b>{new_level}</b>"
                            f" — {rank_emoji} <b>{rank_title}</b>!",
                            parse_mode="HTML",
                        )
                    except Exception as _e:
                        logging.debug(f"level-up notify failed: {_e}")
        else:
            await _xp.reset_streak(user_id)
    except Exception as e:
        logging.debug(f"XP/achievements hook failed: {e}")


async def get_user_stats(user_id, chat_id):
    cache_key = f"stats_{user_id}_{chat_id}"
    cached = get_from_cache(cache_key)
    if cached is not None:
        return cached
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cursor = await conn.execute('''
            SELECT SUM(played), SUM(won) FROM game_stats
            WHERE user_id = ? AND chat_id = ?
        ''', (user_id, chat_id))
        row = await cursor.fetchone()
        result = {
            'played': row[0] if row and row[0] else 0,
            'won': row[1] if row and row[1] else 0
        }
        set_cache(cache_key, result)
        return result


@db_retry(max_retries=3, base_delay=0.3)
async def award_points(user_id: int, game_type: str, points: int, won: bool = False):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        user_info = await get_user_info(user_id)
        username = user_info['username'] if user_info else None
        first_name = user_info['first_name'] if user_info else 'مستخدم'

        await conn.execute('''
            INSERT INTO global_leaderboard (user_id, username, first_name, total_points, total_wins, total_games, updated_at)
            VALUES (?, ?, ?, ?, ?, 1, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id) DO UPDATE SET
                username = excluded.username,
                first_name = COALESCE(excluded.first_name, first_name),
                total_points = total_points + ?,
                total_wins = total_wins + ?,
                total_games = total_games + 1,
                updated_at = CURRENT_TIMESTAMP
        ''', (user_id, username, first_name, points, 1 if won else 0, points, 1 if won else 0))

        await conn.execute('''
            INSERT INTO game_leaderboard (user_id, game_type, points, wins, games_played, updated_at)
            VALUES (?, ?, ?, ?, 1, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id, game_type) DO UPDATE SET
                points = points + ?,
                wins = wins + ?,
                games_played = games_played + 1,
                updated_at = CURRENT_TIMESTAMP
        ''', (user_id, game_type, points, 1 if won else 0, points, 1 if won else 0))

        await conn.commit()
        clear_cache("leaderboard_")


async def get_global_leaderboard(limit: int = 10) -> List[Dict]:
    cache_key = f"leaderboard_global_{limit}"
    cached = get_from_cache(cache_key)
    if cached is not None:
        return cached
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cursor = await conn.execute('''
            SELECT user_id, first_name, username, total_points, total_wins, total_games
            FROM global_leaderboard
            ORDER BY total_points DESC
            LIMIT ?
        ''', (limit,))
        rows = await cursor.fetchall()
        result = []
        for idx, row in enumerate(rows, 1):
            first_name = row[1] if row[1] and row[1] != 'مستخدم' else None
            username = row[2]
            name = first_name or (f"@{username}" if username else 'مستخدم')
            result.append({
                'rank': idx,
                'user_id': row[0],
                'name': name,
                'points': row[3],
                'wins': row[4],
                'games': row[5]
            })
        set_cache(cache_key, result)
        return result


async def get_game_leaderboard(game_type: str, limit: int = 10) -> List[Dict]:
    cache_key = f"leaderboard_game_{game_type}_{limit}"
    cached = get_from_cache(cache_key)
    if cached is not None:
        return cached
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cursor = await conn.execute('''
            SELECT gl.user_id, u.first_name, gl.points, gl.wins, gl.games_played
            FROM game_leaderboard gl
            JOIN users u ON gl.user_id = u.user_id
            WHERE gl.game_type = ?
            ORDER BY gl.points DESC
            LIMIT ?
        ''', (game_type, limit))
        rows = await cursor.fetchall()
        result = []
        for idx, row in enumerate(rows, 1):
            result.append({
                'rank': idx,
                'user_id': row[0],
                'name': row[1],
                'points': row[2],
                'wins': row[3],
                'games': row[4]
            })
        set_cache(cache_key, result)
        return result


async def get_user_rank(user_id: int) -> Optional[Dict]:
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cursor = await conn.execute('''
            SELECT (SELECT COUNT(*) FROM global_leaderboard WHERE total_points > (
                SELECT total_points FROM global_leaderboard WHERE user_id = ?
            )) + 1 as rank, total_points, total_wins, total_games
            FROM global_leaderboard WHERE user_id = ?
        ''', (user_id, user_id))
        row = await cursor.fetchone()
        if row:
            return {
                'rank': row[0],
                'points': row[1],
                'wins': row[2],
                'games': row[3]
            }
        return None


async def reset_monthly_leaderboard():
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        try:
            # ── 1. احسب رقم الموسم الجديد ─────────────────────────────────
            cur = await conn.execute("SELECT COALESCE(MAX(number), 0) FROM seasons")
            row = await cur.fetchone()
            new_season_number = (row[0] if row else 0) + 1

            # ── 2. أنشئ سجل الموسم المنتهي ───────────────────────────────
            await conn.execute(
                "INSERT INTO seasons (number, ended_at) VALUES (?, CURRENT_TIMESTAMP)",
                (new_season_number,)
            )
            cur = await conn.execute("SELECT last_insert_rowid()")
            season_id = (await cur.fetchone())[0]

            # ── 3. احفظ ترتيب اللاعبين في هذا الموسم ────────────────────
            cur = await conn.execute("""
                SELECT user_id, total_wins, total_points,
                       ROW_NUMBER() OVER (ORDER BY total_points DESC) as rank
                FROM global_leaderboard
                WHERE total_games > 0
            """)
            participants = await cur.fetchall()
            for user_id, wins, points, rank in participants:
                await conn.execute("""
                    INSERT OR IGNORE INTO user_seasons (user_id, season_id, wins, points, rank)
                    VALUES (?, ?, ?, ?, ?)
                """, (user_id, season_id, wins, points, rank))

            # ── 4. صفّر لوحة الترتيب (بدون مساس بـ user_profiles) ───────
            await conn.execute('DELETE FROM global_leaderboard')
            await conn.execute('DELETE FROM game_leaderboard')
            await conn.execute('DELETE FROM leaderboard_resets')
            await conn.execute('''
                INSERT INTO leaderboard_resets (last_reset, next_reset)
                VALUES (CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            ''')
            await conn.commit()
            clear_cache("leaderboard_")
            logging.info(
                f"✅ الموسم {new_season_number} انتهى — "
                f"حُفظ {len(participants)} لاعب — لوحة الترتيب صُفِّرت"
            )
            return True
        except Exception as e:
            logging.error(f"❌ خطأ في تصفير لوحة الترتيب: {e}")
            return False


async def get_user_seasons_count(user_id: int) -> int:
    """يُعيد عدد المواسم التي شارك فيها اللاعب."""
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute(
            "SELECT COUNT(*) FROM user_seasons WHERE user_id = ?", (user_id,)
        )
        row = await cur.fetchone()
        return int(row[0]) if row else 0


async def get_user_season_history(user_id: int) -> list[dict]:
    """
    يُعيد قائمة بجميع المواسم التي شارك فيها اللاعب مرتبة من الأقدم للأحدث.
    كل عنصر: {number, ended_at, wins, points, rank}
    """
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute("""
            SELECT s.number, s.ended_at,
                   us.wins, us.points, us.rank
            FROM user_seasons us
            JOIN seasons s ON s.id = us.season_id
            WHERE us.user_id = ?
            ORDER BY s.number ASC
        """, (user_id,))
        rows = await cur.fetchall()
        return [
            {"number": r[0], "ended_at": r[1], "wins": r[2],
             "points": r[3], "rank": r[4]}
            for r in rows
        ]


async def get_all_seasons_with_champions() -> list[dict]:
    """
    يُعيد كل المواسم مع بطل كل موسم (الأول ترتيباً).
    كل عنصر: {number, ended_at, champion_name, champion_wins, champion_points, total_players}
    """
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cur = await conn.execute("""
            SELECT
                s.number, s.ended_at,
                g.first_name, g.username,
                us.wins, us.points,
                (SELECT COUNT(*) FROM user_seasons WHERE season_id = s.id) AS total_players
            FROM seasons s
            LEFT JOIN user_seasons us ON us.season_id = s.id AND us.rank = 1
            LEFT JOIN global_leaderboard g ON g.user_id = us.user_id
            ORDER BY s.number ASC
        """)
        rows = await cur.fetchall()
        result = []
        for r in rows:
            name = r[2] or (f"@{r[3]}" if r[3] else "مستخدم")
            result.append({
                "number": r[0], "ended_at": r[1],
                "champion_name": name,
                "champion_wins": r[4] or 0,
                "champion_points": r[5] or 0,
                "total_players": r[6] or 0,
            })
        return result


async def get_leaderboard_with_user_rank(user_id: int, limit: int = 15):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cursor = await conn.execute('''
            SELECT user_id, first_name, username, total_points, total_wins, total_games
            FROM global_leaderboard
            ORDER BY total_points DESC
            LIMIT ?
        ''', (limit,))
        rows = await cursor.fetchall()
        top_leaderboard = []
        for idx, row in enumerate(rows, 1):
            first_name = row[1] if row[1] and row[1] != 'مستخدم' else None
            username = row[2]
            name = first_name or (f"@{username}" if username else 'مستخدم')
            top_leaderboard.append({
                'rank': idx,
                'user_id': row[0],
                'name': name,
                'points': row[3],
                'wins': row[4],
                'games': row[5]
            })

        cursor = await conn.execute('''
            SELECT user_id, total_points, total_wins, total_games
            FROM global_leaderboard WHERE user_id = ?
        ''', (user_id,))
        user_rank = await cursor.fetchone()

        user_rank_data = None
        if user_rank and user_rank[1] is not None:
            cursor_rank = await conn.execute('''
                SELECT COUNT(*) + 1
                FROM global_leaderboard WHERE total_points > ?
            ''', (user_rank[1],))
            rank_result = await cursor_rank.fetchone()
            rank = rank_result[0] if rank_result else 1
            user_rank_data = {
                'rank': rank,
                'points': user_rank[1],
                'wins': user_rank[2],
                'games': user_rank[3]
            }

    now = datetime.now()
    if now.month == 12:
        next_month = now.replace(year=now.year + 1, month=1, day=1,
                                 hour=0, minute=0, second=0, microsecond=0)
    else:
        next_month = now.replace(month=now.month + 1, day=1,
                                 hour=0, minute=0, second=0, microsecond=0)
    time_remaining = next_month - now
    days = time_remaining.days
    hours = time_remaining.seconds // 3600
    minutes = (time_remaining.seconds % 3600) // 60
    reset_text = f"⏰ الوقت المتبقي للتصفير: {days} يوم و {hours} ساعة و {minutes} دقيقة"

    return top_leaderboard, user_rank_data, reset_text


@db_retry(max_retries=3, base_delay=0.3)
async def get_global_game_stats(limit: int = 100) -> List[Dict]:
    """
    إحصائية عامة لكل الألعاب عبر جميع المجموعات — للمالك فقط.
    تُرجع: game_type, total_plays, total_wins, unique_players, unique_chats
    مرتّبة من الأكثر لعباً للأقل.
    """
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute(
            'SELECT game_type, '
            '       COALESCE(SUM(played), 0) AS total_plays, '
            '       COALESCE(SUM(won), 0) AS total_wins, '
            '       COUNT(DISTINCT user_id) AS unique_players, '
            '       COUNT(DISTINCT chat_id) AS unique_chats '
            'FROM game_stats '
            'GROUP BY game_type '
            'ORDER BY total_plays DESC '
            'LIMIT ?',
            (limit,),
        ) as cur:
            rows = await cur.fetchall()
        return [
            {
                "game_type": r[0],
                "total_plays": r[1] or 0,
                "total_wins": r[2] or 0,
                "unique_players": r[3] or 0,
                "unique_chats": r[4] or 0,
            }
            for r in rows
        ]
