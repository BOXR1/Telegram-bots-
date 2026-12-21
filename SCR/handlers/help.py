import os
import time

from aiogram import F, types
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.fsm.context import FSMContext

import SCR.config as cfg
from SCR.config import FORCE_CHANNEL
from SCR.keyboards.menus import create_help_menu, create_subscription_keyboard
from SCR.utils.helpers import is_group_chat
from SCR.utils.subscription import check_subscription, check_bot_admin
from SCR.utils.emojis import E

# ── إعدادات فيديو الشرح ──────────────────────────────────────────
_TUTORIAL_URL   = "https://vt.tiktok.com/ZSxp9YgQa/"
_TUTORIAL_LOCAL = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "tutorial.mp4",
)
_tutorial_file_id: str | None = None          # يُخزَّن بعد أول رفع
_tutorial_cooldowns: dict[int, float] = {}    # user_id → وقت آخر طلب
_tutorial_processing: set[int] = set()        # قفل فوري لمنع الإرسال المزدوج
TUTORIAL_COOLDOWN = 300                        # 5 دقائق = 300 ثانية


def register_help_handlers(dp, bot):

    @dp.message(Command("help"))
    async def help_command(message: types.Message, state: FSMContext):
        await state.clear()
        user = message.from_user
        if user is None:
            return
        is_subscribed = await check_subscription(user.id)
        if not is_subscribed:
            await message.answer(
                f"{E.LOCK} اشترك في القناة لاستخدام البوت:\n{E.MEGAPHONE} {FORCE_CHANNEL}",
                reply_markup=create_subscription_keyboard()
            )
            return
        help_text = (
            f"{E.INFO} <b>كيف تستخدم البوت</b>\n\n"
            "• اختر لعبة من القائمة وابدأ فوراً\n"
            "• أضف البوت إلى مجموعتك للعب مع أصدقائك\n"
            "• اجمع النقاط للصعود في لوحة الترتيب\n\n"
            "اضغط «الأوامر والتحكم» لعرض كل الأوامر"
        )
        await message.answer(help_text, reply_markup=create_help_menu(), parse_mode="HTML")

    @dp.callback_query(F.data == "help_menu")
    async def show_help_menu(callback: CallbackQuery):
        if callback.message is None or callback.from_user is None:
            await callback.answer()
            return
        if is_group_chat(callback.message.chat.id, callback.from_user.id):
            is_admin = await check_bot_admin(callback.message.chat.id)
            if not is_admin:
                await callback.answer("يجب رفع البوت مشرفاً في المجموعة أولاً", show_alert=True)
                return

        is_subscribed = await check_subscription(callback.from_user.id)
        if not is_subscribed:
            if isinstance(callback.message, Message):
                try:
                    await callback.message.edit_text(
                        f"{E.LOCK} اشترك في القناة لاستخدام البوت:\n{E.MEGAPHONE} {FORCE_CHANNEL}",
                        reply_markup=create_subscription_keyboard(),
                    )
                except Exception:
                    pass
            await callback.answer()
            return

        help_text = (
            f"{E.INFO} <b>كيف تستخدم البوت</b>\n\n"
            "• اختر لعبة من القائمة وابدأ فوراً\n"
            "• أضف البوت إلى مجموعتك للعب مع أصدقائك\n"
            "• اجمع النقاط للصعود في لوحة الترتيب\n\n"
            "اضغط «الأوامر والتحكم» لعرض كل الأوامر"
        )
        try:
            if isinstance(callback.message, Message):
                await callback.message.edit_text(
                    help_text,
                    reply_markup=create_help_menu(),
                    parse_mode="HTML"
                )
        except Exception as e:
            _e_str = str(e)
            # تجاهل أخطاء التعديل المتوقعة (رسالة لم تتغير أو لا يمكن تعديلها)
            if "message is not modified" not in _e_str and "message can't be edited" not in _e_str:
                try:
                    await callback.message.answer(
                        help_text,
                        reply_markup=create_help_menu(),
                        parse_mode="HTML"
                    )
                except Exception:
                    pass
        await callback.answer()

    # ─────────────────────────────────────────────────────────────
    # الأوامر مقسّمة إلى فئات — كل فئة في زر مستقل
    # ─────────────────────────────────────────────────────────────

    COMMAND_CATEGORIES = {
        "group_games": {
            "title": f"{E.SWORD} ألعاب جماعية — للمجموعات",
            "lines": [
                (f"{E.RED_CIRCLE} إكس أو", ["اكس او"]),
                (f"{E.TARGET} أربعة على التوالي", ["أربعة على التوالي"]),
                ("🤔 لو خيروك", ["لو خيروك"]),
                (f"{E.SCISSORS} حجر ورقة مقص", ["حجر"]),
                (f"{E.HANDSHAKE} المحيبس", ["محيبس"]),
                (f"{E.SWORD} المبارزة", ["مبارزة"]),
                (f"{E.SPY} برا السالفة؟", ["جاسوس"]),
                (f"{E.CHESS} الدامة", ["دامة"]),
                (f"{E.CHAT} من منا؟", ["من منا"]),
            ],
        },
        "iq_games": {
            "title": f"{E.BRAIN} ألعاب ذكاء وثقافة",
            "lines": [
                (f"{E.BULB} اختبار الذكاء", ["ذكاء"]),
                (f"{E.NUMBERS} تحدي الرياضيات", ["رياضيات"]),
                (f"{E.GLOBE} ترجمة الكلمات", ["ترجمة"]),
                (f"{E.FLAG} خمن العلم", ["علم"]),
                (f"{E.MIC} أكمل المثل", ["مثل"]),
                (f"{E.MONEY} من سيربح المليون", ["مليون"]),
            ],
        },
        "skill_games": {
            "title": f"{E.DICE} ألعاب مهارة وتحدي",
            "lines": [
                (f"{E.NUMBERS2} ترتيب الكلمات", ["كلمات"]),
                (f"{E.PUZZLE} الألغاز", ["الغاز"]),
                (f"{E.NUMBERS2} الحروف المتقاطعة", ["حروف"]),
                (f"{E.PUZZLE} لعبة الذاكرة", ["ذاكرة"]),
                (f"{E.ZAP} تحدي السرعة", ["سرعة"]),
                (f"{E.TARGET} الهدف السريع", ["هدف"]),
                (f"{E.CUP} تخمين الأكواب", ["اكواب"]),
                (f"{E.BOMB} كاشف الألغام", ["ألغام"]),
                (f"{E.PAWS} حيوان جماد", ["حيوان جماد"]),
                (f"{E.GHOST} غيمة الإيموجي", ["غيمة"]),
                (f"{E.SEARCH} الكلمة المختلفة", ["مختلفة"]),
                (f"{E.FOOD} خمّن الطبخة", ["طبخة"]),
                (f"{E.HIDESEEK} الغميضة الجماعية", ["الغميضة"]),
            ],
        },
        "religious": {
            "title": f"{E.MOSQUE} المحتوى الديني والتحفيزي",
            "lines": [
                (f"{E.BOOK2} آية قرآنية", ["آية", "اية", "ايه"]),
                (f"{E.SCROLL} حديث نبوي", ["حديث", "حاديث"]),
                (f"{E.SUNRISE} أذكار الصباح", ["اذكار الصباح", "صباحيات"]),
                (f"{E.MOON} أذكار المساء", ["اذكار المساء", "مسائيات"]),
                (f"{E.PRAY} دعاء يومي", ["دعاء", "دعا"]),
                (f"{E.STAR_GLOW} حكمة وإلهام", ["حكمة", "حكمه", "اقتباس"]),
            ],
        },
        "group_tools": {
            "title": f"{E.TOOLS} أدوات المجموعات",
            "lines": [
                (f"{E.LAUGH} نكتة", ["نكتة", "نكته", "اضحكني"]),
                (f"{E.BULB} معلومة ثقافية", ["معلومة", "معلومه", "فائدة"]),
                (f"{E.PIN} مثل شعبي", ["مثل", "امثال"]),
                (f"{E.CALC} حاسبة سريعة", ["احسب 5+3", "= 10*2"]),
                (f"{E.VOTE} تصويت تفاعلي", ["تصويت: سؤال / خيار1 / خيار2"]),
                (f"{E.DICE} زهر النرد", ["زهر", "رمي زهر", "نرد"]),
                (f"{E.TARGET} اختيار عشوائي", ["اختار خيار1 / خيار2"]),
                (f"{E.BOOK} كلمة اليوم", ["كلمة اليوم", "كلمة"]),
            ],
        },
        "general": {
            "title": f"{E.SPARKLE} أوامر عامة",
            "lines": [
                (f"{E.ART} زخرفة النصوص", ["زخرفة"]),
                (f"{E.MAIL} صارحني بسرية", ["اعتراف"]),
                (f"{E.TROPHY} لوحة الترتيب", ["لوحة الترتيب"]),
                (f"{E.INFO} المساعدة", ["مساعدة"]),
                (f"{E.HOME} القائمة الرئيسية", ["ابدأ", "العاب"]),
            ],
        },
        "inline_whisper": {
            "title": f"{E.EMAIL} الهمسة الإنلاين — في أي محادثة",
            "lines": [],   # شرح مخصص — انظر _build_category_text
        },
    }

    def _build_categories_keyboard():
        rows = [
            [InlineKeyboardButton(text="⚔️ ألعاب جماعية", callback_data="cmd_cat_group_games", style="success"),
             InlineKeyboardButton(text="🧠 ذكاء وثقافة", callback_data="cmd_cat_iq_games", style="success")],
            [InlineKeyboardButton(text="🎲 مهارة وتحدي", callback_data="cmd_cat_skill_games", style="success"),
             InlineKeyboardButton(text="🕌 ديني وتحفيزي", callback_data="cmd_cat_religious", style="success")],
            [InlineKeyboardButton(text="🛠️ أدوات المجموعات", callback_data="cmd_cat_group_tools", style="success"),
             InlineKeyboardButton(text="✨ أوامر عامة", callback_data="cmd_cat_general", style="success")],
            [InlineKeyboardButton(text="✉️ الهمسة الإنلاين", callback_data="cmd_cat_inline_whisper", style="success")],
            [InlineKeyboardButton(text="🔙 العودة", callback_data="help_menu", style="danger")],
        ]
        return InlineKeyboardMarkup(inline_keyboard=rows)

    def _build_inline_whisper_text() -> str:
        bot_uname = cfg.BOT_USERNAME or "bot"
        return (
            f"{E.EMAIL} <b>الهمسة الإنلاين</b>\n"
            "<i>أرسل همسة في أي محادثة أو مجموعة عبر البوت مباشرةً</i>\n\n"

            f"{E.LINE}\n"
            f"{E.ROCKET} <b>كيف تبدأ؟</b>\n"
            "اكتب في أي محادثة:\n"
            f"<code>@{bot_uname} نص همستك هنا</code>\n"
            "ستظهر لك خيارات الهمسة مباشرةً\n\n"

            f"{E.LINE}\n"
            f"{E.PACKAGE} <b>أنواع الهمسة</b>\n\n"

            f"{E.UNLOCK} <b>همسة للجميع</b>\n"
            "   أي شخص يضغط الزر يرى النص\n\n"

            f"{E.LOCK} <b>همسة سرية</b>\n"
            "   أول شخص يضغط فقط يقرأها\n"
            "   بعدها يُقفل الزر ويظهر اسم القارئ\n"
            "   صاحب الهمسة يرى المحتوى دون أن يُحسب كقارئ\n\n"

            f"{E.KEY_LOCK} <b>همسة خاصة لشخص محدد</b>\n"
            "   أضف @يوزر في بداية أو نهاية النص\n"
            f"   مثال: <code>@{bot_uname} مرحبا @ahmed</code>\n"
            "   فقط صاحب اليوزر يقدر يشوفها\n\n"

            f"{E.CLOCK} <b>همسة مؤقتة</b>\n"
            "   تختار المدة: 5 دقائق / 30 دقيقة / ساعة\n"
            "   بعد انتهاء الوقت تُقفل تلقائياً\n"
            "   الزر يتغير لـ «⏰ انتهت الهمسة المؤقتة»\n\n"

            f"{E.LINE}\n"
            f"{E.SETTINGS} <b>مميزات إضافية</b>\n\n"
            f"{E.SMALL_DIAMOND} النص يُعرض بتنسيق مقتبس وجميل\n"
            f"{E.SMALL_DIAMOND} صاحب الهمسة يرى المحتوى دائماً\n"
            f"{E.SMALL_DIAMOND} إذا قرأها أحد يظهر للمرسل اسم القارئ\n"
            f"{E.SMALL_DIAMOND} الهمسات تنتهي تلقائياً بعد 24 ساعة\n\n"

            f"{E.LINE}\n"
            f"{E.CHART} <b>إحصائياتك</b>\n"
            "اكتب <code>/mystats</code> لترى:\n"
            "عدد همساتك، من قرأها، وأكثر القراء"
        )

    def _build_category_text(cat_key: str) -> str:
        if cat_key == "inline_whisper":
            return _build_inline_whisper_text()
        cat = COMMAND_CATEGORIES[cat_key]
        text = (
            f"<b>{cat['title']}</b>\n"
            "<i>اضغط على الأمر لنسخه</i>\n\n"
        )
        for label, codes in cat["lines"]:
            codes_html = "  |  ".join(f"<code>{c}</code>" for c in codes)
            text += f"<blockquote>{label} ········ {codes_html}</blockquote>\n"
        return text

    def _build_category_keyboard():
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔙 الفئات", callback_data="help_commands", style="danger")],
            [InlineKeyboardButton(text="🏠 القائمة الرئيسية", callback_data="main_menu", style="danger")],
        ])

    @dp.callback_query(F.data == "send_tutorial_video")
    async def send_tutorial_video_cb(callback: CallbackQuery):
        """يرسل فيديو الشرح مباشرةً للمستخدم مع cooldown 5 دقائق."""
        global _tutorial_file_id
        if callback.from_user is None:
            await callback.answer()
            return

        user_id = callback.from_user.id
        now = time.time()

        # ── قفل فوري — يمنع الضغط المزدوج قبل أن يُسجَّل الـ cooldown
        if user_id in _tutorial_processing:
            await callback.answer("⏳ جاري الإرسال، انتظر لحظة…", show_alert=False)
            return
        _tutorial_processing.add(user_id)

        try:
            # ── فحص الـ cooldown
            remaining = TUTORIAL_COOLDOWN - (now - _tutorial_cooldowns.get(user_id, 0))
            if remaining > 0:
                mins = int(remaining // 60)
                secs = int(remaining % 60)
                if mins > 0:
                    wait_msg = f"{mins} دقيقة و{secs} ثانية" if secs else f"{mins} دقيقة"
                else:
                    wait_msg = f"{secs} ثانية"
                await callback.answer(
                    f"⏳ يمكنك إعادة الطلب بعد {wait_msg}",
                    show_alert=True,
                )
                return

            # ── سجّل الوقت فوراً ثم أجب على الضغطة
            _tutorial_cooldowns[user_id] = now
            await callback.answer("📹 جاري إرسال الفيديو إليك في الخاص…")

            caption = "🎬 هذه دليلك الكامل في البوت"

            # ── أرسل بـ file_id المخزّن إن وُجد (الأسرع)
            if _tutorial_file_id:
                try:
                    await bot.send_video(user_id, _tutorial_file_id, caption=caption)
                    return
                except Exception:
                    _tutorial_file_id = None  # انتهى file_id، أعد الرفع

            # ── أرسل الملف المحلي
            if os.path.isfile(_TUTORIAL_LOCAL) and os.path.getsize(_TUTORIAL_LOCAL) > 0:
                from aiogram.types import FSInputFile
                try:
                    msg = await bot.send_video(
                        user_id,
                        FSInputFile(_TUTORIAL_LOCAL),
                        caption=caption,
                        supports_streaming=True,
                    )
                    if msg.video:
                        _tutorial_file_id = msg.video.file_id
                except Exception:
                    await callback.answer(
                        "❌ تعذّر إرسال الفيديو. تأكد أنك بدأت محادثة مع البوت أولاً.",
                        show_alert=True,
                    )
            else:
                # احتياطي: أرسل الرابط
                try:
                    await bot.send_message(
                        user_id,
                        f"{caption}\n\n{_TUTORIAL_URL}",
                        disable_web_page_preview=False,
                    )
                except Exception:
                    pass

        finally:
            # ── أزل القفل دائماً حتى لو حدث خطأ
            _tutorial_processing.discard(user_id)

    @dp.callback_query(F.data == "help_commands")
    async def show_commands_help(callback: CallbackQuery):
        if callback.message is None or callback.from_user is None:
            await callback.answer()
            return
        if is_group_chat(callback.message.chat.id, callback.from_user.id):
            is_admin = await check_bot_admin(callback.message.chat.id)
            if not is_admin:
                await callback.answer("يجب رفع البوت مشرفاً في المجموعة أولاً", show_alert=True)
                return

        is_subscribed = await check_subscription(callback.from_user.id)
        if not is_subscribed:
            if isinstance(callback.message, Message):
                try:
                    await callback.message.edit_text(
                        f"{E.LOCK} اشترك في القناة لاستخدام البوت:\n{E.MEGAPHONE} {FORCE_CHANNEL}",
                        reply_markup=create_subscription_keyboard()
                    )
                except Exception:
                    pass
            await callback.answer()
            return

        text = (
            f"{E.NOTE} <b>الأوامر</b>\n\nاختر فئة لعرض أوامرها"
        )
        try:
            if isinstance(callback.message, Message):
                await callback.message.edit_text(text, reply_markup=_build_categories_keyboard(), parse_mode="HTML")
        except Exception as e:
            if "message is not modified" not in str(e):
                raise e
        await callback.answer()

    @dp.callback_query(F.data.startswith("cmd_cat_"))
    async def show_category_commands(callback: CallbackQuery):
        if callback.message is None or callback.data is None or callback.from_user is None:
            await callback.answer()
            return
        cat_key = callback.data.removeprefix("cmd_cat_")
        if cat_key not in COMMAND_CATEGORIES:
            await callback.answer("⚠️ فئة غير معروفة", show_alert=True)
            return
        text = _build_category_text(cat_key)
        try:
            if isinstance(callback.message, Message):
                await callback.message.edit_text(text, reply_markup=_build_category_keyboard(), parse_mode="HTML")
        except Exception as e:
            if "message is not modified" not in str(e):
                raise e
        await callback.answer()
