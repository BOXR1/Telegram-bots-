"""
مساعدات المسابقة الثقافية متعددة الجولات الـ Inline (imquiz)
"""

import asyncio
import html
import logging
import re
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.exceptions import TelegramRetryAfter
from SCR.utils.emojis import E

logger = logging.getLogger(__name__)

_IMQUIZ_DURATION       = 40
_IMQUIZ_BETWEEN_ROUNDS = 6
_IMQUIZ_LABELS = {"A": "أ", "B": "ب", "C": "ج", "D": "د"}
_IMQUIZ_MEDALS = {1: f"{E.MEDAL_GOLD}", 2: f"{E.MEDAL_SIL}", 3: f"{E.MEDAL_BRZ}"}


def _imquiz_clean_name(name: str, max_len: int = 26) -> str:
    name = re.sub(r"\s+", " ", (name or "مجهول").replace("\n", " ")).strip()
    if not name:
        name = "مجهول"
    if len(name) > max_len:
        name = name[: max_len - 1].rstrip() + "…"
    return name


def _imquiz_user_link(uid: int, name: str, max_len: int = 26) -> str:
    return f'<a href="tg://user?id={uid}">{html.escape(_imquiz_clean_name(name, max_len))}</a>'


def _imquiz_sorted_scores(g: dict) -> list:
    return sorted(
        g["scores"].items(),
        key=lambda item: (
            -item[1].get("total_points", 0),
            -item[1].get("correct", 0),
            item[1].get("best_time", 999999.0),
            _imquiz_clean_name(item[1].get("name", "")),
            item[0],
        ),
    )


def _imquiz_question_text(g: dict) -> str:
    q     = g["questions"][g["current_round"] - 1]
    rnd   = g["current_round"]
    total = g["total_rounds"]
    count = len(g["current_answers"])
    opts  = "\n".join(
        f"  {_IMQUIZ_LABELS.get(k, k)}) {html.escape(v)}"
        for k, v in q["options"].items()
    )
    return (
        f"<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>\n"
        f"{E.TROPHY} <b>المسابقة الثقافية</b>  —  الجولة {rnd}/{total}\n"
        f"<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>\n\n"
        f"<blockquote>{E.QUESTION}  {html.escape(q['question'])}</blockquote>\n\n"
        f"{opts}\n\n"
        f"{E.TIMER} <b>{_IMQUIZ_DURATION} ثانية</b>   {E.PEOPLE} <b>المشاركون: {count}</b>\n\n"
        f"<i>اضغط على إجابتك</i>"
    )


def _imquiz_question_kb(sid: str, q: dict) -> InlineKeyboardMarkup:
    rows = []
    keys = list(q["options"].keys())
    for i in range(0, len(keys), 2):
        row = []
        for k in keys[i: i + 2]:
            label = _IMQUIZ_LABELS.get(k, k)
            row.append(InlineKeyboardButton(
                text=f"🔵 {label}  {q['options'][k]}",
                callback_data=f"imqz_{sid}_{k}", style="primary"))
        rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _imquiz_calc_points(elapsed: float) -> int:
    if elapsed <= 3:  return 20
    if elapsed <= 6:  return 17
    if elapsed <= 10: return 15
    if elapsed <= 20: return 13
    return 10


