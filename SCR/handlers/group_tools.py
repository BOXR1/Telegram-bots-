"""
أدوات مفيدة للمجموعات:
  📖 آية قرآنية    📜 حديث    📿 أذكار الصباح/المساء
  🤲 دعاء          💡 معلومة   😂 نكتة
  🌟 حكمة          📌 مثل شعبي
  🗳️ تصويت تفاعلي  🧮 حاسبة سريعة
  🎲 زهر النرد     🎯 اختيار عشوائي  📚 كلمة اليوم
"""
import html
import re
import random
import logging
import ast
import operator as op

from aiogram import F, types
from SCR.utils.emojis import E
from aiogram.types import (
    InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
)

from SCR.data.group_content import (
    get_random_verse, get_random_hadith,
    get_random_morning_dhikr, get_random_evening_dhikr,
    get_random_joke, get_random_fact,
    get_random_hikma, get_random_dua, get_random_proverb,
)

log = logging.getLogger(__name__)

# ═══════════════════════════════════════════
# تخزين التصويتات في الذاكرة
# ═══════════════════════════════════════════
_polls: dict = {}


# ═══════════════════════════════════════════
# الكلمات المُشغِّلة — مع جميع الصيغ الإملائية
# ═══════════════════════════════════════════

# 📖 آية قرآنية — آية / اية / ايه / ايا / آيه / قرآن / قران
_VERSE_KW = re.compile(
    r"^(آية|اية|ايه|ايا|آيه|آية اليوم|اية اليوم|ايه اليوم|قرآن|قران|قرأن|اقرأني|اقرآني|اقراني|هات آية|هات اية)\s*$",
    re.I | re.UNICODE
)

# 📜 حديث نبوي — حديث / حاديث / احاديث
_HADITH_KW = re.compile(
    r"^(حديث|حاديث|احاديث|حديث نبوي|حديثنبوي|حديث شريف|حديثشريف|هات حديث|حديث اليوم)\s*$",
    re.I | re.UNICODE
)

# 🌅 أذكار الصباح — اذكار الصباح / ذكر صباح / صباحيات
_MORNING_KW = re.compile(
    r"^(أذكار الصباح|اذكار الصباح|اذكارالصباح|ذكر الصباح|ذكرالصباح|صباح الذكر|أذكار صباح|اذكار صباح|صباحيات|اذكار)\s*$",
    re.I | re.UNICODE
)

# 🌙 أذكار المساء — اذكار المساء / ذكر مساء / مسائيات
_EVENING_KW = re.compile(
    r"^(أذكار المساء|اذكار المساء|اذكارالمساء|ذكر المساء|ذكرالمساء|مساء الذكر|أذكار مساء|اذكار مساء|مسائيات)\s*$",
    re.I | re.UNICODE
)

# 😂 نكتة — نكتة / نكته / نكت / اضحكني
_JOKE_KW = re.compile(
    r"^(نكتة|نكته|نكت|اضحكني|ضحكني|هات نكتة|هات نكته|نكتة اليوم|نكته اليوم|ابهجني|فرحني|ضحك)\s*$",
    re.I | re.UNICODE
)

# 💡 معلومة — معلومة / معلومه / فائدة / حقيقة
_FACT_KW = re.compile(
    r"^(معلومة|معلومه|معلومات|حقيقة|حقيقه|حقائق|فائدة|فايدة|فوائد|علمني|اعلمني|هات معلومة|هات معلومه|معلومة اليوم)\s*$",
    re.I | re.UNICODE
)

# 🌟 حكمة — حكمة / حكمه / اقتباس / قول مأثور
_HIKMA_KW = re.compile(
    r"^(حكمة|حكمه|حكم|قول مأثور|قول ماثور|اقتباس|اقتباسات|حكمة اليوم|حكمه اليوم|هات حكمة|هات حكمه)\s*$",
    re.I | re.UNICODE
)

