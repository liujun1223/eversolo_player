"""The Eversolo Player integration - HTTP REST API."""

import asyncio
import json
import logging
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .const import (
    API_GET_PLAY_QUEUE,
    API_GET_POWER_OPTION,
    API_GET_STATE,
    API_PLAY_LAST,
    API_PLAY_MUSIC,
    API_PLAY_NEXT,
    API_PLAY_OR_PAUSE,
    API_SENDKEY_PREFIX,
    API_SET_POWER_OPTION,
    CONF_HOST,
    CONF_MAC,
    CONF_PORT,
    DEFAULT_PORT,
    DOMAIN,
    PLAY_MODE_SEQUENTIAL,
    PLAY_MUSIC_TYPE_QUEUE,
    POWER_TAG_POWEROFF,
    SENDKEY_MUTE,
    SENDKEY_POWER_OFF,
    SENDKEY_POWER_ON,
    SENDKEY_VOLUME_DOWN,
    SENDKEY_VOLUME_UP,
    STATE_PLAYING,
)
from .wol import broadcast_addresses, local_ip_for, send_magic_packet

_LOGGER = logging.getLogger(__name__)

_PLATFORMS: list[Platform] = [Platform.MEDIA_PLAYER]

type EversoloPlayerConfigEntry = ConfigEntry[EversoloPlayer]


