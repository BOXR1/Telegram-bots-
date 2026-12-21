"""
قاعدة بيانات تاريخ وترتيب كويز الـ Inline
"""

import asyncio
import hashlib
import html

from SCR.database import get_db_pool
from SCR.handlers.inline_games._state import (
    _secure_random,
    _INLINE_QUIZ_COOLDOWN_DAYS,
)

_inline_quiz_history_ready = False
_inline_quiz_history_lock = asyncio.Lock()
_inline_quiz_scores_ready = False
_inline_quiz_scores_lock = asyncio.Lock()


async def _ensure_inline_quiz_history_table():
    global _inline_quiz_history_ready
    if _inline_quiz_history_ready:
        return
    async with _inline_quiz_history_lock:
        if _inline_quiz_history_ready:
            return
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS inline_quiz_global_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    question_id INTEGER NOT NULL,
                    question_hash TEXT NOT NULL,
                    played_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            await conn.execute('''
                CREATE INDEX IF NOT EXISTS idx_inline_quiz_global_history_question
                ON inline_quiz_global_history(question_id, played_at DESC)
            ''')
            await conn.execute('''
                CREATE INDEX IF NOT EXISTS idx_inline_quiz_global_history_hash
                ON inline_quiz_global_history(question_hash, played_at DESC)
            ''')
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS inline_quiz_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    host_user_id INTEGER NOT NULL,
                    question_id INTEGER NOT NULL,
                    played_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            await conn.execute('''
                CREATE INDEX IF NOT EXISTS idx_inline_quiz_history_user_question
                ON inline_quiz_history(host_user_id, question_id, played_at DESC)
            ''')
            await conn.commit()
        _inline_quiz_history_ready = True


def _hash_question(question_text: str) -> str:
    return hashlib.sha256(question_text.strip().encode("utf-8")).hexdigest()[:16]


async def _get_global_inline_history_ids(id_to_question: dict) -> list:
    await _ensure_inline_quiz_history_table()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute('''
            SELECT question_id FROM inline_quiz_global_history
            WHERE played_at >= datetime('now', ? || ' days')
            GROUP BY question_id ORDER BY MAX(played_at) DESC
        ''', (f'-{_INLINE_QUIZ_COOLDOWN_DAYS}',)) as cursor:
            rows = await cursor.fetchall()
            by_id = [r[0] for r in rows if r[0] in id_to_question]

        async with conn.execute('''
            SELECT question_hash FROM inline_quiz_global_history
            WHERE played_at >= datetime('now', ? || ' days')
            GROUP BY question_hash
        ''', (f'-{_INLINE_QUIZ_COOLDOWN_DAYS}',)) as cursor:
            hash_rows = await cursor.fetchall()
            used_hashes = {r[0] for r in hash_rows}

    hash_to_ids = {}
    for q_id, q in id_to_question.items():
        h = _hash_question(q["question"])
        hash_to_ids.setdefault(h, []).append(q_id)

    by_hash_ids = []
    for h in used_hashes:
        by_hash_ids.extend(hash_to_ids.get(h, []))

    return list(dict.fromkeys(by_id + by_hash_ids))


async def _save_global_inline_history(question_ids: list, id_to_question: dict):
    if not question_ids:
        return
    await _ensure_inline_quiz_history_table()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        rows = [
            (q_id, _hash_question(id_to_question[q_id]["question"]))
            for q_id in question_ids if q_id in id_to_question
        ]
        await conn.executemany(
            "INSERT INTO inline_quiz_global_history (question_id, question_hash) VALUES (?, ?)",
            rows,
        )
        await conn.commit()


async def _get_inline_quiz_history_ids(host_user_id: int) -> list:
    await _ensure_inline_quiz_history_table()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute('''
            SELECT question_id FROM inline_quiz_history
            WHERE host_user_id = ?
            GROUP BY question_id ORDER BY MAX(played_at) DESC, MAX(id) DESC
        ''', (host_user_id,)) as cursor:
            rows = await cursor.fetchall()
            return [r[0] for r in rows]


async def _save_inline_quiz_history(host_user_id: int, question_ids: list):
    if not question_ids:
        return
    await _ensure_inline_quiz_history_table()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.executemany(
            "INSERT INTO inline_quiz_history (host_user_id, question_id) VALUES (?, ?)",
            [(host_user_id, q_id) for q_id in question_ids],
        )
        await conn.commit()


