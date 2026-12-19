"""Unit tests for the Eversolo HTTP API client (no network required)."""

# ruff: noqa: D107, E402

import asyncio
from pathlib import Path
import sys
from typing import Any
from unittest.mock import MagicMock

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import custom_components.eversolo_player as integration
from custom_components.eversolo_player import EversoloPlayer
from custom_components.eversolo_player.const import (
    API_GET_PLAY_QUEUE,
    API_PLAY_MUSIC,
    API_PLAY_OR_PAUSE,
    API_SENDKEY_PREFIX,
    API_SET_POWER_OPTION,
    PLAY_MODE_SEQUENTIAL,
    PLAY_MUSIC_TYPE_QUEUE,
    POWER_TAG_POWEROFF,
    SENDKEY_POWER_OFF,
    SENDKEY_POWER_ON,
    STATE_PAUSED,
    STATE_PLAYING,
)


class RecordingPlayer(EversoloPlayer):
    """EversoloPlayer with the HTTP layer replaced by a recorder."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 9529,
        mac_address: str | None = None,
    ) -> None:
        super().__init__(host, port, mac_address)
        self.calls: list[tuple[str, dict[str, Any] | None]] = []
        self.timeouts: list[float | None] = []
        self.response: dict[str, Any] | None = {"status": 200}
        self.responses: list[dict[str, Any] | None] | None = None

    async def _api_get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any] | None:
        self.calls.append((path, params))
        self.timeouts.append(timeout)
        if self.responses is not None:
            return self.responses.pop(0)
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


def test_get_state_failure_marks_device_unavailable() -> None:
    """A failed poll must not leave the client claiming to be online."""
    player = RecordingPlayer()
    player.response = None
    player.available = True

    assert asyncio.run(player.get_state()) is None
    assert player.available is False


def test_get_state_preserves_saved_mac_when_not_returned() -> None:
    """A payload without net_mac keeps the saved MAC for Wake-on-LAN."""
    player = RecordingPlayer()
    player.mac_address = "80:0A:80:5C:FF:B3"
    player.response = {"state": 3, "loopModel": 0, "deviceInfo": {}}

    asyncio.run(player.get_state())

    assert player.mac_address == "80:0A:80:5C:FF:B3"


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


def test_power_off_uses_documented_power_option() -> None:
    """Power off sends setPowerOption with tag=poweroff."""
    player = RecordingPlayer()

    assert asyncio.run(player.power_off()) is True
    assert player.calls == [
        (API_SET_POWER_OPTION, {"tag": POWER_TAG_POWEROFF})
    ]


def test_power_off_falls_back_to_sendkey() -> None:
    """If setPowerOption fails, try the documented Case-sensitive power key."""
    player = RecordingPlayer()
    player.responses = [None, {"status": 200}]

    assert asyncio.run(player.power_off()) is True
    assert player.calls[-1][0] == (
        f"{API_SENDKEY_PREFIX}?key={SENDKEY_POWER_OFF}"
    )


def test_get_power_options() -> None:
    """The power option list from getPowerOption is exposed to callers."""
    player = RecordingPlayer()
    player.response = {
        "status": 200,
        "data": [{"name": "关机", "tag": "poweroff"}],
    }

    assert asyncio.run(player.get_power_options()) == [
        {"name": "关机", "tag": "poweroff"}
    ]


def test_wake_on_lan_broadcasts_to_wired_mac(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WOL sends the magic packet to limited and /24 directed broadcast."""
    player = EversoloPlayer("192.168.110.2", 9529, "80:0A:80:5C:FF:B3")
    sent: list[tuple[str, str, str]] = []
    fake_send = MagicMock(
        side_effect=lambda mac, *, broadcast, source_ip: sent.append(
            (mac, broadcast, source_ip)
        )
        or 102
    )
    monkeypatch.setattr(integration, "local_ip_for", lambda host: "192.168.110.36")
    monkeypatch.setattr(integration, "send_magic_packet", fake_send)

    assert asyncio.run(player.wake_on_lan()) is True
    assert sent == [
        ("80:0A:80:5C:FF:B3", "255.255.255.255", "192.168.110.36"),
        ("80:0A:80:5C:FF:B3", "192.168.110.255", "192.168.110.36"),
    ]


def test_wake_on_lan_without_mac_fails_cleanly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without a saved MAC there is nothing to wake; no socket is opened."""
    player = EversoloPlayer("192.168.110.2", 9529)
    fake_send = MagicMock()
    monkeypatch.setattr(integration, "send_magic_packet", fake_send)

    assert asyncio.run(player.wake_on_lan()) is False
    fake_send.assert_not_called()


def test_power_on_sends_wol_and_short_timeout_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Power on sends WOL and a short best-effort Key.PowerOn."""
    player = RecordingPlayer("192.168.110.2", 9529, "80:0A:80:5C:FF:B3")
    fake_send = MagicMock(return_value=102)
    monkeypatch.setattr(integration, "local_ip_for", lambda host: "192.168.110.36")
    monkeypatch.setattr(integration, "send_magic_packet", fake_send)

    assert asyncio.run(player.power_on()) is True
    assert fake_send.call_count == 2
    assert player.calls[-1][0] == f"{API_SENDKEY_PREFIX}?key={SENDKEY_POWER_ON}"
    assert player.timeouts[-1] == 0.3


def test_power_on_without_wol_uses_key() -> None:
    """When no MAC is known, the HTTP power key is still attempted."""
    player = RecordingPlayer()

    assert asyncio.run(player.power_on()) is True
    assert player.calls == [
        (f"{API_SENDKEY_PREFIX}?key={SENDKEY_POWER_ON}", None)
    ]


def test_play_and_pause_use_known_state_without_precheck() -> None:
    """A cached state means one request (playOrPause), not getState+toggle."""
    player = RecordingPlayer()

    assert asyncio.run(player.play(STATE_PAUSED)) is True
    assert player.calls == [(API_PLAY_OR_PAUSE, None)]

    player.calls.clear()
    assert asyncio.run(player.pause(STATE_PLAYING)) is True
    assert player.calls == [(API_PLAY_OR_PAUSE, None)]


def test_play_is_noop_when_already_playing() -> None:
    """No redundant toggle is sent when playback is already active."""
    player = RecordingPlayer()

    assert asyncio.run(player.play(STATE_PLAYING)) is True
    assert player.calls == []


@pytest.mark.parametrize("state", [0, STATE_PAUSED, 1])
def test_play_toggles_when_not_playing(state: int) -> None:
    """Paused, stopped, or boot-ready (state 0) all start via playOrPause."""
    player = RecordingPlayer()

    assert asyncio.run(player.play(state)) is True
    assert player.calls == [(API_PLAY_OR_PAUSE, None)]


@pytest.mark.parametrize("state", [STATE_PAUSED, 1])
def test_pause_is_noop_when_not_playing(state: int) -> None:
    """No redundant toggle is sent when there is nothing to pause."""
    player = RecordingPlayer()

    assert asyncio.run(player.pause(state)) is True
    assert player.calls == []
