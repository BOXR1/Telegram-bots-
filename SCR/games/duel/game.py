"""
لعبة المبارزة (Duel Game) - نظام قتال متطور بين لاعبين
يستخدم أحدث تقنيات البرمجة مع asyncio و type hints
"""

import asyncio
import random
import time
from typing import Dict, Optional, Tuple, List, Union
from dataclasses import dataclass
from enum import Enum
import logging

from aiogram import Router, types, F
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext
from SCR.games.common import (
    get_bot, get_bot_username, check_subscription, check_bot_admin, is_group_chat,
    create_user_mention, create_subscription_keyboard,
    check_private_chat_access, send_private_block_required, cleanup_user_sessions,
    send_game_result_with_gif, safe_edit_message, safe_edit_msg_obj
)
from SCR.config import FORCE_CHANNEL
from SCR.database import update_game_stats
from SCR.games.matchmaking_manager import matchmaking_manager, Match
from SCR.utils.emojis import E
from SCR.utils.helpers import get_game_name_arabic


router = Router()

async def duel_command(event: Union[types.Message, types.CallbackQuery], state: FSMContext, user_id: int = None):
    """معالج أمر المبارزة بالنص أو الكولباك"""
    is_callback = isinstance(event, types.CallbackQuery)
    message = event.message if is_callback else event
    user = event.from_user

    actual_user_id = user_id or user.id

    # تنظيف جلسات اللاعب السابقة
    await cleanup_user_sessions(actual_user_id, message.chat.id)

    # التحقق من إمكانية الوصول للخاص (للمجموعات فقط)
    if is_group_chat(message.chat.id, actual_user_id):
        if not await check_private_chat_access(actual_user_id, message.chat.id):
            user_mention = create_user_mention(user.first_name, actual_user_id)
            await send_private_block_required(message, user_mention)
            return

    if is_group_chat(message.chat.id, user.id):
        is_admin = await check_bot_admin(message.chat.id)
        if not is_admin:
            if is_callback:
                await event.answer("يجب رفع البوت مشرفاً في المجموعة أولاً", show_alert=True)
            else:
                await message.answer("يجب رفع البوت مشرفاً في المجموعة أولاً")
            return
    
    is_subscribed = await check_subscription(user.id)
    if not is_subscribed:
        user_mention = create_user_mention(user.first_name, user.id)
        text = (f"{E.LOCK} {user_mention}\n\n"
                f"اشترك في القناة لاستخدام البوت:\n"
                f"{E.MEGAPHONE} {FORCE_CHANNEL}\n\n"
                f"ثم اضغط «تحقق من الاشتراك»")
        if is_callback:
            try:
                await message.edit_text(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
            except Exception:
                pass
            await event.answer()
        else:
            await message.answer(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
        return

    # إلغاء أي غرف انتظار قديمة لنفس اللاعب في المبارزة
    rooms_to_del = []
    for rid, r in duel_manager.rooms.items():
        if r.creator.user_id == user.id and r.opponent is None:
            rooms_to_del.append(rid)
    for rid in rooms_to_del:
        duel_manager.remove_room(rid)
    
    # هنا يتم استدعاء منطق بدء اللعبة (مثلاً عرض قائمة اختيار الوضع)
    await start_duel_game(event, state)



AI_SUPPORTED_GAMES = ["duel", "tictactoe", "rps", "mahabis"]


def create_multiplayer_game_message(game_name):
    return (
        f"{E.SWORD} <b>{game_name}</b>\n\n"
        f""
        f""
        f"{E.N1} أضف البوت إلى مجموعة مع أصدقائك\n"
        f"{E.N2} اجعله مشرفاً في المجموعة\n"
        f"{E.N3} ابدأ التحدي والمبارزة\n\n"
        f"<blockquote>'الشجاعة ليست في عدم الشعور بالخوف، بل في التغلب عليه.'</blockquote>"
    )


async def create_add_to_group_keyboard(player_id: int):
    bot_username = await get_bot_username()
    add_to_group_url = f"https://t.me/{bot_username}?startgroup=true"
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ أضف البوت إلى مجموعتك", url=add_to_group_url, style="primary")],
        [InlineKeyboardButton(text="🔙 العودة للقائمة", callback_data=f"main_menu_{player_id}", style="danger")]
    ])
    return keyboard


def create_game_mode_menu(game_type: str):
    """قائمة اختيار وضع اللعب (بوت أو لاعبين)"""
    buttons = []
    
    if game_type in AI_SUPPORTED_GAMES:
        buttons.append([
            InlineKeyboardButton(text="🤖 العب ضد البوت", callback_data=f"play_vs_bot_{game_type}", style="primary")
        ])
    
    buttons.append([
        InlineKeyboardButton(text="👥 العب مع لاعبين آخرين", callback_data=f"play_vs_players_{game_type}", style="primary")
    ])
    
    buttons.append([
        InlineKeyboardButton(text="🔙 العودة للألعاب", callback_data="main_menu", style="danger")
    ])
    
    keyboard = InlineKeyboardMarkup(inline_keyboard=buttons)
    return keyboard


class WeaponType(Enum):
    """أنواع الأسلحة المختلفة"""
    SWORD = "⚔️"  # سيف - ضرر متوسط
    DAGGER = "🗡️"  # خنجر - ضرر سريع
    MAGIC_STAFF = "🪄"  # عصا سحرية - ضرر قوي
    AXE = "🪓"  # فأس - ضرر ثقيل


@dataclass
class Weapon:
    """بيانات السلاح"""
    type: WeaponType
    name: str
    min_damage: int
    max_damage: int
    emoji: str
    critical_chance: float = 0.15  # فرصة الضربة الحرجة
    double_attack_chance: float = 0.0  # فرصة الهجوم المضاعف
    self_heal_percent: float = 0.0  # نسبة العلاج الذاتي من الضرر
    slow_penalty: bool = False  # عقوبة البطء


class ActionType(Enum):
    """أنواع الإجراءات في القتال"""
    ATTACK = "attack"
    DEFEND = "defend"
    HEAL = "heal"


@dataclass
class DuelAction:
    """إجراء القتال"""
    action_type: ActionType
    value: int  # قيمة الضرر أو العلاج
    critical: bool = False  # ضربة حرجة


