import asyncio

from SCR.core.game_state import (
    _decode,
    _encode,
    _restore_runtime_handles,
)
from SCR.games.matchmaking_manager import Match, MatchPlayer, MatchStatus
from SCR.games.spy.game import SpyGame


def test_game_state_codec_preserves_game_objects_and_enums():
    match = Match(
        match_id="m1",
        game_type="tictactoe",
        player1=MatchPlayer(1, "one", "One", 1.0),
        player2=MatchPlayer(2, "two", "Two", 2.0),
        status=MatchStatus.STARTED,
        created_at=3.0,
    )
    restored = _decode(_encode({"match": match, "players": {1, 2}}))

    assert isinstance(restored["match"], Match)
    assert restored["match"].status is MatchStatus.STARTED
    assert restored["match"].player2.user_id == 2
    assert restored["players"] == {1, 2}


def test_game_state_codec_rebuilds_runtime_locks_and_removes_tasks():
    async def make_task():
        return asyncio.current_task()

    task = asyncio.run(make_task())
    original = {
        "lock": asyncio.Lock(),
        "nested": {"_lock": asyncio.Lock()},
        "timer_task": task,
        "board": ["❌", "⬜", "⭕"],
    }
    restored = _restore_runtime_handles(_decode(_encode(original)))

    assert isinstance(restored["lock"], asyncio.Lock)
    assert isinstance(restored["nested"]["_lock"], asyncio.Lock)
    assert restored["timer_task"] is None
    assert restored["board"] == ["❌", "⬜", "⭕"]


def test_game_state_codec_preserves_custom_game_instances():
    game = SpyGame(100, 200, 300, "creator")
    game.add_player(300, "creator", "Creator")
    game.players[300].votes = 2
    restored = _decode(_encode(game))

    assert isinstance(restored, SpyGame)
    assert restored.chat_id == 100
    assert restored.players[300].votes == 2
    assert restored.lobby_timer is None