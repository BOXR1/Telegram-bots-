"""Durable snapshots for all in-process game state.

The bot has historically kept game rooms in module-level dictionaries.  That
is fast, but those dictionaries disappear when the process is restarted.  This
module provides one small, central persistence boundary for those stores:

* state is snapshotted to SQLite, not to a second collection of JSON files;
* asyncio tasks, locks, bot/dispatcher objects and other runtime handles are
  deliberately omitted from snapshots;
* ordinary dictionaries, lists, sets, Enums and SCR classes are restored;
* the snapshot loop runs continuously and is flushed during shutdown.

Game modules remain the owners of their state and callbacks.  This module
only supplies durable storage and restores the same objects back into the
owners' stores before polling starts.
"""
from __future__ import annotations

import asyncio
import dataclasses
import enum
import hashlib
import importlib
import inspect
import json
import logging
import math
import time
from dataclasses import dataclass
from typing import Any, Callable

from SCR.database.pool import get_db_pool

logger = logging.getLogger(__name__)

_SNAPSHOT_KEY = "all_game_state_v1"
# A snapshot is written only when its contents change.  Ten seconds is a
# safety net for changes that do not explicitly mark a store dirty; it must
# not be confused with a database write interval.
_SNAPSHOT_INTERVAL = 10.0
_snapshot_task: asyncio.Task | None = None
_snapshot_lock = asyncio.Lock()
_last_snapshot_hash: str | None = None


@dataclass(frozen=True)
class StoreSpec:
    """A mutable game store and its owner."""

    name: str
    module: str
    attribute: str


