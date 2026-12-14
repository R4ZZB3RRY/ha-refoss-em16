"""Request signing and response parsing for the legacy EM16 HTTP API.

The device accepts POST http://<host>/config. Newer Refoss firmware, and the
refoss_ha library, post energy monitors to /public and discover them with UDP
on port 9988. This legacy EM16 never sends that discovery reply. A live
capture on 2026-12-13 showed that /config works when the body is signed and
ElectricityX is asked for channel 65535. An empty ElectricityX payload makes
the device drop the connection.

Signing is md5 hex of messageId + key + timestamp, with an empty key when the
device has no user key set. messageId is 32 lowercase hex characters and
timestamp is Unix seconds.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import md5
import json
import time
import urllib.parse
import uuid

from .const import (
    ALL_CHANNELS,
    MILLIUNITS,
    NS_ELECTRICITY,
    UNUSED_VOLTAGE_MV,
)


@dataclass(frozen=True, slots=True)
class SystemInfo:
    """Identity block from Appliance.System.All."""

    uuid: str
    mac: str
    hardware_type: str
    hardware_version: str
    firmware_version: str
    subtype: str
    ip: str


@dataclass(frozen=True, slots=True)
class ChannelReading:
    """One channel, scaled into the units Home Assistant entities report."""

    channel: int
    power_w: float | None
    voltage_v: float | None
    current_a: float | None
    power_factor: float | None
    energy_kwh: float | None
    voltage_mv: float | None

    @property
    def unused(self) -> bool:
        """Return True when the input looks unwired.

        Unused inputs float at about 164 mV. A wired channel still shows mains
        voltage when its load is off, so voltage is the signal, not power.
        """
        if self.voltage_mv is None:
            return False
        return self.voltage_mv < UNUSED_VOLTAGE_MV


def compute_sign(message_id: str, timestamp: int, key: str = "") -> str:
    """Return md5 hex of messageId + key + timestamp."""
    return md5(f"{message_id}{key}{timestamp}".encode()).hexdigest()


def build_request(
    namespace: str,
    payload: dict[str, object],
    *,
    message_id: str | None = None,
    timestamp: int | None = None,
    key: str = "",
) -> dict[str, object]:
    """Build a signed GET envelope.

    message_id and timestamp are injectable so tests can lock the signature.
    The integration leaves them unset.
    """
    resolved_id = message_id if message_id is not None else uuid.uuid4().hex
    resolved_ts = int(time.time()) if timestamp is None else int(timestamp)
    return {
        "header": {
            "method": "GET",
            "namespace": namespace,
            "messageId": resolved_id,
            "timestamp": resolved_ts,
            "sign": compute_sign(resolved_id, resolved_ts, key),
            "payloadVersion": 1,
            "from": "/x",
            "triggerSrc": "HA",
        },
        "payload": payload,
    }


def electricity_request_payload() -> dict[str, object]:
    """Body that asks ElectricityX for every channel."""
    return {"electricity": {"channel": ALL_CHANNELS}}


def electricity_request() -> tuple[str, dict[str, object]]:
    """Namespace and payload for a full electricity poll."""
    return NS_ELECTRICITY, electricity_request_payload()


def encode_payload(envelope: dict[str, object]) -> bytes:
    """JSON with no spaces.

    aiohttp's default ``json=`` uses ``json.dumps``, which inserts a space
    after every ``:`` and ``,``. ``refoss_ha`` posts that form. This firmware
    answers a compact body (the shape that returns GETACK) and drops the
    spaced one with an empty reply.
    """
    return json.dumps(envelope, separators=(",", ":")).encode("utf-8")


def normalize_host(host: str) -> str:
    """Return a host[:port] suitable for an HTTP URL, or raise ValueError."""
    value = host.strip()
    if "://" in value:
        value = urllib.parse.urlparse(value).netloc
    else:
        value = value.split("/", 1)[0].strip()
    if not value or any(char.isspace() for char in value) or "@" in value:
        raise ValueError("invalid host")
    if len(value) > 253:
        raise ValueError("invalid host")
    return value


def endpoint_for_host(host: str) -> str:
    """Return the legacy EM16 config URL.

    refoss_ha posts non-R10 devices to /public. This firmware answers on
    /config, which is what was verified against the device.
    """
    return f"http://{normalize_host(host)}/config"


def normalize_mac(mac: str) -> str:
    """Return a lowercase colon-separated MAC, or "" when it is not 12 hex digits."""
    hex_chars = "".join(char for char in mac.lower() if char in "0123456789abcdef")
    if len(hex_chars) != 12:
        return ""
    return ":".join(hex_chars[index : index + 2] for index in range(0, 12, 2))


def payload_from_response(data: object, message_id: str) -> dict[str, object]:
    """Return the payload of a GETACK addressed to this request."""
    if not isinstance(data, dict):
        raise ValueError("response was not an object")
    header = data.get("header")
    if not isinstance(header, dict):
        raise ValueError("response had no header")
    method = header.get("method")
    if method != "GETACK":
        raise ValueError(f"unexpected method {method!r}")
    response_id = header.get("messageId")
    if response_id is not None and response_id != message_id:
        raise ValueError("response messageId did not match the request")
    payload = data.get("payload")
    if not isinstance(payload, dict):
        raise ValueError("response had no payload")
    return payload


def is_em16(info: SystemInfo) -> bool:
    """Return True when System.All reported hardware type em16."""
    return info.hardware_type.lower() == "em16"


def parse_system_all(payload: dict[str, object]) -> SystemInfo:
    """Parse Appliance.System.All payload.all.system."""
    all_block = payload.get("all")
    if not isinstance(all_block, dict):
        raise ValueError("System.All payload has no all block")
    system = all_block.get("system")
    if not isinstance(system, dict):
        raise ValueError("System.All payload has no system block")
    hardware = system.get("hardware")
    firmware = system.get("firmware")
    if not isinstance(hardware, dict) or not isinstance(firmware, dict):
        raise ValueError("System.All payload is missing hardware or firmware")
    raw_uuid = hardware.get("uuid")
    if not isinstance(raw_uuid, str) or not raw_uuid.strip():
        raise ValueError("System.All payload has no device uuid")
    mac = hardware.get("macAddress")
    return SystemInfo(
        uuid=raw_uuid.strip(),
        mac=normalize_mac(mac if isinstance(mac, str) else ""),
        hardware_type=_text(hardware.get("type")),
        hardware_version=_text(hardware.get("version")),
        firmware_version=_text(firmware.get("version")),
        subtype=_text(hardware.get("subType")),
        ip=_text(firmware.get("innerIp")),
    )


def parse_runtime(payload: dict[str, object]) -> int | None:
    """Return the Wi-Fi signal percentage from Appliance.System.Runtime."""
    runtime = payload.get("runtime")
    if not isinstance(runtime, dict):
        return None
    signal = runtime.get("signal")
    if isinstance(signal, bool) or not isinstance(signal, (int, float)):
        return None
    return int(signal)


def parse_electricity(payload: dict[str, object]) -> dict[int, ChannelReading]:
    """Parse an ElectricityX payload into scaled channel readings.

    The monthly energy counter is returned as-is (in kWh), not added onto a
    previous reading. Home Assistant's total_increasing state class treats a
    drop, which is what the device does at the start of the month, as a meter
    reset. Hiding that drop would stall the Energy dashboard.
    """
    raw = payload.get("electricity")
    if isinstance(raw, dict):
        raw_channels: list[object] = [raw]
    elif isinstance(raw, list):
        raw_channels = raw
    else:
        raise ValueError("ElectricityX payload has no electricity list")
    if not raw_channels:
        raise ValueError("ElectricityX payload listed no channels")

    channels: dict[int, ChannelReading] = {}
    for item in raw_channels:
        reading = _parse_channel(item)
        channels[reading.channel] = reading
    return channels


def _parse_channel(item: object) -> ChannelReading:
    if not isinstance(item, dict):
        raise ValueError("ElectricityX channel was not an object")
    channel = item.get("channel")
    if isinstance(channel, bool) or not isinstance(channel, int):
        raise ValueError("ElectricityX channel number was missing")
    voltage_mv = _optional_number(item.get("voltage"), "voltage")
    return ChannelReading(
        channel=channel,
        power_w=_scale(item.get("power"), "power"),
        voltage_v=_scale(voltage_mv, "voltage") if voltage_mv is not None else None,
        current_a=_scale(item.get("current"), "current"),
        power_factor=_optional_number(item.get("factor"), "factor"),
        energy_kwh=_energy_kwh(item.get("mConsume")),
        voltage_mv=voltage_mv,
    )


def _scale(value: object, field: str) -> float | None:
    """Divide a milli-unit reading by 1000. None stays None."""
    if value is None:
        return None
    number = _require_number(value, field)
    return number / MILLIUNITS


def _energy_kwh(value: object) -> float | None:
    """Convert this month's watt-hours to kWh. Export (negative) is not consumption."""
    if value is None:
        return None
    watt_hours = _require_number(value, "mConsume")
    return max(0.0, watt_hours) / MILLIUNITS


def _optional_number(value: object, field: str) -> float | None:
    if value is None:
        return None
    return _require_number(value, field)


def _require_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"ElectricityX field {field} was not a number")
    return float(value)


def _text(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()