class EversoloPlayer:
    """艾索洛播放器 HTTP REST API 客户端.

    协议: HTTP REST, 默认端口 9529, 基于芝杜(Zidoo)固件
    实测确认 (DMP-A6, fw=v1.6.40):
    - MusicControl v2: getState, playOrPause, playNext/playLast, getPlayQueue 有效
    - playMusic 用 type=0 + musicId/musicType/trackIndex 可直接点播播放队列曲目
    - MusicControl v1 (pause/stop) 返回 200 但不改变 state
    - ControlCenter/sendkey: 遥控器按键 (音量+/- , 静音, PowerOn 等)
    """

    def __init__(
        self, host: str, port: int = DEFAULT_PORT, mac_address: str | None = None
    ) -> None:
        """初始化 API 客户端."""
        self.host = host
        self.port = port
        self._base_url = f"http://{host}:{port}"
        self._session: aiohttp.ClientSession | None = None
        self.available = False
        self.model: str | None = None
        self.sw_version: str | None = None
        self.mac_address: str | None = mac_address
        self.device_name: str | None = None
        self.state: int | None = None
        self.loop_mode: int | None = None

    async def _get_session(self) -> aiohttp.ClientSession:
        """延迟创建的 aiohttp session."""
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    async def close(self) -> None:
        """关闭 HTTP session."""
        if self._session is not None and not self._session.closed:
            await self._session.close()
            self._session = None

    async def _api_get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any] | None:
        """发 GET 请求到艾索洛 HTTP API, 返回 JSON 或 None."""
        url = self._base_url + path
        request_timeout = timeout if timeout is not None else 5.0
        try:
            session = await self._get_session()
            async with session.get(
                url,
                params=params,
                timeout=aiohttp.ClientTimeout(total=request_timeout),
            ) as resp:
                if resp.status != 200:
                    _LOGGER.debug("HTTP %s GET %s", resp.status, path)
                    return None
                text = await resp.text()
                if not text:
                    return {}
                data = json.loads(text)
                # 有些 API 返回 {status, msg, ...}, 有些直接返回数据 (如 getPlayQueue)
                status = data.get("status", 0)
                if status and status != 200:
                    msg = data.get("msg")
                    _LOGGER.debug("API status=%s path=%s msg=%s", status, path, msg)
                    return None
                return data
        except (aiohttp.ClientError, json.JSONDecodeError, OSError, TimeoutError) as err:
            _LOGGER.debug("HTTP GET %s params=%s failed: %s", path, params, err)
            return None

    # ----- 公开 API -----

    async def get_state(self, *, timeout: float | None = None) -> dict[str, Any] | None:
        """获取播放状态 + 音量 + 当前曲目 + 设备信息."""
        data = await self._api_get(API_GET_STATE, timeout=timeout)
        if data is None:
            self.available = False
            return None
        device_info = data.get("deviceInfo", {})
        self.model = device_info.get("model")
        self.sw_version = device_info.get("version")
        self.device_name = device_info.get("deviceName")
        mac_address = device_info.get("net_mac")
        if mac_address:
            self.mac_address = mac_address
        state = data.get("state")
        self.state = state if isinstance(state, int) else None
        loop_mode = data.get("loopModel")
        self.loop_mode = (
            loop_mode
            if isinstance(loop_mode, int) and loop_mode in (0, 1, 2, 3)
            else None
        )
        self.available = True
        return data

    async def get_play_queue(
        self, start: int = 0, count: int = 10
    ) -> dict[str, Any] | None:
        """获取播放队列 (支持分页).

        Args:
            start: 起始位置 (0-based).
            count: 每页数量. -1 = 全部.

        Returns:
            {id, start, count, total, array: [{id, type, title, artist, album, duration, albumArt, ...}]}
        """
        if start == 0 and count == -1:
            data = await self._api_get(API_GET_PLAY_QUEUE)
        else:
            data = await self._api_get(
                API_GET_PLAY_QUEUE, {"start": start, "count": count}
            )
        if data is not None and isinstance(data.get("array"), list):
            return data
        return None

    async def play_queue_item(
        self,
        music_id: int,
        music_type: int = 1,
        track_index: int = -1,
        *,
        sort: int = 0,
        play_mode: int | None = None,
    ) -> bool:
        """播放播放队列中的指定曲目 (playMusic, type=0).

        参数含义见 Eversolo API 文档 "Play music from the play queue":
        - type=0: 从播放队列点播
        - music_id: 曲目 id (队列项的 id, 可为负数)
        - music_type: 曲目 type (队列项的 type, 本地文件通常为 1)
        - track_index: 曲目在队列中的 0-based 位置 (单曲选择时传该位置)
        - sort: 排序字段 (队列项的 sort, 没有则传 0)
        - play_mode: 0=列表循环, 1=单曲循环, 2=随机, 3=顺序;
          不传时沿用设备当前的 loopModel, 获取不到则按顺序播放
        """
        if play_mode is None:
            play_mode = (
                self.loop_mode
                if self.loop_mode in (0, 1, 2, 3)
                else PLAY_MODE_SEQUENTIAL
            )
        params: dict[str, Any] = {
            "type": PLAY_MUSIC_TYPE_QUEUE,
            "id": -1,
            "musicId": music_id,
            "musicType": music_type,
            "trackIndex": track_index,
            "sort": sort,
            "playMode": play_mode,
            "genres": "",
            "categories": "",
            "artistId": "",
            "isSkipPlay": "false",
            "albumType": "",
            "albumTypeId": "",
        }
        return (await self._api_get(API_PLAY_MUSIC, params)) is not None

    async def play_or_pause(self) -> bool:
        """播放/暂停切换."""
        return (await self._api_get(API_PLAY_OR_PAUSE)) is not None

    async def play(self, state: int | None = None) -> bool:
        """恢复播放.

        传入最近一次 getState 的 state 可避免重复请求 (降低延迟).
        只有已经播放中才无需操作, 其他情况 (暂停/待机/加载) 用 playOrPause 恢复.
        """
        if state is None:
            data = await self.get_state()
            if data is None:
                return False
            state = data.get("state")
        if state == STATE_PLAYING:
            return True
        return await self.play_or_pause()

    async def pause(self, state: int | None = None) -> bool:
        """暂停.

        传入最近一次 getState 的 state 可避免重复请求 (降低延迟).
        这个固件上 v1 pause 无效, 所以只有播放中才发 playOrPause.
        """
        if state is None:
            data = await self.get_state()
            if data is None:
                return False
            state = data.get("state")
        if state == STATE_PLAYING:
            return await self.play_or_pause()
        return True

    async def stop(self, state: int | None = None) -> bool:
        """停止 (这个固件上 stop 命令无效, 用 pause 代替)."""
        return await self.pause(state)

    async def next_track(self) -> bool:
        """下一首 (v2 playNext, GET 无参数, 实测有效)."""
        return (await self._api_get(API_PLAY_NEXT)) is not None

    async def previous_track(self) -> bool:
        """上一首 (v2 playLast, GET 无参数, 实测有效)."""
        return (await self._api_get(API_PLAY_LAST)) is not None

    async def _sendkey(self, key: str, timeout: float | None = None) -> bool:
        """发送 ControlCenter 遥控器按键 (芝杜通用接口)."""
        path = f"{API_SENDKEY_PREFIX}?key={key}"
        return (await self._api_get(path, timeout=timeout)) is not None

    async def volume_up(self) -> bool:
        """音量+1 步 (每次 +2, 实测)."""
        return await self._sendkey(SENDKEY_VOLUME_UP)

    async def volume_down(self) -> bool:
        """音量-1 步 (每次 -2, 实测)."""
        return await self._sendkey(SENDKEY_VOLUME_DOWN)

    async def mute(self) -> bool:
        """静音切换 (toggle)."""
        return await self._sendkey(SENDKEY_MUTE)

    async def get_power_options(self) -> list[dict[str, Any]] | None:
        """获取设备支持的电源操作 (poweroff/reboot/screen/...)."""
        data = await self._api_get(API_GET_POWER_OPTION)
        if data is None:
            return None
        options = data.get("data")
        return options if isinstance(options, list) else None

    async def power_off(self) -> bool:
        """关机 (MusicControl setPowerOption tag=poweroff).

        失败时回退到 ControlCenter 的 Key.PowerOn.Poweroff 快捷键.
        """
        if (
            await self._api_get(
                API_SET_POWER_OPTION, {"tag": POWER_TAG_POWEROFF}
            )
            is not None
        ):
            return True
        return await self._sendkey(SENDKEY_POWER_OFF)

    async def wake_on_lan(self) -> bool:
        """通过有线网卡发送 Wake-on-LAN 魔术包 (UDP 9517 广播)."""
        if not self.mac_address:
            _LOGGER.warning("未保存网卡 MAC 地址, 无法发送 Wake-on-LAN 魔术包")
            return False
        try:
            source_ip = await asyncio.to_thread(local_ip_for, self.host)
            for broadcast in broadcast_addresses(self.host):
                await asyncio.to_thread(
                    send_magic_packet,
                    self.mac_address,
                    broadcast=broadcast,
                    source_ip=source_ip,
                )
        except (OSError, ValueError) as err:
            _LOGGER.warning("发送 Wake-on-LAN 魔术包失败: %s", err)
            return False
        return True

    async def power_on(self) -> bool:
        """开机: 先发送 Wake-on-LAN, 再尝试短超时的 Key.PowerOn.

        DMP-A6 关机后 HTTP 服务不可用, 因此网络唤醒是主要方式; 对仍处于
        待机/在线的设备, Key.PowerOn 作为辅助.
        """
        woke = await self.wake_on_lan()
        key_ok = await self._sendkey(
            SENDKEY_POWER_ON, timeout=0.3 if woke else None
        )
        return woke or key_ok

    async def test_connection(self) -> bool:
        """探活: 拉一次 getState 确认设备在线."""
        data = await self.get_state()
        return data is not None