# Keep this list explicit.  It prevents unrelated caches, metrics and
# framework objects from accidentally becoming part of a game snapshot.
STORE_SPECS: tuple[StoreSpec, ...] = (
    StoreSpec("common.game_sessions", "SCR.games.common", "game_sessions"),
    StoreSpec("common.used_questions", "SCR.games.common", "used_questions"),
    StoreSpec("utils.game_sessions", "SCR.utils.timers", "game_sessions"),
    StoreSpec("utils.mahabis_rooms", "SCR.utils.timers", "mahabis_rooms"),
    StoreSpec("utils.tictactoe_rooms", "SCR.utils.timers", "tictactoe_rooms"),
    StoreSpec("utils.rps_rooms", "SCR.utils.timers", "rps_rooms"),
    StoreSpec("utils.quickdraw_rooms", "SCR.utils.timers", "quickdraw_rooms"),
    StoreSpec("utils.used_questions", "SCR.utils.timers", "used_questions"),
    StoreSpec("alchemy.games", "SCR.games.alchemy.game", "_alchemy_games"),
    StoreSpec("animaljamad.channel_games", "SCR.games.animaljamad.game", "_channel_games"),
    StoreSpec("animaljamad.group_games", "SCR.games.animaljamad.game", "_group_games"),
    StoreSpec("channel_quiz.active", "SCR.games.channel_quiz.game", "_active_games"),
    StoreSpec("channel_quiz.pending", "SCR.games.channel_quiz.game", "_pending_setups"),
    StoreSpec("channel_quiz.sessions", "SCR.games.channel_quiz.game", "_sessions"),
    StoreSpec("checkers.rooms", "SCR.games.checkers.game", "checkers_rooms"),
    StoreSpec("connectfour.rooms", "SCR.games.connectfour.game", "connectfour_rooms"),
    StoreSpec("duel.rooms", "SCR.games.duel.game", "duel_manager.rooms"),
    StoreSpec("duel.user_rooms", "SCR.games.duel.game", "duel_manager.user_rooms"),
    StoreSpec("hideseek.games", "SCR.games.hideseek.game", "hs_manager.games"),
    StoreSpec("hideseek.inline_games", "SCR.games.hideseek.game", "hs_manager.inline_games"),
    StoreSpec("mahabis.rooms", "SCR.games.mahabis.game", "mahabis_rooms"),
    StoreSpec("mostlikely.games", "SCR.games.mostlikely.game", "active_games"),
    StoreSpec("quickdraw.rooms", "SCR.games.quickdraw.game", "quickdraw_rooms"),
    StoreSpec("rps.rooms", "SCR.games.rps.game", "rps_rooms"),
    StoreSpec("spy.games", "SCR.games.spy.game", "spy_manager.games"),
    StoreSpec("tictactoe.rooms", "SCR.games.tictactoe.game", "tictactoe_rooms"),
    StoreSpec("tictactoe.inline_rooms", "SCR.games.tictactoe.game", "inline_ttt_rooms"),
    StoreSpec("xo8.rooms", "SCR.games.xo8.game", "xo8_rooms"),
    StoreSpec("matchmaking.queues", "SCR.games.matchmaking_manager", "matchmaking_manager.queues"),
    StoreSpec("matchmaking.active_players", "SCR.games.matchmaking_manager", "matchmaking_manager.active_players"),
    StoreSpec("matchmaking.active_matches", "SCR.games.matchmaking_manager", "matchmaking_manager.active_matches"),
    StoreSpec("inline.pending_rooms", "SCR.handlers.inline_games._state", "inline_pending_rooms"),
    StoreSpec("inline.connectfour_rooms", "SCR.handlers.inline_connectfour", "inline_c4_rooms"),
    StoreSpec("inline.active_games", "SCR.handlers.inline_games._state", "inline_active_games"),
    StoreSpec("inline.ms_games", "SCR.handlers.inline_games._state", "inline_ms_games"),
    StoreSpec("inline.mill_games", "SCR.handlers.inline_games._state", "inline_mill_games"),
    StoreSpec("inline.checkers_games", "SCR.handlers.inline_games._state", "inline_checkers_games"),
    StoreSpec("inline.xo8_games", "SCR.handlers.inline_games._state", "inline_xo8_games"),
    StoreSpec("inline.quiz_games", "SCR.handlers.inline_games._state", "inline_quiz_games"),
    StoreSpec("inline.multiquiz_games", "SCR.handlers.inline_games._state", "inline_multiquiz_games"),
    StoreSpec("inline.roulette_games", "SCR.handlers.inline_games._state", "inline_roulette_games"),
    StoreSpec("inline.ahkam_games", "SCR.handlers.inline_games._state", "inline_ahkam_games"),
    StoreSpec("inline.group_games", "SCR.handlers.inline_games._helpers_group", "inline_group_games"),
    StoreSpec("inline.fun_rooms", "SCR.handlers.inline_games._helpers_fun", "inline_fun_rooms"),
    StoreSpec("rematch.pending", "SCR.handlers.rematch", "pending_rematch_requests"),
    StoreSpec("rematch.other_game", "SCR.handlers.rematch", "pending_other_game_requests"),
)


def _is_runtime_value(value: Any) -> bool:
    """Return True for values that cannot/should not cross a restart."""
    if isinstance(value, (asyncio.Task, asyncio.Future)):
        return True
    if isinstance(value, (asyncio.Lock, asyncio.Event, asyncio.Queue, asyncio.Semaphore)):
        return True
    if inspect.isawaitable(value) or inspect.iscoroutine(value):
        return True
    if inspect.isroutine(value) or inspect.ismodule(value):
        return True
    # aiogram and database objects are runtime resources, never game data.
    module = getattr(type(value), "__module__", "")
    if module.startswith(("aiogram.", "aiohttp.", "aiosqlite.")):
        return True
    return False


def _qualified_type(value: Any) -> str:
    cls = type(value)
    return f"{cls.__module__}:{cls.__qualname__}"


