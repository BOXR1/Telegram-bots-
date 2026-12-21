"""
لعبة «معركة الكيميائيين» ⚗️🧪
لعبة 1ضد1 في المجموعات تعتمد على مزج جرعات سرّية كل دور.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
import uuid

from aiogram import Router, types, F
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message,
)

from SCR.config import FORCE_CHANNEL
from SCR.games.common import (
    check_subscription, create_subscription_keyboard, create_user_mention,
    get_bot, is_group_chat, update_game_stats, send_subscription_required,
)
from SCR.utils.emojis import E

from SCR.games.alchemy.data import (
    ATTACK_REACTIONS, BURN_TICK_QUOTES, DEFEAT_QUOTES, DRAW_QUOTES,
    FAILED_RECIPE, HEAL_REACTIONS, INGREDIENTS, LEGENDARY,
    LEGENDARY_DROP_EVERY, LOBBY_SECONDS, MAX_HP, OPENING_QUOTES,
    POISON_TICK_QUOTES, REFLECT_REACTIONS, SHIELD_REACTIONS,
    START_AMOUNTS, START_HP, TIMEOUT_QUOTES, TURN_QUOTES,
    TURN_SECONDS, VICTORY_QUOTES, attack_tier, find_recipe, hp_bar,
    ingredients_display, legendary_effect, pick, random_legendary_key,
)

logger = logging.getLogger(__name__)
router = Router()

# الجلسات النشطة: chat_id -> game state
_alchemy_games: dict[int, dict] = {}
# اختيارات اللاعبين السرّية في الدور الحالي:
# state["picks"][user_id] = {"ings": [k1, k2], "ready": bool}


# ════════════════════════════════════════════════════════════
#  بناء الجلسة
# ════════════════════════════════════════════════════════════

def _new_player_state(user_id: int, name: str) -> dict:
    return {
        "id": user_id,
        "name": name,
        "hp": START_HP,
        "ings": dict(START_AMOUNTS),
        "legendaries": [],            # مفاتيح المكوّنات الأسطورية المتوفّرة
        "poison": [],                 # [(per_turn, turns_left), …]
        "burn":   [],
        "delayed": [],                # [(turns_left, dmg)]
        "summon": [],                 # [(turns_left, dmg)]
        "shield_next": False,         # درع لجولة قادمة
        "reflect_next": False,
        "boost_next": 1,              # مضاعف ضرر/شفاء للجرعة القادمة
        "stunned": False,             # مشلول هذا الدور
        "blind_until_round": 0,       # لا يرى نتيجة الجولة الحالية
        "last_recipe_name": "—",
        "history": [],
    }


def _new_game(chat_id: int, p1_id: int, p1_name: str, message_id: int) -> dict:
    return {
        "chat_id": chat_id,
        "message_id": message_id,
        "phase": "lobby",            # lobby | playing | finished
        "round": 1,
        "p1": _new_player_state(p1_id, p1_name),
        "p2": None,
        "picks": {},                  # user_id -> {"ings": [...], "ready": bool, "msg_id": int}
        "lobby_task": None,
        "turn_task": None,
        "rewind_snapshot": None,      # نسخة للحال السابقة (لرمل الزمن)
        "log": [],                    # آخر سطور الجولة
        "created_at": time.time(),
    }


# ════════════════════════════════════════════════════════════
#  واجهات النصوص واللوحات
# ════════════════════════════════════════════════════════════

def _lobby_text(p1_name: str) -> str:
    quote = pick(OPENING_QUOTES)
    return (
        f"⚗️ <b>معركة الكيميائيين</b> 🧪\n"
        f"━━━━━━━━━━━━━━━\n"
        f"🧙 <b>الكيميائي الأول:</b> {p1_name}\n"
        f"⏳ في انتظار خصم جريء…\n\n"
        f"{quote}\n\n"
        f"💡 <i>هذه ليست معركة سيوف… بل معركة عقولٍ تمزج الموت في قنّينة.</i>"
    )


def _lobby_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⚗️ ادخل المختبر وتحدّى", callback_data="alc_join", style="primary")],
        [InlineKeyboardButton(text="❌ إلغاء", callback_data="alc_cancel_lobby", style="danger")],
    ])


def _player_block(p: dict, opponent_blind: bool = False) -> str:
    if opponent_blind:
        return (
            f"<b>{p['name']}</b>\n"
            f"❓ <i>غارقٌ في ضباب البخار…</i>\n"
            f"   🌫🌫🌫🌫🌫🌫🌫🌫🌫🌫"
        )
    statuses = []
    if p["poison"]:
        statuses.append(f"☠️ سمّ×{sum(t for _,t in p['poison'])}")
    if p["burn"]:
        statuses.append(f"🔥 لعنة×{sum(t for _,t in p['burn'])}")
    if p["delayed"]:
        statuses.append(f"⏳ مؤجّل×{len(p['delayed'])}")
    if p["summon"]:
        statuses.append(f"💀 شبح×{len(p['summon'])}")
    if p["shield_next"]:
        statuses.append("🛡 درع جاهز")
    if p["reflect_next"]:
        statuses.append("🪞 مرآة")
    if p["boost_next"] > 1:
        statuses.append(f"🌟 مضاعف ×{p['boost_next']}")
    if p["stunned"]:
        statuses.append("🌌 مشلول")

    legend = ""
    if p["legendaries"]:
        legend_icons = [LEGENDARY[k]["emoji"] for k in p["legendaries"]]
        legend = "\n   🏵 أسطوري: " + " ".join(legend_icons)

    return (
        f"<b>{p['name']}</b>  —  ❤️ <code>{p['hp']:>3}</code>/{MAX_HP}\n"
        f"   {hp_bar(p['hp'])}\n"
        f"   {ingredients_display(p['ings'])}{legend}"
        + (f"\n   {' • '.join(statuses)}" if statuses else "")
    )


def _board_text(g: dict, banner: str = "") -> str:
    p1, p2 = g["p1"], g["p2"]
    log_lines = "\n".join(g["log"][-6:]) if g["log"] else "🔮 المختبر هادئ… الجولة الأولى توشك أن تبدأ."
    quote = pick(TURN_QUOTES)

    return (
        f"⚗️ <b>معركة الكيميائيين</b>  •  جولة <b>{g['round']}</b>\n"
        f"━━━━━━━━━━━━━━━\n"
        f"{_player_block(p1)}\n\n"
        f"{_player_block(p2)}\n"
        f"━━━━━━━━━━━━━━━\n"
        + (f"\n{banner}\n\n" if banner else "\n")
        + f"📜 <b>سجل المعركة:</b>\n{log_lines}\n\n"
        f"<i>{quote}</i>\n\n"
        f"⏱ كل لاعب يختار <b>مكوّنين سرّاً</b> خلال <b>{TURN_SECONDS}</b> ثانية."
    )


def _turn_kb(g: dict) -> InlineKeyboardMarkup:
    rows = [[
        InlineKeyboardButton(
            text=f"🧪 افتح مختبري ({g['p1']['name'][:10]})",
            callback_data=f"alc_open_{g['p1']['id']}", style="primary")
    ], [
        InlineKeyboardButton(
            text=f"🧪 افتح مختبري ({g['p2']['name'][:10]})",
            callback_data=f"alc_open_{g['p2']['id']}", style="primary")
    ], [
        InlineKeyboardButton(text="📖 دليل الوصفات", callback_data="alc_help", style="primary"),
    ]]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _lab_text(g: dict, p: dict) -> str:
    picks = g["picks"].get(p["id"], {}).get("ings", [])
    picked_disp = " + ".join(INGREDIENTS[k]["emoji"] for k in picks) if picks else "—"

    legend_disp = ""
    if p["legendaries"]:
        legend_disp = "\n\n🏵 <b>مكوّنات أسطورية متوفّرة:</b>\n" + "\n".join(
            f"   {LEGENDARY[k]['emoji']} <b>{LEGENDARY[k]['name']}</b> — <i>{LEGENDARY[k]['desc']}</i>"
            for k in p["legendaries"]
        )

    return (
        f"⚗️ <b>مختبر {p['name']}</b>\n"
        f"━━━━━━━━━━━━━━━\n"
        f"❤️ <b>الحياة:</b> {p['hp']}/{MAX_HP}  {hp_bar(p['hp'])}\n\n"
        f"🧪 <b>مكوّناتك:</b>\n"
        + "\n".join(
            f"   {INGREDIENTS[k]['emoji']} <b>{INGREDIENTS[k]['name']}</b>  ×{p['ings'].get(k, 0)}"
            for k in INGREDIENTS
        )
        + legend_disp
        + f"\n\n🔮 <b>اختيارك الحالي:</b> {picked_disp}\n\n"
        f"<i>اضغط على المكوّنات لتختار اثنين، ثم «مزج».</i>"
    )


def _lab_kb(g: dict, p: dict) -> InlineKeyboardMarkup:
    picks = g["picks"].get(p["id"], {}).get("ings", [])
    rows = []

    base_row = []
    for k, info in INGREDIENTS.items():
        n = p["ings"].get(k, 0)
        chosen_count = picks.count(k)
        avail = n - chosen_count
        label = f"{info['emoji']} ×{avail}"
        if chosen_count:
            label = f"✅{info['emoji']}({chosen_count})"
        if avail <= 0 and chosen_count == 0:
            label = f"🚫{info['emoji']}"
        base_row.append(InlineKeyboardButton(
            text=label,
            callback_data=f"alc_pick_{p['id']}_{k}", style="primary"))
        if len(base_row) == 5:
            rows.append(base_row)
            base_row = []
    if base_row:
        rows.append(base_row)

    if p["legendaries"]:
        legend_row = []
        for k in p["legendaries"]:
            info = LEGENDARY[k]
            legend_row.append(InlineKeyboardButton(
                text=f"{info['emoji']} {info['name'][:8]}",
                callback_data=f"alc_legend_{p['id']}_{k}", style="primary"))
            if len(legend_row) == 2:
                rows.append(legend_row)
                legend_row = []
        if legend_row:
            rows.append(legend_row)

    rows.append([
        InlineKeyboardButton(text="♻️ امسح", callback_data=f"alc_clear_{p['id']}", style="primary"),
        InlineKeyboardButton(text="⚗️ مزج", callback_data=f"alc_mix_{p['id']}", style="primary"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _help_text() -> str:
    lines = [
        "📖 <b>دليل الكيميائيّ السريع</b>",
        "━━━━━━━━━━━━━━━",
        "",
        "🎯 <b>هدفك:</b> تخفيض حياة الخصم لـ 0 قبل أن يفعل بك ذلك.",
        "",
        "🧪 <b>كيف تلعب:</b>",
        "  1. اضغط «افتح مختبري» في الخاص.",
        "  2. اختر مكوّنين سرّاً، ثم «مزج».",
        "  3. عند جهوز اللاعبين، تنكشف الجرعتان معاً.",
        "",
        "📚 <b>أمثلة وصفات:</b>",
        "  🔥+🔥 = انفجار مزدوج (38 ضرر)",
        "  🔥+🦴 = قنبلة محرقة (50 ضرر)",
        "  💧+🌿 = إكسير الحياة (شفاء 40)",
        "  🦴+🌿 = شفاء أسطوري (60)",
        "  🔥+💧 = ضباب الخصم لا يرى",
        "  👻+👻 = انعكاس الضرر يرتدّ",
        "  🦴+💧 = درع جليدي يلغي الضربة",
        "  👻+🌿 = سمّ بطيء (35 بعد دورين)",
        "  🦴+🦴 = انفجار عظام (55، يجرحك 18)",
        "  🔥+🌿 = حريق + يحرق مكوّناً للخصم",
        "  🦴+👻 = هيكل ملعون يضرب لاحقاً",
        "  👻+💧 = مرآة تكشف وصفة خصمك",
        "",
        "🏵 <b>مكوّنات أسطورية:</b>",
        "  تظهر عشوائياً كل بضع جولات. استخدمها لقلب الموازين",
        "",
        "💡 <b>نصيحة:</b> راقب مكوّنات خصمك المتبقية… تنبّأ بحركته",
    ]
    return "\n".join(lines)


# ════════════════════════════════════════════════════════════
#  أمر البدء
# ════════════════════════════════════════════════════════════

async def alchemy_command(message: Message):
    chat_id = message.chat.id
    user = message.from_user

    if not is_group_chat(chat_id, user.id):
        await message.reply("🧪 لعبة «معركة الكيميائيين» تُلعب داخل المجموعات فقط")
        return

    if not await check_subscription(user.id):
        await message.reply(
            f"{E.LOCK} يجب الاشتراك في القناة الإجبارية أولاً\n"
            f"{E.MEGAPHONE} {FORCE_CHANNEL}",
            reply_markup=create_subscription_keyboard(),
        )
        return

    if chat_id in _alchemy_games:
        await message.reply("⚗️ يوجد معركة جارية بالفعل في هذه المجموعة انتظر انتهاءها.")
        return

    sent = await message.answer(
        _lobby_text(create_user_mention(user.first_name, user.id)),
        reply_markup=_lobby_kb(),
        parse_mode="HTML",
    )

    g = _new_game(chat_id, user.id, user.first_name or "كيميائي", sent.message_id)
    _alchemy_games[chat_id] = g
    g["lobby_task"] = asyncio.create_task(_lobby_timeout(chat_id))

    try:
        from SCR.services.vs_image import send_lobby_image
        player_mention = create_user_mention(user.first_name, user.id)
        await send_lobby_image(
            get_bot(), chat_id, user.id, user.first_name or "كيميائي",
            caption=f"⚗️ <b>{player_mention} ينتظر خصماً في المختبر...</b>",
        )
    except Exception:
        pass


async def _lobby_timeout(chat_id: int):
    await asyncio.sleep(LOBBY_SECONDS)
    g = _alchemy_games.get(chat_id)
    if not g or g["phase"] != "lobby":
        return
    bot = get_bot()
    try:
        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=g["message_id"],
            text="⏰ انتهى الانتظار… لم ينضمّ خصم. المختبر مغلق.",
            reply_markup=None,
            parse_mode="HTML",
        )
    except Exception:
        pass
    _alchemy_games.pop(chat_id, None)


# ════════════════════════════════════════════════════════════
#  معالج الانضمام وبدء المعركة
# ════════════════════════════════════════════════════════════

@router.callback_query(F.data == "alc_join")
async def cb_join(callback: CallbackQuery):
    chat_id = callback.message.chat.id
    g = _alchemy_games.get(chat_id)
    if not g or g["phase"] != "lobby":
        await callback.answer("⚠️ المعركة لم تعد متاحة", show_alert=True)
        return
    if callback.from_user.id == g["p1"]["id"]:
        await callback.answer("⚗️ لا تستطيع تحدّي نفسك يا كيميائي", show_alert=True)
        return
    if not await check_subscription(callback.from_user.id):
        await send_subscription_required(callback)
        return

    g["p2"] = _new_player_state(callback.from_user.id, callback.from_user.first_name or "كيميائي")
    g["phase"] = "playing"
    if g["lobby_task"]:
        g["lobby_task"].cancel()
    await callback.answer("⚗️ دخلتَ المختبر استعدّ للمعركة")

    try:
        await callback.message.delete()
    except Exception:
        pass

    bot = get_bot()
    try:
        from SCR.services.vs_image import send_vs_image
        p1_name = g["p1"]["name"]
        p2_name = g["p2"]["name"]
        p1_mention = create_user_mention(p1_name, g["p1"]["id"])
        p2_mention = create_user_mention(p2_name, g["p2"]["id"])
        await send_vs_image(
            bot, chat_id,
            g["p1"]["id"], p1_name,
            g["p2"]["id"], p2_name,
            caption=f"⚗️ <b>بدأت معركة الكيميائيين</b>\n{p1_mention} ضد {p2_mention}",
        )
    except Exception:
        pass

    # أرسل رسالة نصية جديدة للوحة وحدّث message_id (اللوبي القديم محذوف)
    try:
        board_msg = await bot.send_message(
            chat_id=chat_id,
            text="⚗️ جاري تحضير اللوحة…",
            parse_mode="HTML",
        )
        g["message_id"] = board_msg.message_id
    except Exception:
        pass

    await _start_round(chat_id)


@router.callback_query(F.data == "alc_cancel_lobby")
async def cb_cancel_lobby(callback: CallbackQuery):
    chat_id = callback.message.chat.id
    g = _alchemy_games.get(chat_id)
    if not g or g["phase"] != "lobby":
        await callback.answer("⚠️ لا توجد لعبة في الانتظار", show_alert=True)
        return
    if callback.from_user.id != g["p1"]["id"]:
        await callback.answer("⛔ فقط منشئ المعركة يستطيع الإلغاء", show_alert=True)
        return
    if g["lobby_task"]:
        g["lobby_task"].cancel()
    _alchemy_games.pop(chat_id, None)
    try:
        try:
            await callback.message.delete()
        except Exception:
            pass
        await callback.bot.send_message(
            chat_id=chat_id,
            text="❌ تم إلغاء المعركة.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_alchemy", style="primary")],
                [InlineKeyboardButton(text="🏠 القائمة", callback_data="main_menu", style="danger")]
            ])
        )
    except Exception:
        pass
    await callback.answer("تم الإلغاء")


@router.callback_query(F.data == "alc_help")
async def cb_help(callback: CallbackQuery):
    await callback.answer()
    try:
        await callback.bot.send_message(
            callback.from_user.id, _help_text(), parse_mode="HTML"
        )
        await callback.answer("📩 أرسلت الدليل لك في الخاص", show_alert=False)
    except Exception:
        await callback.answer(
            "⚠️ افتح محادثة خاصة مع البوت أولاً\nاضغط /start في الخاص.",
            show_alert=True,
        )


# ════════════════════════════════════════════════════════════
#  بدء جولة وعرض اللوحة
# ════════════════════════════════════════════════════════════

async def _start_round(chat_id: int, banner: str = ""):
    g = _alchemy_games.get(chat_id)
    if not g:
        return

    # تطبيق التأثيرات الزمنية في بداية الجولة
    apply_log: list[str] = []
    _tick_dot_effects(g["p1"], apply_log)
    _tick_dot_effects(g["p2"], apply_log)
    if apply_log:
        g["log"].extend(apply_log)

    # فحص نهاية فوري
    if g["p1"]["hp"] <= 0 or g["p2"]["hp"] <= 0:
        await _finish_game(chat_id, banner=banner)
        return

    # فرصة المكوّن الأسطوري
    if g["round"] > 1 and (g["round"] - 1) % LEGENDARY_DROP_EVERY == 0:
        for p in (g["p1"], g["p2"]):
            if len(p["legendaries"]) < 2 and random.random() < 0.65:
                lk = random_legendary_key()
                p["legendaries"].append(lk)
                g["log"].append(
                    f"🏵 <b>{p['name']}</b> حصل على مكوّن أسطوري: "
                    f"{LEGENDARY[lk]['emoji']} <b>{LEGENDARY[lk]['name']}</b>"
                )

    g["picks"] = {}
    bot = get_bot()
    try:
        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=g["message_id"],
            text=_board_text(g, banner=banner),
            reply_markup=_turn_kb(g),
            parse_mode="HTML",
        )
    except Exception as e:
        logger.debug(f"alchemy board edit error: {e}")

    if g["turn_task"]:
        g["turn_task"].cancel()
    g["turn_task"] = asyncio.create_task(_turn_timeout(chat_id))


async def _turn_timeout(chat_id: int):
    await asyncio.sleep(TURN_SECONDS)
    g = _alchemy_games.get(chat_id)
    if not g or g["phase"] != "playing":
        return
    # من لم يختر يخسر 18 ضرر تلقائياً ويُجبر على «وصفة فاشلة»
    forced = []
    for pkey in ("p1", "p2"):
        p = g[pkey]
        if p["stunned"]:
            continue
        pick_data = g["picks"].get(p["id"])
        if not pick_data or len(pick_data.get("ings", [])) < 2:
            p["hp"] = max(0, p["hp"] - 18)
            forced.append(p["name"])
            g["picks"][p["id"]] = {"ings": ["__timeout__", "__timeout__"], "ready": True}

    if forced:
        g["log"].append(f"⏰ <b>{', '.join(forced)}</b> — {pick(TIMEOUT_QUOTES)}")
    await _resolve_round(chat_id)


# ════════════════════════════════════════════════════════════
#  فتح المختبر في الخاص
# ════════════════════════════════════════════════════════════

@router.callback_query(F.data.startswith("alc_open_"))
async def cb_open_lab(callback: CallbackQuery):
    user_id = int(callback.data[len("alc_open_"):])
    if callback.from_user.id != user_id:
        await callback.answer("⚗️ هذا المختبر ليس لك", show_alert=True)
        return

    chat_id = callback.message.chat.id
    g = _alchemy_games.get(chat_id)
    if not g or g["phase"] != "playing":
        await callback.answer("⚠️ المعركة لم تعد متاحة", show_alert=True)
        return

    p = _player_by_id(g, user_id)
    if not p:
        await callback.answer("⚠️ أنت لست في هذه المعركة", show_alert=True)
        return

    if p["stunned"]:
        await callback.answer("🌌 أنت مشلول هذا الدور بسبب حجر العدم", show_alert=True)
        return

    g["picks"].setdefault(user_id, {"ings": [], "ready": False, "msg_id": None})

    try:
        sent = await callback.bot.send_message(
            user_id,
            _lab_text(g, p),
            reply_markup=_lab_kb(g, p),
            parse_mode="HTML",
        )
        g["picks"][user_id]["msg_id"] = sent.message_id
        await callback.answer("📩 افتح الخاص لاختيار مكوّناتك")
    except Exception:
        await callback.answer(
            "⚠️ افتح محادثة خاصة مع البوت أولاً (اضغط /start في الخاص).",
            show_alert=True,
        )


# ════════════════════════════════════════════════════════════
#  اختيار/مسح المكوّنات
# ════════════════════════════════════════════════════════════

def _player_by_id(g: dict, user_id: int) -> dict | None:
    if g["p1"] and g["p1"]["id"] == user_id:
        return g["p1"]
    if g["p2"] and g["p2"]["id"] == user_id:
        return g["p2"]
    return None


def _find_game_by_user(user_id: int) -> dict | None:
    for g in _alchemy_games.values():
        if g.get("phase") == "playing" and (
            (g["p1"] and g["p1"]["id"] == user_id)
            or (g["p2"] and g["p2"]["id"] == user_id)
        ):
            return g
    return None


@router.callback_query(F.data.startswith("alc_pick_"))
async def cb_pick(callback: CallbackQuery):
    parts = callback.data.split("_", 3)
    # alc_pick_<uid>_<key>
    user_id = int(parts[2])
    ing_key = parts[3]
    if callback.from_user.id != user_id:
        await callback.answer("⚗️ ليس مختبرك", show_alert=True)
        return
    g = _find_game_by_user(user_id)
    if not g:
        await callback.answer("⚠️ المعركة انتهت", show_alert=True)
        return
    p = _player_by_id(g, user_id)
    pick_data = g["picks"].setdefault(user_id, {"ings": [], "ready": False, "msg_id": callback.message.message_id})
    if pick_data.get("ready"):
        await callback.answer("✅ اختيارك مؤكّد بالفعل", show_alert=True)
        return

    current = pick_data["ings"]
    if len(current) >= 2:
        await callback.answer("⚠️ اخترت اثنين بالفعل، اضغط «مزج» أو «امسح».", show_alert=True)
        return
    if p["ings"].get(ing_key, 0) <= current.count(ing_key):
        await callback.answer("🚫 لا يوجد كمية كافية من هذا المكوّن", show_alert=True)
        return
    current.append(ing_key)
    await callback.answer(f"{INGREDIENTS[ing_key]['emoji']} أُضيف")
    try:
        await callback.message.edit_text(
            _lab_text(g, p), reply_markup=_lab_kb(g, p), parse_mode="HTML"
        )
    except Exception:
        pass


@router.callback_query(F.data.startswith("alc_clear_"))
async def cb_clear(callback: CallbackQuery):
    user_id = int(callback.data[len("alc_clear_"):])
    if callback.from_user.id != user_id:
        await callback.answer("⚗️ ليس مختبرك", show_alert=True)
        return
    g = _find_game_by_user(user_id)
    if not g:
        await callback.answer("⚠️ المعركة انتهت", show_alert=True)
        return
    p = _player_by_id(g, user_id)
    pick_data = g["picks"].setdefault(user_id, {"ings": [], "ready": False, "msg_id": callback.message.message_id})
    if pick_data.get("ready"):
        await callback.answer("✅ اختيارك مؤكّد بالفعل", show_alert=True)
        return
    pick_data["ings"] = []
    await callback.answer("♻️ تم المسح")
    try:
        await callback.message.edit_text(
            _lab_text(g, p), reply_markup=_lab_kb(g, p), parse_mode="HTML"
        )
    except Exception:
        pass


@router.callback_query(F.data.startswith("alc_legend_"))
async def cb_use_legendary(callback: CallbackQuery):
    parts = callback.data.split("_", 3)
    user_id = int(parts[2])
    legend_key = parts[3]
    if callback.from_user.id != user_id:
        await callback.answer("⚗️ ليس مختبرك", show_alert=True)
        return
    g = _find_game_by_user(user_id)
    if not g:
        await callback.answer("⚠️ المعركة انتهت", show_alert=True)
        return
    p = _player_by_id(g, user_id)
    if legend_key not in p["legendaries"]:
        await callback.answer("⚠️ لا تملك هذا المكوّن", show_alert=True)
        return
    pick_data = g["picks"].setdefault(user_id, {"ings": [], "ready": False, "msg_id": callback.message.message_id})
    if pick_data.get("ready"):
        await callback.answer("✅ اختيارك مؤكّد بالفعل", show_alert=True)
        return

    pick_data["ings"] = [f"__legend__:{legend_key}"]
    pick_data["ready"] = True
    p["legendaries"].remove(legend_key)
    await callback.answer(f"{LEGENDARY[legend_key]['emoji']} استدعيت {LEGENDARY[legend_key]['name']}", show_alert=True)
    try:
        await callback.message.edit_text(
            f"🏵 <b>استدعيتَ:</b> {LEGENDARY[legend_key]['emoji']} <b>{LEGENDARY[legend_key]['name']}</b>\n\n"
            f"<i>{LEGENDARY[legend_key]['desc']}</i>\n\n"
            f"⏳ في انتظار خصمك…",
            reply_markup=None, parse_mode="HTML",
        )
    except Exception:
        pass
    await _maybe_resolve(g)


@router.callback_query(F.data.startswith("alc_mix_"))
async def cb_mix(callback: CallbackQuery):
    user_id = int(callback.data[len("alc_mix_"):])
    if callback.from_user.id != user_id:
        await callback.answer("⚗️ ليس مختبرك", show_alert=True)
        return
    g = _find_game_by_user(user_id)
    if not g:
        await callback.answer("⚠️ المعركة انتهت", show_alert=True)
        return
    p = _player_by_id(g, user_id)
    pick_data = g["picks"].setdefault(user_id, {"ings": [], "ready": False, "msg_id": callback.message.message_id})
    if pick_data.get("ready"):
        await callback.answer("✅ مؤكّد بالفعل", show_alert=True)
        return
    if len(pick_data["ings"]) != 2:
        await callback.answer("⚠️ اختر مكوّنين قبل المزج", show_alert=True)
        return

    pick_data["ready"] = True
    await callback.answer("⚗️ تأكّدت انتظر خصمك…", show_alert=False)
    try:
        await callback.message.edit_text(
            f"🔮 <b>وصفتك السرّية:</b> "
            + " + ".join(INGREDIENTS[k]['emoji'] for k in pick_data["ings"])
            + f"\n\n⏳ في انتظار خصمك ليؤكّد جرعته…",
            reply_markup=None, parse_mode="HTML",
        )
    except Exception:
        pass
    await _maybe_resolve(g)


async def _maybe_resolve(g: dict):
    p1, p2 = g["p1"], g["p2"]
    p1_ready = p1["stunned"] or g["picks"].get(p1["id"], {}).get("ready")
    p2_ready = p2["stunned"] or g["picks"].get(p2["id"], {}).get("ready")
    if p1_ready and p2_ready:
        await _resolve_round(g["chat_id"])


# ════════════════════════════════════════════════════════════
#  حلّ الجولة
# ════════════════════════════════════════════════════════════

async def _resolve_round(chat_id: int):
    g = _alchemy_games.get(chat_id)
    if not g or g["phase"] != "playing":
        return
    if g["turn_task"]:
        g["turn_task"].cancel()

    p1, p2 = g["p1"], g["p2"]
    a1 = _build_action(g, p1)
    a2 = _build_action(g, p2)

    g["log"].append(f"━━ 🌀 <b>جولة {g['round']}</b> ━━")

    # تحديد ضرر فعلي مع الدروع/الانعكاسات
    net1, net2 = _apply_actions(g, p1, a1, p2, a2)

    # تطبيق التأثيرات على المكوّنات (حرق مكوّن، شفاء، تأخير، استدعاء، إلخ)
    _post_effects(g, p1, a1, p2)
    _post_effects(g, p2, a2, p1)

    # سرد النتائج
    _narrate(g, p1, a1, net1)
    _narrate(g, p2, a2, net2)

    # تحديث آخر وصفة
    p1["last_recipe_name"] = a1.get("name", "—")
    p2["last_recipe_name"] = a2.get("name", "—")

    # إعادة تعيين الإسكات
    p1["stunned"] = False
    p2["stunned"] = False

    g["round"] += 1
    g["picks"] = {}

    # نهاية اللعبة؟
    if p1["hp"] <= 0 or p2["hp"] <= 0:
        await _finish_game(chat_id)
        return

    await _start_round(chat_id)


def _consume_ings(p: dict, ings: list[str]):
    for k in ings:
        if k in INGREDIENTS and p["ings"].get(k, 0) > 0:
            p["ings"][k] -= 1


def _build_action(g: dict, p: dict) -> dict:
    """يحوّل اختيار اللاعب إلى dict تأثير جاهز (يستهلك المكوّنات)."""
    pdata = g["picks"].get(p["id"], {})
    ings = pdata.get("ings", [])
    if p["stunned"] or not ings:
        return {"name": "خامل", "emoji": "💤", "skip": True, "narration": ["💤 لم يتحرّك"]}

    if len(ings) == 1 and isinstance(ings[0], str) and ings[0].startswith("__legend__:"):
        legend_key = ings[0].split(":", 1)[1]
        eff = legendary_effect(legend_key)
        eff["legendary"] = legend_key
        return eff

    if ings == ["__timeout__", "__timeout__"]:
        return {"name": "تأخير", "emoji": "⏰", "skip": True, "self_dmg": 0,
                "narration": ["⏰ تأخّر اللاعب وفاتته الجولة"]}

    a, b = ings[0], ings[1]
    _consume_ings(p, [a, b])
    eff = dict(find_recipe(a, b))
    eff["used_ings"] = (a, b)

    # تطبيق المضاعف من نجمة السماء
    if p["boost_next"] > 1:
        for fld in ("damage", "heal", "self_dmg"):
            if fld in eff:
                eff[fld] = int(eff[fld] * p["boost_next"])
        eff["boosted"] = p["boost_next"]
        p["boost_next"] = 1

    return eff


def _apply_actions(g: dict, p1: dict, a1: dict, p2: dict, a2: dict) -> tuple[int, int]:
    """يُطبّق الأضرار/الشفاء/الدروع/الانعكاس بشكل متزامن. يُرجع صافي الضرر على كل لاعب."""
    # تأثيرات «التحضير» التي لا تُلحق ضرراً بل تُجهّز اللاعب
    if a1.get("rewind"):
        if g["rewind_snapshot"]:
            _restore_snapshot(g, g["rewind_snapshot"])
        a1["__noop_after_rewind"] = True
    if a2.get("rewind"):
        if g["rewind_snapshot"]:
            _restore_snapshot(g, g["rewind_snapshot"])
        a2["__noop_after_rewind"] = True

    # حفظ نسخة بعد إعادة الزمن (إن وُجدت)
    g["rewind_snapshot"] = _snapshot(g)

    # شفاء وتأثيرات ذاتية
    for p, a in ((p1, a1), (p2, a2)):
        if a.get("heal"):
            p["hp"] = min(MAX_HP, p["hp"] + a["heal"])
        if a.get("self_dmg"):
            p["hp"] = max(0, p["hp"] - a["self_dmg"])
        if a.get("shield"):
            p["shield_next"] = True
        if a.get("reflect"):
            p["reflect_next"] = True
        if a.get("boost_next"):
            p["boost_next"] = a["boost_next"]
        if a.get("antidote"):
            p["poison"].clear()
            p["burn"].clear()
        if a.get("stun"):
            # سيُطبَّق على الخصم في الجولة القادمة
            other = p2 if p is p1 else p1
            other["stunned"] = True

    # ضرر متبادل
    raw1to2 = a1.get("damage", 0)
    raw2to1 = a2.get("damage", 0)
    if a1.get("legendary") == "dragon":
        raw1to2 = a1.get("damage", 0)
    if a2.get("legendary") == "dragon":
        raw2to1 = a2.get("damage", 0)

    net1 = 0  # ضرر يصل p1
    net2 = 0  # ضرر يصل p2

    # الانعكاس على p2: يُحوّل ضرر p1 لـ p1
    if p2.get("reflect_next") and raw1to2 > 0:
        net1 += int(raw1to2 * 1.0)
        raw1to2 = 0
    if p1.get("reflect_next") and raw2to1 > 0:
        net2 += int(raw2to1 * 1.0)
        raw2to1 = 0

    # الدرع
    if p2.get("shield_next") and raw1to2 > 0:
        raw1to2 = 0
    if p1.get("shield_next") and raw2to1 > 0:
        raw2to1 = 0

    net2 += raw1to2
    net1 += raw2to1

    p1["hp"] = max(0, p1["hp"] - net1)
    p2["hp"] = max(0, p2["hp"] - net2)

    # استهلاك الدروع/الانعكاسات
    p1["shield_next"] = False
    p2["shield_next"] = False
    p1["reflect_next"] = False
    p2["reflect_next"] = False

    return net1, net2


def _post_effects(g: dict, attacker: dict, action: dict, defender: dict):
    """يُضيف تأثيرات زمنية (سمّ، استدعاء، حرق مكوّن، كشف، إلخ)."""
    if action.get("poison"):
        per_turn, turns = action["poison"]
        defender["poison"].append((per_turn, turns))
    if action.get("delayed"):
        turns_after, dmg = action["delayed"]
        defender["delayed"].append((turns_after, dmg))
    if action.get("summon"):
        turns_after, dmg = action["summon"]
        defender["summon"].append((turns_after, dmg))
    if action.get("burn_ing"):
        # يحرق مكوّناً عشوائياً عند الخصم
        avail = [k for k, n in defender["ings"].items() if n > 0]
        if avail:
            target = random.choice(avail)
            defender["ings"][target] = max(0, defender["ings"][target] - 1)
            g["log"].append(
                f"🔥 احترق مكوّن {INGREDIENTS[target]['emoji']} من جعبة <b>{defender['name']}</b>"
            )
    if action.get("blind"):
        defender["blind_until_round"] = g["round"]
    if action.get("reveal"):
        g["log"].append(
            f"🪞 <b>{attacker['name']}</b> اكتشف وصفة الخصم: <i>{defender['last_recipe_name']}</i>"
        )


def _tick_dot_effects(p: dict, log: list[str]):
    """يطبّق تأثيرات الدورة الواحدة (سمّ، حرق، مؤجّل، شبح) ويُنقصها."""
    if p["poison"]:
        total = sum(d for d, _ in p["poison"])
        p["hp"] = max(0, p["hp"] - total)
        log.append(f"☠️ سمّ ينهش <b>{p['name']}</b> (-{total}). {pick(POISON_TICK_QUOTES)}")
        p["poison"] = [(d, t - 1) for d, t in p["poison"] if t - 1 > 0]
    if p["burn"]:
        total = sum(d for d, _ in p["burn"])
        p["hp"] = max(0, p["hp"] - total)
        log.append(f"🔥 لعنة تأكل <b>{p['name']}</b> (-{total}). {pick(BURN_TICK_QUOTES)}")
        p["burn"] = [(d, t - 1) for d, t in p["burn"] if t - 1 > 0]
    if p["delayed"]:
        new = []
        for turns_after, dmg in p["delayed"]:
            if turns_after <= 1:
                p["hp"] = max(0, p["hp"] - dmg)
                log.append(f"⏳ السمّ المؤجّل انفجر في <b>{p['name']}</b> (-{dmg})")
            else:
                new.append((turns_after - 1, dmg))
        p["delayed"] = new
    if p["summon"]:
        new = []
        for turns_after, dmg in p["summon"]:
            if turns_after <= 1:
                p["hp"] = max(0, p["hp"] - dmg)
                log.append(f"💀 الشبح انقضّ على <b>{p['name']}</b> (-{dmg})")
            else:
                new.append((turns_after - 1, dmg))
        p["summon"] = new


def _narrate(g: dict, actor: dict, action: dict, net_dmg_to_target: int):
    if action.get("skip"):
        text = action.get("narration", [f"💤 {actor['name']} لم يتحرّك."])[0]
        g["log"].append(text)
        return

    used = action.get("used_ings")
    if used:
        ings_disp = " + ".join(INGREDIENTS[k]["emoji"] for k in used)
    elif action.get("legendary"):
        lk = action["legendary"]
        ings_disp = LEGENDARY[lk]["emoji"]
    else:
        ings_disp = ""

    name = action.get("name", "وصفة")
    emoji = action.get("emoji", "⚗️")
    nar = pick(action.get("narration", []))
    boost_str = ""
    if action.get("boosted"):
        boost_str = " <b>(×{})</b>".format(action["boosted"])

    parts = [
        f"⚗️ <b>{actor['name']}</b> مزج {ings_disp} → {emoji} <b>{name}</b>{boost_str}",
        f"   {nar}",
    ]

    if action.get("damage") and not action.get("epic"):
        tier = attack_tier(action["damage"])
        parts.append(f"   {pick(ATTACK_REACTIONS[tier])}")
    if action.get("heal"):
        parts.append(f"   {pick(HEAL_REACTIONS)}  (+{action['heal']})")
    if action.get("shield"):
        parts.append(f"   {pick(SHIELD_REACTIONS)}")
    if action.get("reflect"):
        parts.append(f"   {pick(REFLECT_REACTIONS)}")
    if action.get("self_dmg"):
        parts.append(f"   💢 خسر <b>{action['self_dmg']}</b> من نفسه")

    g["log"].append("\n".join(parts))


def _snapshot(g: dict) -> dict:
    import copy
    return {
        "p1": copy.deepcopy(g["p1"]),
        "p2": copy.deepcopy(g["p2"]),
        "round": g["round"],
    }


def _restore_snapshot(g: dict, snap: dict):
    g["p1"] = snap["p1"]
    g["p2"] = snap["p2"]
    g["round"] = snap["round"]
    g["log"].append("⏳ <b>الزمن انعكس</b> الواقع عاد للحظة سابقة")


# ════════════════════════════════════════════════════════════
#  نهاية المعركة
# ════════════════════════════════════════════════════════════

async def _finish_game(chat_id: int, banner: str = ""):
    g = _alchemy_games.get(chat_id)
    if not g:
        return
    g["phase"] = "finished"
    if g["turn_task"]:
        g["turn_task"].cancel()

    p1, p2 = g["p1"], g["p2"]
    p1_alive = p1["hp"] > 0
    p2_alive = p2["hp"] > 0

    if p1_alive and not p2_alive:
        winner, loser = p1, p2
    elif p2_alive and not p1_alive:
        winner, loser = p2, p1
    else:
        winner = loser = None

    bot = get_bot()

    if winner:
        winner_mention = create_user_mention(winner["name"], winner["id"])
        loser_mention = create_user_mention(loser["name"], loser["id"])
        result_text = (
            f"🏆 <b>انتهت المعركة</b>\n"
            f"━━━━━━━━━━━━━━━\n"
            f"👑 <b>الفائز:</b> {winner_mention} (❤️ {winner['hp']}/{MAX_HP})\n"
            f"💀 <b>الخاسر:</b> {loser_mention}\n\n"
            f"{pick(VICTORY_QUOTES)}\n"
            f"<i>{pick(DEFEAT_QUOTES)}</i>\n\n"
            f"📜 <b>آخر اللحظات:</b>\n"
            + "\n".join(g["log"][-5:])
        )
        try:
            await update_game_stats(winner["id"], chat_id, "alchemy", won=True)
            await update_game_stats(loser["id"], chat_id, "alchemy", won=False)
        except Exception as e:
            logger.debug(f"alchemy stats error: {e}")
    else:
        p1_mention = create_user_mention(p1["name"], p1["id"])
        p2_mention = create_user_mention(p2["name"], p2["id"])
        result_text = (
            f"⚖️ <b>تعادل ملحميّ</b>\n"
            f"━━━━━━━━━━━━━━━\n"
            f"{p1_mention} و {p2_mention} سقطا معاً في نفس اللحظة\n\n"
            f"{pick(DRAW_QUOTES)}\n\n"
            f"📜 <b>آخر اللحظات:</b>\n"
            + "\n".join(g["log"][-5:])
        )
        try:
            await update_game_stats(p1["id"], chat_id, "alchemy", won=False)
            await update_game_stats(p2["id"], chat_id, "alchemy", won=False)
        except Exception:
            pass

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔁 معركة جديدة", callback_data="alc_new", style="primary")],
        [InlineKeyboardButton(text="🏠 القائمة الرئيسية", callback_data="main_menu", style="danger")],
    ])

    # احذف رسالة اللوحة القديمة ثم أرسل رسالة النتائج الجديدة
    try:
        await bot.delete_message(chat_id=chat_id, message_id=g["message_id"])
    except Exception:
        pass

    try:
        from SCR.games.common import send_game_result_with_gif
        await send_game_result_with_gif(
            chat_id=chat_id,
            result_text=result_text,
            is_winner=winner is not None,
            keyboard=kb,
            player1_id=p1["id"],
            player2_id=p2["id"],
        )
    except Exception:
        try:
            await bot.send_message(
                chat_id=chat_id,
                text=result_text,
                reply_markup=kb,
                parse_mode="HTML",
            )
        except Exception:
            pass

    _alchemy_games.pop(chat_id, None)


@router.callback_query(F.data == "alc_new")
async def cb_new(callback: CallbackQuery):
    chat_id = callback.message.chat.id
    if chat_id in _alchemy_games:
        await callback.answer("⚗️ يوجد معركة جارية", show_alert=True)
        return
    # نُنشئ بطاقة جديدة باسم الضاغط
    user = callback.from_user
    if not await check_subscription(user.id):
        await send_subscription_required(callback)
        return

    await callback.answer("⚗️ يبدأ مختبر جديد")
    sent = await callback.message.answer(
        _lobby_text(create_user_mention(user.first_name, user.id)),
        reply_markup=_lobby_kb(),
        parse_mode="HTML",
    )
    g = _new_game(chat_id, user.id, user.first_name or "كيميائي", sent.message_id)
    _alchemy_games[chat_id] = g
    g["lobby_task"] = asyncio.create_task(_lobby_timeout(chat_id))


# ════════════════════════════════════════════════════════════
#  تسجيل الراوتر
# ════════════════════════════════════════════════════════════

@router.callback_query(F.data == "game_alchemy")
async def alchemy_button(callback: CallbackQuery):
    """زر «الكيمياء» من القائمة الرئيسية."""
    class _MsgProxy:
        def __init__(self, cb):
            self.chat = cb.message.chat
            self.from_user = cb.from_user
            self.answer = cb.message.answer
            self.reply = cb.message.answer

    try:
        await callback.answer()
    except Exception:
        pass
    await alchemy_command(_MsgProxy(callback))


def register(dp):
    dp.include_router(router)