def _imquiz_round_result_text(g: dict) -> str:
    q           = g["questions"][g["current_round"] - 1]
    correct_key = q["answer"]
    correct_lbl = _IMQUIZ_LABELS.get(correct_key, correct_key)
    correct_txt = html.escape(q["options"].get(correct_key, ""))
    rnd         = g["current_round"]
    total       = g["total_rounds"]

    winners = [
        (uid, a) for uid, a in g["current_answers"].items()
        if a["answer"] == correct_key
    ]
    winners.sort(key=lambda x: x[1]["time"])

    lines = [
        f"<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        f"{E.CHART} <b>نتائج الجولة {rnd}/{total}</b>",
        f"<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        f"",
        f"<blockquote>{E.QUESTION}  {html.escape(q['question'])}\n\n"
        f"{E.CHECK}  <b>الإجابة الصحيحة:</b>  {correct_lbl}) {correct_txt}</blockquote>",
        "",
    ]

    if winners:
        lines.append(f"{E.TARGET} <b>أصابوا في هذه الجولة:</b>")
        for rank, (uid, a) in enumerate(winners[:5], 1):
            medal = _IMQUIZ_MEDALS.get(rank, f"#{rank}")
            speed = E.ZAP if a["time"] <= 5 else "🕐"
            lines.append(
                f'{medal} {_imquiz_user_link(uid, a["name"])}'
                f'  {speed} {a["time"]:.1f}ث  <b>(+{a["points"]})</b>'
            )
        lines.append("")
    else:
        lines.append(f"{E.SAD2} <b>لم يُجب أحد بشكل صحيح في هذه الجولة</b>\n")

    scores = _imquiz_sorted_scores(g)
    if scores:
        lines.append(f"{E.CHART_UP} <b>الترتيب الحالي:</b>")
        for i, (uid, s) in enumerate(scores[:5], 1):
            medal = _IMQUIZ_MEDALS.get(i, f"#{i}")
            lines.append(
                f'{medal} {_imquiz_user_link(uid, s["name"])}'
                f'  —  {s.get("total_points", 0)} نقطة · {E.CHECK} {s.get("correct", 0)}/{rnd}'
            )

    return "\n".join(lines)


def _imquiz_final_text(g: dict) -> str:
    scores = _imquiz_sorted_scores(g)
    participants = len(scores)
    lines = [
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        f"{E.FINISH_FLAG} <b>انتهت المسابقة</b>",
        f"{E.NUMBERS} <b>{g['total_rounds']}</b> جولات · {E.PEOPLE} <b>{participants}</b> مشاركين",
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        "",
        f"{E.TROPHY} <b>الترتيب النهائي:</b>",
    ]
    if scores:
        for i, (uid, s) in enumerate(scores[:10], 1):
            medal = _IMQUIZ_MEDALS.get(i, f"{i}.")
            correct  = s["correct"]
            total    = g["total_rounds"]
            accuracy = int((correct / total) * 100) if total else 0
            best_time = s.get("best_time")
            speed_part = (
                f" · {E.ZAP} <code>{best_time:.1f}</code>ث"
                if best_time is not None and best_time < 999999 else ""
            )
            lines.append(
                f'{medal} {_imquiz_user_link(uid, s["name"])}\n'
                f'   <b>{s["total_points"]}</b> نقطة · <b>{correct}/{total}</b> صحيحة · '
                f'<code>{accuracy}%</code>{speed_part}'
            )
    else:
        lines.append(f"لم يشارك أحد {E.SAD2}")
    lines += [
        "",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        "ℹ️ <i>التعادل يُحسم بعدد الإجابات الصحيحة ثم أفضل سرعة.</i>",
        f"{E.BELL} <i>أرسل @البوت في أي محادثة لتبدأ مسابقة جديدة.</i>",
    ]
    return "\n".join(lines)


async def _imquiz_edit_message(bot, *, inline_message_id: str, text: str,
                               reply_markup: InlineKeyboardMarkup, log_prefix: str) -> bool:
    current_text = text
    for _ in range(3):
        try:
            await bot.edit_message_text(
                inline_message_id=inline_message_id,
                text=current_text,
                reply_markup=reply_markup,
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
            return True
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after + 1)
        except Exception as e:
            err = str(e).lower()
            if "message is not modified" in err:
                return True
            if "message_id_invalid" in err or "message to edit not found" in err:
                return False
            if "message is too long" in err or "message_too_long" in err:
                current_text = current_text[:3900].rstrip() + "\n\n…"
                continue
            logger.error(f"{log_prefix}: {e}")
            return False
    return False


