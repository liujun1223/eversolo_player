"""Media Player platform for Eversolo Player (HTTP REST API)."""

from datetime import timedelta
import logging

from homeassistant.components.media_player import (
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval

from . import EversoloPlayer, EversoloPlayerConfigEntry
from .const import DOMAIN, STATE_LOADING, STATE_PAUSED, STATE_PLAYING, STATE_STOPPED

_LOGGER = logging.getLogger(__name__)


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
        self._device = device
        self._entry_id = entry_id
        self._attr_unique_id = f"{entry_id}_eversolo_player"
        self._attr_name = "Media Player"

        # 支持的功能（基于实际 API 验证）
        # PLAY/PAUSE/STOP: MusicControl v1/v2
        # NEXT/PREVIOUS: MusicControl v2 playNext/playLast
        # VOLUME_STEP/VOLUME_MUTE: ControlCenter sendkey (Key.VolumeUp/Down/Mute)
        # VOLUME_SET: 暂不支持（v2 setVolume 405,v1 setVolume 参数未知）
        self._attr_supported_features = (
            MediaPlayerEntityFeature.PLAY
            | MediaPlayerEntityFeature.PAUSE
            | MediaPlayerEntityFeature.STOP
            | MediaPlayerEntityFeature.NEXT_TRACK
            | MediaPlayerEntityFeature.PREVIOUS_TRACK
            | MediaPlayerEntityFeature.VOLUME_STEP
            | MediaPlayerEntityFeature.VOLUME_MUTE
        )

    async def async_added_to_hass(self) -> None:
        """加入 HA 后启动定时轮询（每 10 秒）."""
        self.async_on_remove(
            async_track_time_interval(
                self.hass, self._async_poll_state, timedelta(seconds=10)
            )
        )
        # 立即拉一次状态
        await self._async_poll_state()

    async def _async_poll_state(self, _now=None) -> None:
        """周期性拉取 getState 刷新实体属性."""
        data = await self._device.get_state()
        if data is None:
            # 设备离线,保留上次状态但标记不可用
            self.async_write_ha_state()
            return

        # 播放状态
        state_val = data.get("state")
        if state_val == STATE_PLAYING:
            self._attr_state = MediaPlayerState.PLAYING
        elif state_val == STATE_PAUSED:
            self._attr_state = MediaPlayerState.PAUSED
        elif state_val == STATE_STOPPED:
            self._attr_state = MediaPlayerState.IDLE
        elif state_val == STATE_LOADING:
            # 切歌/加载中,保持上一状态或设为 IDLE
            self._attr_state = self._attr_state or MediaPlayerState.IDLE
        else:
            self._attr_state = MediaPlayerState.IDLE

        # 当前曲目信息
        music = data.get("playingMusic", {}) or {}
        self._attr_media_title = music.get("title")
        self._attr_media_artist = music.get("artist")
        self._attr_media_album_name = music.get("album")

        # 时长 / 进度
        duration = data.get("duration")
        position = data.get("position")
        if duration and duration > 0:
            self._attr_media_duration = duration / 1000  # ms → s
        else:
            self._attr_media_duration = None
        if position and position >= 0:
            self._attr_media_position = position / 1000
        else:
            self._attr_media_position = None

        # 音量
        vol_data = data.get("volumeData", {}) or {}
        max_vol = vol_data.get("maxVolume", 200) or 200
        cur_vol = vol_data.get("currenttVolume", 0) or 0
        self._attr_volume_level = cur_vol / max_vol  # 归一化到 0.0~1.0
        self._attr_is_volume_muted = vol_data.get("isMute", False)

        # 音频信息
        codec = music.get("codec")
        sample_rate = music.get("sampleRate")
        bits = music.get("bits")
        info_parts = [p for p in [codec, sample_rate, bits] if p]
        self._attr_media_content_type = "audio"
        if info_parts:
            self._attr_media_metadata_title = " | ".join(str(p) for p in info_parts)

        self.async_write_ha_state()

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

    async def async_media_play(self) -> None:
        """Play."""
        if await self._device.play():
            await self._async_poll_state()

    async def async_media_pause(self) -> None:
        """Pause."""
        if await self._device.pause():
            await self._async_poll_state()

    async def async_media_stop(self) -> None:
        """Stop."""
        if await self._device.stop():
            await self._async_poll_state()

    async def async_media_next_track(self) -> None:
        """Next track."""
        if await self._device.next_track():
            await self._async_poll_state()

    async def async_media_previous_track(self) -> None:
        """Previous track."""
        if await self._device.previous_track():
            await self._async_poll_state()

    async def async_volume_up(self) -> None:
        """Volume up one step (+2,实测)."""
        if await self._device.volume_up():
            await self._async_poll_state()

    async def async_volume_down(self) -> None:
        """Volume down one step (-2,实测)."""
        if await self._device.volume_down():
            await self._async_poll_state()

    async def async_mute_volume(self, mute: bool) -> None:
        """Mute toggle (设备端只支持 toggle,不支持直接设值).

        如果目标状态与当前状态不同,发送一次 Mute 键.
        """
        current_mute = self._attr_is_volume_muted or False
        if current_mute != mute:
            if await self._device.mute():
                await self._async_poll_state()
