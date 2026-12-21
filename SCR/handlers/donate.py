import html
import logging
from aiogram import F
from aiogram.types import (
    CallbackQuery, Message, InlineKeyboardMarkup, InlineKeyboardButton,
    LabeledPrice, PreCheckoutQuery
)
from SCR.config import OWNER_ID
from SCR.database.pool import get_db_pool
from SCR.utils.emojis import E

logger = logging.getLogger(__name__)

_AMOUNTS = [5, 10, 15, 20, 25, 50, 100]

_TABLE_READY = False


async def _ensure_table():
    global _TABLE_READY
    if _TABLE_READY:
        return
    pool = await get_db_pool()
    async with pool.write_connection() as conn:
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS donations (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id   INTEGER NOT NULL,
                username  TEXT,
                first_name TEXT,
                stars     INTEGER NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        await conn.commit()
    _TABLE_READY = True


def _amounts_keyboard() -> InlineKeyboardMarkup:
    rows = []
    row = []
    for i, amt in enumerate(_AMOUNTS):
        row.append(InlineKeyboardButton(
            text=f"{amt}",
            callback_data=f"donate_pay_{amt}",
            style="primary",
            icon_custom_emoji_id="5819098898400026112"
        ))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([
        InlineKeyboardButton(text="أكبر المتبرعين", callback_data="donate_leaderboard", style="primary",
                             icon_custom_emoji_id="5819098898400026112"),
    ])
    rows.append([InlineKeyboardButton(text="🔙 رجوع", callback_data="main_menu", style="danger")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔙 رجوع", callback_data="donate_menu", style="danger")]
    ])


async def get_donor_ids() -> set:
    try:
        await _ensure_table()
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            cursor = await conn.execute('SELECT DISTINCT user_id FROM donations')
            rows = await cursor.fetchall()
        return {row[0] for row in rows}
    except Exception:
        return set()


def register_donate_handlers(dp, bot):

    @dp.callback_query(F.data == "donate_menu")
    async def donate_menu(callback: CallbackQuery):
        await _ensure_table()
        await callback.answer()
        await callback.message.edit_text(
            f"{E.STAR} <b>تبرع للبوت</b>\n\n"
            "تبرعك يساعد في استمرار البوت وتطويره.\n"
            f"اختر عدد النجوم التي تريد إهداءها:",
            reply_markup=_amounts_keyboard(),
            parse_mode="HTML"
        )

    @dp.callback_query(F.data == "donate_leaderboard")
    async def donate_leaderboard(callback: CallbackQuery):
        await _ensure_table()
        await callback.answer()
        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            cursor = await conn.execute('''
                SELECT user_id, first_name, username, SUM(stars) as total
                FROM donations
                GROUP BY user_id
                ORDER BY total DESC
                LIMIT 10
            ''')
            rows = await cursor.fetchall()

        if not rows:
            await callback.message.edit_text(
                f"{E.TROPHY} <b>أكبر المتبرعين</b>\n\n"
                f"لا يوجد متبرعون بعد. كن أول المتبرعين! {E.STAR}",
                reply_markup=_back_keyboard(),
                parse_mode="HTML"
            )
            return

        lines = [f"{E.TROPHY} <b>أكبر المتبرعين</b>\n"]
        medals = [E.MEDAL_GOLD, E.MEDAL_SIL, E.MEDAL_BRZ] + [E.MEDAL] * 7
        for i, (uid, fname, uname, total) in enumerate(rows):
            display = fname or (f"@{uname}" if uname else f"#{uid}")
            lines.append(f"{medals[i]} {display} — <b>{total}</b>")

        await callback.message.edit_text(
            "\n".join(lines),
            reply_markup=_back_keyboard(),
            parse_mode="HTML"
        )

    @dp.callback_query(F.data.startswith("donate_pay_"))
    async def donate_pay(callback: CallbackQuery):
        await callback.answer()
        try:
            amount = int(callback.data.split("_")[2])
        except (IndexError, ValueError):
            return
        if amount not in _AMOUNTS:
            return

        await bot.send_invoice(
            chat_id=callback.from_user.id,
            title="تبرع للبوت",
            description=f"إهداء {amount} نجمة لدعم البوت واستمراره",
            payload=f"donate_{amount}",
            currency="XTR",
            prices=[LabeledPrice(label=f"{amount} نجمة", amount=amount)],
        )

    @dp.pre_checkout_query()
    async def pre_checkout(query: PreCheckoutQuery):
        await query.answer(ok=True)

    @dp.message(F.successful_payment)
    async def successful_payment(message: Message):
        await _ensure_table()
        payment = message.successful_payment
        stars = payment.total_amount
        user = message.from_user
        name = user.first_name or "مجهول"
        username = user.username
        username_display = f"@{username}" if username else f"#{user.id}"

        pool = await get_db_pool()
        async with pool.write_connection() as conn:
            await conn.execute(
                'INSERT INTO donations (user_id, username, first_name, stars) VALUES (?, ?, ?, ?)',
                (user.id, username, name, stars)
            )
            await conn.commit()

        import urllib.parse
        bot_info = await bot.get_me()
        bot_username = bot_info.username
        share_text = (
            f"تبرعت بـ {stars} نجمة لدعم بوت @{bot_username}! {E.HEART_SPARK}\n"
            f"انضم وتبرع أنت أيضاً وساعد في استمراره {E.PRAY}"
        )
        share_url = f"https://t.me/share/url?url=https://t.me/{bot_username}&text={urllib.parse.quote(share_text)}"

        share_kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="شارك تبرعك", style="primary", url=share_url,
                                  icon_custom_emoji_id="5819098898400026112")],
            [InlineKeyboardButton(text="لوحة المتبرعين", style="primary", callback_data="donate_leaderboard",
                                  icon_custom_emoji_id="5819098898400026112")],
        ])

        await message.answer(
            f"{E.MAIL} <b>رسالة من مالك البوت</b>\n"
            f"{E.LINE}\n\n"
            f"أهلاً {html.escape(name)} {E.WAVE}\n\n"
            f"من قلبي، شكراً جزيلاً على تبرعك بـ <b>{stars} نجمة</b> {E.STAR_GLOW}\n\n"
            f"والله تبرعك أسعدني كثيراً وحفّزني على الاستمرار في تطوير البوت وإضافة مزيد من الألعاب والميزات.\n\n"
            f"دعمك مو بس نجوم — هو تشجيع حقيقي يخليني أكمل بشوق أكبر {E.MUSCLE}\n\n"
            f"شكراً لك من أعماق قلبي {E.PRAY}\n"
            f"{E.LINE}\n"
            f"شارك تبرعك وشجّع أصدقاءك {E.POINT_DOWN}",
            reply_markup=share_kb,
            parse_mode="HTML"
        )

        try:
            await bot.send_message(
                chat_id=OWNER_ID,
                text=(
                    f"{E.MONEY} <b>تبرع جديد!</b>\n\n"
                    f"{E.PERSON} {name} ({username_display})\n"
                    f"{E.SEARCH} <code>{user.id}</code>\n"
                    f"النجوم: <b>{stars}</b>"
                ),
                parse_mode="HTML"
            )
        except Exception:
            pass