async def _imquiz_run_session(sid: str, bot):
    from SCR.handlers.inline_games._state import inline_multiquiz_games
    import time as _time

    while True:
        g = inline_multiquiz_games.get(sid)
        if not g or g.get("finished"):
            return

        elapsed = 0
        while elapsed < _IMQUIZ_DURATION:
            await asyncio.sleep(1)
            elapsed += 1
            g = inline_multiquiz_games.get(sid)
            if not g or g.get("finished"):
                return
            if elapsed % 5 == 0:
                q_cur = g["questions"][g["current_round"] - 1]
                try:
                    await bot.edit_message_text(
                        inline_message_id=g["imid"],
                        text=_imquiz_question_text(g),
                        reply_markup=_imquiz_question_kb(sid, q_cur),
                        parse_mode="HTML",
                    )
                except Exception:
                    pass

        g = inline_multiquiz_games.get(sid)
        if not g or g.get("finished"):
            return

        q_done = g["questions"][g["current_round"] - 1]
        correct_key = q_done["answer"]
        # ── قفل لمنع race condition عند تحديث النقاط ──
        from SCR.handlers.inline_games._state import get_imquiz_lock
        async with get_imquiz_lock(sid):
            g = inline_multiquiz_games.get(sid)
            if not g or g.get("finished"):
                return
            for uid, ans in g["current_answers"].items():
                if uid not in g["scores"]:
                    g["scores"][uid] = {
                        "name": ans["name"], "total_points": 0, "correct": 0, "best_time": 999999.0
                    }
                g["scores"][uid]["name"] = ans["name"]
                g["scores"][uid]["total_points"] += ans["points"]
                if ans["answer"] == correct_key:
                    g["scores"][uid]["correct"] += 1
                    g["scores"][uid]["best_time"] = min(
                        g["scores"][uid].get("best_time", 999999.0), ans["time"]
                    )

        is_last = g["current_round"] >= g["total_rounds"]

        if is_last:
            g["finished"] = True
            final_txt = _imquiz_final_text(g)
            g["final_text"] = final_txt
            done_kb = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="🔄 مسابقة جديدة", switch_inline_query="", style="primary")
            ]])
            ok = await _imquiz_edit_message(
                bot,
                inline_message_id=g["imid"],
                text=final_txt,
                reply_markup=done_kb,
                log_prefix=f"imquiz final edit error ({sid})",
            )
            if ok:
                inline_multiquiz_games.pop(sid, None)
                from SCR.handlers.inline_games._state import remove_imquiz_lock
                remove_imquiz_lock(sid)
            return
        else:
            round_txt = _imquiz_round_result_text(g)
            next_kb = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(
                    text=f"⏳ الجولة القادمة خلال {_IMQUIZ_BETWEEN_ROUNDS} ثوانٍ...",
                    callback_data="imqz_x_x", style="primary")
            ]])
            try:
                await bot.edit_message_text(
                    inline_message_id=g["imid"],
                    text=round_txt,
                    reply_markup=next_kb,
                    parse_mode="HTML",
                    disable_web_page_preview=True,
                )
            except Exception as e:
                if isinstance(e, TelegramRetryAfter):
                    await asyncio.sleep(e.retry_after + 1)
                    try:
                        await bot.edit_message_text(
                            inline_message_id=g["imid"],
                            text=round_txt,
                            reply_markup=next_kb,
                            parse_mode="HTML",
                            disable_web_page_preview=True,
                        )
                    except Exception:
                        pass
                else:
                    _err = str(e).lower()
                    if ("message is not modified" not in _err
                            and "message_id_invalid" not in _err
                            and "message to edit not found" not in _err):
                        logger.error(f"imquiz round result edit error: {e}")

            await asyncio.sleep(_IMQUIZ_BETWEEN_ROUNDS)

            g = inline_multiquiz_games.get(sid)
            if not g or g.get("finished"):
                return

            g["current_round"] += 1
            g["current_answers"] = {}
            g["round_start"] = _time.time()
            q_next = g["questions"][g["current_round"] - 1]

            # أرسل سؤال الجولة الجديدة مع retry مُحسَّن (4 محاولات)
            _shown = False
            for _att in range(4):
                try:
                    await bot.edit_message_text(
                        inline_message_id=g["imid"],
                        text=_imquiz_question_text(g),
                        reply_markup=_imquiz_question_kb(sid, q_next),
                        parse_mode="HTML",
                    )
                    _shown = True
                    break
                except TelegramRetryAfter as _ra:
                    await asyncio.sleep(_ra.retry_after + 1)
                except Exception as _ex:
                    _err = str(_ex).lower()
                    if "message is not modified" in _err:
                        _shown = True
                        break
                    if "message_id_invalid" in _err or "message to edit not found" in _err:
                        g["finished"] = True
                        inline_multiquiz_games.pop(sid, None)
                        return
                    await asyncio.sleep(2)
            if not _shown:
                logger.warning(f"imquiz: فشل عرض سؤال الجولة {g['current_round']} ({sid})")
