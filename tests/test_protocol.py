"""Signing and response parsing for the captured EM16 payload."""

from __future__ import annotations

from hashlib import md5
import json
from pathlib import Path
import re

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
MESSAGE_ID = "00112233445566778899aabbccddeeff"
TIMESTAMP = 1_700_000_000


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_sign_is_md5_of_message_id_key_and_timestamp(protocol) -> None:
    """The device key is an empty string when no key has been set."""
    signed = protocol.compute_sign(MESSAGE_ID, TIMESTAMP, key="")
    assert signed == md5(f"{MESSAGE_ID}{TIMESTAMP}".encode()).hexdigest()
    with_key = protocol.compute_sign(MESSAGE_ID, TIMESTAMP, key="secret")
    assert with_key == md5(f"{MESSAGE_ID}secret{TIMESTAMP}".encode()).hexdigest()
    assert with_key != signed


def test_electricity_request_uses_the_verified_envelope(protocol) -> None:
    """ElectricityX needs a real sign and channel 65535.

    An empty payload makes this firmware drop the connection.
    """
    body = protocol.build_request(
        "Appliance.Control.ElectricityX",
        protocol.electricity_request_payload(),
        message_id=MESSAGE_ID,
        timestamp=TIMESTAMP,
    )
    header = body["header"]
    assert header == {
        "method": "GET",
        "namespace": "Appliance.Control.ElectricityX",
        "messageId": MESSAGE_ID,
        "timestamp": TIMESTAMP,
        "sign": protocol.compute_sign(MESSAGE_ID, TIMESTAMP),
        "payloadVersion": 1,
        "from": "/x",
        "triggerSrc": "HA",
    }
    assert body["payload"] == {"electricity": {"channel": 65535}}
    assert body["payload"] != {}


def test_payload_json_is_compact_and_signed(protocol) -> None:
    """System.All is signed, and the body has no spaces for this firmware."""
    envelope = protocol.build_request(
        "Appliance.System.All",
        {},
        message_id=MESSAGE_ID,
        timestamp=TIMESTAMP,
    )
    raw = protocol.encode_payload(envelope)
    assert b" " not in raw
    assert b'"namespace":"Appliance.System.All"' in raw
    parsed = json.loads(raw)
    assert parsed["header"]["sign"] == protocol.compute_sign(MESSAGE_ID, TIMESTAMP)
    assert parsed["header"]["sign"] != ""
    assert parsed["payload"] == {}


def test_generated_message_id_is_32_lowercase_hex(protocol) -> None:
    body = protocol.build_request("Appliance.System.All", {}, timestamp=TIMESTAMP)
    message_id = body["header"]["messageId"]
    assert re.fullmatch(r"[0-9a-f]{32}", message_id)
    assert body["header"]["sign"] == protocol.compute_sign(message_id, TIMESTAMP)


def test_endpoint_is_the_legacy_config_path(protocol) -> None:
    assert protocol.endpoint_for_host("172.18.50.55") == "http://172.18.50.55/config"
    assert (
        protocol.endpoint_for_host("http://172.18.50.55/config")
        == "http://172.18.50.55/config"
    )
    assert protocol.normalize_host("  172.18.50.55:80/config  ") == "172.18.50.55:80"
    with pytest.raises(ValueError):
        protocol.normalize_host("  ")
    with pytest.raises(ValueError):
        protocol.normalize_host("http://user:pass@172.18.50.55")


def test_response_envelope_must_ack_this_request(protocol) -> None:
    payload = _load("electricity_sample.json")
    wrapped = {
        "header": {"method": "GETACK", "messageId": MESSAGE_ID},
        "payload": payload,
    }
    assert protocol.payload_from_response(wrapped, MESSAGE_ID) == payload

    missing_id = {
        "header": {"method": "GETACK"},
        "payload": payload,
    }
    assert protocol.payload_from_response(missing_id, MESSAGE_ID) == payload

    with pytest.raises(ValueError, match="messageId"):
        protocol.payload_from_response(
            {"header": {"method": "GETACK", "messageId": "other"}, "payload": {}},
            MESSAGE_ID,
        )
    with pytest.raises(ValueError, match="method"):
        protocol.payload_from_response(
            {"header": {"method": "ERROR"}, "payload": {}},
            MESSAGE_ID,
        )


def test_system_all_sample_identifies_the_em16(protocol) -> None:
    """Identity fields captured from the device, in the documented System.All shape."""
    info = protocol.parse_system_all(_load("system_all_sample.json"))
    assert protocol.is_em16(info)
    assert info.uuid == "25091705642473740701c4e7ae210408"
    assert info.mac == "c4:e7:ae:21:04:08"
    assert info.firmware_version == "3.1.12"
    assert info.hardware_version == "3.0.0"
    assert info.subtype == "us"
    assert info.ip == "172.18.50.55"
    assert protocol.normalize_mac("C4E7AE210408") == info.mac
    assert not protocol.is_em16(
        protocol.SystemInfo("u", "", "r10", "", "", "", "")
    )


