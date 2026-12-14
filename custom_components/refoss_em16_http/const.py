"""Constants for the Refoss EM16 HTTP integration."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

DOMAIN = "refoss_em16_http"

MANUFACTURER = "Refoss"
MODEL = "EM16"
DEFAULT_TITLE = "Refoss EM16"

CONF_HOST = "host"
CONF_NAME = "name"
CONF_MAC = "mac"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_UUID = "uuid"
CONF_FIRMWARE = "firmware"
CONF_HW_VERSION = "hw_version"
CONF_MODEL = "model"

DEFAULT_SCAN_INTERVAL = 10
MIN_SCAN_INTERVAL = 5
MAX_SCAN_INTERVAL = 3600

# Wi-Fi to this ESP32 is often around 200 ms and sometimes stalls. 15 seconds
# covers a slow connect or read; a rejected request still fails immediately.
REQUEST_TIMEOUT_SECONDS = 15
REQUEST_RETRIES = 1
RETRY_DELAY_SECONDS = 0.3

# Captured unused inputs sit around 164 mV. A connected circuit reads mains
# voltage (about 120 V or 230 V). Anything under 1 V is treated as unused.
UNUSED_VOLTAGE_MV = 1000

NS_SYSTEM_ALL = "Appliance.System.All"
NS_RUNTIME = "Appliance.System.Runtime"
NS_ELECTRICITY = "Appliance.Control.ElectricityX"

# 65535 asks ElectricityX for every channel in one response.
ALL_CHANNELS = 65535

# Raw units, confirmed against homeassistant.components.refoss and
# Refoss/refoss-homeassistant (domain refoss_lan): power is divided by 1000
# into watts, voltage is left in millivolts, current in milliamps, and
# mConsume is watt-hours with no scale. This integration reports volts,
# amps, and kilowatt-hours, so voltage, current, and energy are divided
# by 1000 as well. The captured sample satisfies V * I * PF ≈ P only after
# those three electrical scales.
MILLIUNITS = 1000

# Terminal labels printed on the EM16, matching the core Refoss integration.
# Channels 1-6 are block A, 7-12 block B, 13-18 block C.
CHANNEL_LABELS: dict[int, str] = {
    1: "A1",
    2: "A2",
    3: "A3",
    4: "A4",
    5: "A5",
    6: "A6",
    7: "B1",
    8: "B2",
    9: "B3",
    10: "B4",
    11: "B5",
    12: "B6",
    13: "C1",
    14: "C2",
    15: "C3",
    16: "C4",
    17: "C5",
    18: "C6",
}


def channel_label(channel: int) -> str:
    """Return the panel label for a channel number."""
    return CHANNEL_LABELS.get(channel, f"Channel {channel}")


def parse_scan_interval(value: object) -> int:
    """Return a scan interval in seconds, or raise ValueError."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError("scan interval must be a number")
    try:
        number = float(value)
    except ValueError as err:
        raise ValueError("scan interval must be a number") from err
    if not number.is_integer():
        raise ValueError("scan interval must be a whole number of seconds")
    seconds = int(number)
    if seconds < MIN_SCAN_INTERVAL or seconds > MAX_SCAN_INTERVAL:
        raise ValueError(
            f"scan interval must be from {MIN_SCAN_INTERVAL} to {MAX_SCAN_INTERVAL}"
        )
    return seconds


def scan_interval_seconds(options: Mapping[str, Any]) -> int:
    """Return the configured scan interval, or the default if it is unusable."""
    raw = options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
    try:
        return parse_scan_interval(raw)
    except ValueError:
        return DEFAULT_SCAN_INTERVAL
