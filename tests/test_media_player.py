"""Unit tests for the Eversolo media player entity (no network required)."""

# ruff: noqa: D102, D107, E402, I001, SLF001

import asyncio
import copy
from pathlib import Path
import sys
import time
from typing import Any
from unittest.mock import MagicMock

from homeassistant.components.media_player import MediaPlayerState
from homeassistant.exceptions import HomeAssistantError
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from custom_components.eversolo_player import media_player as mp
from custom_components.eversolo_player.const import (
    STATE_PAUSED,
    STATE_PLAYING,
)


def _make_queue(total: int) -> list[dict[str, Any]]:
    """Build a queue with a mix of positive and negative song ids."""
    return [
        {
            "id": 500 - i * 50,
            "type": 3,
            "title": f"Track {i}",
            "artist": f"Artist {i}",
            "album": f"Album {i}",
            "duration": 200000 + i,
            "albumArt": f"http://art.example/{i}.jpg",
            "sampleRate": "44100",
            "sort": 0,
        }
        for i in range(total)
    ]


def _make_state(
    code: int,
    music_id: int,
    title: str,
    position: int = 5000,
    duration: int = 200000,
) -> dict[str, Any]:
    """Build a minimal getState payload."""
    return {
        "state": code,
        "position": position,
        "duration": duration,
        "loopModel": 2,
        "playingMusic": {
            "id": music_id,
            "type": 3,
            "title": title,
            "artist": "Old Artist",
            "album": "Old Album",
            "albumArt": "http://art.example/old.jpg",
        },
        "volumeData": {
            "maxVolume": 200,
            "currenttVolume": 100,
            "isMute": False,
        },
        "deviceInfo": {},
    }


class FakeDevice:
    """In-memory stand-in for EversoloPlayer."""

    def __init__(self, queue: list[dict[str, Any]], current: dict[str, Any]) -> None:
        self.available = True
        self.model = "DMP-A6"
        self.sw_version = "v1.6.40"
        self.device_name = "DMP-A6-Test"
        self.mac_address = "00:11:22:33:44:55"
        self.host = "127.0.0.1"
        self.port = 9529
        self.queue = queue
        self.current = current
        self.ignore_count = False
        self.get_state_calls = 0
        self.queue_calls: list[tuple[int, int]] = []
        self.play_queue_calls: list[dict[str, Any]] = []
        self.toggle_calls = 0
        self.next_calls = 0
        self.play_queue_result = True
        self.toggle_result = True
        self.next_result = True

    async def get_state(self) -> dict[str, Any]:
        self.get_state_calls += 1
        return copy.deepcopy(self.current)

    async def get_play_queue(
        self, start: int = 0, count: int = 10
    ) -> dict[str, Any]:
        self.queue_calls.append((start, count))
        items = self.queue[start:] if self.ignore_count else self.queue[start : start + count]
        return {
            "start": start,
            "count": count,
            "total": len(self.queue),
            "array": copy.deepcopy(items),
        }

    async def play_queue_item(
        self,
        music_id: int,
        music_type: int = 1,
        track_index: int = -1,
        *,
        sort: int = 0,
        play_mode: int | None = None,
    ) -> bool:
        self.play_queue_calls.append(
            {
                "music_id": music_id,
                "music_type": music_type,
                "track_index": track_index,
                "sort": sort,
                "play_mode": play_mode,
            }
        )
        return self.play_queue_result

    async def play_or_pause(self) -> bool:
        self.toggle_calls += 1
        return self.toggle_result

    async def next_track(self) -> bool:
        self.next_calls += 1
        return self.next_result

    async def previous_track(self) -> bool:
        return True

    async def volume_up(self) -> bool:
        return True

    async def volume_down(self) -> bool:
        return True

    async def mute(self) -> bool:
        return True

    async def power_on(self) -> bool:
        return True


def _make_entity(
    device: FakeDevice, *, patch_schedule: bool = True
) -> mp.EversoloMediaPlayer:
    """Create an entity whose HA side effects are captured instead of run."""
    entity = mp.EversoloMediaPlayer("entry", device)  # type: ignore[arg-type]
    entity.async_write_ha_state = MagicMock()  # type: ignore[method-assign]
    if patch_schedule:
        entity._schedule_next_poll = MagicMock()  # type: ignore[method-assign]
    return entity


def _tracks(page: dict[str, Any]) -> list[dict[str, Any]]:
    return [child for child in page["children"] if child["can_play"]]


def _navs(page: dict[str, Any]) -> list[dict[str, Any]]:
    return [child for child in page["children"] if child["can_expand"]]