# 🤲 دعاء — دعاء / دعا / علمني دعاء
_DUA_KW = re.compile(
    r"^(دعاء|دعا|ادعية|أدعية|دعاء اليوم|دعا اليوم|علمني دعاء|هات دعاء|هات دعا)\s*$",
    re.I | re.UNICODE
)

# 📌 مثل شعبي — مثل / امثال / أمثال
_PROVERB_KW = re.compile(
    r"^(مثل|مثل شعبي|مثل عربي|أمثال|امثال|امثال شعبية|أمثال شعبية|هات مثل|مثل اليوم)\s*$",
    re.I | re.UNICODE
)

# 🧮 حاسبة — احسب / أحسب / حساب / = expr
_CALC_KW = re.compile(
    r"^(احسب|أحسب|حاسبة|حاسبه|حساب|كم يساوي|كم ناتج|=)\s+(.+)$",
    re.I | re.UNICODE
)

# 🎲 زهر النرد
_DICE_KW = re.compile(
    r"^(زهر|زهر النرد|رمي زهر|ارمي زهر|رمي الزهر|العب زهر|نرد|ارمي)\s*$",
    re.I | re.UNICODE
)

# 🎯 اختيار عشوائي — اختار / اختاروا / من يدفع
_PICK_KW = re.compile(
    r"^(اختار|اختاروا|اختر|اختيار|اختيار عشوائي|من يدفع|رح يدفع|من الضحية)\s*[:\s](.+)$",
    re.I | re.UNICODE | re.DOTALL
)

# 📚 كلمة اليوم
_WORD_KW = re.compile(
    r"^(كلمة اليوم|كلمه اليوم|كلمة|كلمه|علمني كلمة|علمني كلمه|هات كلمة|كلمة عربية)\s*$",
    re.I | re.UNICODE
)

# ── التصويت: يقبل الأسطر أو / أو | أو ، ──────────────────────────────────
_POLL_KW = re.compile(r"^تصويت[:\s]*(.+)$", re.I | re.DOTALL)


# ═══════════════════════════════════════════
# حاسبة آمنة
# ═══════════════════════════════════════════
_SAFE_OPS = {
    ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul,
    ast.Div: op.truediv, ast.Pow: op.pow, ast.Mod: op.mod,
    ast.UAdd: op.pos, ast.USub: op.neg,
}

def _safe_eval(expr: str) -> float:
    expr = (expr.replace("×", "*").replace("÷", "/")
               .replace("^", "**").replace("،", ".").replace(",", "."))
    if len(expr) > 100:
        raise ValueError("تعبير طويل جداً")
    return _eval_node(ast.parse(expr, mode="eval").body)

def _eval_node(node):
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)):
            return node.value
        raise ValueError("نوع غير مدعوم")
    if isinstance(node, ast.BinOp):
        fn = _SAFE_OPS.get(type(node.op))
        if not fn:
            raise ValueError("عملية غير مدعومة")
        l, r = _eval_node(node.left), _eval_node(node.right)
        if isinstance(node.op, ast.Div) and r == 0:
            raise ZeroDivisionError("لا يمكن القسمة على صفر 🚫")
        if isinstance(node.op, ast.Pow) and abs(r) > 100:
            raise ValueError("الأس كبير جداً")
        return fn(l, r)
    if isinstance(node, ast.UnaryOp):
        fn = _SAFE_OPS.get(type(node.op))
        if fn:
            return fn(_eval_node(node.operand))
    raise ValueError("تعبير غير صحيح")

def _fmt(n: float) -> str:
    if n == int(n) and abs(n) < 1e15:
        return str(int(n))
    return f"{n:,.10g}"


# ═══════════════════════════════════════════
# التصويت — بناء الرسائل والأزرار
# ═══════════════════════════════════════════
def _bar(pct: int) -> str:
    filled = pct // 10
    return "▓" * filled + "░" * (10 - filled)

