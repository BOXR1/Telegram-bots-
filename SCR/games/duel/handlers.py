"""
معالجات لعبة المبارزة - منفصلة للتنظيم
"""

import logging
from aiogram import types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from .game import DuelPhase
from SCR.utils.emojis import E
from SCR.utils.helpers import create_user_mention


def create_duel_help_text():
    """نص المساعدة للعبة المبارزة"""
    return (
        "⚔️ المبارزة\n\n"
        "لعبة قتال جماعية مثيرة\n"
        "• يقوم لاعب بإنشاء المبارزة\n"
        "• لاعب آخر ينضم إليها\n"
        "• كل لاعب يختار سلاحه\n"
        "• القتال بالتناوب:\n"
        "  ⚔️ ضرب = يهاجم الخصم\n"
        "  🛡️ صد = يقلل الضرر القادم 50%\n"
        "  💉 تعافي = يرجع طاقة 15-25\n"
        "• لديك 30 ثانية لكل دور\n"
        "• الفائز من يبقى حياً\n\n"
        "💡 الأسلحة المتاحة (متوازنة):\n\n"
        "⚔️ سيف الفارس (18-24 ضرر)\n"
        "  • 25% فرصة ضربة حرجة\n\n"
        "🗡️ خنجر الظل (14-19 ضرر)\n"
        "  • 25% فرصة هجوم مضاعف\n\n"
        "🪄 عصا السحر (16-22 ضرر)\n"
        "  • علاج ذاتي 30% من الضرر\n\n"
        "🪓 فأس المحارب (20-26 ضرر)\n"
        "  • بطيء - الخصم يدافع تلقائياً 40%\n\n"
        "🏹 قوس الصياد (15-20 ضرر)\n"
        "  • 30% فرصة ضربة حرجة\n\n"
        "🔨 مطرقة الرعد (22-28 ضرر)\n"
        "  • بطيء - الخصم يدافع تلقائياً 35%\n\n"
        "🗿 رمح القتال (17-23 ضرر)\n"
        "  • 20% ضربة حرجة + 15% هجوم مضاعف\n\n"
        "📌 للبدء:\n"
        "- اكتب: مبارزة\n"
        "- أو اضغط على: المبارزة من القائمة\n"
        "- يجب أن تكون في مجموعة"
    )


