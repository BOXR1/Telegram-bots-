"""
مساعدات سؤال اليوم التفاعلي الـ Inline (iquiz)
"""

import asyncio
import html
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from SCR.utils.emojis import E

_IQUIZ_DURATION       = 60
_IQUIZ_OPTION_LABELS  = {"A": "أ", "B": "ب", "C": "ج", "D": "د"}
_IQUIZ_RANK_MEDALS    = {1: f"{E.MEDAL_GOLD}", 2: f"{E.MEDAL_SIL}", 3: f"{E.MEDAL_BRZ}"}


def _iquiz_calc_points(elapsed: float) -> int:
    if elapsed <= 3:   return 20
    if elapsed <= 6:   return 17
    if elapsed <= 10:  return 15
    if elapsed <= 20:  return 13
    if elapsed <= 40:  return 11
    return 10


def _iquiz_build_question_text(q: dict, participant_count: int, seconds_left: int) -> str:
    cat   = html.escape(q.get("category", ""))
    diff  = q.get("difficulty", "")
    qtext = html.escape(q["question"])
    quote = html.escape(q.get("quote", ""))
    auth  = html.escape(q.get("quote_author", ""))
    diff_star = {"سهل": f"{E.STAR}", "متوسط": f"{E.STAR}{E.STAR}", "صعب": f"{E.STAR}{E.STAR}{E.STAR}"}.get(diff, f"{E.STAR}")

    lines = [
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        f"{E.BOOK2} <b>سؤال اليوم</b>",
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        "",
        f"<blockquote>{E.QUESTION}  {qtext}\n\n🏷 {cat}   ·   {diff_star} {diff}</blockquote>",
        "",
    ]
    if quote:
        lines.append(
            f'<blockquote expandable>{E.CHAT} <i>«{quote}»</i>\n'
            f'                            — {auth}</blockquote>'
        )
        lines.append("")
    lines += [
        f"{E.TIMER} <b>المتبقي:</b>  <code>{seconds_left}</code> ثانية",
        f"{E.PEOPLE} <b>المشاركون:</b>  <code>{participant_count}</code>",
        "",
        f"<i>اضغط على إجابتك</i>",
    ]
    return "\n".join(lines)


def _iquiz_build_question_keyboard(sid: str, q: dict) -> InlineKeyboardMarkup:
    opts = q["options"]
    rows = []
    keys = list(opts.keys())
    for i in range(0, len(keys), 2):
        row = []
        for k in keys[i: i + 2]:
            label = _IQUIZ_OPTION_LABELS.get(k, k)
            row.append(InlineKeyboardButton(
                text=f"🔵 {label}  {opts[k]}",
                callback_data=f"icquiz_ans:{sid}:{k}", style="primary"))
        rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _iquiz_build_result_text(q: dict, game: dict) -> str:
    correct_key   = q["answer"]
    correct_text  = q["options"][correct_key]
    correct_label = _IQUIZ_OPTION_LABELS.get(correct_key, correct_key)
    qtext  = html.escape(q["question"])
    quote  = html.escape(q.get("quote", ""))
    auth   = html.escape(q.get("quote_author", ""))

    winners = [(uid, info) for uid, info in game["answers"].items() if info["answer"] == correct_key]
    losers  = [(uid, info) for uid, info in game["answers"].items() if info["answer"] != correct_key]
    winners.sort(key=lambda x: x[1]["time"])

    total         = len(game["answers"])
    correct_count = len(winners)
    wrong_count   = len(losers)

    lines = [
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        f"{E.TROPHY} <b>نتائج سؤال اليوم</b>",
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        "",
        f"<blockquote>{E.QUESTION}  {qtext}\n\n"
        f"{E.CHECK}  <b>الإجابة الصحيحة:</b>  {correct_label}) {html.escape(str(correct_text))}</blockquote>",
        "",
    ]

    if winners:
        lines.append(f"{E.MEDAL_GOLD} <b>المتصدرون:</b>")
        for rank, (uid, info) in enumerate(winners[:10], 1):
            medal = _IQUIZ_RANK_MEDALS.get(rank, f"{rank}️⃣")
            speed = E.ZAP if info["time"] <= 5 else "🕐"
            name  = html.escape(info["name"])
            pts   = info["points"]
            lines.append(
                f'{medal} <a href="tg://user?id={uid}">{name}</a>'
                f'  —  {speed} <code>{info["time"]:.1f}</code>ث'
                f'  <b>(+{pts})</b>'
            )
        lines.append("")
    else:
        lines.append(f"لم يُجب أحد بشكل صحيح\n")

    if losers:
        if len(losers) <= 3:
            names = "  •  ".join(
                f'<a href="tg://user?id={uid}">{html.escape(info["name"])}</a>'
                for uid, info in losers
            )
            lines.append(f"{E.CROSS} <b>أخطأ:</b>  {names}")
        else:
            loser_list = "\n".join(
                f'• <a href="tg://user?id={uid}">{html.escape(info["name"])}</a>'
                for uid, info in losers[:15]
            )
            extra = f"\n<i>... و{len(losers)-15} آخرون</i>" if len(losers) > 15 else ""
            lines.append(
                f'<blockquote expandable>{E.CROSS} <b>أخطأ ({wrong_count}):</b>\n{loser_list}{extra}</blockquote>'
            )

    lines += [
        "",
        "<b>━━━━━━━━━━━━━━━━━━━━━━━━━━━</b>",
        f"{E.CHART}  {E.CHECK} <b>{correct_count}</b> صواب   ·   {E.CROSS} <b>{wrong_count}</b> خطأ   ·   {E.PEOPLE} <b>{total}</b> مشاركين",
    ]
    if quote:
        lines += [
            "",
            f'<blockquote expandable>{E.CHAT} <i>«{quote}»</i>\n                            — {auth}</blockquote>',
        ]
    lines += ["", f"{E.BELL} <i>أرسل @البوت في أي محادثة لتبدأ جولة جديدة</i>"]
    return "\n".join(lines)


def _iquiz_done_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="جولة جديدة", switch_inline_query="", style="primary")
    ]])


async def _iquiz_end_game(sid: str, bot):
    from SCR.handlers.inline_games._state import inline_quiz_games
    await asyncio.sleep(_IQUIZ_DURATION)
    game = inline_quiz_games.get(sid)
    if not game or game.get("finished"):
        return
    game["finished"] = True
    q = game["question"]
    result_text = _iquiz_build_result_text(q, game)
    try:
        await bot.edit_message_text(
            inline_message_id=game["imid"],
            text=result_text,
            reply_markup=_iquiz_done_keyboard(),
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"iquiz end game edit error ({sid}): {e}")
    inline_quiz_games.pop(sid, None)