def test_browse_paginates_ten_items_per_page() -> None:
    """A 25 item queue becomes pages 1-10, 11-20 and 21-25."""
    queue = _make_queue(25)
    device = FakeDevice(queue, _make_state(STATE_PAUSED, 999, "Old Song"))
    entity = _make_entity(device)

    async def scenario() -> None:
        page1 = await entity.async_browse_media(None, None)
        assert device.queue_calls[-1] == (0, 10)
        assert len(_tracks(page1)) == 10
        assert [t["title"] for t in _tracks(page1)] == [f"Track {i}" for i in range(10)]
        assert "第 1/3 页" in page1["title"]
        assert "1-10 / 25" in page1["title"]
        navs1 = _navs(page1)
        assert len(navs1) == 1
        assert navs1[0]["media_content_id"] == "eversolo://queue?start=10"
        assert "下一页" in navs1[0]["title"]
        first_track = _tracks(page1)[0]
        assert first_track["can_play"] is True
        assert first_track["can_expand"] is False
        assert first_track["media_content_type"] == "music"
        assert first_track["thumbnail"] == "http://art.example/0.jpg"
        assert "index=0" in first_track["media_content_id"]
        assert "type=3" in first_track["media_content_id"]

        page2 = await entity.async_browse_media(
            "music", navs1[0]["media_content_id"]
        )
        assert device.queue_calls[-1] == (10, 10)
        assert len(_tracks(page2)) == 10
        assert [t["title"] for t in _tracks(page2)] == [
            f"Track {i}" for i in range(10, 20)
        ]
        assert "第 2/3 页" in page2["title"]
        navs2 = _navs(page2)
        assert len(navs2) == 2
        previous, following = navs2
        assert previous["media_content_id"] == mp.BROWSE_ROOT
        assert "上一页" in previous["title"]
        assert following["media_content_id"] == "eversolo://queue?start=20"
        assert "下一页" in following["title"]
        assert "剩余 5 首" in following["title"]
        assert "index=10" in _tracks(page2)[0]["media_content_id"]

        page3 = await entity.async_browse_media(
            "music", following["media_content_id"]
        )
        assert device.queue_calls[-1] == (20, 10)
        assert len(_tracks(page3)) == 5
        assert [t["title"] for t in _tracks(page3)] == [
            f"Track {i}" for i in range(20, 25)
        ]
        assert "第 3/3 页" in page3["title"]
        assert "21-25 / 25" in page3["title"]
        navs3 = _navs(page3)
        assert len(navs3) == 1
        assert navs3[0]["media_content_id"] == "eversolo://queue?start=10"
        assert "上一页" in navs3[0]["title"]
        assert "index=20" in _tracks(page3)[0]["media_content_id"]

        assert all(len(_tracks(page)) <= 10 for page in (page1, page2, page3))

    asyncio.run(scenario())


@pytest.mark.parametrize("total", [0, 1, 7, 10])
def test_queue_of_ten_or_less_has_no_page_switch(total: int) -> None:
    """No previous/next entries are shown when the whole queue fits on a page."""
    queue = _make_queue(total)
    device = FakeDevice(queue, _make_state(STATE_PAUSED, 999, "Old Song"))
    entity = _make_entity(device)

    async def scenario() -> None:
        page = await entity.async_browse_media(None, None)
        assert len(_tracks(page)) == total
        assert _navs(page) == []
        if total == 0:
            assert page["title"] == "播放队列（空）"
        else:
            assert "第 1/1 页" in page["title"]

    asyncio.run(scenario())


def test_queue_page_never_shows_more_than_ten_items() -> None:
    """Even if the device ignores count, a page is sliced to ten items."""
    queue = _make_queue(25)
    device = FakeDevice(queue, _make_state(STATE_PAUSED, 999, "Old Song"))
    device.ignore_count = True
    entity = _make_entity(device)

    async def scenario() -> None:
        page = await entity.async_browse_media(None, None)

        assert len(_tracks(page)) == 10
        navs = _navs(page)
        assert len(navs) == 1
        assert navs[0]["media_content_id"] == "eversolo://queue?start=10"

    asyncio.run(scenario())


def test_browse_rejects_unknown_media_id() -> None:
    """Unknown browse ids fail instead of silently returning page one."""
    device = FakeDevice(_make_queue(1), _make_state(STATE_PAUSED, 999, "Old Song"))
    entity = _make_entity(device)

    with pytest.raises(mp.BrowseError):
        asyncio.run(entity.async_browse_media(None, "https://example.com/nope"))