class DuelPlayer:
    """بيانات اللاعب في المبارزة"""
    
    def __init__(self, user_id: int, username: str, first_name: str):
        self.user_id = user_id
        self.username = username
        self.first_name = first_name
        self.hp = 100
        self.max_hp = 100
        self.weapon: Weapon = WEAPONS["sword"]  # السلاح الافتراضي
        self.is_defending = False
        self.total_damage_dealt = 0
        self.total_damage_received = 0
        self.heals_count = 0
        self.attacks_count = 0
        self.defends_count = 0
    
    def take_damage(self, damage: int) -> int:
        """تلقي الضرر"""
        if self.is_defending:
            damage = damage // 2  # تقليل الضرر بنسبة 50%
            self.is_defending = False
        
        actual_damage = min(damage, self.hp)
        self.hp -= actual_damage
        self.total_damage_received += actual_damage
        return actual_damage
    
    def heal(self, amount: int) -> int:
        """العلاج"""
        old_hp = self.hp
        self.hp = min(self.hp + amount, self.max_hp)
        self.heals_count += 1
        return self.hp - old_hp
    
    def set_defending(self):
        """وضع الدفاع"""
        self.is_defending = True
        self.defends_count += 1
    
    def attack(self) -> Tuple[DuelAction, Optional[DuelAction]]:
        """الهجوم بالسلاح - يمكن أن يرجع هجومين"""
        self.attacks_count += 1
        damage = random.randint(self.weapon.min_damage, self.weapon.max_damage)
        
        # فرصة الضربة الحرجة حسب السلاح
        critical = random.random() < self.weapon.critical_chance
        if critical:
            damage = int(damage * 1.5)
        
        self.total_damage_dealt += damage
        first_attack = DuelAction(ActionType.ATTACK, damage, critical)
        
        # فرصة الهجوم المضاعف (الخنجر)
        second_attack = None
        if random.random() < self.weapon.double_attack_chance:
            extra_damage = random.randint(self.weapon.min_damage // 2, self.weapon.max_damage // 2)
            self.total_damage_dealt += extra_damage
            second_attack = DuelAction(ActionType.ATTACK, extra_damage, False)
        
        # العلاج الذاتي (العصا السحرية)
        if self.weapon.self_heal_percent > 0:
            heal_amount = int(damage * self.weapon.self_heal_percent)
            self.heal(heal_amount)
        
        return first_attack, second_attack
    
    def is_alive(self) -> bool:
        """التحقق من بقاء اللاعب على قيد الحياة"""
        return self.hp > 0
    
    def get_hp_bar(self) -> str:
        """عرض شريط الصحة"""
        percentage = (self.hp / self.max_hp) * 100
        
        if percentage > 75:
            heart = "💚"
        elif percentage > 50:
            heart = "💛"
        elif percentage > 25:
            heart = "🧡"
        else:
            heart = "❤️"
        
        bar_length = 10
        filled = int((self.hp / self.max_hp) * bar_length)
        bar = "█" * filled + "░" * (bar_length - filled)
        
        return f"{heart} {bar} {self.hp}/{self.max_hp}"


# الأسلحة المتاحة - متوازنة جداً
WEAPONS: Dict[str, Weapon] = {
    "sword": Weapon(
        WeaponType.SWORD, "سيف الفارس", 18, 24, "⚔️",
        critical_chance=0.25,  # 25% ضربة حرجة
        double_attack_chance=0.0,
        self_heal_percent=0.0,
        slow_penalty=False
    ),
    "dagger": Weapon(
        WeaponType.DAGGER, "خنجر الظل", 14, 19, "🗡️",
        critical_chance=0.15,
        double_attack_chance=0.25,  # 25% فرصة ضربتين
        self_heal_percent=0.0,
        slow_penalty=False
    ),
    "magic_staff": Weapon(
        WeaponType.MAGIC_STAFF, "عصا السحر", 16, 22, "🪄",
        critical_chance=0.15,
        double_attack_chance=0.0,
        self_heal_percent=0.30,  # علاج 30% من الضرر
        slow_penalty=False
    ),
    "axe": Weapon(
        WeaponType.AXE, "فأس المحارب", 20, 26, "🪓",
        critical_chance=0.10,
        double_attack_chance=0.0,
        self_heal_percent=0.0,
        slow_penalty=True  # بطيء - يعطي الخصم فرصة دفاع 40%
    ),
    "bow": Weapon(
        WeaponType.SWORD, "قوس الصياد", 15, 20, "🏹",
        critical_chance=0.30,  # 30% ضربة حرجة
        double_attack_chance=0.0,
        self_heal_percent=0.0,
        slow_penalty=False
    ),
    "hammer": Weapon(
        WeaponType.AXE, "مطرقة الرعد", 22, 28, "🔨",
        critical_chance=0.20,
        double_attack_chance=0.0,
        self_heal_percent=0.0,
        slow_penalty=True  # بطيء جداً - يعطي الخصم 35% فرصة دفاع
    ),
    "spear": Weapon(
        WeaponType.SWORD, "رمح القتال", 17, 23, "🗿",
        critical_chance=0.20,
        double_attack_chance=0.15,  # 15% فرصة ضربتين
        self_heal_percent=0.0,
        slow_penalty=False
    ),
}


class DuelPhase(Enum):
    """مراحل المبارزة"""
    WAITING = "waiting"  # انتظار اللاعب الثاني
    WEAPON_SELECTION = "weapon_selection"  # اختيار الأسلحة
    FIGHTING = "fighting"  # القتال الفعلي
    FINISHED = "finished"  # انتهت المبارزة


class DuelRoom:
    """غرفة المبارزة"""
    
    def __init__(self, room_id: str, chat_id: int, message_id: int, creator: DuelPlayer):
        self.room_id = room_id
        self.chat_id = chat_id
        self.message_id = message_id
        self.creator = creator
        self.opponent: Optional[DuelPlayer] = None
        self.phase = DuelPhase.WAITING
        self.current_turn: Optional[int] = None  # user_id للاعب الحالي
        self.turn_number = 0
        self.created_at = time.time()
        self.lobby_timer: Optional[asyncio.Task] = None
        self.turn_timer: Optional[asyncio.Task] = None
        self.battle_log: List[str] = []
        self.weapons_selected = {"player1": False, "player2": False}
        self.player1_message_id: Optional[int] = None  # message_id للاعب الأول
        self.player2_message_id: Optional[int] = None  # message_id للاعب الثاني
    
    def add_opponent(self, opponent: DuelPlayer) -> bool:
        """إضافة اللاعب الثاني"""
        if self.opponent is None and opponent.user_id != self.creator.user_id:
            self.opponent = opponent
            self.phase = DuelPhase.WEAPON_SELECTION
            return True
        return False
    
    def is_full(self) -> bool:
        """التحقق من امتلاء الغرفة"""
        return self.opponent is not None
    
    def get_player(self, user_id: int) -> Optional[DuelPlayer]:
        """الحصول على اللاعب"""
        if self.creator.user_id == user_id:
            return self.creator
        elif self.opponent and self.opponent.user_id == user_id:
            return self.opponent
        return None
    
    def get_opponent_of(self, user_id: int) -> Optional[DuelPlayer]:
        """الحصول على الخصم"""
        if self.creator.user_id == user_id:
            return self.opponent
        elif self.opponent and self.opponent.user_id == user_id:
            return self.creator
        return None
    
    def start_battle(self):
        """بدء المعركة"""
        self.phase = DuelPhase.FIGHTING
        # اختيار عشوائي من يبدأ
        self.current_turn = random.choice([self.creator.user_id, self.opponent.user_id])
        self.turn_number = 1
    
    def switch_turn(self):
        """تبديل الدور"""
        if self.current_turn == self.creator.user_id:
            self.current_turn = self.opponent.user_id
        else:
            self.current_turn = self.creator.user_id
        self.turn_number += 1
    
    def is_player_turn(self, user_id: int) -> bool:
        """التحقق من دور اللاعب"""
        return self.current_turn == user_id
    
    def add_to_log(self, message: str):
        """إضافة رسالة للسجل"""
        self.battle_log.append(message)
        # الاحتفاظ بآخر 5 رسائل فقط
        if len(self.battle_log) > 5:
            self.battle_log.pop(0)
    
    def get_winner(self) -> Optional[DuelPlayer]:
        """الحصول على الفائز"""
        if not self.creator.is_alive():
            return self.opponent
        elif self.opponent and not self.opponent.is_alive():
            return self.creator
        return None
    
    def is_finished(self) -> bool:
        """التحقق من انتهاء المبارزة"""
        return self.phase == DuelPhase.FINISHED or self.get_winner() is not None


class DuelGameManager:
    """مدير ألعاب المبارزة"""
    
    def __init__(self):
        self.rooms: Dict[str, DuelRoom] = {}
        self.user_rooms: Dict[int, str] = {}  # تتبع اللاعبين في الغرف
    
    def create_room(
        self,
        chat_id: int,
        message_id: int,
        user_id: int,
        username: str,
        first_name: str
    ) -> Tuple[str, DuelRoom]:
        """إنشاء غرفة جديدة"""
        # حذف الغرفة القديمة إن وجدت
        if user_id in self.user_rooms:
            old_room_id = self.user_rooms[user_id]
            if old_room_id in self.rooms:
                del self.rooms[old_room_id]
        
        room_id = f"duel_{chat_id}_{message_id}_{user_id}"
        creator = DuelPlayer(user_id, username, first_name)
        room = DuelRoom(room_id, chat_id, message_id, creator)
        
        self.rooms[room_id] = room
        self.user_rooms[user_id] = room_id
        
        return room_id, room
    
    def get_room(self, room_id: str) -> Optional[DuelRoom]:
        """الحصول على الغرفة"""
        return self.rooms.get(room_id)
    
    def join_room(
        self,
        room_id: str,
        user_id: int,
        username: str,
        first_name: str
    ) -> Tuple[bool, Optional[str]]:
        """الانضمام للغرفة"""
        room = self.get_room(room_id)
        if not room:
            return False, "الغرفة غير موجودة"
        
        if room.is_full():
            return False, "الغرفة ممتلئة"
        
        if user_id == room.creator.user_id:
            return False, "لا يمكنك اللعب مع نفسك"
        
        # التحقق من أن اللاعب ليس في غرفة أخرى
        if user_id in self.user_rooms:
            old_room_id = self.user_rooms[user_id]
            if old_room_id != room_id and old_room_id in self.rooms:
                del self.rooms[old_room_id]
        
        opponent = DuelPlayer(user_id, username, first_name)
        success = room.add_opponent(opponent)
        
        if success:
            self.user_rooms[user_id] = room_id
            return True, None
        
        return False, "فشل الانضمام"
    
    def remove_room(self, room_id: str):
        """حذف الغرفة"""
        room = self.get_room(room_id)
        if room:
            # حذف من تتبع المستخدمين
            if room.creator.user_id in self.user_rooms:
                del self.user_rooms[room.creator.user_id]
            if room.opponent and room.opponent.user_id in self.user_rooms:
                del self.user_rooms[room.opponent.user_id]
            
            # إلغاء المؤقتات
            if room.lobby_timer and not room.lobby_timer.done():
                room.lobby_timer.cancel()
            if room.turn_timer and not room.turn_timer.done():
                room.turn_timer.cancel()
            
            # حذف الغرفة
            del self.rooms[room_id]
    
    def select_weapon(
        self,
        room_id: str,
        user_id: int,
        weapon_key: str
    ) -> Tuple[bool, Optional[str]]:
        """اختيار السلاح"""
        room = self.get_room(room_id)
        if not room:
            return False, "الغرفة غير موجودة"
        
        if room.phase != DuelPhase.WEAPON_SELECTION:
            return False, "ليس وقت اختيار السلاح"
        
        player = room.get_player(user_id)
        if not player:
            return False, "اللاعب غير موجود"
        
        if weapon_key not in WEAPONS:
            return False, "سلاح غير صحيح"
        
        player.weapon = WEAPONS[weapon_key]
        
        # تحديد أي لاعب اختار - تحقق من المعرف بشكل صحيح
        if user_id == room.creator.user_id:
            room.weapons_selected["player1"] = True
        elif room.opponent and user_id == room.opponent.user_id:
            room.weapons_selected["player2"] = True
        
        # إذا اختار كلا اللاعبين، ابدأ المعركة
        if room.weapons_selected["player1"] and room.weapons_selected["player2"]:
            room.start_battle()
        
        return True, None
    
    def execute_action(
        self,
        room_id: str,
        user_id: int,
        action: str
    ) -> Tuple[bool, Optional[str], Optional[Dict]]:
        """تنفيذ إجراء القتال"""
        room = self.get_room(room_id)
        if not room:
            return False, "الغرفة غير موجودة", None
        
        if room.phase != DuelPhase.FIGHTING:
            return False, "المعركة لم تبدأ بعد", None
        
        if not room.is_player_turn(user_id):
            return False, "ليس دورك", None
        
        player = room.get_player(user_id)
        opponent = room.get_opponent_of(user_id)
        
        if not player or not opponent:
            return False, "خطأ في اللاعبين", None
        
        result = {}
        
        if action == "attack":
            # التحقق من عقوبة البطء (الفأس والمطرقة)
            if player.weapon.slow_penalty:
                # إعطاء الخصم فرصة للدفاع التلقائي
                penalty_chance = 0.40 if player.weapon.name == "فأس المحارب" else 0.35
                if not opponent.is_defending and random.random() < penalty_chance:
                    opponent.set_defending()
                    room.add_to_log(f"{E.ZAP} {opponent.first_name} استعد للدفاع بسرعة")
            
            # الهجوم
            attack_result, second_attack = player.attack()
            actual_damage = opponent.take_damage(attack_result.value)
            
            critical_text = " 💥 ضربة حرجة" if attack_result.critical else ""
            defending_text = " 🛡️ (مخفض بالدفاع)" if opponent.is_defending else ""
            
            log_message = f"{player.first_name} استخدم {player.weapon.emoji} وألحق {actual_damage} ضرر{critical_text}{defending_text}"
            
            # العلاج الذاتي
            if player.weapon.self_heal_percent > 0:
                heal_amount = int(actual_damage * player.weapon.self_heal_percent)
                log_message += f" 💚 واستعاد {heal_amount} صحة"
            
            room.add_to_log(log_message)
            
            total_damage = actual_damage
            
            # الهجوم المضاعف (الخنجر)
            if second_attack:
                extra_damage = opponent.take_damage(second_attack.value)
                total_damage += extra_damage
                room.add_to_log(f"{E.ZAP} {player.first_name} هاجم مرة ثانية بـ {extra_damage} ضرر")
            
            result = {
                "action": "attack",
                "damage": total_damage,
                "critical": attack_result.critical,
                "defending": opponent.is_defending,
                "double_attack": second_attack is not None
            }
            
        elif action == "defend":
            # الدفاع
            player.set_defending()
            log_message = f"{player.first_name} اتخذ وضعية الدفاع {E.SHIELD}"
            room.add_to_log(log_message)
            
            result = {
                "action": "defend"
            }
            
        elif action == "heal":
            # العلاج
            heal_amount = random.randint(15, 25)
            actual_heal = player.heal(heal_amount)
            
            log_message = f"{player.first_name} استخدم العلاج واستعاد {actual_heal} نقطة صحة 💉"
            room.add_to_log(log_message)
            
            result = {
                "action": "heal",
                "amount": actual_heal
            }
        else:
            return False, "إجراء غير صحيح", None
        
        # التحقق من انتهاء المعركة
        if room.get_winner():
            room.phase = DuelPhase.FINISHED
        else:
            # تبديل الدور
            room.switch_turn()
        
        return True, None, result


# المدير العام
duel_manager = DuelGameManager()


async def start_duel_game(event: Union[types.Message, types.CallbackQuery], state: FSMContext):
    """بدء لعبة المبارزة من القائمة"""
    is_callback = isinstance(event, types.CallbackQuery)
    message = event.message if is_callback else event
    user = event.from_user

    # التحقق من إمكانية الوصول في الخاص
    if not await check_private_chat_access(user.id, message.chat.id):
        if is_callback:
            await event.answer()
        return

    from SCR.games.duel.handlers import create_duel_waiting_keyboard, get_duel_text
    
    bot = get_bot()
    
    # إذا كانت في الرسائل الخاصة، عرض قائمة اختيار الوضع
    if not is_group_chat(message.chat.id, user.id):
        is_subscribed = await check_subscription(user.id)
        if not is_subscribed:
            text = (f"{E.LOCK} يجب عليك الاشتراك في قناتنا أولاً:\n"
                    f"{E.MEGAPHONE} {FORCE_CHANNEL}")
            if is_callback:
                try:
                    await message.edit_text(text, reply_markup=create_subscription_keyboard())
                except Exception:
                    pass
                await event.answer()
            else:
                await message.answer(text, reply_markup=create_subscription_keyboard())
            return
        
        # عرض قائمة اختيار وضع اللعب (بوت أو لاعبين)
        game_name = get_game_name_arabic("duel")
        text = (f"{E.GAMEPAD} <b>{game_name}</b>\n\n"
                f"اختر وضع اللعب:\n\n"
                f"🤖 ضد البوت:\n"
                f"   • ابدأ اللعب فوراً\n"
                f"   • مناسب للتدريب\n\n"
                f"👥 مع لاعب آخر:\n"
                f"   • ابحث عن لاعب حقيقي\n"
                f"   • تحدي وإثارة أكبر")
        if is_callback:
            try:
                await message.edit_text(text, reply_markup=create_game_mode_menu("duel"), parse_mode="HTML")
            except Exception:
                pass
            await event.answer()
        else:
            await message.answer(text, reply_markup=create_game_mode_menu("duel"), parse_mode="HTML")
        return
    
    is_admin = await check_bot_admin(message.chat.id)
    if not is_admin:
        if is_callback:
            await event.answer("يجب رفع البوت مشرفاً في المجموعة أولاً", show_alert=True)
        else:
            await message.answer("يجب رفع البوت مشرفاً في المجموعة أولاً")
        return
    
    is_subscribed = await check_subscription(user.id)
    if not is_subscribed:
        user_mention = create_user_mention(user.first_name, user.id)
        text = (f"{E.LOCK} {user_mention}\n\n"
                f"للاستمتاع بالألعاب، يجب عليك الاشتراك في قناتنا أولاً {E.MEGAPHONE}\n\n"
                f"ثم اضغط «تحقق من الاشتراك»")
        if is_callback:
            try:
                await message.edit_text(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
            except Exception:
                pass
            await event.answer()
        else:
            await message.answer(text, reply_markup=create_subscription_keyboard(), parse_mode="HTML")
        return
    
    room_id, room = duel_manager.create_room(
        message.chat.id,
        message.message_id,
        user.id,
        user.username or "",
        user.first_name
    )
    
    # حفظ ID الرسالة للاعب الأول
    if message.chat.type == "private":
        room.player1_message_id = message.message_id
    
    creator_id = user.id
    try:
        if is_callback:
            await message.edit_text(
                get_duel_text(room),
                reply_markup=create_duel_waiting_keyboard(room_id, creator_id),
                parse_mode="HTML"
            )
        else:
            await message.answer(
                get_duel_text(room),
                reply_markup=create_duel_waiting_keyboard(room_id, creator_id),
                parse_mode="HTML"
            )
    except Exception as e:
        _err = str(e).lower()
        if is_callback and (
            "message can't be edited" in _err
            or "there is no text in the message" in _err
            or "message to edit not found" in _err
        ):
            await message.answer(
                get_duel_text(room),
                reply_markup=create_duel_waiting_keyboard(room_id, creator_id),
                parse_mode="HTML"
            )
        else:
            raise e

    # تايمر اللوبي - 60 ثانية
    async def lobby_timeout():
        await asyncio.sleep(60)
        current_room = duel_manager.get_room(room_id)
        if current_room and not current_room.is_full():
            duel_manager.remove_room(room_id)
            try:
                try:
                    _del_mid = current_room.message_id if current_room else None
                    if _del_mid:
                        await bot.delete_message(chat_id=message.chat.id, message_id=_del_mid)
                except Exception:
                    pass
                await bot.send_message(
                    chat_id=message.chat.id,
                    text=(
                        "⏱️ <b>انتهى وقت الانتظار</b>\n\n"
                        "لم ينضم أحد للمبارزة... حاول مرة أخرى ⚔️\n\n"
                        "<blockquote>'الصبر مفتاح الفرج، لكن الوقت لا ينتظر أحداً.'</blockquote>"
                    ),
                    reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                        [InlineKeyboardButton(text="🔄 جولة جديدة", callback_data="game_duel", style="primary")],
                        [InlineKeyboardButton(text="🏠 القائمة", callback_data=f"main_menu_{creator_id}", style="danger")]
                    ]),
                    parse_mode="HTML"
                )
            except Exception:
                pass
    
    # تشغيل تايمر اللوبي وحفظه في الغرفة لإلغائه عند الانضمام
    _lobby_task = asyncio.create_task(lobby_timeout())
    _current_room = duel_manager.get_room(room_id)
    if _current_room:
        _current_room.lobby_timer = _lobby_task

    is_callback = isinstance(event, types.CallbackQuery)
    if is_callback:
        try:
            await event.answer("⚔️ تم إنشاء المبارزة")
        except Exception as e:
            if "not mounted" in str(e):
                pass
            else:
                logging.error(f"Error answering callback: {e}")
    else:
        pass


