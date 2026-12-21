"""
نظام Matchmaking للألعاب الجماعية في الرسائل الخاصة
يبحث عن لاعبين يريدون نفس اللعبة ويربطهم معاً
"""

import asyncio
import time
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
from enum import Enum
import logging
import importlib


class MatchStatus(Enum):
    """حالة المباراة"""
    SEARCHING = "searching"  # البحث عن لاعب
    FOUND = "found"  # تم إيجاد لاعب
    STARTED = "started"  # بدأت اللعبة
    CANCELLED = "cancelled"  # تم الإلغاء
    FINISHED = "finished"  # انتهت اللعبة


@dataclass
class MatchPlayer:
    """بيانات اللاعب في الـ matchmaking"""
    user_id: int
    username: str
    first_name: str
    joined_at: float  # وقت الانضمام
    message_id: Optional[int] = None  # رسالة الانتظار


@dataclass
class Match:
    """مباراة بين لاعبين"""
    match_id: str
    game_type: str
    player1: MatchPlayer
    player2: MatchPlayer
    status: MatchStatus
    created_at: float
    room_id: Optional[str] = None  # معرف الغرفة في نظام اللعبة


class MatchmakingManager:
    """مدير نظام الـ matchmaking"""

    def __init__(self):
        # قوائم الانتظار لكل لعبة: {game_type: [MatchPlayer, ...]}
        self.queues: Dict[str, List[MatchPlayer]] = {}

        # اللاعبين النشطين في البحث: {user_id: game_type}
        self.active_players: Dict[int, str] = {}

        # المباريات النشطة: {match_id: Match}
        self.active_matches: Dict[str, Match] = {}

        # timeout للانتظار (بالثواني)
        self.queue_timeout = 10  # 10 ثوانٍ

        # مهام الانتظار النشطة: {user_id: asyncio.Task}
        self.timeout_tasks: Dict[int, asyncio.Task] = {}
        self._match_expiry_tasks: Dict[str, asyncio.Task] = {}

    def join_queue(
        self,
        user_id: int,
        username: str,
        first_name: str,
        game_type: str,
        message_id: Optional[int] = None,
        is_ai: bool = False,
    ) -> Tuple[bool, Optional[str], Optional[Match]]:
        """
        إضافة لاعب لقائمة الانتظار

        Returns:
            (success, error_message, match)
            - إذا تم إيجاد لاعب: (True, None, Match)
            - إذا تم الانضمام للانتظار: (True, None, None)
            - إذا كان اللاعب بالفعل في قائمة: (False, error, None)
        """
        # التحقق من أن اللاعب ليس بالفعل في قائمة انتظار
        if user_id in self.active_players:
            old_game = self.active_players[user_id]
            if old_game == game_type:
                return False, "أنت بالفعل في قائمة الانتظار لهذه اللعبة", None
            else:
                # إزالة من القائمة القديمة
                self.leave_queue(user_id)

        # التحقق من وجود غرف انتظار قديمة لنفس اللاعب في كل الألعاب وإلغاء مؤقتاتها
        _lobby_cleanup = [
            ("SCR.games.tictactoe.game", "tictactoe_rooms", "player1", "cancel_room_timer"),
            ("SCR.games.rps.game",       "rps_rooms",       "player1", "cancel_room_timer"),
            ("SCR.games.mahabis.game",   "mahabis_rooms",   "creator", "cancel_room_timer"),
            ("SCR.games.checkers.game",  "checkers_rooms",  "player1", "cancel_room_timer"),
        ]
        for _mod_path, _rooms_attr, _creator_key, _cancel_attr in _lobby_cleanup:
            try:
                _mod = importlib.import_module(_mod_path)
                _rooms = getattr(_mod, _rooms_attr, {})
                _cancel_fn = getattr(_mod, _cancel_attr, None)
                _stale = [rid for rid, r in list(_rooms.items())
                          if r.get(_creator_key) == user_id and r.get("player2") is None]
                for rid in _stale:
                    if _cancel_fn:
                        from SCR.core.bg_tasks import bg_task
                        bg_task(_cancel_fn(rid), name=f"cancel_timer_{rid}")
                    _rooms.pop(rid, None)
            except Exception as _e:
                logging.debug(f"matchmaking lobby cleanup {_mod_path}: {_e}")

        # إنشاء بيانات اللاعب
        player = MatchPlayer(
            user_id=user_id,
            username=username,
            first_name=first_name,
            joined_at=time.time(),
            message_id=message_id
        )

        # التحقق من وجود لاعب آخر ينتظر
        if game_type not in self.queues:
            self.queues[game_type] = []

        queue = self.queues[game_type]

        # البحث عن لاعب آخر (ليس نفس الشخص)
        opponent = None
        for waiting_player in queue:
            if waiting_player.user_id != user_id:
                opponent = waiting_player
                break

        if opponent:
            # تم إيجاد لاعب إنشاء مباراة
            queue.remove(opponent)

            # إزالة من active_players
            if opponent.user_id in self.active_players:
                del self.active_players[opponent.user_id]

            # إنشاء المباراة
            match_id = f"match_{game_type}_{int(time.time())}_{user_id}_{opponent.user_id}"
            match = Match(
                match_id=match_id,
                game_type=game_type,
                player1=opponent,  # الذي كان ينتظر
                player2=player,    # الذي انضم الآن
                status=MatchStatus.FOUND,
                created_at=time.time()
            )

            self.active_matches[match_id] = match

            # logging.info(f"Match found {opponent.first_name} vs {player.first_name} in {game_type}")

            # إذا كانت المباراة ضد AI، يجب اختيار السلاح تلقائياً
            if is_ai:
                # logging.info(f"AI match started, {player.first_name} is AI.")
                # استدعاء دالة لبدء المباراة مع AI
                self.start_match_with_ai(match, is_ai)

            return True, None, match

        else:
            # لا يوجد لاعب آخر، انتظار
            queue.append(player)
            self.active_players[user_id] = game_type

            # logging.info(f"{first_name} joined queue for {game_type}")

            return True, None, None

    def leave_queue(self, user_id: int) -> bool:
        """
        إزالة لاعب من قائمة الانتظار

        Returns:
            True إذا تم الإزالة بنجاح
        """
        if user_id not in self.active_players:
            return False

        game_type = self.active_players[user_id]

        if game_type in self.queues:
            queue = self.queues[game_type]
            # البحث عن اللاعب وإزالته
            for i, player in enumerate(queue):
                if player.user_id == user_id:
                    queue.pop(i)
                    break

        del self.active_players[user_id]

        # إلغاء مهمة timeout إذا كانت موجودة
        self.cancel_timeout_task(user_id)

        # logging.info(f"User {user_id} left queue for {game_type}")

        return True

    def cancel_timeout_task(self, user_id: int):
        """إلغاء مهمة timeout للاعب"""
        if user_id in self.timeout_tasks:
            task = self.timeout_tasks[user_id]
            if not task.done():
                task.cancel()
            del self.timeout_tasks[user_id]

    def get_match(self, match_id: str) -> Optional[Match]:
        """الحصول على المباراة"""
        return self.active_matches.get(match_id)

    def start_match(self, match_id: str, room_id: str, is_ai: bool = False) -> bool:
        """تحديد بداية اللعبة"""
        match = self.get_match(match_id)
        if not match:
            return False

        match.status = MatchStatus.STARTED
        match.room_id = room_id

        return True

    def start_match_with_ai(self, match: Match, is_ai: bool):
        """
        بدء مباراة مع AI، بما في ذلك اختيار السلاح تلقائياً للـ AI.
        """
        _game_modules = {
            "duel": ("SCR.games.duel.game", "start_online_duel_match"),
            "rps":  ("SCR.games.rps.game",  "start_online_rps_match"),
        }
        if match.game_type in _game_modules:
            module_path, fn_name = _game_modules[match.game_type]
            try:
                module = importlib.import_module(module_path)
                start_fn = getattr(module, fn_name, None)
                if start_fn:
                    from SCR.core.bg_tasks import bg_task
                    bg_task(start_fn(match, is_ai_match=is_ai), name=f"start_match_{match.match_id}")
                else:
                    logging.error(f"Could not find {fn_name} in {module_path}")
            except Exception as e:
                logging.error(f"خطأ في بدء AI match لـ {match.game_type}: {e}")
        else:
            logging.warning(f"AI match start not implemented for game type: {match.game_type}")


    def finish_match(self, match_id: str) -> bool:
        """إنهاء المباراة"""
        if match_id not in self.active_matches:
            return False

        match = self.active_matches[match_id]
        match.status = MatchStatus.FINISHED

        # حذف المباراة بعد دقيقة (لإعطاء وقت للعرض)
        if match_id in self._match_expiry_tasks:
            task = self._match_expiry_tasks[match_id]
            if not task.done():
                task.cancel()
            self._match_expiry_tasks.pop(match_id, None)

        from SCR.core.bg_tasks import bg_task
        self._match_expiry_tasks[match_id] = bg_task(
            self._cleanup_match(match_id, delay=60),
            name=f"cleanup_match_{match_id}",
        )

        # logging.info(f"Match {match_id} finished")

        return True

    async def _cleanup_match(self, match_id: str, delay: int = 60):
        """تنظيف المباراة المنتهية بعد تأخير"""
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            return
        finally:
            self._match_expiry_tasks.pop(match_id, None)
        if match_id in self.active_matches:
            del self.active_matches[match_id]
            # logging.info(f"Match {match_id} cleaned up")

    def cancel_match(self, match_id: str) -> bool:
        """إلغاء المباراة"""
        if match_id not in self.active_matches:
            return False

        match = self.active_matches[match_id]
        match.status = MatchStatus.CANCELLED

        del self.active_matches[match_id]

        # logging.info(f"Match {match_id} cancelled")

        return True

    def get_queue_size(self, game_type: str) -> int:
        """الحصول على عدد اللاعبين في قائمة الانتظار"""
        if game_type not in self.queues:
            return 0
        return len(self.queues[game_type])

    def get_player_queue(self, user_id: int) -> Optional[str]:
        """الحصول على اللعبة التي ينتظرها اللاعب"""
        return self.active_players.get(user_id)

    def is_in_queue(self, user_id: int) -> bool:
        """التحقق من وجود اللاعب في قائمة انتظار"""
        return user_id in self.active_players

    def get_all_queues_stats(self) -> Dict[str, int]:
        """الحصول على إحصائيات جميع القوائم"""
        stats = {}
        for game_type, queue in self.queues.items():
            stats[game_type] = len(queue)
        return stats


# المدير العام
matchmaking_manager = MatchmakingManager()