"""Unit tests for Wake-on-LAN packet helpers."""

# ruff: noqa: E402

from pathlib import Path
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from custom_components.eversolo_player.const import WOL_BROADCAST, WOL_PORT
from custom_components.eversolo_player.wol import (
    broadcast_addresses,
    build_magic_packet,
    normalize_mac,
)


def test_build_magic_packet() -> None:
    """Magic packet is 6 x FF followed by the MAC repeated 16 times."""
    mac = "80:0a:80:5c:ff:b3"
    mac_bytes = bytes([0x80, 0x0A, 0x80, 0x5C, 0xFF, 0xB3])

    packet = build_magic_packet(mac)

    assert len(packet) == 102
    assert packet[:6] == b"\xff" * 6
    assert packet[6:] == mac_bytes * 16


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("80-0a-80-5c-ff-b3", "80:0A:80:5C:FF:B3"),
        ("800a805cffb3", "80:0A:80:5C:FF:B3"),
        (" 80:0A:80:5C:FF:B3 ", "80:0A:80:5C:FF:B3"),
        ("80:0a:80:5c:ff:b3", "80:0A:80:5C:FF:B3"),
    ],
)
def test_normalize_mac(raw: str, expected: str) -> None:
    """Colon/hyphen forms and case are accepted and normalized."""
    assert normalize_mac(raw) == expected


@pytest.mark.parametrize(
    "mac",
    ["", "not-a-mac", "80:0a:80:5c:ff", "80:0a:80:5c:ff:zz", "80:0a:80:5c:ff:b3:00"],
)
def test_invalid_mac_rejected(mac: str) -> None:
    """Invalid MAC addresses raise instead of sending a bad packet."""
    with pytest.raises(ValueError):
        build_magic_packet(mac)


def test_broadcast_addresses() -> None:
    """IPv4 hosts get limited and directed /24 broadcast; hostnames only limited."""
    assert broadcast_addresses("192.168.110.2") == [
        WOL_BROADCAST,
        "192.168.110.255",
    ]
    assert broadcast_addresses("eversolo.local") == [WOL_BROADCAST]


def test_wol_defaults_match_documented_port() -> None:
    """Official docs: broadcast 255.255.255.255 UDP 9517."""
    assert WOL_BROADCAST == "255.255.255.255"
    assert WOL_PORT == 9517