async def join_duel_room(callback: CallbackQuery, state: FSMContext):
    """الانضمام لغرفة المبارزة"""
    from SCR.games.duel.handlers import create_weapon_selection_keyboard, get_duel_text
    
    bot = get_bot()
    
    is_subscribed = await check_subscription(callback.from_user.id)
    if not is_subscribed:
        await callback.answer(
            f"{E.LOCK} يجب الاشتراك في القناة أولاً",
            show_alert=True
        )
        return
    
    room_id = callback.data.replace("duel_join_", "")
    success, error = duel_manager.join_room(
        room_id,
        callback.from_user.id,
        callback.from_user.username or "",
        callback.from_user.first_name
    )
    
    if not success:
        await callback.answer(f"❌ {error}", show_alert=True)
        return
    
    room = duel_manager.get_room(room_id)
    
    # إلغاء تايمر اللوبي
    if room.lobby_timer and not room.lobby_timer.done():
        room.lobby_timer.cancel()
    
    # تحديث رسالة المجموعة (إذا كانت اللعبة في مجموعة)
    if callback.message.chat.id < 0:
        group_chat_id = callback.message.chat.id

        try:
            await callback.message.delete()
        except Exception:
            pass

        try:
            from SCR.services.vs_image import send_vs_image
            from SCR.utils.helpers import create_user_mention
            p1m = create_user_mention(room.creator.first_name, room.creator.user_id)
            p2m = create_user_mention(room.opponent.first_name, room.opponent.user_id)
            caption = f"⚔️ <b>بدأت لعبة المبارزة</b>\n{p1m} ضد {p2m}\n\n{get_duel_text(room)}"
            new_msg = await send_vs_image(
                bot, group_chat_id,
                room.creator.user_id, room.creator.first_name,
                room.opponent.user_id, room.opponent.first_name,
                caption=caption,
                reply_markup=create_weapon_selection_keyboard(room.creator.user_id),
            )
            if new_msg:
                room.message_id = new_msg.message_id
        except Exception as e:
            logging.error(f"خطأ في إرسال صورة VS للمبارزة: {e}")
    
    # إرسال رسائل خاصة لكلا اللاعبين لضمان حصولهم على التحديثات
    # فقط إذا لم تكن اللعبة في المجموعة (أي في الخاص)
    if callback.message.chat.id > 0:
        # إرسال رسالة خاصة للاعب الأول (إذا لم يكن لديه واحدة)
        if not room.player1_message_id:
            try:
                msg1 = await bot.send_message(
                    room.creator.user_id,
                    get_duel_text(room),
                    reply_markup=create_weapon_selection_keyboard(room.creator.user_id),
                    parse_mode="HTML"
                )
                room.player1_message_id = msg1.message_id
                room.message_id = msg1.message_id
                logging.info(f"تم إرسال رسالة خاصة للاعب الأول (ID: {room.creator.user_id})")
            except Exception as e:
                logging.error(f"خطأ في إرسال رسالة خاصة للاعب الأول: {e}")
        
        # إرسال رسالة خاصة للاعب الثاني
        try:
            msg2 = await bot.send_message(
                callback.from_user.id,
                get_duel_text(room),
                reply_markup=create_weapon_selection_keyboard(callback.from_user.id),
                parse_mode="HTML"
            )
            room.player2_message_id = msg2.message_id
            logging.info(f"تم إرسال رسالة خاصة للاعب الثاني (ID: {callback.from_user.id})")
        except Exception as e:
            logging.error(f"خطأ في إرسال رسالة خاصة للاعب الثاني: {e}")
    
    # التحقق من نجاح إرسال الرسائل الخاصة لكلا اللاعبين (فقط في الخاص)
    if callback.message.chat.id > 0 and (not room.player1_message_id or not room.player2_message_id):
        # إذا فشل إرسال رسالة لأي لاعب، إلغاء المبارزة
        bot_username = await get_bot_username()
        bot_link = f"https://t.me/{bot_username}?start=duel"
        
        failed_players = []
        if not room.player1_message_id:
            failed_players.append(f"اللاعب الأول ({room.creator.first_name})")
        if not room.player2_message_id:
            failed_players.append(f"أنت")
        
        error_message = (
            f"{E.WARNING} لا يمكن بدء المبارزة\n\n"
            f"{'، '.join(failed_players)} لم {'يبدأ' if len(failed_players) == 1 else 'يبدآ'} محادثة مع البوت.\n\n"
            f"{E.NOTE} الخطوات المطلوبة:\n"
            f"{E.N1} افتح محادثة مع البوت: {bot_link}\n"
            f"{E.N2} اضغط على /start\n"
            f"{E.N3} عد للمجموعة وابدأ المبارزة مرة أخرى\n\n"
            f"هذا ضروري لاستلام التحديثات أثناء اللعب."
        )
        
        # إلغاء المبارزة
        duel_manager.remove_room(room_id)
        
        # تحديث الرسالة
        try:
            await safe_edit_msg_obj(callback.message, 
                error_message,
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🤖 افتح البوت", url=bot_link, style="primary")],
                    [InlineKeyboardButton(text="🔍 ابدأ مبارزة جديدة", callback_data="game_duel", style="primary")]
                ]),
                parse_mode="HTML"
            )
        except Exception as e:
            logging.error(f"خطأ في تحديث الرسالة: {e}")
        
        # رسالة قصيرة للـ callback
        await callback.answer("⚠️ تم إلغاء المبارزة ابدأ محادثة مع البوت أولاً.", show_alert=True)
        return
    
    # إذا كانت في مجموعة، ننتقل لمرحلة اختيار السلاح مباشرة
    if callback.message.chat.id < 0:
        room.phase = DuelPhase.WEAPON_SELECTION

    await callback.answer("⚔️ انضممت للمبارزة اختر سلاحك.")