def test_state_mapping_playing_and_paused() -> None:
    """Device state 3 is playing and 4 is paused."""
    device = FakeDevice(_make_queue(1), _make_state(STATE_PLAYING, 1, "Song"))
    entity = _make_entity(device)

    async def scenario() -> None:
        await entity._async_poll_state()
        assert entity._attr_state == MediaPlayerState.PLAYING
        assert entity._attr_media_title == "Song"
        assert entity._attr_media_position == 5.0
        assert entity._attr_media_duration == 200.0
        assert entity._attr_volume_level == 0.5

        device.current = _make_state(STATE_PAUSED, 1, "Song")
        await entity._async_poll_state()
        assert entity._attr_state == MediaPlayerState.PAUSED

    asyncio.run(scenario())


def test_click_track_plays_immediately_then_confirms_with_device() -> None:
    """Clicking a queue entry calls playMusic and shows the track at once."""
    queue = _make_queue(25)
    device = FakeDevice(queue, _make_state(STATE_PAUSED, 999, "Old Song"))
    entity = _make_entity(device)

    async def scenario() -> None:
        await entity._async_poll_state()
        assert entity._attr_state == MediaPlayerState.PAUSED
        assert device.get_state_calls == 1
        entity.async_write_ha_state.reset_mock()

        page = await entity.async_browse_media(None, None)
        target_index = 4
        target = queue[target_index]
        child = _tracks(page)[target_index]
        assert child["can_play"] is True

        await entity.async_play_media(
            child["media_content_type"], child["media_content_id"]
        )

        # Command uses the documented playMusic parameters from the clicked row.
        assert device.play_queue_calls == [
            {
                "music_id": target["id"],
                "music_type": 3,
                "track_index": target_index,
                "sort": 0,
                "play_mode": 2,
            }
        ]
        # UI reflects the selected track before any follow-up poll completes.
        assert entity._attr_state == MediaPlayerState.PLAYING
        assert entity._attr_media_title == target["title"]
        assert entity._attr_media_artist == target["artist"]
        assert entity._attr_media_album_name == target["album"]
        assert entity._attr_media_image_url == target["albumArt"]
        assert entity._attr_media_duration == target["duration"] / 1000
        assert entity._attr_media_position == 0.0
        assert entity.async_write_ha_state.called
        assert entity._pending is not None
        assert device.get_state_calls == 1  # no extra awaited getState round-trip
        entity._schedule_next_poll.assert_called_with(0.10)
        assert entity._fast_poll_until > time.monotonic()

        # A stale poll (old track, old paused state) must not flash the old UI.
        await entity._async_poll_state()
        assert entity._attr_state == MediaPlayerState.PLAYING
        assert entity._attr_media_title == target["title"]
        assert entity._pending is not None

        # Device has switched title but is still starting playback (state 4).
        device.current = _make_state(
            STATE_PAUSED,
            target["id"],
            target["title"],
            position=0,
            duration=target["duration"],
        )
        await entity._async_poll_state()
        assert entity._attr_state == MediaPlayerState.PLAYING
        assert entity._attr_media_title == target["title"]
        assert entity._pending is not None

        # Device confirms playing: pending overlay clears and real data is used.
        device.current = _make_state(
            STATE_PLAYING,
            target["id"],
            target["title"],
            position=350,
            duration=target["duration"],
        )
        await entity._async_poll_state()
        assert entity._pending is None
        assert entity._attr_state == MediaPlayerState.PLAYING
        assert entity._attr_media_title == target["title"]
        assert entity._attr_media_position == 0.35

    asyncio.run(scenario())


def test_click_track_failure_rolls_back_optimistic_state() -> None:
    """A failed playMusic call restores the last real device state."""
    queue = _make_queue(25)
    device = FakeDevice(queue, _make_state(STATE_PAUSED, 999, "Old Song"))
    device.play_queue_result = False
    entity = _make_entity(device)

    async def scenario() -> None:
        await entity._async_poll_state()
        page = await entity.async_browse_media(None, None)
        child = _tracks(page)[0]

        with pytest.raises(HomeAssistantError):
            await entity.async_play_media(
                child["media_content_type"], child["media_content_id"]
            )

        assert entity._pending is None
        assert entity._attr_state == MediaPlayerState.PAUSED
        assert entity._attr_media_title == "Old Song"
        assert entity._attr_media_position == 5.0

    asyncio.run(scenario())


