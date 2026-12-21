"""Track chats where the bot is added, including the user who added it."""

from SCR.database.pool import get_db_pool


async def sync_bot_membership(
    chat_id: int,
    chat_type: str,
    title: str | None,
    username: str | None,
    status: str,
    is_active: bool,
    is_new_installation: bool = False,
    added_by_user_id: int | None = None,
    added_by_username: str | None = None,
) -> None:
    """Update current membership state and retain each observed add event.

    Telegram only sends these updates from the point this feature is deployed;
    older installations are deliberately left unattributed rather than guessed.
    """
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute(
            "SELECT 1 FROM bot_installations WHERE chat_id = ?", (chat_id,)
        ) as cur:
            exists = await cur.fetchone()

        if exists and is_new_installation:
            await conn.execute(
                """
                UPDATE bot_installations
                SET chat_type = ?, title = ?, username = ?,
                    added_by_user_id = ?, added_by_username = ?,
                    added_at = CURRENT_TIMESTAMP, is_active = 1, status = ?,
                    removed_at = NULL, updated_at = CURRENT_TIMESTAMP
                WHERE chat_id = ?
                """,
                (
                    chat_type, title, username, added_by_user_id,
                    added_by_username, status, chat_id,
                ),
            )
        elif exists:
            await conn.execute(
                """
                UPDATE bot_installations
                SET chat_type = ?, title = ?, username = ?, is_active = ?,
                    status = ?,
                    removed_at = CASE
                        WHEN ? = 1 THEN NULL
                        ELSE COALESCE(removed_at, CURRENT_TIMESTAMP)
                    END,
                    updated_at = CURRENT_TIMESTAMP
                WHERE chat_id = ?
                """,
                (
                    chat_type, title, username, int(is_active), status,
                    int(is_active), chat_id,
                ),
            )
        else:
            await conn.execute(
                """
                INSERT INTO bot_installations (
                    chat_id, chat_type, title, username,
                    added_by_user_id, added_by_username, added_at,
                    is_active, status, removed_at
                )
                VALUES (
                    ?, ?, ?, ?, ?, ?,
                    CASE WHEN ? = 1 THEN CURRENT_TIMESTAMP ELSE NULL END,
                    ?, ?,
                    CASE WHEN ? = 1 THEN NULL ELSE CURRENT_TIMESTAMP END
                )
                """,
                (
                    chat_id, chat_type, title, username,
                    added_by_user_id if is_new_installation else None,
                    added_by_username if is_new_installation else None,
                    int(is_new_installation), int(is_active), status,
                    int(is_active),
                ),
            )

        if is_new_installation:
            await conn.execute(
                """
                INSERT INTO bot_installation_history (
                    chat_id, chat_type, title, username,
                    added_by_user_id, added_by_username, added_at, added_status
                )
                VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, ?)
                """,
                (
                    chat_id, chat_type, title, username,
                    added_by_user_id, added_by_username, status,
                ),
            )
        elif not is_active:
            await conn.execute(
                """
                UPDATE bot_installation_history
                SET removed_at = CURRENT_TIMESTAMP
                WHERE id = (
                    SELECT id FROM bot_installation_history
                    WHERE chat_id = ? AND removed_at IS NULL
                    ORDER BY added_at DESC, id DESC
                    LIMIT 1
                )
                """,
                (chat_id,),
            )
        await conn.commit()