async def select_duel_weapon(callback: CallbackQuery, state: FSMContext):
    """اختيار السلاح"""
    from SCR.games.duel.handlers import create_weapon_selection_keyboard, get_duel_text, create_finished_keyboard
    
    bot = get_bot()
    
    weapon_key = callback.data.replace("duel_weapon_", "")
    
    # البحث عن الغرفة التي ينتمي إليها اللاعب
    room_id = None
    for rid, room in duel_manager.rooms.items():
        if room.creator.user_id == callback.from_user.id or \
           (room.opponent and room.opponent.user_id == callback.from_user.id):
            room_id = rid
            break
    
    if not room_id:
        await callback.answer("❌ لم يتم العثور على غرفتك", show_alert=True)
        return
    
    success, error = duel_manager.select_weapon(room_id, callback.from_user.id, weapon_key)
    
    if not success:
        await callback.answer(f"❌ {error}", show_alert=True)
        return
    
    room = duel_manager.get_room(room_id)
    
    # الحصول على النص الجديد
    new_text = get_duel_text(room)
    
    # تحديث رسائل جميع اللاعبين
    is_ai_game = room.opponent and room.opponent.user_id == 0
    
    # تحديد معلومات اللاعب الآخر
    if callback.from_user.id == room.creator.user_id:
        other_player_id = room.opponent.user_id if room.opponent else None
        other_player_msg_id = room.player2_message_id
    else:
        other_player_id = room.creator.user_id
        other_player_msg_id = room.player1_message_id
    
    # التحقق من بدء المعركة
    if room.phase.value == "fighting":
        from SCR.games.duel.handlers import create_battle_keyboard
        
        current_player_id = callback.from_user.id
        my_keyboard = create_battle_keyboard(room, player_id=current_player_id)
        other_keyboard = create_battle_keyboard(room, player_id=other_player_id) if other_player_id else my_keyboard
        
        # تحديث رسالة اللاعب الحالي
        try:
            await safe_edit_msg_obj(callback.message, 
                new_text,
                reply_markup=my_keyboard,
                parse_mode="HTML"
            )
        except Exception as e:
            if "message is not modified" not in str(e):
                raise
        
        # تحديث رسالة اللاعب الآخر (إذا لم يكن AI)
        if not is_ai_game and other_player_id and other_player_msg_id and other_player_id != 0:
            try:
                await safe_edit_message(bot, 
                    chat_id=other_player_id,
                    message_id=other_player_msg_id,
                    text=new_text,
                    reply_markup=other_keyboard,
                    parse_mode="HTML"
                )
            except Exception as e:
                if "message is not modified" not in str(e):
                    logging.error(f"خطأ في تحديث رسالة اللاعب الآخر: {e}")
        
        # إذا كانت اللعبة ضد AI وكان الدور للـ AI، لا نبدأ turn timer
        if is_ai_game and room.current_turn == 0:
            # AI player loop سيتولى الأمر
            pass
        else:
            # بدء تايمر الدور
            async def turn_timeout():
                await asyncio.sleep(30)
                current_room = duel_manager.get_room(room_id)
                if not current_room or current_room.is_finished():
                    return
                
                # تنفيذ إجراء عشوائي للاعب الذي تأخر
                current_player = current_room.get_player(current_room.current_turn)
                opponent = current_room.get_opponent_of(current_room.current_turn)
                
                if current_player and opponent:
                    # اللاعب الحالي خسر بسبب انتهاء الوقت
                    await update_game_stats(opponent.user_id, callback.message.chat.id, "duel", True)
                    await update_game_stats(current_player.user_id, callback.message.chat.id, "duel", False)
                    
                    opponent_mention = create_user_mention(opponent.first_name, opponent.user_id)
                    current_mention = create_user_mention(current_player.first_name, current_player.user_id)
                    
                    try:
                        try:
                            await bot.delete_message(chat_id=callback.message.chat.id, message_id=callback.message.message_id)
                        except Exception:
                            pass
                        await bot.send_message(
                            chat_id=callback.message.chat.id,
                            text=(
                                f"⏰ <b>انتهى الوقت!</b>\n"
                                f"━━━━━━━━━━━━━━━\n\n"
                                f"🏆 الفائز: {opponent_mention}\n"
                                f"❌ انتهى وقت: {current_mention}\n\n"
                                f"<blockquote>الانسحاب في وقته حكمة، والعودة بقوة أحكم 💪</blockquote>"
                            ),
                            reply_markup=create_finished_keyboard(is_ai_game),
                            parse_mode="HTML"
                        )
                    except Exception:
                        pass
                    
                    duel_manager.remove_room(room_id)
            
            room.turn_timer = asyncio.create_task(turn_timeout())
        await callback.answer("✅ تم اختيار السلاح بدأت المعركة")
    else:
        # لا تزال في مرحلة اختيار الأسلحة
        current_player_id = callback.from_user.id
        my_weapon_keyboard = create_weapon_selection_keyboard(current_player_id)
        other_weapon_keyboard = create_weapon_selection_keyboard(other_player_id) if other_player_id else create_weapon_selection_keyboard()
        
        # تحديث رسالة اللاعب الحالي
        try:
            await safe_edit_msg_obj(callback.message, 
                new_text,
                reply_markup=my_weapon_keyboard,
                parse_mode="HTML"
            )
        except Exception as e:
            if "message is not modified" not in str(e):
                raise
        
        # تحديث رسالة اللاعب الآخر (إذا لم يكن AI)
        if not is_ai_game and other_player_id and other_player_msg_id and other_player_id != 0:
            try:
                await safe_edit_message(bot, 
                    chat_id=other_player_id,
                    message_id=other_player_msg_id,
                    text=new_text,
                    reply_markup=other_weapon_keyboard,
                    parse_mode="HTML"
                )
            except Exception as e:
                if "message is not modified" not in str(e):
                    logging.error(f"خطأ في تحديث رسالة اللاعب الآخر: {e}")
        
        await callback.answer("✅ تم اختيار السلاح في انتظار الخصم...")


