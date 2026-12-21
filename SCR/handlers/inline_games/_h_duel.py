"""معالجات لعبة المبارزة (اختيار سلاح + حركات قتال) للوضع الإنلاين."""

import html
import logging
import random

from aiogram import F
from aiogram.types import CallbackQuery

from SCR.utils.emojis import E
from SCR.handlers.inline_games._state import inline_active_games
from SCR.handlers.inline_games._helpers_common import _started_keyboard
from SCR.handlers.inline_games._helpers_duel import (
    _DW, _duel_hp_bar,
    _duel_weapon_kb, _duel_fight_kb,
    _duel_weapon_select_text, _duel_fight_text, _duel_calc_attack,
)

logger = logging.getLogger(__name__)


def register(dp, bot):
    @dp.callback_query(F.data.startswith("idw_"))
    async def inline_duel_weapon(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        parts = callback.data.split("_")
        if len(parts) < 4:
            await callback.answer()
            return
        wcode   = parts[-1]
        room_id = "_".join(parts[1:-1])

        game = inline_active_games.get(room_id)
        if not game or game["game_type"] != "duel":
            await callback.answer("⚠️ اللعبة انتهت", show_alert=True)
            return
        if game["phase"] != "weapon_selection":
            await callback.answer(f"⚔️ اللعبة بدأت بالفعل", show_alert=False)
            return

        uid = callback.from_user.id
        if uid not in (game["p1_id"], game["p2_id"]):
            await callback.answer("🚫 أنت لست لاعباً في هذه المباراة", show_alert=True)
            return

        is_p1 = uid == game["p1_id"]
        key = "p1_weapon" if is_p1 else "p2_weapon"

        if game[key]:
            await callback.answer(f"✅ اخترت سلاحك بالفعل", show_alert=False)
            return

        if wcode not in _DW:
            await callback.answer("سلاح غير صالح", show_alert=True)
            return

        game[key] = wcode
        wname = _DW[wcode][1]
        await callback.answer(f"✅ اخترت {_DW[wcode][0]} {wname}", show_alert=False)

        imid = game["imid"]
        p1_name, p2_name = game["p1_name"], game["p2_name"]

        if game["p1_weapon"] and game["p2_weapon"]:
            game["phase"] = "fighting"
            game["current_turn"] = game["p1_id"]
            try:
                await bot.edit_message_text(
                    inline_message_id=imid,
                    text=_duel_fight_text(p1_name, p2_name, game, f"{E.SWORD} بدأت المعركة دور اللاعب الأول"),
                    reply_markup=_duel_fight_kb(room_id),
                    parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"duel fight start error: {e}")
        else:
            try:
                await bot.edit_message_text(
                    inline_message_id=imid,
                    text=_duel_weapon_select_text(p1_name, p2_name, game),
                    reply_markup=_duel_weapon_kb(room_id),
                    parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"duel weapon select update error: {e}")

    @dp.callback_query(F.data.startswith("ida_"))
    async def inline_duel_action(callback: CallbackQuery):
        if callback.from_user is None:
            await callback.answer()
            return
        parts = callback.data.split("_")
        if len(parts) < 4:
            await callback.answer()
            return
        action  = parts[-1]
        room_id = "_".join(parts[1:-1])

        game = inline_active_games.get(room_id)
        if not game or game["game_type"] != "duel":
            await callback.answer("⚠️ اللعبة انتهت", show_alert=True)
            return
        if game.get("phase") != "fighting":
            await callback.answer(f"⏳ انتظر بدء المعركة", show_alert=True)
            return

        uid = callback.from_user.id
        if uid not in (game["p1_id"], game["p2_id"]):
            await callback.answer("🚫 أنت لست لاعباً", show_alert=True)
            return
        if uid != game["current_turn"]:
            await callback.answer(f"⏳ ليس دورك", show_alert=True)
            return

        is_p1 = uid == game["p1_id"]
        atk_key     = "p1_weapon" if is_p1 else "p2_weapon"
        atk_hp_key  = "p1_hp" if is_p1 else "p2_hp"
        def_hp_key  = "p2_hp" if is_p1 else "p1_hp"
        def_def_key = "p2_defending" if is_p1 else "p1_defending"
        atk_def_key = "p1_defending" if is_p1 else "p2_defending"
        atk_name = html.escape((game["p1_name"] if is_p1 else game["p2_name"]) or "لاعب")
        def_name = html.escape((game["p2_name"] if is_p1 else game["p1_name"]) or "لاعب")
        imid = game["imid"]
        log = ""

        if action == "at":
            dmg, extra, crit, dbl, self_heal = _duel_calc_attack(game[atk_key])
            if game[def_def_key]:
                dmg = dmg // 2
                extra = extra // 2
                game[def_def_key] = False
            game[def_hp_key] = max(0, game[def_hp_key] - dmg - extra)
            if self_heal:
                game[atk_hp_key] = min(100, game[atk_hp_key] + self_heal)

            emoji = _DW[game[atk_key]][0]
            log = f"{emoji} <b>{atk_name}</b> ضرب <b>{def_name}</b>"
            if crit:
                log += f" {E.EXPLOSION} ضربة حرجة"
            log += f" (-{dmg + extra} {E.LOVE})"
            if dbl:
                log += f" [ضربة مزدوجة]"
            if self_heal:
                log += f" [تعافى +{self_heal} {E.LOVE}]"
            await callback.answer(f"⚔️ ضربت {def_name}", show_alert=False)

        elif action == "df":
            game[atk_def_key] = True
            log = f"{E.SHIELD} <b>{atk_name}</b> يتخذ وضع الدفاع"
            await callback.answer(f"🛡️ تحصّنت", show_alert=False)

        elif action == "hl":
            heal = random.randint(15, 25)
            game[atk_hp_key] = min(100, game[atk_hp_key] + heal)
            log = f"💉 <b>{atk_name}</b> تعافى (+{heal} {E.LOVE})"
            await callback.answer(f"💉 تعافيت +{heal}", show_alert=False)

        game["current_turn"] = game["p2_id"] if is_p1 else game["p1_id"]
        game["last_log"] = log

        p1_name, p2_name = game["p1_name"], game["p2_name"]

        if game["p1_hp"] <= 0 or game["p2_hp"] <= 0:
            p1_id, p2_id = game["p1_id"], game["p2_id"]
            winner_id = p1_id if game["p2_hp"] <= 0 else p2_id
            loser_id  = p2_id if game["p2_hp"] <= 0 else p1_id
            winner = p1_name if game["p2_hp"] <= 0 else p2_name
            loser  = p2_name if game["p2_hp"] <= 0 else p1_name
            w1 = _DW.get(game["p1_weapon"], (f"{E.SWORD}",))[0]
            w2 = _DW.get(game["p2_weapon"], (f"{E.SWORD}",))[0]
            p1m = f'<a href="tg://user?id={p1_id}">{html.escape(p1_name or "لاعب")}</a>'
            p2m = f'<a href="tg://user?id={p2_id}">{html.escape(p2_name or "لاعب")}</a>'
            wm  = f'<a href="tg://user?id={winner_id}">{html.escape(winner or "لاعب")}</a>'
            result_text = (
                f"{E.SWORD} <b>انتهت المبارزة</b>\n"
                f"{w1} {p1m}\n"
                f"{_duel_hp_bar(game['p1_hp'])}\n\n"
                f"{w2} {p2m}\n"
                f"{_duel_hp_bar(game['p2_hp'])}\n\n"
                f"{log}\n\n"
                f"{E.TROPHY} الفائز: {wm}"
            )
            inline_active_games.pop(room_id, None)
            try:
                await bot.edit_message_text(
                    inline_message_id=imid, text=result_text,
                    reply_markup=_started_keyboard(), parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"duel finish error: {e}")
        else:
            try:
                await bot.edit_message_text(
                    inline_message_id=imid,
                    text=_duel_fight_text(p1_name, p2_name, game, log),
                    reply_markup=_duel_fight_kb(room_id),
                    parse_mode="HTML",
                )
            except Exception as e:
                logger.debug(f"duel action update error: {e}")