def get_duel_text(room):
    """الحصول على نص المبارزة الحالي بتنسيق أنيق"""
    import random
    quotes = [
        "⚔️ 'الشجاعة ليست غياب الخوف، بل مواجهته.'",
        "🛡️ 'أفضل دفاع هو الهجوم الجيد.'",
        "🗡️ 'النصر لمن يصمد للنهاية.'",
        "✨ 'كن كالماء في ليونته، وكالصخر في صلابته.'",
        "🔥 'لا يهم كم أنت بطيء، ما يهم هو ألا تتوقف.'"
    ]
    quote = random.choice(quotes)

    if room.phase == DuelPhase.WAITING:
        creator_mention = create_user_mention(room.creator.first_name, room.creator.user_id)
        return (
            f"⚔️ <b>لعبة المبارزة</b>\n\n"
            f"{E.PERSON} {creator_mention} <b>يريد القتال</b>\n"
            f"💖 الطاقة: <code>{room.creator.hp}/{room.creator.max_hp}</code>\n"
            f"{room.creator.weapon.emoji} السلاح: <i>{room.creator.weapon.name}</i>\n\n"
            f"{E.PEOPLE} <b>في انتظار منافس شجاع للانضمام...</b>\n\n"
            f"<blockquote>{quote}</blockquote>"
        )
    
    elif room.phase == DuelPhase.WEAPON_SELECTION:
        creator_mention = create_user_mention(room.creator.first_name, room.creator.user_id)
        opponent_mention = create_user_mention(room.opponent.first_name, room.opponent.user_id)
        
        p1_selected = "✅" if room.weapons_selected["player1"] else "⏳"
        p2_selected = "✅" if room.weapons_selected["player2"] else "⏳"
        
        return (
            f"⚔️ <b>المبارزة - تجهيز العتاد</b>\n\n"
            f"🧔 {creator_mention}: {p1_selected}\n"
            f"   ┗ {room.creator.weapon.emoji} <i>{room.creator.weapon.name}</i>\n\n"
            f"{E.HANDSHAKE} {opponent_mention}: {p2_selected}\n"
            f"   ┗ {room.opponent.weapon.emoji} <i>{room.opponent.weapon.name}</i>\n\n"
            f"{E.BULB} <b>استعدوا كل مقاتل يختار سلاحه المفضل...</b>\n\n"
            f"<blockquote>{quote}</blockquote>"
        )
    
    elif room.phase == DuelPhase.FIGHTING:
        creator_mention = create_user_mention(room.creator.first_name, room.creator.user_id)
        opponent_mention = create_user_mention(room.opponent.first_name, room.opponent.user_id)
        
        current_player = room.creator if room.current_turn == room.creator.user_id else room.opponent
        current_mention = create_user_mention(current_player.first_name, current_player.user_id)
        
        text = f"⚔️ <b>المبارزة - الجولة {room.turn_number}</b>\n\n"
        
        text += f"{E.PERSON} {creator_mention}\n"
        text += f"┗ {room.creator.get_hp_bar()}\n"
        if room.creator.is_defending: text += "   🛡️ <i>متأهب للدفاع</i>\n"
        text += "\n"
        
        text += f"{E.PERSON} {opponent_mention}\n"
        text += f"┗ {room.opponent.get_hp_bar()}\n"
        if room.opponent.is_defending: text += "   🛡️ <i>متأهب للدفاع</i>\n"
        text += "\n"
        
        text += f"▶️ دور المقاتل: {current_mention}\n"
        text += f"⏱️ المتبقي: <code>30 ثانية</code>\n\n"
        
        if room.battle_log:
            text += "📜 <b>أحداث المعركة:</b>\n"
            for log in room.battle_log[-3:]:
                text += f" {E.ZAP} {log}\n"
        
        text += f"\n<blockquote>{quote}</blockquote>"
        return text
    
    elif room.phase == DuelPhase.FINISHED:
        winner = room.get_winner()
        if not winner:
            return "⚔️ <b>انتهت المبارزة بانسحاب أحد الطرفين</b>"
        
        loser = room.creator if winner.user_id == room.opponent.user_id else room.opponent
        winner_mention = create_user_mention(winner.first_name, winner.user_id)
        loser_mention = create_user_mention(loser.first_name, loser.user_id)
        
        text = f"🏁 <b>انتهت الملحمة</b>\n\n"
        text += f"{E.TROPHY} <b>المنتصر:</b> {winner_mention}\n"
        text += f"┗ {winner.get_hp_bar()}\n\n"
        text += f"💀 <b>سقط في القتال:</b> {loser_mention}\n"
        text += f"┗ {E.LOVE} الصحة: <code>0/{loser.max_hp}</code>\n\n"
        
        text += f"{E.CHART} <b>ملخص النزاع:</b>\n"
        text += f" ⚔️ هجمات الفائز: <code>{winner.attacks_count}</code>\n"
        text += f" {E.EXPLOSION} ضرر الفائز: <code>{winner.total_damage_dealt}</code>\n\n"
        
        text += f"{E.PARTY} <b>تحية إجلال للمقاتل {winner_mention}</b>\n"
        text += f"<blockquote>'المجد لا يأتي إلا لمن يجرؤ على القتال.'</blockquote>"
        
        try:
            from SCR.games.common import get_bot
            bot = get_bot()
            async def _react():
                try:
                    await bot.set_message_reaction(chat_id=room.chat_id, message_id=room.message_id, reaction=[types.ReactionTypeEmoji(emoji="🎉")])
                except Exception:
                    pass
            from SCR.core.bg_tasks import bg_task
            bg_task(_react())
        except Exception as e:
            logging.error(f"خطأ في التفاعل: {e}")
        return text
    
    return "❌ <b>عذراً، حدث اضطراب في ساحة المعركة</b>"


def create_duel_waiting_keyboard(room_id, creator_id: int):
    """لوحة انتظار اللاعب الثاني"""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⚔️ انضم للمبارزة", callback_data=f"duel_join_{room_id}", style="primary")]
    ])


def create_weapon_selection_keyboard(player_id: int = None):
    """لوحة اختيار السلاح - 3 أزرار في كل صف"""
    back_callback = f"main_menu_{player_id}" if player_id else "main_menu"
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="⚔️ سيف", callback_data="duel_weapon_sword", style="primary"),
            InlineKeyboardButton(text="🗡️ خنجر", callback_data="duel_weapon_dagger", style="primary"),
            InlineKeyboardButton(text="🪄 عصا", callback_data="duel_weapon_magic_staff", style="primary")
        ],
        [
            InlineKeyboardButton(text="🪓 فأس", callback_data="duel_weapon_axe", style="primary"),
            InlineKeyboardButton(text="🏹 قوس", callback_data="duel_weapon_bow", style="primary"),
            InlineKeyboardButton(text="🔨 مطرقة", callback_data="duel_weapon_hammer", style="primary")
        ],
        [
            InlineKeyboardButton(text="🗿 رمح", callback_data="duel_weapon_spear", style="primary")
        ]
    ])


def create_battle_keyboard(room, player_id: int = None):
    """لوحة القتال - تظهر الأزرار للجميع ولكن تعمل فقط للاعب صاحب الدور"""
    room_id = room.room_id
    back_id = player_id if player_id else room.creator.user_id
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="⚔️ ضرب", callback_data=f"duel_action_{room_id}_attack", style="primary"),
            InlineKeyboardButton(text="🛡️ صد", callback_data=f"duel_action_{room_id}_defend", style="primary")
        ],
        [
            InlineKeyboardButton(text="💉 تعافي", callback_data=f"duel_action_{room_id}_heal", style="primary")
        ]
    ])


def create_finished_keyboard(is_ai_match: bool = False):
    """لوحة نهاية المبارزة"""
    new_game_button = "play_vs_bot_duel" if is_ai_match else "game_duel"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data=new_game_button, style="primary")],
        [InlineKeyboardButton(text="🏠 القائمة", callback_data="main_menu", style="danger")]
    ])