async def execute_duel_action(callback: CallbackQuery, state: FSMContext):
    """تنفيذ إجراء القتال"""
    from SCR.games.duel.handlers import create_battle_keyboard, create_finished_keyboard, get_duel_text
    
    bot = get_bot()
    
    # تحليل البيانات بشكل صحيح
    data_parts = callback.data.replace("duel_action_", "")
    # البحث عن آخر underscore للفصل بين room_id و action
    last_underscore = data_parts.rfind("_")
    
    if last_underscore == -1:
        await callback.answer("❌ خطأ في البيانات", show_alert=True)
        return
    
    room_id = data_parts[:last_underscore]
    action = data_parts[last_underscore + 1:]
    
    room = duel_manager.get_room(room_id)
    if not room:
        await callback.answer("❌ الغرفة غير موجودة", show_alert=True)
        return
    
    # التحقق من أن المعركة في مرحلة القتال
    if room.phase != DuelPhase.FIGHTING:
        await callback.answer("❌ المعركة لم تبدأ بعد", show_alert=True)
        return
    
    if not room.is_player_turn(callback.from_user.id):
        await callback.answer("❌ ليس دورك", show_alert=True)
        return
    
    success, error, result = duel_manager.execute_action(
        room_id,
        callback.from_user.id,
        action
    )
    
    if not success:
        await callback.answer(f"❌ {error}", show_alert=True)
        return
    
    # التحقق من انتهاء المعركة
    if room.is_finished():
        winner = room.get_winner()
        loser = room.creator if winner.user_id == room.opponent.user_id else room.opponent
        
        # تحديث قاعدة البيانات باستخدام update_game_stats
        await update_game_stats(winner.user_id, callback.message.chat.id, "duel", True)
        await update_game_stats(loser.user_id, callback.message.chat.id, "duel", False)
        
        # إلغاء التايمر
        if room.turn_timer and not room.turn_timer.done():
            room.turn_timer.cancel()
        
        is_ai_game = room.opponent and room.opponent.user_id == 0
        is_online_game_duel = not is_ai_game and callback.message.chat.id > 0
        final_text = get_duel_text(room)
        
        is_current_player_winner = winner.user_id == callback.from_user.id
        
        if is_online_game_duel:
            winner_keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔄 طلب لعب مرة أخرى", callback_data=f"rematch_invite_{loser.user_id}_duel", style="primary")],
                [InlineKeyboardButton(text="🎮 طلب لعبة غيرها", callback_data=f"other_game_invite_{loser.user_id}", style="primary")],
                [InlineKeyboardButton(text="🎮 العب مرة أخرى", switch_inline_query="", style="primary")],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
            ])
            loser_keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔄 طلب لعب مرة أخرى", callback_data=f"rematch_invite_{winner.user_id}_duel", style="primary")],
                [InlineKeyboardButton(text="🎮 طلب لعبة غيرها", callback_data=f"other_game_invite_{winner.user_id}", style="primary")],
                [InlineKeyboardButton(text="🎮 العب مرة أخرى", switch_inline_query="", style="primary")],
                [InlineKeyboardButton(text="القائمة", callback_data="main_menu", style="danger")]
            ])
            my_final_keyboard = winner_keyboard if is_current_player_winner else loser_keyboard
            other_final_keyboard = loser_keyboard if is_current_player_winner else winner_keyboard
        else:
            final_keyboard = create_finished_keyboard(is_ai_game)
            my_final_keyboard = final_keyboard
            other_final_keyboard = final_keyboard
        
        try:
            await callback.message.delete()
        except Exception:
            pass
        
        _p1 = room.creator.user_id
        _p2 = room.opponent.user_id if room.opponent else 0
        await send_game_result_with_gif(
            chat_id=callback.message.chat.id,
            result_text=final_text,
            is_winner=is_current_player_winner,
            keyboard=my_final_keyboard,
            user_id=callback.from_user.id,
            player1_id=_p1,
            player2_id=_p2,
        )
        
        other_player_id = _p2 if callback.from_user.id == _p1 else _p1
        other_player_msg_id = room.player2_message_id if callback.from_user.id == _p1 else room.player1_message_id
        
        if other_player_msg_id:
            try:
                await bot.delete_message(
                    chat_id=other_player_id,
                    message_id=other_player_msg_id
                )
            except Exception:
                pass
            
            await send_game_result_with_gif(
                chat_id=other_player_id,
                result_text=final_text,
                is_winner=not is_current_player_winner,
                keyboard=other_final_keyboard,
                user_id=other_player_id,
                player1_id=_p1,
                player2_id=_p2,
            )
        
        # حذف الغرفة
        duel_manager.remove_room(room_id)
        
        await callback.answer("🎉 انتهت المعركة")
    else:
        # إلغاء التايمر القديم
        if room.turn_timer and not room.turn_timer.done():
            room.turn_timer.cancel()
        
        game_text = get_duel_text(room)
        current_player_id = callback.from_user.id
        other_player_id = room.opponent.user_id if current_player_id == room.creator.user_id else room.creator.user_id
        other_player_msg_id = room.player2_message_id if current_player_id == room.creator.user_id else room.player1_message_id
        
        my_battle_keyboard = create_battle_keyboard(room, player_id=current_player_id)
        other_battle_keyboard = create_battle_keyboard(room, player_id=other_player_id)
        
        # تحديث رسالة اللاعب الحالي (من يلعب)
        try:
            await safe_edit_msg_obj(callback.message, 
                game_text,
                reply_markup=my_battle_keyboard,
                parse_mode="HTML"
            )
        except Exception:
            pass
        
        if other_player_msg_id and other_player_id != 0:
            try:
                await safe_edit_message(bot, 
                    chat_id=other_player_id,
                    message_id=other_player_msg_id,
                    text=game_text,
                    reply_markup=other_battle_keyboard,
                    parse_mode="HTML"
                )
            except Exception as e:
                if "message is not modified" not in str(e).lower():
                    logging.error(f"خطأ في تحديث رسالة اللاعب الآخر: {e}")
        
        # بدء تايمر جديد للدور التالي
        async def turn_timeout():
            await asyncio.sleep(30)
            current_room = duel_manager.get_room(room_id)
            if not current_room or current_room.is_finished():
                return
            
            # تنفيذ إجراء عشوائي للاعب الذي تأخر
            current_player = current_room.get_player(current_room.current_turn)
            opponent = current_room.get_opponent_of(current_room.current_turn)
            
            if current_player and opponent:
                # اللاعب الحالي خسر بسبب انتهاء الوقت
                await update_game_stats(opponent.user_id, callback.message.chat.id, "duel", True)
                await update_game_stats(current_player.user_id, callback.message.chat.id, "duel", False)
                
                opponent_mention = create_user_mention(opponent.first_name, opponent.user_id)
                current_mention = create_user_mention(current_player.first_name, current_player.user_id)
                
                is_ai_game_timeout = current_room.opponent and current_room.opponent.user_id == 0
                timeout_text = (
                    f"⏰ <b>انتهى الوقت!</b>\n"
                    f"━━━━━━━━━━━━━━━\n\n"
                    f"🏆 الفائز: {opponent_mention}\n"
                    f"❌ انتهى وقت: {current_mention}\n\n"
                    f"<blockquote>الانسحاب في وقته حكمة، والعودة بقوة أحكم 💪</blockquote>"
                )
                timeout_keyboard = create_finished_keyboard(is_ai_game_timeout)
                
                # إرسال رسالة جديدة للاعب الحالي
                try:
                    await bot.delete_message(chat_id=callback.message.chat.id, message_id=callback.message.message_id)
                except Exception:
                    pass
                try:
                    await bot.send_message(
                        chat_id=callback.message.chat.id,
                        text=timeout_text,
                        reply_markup=timeout_keyboard,
                        parse_mode="HTML"
                    )
                except Exception:
                    pass
                
                # إرسال رسالة جديدة للاعب الآخر
                timeout_other_player_id = opponent.user_id if callback.from_user.id == current_player.user_id else current_player.user_id
                timeout_other_msg_id = current_room.player2_message_id if callback.from_user.id == current_room.creator.user_id else current_room.player1_message_id
                
                if timeout_other_msg_id:
                    try:
                        await bot.delete_message(chat_id=timeout_other_player_id, message_id=timeout_other_msg_id)
                    except Exception:
                        pass
                    try:
                        await bot.send_message(
                            chat_id=timeout_other_player_id,
                            text=timeout_text,
                            reply_markup=timeout_keyboard,
                            parse_mode="HTML"
                        )
                    except Exception:
                        pass
                
                duel_manager.remove_room(room_id)
        
        room.turn_timer = asyncio.create_task(turn_timeout())
        await callback.answer("✅ تم تنفيذ الإجراء")