def _encode(value: Any, seen: set[int] | None = None) -> Any:
    """Encode game data into JSON-compatible data without runtime handles."""
    if seen is None:
        seen = set()
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if _is_runtime_value(value):
        return None

    # Enum members are immutable singletons.  They are commonly shared by
    # many game objects, so they must be encoded before the cycle detector;
    # otherwise the second object using the same enum silently loses its
    # attribute (for example HideSeekGame.phase).
    if isinstance(value, enum.Enum):
        return {
            "__kind__": "enum",
            "type": _qualified_type(value),
            "value": _encode(value.value, seen),
        }

    object_id = id(value)
    if isinstance(value, (dict, list, tuple, set)) or hasattr(value, "__dict__"):
        if object_id in seen:
            # Cycles are not meaningful game state and are unsafe to persist.
            return None
        seen.add(object_id)

    if isinstance(value, dict):
        return {
            "__kind__": "dict",
            "items": [
                [_encode(key, seen), _encode(item, seen)]
                for key, item in value.items()
            ],
        }
    if isinstance(value, list):
        return {"__kind__": "list", "items": [_encode(item, seen) for item in value]}
    if isinstance(value, tuple):
        return {"__kind__": "tuple", "items": [_encode(item, seen) for item in value]}
    if isinstance(value, set):
        return {"__kind__": "set", "items": [_encode(item, seen) for item in value]}
    if dataclasses.is_dataclass(value) or hasattr(value, "__dict__"):
        attrs = {}
        for key, item in vars(value).items():
            # Tasks/locks are caught by value inspection; this name filter also
            # covers stale task placeholders and future runtime handles.
            if key == "lock" or key.endswith(("_task", "_timer", "_lock", "mutex")):
                # Preserve the attribute itself so code that accesses
                # ``room.turn_timer`` or ``game.search_lock`` after restore
                # still sees the expected runtime placeholder.
                attrs[key] = None
                continue
            encoded = _encode(item, seen)
            if encoded is not None or item is None:
                attrs[key] = encoded
        return {"__kind__": "object", "type": _qualified_type(value), "attrs": attrs}

    # Unsupported values should not make the whole game snapshot fail.
    return None


def _resolve_type(path: str) -> type | None:
    try:
        module_name, qualname = path.split(":", 1)
        obj: Any = importlib.import_module(module_name)
        for part in qualname.split("."):
            obj = getattr(obj, part)
        return obj
    except Exception:
        return None