def test_play_pause_show_expected_state_without_extra_get_state() -> None:
    """Play/pause toggles once and keeps the optimistic state until confirmed."""
    device = FakeDevice(
        _make_queue(1), _make_state(STATE_PAUSED, 777, "Old Song", position=5000)
    )
    entity = _make_entity(device)

    async def scenario() -> None:
        await entity._async_poll_state()
        assert entity._attr_state == MediaPlayerState.PAUSED
        assert device.get_state_calls == 1
        entity.async_write_ha_state.reset_mock()

        await entity.async_media_play()
        assert entity._attr_state == MediaPlayerState.PLAYING
        assert device.toggle_calls == 1
        assert device.get_state_calls == 1  # cached state, no pre-check request
        assert entity.async_write_ha_state.called
        entity._schedule_next_poll.assert_called_with(0.10)

        # Stale device reply (still paused) does not undo the optimistic state.
        await entity._async_poll_state()
        assert entity._attr_state == MediaPlayerState.PLAYING
        assert entity._pending is not None

        device.current = _make_state(STATE_PLAYING, 777, "Old Song")
        await entity._async_poll_state()
        assert entity._pending is None
        assert entity._attr_state == MediaPlayerState.PLAYING

        entity._schedule_next_poll.reset_mock()
        await entity.async_media_pause()
        assert entity._attr_state == MediaPlayerState.PAUSED
        assert device.toggle_calls == 2
        assert entity._schedule_next_poll.call_args.args == (0.10,)
        # Already displaying the target state: another pause is a no-op.
        await entity.async_media_pause()
        assert device.toggle_calls == 2

        # Stale "playing" reply during pause is also hidden.
        await entity._async_poll_state()
        assert entity._attr_state == MediaPlayerState.PAUSED
        assert entity._pending is not None

        device.current = _make_state(STATE_PAUSED, 777, "Old Song")
        await entity._async_poll_state()
        assert entity._pending is None
        assert entity._attr_state == MediaPlayerState.PAUSED
        # Already paused: play is still allowed, pause is not sent again.
        await entity.async_media_pause()
        assert device.toggle_calls == 2

    asyncio.run(scenario())


def test_failed_play_toggle_restores_actual_state() -> None:
    """If playOrPause fails, optimistic PLAYING is rolled back to PAUSED."""
    device = FakeDevice(_make_queue(1), _make_state(STATE_PAUSED, 777, "Old Song"))
    device.toggle_result = False
    entity = _make_entity(device)

    async def scenario() -> None:
        await entity._async_poll_state()
        await entity.async_media_play()
        assert entity._pending is None
        assert entity._attr_state == MediaPlayerState.PAUSED
        assert entity._attr_media_title == "Old Song"

    asyncio.run(scenario())


def test_next_track_uses_fast_poll_without_inline_get_state() -> None:
    """Track changes also use the fast refresh window instead of an extra RTT."""
    device = FakeDevice(_make_queue(1), _make_state(STATE_PLAYING, 777, "Old Song"))
    entity = _make_entity(device)

    async def scenario() -> None:
        await entity._async_poll_state()
        assert device.get_state_calls == 1

        await entity.async_media_next_track()
        assert device.next_calls == 1
        assert device.get_state_calls == 1
        entity._schedule_next_poll.assert_called_with(0.10)
        assert entity._fast_poll_until > time.monotonic()

        device.current = _make_state(STATE_PLAYING, 778, "Next Song")
        await entity._async_poll_state()
        assert entity._attr_media_title == "Next Song"

    asyncio.run(scenario())


def test_poll_intervals_normal_and_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    """Normal polling is 1s and drops to 0.25s for five seconds after commands."""
    device = FakeDevice(_make_queue(1), _make_state(STATE_PAUSED, 777, "Old Song"))
    entity = _make_entity(device, patch_schedule=False)
    entity.hass = object()  # type: ignore[assignment]
    scheduled: list[tuple[float, Any]] = []
    cancelled: list[int] = []

    def fake_call_later(hass: Any, delay: float, action: Any) -> Any:
        scheduled.append((delay, action))
        index = len(scheduled)

        def _cancel() -> None:
            cancelled.append(index)

        return _cancel

    monkeypatch.setattr(mp, "async_call_later", fake_call_later)

    entity._polling = True
    entity._schedule_next_poll()
    assert scheduled[-1][0] == 1.0

    entity._kick_fast_poll()
    assert scheduled[-1][0] == 0.10
    assert entity._fast_poll_until > time.monotonic()

    entity._schedule_next_poll()
    assert scheduled[-1][0] == 0.25
    assert cancelled  # the earlier timer was replaced rather than stacked

    entity._cancel_poll()
    assert entity._unsub_poll is None