async def ai_duel_player(room_id: str, human_player_id: int):
    """لاعب AI للمبارزة - يلعب تلقائياً"""
    from SCR.games.duel.handlers import get_duel_text, create_battle_keyboard, create_finished_keyboard
    
    bot = get_bot()
    _max_iterations = 240  # 240 × 5s = 20 دقيقة كحد أقصى
    _iteration = 0

    while _iteration < _max_iterations:
        _iteration += 1
        await asyncio.sleep(5)
        
        room = duel_manager.get_room(room_id)
        if not room:
            break
        
        if room.is_finished():
            break
        
        # التحقق من أن الدور للكمبيوتر (user_id = 0)
        if room.phase == DuelPhase.FIGHTING and room.current_turn == 0:
            # اختيار إجراء ذكي
            ai_hp_percent = room.opponent.hp / room.opponent.max_hp
            
            # استراتيجية AI بسيطة:
            # - إذا كانت صحة AI أقل من 30% = تعافي
            # - إذا كانت صحة الخصم أقل من 25% = ضرب
            # - عشوائي بين الهجوم والدفاع
            
            if ai_hp_percent < 0.3 and room.opponent.hp < room.opponent.max_hp - 10:
                action = "heal"
            elif room.creator.hp < 25:
                action = "attack"
            else:
                action = random.choice(["attack", "attack", "defend"])
            
            # تنفيذ الإجراء
            success, error, result = duel_manager.execute_action(
                room_id,
                0,  # AI user_id
                action
            )
            
            if not success:
                logging.error(f"AI action failed: {error}")
                continue
            
            # تحديث رسالة اللاعب البشري (بدلاً من إرسال رسالة جديدة)
            try:
                if room.is_finished():
                    winner = room.get_winner()
                    loser = room.creator if winner.user_id == room.opponent.user_id else room.opponent
                    
                    # تحديث قاعدة البيانات
                    if winner.user_id == human_player_id:
                        await update_game_stats(winner.user_id, human_player_id, "duel", True)
                    else:
                        await update_game_stats(human_player_id, human_player_id, "duel", False)
                    
                    # تحديث الرسالة بدلاً من إرسال رسالة جديدة
                    if room.player1_message_id:
                        await safe_edit_message(bot, 
                            chat_id=human_player_id,
                            message_id=room.player1_message_id,
                            text=get_duel_text(room),
                            reply_markup=create_finished_keyboard(is_ai_match=True),
                            parse_mode="HTML"
                        )
                    
                    duel_manager.remove_room(room_id)
                    break
                else:
                    # تحديث الرسالة بدلاً من إرسال رسالة جديدة
                    if room.player1_message_id:
                        await safe_edit_message(bot, 
                            chat_id=human_player_id,
                            message_id=room.player1_message_id,
                            text=get_duel_text(room),
                            reply_markup=create_battle_keyboard(room, player_id=human_player_id),
                            parse_mode="HTML"
                        )
            except Exception as e:
                from aiogram.exceptions import TelegramRetryAfter, TelegramBadRequest, TelegramForbiddenError
                if isinstance(e, TelegramRetryAfter):
                    wait_sec = int(e.retry_after) + 2
                    logging.warning(f"AI duel flood control: انتظار {wait_sec}ث")
                    await asyncio.sleep(wait_sec)
                elif isinstance(e, (TelegramBadRequest, TelegramForbiddenError)):
                    logging.debug(f"AI duel Telegram error (تجاهل): {e}")
                    if "message to edit not found" in str(e) or "bot was blocked" in str(e):
                        duel_manager.remove_room(room_id)
                        break
                else:
                    logging.error(f"خطأ في تحديث رسالة AI: {e}")


