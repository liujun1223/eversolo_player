"""Media Player platform for Eversolo Player (HTTP REST API)."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
import logging
import time
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from homeassistant.components.media_player import (
    BrowseError,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.components.media_player.browse_media import BrowseMedia
from homeassistant.components.media_player.const import MediaClass, MediaType
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later
import homeassistant.util.dt as dt_util

from . import EversoloPlayer, EversoloPlayerConfigEntry
from .const import (
    DOMAIN,
    PLAY_MODE_SEQUENTIAL,
    PLAYLIST_PAGE_SIZE,
    STATE_LOADING,
    STATE_PAUSED,
    STATE_PLAYING,
    STATE_STOPPED,
)

_LOGGER = logging.getLogger(__name__)

# Browse media root
BROWSE_ROOT = "eversolo://queue"
TRACK_URI_PREFIX = "eversolo://track/"

# 正常轮询间隔缩短到 1 秒; 发命令后短时间内 0.25 秒快速轮询, 让界面尽快跟上设备
_PAGE_SIZE = PLAYLIST_PAGE_SIZE
_NORMAL_POLL_SECONDS = 1.0
_FAST_POLL_SECONDS = 0.25
_FAST_POLL_WINDOW_SECONDS = 5.0
_FIRST_REFRESH_DELAY_SECONDS = 0.10
# 点播/播放暂停后的乐观状态最多保持这么久, 超时后以设备真实状态为准
_OPTIMISTIC_TIMEOUT_SECONDS = 5.0


@dataclass(slots=True)
class _TrackRequest:
    """Parsed eversolo://track/ media id."""

    music_id: int
    music_type: int | None
    track_index: int | None
    sort: int | None


@dataclass(slots=True)
class _PendingChange:
    """Optimistic state shown while the device applies a command."""

    expected_state: MediaPlayerState
    expected_raw_state: int
    expires_at: float
    music_id: int | None = None
    track: dict[str, Any] | None = None


def _as_int(value: Any) -> int | None:
    """Convert a JSON value to int, returning None when it is not numeric."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_queue_start(media_content_id: str | None) -> int:
    """Return the 0-based start offset encoded in a queue browse id."""
    if not media_content_id or media_content_id in (BROWSE_ROOT, "queue"):
        return 0
    parsed = urlsplit(media_content_id)
    if parsed.scheme != "eversolo" or parsed.netloc != "queue":
        raise BrowseError(f"不支持的浏览路径: {media_content_id}")
    values = parse_qs(parsed.query).get("start")
    if not values:
        return 0
    start = _as_int(values[0])
    if start is None or start < 0:
        raise BrowseError(f"无效的播放队列页码: {media_content_id}")
    return start


def _track_media_content_id(track: dict[str, Any], index: int) -> str | None:
    """Build the media id for a queue entry, including playMusic parameters."""
    music_id = track.get("id")
    if music_id is None or music_id == "":
        return None
    music_type = _as_int(track.get("type"))
    if music_type is None:
        music_type = 1
    sort = _as_int(track.get("sort"))
    if sort is None:
        sort = 0
    query = urlencode({"type": music_type, "index": index, "sort": sort})
    return f"{TRACK_URI_PREFIX}{quote(str(music_id), safe='')}?{query}"


def _parse_track_media_id(media_id: str) -> _TrackRequest | None:
    """Parse an eversolo://track/<music_id>?... media id."""
    parsed = urlsplit(media_id)
    if parsed.scheme != "eversolo" or parsed.netloc != "track":
        return None
    music_id = _as_int(parsed.path.lstrip("/"))
    if music_id is None:
        return None
    query = parse_qs(parsed.query)

    def _query_int(name: str) -> int | None:
        values = query.get(name)
        return _as_int(values[0]) if values else None

    return _TrackRequest(
        music_id=music_id,
        music_type=_query_int("type"),
        track_index=_query_int("index"),
        sort=_query_int("sort"),
    )


