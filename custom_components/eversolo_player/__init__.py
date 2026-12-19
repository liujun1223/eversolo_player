"""The Eversolo Player integration - HTTP REST API."""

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
    API_GET_STATE,
    API_PLAY_LAST,
    API_PLAY_NEXT,
    API_PLAY_OR_PAUSE,
    API_SENDKEY_PREFIX,
    CONF_HOST,
    CONF_PORT,
    DEFAULT_PORT,
    DOMAIN,
    SENDKEY_MUTE,
    SENDKEY_POWER_ON,
    SENDKEY_VOLUME_DOWN,
    SENDKEY_VOLUME_UP,
    STATE_PAUSED,
    STATE_PLAYING,
)

_LOGGER = logging.getLogger(__name__)

_PLATFORMS: list[Platform] = [Platform.MEDIA_PLAYER]

type EversoloPlayerConfigEntry = ConfigEntry[EversoloPlayer]


class EversoloPlayer:
    """艾索洛播放器 HTTP REST API 客户端.

    协议: HTTP REST, 默认端口 9529, 基于芝杜(Zidoo)固件
    实测确认 (DMP-A6, fw=v1.6.40):
    - MusicControl v2: getState, playOrPause, playNext/playLast, getPlayQueue 有效
    - MusicControl v1 (pause/stop) 和 v2 playMusic: 返回 200 但不改变 state
    - ControlCenter/sendkey: 遥控器按键 (音量+/- , 静音, PowerOn 等)
    """

    def __init__(self, host: str, port: int = DEFAULT_PORT) -> None:
        self.host = host
        self.port = port
        self._base_url = f"http://{host}:{port}"
        self._session: aiohttp.ClientSession | None = None
        self.available = False
        self.model: str | None = None
        self.sw_version: str | None = None
        self.mac_address: str | None = None
        self.device_name: str | None = None

    async def _get_session(self) -> aiohttp.ClientSession:
        """延迟创建的 aiohttp session."""
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
            self._session = None

    async def _api_get(self, path: str) -> dict[str, Any] | None:
        """发 GET 请求到艾索洛 HTTP API, 返回 JSON 或 None."""
        url = self._base_url + path
        try:
            session = await self._get_session()
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as resp:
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
        except (aiohttp.ClientError, json.JSONDecodeError, TimeoutError) as err:
            _LOGGER.debug("HTTP GET %s failed: %s", path, err)
            return None

    # ----- 公开 API -----

    async def get_state(self) -> dict[str, Any] | None:
        """获取播放状态 + 音量 + 当前曲目 + 设备信息."""
        data = await self._api_get(API_GET_STATE)
        if data is not None:
            device_info = data.get("deviceInfo", {})
            self.model = device_info.get("model")
            self.sw_version = device_info.get("version")
            self.device_name = device_info.get("deviceName")
            self.mac_address = device_info.get("net_mac")
            self.available = True
        return data

    async def get_play_queue(
        self, start: int = 0, count: int = 20
    ) -> dict[str, Any] | None:
        """获取播放队列 (支持分页).

        Args:
            start: 起始位置 (0-based).
            count: 每页数量. -1 = 全部.

        Returns:
            {id, start, count, total, array: [{id, type, title, artist, album, duration, albumArt, ...}]}
        """
        if start == 0 and count == -1:
            path = API_GET_PLAY_QUEUE
        else:
            path = f"{API_GET_PLAY_QUEUE}?start={start}&count={count}"
        data = await self._api_get(path)
        if data is not None and isinstance(data.get("array"), list):
            return data
        return None

    async def play_or_pause(self) -> bool:
        """播放/暂停切换 (唯一能改变播放状态的 v2 API)."""
        return (await self._api_get(API_PLAY_OR_PAUSE)) is not None

    async def play(self) -> bool:
        """恢复播放.

        这个固件上 playMusic 无效, 所以先查 state, 如果暂停则发 playOrPause.
        """
        data = await self.get_state()
        if data is None:
            return False
        if data.get("state") == STATE_PAUSED:
            return await self.play_or_pause()
        return True  # 已经在播放, 无需操作

    async def pause(self) -> bool:
        """暂停.

        这个固件上 v1 pause 无效, 所以先查 state, 如果播放则发 playOrPause.
        """
        data = await self.get_state()
        if data is None:
            return False
        if data.get("state") == STATE_PLAYING:
            return await self.play_or_pause()
        return True  # 已经暂停, 无需操作

    async def stop(self) -> bool:
        """停止 (这个固件上 stop 命令无效, 用 pause 代替)."""
        return await self.pause()

    async def next_track(self) -> bool:
        """下一首 (v2 playNext, GET 无参数, 实测有效)."""
        return (await self._api_get(API_PLAY_NEXT)) is not None

    async def previous_track(self) -> bool:
        """上一首 (v2 playLast, GET 无参数, 实测有效)."""
        return (await self._api_get(API_PLAY_LAST)) is not None

    async def _sendkey(self, key: str) -> bool:
        """发送 ControlCenter 遥控器按键 (芝杜通用接口)."""
        path = f"{API_SENDKEY_PREFIX}?key={key}"
        return (await self._api_get(path)) is not None

    async def volume_up(self) -> bool:
        """音量+1 步 (每次 +2, 实测)."""
        return await self._sendkey(SENDKEY_VOLUME_UP)

    async def volume_down(self) -> bool:
        """音量-1 步 (每次 -2, 实测)."""
        return await self._sendkey(SENDKEY_VOLUME_DOWN)

    async def mute(self) -> bool:
        """静音切换 (toggle)."""
        return await self._sendkey(SENDKEY_MUTE)

    async def power_on(self) -> bool:
        """开机 (ControlCenter Key.PowerOn, 实测返回 200).

        注意: 设备关机后网络不可用, 此命令无效. 实际上等同于待机唤醒.
        """
        return await self._sendkey(SENDKEY_POWER_ON)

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
    )

    connected = await player.test_connection()
    if not connected:
        raise ConfigEntryNotReady(
            f"无法连接艾索洛播放器 http://{player.host}:{player.port},请检查 IP 和网络"
        )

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