def _poll_text(question: str, options: list, votes: dict) -> str:
    total = sum(len(v) for v in votes.values())
    lines = [f"{E.VOTE} <b>{html.escape(question)}</b>", ""]
    for i, opt in enumerate(options):
        count = len(votes.get(i, set()))
        pct   = int(count / total * 100) if total else 0
        lines.append(f"<b>{html.escape(opt)}</b>")
        lines.append(f"{_bar(pct)} {count} صوت ({pct}%)")
        lines.append("")
    lines.append(f"<i>{E.CHART} إجمالي الأصوات: {total} — انقر للتصويت</i>")
    return "\n".join(lines)

def _poll_kb(poll_key: str, options: list, votes: dict) -> InlineKeyboardMarkup:
    total = sum(len(v) for v in votes.values())
    rows  = []
    for i, opt in enumerate(options):
        count = len(votes.get(i, set()))
        pct   = int(count / total * 100) if total else 0
        rows.append([InlineKeyboardButton(
            text=f"{opt}  {count} ({'%d%%' % pct})",
            callback_data=f"poll_{poll_key}_{i}"
        )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _parse_poll(raw: str):
    """
    يحلّل نص التصويت ويرجع (سؤال، [خيارات])
    يقبل الفاصل: سطر جديد أو / أو | أو ،
    """
    parts = [p.strip() for p in re.split(r"[/|،\n]+", raw) if p.strip()]
    if len(parts) < 2:
        return None, None
    return parts[0], parts[1:6]


# ═══════════════════════════════════════════
# التسجيل الرئيسي
# ═══════════════════════════════════════════
def register_group_tools_handlers(dp, bot):

    EVERYWHERE = F.chat.type.in_({"group", "supergroup", "private"})

    # ── آية ──────────────────────────────────
    @dp.message(EVERYWHERE, F.text.regexp(_VERSE_KW))
    async def send_verse(msg: types.Message):
        v, s = get_random_verse()
        await msg.reply(
            f"{E.BOOK2} <b>آية كريمة</b>\n\n"
            f"<b>{v}</b>\n\n<i>— سورة {s}</i>\n\n"
            f"<blockquote>اللهم اجعل القرآن ربيع قلوبنا {E.HERB}</blockquote>",
            parse_mode="HTML"
        )

    # ── حديث ─────────────────────────────────
    @dp.message(EVERYWHERE, F.text.regexp(_HADITH_KW))
    async def send_hadith(msg: types.Message):
        h, s = get_random_hadith()
        await msg.reply(
            f"{E.SCROLL} <b>حديث نبوي شريف</b>\n\n"
            f"<b>{h}</b>\n\n<i>— {s}</i>\n\n"
            f"<blockquote>اللهم صلِّ وسلّم على نبينا محمد ﷺ 🤍</blockquote>",
            parse_mode="HTML"
        )

    # ── أذكار الصباح ─────────────────────────
    @dp.message(EVERYWHERE, F.text.regexp(_MORNING_KW))
    async def send_morning(msg: types.Message):
        d = get_random_morning_dhikr()
        await msg.reply(
            f"{E.SUNRISE} <b>ذكر من أذكار الصباح</b>\n\n"
            f"<b>{d}</b>\n\n"
            f"<i>{E.PIN} اللهم أصلح لنا شأننا كله 🌿</i>",
            parse_mode="HTML"
        )

    # ── أذكار المساء ─────────────────────────
    @dp.message(EVERYWHERE, F.text.regexp(_EVENING_KW))
    async def send_evening(msg: types.Message):
        d = get_random_evening_dhikr()
        await msg.reply(
            f"{E.MOON} <b>ذكر من أذكار المساء</b>\n\n"
            f"<b>{d}</b>\n\n"
            f"<i>{E.PIN} اللهم سلّمنا وسلّم ديننا {E.MOON}</i>",
            parse_mode="HTML"
        )

    # ── نكتة ─────────────────────────────────
    @dp.message(EVERYWHERE, F.text.regexp(_JOKE_KW))
    async def send_joke(msg: types.Message):
        t, b = get_random_joke()
        await msg.reply(
            f"{E.LAUGH} <b>{html.escape(t)}</b>\n\n"
            f"{html.escape(b)}\n\n"
            f"<i>أرسل «نكتة» لنكتة أخرى {E.LAUGH}</i>",
            parse_mode="HTML"
        )

    # ── معلومة ───────────────────────────────
    @dp.message(EVERYWHERE, F.text.regexp(_FACT_KW))
    async def send_fact(msg: types.Message):
        cat, f = get_random_fact()
        await msg.reply(
            f"{E.BULB} <b>معلومة — {html.escape(cat)}</b>\n\n"
            f"{html.escape(f)}\n\n"
            f"<i>أرسل «معلومة» للمزيد {E.BRAIN}</i>",
            parse_mode="HTML"
        )

    # ── حكمة ─────────────────────────────────
    @dp.message(EVERYWHERE, F.text.regexp(_HIKMA_KW))
    async def send_hikma(msg: types.Message):
        cat, text = get_random_hikma()
        await msg.reply(
            f"{E.STAR_GLOW} <b>حكمة — {html.escape(cat)}</b>\n\n"
            f"✦ <i>{html.escape(text)}</i> ✦\n\n"
            f"<i>أرسل «حكمة» لحكمة أخرى {E.BOOK2}</i>",
            parse_mode="HTML"
        )

    # ── دعاء ─────────────────────────────────
    @dp.message(EVERYWHERE, F.text.regexp(_DUA_KW))
    async def send_dua(msg: types.Message):
        cat, text = get_random_dua()
        await msg.reply(
            f"{E.PRAY} <b>{html.escape(cat)}</b>\n\n"
            f"<b>{html.escape(text)}</b>\n\n"
            f"<blockquote>اللهم تقبّل دعاءنا {E.HERB}</blockquote>",
            parse_mode="HTML"
        )

    # ── مثل شعبي ─────────────────────────────
    @dp.message(EVERYWHERE, F.text.regexp(_PROVERB_KW))
    async def send_proverb(msg: types.Message):
        origin, text = get_random_proverb()
        await msg.reply(
            f"{E.PIN} <b>مثل {html.escape(origin)}</b>\n\n"
            f"✦ <i>{html.escape(text)}</i> ✦\n\n"
            f"<i>أرسل «مثل» لمثل آخر {E.AMPHORA}</i>",
            parse_mode="HTML"
        )

    # ── حاسبة ────────────────────────────────
    @dp.message(EVERYWHERE, F.text.regexp(_CALC_KW))
    async def calculate(msg: types.Message):
        m = _CALC_KW.match(msg.text.strip())
        if not m:
            return
        expr = m.group(2).strip()
        try:
            result = _safe_eval(expr)
            await msg.reply(
                f"{E.CALC} <b>الحاسبة</b>\n\n"
                f"<code>{html.escape(expr)}</code>\n"
                f"<b>= {_fmt(result)}</b>",
                parse_mode="HTML"
            )
        except ZeroDivisionError as e:
            await msg.reply(f"{E.NO} <b>{e}</b>", parse_mode="HTML")
        except Exception:
            await msg.reply(
                f"{E.CROSS} <b>تعبير غير صحيح</b>\n\n"
                "<i>مثال: احسب 5 + 3 * 2\n"
                "يدعم: + - * / ^ %\n"
                "يمكن استخدام = بدلاً من «احسب»</i>",
                parse_mode="HTML"
            )

    # ── تصويت (إنشاء) ────────────────────────
    @dp.message(EVERYWHERE, F.text.regexp(_POLL_KW))
    async def create_poll(msg: types.Message):
        m = _POLL_KW.match(msg.text.strip())
        if not m:
            return
        raw = m.group(1).strip()

        question, options = _parse_poll(raw)
        if not question or not options:
            await msg.reply(
                f"{E.WARNING} <b>طريقة استخدام التصويت:</b>\n\n"
                "<b>الطريقة 1 — بالأسطر:</b>\n"
                "<code>تصويت ما أفضل وقت؟\n"
                "الصباح\n"
                "المساء\n"
                "الليل</code>\n\n"
                "<b>الطريقة 2 — بالشرطة:</b>\n"
                "<code>تصويت: سؤال / خيار1 / خيار2</code>",
                parse_mode="HTML"
            )
            return

        poll_key = f"{msg.chat.id}_{msg.message_id}"
        votes    = {i: set() for i in range(len(options))}
        _polls[poll_key] = {"q": question, "opts": options, "votes": votes}

        await msg.reply(
            _poll_text(question, options, votes),
            parse_mode="HTML",
            reply_markup=_poll_kb(poll_key, options, votes)
        )

    # ── تصويت (التسجيل بالضغط) ───────────────
    @dp.callback_query(F.data.startswith("poll_"))
    async def register_vote(cb: CallbackQuery):
        try:
            # poll_{chat_id}_{msg_id}_{opt_idx}
            parts    = cb.data.split("_")
            opt_idx  = int(parts[-1])
            poll_key = "_".join(parts[1:-1])
        except Exception:
            await cb.answer("⚠️ خطأ في التصويت")
            return

        poll = _polls.get(poll_key)
        if not poll:
            await cb.answer("⏰ انتهت صلاحية هذا التصويت", show_alert=True)
            return

        votes = poll["votes"]
        uid   = cb.from_user.id

        # إلغاء التصويت السابق
        prev = None
        for i, vs in votes.items():
            if uid in vs:
                prev = i
                vs.discard(uid)
                break

        if prev == opt_idx:
            await cb.answer("↩️ تم إلغاء تصويتك")
        else:
            votes[opt_idx].add(uid)
            await cb.answer(f"✅ صوّتت على: {poll['opts'][opt_idx]}")

        try:
            await cb.message.edit_text(
                _poll_text(poll["q"], poll["opts"], votes),
                parse_mode="HTML",
                reply_markup=_poll_kb(poll_key, poll["opts"], votes)
            )
        except Exception:
            pass

    # ── 🎲 زهر النرد ─────────────────────────
    _DICE_EMOJIS = ["⚀", "⚁", "⚂", "⚃", "⚄", "⚅"]
    _DICE_COMMENTS = [
        "حظك اليوم رقم {n} 🍀",
        "الزهر قال {n} — اقبلها بصدر رحب 😄",
        "رقم {n} هل هو الرقم اللي كنت تتمنى؟ 🎲",
        "{n} نقاط مش ناقص ومش زايد 😂",
        "الحظ حط عندك {n} اللعب تمام؟ 🎯",
    ]

    @dp.message(EVERYWHERE, F.text.regexp(_DICE_KW))
    async def roll_dice(msg: types.Message):
        n = random.randint(1, 6)
        emoji = _DICE_EMOJIS[n - 1]
        comment = random.choice(_DICE_COMMENTS).format(n=n)
        await msg.reply(
            f"{E.DICE} <b>رمي زهر النرد</b>\n\n"
            f"<b>{emoji}  النتيجة: {n}</b>\n\n"
            f"<i>{comment}</i>",
            parse_mode="HTML"
        )

    # ── 🎯 اختيار عشوائي ─────────────────────
    @dp.message(EVERYWHERE, F.text.regexp(_PICK_KW))
    async def random_pick(msg: types.Message):
        m = _PICK_KW.match(msg.text.strip())
        if not m:
            return
        raw = m.group(2).strip()
        choices = [c.strip() for c in re.split(r"[/|،,\n]+", raw) if c.strip()]
        if len(choices) < 2:
            await msg.reply(
                f"{E.WARNING} <b>أضف خيارين على الأقل</b>\n\n"
                "<i>مثال: اختار أحمد / سالم / محمد\n"
                "أو: اختار برغر | بيتزا | شاورما</i>",
                parse_mode="HTML"
            )
            return
        winner = random.choice(choices)
        await msg.reply(
            f"{E.TARGET} <b>الاختيار العشوائي</b>\n\n"
            f"{E.TROPHY} <b>الفائز هو: {html.escape(winner)}</b>\n\n"
            f"<i>من بين {len(choices)} خيارات — القرار نهائي {E.LAUGH}</i>",
            parse_mode="HTML"
        )

    # ── 📚 كلمة اليوم ────────────────────────
    _WORD_BANK = [
        ("الشَّغَف", "الحب الشديد والمبالغ فيه لشيء ما، حتى يُحرق القلب من شدته."),
        ("السَّكِينة", "الطمأنينة والهدوء الذي ينزل على القلب فيملؤه راحة."),
        ("الرُّؤيا", "ما يراه النائم في منامه من أحداث وصور."),
        ("الفَصَاحة", "جودة التعبير وسلامة اللغة ووضوح المعنى في الكلام."),
        ("الأُفُق", "الخط الوهمي الذي يلتقي عنده مرأى السماء بالأرض."),
        ("الوَلَه", "شدة الحزن أو الحب حتى يكاد يُذهب العقل."),
        ("الحَنِين", "الشوق الشديد إلى شيء أو مكان أو شخص غائب."),
        ("البَلاغة", "أداء المعنى الكامل بعبارة وافية مؤثرة مناسبة للمقام."),
        ("الإِلهام", "خاطر يقع في النفس يُسدّد صاحبه نحو الصواب."),
        ("العَزِيمة", "صدق الإرادة وقوة الهمة في الإقدام على الأمور."),
        ("الرِّفعة", "العلو في المكانة والشرف والمنزلة."),
        ("الطُّمأنِينة", "السكون والاستقرار وانتفاء القلق من النفس."),
        ("النَّقَاء", "الصفاء التام والخلو من الشوائب والأدران."),
        ("الوَفاء", "الوفاء بالعهد والثبات على المحبة والصداقة."),
        ("الإِبداع", "الخروج عن المألوف وإنتاج شيء جديد غير مسبوق."),
        ("الخُلُود", "البقاء الدائم وعدم الفناء."),
        ("النُّضج", "الاكتمال في الشخصية والتفكير والحكمة."),
        ("الأَمَل", "توقّع الخير وترقّبه مع العمل من أجل تحقيقه."),
        ("التَّسامح", "العفو عمّن أساء والتجاوز عن الزلات برحابة صدر."),
        ("الإِيثار", "تقديم مصلحة الآخرين على مصلحة النفس طوعاً."),
        ("الشَّجاعة", "الإقدام على الأمور الصعبة بلا خوف ولا تردد."),
        ("الحِكمة", "وضع الأشياء في مواضعها الصحيحة بعلم وتجربة."),
        ("الرَّجاء", "التطلع إلى ما هو محبوب مع العمل على نيله."),
        ("القناعة", "الرضا بما أعطى الله وعدم التطلع لما في أيدي الناس."),
        ("الصَّبر", "حبس النفس عن الجزع وتحمّل المكاره بثبات."),
    ]

    @dp.message(EVERYWHERE, F.text.regexp(_WORD_KW))
    async def word_of_day(msg: types.Message):
        word, meaning = random.choice(_WORD_BANK)
        await msg.reply(
            f"{E.BOOK} <b>كلمة اليوم</b>\n\n"
            f"{E.NUMBERS2} <b>{word}</b>\n\n"
            f"{E.BOOK2} <i>{html.escape(meaning)}</i>\n\n"
            f"<blockquote>أرسل «كلمة اليوم» لكلمة أخرى {E.SPARKLE}</blockquote>",
            parse_mode="HTML"
        )
