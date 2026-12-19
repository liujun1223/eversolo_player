"""Unit tests for the Eversolo HTTP API client (no network required)."""

# ruff: noqa: D107, E402

import asyncio
from pathlib import Path
import sys
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from custom_components.eversolo_player import EversoloPlayer
from custom_components.eversolo_player.const import (
    API_GET_PLAY_QUEUE,
    API_PLAY_MUSIC,
    API_PLAY_OR_PAUSE,
    PLAY_MODE_SEQUENTIAL,
    PLAY_MUSIC_TYPE_QUEUE,
    STATE_PAUSED,
    STATE_PLAYING,
)


class RecordingPlayer(EversoloPlayer):
    """EversoloPlayer with the HTTP layer replaced by a recorder."""

    def __init__(self) -> None:
        super().__init__("127.0.0.1")
        self.calls: list[tuple[str, dict[str, Any] | None]] = []
        self.response: dict[str, Any] | None = {"status": 200}

    async def _api_get(
        self, path: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any] | None:
        self.calls.append((path, params))
        return self.response


def test_state_codes_match_documented_firmware() -> None:
    """HA playing/paused must match the device's getState codes."""
    assert STATE_PLAYING == 3
    assert STATE_PAUSED == 4


def test_get_state_caches_state_and_loop_mode() -> None:
    """get_state keeps the state and loop model for the next command."""
    player = RecordingPlayer()
    player.response = {"state": 3, "loopModel": 2, "playingMusic": {"id": 1}}

    data = asyncio.run(player.get_state())

    assert data is not None
    assert player.state == STATE_PLAYING
    assert player.loop_mode == 2


def test_get_play_queue_uses_start_and_count_params() -> None:
    """The queue request passes pagination to the API instead of a path string."""
    player = RecordingPlayer()
    player.response = {"start": 10, "count": 10, "total": 25, "array": []}

    queue = asyncio.run(player.get_play_queue(start=10, count=10))

    assert queue is not None
    assert player.calls[-1] == (
        API_GET_PLAY_QUEUE,
        {"start": 10, "count": 10},
    )


def test_get_play_queue_all_omits_pagination_when_requested() -> None:
    """count=-1 from the first entry keeps the old all-items request."""
    player = RecordingPlayer()
    player.response = {"total": 25, "array": []}

    asyncio.run(player.get_play_queue(start=0, count=-1))

    assert player.calls[-1] == (API_GET_PLAY_QUEUE, None)


def test_play_queue_item_sends_documented_params() -> None:
    """Playing a queue entry uses playMusic type=0 and the item identifiers."""
    player = RecordingPlayer()
    player.loop_mode = 2

    ok = asyncio.run(
        player.play_queue_item(
            music_id=-1174161370,
            music_type=3,
            track_index=4,
            sort=0,
        )
    )

    assert ok is True
    path, params = player.calls[-1]
    assert path == API_PLAY_MUSIC == "/MusicControl/v2/playMusic"
    assert params is not None
    assert params["type"] == PLAY_MUSIC_TYPE_QUEUE == 0
    assert params["id"] == -1
    assert params["musicId"] == -1174161370
    assert params["musicType"] == 3
    assert params["trackIndex"] == 4
    assert params["sort"] == 0
    assert params["playMode"] == 2
    assert params["isSkipPlay"] == "false"


@pytest.mark.parametrize(
    ("loop_mode", "expected_play_mode"),
    [
        (None, PLAY_MODE_SEQUENTIAL),
        (0, 0),
        (1, 1),
        (2, 2),
        (3, 3),
    ],
)
def test_play_queue_item_play_mode(
    loop_mode: int | None, expected_play_mode: int
) -> None:
    """Use the current loop model when known, otherwise sequential playback."""
    player = RecordingPlayer()
    player.loop_mode = loop_mode

    asyncio.run(player.play_queue_item(music_id=42, music_type=1, track_index=0))

    params = player.calls[-1][1]
    assert params is not None
    assert params["playMode"] == expected_play_mode


def test_play_queue_item_failure_returns_false() -> None:
    """An HTTP/API error is reported as a failed play call."""
    player = RecordingPlayer()
    player.response = None

    assert (
        asyncio.run(player.play_queue_item(music_id=42, music_type=1, track_index=0))
        is False
    )


def test_play_and_pause_use_known_state_without_precheck() -> None:
    """A cached state means one request (playOrPause), not getState+toggle."""
    player = RecordingPlayer()

    assert asyncio.run(player.play(STATE_PAUSED)) is True
    assert player.calls == [(API_PLAY_OR_PAUSE, None)]

    player.calls.clear()
    assert asyncio.run(player.pause(STATE_PLAYING)) is True
    assert player.calls == [(API_PLAY_OR_PAUSE, None)]


@pytest.mark.parametrize("state", [STATE_PLAYING, 0])
def test_play_is_noop_when_already_playing_or_loading(state: int) -> None:
    """No redundant toggle is sent when playback is already active."""
    player = RecordingPlayer()

    assert asyncio.run(player.play(state)) is True
    assert player.calls == []


@pytest.mark.parametrize("state", [STATE_PAUSED, 1])
def test_pause_is_noop_when_not_playing(state: int) -> None:
    """No redundant toggle is sent when there is nothing to pause."""
    player = RecordingPlayer()

    assert asyncio.run(player.pause(state)) is True
    assert player.calls == []