def _track_title(track: dict[str, Any]) -> str:
    """Return a display title for a queue entry."""
    return str(track.get("title") or track.get("fileName") or "未知")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EversoloPlayerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Eversolo media player platform."""
    device = entry.runtime_data
    async_add_entities([EversoloMediaPlayer(entry.entry_id, device)])


class EversoloMediaPlayer(MediaPlayerEntity):
    """Representation of an Eversolo Player (HTTP REST, 基于芝杜固件)."""

    _attr_should_poll = False  # 自己用定时器轮询
    _attr_has_entity_name = True

    def __init__(self, entry_id: str, device: EversoloPlayer) -> None:
        """初始化媒体播放器实体."""
        self._device = device
        self._entry_id = entry_id
        self._attr_unique_id = f"{entry_id}_eversolo_player"
        self._attr_name = "Media Player"

        self._attr_supported_features = (
            MediaPlayerEntityFeature.PLAY
            | MediaPlayerEntityFeature.PAUSE
            | MediaPlayerEntityFeature.STOP
            | MediaPlayerEntityFeature.NEXT_TRACK
            | MediaPlayerEntityFeature.PREVIOUS_TRACK
            | MediaPlayerEntityFeature.PLAY_MEDIA
            | MediaPlayerEntityFeature.VOLUME_STEP
            | MediaPlayerEntityFeature.VOLUME_MUTE
            | MediaPlayerEntityFeature.TURN_ON
            | MediaPlayerEntityFeature.BROWSE_MEDIA
        )

        self._device_state: int | None = None
        self._loop_mode: int | None = None
        self._last_state_data: dict[str, Any] | None = None
        self._pending: _PendingChange | None = None
        self._poll_lock = asyncio.Lock()
        self._unsub_poll: Callable[[], None] | None = None
        self._polling = False
        self._fast_poll_until = 0.0
        # music_id -> 曲目信息缓存, 供点击播放时立即显示标题/封面
        self._track_cache: dict[int, dict[str, Any]] = {}

    async def async_added_to_hass(self) -> None:
        """加入 HA 后启动轮询 (正常 1 秒, 命令后快速刷新)."""
        self._polling = True
        self.async_on_remove(self._cancel_poll)
        await self._async_poll_state()
        self._schedule_next_poll()

    def _cancel_poll(self) -> None:
        """Stop the poll timer when the entity is removed."""
        self._polling = False
        if self._unsub_poll is not None:
            self._unsub_poll()
            self._unsub_poll = None
        self._pending = None
        self._fast_poll_until = 0.0

    def _schedule_next_poll(self, delay: float | None = None) -> None:
        """Schedule the next state refresh."""
        if self._unsub_poll is not None:
            self._unsub_poll()
            self._unsub_poll = None
        if not self._polling:
            return
        if delay is None:
            delay = (
                _FAST_POLL_SECONDS
                if time.monotonic() < self._fast_poll_until
                else _NORMAL_POLL_SECONDS
            )
        self._unsub_poll = async_call_later(
            self.hass, delay, self._async_scheduled_poll
        )

    async def _async_scheduled_poll(self, _now=None) -> None:
        """Poll the device and schedule the following refresh."""
        self._unsub_poll = None
        await self._async_poll_state()
        self._schedule_next_poll()

    def _kick_fast_poll(self, delay: float = _FIRST_REFRESH_DELAY_SECONDS) -> None:
        """Poll quickly for a short window after a control command."""
        self._fast_poll_until = max(
            self._fast_poll_until, time.monotonic() + _FAST_POLL_WINDOW_SECONDS
        )
        self._schedule_next_poll(delay)

    async def _async_poll_state(self, _now=None) -> None:
        """拉取 getState, 合并乐观状态并刷新实体属性."""
        async with self._poll_lock:
            data = await self._device.get_state()
            if data is None:
                self.async_write_ha_state()
                return

            self._apply_state_data(data)
            pending = self._pending
            if pending is not None:
                if time.monotonic() >= pending.expires_at or self._state_matches_pending(
                    data, pending
                ):
                    self._pending = None
                else:
                    self._apply_pending_overlay()
            self.async_write_ha_state()

    @staticmethod
    def _state_matches_pending(data: dict[str, Any], pending: _PendingChange) -> bool:
        """Return whether device state now reflects the pending command."""
        if data.get("state") != pending.expected_raw_state:
            return False
        if pending.music_id is None:
            return True
        music = data.get("playingMusic") or {}
        return str(music.get("id")) == str(pending.music_id)

    def _apply_state_data(self, data: dict[str, Any]) -> None:
        """Apply a getState payload to entity attributes."""
        self._last_state_data = data
        state_val = data.get("state")
        self._device_state = state_val if isinstance(state_val, int) else None

        if state_val == STATE_PLAYING:
            self._attr_state = MediaPlayerState.PLAYING
        elif state_val == STATE_PAUSED:
            self._attr_state = MediaPlayerState.PAUSED
        elif state_val == STATE_STOPPED:
            self._attr_state = MediaPlayerState.IDLE
        elif state_val == STATE_LOADING:
            self._attr_state = self._attr_state or MediaPlayerState.IDLE
        else:
            self._attr_state = MediaPlayerState.IDLE

        loop_mode = data.get("loopModel")
        if isinstance(loop_mode, int) and loop_mode in (0, 1, 2, 3):
            self._loop_mode = loop_mode

        music = data.get("playingMusic", {}) or {}
        self._attr_media_title = music.get("title")
        self._attr_media_artist = music.get("artist")
        self._attr_media_album_name = music.get("album")
        self._attr_media_image_url = music.get("albumArt") or music.get("albumArtBig")

        duration = data.get("duration")
        if not isinstance(duration, (int, float)) or duration <= 0:
            duration = music.get("duration")
        if isinstance(duration, (int, float)) and duration > 0:
            self._attr_media_duration = duration / 1000  # ms → s
        else:
            self._attr_media_duration = None

        position = data.get("position")
        if isinstance(position, (int, float)) and position >= 0:
            self._attr_media_position = position / 1000
            self._attr_media_position_updated_at = dt_util.utcnow()
        else:
            self._attr_media_position = None
            self._attr_media_position_updated_at = None

        vol_data = data.get("volumeData", {}) or {}
        max_vol = vol_data.get("maxVolume", 200) or 200
        cur_vol = vol_data.get("currenttVolume", 0) or 0
        self._attr_volume_level = cur_vol / max_vol
        self._attr_is_volume_muted = vol_data.get("isMute", False)

        codec = music.get("codec")
        sample_rate = music.get("sampleRate")
        bits = music.get("bits")
        info_parts = [p for p in [codec, sample_rate, bits] if p]
        self._attr_media_content_type = "audio"
        self._attr_media_metadata_title = (
            " | ".join(str(p) for p in info_parts) if info_parts else None
        )

    def _begin_pending(
        self,
        expected_state: MediaPlayerState,
        expected_raw_state: int,
        *,
        music_id: int | None = None,
        track: dict[str, Any] | None = None,
    ) -> _PendingChange:
        """Remember an optimistic state to display right away."""
        pending = _PendingChange(
            expected_state=expected_state,
            expected_raw_state=expected_raw_state,
            expires_at=time.monotonic() + _OPTIMISTIC_TIMEOUT_SECONDS,
            music_id=music_id,
            track=track,
        )
        self._pending = pending
        return pending

    def _apply_pending_overlay(self) -> None:
        """Overlay the optimistic state/track on top of polled attributes."""
        pending = self._pending
        if pending is None:
            return
        self._attr_state = pending.expected_state
        track = pending.track
        if track is None:
            return

        self._attr_media_title = _track_title(track)
        self._attr_media_artist = track.get("artist")
        self._attr_media_album_name = track.get("album")
        self._attr_media_image_url = track.get("albumArt") or track.get("albumArtBig")
        duration = track.get("duration")
        if isinstance(duration, (int, float)) and duration > 0:
            self._attr_media_duration = duration / 1000
        else:
            self._attr_media_duration = None
        self._attr_media_position = 0.0
        self._attr_media_position_updated_at = dt_util.utcnow()

        info_parts = [
            p
            for p in [
                track.get("codec"),
                track.get("sampleRate"),
                track.get("bits"),
            ]
            if p
        ]
        self._attr_media_metadata_title = (
            " | ".join(str(p) for p in info_parts) if info_parts else None
        )

    def _restore_last_state(self) -> None:
        """Roll back optimistic attributes after a failed command."""
        if self._last_state_data is not None:
            self._apply_state_data(self._last_state_data)

    @property
    def available(self) -> bool:
        """Return whether the device is available."""
        return self._device.available

    @property
    def device_info(self) -> DeviceInfo:
        """Return device registry info."""
        model = self._device.model or "Eversolo Player"
        return DeviceInfo(
            identifiers={(DOMAIN, self._entry_id)},
            connections={(CONNECTION_NETWORK_MAC, self._device.mac_address)}
            if self._device.mac_address
            else set(),
            name=self._device.device_name or model,
            manufacturer="Eversolo",
            model=model,
            sw_version=self._device.sw_version,
            configuration_url=f"http://{self._device.host}:{self._device.port}",
        )

    # ----- 播放控制 -----

    async def _async_toggle_playback(self, want_play: bool) -> None:
        """Toggle play/pause and show the expected state immediately.

        Uses the state from the last poll to avoid an extra getState round-trip
        before every command. The pending overlay keeps the UI responsive until
        the next poll confirms the device state.
        """
        if self._device_state is None:
            await self._async_poll_state()
        state = self._device_state
        if state is None:
            _LOGGER.warning("无法获取当前播放状态, 忽略播放/暂停请求")
            return

        if want_play:
            if self._attr_state == MediaPlayerState.PLAYING or state in (
                STATE_PLAYING,
                STATE_LOADING,
            ):
                return
            expected_state = MediaPlayerState.PLAYING
            expected_raw_state = STATE_PLAYING
        else:
            if self._attr_state == MediaPlayerState.PAUSED or state != STATE_PLAYING:
                return
            expected_state = MediaPlayerState.PAUSED
            expected_raw_state = STATE_PAUSED

        pending = self._begin_pending(expected_state, expected_raw_state)
        self._apply_pending_overlay()
        self.async_write_ha_state()

        if await self._device.play_or_pause():
            self._kick_fast_poll()
            return

        if self._pending is pending:
            self._pending = None
            self._restore_last_state()
            self.async_write_ha_state()
        _LOGGER.warning("play/pause 调用失败")

    async def async_media_play(self) -> None:
        """播放/恢复播放 (立即显示预期状态)."""
        await self._async_toggle_playback(True)

    async def async_media_pause(self) -> None:
        """暂停 (立即显示预期状态)."""
        await self._async_toggle_playback(False)

    async def async_media_stop(self) -> None:
        """停止 (固件不支持 stop, 用暂停代替)."""
        # 固件上的 stop 不生效, 沿用现有行为用暂停代替
        await self._async_toggle_playback(False)

    def _drop_pending(self) -> None:
        """Drop an optimistic value before a command that changes the track."""
        if self._pending is None:
            return
        self._pending = None
        self._restore_last_state()
        self.async_write_ha_state()

    async def async_media_next_track(self) -> None:
        """下一首, 随后快速轮询刷新状态."""
        self._drop_pending()
        if await self._device.next_track():
            self._kick_fast_poll()
        else:
            _LOGGER.warning("next_track() 调用失败")

    async def async_media_previous_track(self) -> None:
        """上一首, 随后快速轮询刷新状态."""
        self._drop_pending()
        if await self._device.previous_track():
            self._kick_fast_poll()
        else:
            _LOGGER.warning("previous_track() 调用失败")

    async def async_volume_up(self) -> None:
        """音量加一档."""
        if await self._device.volume_up():
            self._kick_fast_poll()

    async def async_volume_down(self) -> None:
        """音量减一档."""
        if await self._device.volume_down():
            self._kick_fast_poll()

    async def async_mute_volume(self, mute: bool) -> None:
        """静音/取消静音, 立即更新静音状态."""
        current_mute = self._attr_is_volume_muted or False
        if current_mute == mute:
            return
        if await self._device.mute():
            self._attr_is_volume_muted = mute
            self.async_write_ha_state()
            self._kick_fast_poll()

    async def async_turn_on(self) -> None:
        """开机 (Key.PowerOn).

        注意: 设备关机后网络断, 此命令无效.
        """
        await self._device.power_on()

    # ----- 播放列表浏览 / 点播 -----

    async def async_browse_media(
        self, media_content_type: str | None = None, media_content_id: str | None = None
    ) -> Any:
        """浏览播放队列 (每页 10 首, 超过 10 首给出翻页入口).

        media_content_id 格式:
          - None / "eversolo://queue" → 第一页
          - "eversolo://queue?start=10" → 从第 10 首开始
        """
        start = _parse_queue_start(media_content_id)
        data = await self._device.get_play_queue(start=start, count=_PAGE_SIZE)
        if data is None:
            raise BrowseError("无法获取播放队列")

        raw_queue = data.get("array")
        if not isinstance(raw_queue, list):
            raw_queue = []
        # 即使设备忽略 count 参数, 也强制只显示一页 10 首
        queue = raw_queue[:_PAGE_SIZE]

        total = _as_int(data.get("total"))
        if total is None or total < 0:
            total = start + len(queue)
        total_pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
        current_page = start // _PAGE_SIZE + 1

        children: list[BrowseMedia] = []
        for offset, track in enumerate(queue):
            if not isinstance(track, dict):
                continue
            track_index = start + offset
            content_id = _track_media_content_id(track, track_index)
            if content_id is None:
                continue
            music_id = _as_int(track.get("id"))
            if music_id is not None:
                self._track_cache[music_id] = track
            children.append(
                BrowseMedia(
                    media_class=MediaClass.MUSIC,
                    media_content_id=content_id,
                    media_content_type=MediaType.MUSIC,
                    title=_track_title(track),
                    can_play=True,
                    can_expand=False,
                    thumbnail=track.get("albumArt") or track.get("albumArtBig"),
                )
            )

        # 翻页入口放在曲目之后: 上一页 / 下一页
        if start > 0:
            prev_start = max(0, start - _PAGE_SIZE)
            prev_id = (
                BROWSE_ROOT
                if prev_start == 0
                else f"{BROWSE_ROOT}?start={prev_start}"
            )
            children.append(
                BrowseMedia(
                    media_class=MediaClass.DIRECTORY,
                    media_content_id=prev_id,
                    media_content_type=MediaType.MUSIC,
                    title=f"上一页（第 {max(1, current_page - 1)}/{total_pages} 页）",
                    can_play=False,
                    can_expand=True,
                )
            )

        next_start = start + len(queue)
        if queue and next_start < total:
            children.append(
                BrowseMedia(
                    media_class=MediaClass.DIRECTORY,
                    media_content_id=f"{BROWSE_ROOT}?start={next_start}",
                    media_content_type=MediaType.MUSIC,
                    title=(
                        f"下一页（第 {current_page + 1}/{total_pages} 页，"
                        f"剩余 {total - next_start} 首）"
                    ),
                    can_play=False,
                    can_expand=True,
                )
            )

        page_start = start + 1
        page_end = start + len(queue)
        if total == 0:
            title = "播放队列（空）"
        elif page_end >= page_start:
            title = (
                f"播放队列 第 {current_page}/{total_pages} 页 "
                f"({page_start}-{page_end} / {total} 首)"
            )
        else:
            title = f"播放队列 第 {current_page}/{total_pages} 页"

        return BrowseMedia(
            media_class=MediaClass.PLAYLIST,
            media_content_id=f"{BROWSE_ROOT}?start={start}" if start else BROWSE_ROOT,
            media_content_type=MediaType.MUSIC,
            title=title,
            can_play=False,
            can_expand=True,
            children=children,
        ).as_dict()

    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs: Any
    ) -> None:
        """点击播放队列中的曲目后直接点播并立即更新界面."""
        if media_type not in (MediaType.MUSIC, "music"):
            raise HomeAssistantError(f"不支持的媒体类型: {media_type}")
        request = _parse_track_media_id(media_id)
        if request is None:
            raise HomeAssistantError(f"不支持的媒体: {media_id}")

        track = self._track_cache.get(request.music_id)
        music_type = request.music_type
        if music_type is None:
            music_type = _as_int(track.get("type")) if track else None
        if music_type is None:
            music_type = 1
        track_index = request.track_index if request.track_index is not None else -1
        sort = request.sort
        if sort is None:
            sort = _as_int(track.get("sort")) if track else None
        if sort is None:
            sort = 0
        play_mode = (
            self._loop_mode
            if self._loop_mode in (0, 1, 2, 3)
            else PLAY_MODE_SEQUENTIAL
        )

        if self._device_state is None:
            await self._async_poll_state()

        pending = self._begin_pending(
            MediaPlayerState.PLAYING,
            STATE_PLAYING,
            music_id=request.music_id,
            track=track,
        )
        self._apply_pending_overlay()
        self.async_write_ha_state()

        ok = await self._device.play_queue_item(
            music_id=request.music_id,
            music_type=music_type,
            track_index=track_index,
            sort=sort,
            play_mode=play_mode,
        )
        if ok:
            self._kick_fast_poll()
            return

        if self._pending is pending:
            self._pending = None
            self._restore_last_state()
            self.async_write_ha_state()
        raise HomeAssistantError(f"无法播放所选曲目: {media_id}")