async def start_online_duel_match(match: Match, is_ai_match: bool = False):
    """بدء مباراة المبارزة أونلاين"""
    from SCR.games.duel.handlers import get_duel_text, create_weapon_selection_keyboard
    
    bot = get_bot()
    
    player1 = match.player1
    player2 = match.player2
    
    room_id, room = duel_manager.create_room(
        player1.user_id,
        0,
        player1.user_id,
        player1.username,
        player1.first_name
    )
    
    room.add_opponent(DuelPlayer(
        player2.user_id,
        player2.username,
        player2.first_name
    ))
    
    matchmaking_manager.start_match(match.match_id, room_id)
    
    text = get_duel_text(room)
    keyboard1 = create_weapon_selection_keyboard(player1.user_id)
    keyboard2 = create_weapon_selection_keyboard(player2.user_id)
    
    try:
        msg1 = await bot.send_message(player1.user_id, text, reply_markup=keyboard1, parse_mode="HTML")
        room.player1_message_id = msg1.message_id
        room.message_id = msg1.message_id
        
        if not is_ai_match and player2.user_id != 0:
            msg2 = await bot.send_message(player2.user_id, text, reply_markup=keyboard2, parse_mode="HTML")
            room.player2_message_id = msg2.message_id
        elif is_ai_match:
            # اختيار سلاح عشوائي للكمبيوتر
            await asyncio.sleep(2)
            ai_weapon = random.choice(list(WEAPONS.values()))
            room.opponent.weapon = ai_weapon
            room.weapons_selected["player2"] = True
            logging.info(f"AI selected weapon: {ai_weapon.name}")
            
            # بدء AI player loop
            from SCR.core.bg_tasks import bg_task
            bg_task(ai_duel_player(room_id, player1.user_id), name=f"ai_duel_{room_id}")
    except Exception as e:
        logging.error(f"خطأ في بدء مبارزة أونلاين: {e}")


async def duel_text_command(message: types.Message, state: FSMContext):
    """معالج أمر المبارزة بالنص"""
    await duel_command(message, state)

def register(dp):
    """تسجيل جميع handlers لعبة المبارزة"""
    router.callback_query.register(start_duel_game, F.data == "game_duel")
    router.callback_query.register(join_duel_room, F.data.startswith("duel_join_"))
    router.callback_query.register(select_duel_weapon, F.data.startswith("duel_weapon_"))
    router.callback_query.register(execute_duel_action, F.data.startswith("duel_action_"))
    router.message.register(duel_text_command, F.text.in_(["مبارزه", "مبارزة", "ابرز", "قتال", "دويل"]))
    dp.include_router(router)
