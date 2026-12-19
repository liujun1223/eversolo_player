"""Wake-on-LAN helpers for Eversolo players (wired Ethernet)."""

import socket
from typing import Final

from .const import WOL_BROADCAST, WOL_PORT

_MAC_SEPARATORS: Final = (":", "-")


def normalize_mac(mac_address: str) -> str:
    """Return a MAC address in upper-case colon-separated form."""
    normalized = mac_address.strip()
    if len(normalized) == 12 and all(
        character in "0123456789abcdefABCDEF" for character in normalized
    ):
        normalized = ":".join(normalized[i : i + 2] for i in range(0, 12, 2))
    for separator in _MAC_SEPARATORS:
        normalized = normalized.replace(separator, ":")
    parts = normalized.split(":")
    if len(parts) != 6 or any(
        len(part) != 2 or any(char not in "0123456789abcdefABCDEF" for char in part)
        for part in parts
    ):
        raise ValueError(f"Invalid MAC address: {mac_address}")
    return ":".join(part.upper() for part in parts)


def build_magic_packet(mac_address: str) -> bytes:
    """Build a Wake-on-LAN magic packet: 6xFF + MAC repeated 16 times."""
    normalized = normalize_mac(mac_address)
    mac_bytes = bytes(int(part, 16) for part in normalized.split(":"))
    return b"\xff" * 6 + mac_bytes * 16


def send_magic_packet(
    mac_address: str,
    *,
    broadcast: str = WOL_BROADCAST,
    port: int = WOL_PORT,
    repeat: int = 3,
    source_ip: str | None = None,
) -> int:
    """Broadcast a Wake-on-LAN magic packet and return bytes sent."""
    packet = build_magic_packet(mac_address)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        if source_ip:
            # Multi-homed hosts must send the broadcast out of the LAN interface.
            sock.bind((source_ip, 0))
        sent = 0
        for _ in range(repeat):
            sent += sock.sendto(packet, (broadcast, port))
    return sent


def broadcast_addresses(host: str) -> list[str]:
    """Return limited and (for IPv4) /24 directed broadcast addresses."""
    addresses = [WOL_BROADCAST]
    parts = host.split(".")
    if len(parts) == 4 and all(part.isdigit() and 0 <= int(part) <= 255 for part in parts):
        directed = ".".join([*parts[:3], "255"])
        if directed not in addresses:
            addresses.append(directed)
    return addresses


def local_ip_for(host: str) -> str | None:
    """Return the local IPv4 address used to reach the device, if any."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect((host, 9))
            return str(sock.getsockname()[0])
        except OSError:
            return None
