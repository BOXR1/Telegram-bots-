"""
عمليات الاقتراحات في قاعدة البيانات
"""

from typing import Optional

from SCR.database.pool import get_db_pool


async def save_suggestion(user_id: int, username: str, first_name: str,
                          owner_message_id: int, suggestion_text: Optional[str] = None,
                          media_type: Optional[str] = None, media_file_id: Optional[str] = None,
                          caption: Optional[str] = None):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('''
            INSERT INTO suggestions (user_id, username, first_name, owner_message_id,
                                   suggestion_text, media_type, media_file_id, caption)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (user_id, username, first_name, owner_message_id,
              suggestion_text, media_type, media_file_id, caption))
        await conn.commit()


async def get_suggestion_by_owner_message(owner_message_id: int):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        cursor = await conn.execute('''
            SELECT user_id, username, first_name, suggestion_text, media_type,
                   media_file_id, caption, replied
            FROM suggestions
            WHERE owner_message_id = ?
        ''', (owner_message_id,))
        row = await cursor.fetchone()
        if row:
            return {
                'user_id': row[0],
                'username': row[1],
                'first_name': row[2],
                'suggestion_text': row[3],
                'media_type': row[4],
                'media_file_id': row[5],
                'caption': row[6],
                'replied': row[7]
            }
        return None


async def mark_suggestion_replied(owner_message_id: int):
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('''
            UPDATE suggestions SET replied = 1
            WHERE owner_message_id = ?
        ''', (owner_message_id,))
        await conn.commit()
