"""تتبّع آخر الألعاب التي لعبها المستخدم."""
import logging
from typing import List

from SCR.database.pool import get_db_pool

logger = logging.getLogger(__name__)


async def record_session(user_id: int, game_type: str, chat_id: int = 0, won: bool = False):
    try:
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            await conn.execute(
                "INSERT INTO recent_sessions (user_id, game_type, chat_id, won) VALUES (?, ?, ?, ?)",
                (user_id, game_type, chat_id, 1 if won else 0),
            )
            await conn.execute(
                """DELETE FROM recent_sessions
                   WHERE user_id = ?
                     AND rowid NOT IN (
                       SELECT rowid FROM recent_sessions
                       WHERE user_id = ?
                       ORDER BY played_at DESC LIMIT 50
                     )""",
                (user_id, user_id),
            )
            await conn.commit()
    except Exception as e:
        logger.debug(f"record_session failed: {e}")


async def get_recent(user_id: int, limit: int = 10) -> List[dict]:
    try:
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            async with conn.execute(
                """SELECT game_type, chat_id, won, played_at
                   FROM recent_sessions WHERE user_id = ?
                   ORDER BY played_at DESC LIMIT ?""",
                (user_id, limit),
            ) as cur:
                rows = await cur.fetchall()
            return [
                {"game_type": r[0], "chat_id": r[1], "won": bool(r[2]), "played_at": r[3]}
                for r in rows
            ]
    except Exception:
        return []


async def get_distinct_games_won(user_id: int) -> int:
    try:
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            async with conn.execute(
                "SELECT COUNT(DISTINCT game_type) FROM game_stats WHERE user_id = ? AND won > 0",
                (user_id,),
            ) as cur:
                row = await cur.fetchone()
            return int(row[0]) if row else 0
    except Exception:
        return 0