def _decode(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if not isinstance(value, dict):
        return value
    kind = value.get("__kind__")
    if kind == "enum":
        cls = _resolve_type(value.get("type", ""))
        try:
            return cls(_decode(value.get("value")))
        except Exception:
            return _decode(value.get("value"))
    if kind == "dict":
        return {
            _decode(pair[0]): _decode(pair[1])
            for pair in value.get("items", [])
            if isinstance(pair, list) and len(pair) == 2
        }
    if kind == "list":
        return [_decode(item) for item in value.get("items", [])]
    if kind == "tuple":
        return tuple(_decode(item) for item in value.get("items", []))
    if kind == "set":
        return set(_decode(item) for item in value.get("items", []))
    if kind == "object":
        cls = _resolve_type(value.get("type", ""))
        if cls is None:
            return _decode(value.get("attrs", {}))
        try:
            obj = cls.__new__(cls)
            for key, item in value.get("attrs", {}).items():
                setattr(obj, key, _decode(item))
            return obj
        except Exception:
            return _decode(value.get("attrs", {}))
    return {key: _decode(item) for key, item in value.items()}


def _restore_runtime_handles(value: Any, seen: set[int] | None = None) -> Any:
    """Recreate lightweight runtime primitives omitted from the snapshot."""
    # Enum members expose an internal __dict__ containing references back to
    # their class.  Walking that implementation detail causes an infinite
    # recursion during startup (notably for HideSeekPhase).
    if isinstance(value, enum.Enum):
        return value

    if seen is None:
        seen = set()

    if isinstance(value, (dict, list, tuple, set)) or hasattr(value, "__dict__"):
        object_id = id(value)
        if object_id in seen:
            return value
        seen.add(object_id)

    if isinstance(value, dict):
        for key, item in list(value.items()):
            if isinstance(key, str) and (
                key == "lock" or key.endswith(("_lock", "mutex"))
            ):
                value[key] = asyncio.Lock()
            else:
                value[key] = _restore_runtime_handles(item, seen)
        return value
    if isinstance(value, list):
        return [_restore_runtime_handles(item, seen) for item in value]
    if isinstance(value, tuple):
        return tuple(_restore_runtime_handles(item, seen) for item in value)
    if isinstance(value, set):
        return {_restore_runtime_handles(item, seen) for item in value}
    if hasattr(value, "__dict__"):
        for key, item in vars(value).items():
            if key == "lock" or key.endswith(("_lock", "mutex")):
                setattr(value, key, asyncio.Lock())
            elif item is not None:
                setattr(value, key, _restore_runtime_handles(item, seen))
        return value
    return value


def _resolve_owner(spec: StoreSpec) -> tuple[Any, str] | None:
    try:
        owner: Any = importlib.import_module(spec.module)
        parts = spec.attribute.split(".")
        for part in parts[:-1]:
            owner = getattr(owner, part)
        return owner, parts[-1]
    except Exception as exc:
        logger.debug("game state owner unavailable for %s: %s", spec.name, exc)
        return None


def _collect_snapshot() -> dict[str, Any]:
    stores: dict[str, Any] = {}
    for spec in STORE_SPECS:
        resolved = _resolve_owner(spec)
        if resolved is None:
            continue
        owner, attr = resolved
        try:
            stores[spec.name] = _encode(getattr(owner, attr))
        except Exception:
            logger.exception("Failed to encode game store %s", spec.name)
    return {
        "version": 1,
        "stores": stores,
    }


async def _write_snapshot(snapshot: dict[str, Any], *, force: bool = False) -> bool:
    global _last_snapshot_hash
    payload = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
    # Do not include a changing timestamp in the snapshot payload.  A stable
    # digest prevents rewriting a multi-megabyte SQLite row when no game state
    # changed.
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    if not force and digest == _last_snapshot_hash:
        return False
    async with _snapshot_lock:
        try:
            pool = await get_db_pool()
            async with pool.write_connection() as conn:
                await conn.execute(
                    """
                    INSERT INTO game_state_snapshots (snapshot_key, payload, updated_at)
                    VALUES (?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(snapshot_key) DO UPDATE SET
                        payload=excluded.payload,
                        updated_at=CURRENT_TIMESTAMP
                    """,
                    (_SNAPSHOT_KEY, payload),
                )
                await conn.commit()
            _last_snapshot_hash = digest
            return True
        except Exception:
            logger.exception("Failed to persist game state snapshot")
            return False


async def persist_game_state(*, force: bool = False) -> bool:
    """Persist a point-in-time snapshot of every registered game store."""
    return await _write_snapshot(_collect_snapshot(), force=force)


async def restore_game_state() -> dict[str, int]:
    """Restore stores from the latest snapshot. Returns a small audit summary."""
    try:
        pool = await get_db_pool()
        async with pool.connection() as conn:
            async with conn.execute(
                "SELECT payload FROM game_state_snapshots WHERE snapshot_key = ?",
                (_SNAPSHOT_KEY,),
            ) as cur:
                row = await cur.fetchone()
        if not row:
            return {"stores": 0, "records": 0}
        snapshot = json.loads(row[0])
    except Exception:
        logger.exception("Failed to read game state snapshot")
        return {"stores": 0, "records": 0}

    restored = 0
    records = 0
    for spec in STORE_SPECS:
        if spec.name not in snapshot.get("stores", {}):
            continue
        resolved = _resolve_owner(spec)
        if resolved is None:
            continue
        owner, attr = resolved
        try:
            data = _restore_runtime_handles(_decode(snapshot["stores"][spec.name]))
            current = getattr(owner, attr)
            if isinstance(current, dict) and isinstance(data, dict):
                current.clear()
                current.update(data)
            elif isinstance(current, list) and isinstance(data, list):
                current[:] = data
            elif isinstance(current, set) and isinstance(data, set):
                current.clear()
                current.update(data)
            else:
                setattr(owner, attr, data)
            restored += 1
            records += len(data) if hasattr(data, "__len__") else 1
        except Exception:
            logger.exception("Failed to restore game store %s", spec.name)
    return {"stores": restored, "records": records}


async def _snapshot_loop() -> None:
    while True:
        try:
            await asyncio.sleep(_SNAPSHOT_INTERVAL)
            await persist_game_state()
        except asyncio.CancelledError:
            return
        except Exception:
            logger.exception("Game state snapshot loop failed")


def start_game_state_persistence() -> None:
    """Start the continuous snapshot loop once the event loop is running."""
    global _snapshot_task
    if _snapshot_task is None or _snapshot_task.done():
        _snapshot_task = asyncio.create_task(
            _snapshot_loop(), name="durable_game_state_snapshots"
        )


async def stop_game_state_persistence() -> None:
    """Flush the final state and stop the background snapshot loop."""
    global _snapshot_task
    if _snapshot_task is not None:
        _snapshot_task.cancel()
        try:
            await _snapshot_task
        except asyncio.CancelledError:
            pass
        _snapshot_task = None
    await persist_game_state(force=True)


def state_store_count() -> int:
    return len(STORE_SPECS)


def _schedule_task(coro, *, owner: Any = None, attribute: str | None = None):
    """Create a tracked task and optionally put it back on its game object."""
    from SCR.core.bg_tasks import bg_task

    task = bg_task(coro)
    if owner is not None and attribute:
        try:
            if isinstance(owner, dict):
                owner[attribute] = task
            else:
                setattr(owner, attribute, task)
        except Exception:
            pass
    return task


async def rearm_game_timers() -> int:
    """Recreate timers that cannot survive a process boundary.

    The durable snapshot intentionally removes Task objects.  The game data
    remains authoritative; this function only reconnects the existing timeout
    handlers to that data.  Each handler still validates the current phase and
    room id before changing anything, so it is safe when a player has already
    moved while startup was finishing.
    """
    restored = 0

    async def _rooms(module_name: str, store_name: str):
        nonlocal restored
        try:
            module = importlib.import_module(module_name)
            rooms = getattr(module, store_name)
            start_lobby = getattr(module, "start_lobby_timer")
            start_turn = getattr(module, "start_turn_timer")
        except Exception:
            return
        for room_id, room in list(rooms.items()):
            if not isinstance(room, dict):
                continue
            chat_id = room.get("chat_id")
            message_id = room.get("message_id") or room.get("player1_message_id")
            if chat_id is None or message_id is None:
                continue
            if room.get("player2") is None:
                start_lobby(room_id, chat_id, message_id, preserve_deadline=True)
            elif room.get("current_turn") is not None or room.get("phase") in {
                "playing", "hiding", "guessing", "started"
            }:
                start_turn(room_id, chat_id, message_id, preserve_deadline=True)
            else:
                continue
            restored += 1

    # Group/online room games.  The handlers use the persisted board, players
    # and phase; no new room or match is created here.
    await _rooms("SCR.games.tictactoe.game", "tictactoe_rooms")
    await _rooms("SCR.games.rps.game", "rps_rooms")
    await _rooms("SCR.games.mahabis.game", "mahabis_rooms")
    await _rooms("SCR.games.checkers.game", "checkers_rooms")

    try:
        xo8 = importlib.import_module("SCR.games.xo8.game")
        for room_id, room in list(xo8.xo8_rooms.items()):
            if room.get("player2") is None:
                xo8._start_lobby_timer(room_id, preserve_deadline=True)
            elif room.get("current_turn") is not None:
                xo8._start_turn_timer(room_id, preserve_deadline=True)
            else:
                continue
            restored += 1
    except Exception:
        logger.debug("xo8 timer rearm skipped", exc_info=True)

    try:
        qd = importlib.import_module("SCR.games.quickdraw.game")
        for room_id, room in list(qd.quickdraw_rooms.items()):
            if not room.get("finished"):
                _schedule_task(qd.quickdraw_online_timeout(room_id))
                restored += 1
    except Exception:
        logger.debug("quickdraw timer rearm skipped", exc_info=True)

    try:
        ml = importlib.import_module("SCR.games.mostlikely.game")
        for chat_id, game in list(ml.active_games.items()):
            if game.phase == "lobby":
                game.lobby_task = _schedule_task(ml._lobby_timer(chat_id))
                restored += 1
            elif game.phase == "voting":
                game.voting_task = _schedule_task(ml._voting_timer(chat_id))
                restored += 1
    except Exception:
        logger.debug("mostlikely timer rearm skipped", exc_info=True)

    try:
        spy = importlib.import_module("SCR.games.spy.game")
        for game in spy.spy_manager.games.values():
            phase = getattr(game, "phase", None)
            if getattr(phase, "value", phase) == "waiting":
                spy._start_spy_lobby_timer(game)
                restored += 1
    except Exception:
        logger.debug("spy timer rearm skipped", exc_info=True)

    try:
        alchemy = importlib.import_module("SCR.games.alchemy.game")
        for chat_id, game in list(alchemy._alchemy_games.items()):
            if game.get("phase") == "lobby":
                game["lobby_task"] = _schedule_task(alchemy._lobby_timeout(chat_id))
                restored += 1
            elif game.get("phase") == "playing":
                game["turn_task"] = _schedule_task(alchemy._turn_timeout(chat_id))
                restored += 1
    except Exception:
        logger.debug("alchemy timer rearm skipped", exc_info=True)

    try:
        inline_state = importlib.import_module("SCR.handlers.inline_games._state")
        xo8_helper = importlib.import_module("SCR.handlers.inline_games._helpers_xo8")
        for short_id, game in list(inline_state.inline_xo8_games.items()):
            if not game.get("finished"):
                xo8_helper._xo8_start_timeout(short_id, importlib.import_module(
                    "SCR.games.common"
                ).get_bot())
                restored += 1
    except Exception:
        logger.debug("inline xo8 timer rearm skipped", exc_info=True)

    try:
        c4 = importlib.import_module("SCR.handlers.inline_connectfour")
        c4_bot = importlib.import_module("SCR.games.common").get_bot()
        for room_id, room in list(c4.inline_c4_rooms.items()):
            if room.get("status") == "waiting":
                c4._start_lobby_timer(room, c4_bot)
                restored += 1
            elif room.get("status") == "playing":
                c4._start_turn_timer(room, c4_bot)
                restored += 1
    except Exception:
        logger.debug("inline connectfour timer rearm skipped", exc_info=True)

    try:
        group_helper = importlib.import_module(
            "SCR.handlers.inline_games._helpers_group"
        )
        restored += group_helper.rearm_group_timers()
    except Exception:
        logger.debug("inline group timer rearm skipped", exc_info=True)

    # Channel Animal Jamad rounds are also persisted, but their asyncio Tasks
    # are intentionally omitted from snapshots. Drop expired rounds and resume
    # only the ones whose original deadline has not passed.
    try:
        animaljamad = importlib.import_module("SCR.games.animaljamad.game")
        channel_games = animaljamad._channel_games
        round_ttl = float(animaljamad.ROUND_DURATION) + 30.0
        now = time.time()
        expired = 0

        for token, game in list(channel_games.items()):
            if not isinstance(game, dict):
                channel_games.pop(token, None)
                expired += 1
                continue

            try:
                started_at = float(game.get("start_time"))
            except (TypeError, ValueError):
                started_at = float("nan")

            if (
                game.get("finished")
                or not math.isfinite(started_at)
                or started_at <= 0
            ):
                channel_games.pop(token, None)
                expired += 1
                continue

            elapsed = max(0.0, now - started_at)
            remaining = round_ttl - elapsed
            if remaining <= 0:
                channel_games.pop(token, None)
                expired += 1
                continue

            timer = game.get("timer")
            if timer is not None:
                is_done = getattr(timer, "done", None)
                if not callable(is_done) or not is_done():
                    continue

            _schedule_task(
                animaljamad._channel_round_timeout(token, delay=remaining),
                owner=game,
                attribute="timer",
            )
            restored += 1

        if expired:
            logger.info(
                "animaljamad channel rounds: removed %s expired snapshot entries",
                expired,
            )
    except Exception:
        logger.debug("animaljamad channel timer rearm skipped", exc_info=True)

    return restored