from aiogram import F, types
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.fsm.context import FSMContext

from SCR.core.states import DecorationStates
from SCR.services.decorations import generate_all_decorations, ITEMS_PER_PAGE
from SCR.utils.helpers import create_user_mention
from SCR.utils.subscription import check_subscription
from SCR.utils.emojis import E


TRIGGER_WORDS = {"زخرفة", "زغرفة", "زغرف", "زغرفه"}

# مثال جاهز يُظهر في رسالة الترحيب
_EXAMPLE = (
    "✦━━━━━━━━━✦\n"
    "  ✨ اسمك ✨\n"
    "✦━━━━━━━━━✦"
)

DECORATION_PROMPT = (
    "🎨 <b>مرحباً {mention}</b>\n\n"
    "<blockquote>"
    "✦━━━━━━━━━━━✦\n"
    "  ✨ اسمك هنا ✨\n"
    "✦━━━━━━━━━━━✦"
    "</blockquote>\n\n"
    "💬 أرسل <b>أي كلمة أو اسم</b> وسأُزخرفه لك بـ <b>+190 أسلوب</b> مختلف\n\n"
    "✏️ <i>اكتب النص الذي تريد تزخرفه:</i>"
)


# ── بناء لوحة المفاتيح ───────────────────────────────────

def _build_keyboard(page: int, total_pages: int, uid: int) -> InlineKeyboardMarkup:
    rows = []

    # صف التنقل
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⏮", callback_data=f"decor_page_0_{uid}"))
        nav.append(InlineKeyboardButton(text="◀️", callback_data=f"decor_page_{page-1}_{uid}"))
    nav.append(InlineKeyboardButton(
        text=f"📄 {page+1} / {total_pages}",
        callback_data="decor_noop", style="danger"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton(text="▶️", callback_data=f"decor_page_{page+1}_{uid}"))
        nav.append(InlineKeyboardButton(text="⏭", callback_data=f"decor_page_{total_pages-1}_{uid}"))
    rows.append(nav)

    # صف الأوامر
    rows.append([
        InlineKeyboardButton(text="🔁 نص جديد",     callback_data=f"decor_restart_{uid}"),
        InlineKeyboardButton(text="⭐ أفضل الأنماط", callback_data=f"decor_page_0_{uid}"),
        InlineKeyboardButton(text="❌ إغلاق",        callback_data=f"decor_close_{uid}"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ── بناء صفحة الزخارف ────────────────────────────────────

# تسميات الأقسام بناءً على رقم النمط
def _section_label(index: int, total: int) -> str:
    if index < 16:   return "🥇 الأنماط الذهبية"
    if index < 22:   return "📦 صناديق خطية"
    if index < 50:   return "🖼 إطارات زخرفية"
    if index < 82:   return "🎭 أزواج إيموجي"
    if index < 102:  return "✨ تركيبات مميزة"
    if index < 112:  return "🔤 خطوط Unicode"
    if index < 124:  return "🔡 تشكيل الحروف"
    return "🔀 فواصل الحروف"


def build_page(text: str, decs: list, page: int, uid: int):
    total_pages = max(1, (len(decs) + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE)
    start = page * ITEMS_PER_PAGE
    items = decs[start: start + ITEMS_PER_PAGE]

    section = _section_label(start, len(decs))

    header = (
        f"{E.ART} <b>نص:</b> <code>{text}</code>   "
        f"<b>|</b>   <i>{section}</i>\n"
        f"<b>{E.NOTE} {page+1}/{total_pages}</b>  •  <i>{len(decs)} نمط متاح</i>\n"
        f"{'─'*28}\n"
    )

    body_parts = []
    for i, (styled, name) in enumerate(items, start=start + 1):
        body_parts.append(f"<b>{i}.</b> <i>{name}</i>\n<code>{styled}</code>")

    footer = "\n\n💡 <i>اضغط على النص لنسخه — ثم الصقه أينما تريد</i>"

    full = header + "\n\n".join(body_parts) + footer
    kb = _build_keyboard(page, total_pages, uid)
    return full, kb


# ── تسجيل الـ handlers ───────────────────────────────────

def register_decoration_handlers(dp, bot):

    # ── دالة مشتركة لبدء الزخرفة ──
    async def _start(message: types.Message, state: FSMContext):
        if not message.from_user:
            return
        uid = message.from_user.id
        if not await check_subscription(uid):
            from SCR.keyboards.menus import create_subscription_keyboard
            from SCR.utils.subscription import get_channel_mention
            await message.answer(
                f"{E.LOCK} اشترك في قناتنا أولاً:\n{E.MEGAPHONE} {get_channel_mention()}",
                reply_markup=create_subscription_keyboard(), parse_mode="HTML"
            )
            return
        await state.clear()
        await state.set_state(DecorationStates.waiting_text)
        mention = create_user_mention(message.from_user.first_name, uid)
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="❌ إلغاء", callback_data=f"decor_close_{uid}", style="danger")
        ]])
        await message.answer(DECORATION_PROMPT.format(mention=mention), parse_mode="HTML", reply_markup=kb)

    # ── كلمات التشغيل ──
    @dp.message(F.text.func(lambda t: t and t.strip() in TRIGGER_WORDS))
    async def _trigger(message: types.Message, state: FSMContext):
        await _start(message, state)

    # ── أمر /decoration ──
    @dp.message(Command("decoration"))
    async def _cmd(message: types.Message, state: FSMContext):
        await _start(message, state)

    # ── زر القائمة ──
    @dp.callback_query(F.data == "decoration_menu")
    async def _menu_btn(cb: CallbackQuery, state: FSMContext):
        uid = cb.from_user.id
        if not await check_subscription(uid):
            from SCR.keyboards.menus import create_subscription_keyboard
            from SCR.utils.subscription import get_channel_mention
            try:
                await cb.message.edit_text(
                    f"{E.LOCK} اشترك في قناتنا أولاً:\n{E.MEGAPHONE} {get_channel_mention()}",
                    reply_markup=create_subscription_keyboard(), parse_mode="HTML"
                )
            except Exception:
                pass
            await cb.answer()
            return
        await state.clear()
        await state.set_state(DecorationStates.waiting_text)
        mention = create_user_mention(cb.from_user.first_name, uid)
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="❌ إلغاء", callback_data=f"decor_close_{uid}", style="danger")
        ]])
        try:
            await cb.message.edit_text(DECORATION_PROMPT.format(mention=mention), parse_mode="HTML", reply_markup=kb)
        except Exception:
            await cb.message.answer(DECORATION_PROMPT.format(mention=mention), parse_mode="HTML", reply_markup=kb)
        await cb.answer()

    # ── استقبال النص ──
    @dp.message(DecorationStates.waiting_text)
    async def _receive(message: types.Message, state: FSMContext):
        if not message.from_user:
            return
        uid = message.from_user.id
        raw = (message.text or "").strip()
        if not raw:
            await message.answer("⚠️ أرسل نصاً كتابياً فقط.")
            return
        if len(raw) > 80:
            await message.answer(
                f"{E.WARNING} النص طويل جداً ({len(raw)} حرف)\n"
                "الحد الأقصى <b>80 حرفاً</b> للحصول على أفضل نتيجة.",
                parse_mode="HTML"
            )
            return

        decs = generate_all_decorations(raw)
        await state.update_data(text=raw)
        await state.set_state(DecorationStates.viewing_results)

        text_msg, kb = build_page(raw, decs, 0, uid)
        await message.answer(text_msg, parse_mode="HTML", reply_markup=kb)

    # ── تصفح الصفحات ──
    @dp.callback_query(F.data.startswith("decor_page_"))
    async def _page(cb: CallbackQuery, state: FSMContext):
        parts = cb.data.split("_")
        try:
            page = int(parts[2])
            uid  = int(parts[3])
        except (IndexError, ValueError):
            await cb.answer("❌ خطأ", show_alert=True)
            return
        if cb.from_user.id != uid:
            await cb.answer("هذا الزر ليس لك", show_alert=True)
            return

        data = await state.get_data()
        raw = data.get("text", "")
        if not raw:
            await cb.answer("❌ انتهت الجلسة، أرسل نصاً جديداً.", show_alert=True)
            return

        decs = generate_all_decorations(raw)
        total = max(1, (len(decs) + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE)
        page = max(0, min(page, total - 1))

        text_msg, kb = build_page(raw, decs, page, uid)
        try:
            await cb.message.edit_text(text_msg, parse_mode="HTML", reply_markup=kb)
        except Exception:
            pass
        await cb.answer()

    # ── نص جديد ──
    @dp.callback_query(F.data.startswith("decor_restart_"))
    async def _restart(cb: CallbackQuery, state: FSMContext):
        parts = cb.data.split("_")
        try:
            uid = int(parts[2])
        except (IndexError, ValueError):
            await cb.answer()
            return
        if cb.from_user.id != uid:
            await cb.answer("هذا الزر ليس لك", show_alert=True)
            return

        await state.clear()
        await state.set_state(DecorationStates.waiting_text)
        mention = create_user_mention(cb.from_user.first_name, uid)
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="❌ إلغاء", callback_data=f"decor_close_{uid}", style="danger")
        ]])
        try:
            await cb.message.edit_text(DECORATION_PROMPT.format(mention=mention), parse_mode="HTML", reply_markup=kb)
        except Exception:
            await cb.message.answer(DECORATION_PROMPT.format(mention=mention), parse_mode="HTML", reply_markup=kb)
        await cb.answer("✅ أرسل نصك الجديد")

    # ── إغلاق ──
    @dp.callback_query(F.data.startswith("decor_close_"))
    async def _close(cb: CallbackQuery, state: FSMContext):
        parts = cb.data.split("_")
        try:
            uid = int(parts[2])
        except (IndexError, ValueError):
            await cb.answer()
            return
        if cb.from_user.id != uid:
            await cb.answer("هذا الزر ليس لك", show_alert=True)
            return
        await state.clear()
        try:
            await cb.message.delete()
        except Exception:
            pass
        await cb.answer("✅ تم الإغلاق")

    # ── زر الصفحة (بدون تأثير) ──
    @dp.callback_query(F.data == "decor_noop")
    async def _noop(cb: CallbackQuery):
        await cb.answer()
