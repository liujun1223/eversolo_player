"""Media Player platform for Eversolo Player (HTTP REST API)."""

from datetime import timedelta
import logging
from typing import Any

from homeassistant.components.media_player import (
    BrowseError,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.components.media_player.browse_media import BrowseMedia
from homeassistant.components.media_player.const import MediaClass, MediaType
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval

from . import EversoloPlayer, EversoloPlayerConfigEntry
from .const import DOMAIN, STATE_LOADING, STATE_PAUSED, STATE_PLAYING, STATE_STOPPED

_LOGGER = logging.getLogger(__name__)

# Browse media root
BROWSE_ROOT = "eversolo://queue"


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

        self._attr_supported_features = (
            MediaPlayerEntityFeature.PLAY
            | MediaPlayerEntityFeature.PAUSE
            | MediaPlayerEntityFeature.STOP
            | MediaPlayerEntityFeature.NEXT_TRACK
            | MediaPlayerEntityFeature.PREVIOUS_TRACK
            | MediaPlayerEntityFeature.VOLUME_STEP
            | MediaPlayerEntityFeature.VOLUME_MUTE
            | MediaPlayerEntityFeature.TURN_ON
            | MediaPlayerEntityFeature.BROWSE_MEDIA
        )

    async def async_added_to_hass(self) -> None:
        """加入 HA 后启动定时轮询（每 10 秒）."""
        self.async_on_remove(
            async_track_time_interval(
                self.hass, self._async_poll_state, timedelta(seconds=10)
            )
        )
        await self._async_poll_state()

    async def _async_poll_state(self, _now=None) -> None:
        """周期性拉取 getState 刷新实体属性."""
        data = await self._device.get_state()
        if data is None:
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
            self._attr_state = self._attr_state or MediaPlayerState.IDLE
        else:
            self._attr_state = MediaPlayerState.IDLE

        # 当前曲目信息
        music = data.get("playingMusic", {}) or {}
        self._attr_media_title = music.get("title")
        self._attr_media_artist = music.get("artist")
        self._attr_media_album_name = music.get("album")

        # 封面图
        album_art = music.get("albumArt") or music.get("albumArtBig")
        self._attr_media_image_url = album_art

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
        self._attr_volume_level = cur_vol / max_vol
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
        if await self._device.play():
            await self._async_poll_state()
        else:
            _LOGGER.warning("play() 调用失败")

    async def async_media_pause(self) -> None:
        if await self._device.pause():
            await self._async_poll_state()
        else:
            _LOGGER.warning("pause() 调用失败")

    async def async_media_stop(self) -> None:
        if await self._device.stop():
            await self._async_poll_state()

    async def async_media_next_track(self) -> None:
        if await self._device.next_track():
            await self._async_poll_state()

    async def async_media_previous_track(self) -> None:
        if await self._device.previous_track():
            await self._async_poll_state()

    async def async_volume_up(self) -> None:
        if await self._device.volume_up():
            await self._async_poll_state()

    async def async_volume_down(self) -> None:
        if await self._device.volume_down():
            await self._async_poll_state()

    async def async_mute_volume(self, mute: bool) -> None:
        current_mute = self._attr_is_volume_muted or False
        if current_mute != mute:
            if await self._device.mute():
                await self._async_poll_state()

    async def async_turn_on(self) -> None:
        """开机 (Key.PowerOn).

        注意: 设备关机后网络断, 此命令无效.
        """
        await self._device.power_on()

    # ----- 播放列表浏览 -----

    _PAGE_SIZE = 20  # 每页条数

    async def async_browse_media(
        self, media_content_type: str | None = None, media_content_id: str | None = None
    ) -> Any:
        """浏览播放队列 (支持分页).

        media_content_id 格式:
          - None / "eversolo://queue" → 第一页
          - "eversolo://queue?start=20" → 从第 20 首开始
        """
        # 解析 start 参数
        start = 0
        if media_content_id and media_content_id != BROWSE_ROOT:
            try:
                # eversolo://queue?start=20
                if "?start=" in media_content_id:
                    start = int(media_content_id.split("?start=")[1])
            except (ValueError, IndexError):
                start = 0

        data = await self._device.get_play_queue(start=start, count=self._PAGE_SIZE)
        if data is None:
            raise BrowseError("无法获取播放队列")

        queue = data.get("array", [])
        total = data.get("total", len(queue))
        fetched_count = len(queue)

        # 构建 children (can_play=False — 芝杜固件 playMusic 无效, 不能远程切歌)
        children: list[BrowseMedia] = []
        for track in queue:
            title = track.get("title") or track.get("fileName", "未知")
            album_art = track.get("albumArt")

            children.append(
                BrowseMedia(
                    media_class=MediaClass.MUSIC,
                    media_content_id=f"eversolo://track/{track.get('id', '')}",
                    media_content_type=MediaType.MUSIC,
                    title=title,
                    can_play=False,  # 芝杜 v1.6.40 playMusic 不生效
                    can_expand=False,
                    thumbnail=album_art,
                )
            )

        # 分页: 还有更多 → 加 "下一页" 节点
        next_start = start + fetched_count
        if next_start < total:
            children.append(
                BrowseMedia(
                    media_class=MediaClass.DIRECTORY,
                    media_content_id=f"{BROWSE_ROOT}?start={next_start}",
                    media_content_type=MediaType.MUSIC,
                    title=f"下一页 (剩余 {total - next_start} 首)",
                    can_play=False,
                    can_expand=True,
                )
            )

        # 构造分页标题
        page_start = start + 1
        page_end = start + fetched_count
        title = f"播放队列 {page_start}-{page_end} / {total}"

        return BrowseMedia(
            media_class=MediaClass.PLAYLIST,
            media_content_id=f"{BROWSE_ROOT}?start={start}" if start else BROWSE_ROOT,
            media_content_type=MediaType.MUSIC,
            title=title,
            can_play=False,
            can_expand=True,
            children_media_class=MediaClass.MUSIC,
            children=children,
        ).as_dict()