def test_runtime_sample_is_a_wifi_percentage(protocol) -> None:
    assert protocol.parse_runtime(_load("runtime_sample.json")) == 99
    assert protocol.parse_runtime({}) is None


def test_electricity_sample_scales_to_si_units(protocol) -> None:
    """Captured channels. Raw values are mW, mV, mA, and Wh; factor is already 0-1."""
    channels = protocol.parse_electricity(_load("electricity_sample.json"))

    channel_1 = channels[1]
    assert channel_1.power_w == pytest.approx(983.691)
    assert channel_1.voltage_v == pytest.approx(122.533)
    assert channel_1.current_a == pytest.approx(8.446)
    assert channel_1.power_factor == pytest.approx(0.9504)
    assert channel_1.energy_kwh == pytest.approx(469.311)
    assert channel_1.voltage_mv == pytest.approx(122533)
    assert channel_1.unused is False
    assert channel_1.voltage_v * channel_1.current_a * channel_1.power_factor == (
        pytest.approx(channel_1.power_w, rel=0.01)
    )

    channel_2 = channels[2]
    assert channel_2.power_w == pytest.approx(0)
    assert channel_2.current_a == pytest.approx(0)
    assert channel_2.voltage_v == pytest.approx(122.544)
    assert channel_2.energy_kwh == pytest.approx(113.528)
    assert channel_2.unused is False

    channel_7 = channels[7]
    assert channel_7.power_w == pytest.approx(96.812)
    assert channel_7.voltage_v == pytest.approx(121.349)
    assert channel_7.current_a == pytest.approx(0.914)
    assert channel_7.voltage_v * channel_7.current_a * channel_7.power_factor == (
        pytest.approx(channel_7.power_w, rel=0.01)
    )

    channel_8 = channels[8]
    assert channel_8.power_w == pytest.approx(21.188)
    assert channel_8.energy_kwh == pytest.approx(116.308)
    assert channel_8.voltage_v * channel_8.current_a * channel_8.power_factor == (
        pytest.approx(channel_8.power_w, rel=0.01)
    )

    unused = channels[18]
    assert unused.voltage_v == pytest.approx(0.164)
    assert unused.voltage_mv == pytest.approx(164)
    assert unused.power_w == pytest.approx(0)
    assert unused.energy_kwh == pytest.approx(0)
    assert unused.unused is True


def test_monthly_counter_is_exposed_without_being_accumulated(protocol) -> None:
    """A month rollover stays visible so total_increasing can see the reset."""
    high = protocol.parse_electricity(
        {
            "electricity": [
                {
                    "channel": 1,
                    "current": 0,
                    "voltage": 120000,
                    "power": 0,
                    "mConsume": 469311,
                    "factor": 0,
                }
            ]
        }
    )[1]
    reset = protocol.parse_electricity(
        {
            "electricity": [
                {
                    "channel": 1,
                    "current": 0,
                    "voltage": 120000,
                    "power": 0,
                    "mConsume": 15,
                    "factor": 0,
                }
            ]
        }
    )[1]
    assert high.energy_kwh == pytest.approx(469.311)
    assert reset.energy_kwh == pytest.approx(0.015)
    assert reset.energy_kwh < high.energy_kwh


def test_negative_consumption_is_not_reported_as_energy(protocol) -> None:
    reading = protocol.parse_electricity(
        {
            "electricity": [
                {
                    "channel": 1,
                    "current": 0,
                    "voltage": 120000,
                    "power": 0,
                    "mConsume": -50,
                    "factor": 0,
                }
            ]
        }
    )[1]
    assert reading.energy_kwh == pytest.approx(0)


def test_single_channel_object_and_unused_threshold(protocol) -> None:
    near = protocol.parse_electricity(
        {"electricity": {"channel": 3, "voltage": 999, "power": 0, "current": 0}}
    )[3]
    at_one_volt = protocol.parse_electricity(
        {"electricity": {"channel": 3, "voltage": 1000, "power": 0, "current": 0}}
    )[3]
    assert near.unused is True
    assert at_one_volt.unused is False
    assert near.energy_kwh is None


def test_channel_labels_match_the_em16_terminals(const) -> None:
    assert const.channel_label(1) == "A1"
    assert const.channel_label(6) == "A6"
    assert const.channel_label(7) == "B1"
    assert const.channel_label(12) == "B6"
    assert const.channel_label(13) == "C1"
    assert const.channel_label(18) == "C6"
    assert const.channel_label(19) == "Channel 19"
    assert const.parse_scan_interval(10) == 10
    assert const.parse_scan_interval(10.0) == 10
    assert const.parse_scan_interval("30") == 30
    assert const.scan_interval_seconds({}) == 10
    with pytest.raises(ValueError):
        const.parse_scan_interval(4)
    with pytest.raises(ValueError):
        const.parse_scan_interval(10.5)
    with pytest.raises(ValueError):
        const.parse_scan_interval(True)