async def _pick_inline_quiz_questions(host_user_id: int, count: int) -> list:
    from SCR.games.channel_quiz.data import CHANNEL_QUIZ_QUESTIONS
    if count <= 0:
        return []

    id_to_question = {q["id"]: q for q in CHANNEL_QUIZ_QUESTIONS}
    all_ids = list(id_to_question.keys())

    global_used_ids = await _get_global_inline_history_ids(id_to_question)
    global_used_set = set(global_used_ids)
    fresh_pool = [q_id for q_id in all_ids if q_id not in global_used_set]

    picked = []
    if fresh_pool:
        picked.extend(_secure_random.sample(fresh_pool, min(count, len(fresh_pool))))

    if len(picked) < count:
        picked_set = set(picked)
        fallback_pool = [q_id for q_id in reversed(global_used_ids) if q_id not in picked_set]
        if fallback_pool:
            picked.extend(_secure_random.sample(
                fallback_pool[:max(len(fallback_pool) // 2, count)],
                min(count - len(picked), len(fallback_pool))
            ))

    await _save_global_inline_history(picked, id_to_question)
    await _save_inline_quiz_history(host_user_id, picked)
    return [id_to_question[q_id] for q_id in picked]



# ── تتبّع تاريخ المليون (لمنع تكرار الأسئلة per-user) ──

_mill_history_ready = False
_mill_history_lock  = asyncio.Lock()


async def _ensure_millionaire_history_table():
    global _mill_history_ready
    if _mill_history_ready:
        return
    async with _mill_history_lock:
        if _mill_history_ready:
            return
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS millionaire_history (
                    id            INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id       INTEGER NOT NULL,
                    level         INTEGER NOT NULL,
                    question_hash TEXT    NOT NULL,
                    played_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            await conn.execute('''
                CREATE INDEX IF NOT EXISTS idx_mill_history_user_level
                ON millionaire_history(user_id, level, played_at DESC)
            ''')
            await conn.commit()
        _mill_history_ready = True


async def _save_millionaire_history(user_id: int, questions: list):
    if not questions:
        return
    await _ensure_millionaire_history_table()
    pool = await get_db_pool()
    rows = [
        (user_id, q["level"], _hash_question(q["question"]))
        for q in questions
    ]
    async with pool.write_connection() as conn:
        await conn.executemany(
            'INSERT INTO millionaire_history (user_id, level, question_hash) VALUES (?, ?, ?)',
            rows,
        )
        await conn.commit()


async def _pick_millionaire_questions_for_user(user_id: int) -> list:
    """
    يختار 15 سؤالاً (واحد لكل مستوى) مع تجنّب ما شاهده المستخدم سابقاً.
    إذا استُنفِدت أسئلة مستوى معيّن يُعاد التدوير من البداية لذلك المستوى فقط.
    """
    from SCR.games.millionaire.data import (
        ALL_MILLIONAIRE_QUESTIONS, PRIZE_LADDER,
        _secure_random as _mill_rng,
    )
    await _ensure_millionaire_history_table()
    pool = await get_db_pool()

    async with pool.write_connection() as conn:
        async with conn.execute(
            'SELECT level, question_hash FROM millionaire_history WHERE user_id = ?',
            (user_id,)
        ) as cursor:
            rows = await cursor.fetchall()

    used_per_level: dict = {}
    for r in rows:
        used_per_level.setdefault(r[0], set()).add(r[1])

    questions = []
    for level in range(1, 16):
        level_qs = [q for q in ALL_MILLIONAIRE_QUESTIONS if q["level"] == level]
        if not level_qs:
            continue

        used_hashes = used_per_level.get(level, set())
        fresh = [q for q in level_qs if _hash_question(q["question"]) not in used_hashes]
        if not fresh:
            fresh = level_qs

        chosen = _mill_rng.choice(fresh).copy()
        correct_text = chosen["options"][chosen["answer"]]
        shuffled = chosen["options"].copy()
        _mill_rng.shuffle(shuffled)
        chosen["options"]       = shuffled
        chosen["answer"]        = shuffled.index(correct_text)
        chosen["prize"]         = PRIZE_LADDER[level - 1]["prize"]
        chosen["is_safe_haven"] = PRIZE_LADDER[level - 1]["is_safe_haven"]
        questions.append(chosen)

    await _save_millionaire_history(user_id, questions)
    return questions


async def _ensure_inline_quiz_scores_table():
    global _inline_quiz_scores_ready
    if _inline_quiz_scores_ready:
        return
    async with _inline_quiz_scores_lock:
        if _inline_quiz_scores_ready:
            return
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS inline_quiz_scores (
                    user_id INTEGER PRIMARY KEY,
                    first_name TEXT DEFAULT '',
                    username TEXT DEFAULT '',
                    total_points INTEGER DEFAULT 0,
                    total_correct INTEGER DEFAULT 0,
                    total_wrong INTEGER DEFAULT 0,
                    total_played INTEGER DEFAULT 0,
                    best_speed REAL DEFAULT 9999.0,
                    last_played TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            await conn.execute('''
                CREATE INDEX IF NOT EXISTS idx_inline_quiz_scores_top
                ON inline_quiz_scores(total_points DESC, total_correct DESC, best_speed ASC)
            ''')
            await conn.commit()
        _inline_quiz_scores_ready = True


async def _update_inline_quiz_score(
    user_id: int, first_name: str, username: str,
    correct: bool, points: int, speed: float,
):
    await _ensure_inline_quiz_scores_table()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        if correct:
            await conn.execute('''
                INSERT INTO inline_quiz_scores
                    (user_id, first_name, username, total_points, total_correct, total_played, best_speed, last_played)
                VALUES (?, ?, ?, ?, 1, 1, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(user_id) DO UPDATE SET
                    first_name = excluded.first_name, username = excluded.username,
                    total_points = total_points + excluded.total_points,
                    total_correct = total_correct + 1, total_played = total_played + 1,
                    best_speed = MIN(best_speed, excluded.best_speed),
                    last_played = CURRENT_TIMESTAMP
            ''', (user_id, first_name, username, points, speed))
        else:
            await conn.execute('''
                INSERT INTO inline_quiz_scores
                    (user_id, first_name, username, total_wrong, total_played, last_played)
                VALUES (?, ?, ?, 1, 1, CURRENT_TIMESTAMP)
                ON CONFLICT(user_id) DO UPDATE SET
                    first_name = excluded.first_name, username = excluded.username,
                    total_wrong = total_wrong + 1, total_played = total_played + 1,
                    last_played = CURRENT_TIMESTAMP
            ''', (user_id, first_name, username))
        await conn.commit()


def _inline_quiz_rank_name(player: dict) -> str:
    import re
    name = (player.get("first_name") or "مجهول").strip()
    name = re.sub(r"\s+", " ", name.replace("\n", " "))
    if len(name) > 22:
        name = name[:21].rstrip() + "…"
    return f'<a href="tg://user?id={player["user_id"]}">{html.escape(name)}</a>'


async def _build_inline_quiz_global_top_text() -> str:
    from SCR.utils.emojis import E
    board = await _get_inline_quiz_global_leaderboard(limit=10)
    lines = [
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        f"{E.GLOBE} <b>المتصدرون العالميون — كويز الإنلاين</b>",
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        "",
    ]
    if not board:
        lines += [
            "لا توجد نتائج عالمية بعد.",
            "",
            "ابدأ مسابقة من الإنلاين، وستظهر النقاط هنا بعد إجابات اللاعبين.",
        ]
    else:
        medals = {1: E.MEDAL_GOLD, 2: E.MEDAL_SIL, 3: E.MEDAL_BRZ}
        for rank, player in enumerate(board, 1):
            medal = medals.get(rank, f"<b>{rank}.</b>")
            lines.append(
                f'<blockquote>{medal} {_inline_quiz_rank_name(player)}\n'
                f'{E.DIAMOND} <b>{player["total_points"]}</b> نقطة · {E.WRITING} <b>{player["total_played"]}</b> إجابة</blockquote>'
            )
    lines += [
        "",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"{E.INFO} اكتب <code>توب</code> بعد يوزر البوت لإظهار هذا الترتيب.",
    ]
    return "\n".join(lines)


async def _get_inline_quiz_global_leaderboard(limit: int = 10) -> list:
    await _ensure_inline_quiz_scores_table()
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        async with conn.execute('''
            SELECT user_id, first_name, username, total_points, total_correct,
                   total_wrong, total_played, best_speed
            FROM inline_quiz_scores WHERE total_played > 0
            ORDER BY total_points DESC LIMIT ?
        ''', (limit,)) as cursor:
            rows = await cursor.fetchall()
            return [
                {
                    "user_id": r["user_id"],
                    "first_name": r["first_name"] or "مجهول",
                    "username": r["username"] or "",
                    "total_points": r["total_points"] or 0,
                    "total_correct": r["total_correct"] or 0,
                    "total_wrong": r["total_wrong"] or 0,
                    "total_played": r["total_played"] or 0,
                    "best_speed": r["best_speed"] or 9999.0,
                }
                for r in rows
            ]