# ---------------------------------------------------------------------------
# 配置入口生命周期
# ---------------------------------------------------------------------------


async def async_setup_entry(
    hass: HomeAssistant, entry: EversoloPlayerConfigEntry
) -> bool:
    """Set up Eversolo Player from a config entry."""

    hass.data.setdefault(DOMAIN, {})

    player = EversoloPlayer(
        entry.data[CONF_HOST],
        entry.data.get(CONF_PORT, DEFAULT_PORT),
        entry.data.get(CONF_MAC),
    )

    connected = await player.test_connection()
    if not connected:
        if not player.mac_address:
            raise ConfigEntryNotReady(
                f"无法连接艾索洛播放器 http://{player.host}:{player.port},"
                "且没有保存网卡 MAC, 无法启用网络唤醒"
            )
        _LOGGER.warning(
            "艾索洛播放器当前离线 (可能已关机), 使用已保存 MAC %s 保留实体用于 Wake-on-LAN",
            player.mac_address,
        )
    else:
        if (
            player.mac_address
            and entry.data.get(CONF_MAC) != player.mac_address
        ):
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_MAC: player.mac_address}
            )
            _LOGGER.info("已保存有线网卡 MAC 用于网络唤醒: %s", player.mac_address)
        _LOGGER.info(
            "艾索洛播放器已连接: %s (%s, fw=%s)",
            player.device_name, player.model, player.sw_version,
        )

    entry.runtime_data = player
    await hass.config_entries.async_forward_entry_setups(entry, _PLATFORMS)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: EversoloPlayerConfigEntry
) -> bool:
    """Unload a config entry."""
    player: EversoloPlayer = entry.runtime_data
    await player.close()
    return await hass.config_entries.async_unload_platforms(entry, _PLATFORMS)
