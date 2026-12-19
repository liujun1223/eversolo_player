"""Config flow for the Eversolo Player integration."""

import json
import logging
import socket
import struct
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import probatio as vol
import serial
import serial.tools.list_ports

from homeassistant import config_entries
from homeassistant.config_entries import ConfigFlowResult

from .const import (
    CMD_STATUS,
    CONF_BAUDRATE,
    CONF_HOST,
    CONF_PORT,
    DEFAULT_BAUDRATE,
    DOMAIN,
    RESPONSE_HEADER,
    SUPPORTED_USB_VIDS,
)

if TYPE_CHECKING:
    # HA 2026.10 起 SsdpServiceInfo 为私有名，仅在类型检查时导入
    from homeassistant.components.ssdp import _SsdpServiceInfo

_LOGGER = logging.getLogger(__name__)


class EversoloPlayerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Eversolo player."""

    # 初始化艾索洛播放器配置流程

    VERSION = 1

    def __init__(self) -> None:
        """初始化配置流程!"""
        self._ssdp_host: str | None = None
        self._discovery_info: dict | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        # 只测试用户明确选择的串口，避免向其他设备的串口写入数据
        return await self.async_step_manual(user_input)

    async def async_step_ssdp(
        self, discovery_info: _SsdpServiceInfo
    ) -> ConfigFlowResult:
        """处理 SSDP 发现的 DLNA MediaRenderer，验证是否为艾索洛播放器。."""
        location = discovery_info.ssdp_location or ""
        host = urlparse(location).hostname
        if not host:
            return self.async_abort(reason="not_eversolo_device")

        # 局域网内所有 DLNA 渲染器都会触发本步骤（Apple TV、Sonos 等），
        # 用 TCP 26047 的 getDeviceInfo 验证这确实是艾索洛播放器
        device_info = await self.hass.async_add_executor_job(self._test_tcp, host)
        if not device_info:
            return self.async_abort(reason="not_eversolo_device")

        self._ssdp_host = host
        self._discovery_info = device_info

        # 唯一 ID 优先用设备 MAC，其次 SSDP UDN，最后退回 IP
        udn = (discovery_info.upnp.get("UDN") or "").removeprefix("uuid:")
        unique_id = device_info.get("mac") or udn or host
        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured()
        self.context["title_placeholders"] = {"name": self._build_title(device_info)}
        return await self.async_step_discovery_port()

    async def async_step_discovery_port(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """SSDP 发现后让用户选择连接播放器的串口。."""
        errors: dict[str, str] = {}
        assert self._discovery_info is not None

        if user_input is not None:
            port = user_input[CONF_PORT]
            if await self._test_port(port):
                return self.async_create_entry(
                    title=self._build_title(self._discovery_info),
                    data={
                        CONF_PORT: port,
                        CONF_BAUDRATE: DEFAULT_BAUDRATE,
                        CONF_HOST: self._ssdp_host,
                    },
                )
            errors["base"] = "no_device_found"

        ports = await self.hass.async_add_executor_job(
            serial.tools.list_ports.comports
        )
        candidates = [
            port.device for port in ports if self._is_likely_serial_device(port)
        ]
        if not candidates:
            return self.async_abort(reason="no_serial_port")

        return self.async_show_form(
            step_id="discovery_port",
            data_schema=vol.Schema({vol.Required(CONF_PORT): vol.In(candidates)}),
            errors=errors,
            description_placeholders={"name": self._build_title(self._discovery_info)},
        )

    def _build_title(self, data: dict) -> str:
        """根据设备信息构造在 HA 中显示的 title。."""
        model = data.get("model") or "Eversolo"
        return model.split("_")[-1] if "_" in model else model

    def _test_tcp(self, host: str) -> dict | None:
        """测试 TCP 26047 端口是否可连接并返回设备信息。."""
        try:
            with socket.create_connection((host, 26047), timeout=3) as sock:
                body = json.dumps({"cmd": "getDeviceInfo"}).encode("utf-8")
                header = struct.pack("!i", len(body))
                sock.sendall(header + body)
                response = b""
                while True:
                    chunk = sock.recv(1024)
                    if not chunk:
                        break
                    response += chunk
                    if b"}" in response:
                        break
            if len(response) < 4:
                _LOGGER.error("TCP response too short from %s", host)
                return None
            playroad = response[4:]
            data = json.loads(playroad.decode("utf-8"))
            if data.get("status") == "success":
                return data
            return None  # noqa: TRY300  与 RET505 冲突，优先 RET505 风格
        except OSError:
            _LOGGER.exception("TCP connect failed for %s", host)
            return None
        except (json.JSONDecodeError, struct.error):
            _LOGGER.exception("Malformed TCP response from %s", host)
            return None

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """让用户手动选择串口、波特率和可选 IP。."""
        errors = {}

        # 获取串口列表
        ports = await self.hass.async_add_executor_job(serial.tools.list_ports.comports)
        _LOGGER.info("Ports: %s", [p.device for p in ports])

        port_options = {
            port.device: f"{port.device} - {port.description}" for port in ports
        }

        # 用户提交
        if user_input is not None:
            port = user_input[CONF_PORT]
            host = user_input.get(CONF_HOST, "").strip()
            # 验证设备
            valid = await self._test_port(port)

            if not valid:
                errors["base"] = "no_device_found"
            else:
                title = "K5"
                if host:
                    device_info = await self.hass.async_add_executor_job(
                        self._test_tcp, host
                    )
                    if device_info:
                        title = self._build_title(device_info)
                # 防止重复添加
                await self.async_set_unique_id(port)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=title, data=user_input)

        # user_input为None时用空默认值，有值时进行回填
        previous = user_input or {}

        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_PORT, default=previous.get(CONF_PORT, "")
                    ): vol.In(port_options),
                    vol.Required(
                        CONF_BAUDRATE,
                        default=previous.get(CONF_BAUDRATE, DEFAULT_BAUDRATE),
                    ): vol.In([2400, 4800, 9600, 19200, 38400, 57600, 115200]),
                    vol.Optional(CONF_HOST, default=previous.get(CONF_HOST, "")): str,
                }
            ),
            errors=errors,
        )

    def _is_likely_serial_device(self, port) -> bool:
        # 检测是否是串口设备
        # 排除蓝牙，调制解调器等

        _LOGGER.debug(
            "Port=%s VID=%s PID=%s DESC=%s",
            port.device,
            hex(port.vid) if port.vid else None,
            hex(port.pid) if port.pid else None,
            port.description,
        )

        exclude_keywords = ["Bluetooth", "Modem", "Fax", "Keyboard", "Mouse"]

        # 排除明显无关设备
        if any(keyword in port.description for keyword in exclude_keywords):
            return False

        # VID白名单
        if port.vid in SUPPORTED_USB_VIDS:
            return True

        # 常见USB串口
        if "USB" in port.description or "UART" in port.description:
            return True

        # Linux常见串口
        if port.device.startswith("/dev/ttyUSB") or port.device.startswith("/dev/ttyS"):
            return True

        return False

    async def _test_port(self, port: str) -> bool:
        # 异步测试串口

        try:
            return await self.hass.async_add_executor_job(self._sync_test_port, port)
        except Exception:
            _LOGGER.exception("Error testing %s", port)
            return False

    def _sync_test_port(self, port: str) -> bool:
        # 同步执行的端口测试
        try:
            with serial.Serial(port, DEFAULT_BAUDRATE, timeout=1) as ser:
                # 等待串口稳定
                time.sleep(0.2)
                # 清空缓冲区
                ser.reset_input_buffer()
                ser.reset_output_buffer()
                # 发送状态查询命令
                ser.write(CMD_STATUS)
                # 等待设备响应
                time.sleep(0.3)
                response = ser.read(20)
                _LOGGER.debug("Port %s response: %s", port, response.hex())

                # 验证协议响应
                if not response:
                    return False
                return response[0] == RESPONSE_HEADER
        except Exception:
            _LOGGER.exception("Failed to test %s", port)
            return False
