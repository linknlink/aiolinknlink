"""Tests for the iBG local LAN client."""

from __future__ import annotations

import json
import struct

import pytest

from aiolinknlink import (
    PID_8_CHANNEL_LIGHT_SWITCH,
    PID_DLT645_ELECTRICITY_METER,
    PID_DTU,
    PID_EAC1_PANEL,
    PID_ELECTRIC_VALVE_CONTROLLER,
    PID_ESENSOR_2000,
    PID_ESENSOR_2000_GEN1,
    PID_ESENSOR_2000_GEN2,
    PID_GAS_BOILER,
    PID_GAS_BOILER_RESET,
    PID_MODBUS_AC,
    PID_MODBUS_AIR_QUALITY,
    PID_MODBUS_ELECTRICITY_METER,
    PID_MODBUS_FREQUENCY_CONVERTER,
    PID_MODBUS_LIGHTING,
    PID_MODBUS_MULTI_SENSOR,
    PID_MODBUS_OCCUPANCY,
    PID_MODBUS_PRESSURE,
    PID_MODBUS_VALVE,
    PID_MODBUS_WATER_METER,
    PID_SINGLE_CHANNEL_LIGHT_SWITCH,
    PID_SMART_BREAKER,
    PID_THREE_CHANNEL_LIGHT_SWITCH,
    PID_TWO_CHANNEL_LIGHT_SWITCH,
    PID_WATER_AC_PANEL,
    PID_WATER_COOLED_CHILLER,
    IbgClient,
    IbgConnectionError,
    IbgDevice,
    IbgProtocolError,
    IbgSession,
    IbgSubDevice,
)
from aiolinknlink.ibg import PID_BOX7_CONTROLLER, PID_SR3_SENSOR, normalize_subdevice_state
from aiolinknlink.protocol import dna, gateway

GATEWAY = IbgDevice(
    id="001122334455",
    ip="192.168.1.10",
    port=80,
    mac="00:11:22:33:44:55",
    type_id=0x2B71,
)
SESSION_KEY = b"0123456789abcdef"
SENSOR_DID = "00112233445566778899aabbccddeeff"
BOX7_DID = "00112233445566778899aabbccddeef0"
DTU_DID = "00112233445566778899aabbccddeef1"
MODBUS_AC_DID = "00112233445566778899aabbccddeef2"
WATER_AC_PANEL_DID = "00112233445566778899aabbccddeef3"
EAC1_DID = "00112233445566778899aabbccddeef4"
LIGHT8_DID = "00112233445566778899aabbccddeef6"
SINGLE_CHANNEL_LIGHT_DID = "00112233445566778899aabbccddeef7"
TWO_CHANNEL_LIGHT_DID = "00112233445566778899aabbccddeef8"
THREE_CHANNEL_LIGHT_DID = "00112233445566778899aabbccddeef9"


def _response_packet(request: bytes, key: bytes, response: bytes) -> bytes:
    header, _body = dna.parse_blc_packet(request)
    return dna.build_blc_packet(header, dna.build_blc_encrypted_payload(response, key))


def _entry(index: int, *, pid: str = PID_SR3_SENSOR, offline: int = 0) -> dict[str, object]:
    return {
        "did": f"{index:032x}",
        "pid": pid,
        "name": f"Sensor {index}",
        "offline": offline,
    }


async def test_connect_uses_compact_auth_and_extracts_session_key() -> None:
    seen_request = False

    async def exchange(
        _ip: str,
        _port: int,
        packet: bytes,
        _timeout: float,
        _accept: dna.PacketAcceptor | None,
    ) -> bytes:
        nonlocal seen_request
        seen_request = True
        header, body = dna.parse_blc_packet(packet)
        assert header.message_type == dna.MESSAGE_TYPE_AUTH
        assert header.device_type == GATEWAY.type_id
        _aes, auth = dna.parse_blc_encrypted_payload(body, dna.INITIAL_KEY)
        assert auth[4:28] == dna.mac_bytes(GATEWAY.mac) * 4
        return _response_packet(packet, dna.INITIAL_KEY, struct.pack("<I", 1) + SESSION_KEY)

    session = await IbgClient().connect(GATEWAY, exchange=exchange)

    assert seen_request
    assert session.session_key == SESSION_KEY
    assert session.last_auth_at is not None
    assert SESSION_KEY.hex() not in repr(session)


async def test_connect_accepts_previously_paired_local_key_without_auth_exchange() -> None:
    async def exchange(*_args: object) -> bytes:
        raise AssertionError("locked gateway must not be paired again")

    session = await IbgClient().connect(GATEWAY, local_key=SESSION_KEY, exchange=exchange)

    assert session.session_key == SESSION_KEY
    assert session.last_auth_at is not None

    with pytest.raises(IbgConnectionError, match="16 bytes"):
        await IbgClient().connect(GATEWAY, local_key=b"short")


async def test_paginated_subdevice_list_and_safe_state() -> None:
    pages = [_entry(index) for index in range(21)]
    status_payload = {
        "status": 0,
        "did": SENSOR_DID,
        "pid": PID_SR3_SENSOR,
        "envtemp": 257,
        "envhumid": 524,
        "envlux": 126,
        "battery": 100,
        "pir_detected": 1,
        "keypressed": 2,
        "password": "must-not-be-exposed",
        "network_key": "must-not-be-exposed",
    }

    async def exchange(
        _ip: str,
        _port: int,
        packet: bytes,
        _timeout: float,
        _accept: dna.PacketAcceptor | None,
    ) -> bytes:
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        if frame.command_type == gateway.CMD_GATEWAY_LIST:
            index = int(frame.payload["index"])
            response = gateway.build_gateway_frame(
                gateway.CMD_GATEWAY_LIST_RESPONSE,
                {"status": 0, "index": index, "total": len(pages), "list": pages[index : index + 10]},
            )
        else:
            assert frame.command_type == gateway.CMD_GET_STATUS
            response = gateway.build_gateway_frame(gateway.CMD_STATUS_RESPONSE, status_payload)
        return _response_packet(packet, SESSION_KEY, response)

    client = IbgClient()
    session = IbgSession(device=GATEWAY, session_key=SESSION_KEY, command_sequence=10)
    devices = await client.list_subdevices(session, exchange=exchange)
    assert len(devices) == 21

    requested = IbgSubDevice(SENSOR_DID, PID_SR3_SENSOR, "Room sensor", True)
    state = await client.get_subdevice_state(session, requested, exchange=exchange)
    assert state.values == {
        "temperature": 25.7,
        "humidity": 52.4,
        "illuminance": 126,
        "battery": 100,
        "occupancy": True,
        "keypressed": 2,
    }
    assert "password" not in state.values
    assert "network_key" not in state.values


def test_state_normalization_rejects_unreviewed_and_invalid_values() -> None:
    assert normalize_subdevice_state("0" * 32, {"envtemp": 230}) == {}
    values = normalize_subdevice_state(
        PID_SR3_SENSOR,
        {
            "envtemp": True,
            "envhumid": 1001,
            "envlux": -1,
            "battery": 101,
            "pir_detected": 3,
            "keypressed": True,
            "mqtt_password": "secret",
        },
    )
    assert values == {}


def test_state_normalization_accepts_confirmed_key_values_only() -> None:
    assert normalize_subdevice_state(PID_SR3_SENSOR, {"keypressed": 1}) == {"keypressed": 1}
    assert normalize_subdevice_state(PID_SR3_SENSOR, {"keypressed": 2}) == {"keypressed": 2}
    assert normalize_subdevice_state(PID_SR3_SENSOR, {"keypressed": 0}) == {}


def test_esensor_2000_state_normalization_uses_documented_scaling_and_enums() -> None:
    values = normalize_subdevice_state(
        PID_ESENSOR_2000_GEN2,
        {
            "envtemp": 237,
            "envhumid": 4960,
            "battery": 100,
            "pir_detected": 1,
            "keypressed": 3,
            "envlux": 1,
            "password": "must-not-be-exposed",
        },
    )

    assert values == {
        "temperature": 23.7,
        "humidity": 49.6,
        "battery": 100,
        "occupancy": True,
        "keypressed": 3,
        "illuminance": 1,
    }


def test_esensor_2000_state_normalization_handles_unknown_and_invalid_values() -> None:
    assert PID_ESENSOR_2000 == PID_ESENSOR_2000_GEN2
    assert normalize_subdevice_state(PID_ESENSOR_2000_GEN2, {"pir_detected": 3, "keypressed": 0}) == {"keypressed": 0}
    assert (
        normalize_subdevice_state(
            PID_ESENSOR_2000_GEN2,
            {
                "envtemp": 12_501,
                "envhumid": 10_001,
                "battery": 101,
                "pir_detected": 2,
                "keypressed": 2,
                "envlux": 65_536,
            },
        )
        == {}
    )


def test_esensor_2000_gen1_state_normalization_uses_documented_scaling_and_enums() -> None:
    values = normalize_subdevice_state(
        PID_ESENSOR_2000_GEN1,
        {
            "envtemp": 237,
            "envhumid": 496,
            "battery": 85,
            "pir_detected": 1,
            "keypressed": 3,
            "envlux": 321,
            "password": "must-not-be-exposed",
        },
    )

    assert values == {
        "temperature": 23.7,
        "humidity": 49.6,
        "battery": 85,
        "occupancy": True,
        "keypressed": 3,
    }


def test_esensor_2000_gen1_state_normalization_rejects_undocumented_and_invalid_values() -> None:
    assert normalize_subdevice_state(PID_ESENSOR_2000_GEN1, {"pir_detected": False, "keypressed": 0}) == {
        "occupancy": False,
        "keypressed": 0,
    }
    assert (
        normalize_subdevice_state(
            PID_ESENSOR_2000_GEN1,
            {
                "envtemp": 1_001,
                "envhumid": 1_001,
                "battery": 101,
                "pir_detected": 2,
                "keypressed": 4,
                "envlux": 123,
                "unreviewed": 1,
            },
        )
        == {}
    )


def test_box7_state_normalization_uses_reviewed_fields_and_scales() -> None:
    values = normalize_subdevice_state(
        PID_BOX7_CONTROLLER,
        {
            "pwr1": 1,
            "pwr2": 0,
            "pwr3": True,
            "pwr4": 2,
            "power": 12345,
            "totalconsum": 98765,
            "envtemp1": -5,
            "envtemp2": 128,
            "envtemp3": 129,
            "Aphasevolt": 2315,
            "Bphasevolt": True,
            "Cphasevolt": 2200,
            "Aphasecurrent": 1234,
            "Bphasecurrent": 999999,
            "Cphasecurrent": -1,
            "alarm_state": 1,
            "tempdif1": 8,
            "password": "must-not-be-exposed",
        },
    )

    assert values == {
        "pwr1": True,
        "pwr2": False,
        "pwr3": True,
        "power": 1234.5,
        "totalconsum": 987.65,
        "envtemp1": -5.0,
        "envtemp2": 128.0,
        "Aphasevolt": 231.5,
        "Cphasevolt": 220.0,
        "Aphasecurrent": 1.234,
        "Bphasecurrent": 999.999,
    }


def test_8_channel_light_switch_normalizes_circuits_and_master_state() -> None:
    values = normalize_subdevice_state(
        PID_8_CHANNEL_LIGHT_SWITCH,
        {
            "pwr1": 1,
            "pwr2": 1,
            "pwr3": True,
            "pwr4": 1,
            "pwr5": 1,
            "pwr6": 1,
            "pwr7": 1,
            "mpwr": 2,
            "password": "must-not-be-exposed",
        },
    )

    assert values == {
        "pwr1": True,
        "pwr2": True,
        "pwr3": True,
        "pwr4": True,
        "pwr5": True,
        "pwr6": True,
        "pwr7": True,
        "mpwr": True,
    }

    mixed = normalize_subdevice_state(
        PID_8_CHANNEL_LIGHT_SWITCH,
        {
            "pwr1": 1,
            "pwr2": 0,
            "pwr3": 1,
            "pwr4": 1,
            "pwr5": 1,
            "pwr6": 1,
            "pwr7": 1,
            "mpwr": 2,
        },
    )
    assert mixed["mpwr"] is False


def test_8_channel_light_switch_master_state_handles_partial_and_invalid_reports() -> None:
    stale_after_all_on = {f"pwr{channel}": 0 for channel in range(1, 8)}
    stale_after_all_on["mpwr"] = 1
    assert normalize_subdevice_state(PID_8_CHANNEL_LIGHT_SWITCH, stale_after_all_on)["mpwr"] is True

    stale_after_all_off = {f"pwr{channel}": 1 for channel in range(1, 8)}
    stale_after_all_off["mpwr"] = 0
    assert normalize_subdevice_state(PID_8_CHANNEL_LIGHT_SWITCH, stale_after_all_off)["mpwr"] is False

    assert normalize_subdevice_state(PID_8_CHANNEL_LIGHT_SWITCH, {"mpwr": 2}) == {}
    assert (
        normalize_subdevice_state(
            PID_8_CHANNEL_LIGHT_SWITCH,
            {"pwr1": 2, "pwr2": -1, "mpwr": 3},
        )
        == {}
    )


def test_single_channel_light_switch_normalizes_backlight_and_scene_keys() -> None:
    values = normalize_subdevice_state(
        PID_SINGLE_CHANNEL_LIGHT_SWITCH,
        {
            "pwr1": 1,
            "bglight": 0,
            "scenarioswitch_1": 1,
            "scenarioswitch_2": 0,
            "password": "must-not-be-exposed",
        },
    )

    assert values == {
        "pwr1": True,
        "bglight": False,
        "scenarioswitch_1": 1,
        "scenarioswitch_2": 0,
    }


def test_two_channel_light_switch_normalizes_controls_and_scene_keys() -> None:
    values = normalize_subdevice_state(
        PID_TWO_CHANNEL_LIGHT_SWITCH,
        {
            "pwr1": 1,
            "pwr2": 0,
            "bglight": 1,
            "mpwr": 2,
            "scenarioswitch_1": 1,
            "scenarioswitch_2": 0,
            "scenarioswitch_3": 1,
            "scenarioswitch_4": 0,
            "password": "must-not-be-exposed",
        },
    )

    assert values == {
        "pwr1": True,
        "pwr2": False,
        "bglight": True,
        "mpwr": False,
        "scenarioswitch_1": 1,
        "scenarioswitch_2": 0,
        "scenarioswitch_3": 1,
        "scenarioswitch_4": 0,
    }

    all_on = normalize_subdevice_state(
        PID_TWO_CHANNEL_LIGHT_SWITCH,
        {"pwr1": 1, "pwr2": 1, "mpwr": 2},
    )
    assert all_on["mpwr"] is True
    assert normalize_subdevice_state(PID_TWO_CHANNEL_LIGHT_SWITCH, {"mpwr": 2}) == {}


def test_three_channel_light_switch_normalizes_controls_and_scene_keys() -> None:
    values = normalize_subdevice_state(
        PID_THREE_CHANNEL_LIGHT_SWITCH,
        {
            "pwr1": 1,
            "pwr2": 0,
            "pwr3": 1,
            "bglight": 0,
            "mpwr": 2,
            **{f"scenarioswitch_{channel}": channel % 2 for channel in range(1, 7)},
            "password": "must-not-be-exposed",
        },
    )

    assert values == {
        "pwr1": True,
        "pwr2": False,
        "pwr3": True,
        "bglight": False,
        "mpwr": False,
        "scenarioswitch_1": 1,
        "scenarioswitch_2": 0,
        "scenarioswitch_3": 1,
        "scenarioswitch_4": 0,
        "scenarioswitch_5": 1,
        "scenarioswitch_6": 0,
    }

    all_on = normalize_subdevice_state(
        PID_THREE_CHANNEL_LIGHT_SWITCH,
        {"pwr1": 1, "pwr2": 1, "pwr3": 1, "mpwr": 2},
    )
    assert all_on["mpwr"] is True
    assert normalize_subdevice_state(PID_THREE_CHANNEL_LIGHT_SWITCH, {"mpwr": 2}) == {}


def test_dtu_state_normalization_uses_modes_and_documented_scaling() -> None:
    values = normalize_subdevice_state(
        PID_DTU,
        {
            "pwr1": 1,
            "pwr2": False,
            "d1": 1234,
            "d2": 750,
            "d3": 100,
            "date1_type": 0,
            "date2_type": 1,
            "date3_type": 2,
            "voltage": 80,
            "power": 12345,
            "totalconsum": 98765,
            "Aphasevolt": 230,
            "Bphasevolt": 231,
            "Cphasevolt": 232,
            "Aphasecurrent": 123,
            "Bphasecurrent": 456,
            "Cphasecurrent": 65535,
            "signalinput1": 1,
            "signalinput2": 0,
            "signalinput3": True,
            "wifi_switch": 1,
            "password": "must-not-be-exposed",
        },
    )

    assert values == {
        "pwr1": True,
        "pwr2": False,
        "date1_type": 0,
        "d1": 12.34,
        "date2_type": 1,
        "d2": 7.5,
        "signalinput1": True,
        "signalinput2": False,
        "signalinput3": True,
        "voltage": 8.0,
        "power": 1234.5,
        "totalconsum": 987.65,
        "Aphasevolt": 230.0,
        "Bphasevolt": 231.0,
        "Cphasevolt": 232.0,
        "Aphasecurrent": 1.23,
        "Bphasecurrent": 4.56,
        "Cphasecurrent": 655.35,
    }


def test_modbus_ac_state_normalization_uses_documented_fields_and_scaling() -> None:
    values = normalize_subdevice_state(
        PID_MODBUS_AC,
        {
            "pwr": 1,
            "mark": 3,
            "ac_mode": 0,
            "temp": 20,
            "envtemp": 230,
            "errcode": 1,
            "address": 3,
            "modbusreadresult": 0,
            "password": "must-not-be-exposed",
        },
    )

    assert values == {
        "pwr": True,
        "mark": 3,
        "ac_mode": 0,
        "temp": 20,
        "envtemp": 23.0,
        "errcode": 1,
    }


def test_modbus_ac_state_normalization_rejects_invalid_values() -> None:
    assert (
        normalize_subdevice_state(
            PID_MODBUS_AC,
            {
                "pwr": 2,
                "mark": 4,
                "ac_mode": True,
                "temp": 15,
                "envtemp": 651,
                "errcode": -1,
            },
        )
        == {}
    )


def test_modbus_multi_sensor_state_normalization_uses_documented_scaling() -> None:
    values = normalize_subdevice_state(
        PID_MODBUS_MULTI_SENSOR,
        {
            "envtemp": 200,
            "envco2": 1000,
            "envhumid": 400,
            "envlux": 60,
            "address": 2,
            "modbusreadresult": 0,
            "modbuswriteresult": 0,
            "password": "must-not-be-exposed",
        },
    )

    assert values == {
        "temperature": 2.0,
        "carbon_dioxide": 1000.0,
        "humidity": 4.0,
        "illuminance": 60.0,
    }


def test_modbus_multi_sensor_state_normalization_rejects_invalid_values() -> None:
    assert (
        normalize_subdevice_state(
            PID_MODBUS_MULTI_SENSOR,
            {
                "envtemp": -4_001,
                "envco2": True,
                "envhumid": 10_001,
                "envlux": -1,
            },
        )
        == {}
    )


def test_modbus_air_quality_state_normalization_uses_documented_scaling() -> None:
    values = normalize_subdevice_state(
        PID_MODBUS_AIR_QUALITY,
        {
            "envtemp": -200,
            "envhumid": 1000,
            "pm1": 1,
            "pm25": 35,
            "pm10": 1000,
            "envmethanal": 80,
            "vocvalue": 65535,
            "CO2": 400,
            "cogas": 0,
            "address": 12,
            "password": "must-not-be-exposed",
        },
    )

    assert values == {
        "temperature": -20.0,
        "humidity": 100.0,
        "pm1": 1.0,
        "pm25": 35.0,
        "pm10": 1000.0,
        "formaldehyde": 80.0,
        "volatile_organic_compounds": 65535.0,
        "carbon_dioxide": 400.0,
        "carbon_monoxide": 0.0,
        "address": 12,
    }


def test_modbus_air_quality_state_normalization_rejects_invalid_values() -> None:
    assert (
        normalize_subdevice_state(
            PID_MODBUS_AIR_QUALITY,
            {
                "envtemp": -201,
                "envhumid": True,
                "pm1": 1001,
                "pm25": -1,
                "pm10": "100",
                "envmethanal": 1001,
                "vocvalue": 65536,
                "CO2": 399,
                "cogas": 10001,
                "address": 256,
            },
        )
        == {}
    )
    assert normalize_subdevice_state(PID_MODBUS_AIR_QUALITY, {"pm25": 12, "CO2": None}) == {"pm25": 12.0}


def test_gas_boiler_reset_state_normalization_uses_documented_scaling() -> None:
    values = normalize_subdevice_state(
        PID_GAS_BOILER_RESET,
        {
            "vb_on": 1,
            "vb_off": 0,
            "runningstate": 1,
            "errcode": 0,
            "temp1": 1000,
            "outtemp1": -2000,
            "intemp1": 2000,
            "time1": 12,
            "pressure1": -65535,
            "temp2": 650,
            "time2": 65535,
            "errcode1": 1,
            "errcode2": 2,
            "errcode3": 3,
            "devicename": " 1号锅炉 ",
            "modbusreadresult": 2,
            "modbuswriteresult": 0,
            "password": "must-not-be-exposed",
        },
    )

    assert values == {
        "runningstate": "running",
        "errcode": 0,
        "temp1": 100.0,
        "outtemp1": -200.0,
        "intemp1": 200.0,
        "time1": 12.0,
        "pressure1": -6553.5,
        "temp2": 65.0,
        "time2": 65535.0,
        "errcode1": 1,
        "errcode2": 2,
        "errcode3": 3,
        "devicename": "1号锅炉",
        "modbusreadresult": "partial_success",
        "modbuswriteresult": "success",
    }


def test_gas_boiler_state_keeps_start_command_and_wider_medium_range() -> None:
    values = normalize_subdevice_state(
        PID_GAS_BOILER,
        {"startstate": 0, "runningstate": 0, "temp1": 10000, "devicename": ""},
    )

    assert values == {"startstate": 0, "runningstate": "stopped", "temp1": 1000.0}
    assert (
        normalize_subdevice_state(
            PID_GAS_BOILER_RESET,
            {"temp1": 1001, "runningstate": True, "errcode": -1, "modbusreadresult": 3, "devicename": "   "},
        )
        == {}
    )
    assert normalize_subdevice_state(PID_GAS_BOILER, {"temp1": 10001, "startstate": 2}) == {}


async def test_gas_boiler_reset_command_confirms_successful_write_without_retained_state() -> None:
    device = IbgSubDevice("00112233445500003516010000000000", PID_GAS_BOILER_RESET, "Boiler", True)

    async def exchange(
        _ip: str,
        _port: int,
        packet: bytes,
        _timeout: float,
        _accept,
    ) -> bytes:
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        assert frame.command_type == gateway.CMD_SET_STATUS
        assert frame.payload == {"did": device.did, "vb_on": 1}
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {"did": device.did, "pid": PID_GAS_BOILER_RESET, "runningstate": 0, "modbuswriteresult": 0},
            ),
        )

    state = await IbgClient().set_subdevice_state(
        IbgSession(device=GATEWAY, session_key=SESSION_KEY),
        device,
        {"vb_on": 1},
        exchange=exchange,
    )

    assert "vb_on" not in state.values
    assert state.values["runningstate"] == "stopped"


async def test_gas_boiler_reset_rejects_retained_or_failed_commands() -> None:
    device = IbgSubDevice("00112233445500003516010000000000", PID_GAS_BOILER_RESET, "Boiler", True)
    with pytest.raises(IbgProtocolError, match="only accept enable"):
        await IbgClient().set_subdevice_state(
            IbgSession(device=GATEWAY, session_key=SESSION_KEY),
            device,
            {"vb_off": 0},
            exchange=_unused_exchange,
        )

    async def failed(_ip, _port, packet, _timeout, _accept):
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {"did": device.did, "pid": PID_GAS_BOILER_RESET, "modbuswriteresult": 1},
            ),
        )

    with pytest.raises(IbgProtocolError, match="was not successful"):
        await IbgClient().set_subdevice_state(
            IbgSession(device=GATEWAY, session_key=SESSION_KEY),
            device,
            {"vb_off": 1},
            exchange=failed,
        )


async def test_gas_boiler_start_state_is_confirmed() -> None:
    device = IbgSubDevice("00112233445500002316010000000000", PID_GAS_BOILER, "Boiler", True)

    async def exchange(_ip, _port, packet, _timeout, _accept):
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        assert frame.payload == {"did": device.did, "startstate": 1}
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {"did": device.did, "pid": PID_GAS_BOILER, "startstate": 1, "runningstate": 0},
            ),
        )

    state = await IbgClient().set_subdevice_state(
        IbgSession(device=GATEWAY, session_key=SESSION_KEY),
        device,
        {"startstate": 1},
        exchange=exchange,
    )

    assert state.values["startstate"] == 1
    assert state.values["runningstate"] == "stopped"

    with pytest.raises(IbgProtocolError, match="start state"):
        await IbgClient().set_subdevice_state(
            IbgSession(device=GATEWAY, session_key=SESSION_KEY),
            device,
            {"startstate": 2},
            exchange=_unused_exchange,
        )


def test_frequency_converter_state_normalization_uses_documented_scaling() -> None:
    values = normalize_subdevice_state(
        PID_MODBUS_FREQUENCY_CONVERTER,
        {
            "pwr": 1,
            "Whetherenable": 0,
            "pump_type": 2,
            "set_state": 1,
            "controlmethod": 0,
            "pumpstate": 1,
            "run_status": 4,
            "runtime": 12,
            "errcode": 7,
            "voltage": 2205,
            "frequency": 5000,
            "current": 15,
            "power": 1250,
            "totalconsum": 3456,
            "freq_set": 4500,
            "maxrpm": 3000,
            "minrpm": 200,
            "rpm": 1480,
            "elec_id": " meter-1 ",
            "address": 17,
            "fm_positiflow": 3600,
            "freq_setback": 4499,
            "devicename": "must-not-be-exposed",
        },
    )

    assert values == {
        "pwr": True,
        "Whetherenable": False,
        "pump_type": 2,
        "set_state": 1,
        "controlmethod": 0,
        "pumpstate": "accelerating",
        "run_status": "rotating",
        "runtime": 12.0,
        "errcode": 7,
        "voltage": 220.5,
        "frequency": 50.0,
        "current": 1.5,
        "power": 125.0,
        "totalconsum": 34.56,
        "freq_set": 45.0,
        "maxrpm": 3000.0,
        "minrpm": 200.0,
        "rpm": 1480.0,
        "elec_id": "meter-1",
        "address": 17,
        "fm_positiflow": 3600.0,
        "freq_setback": 44.99,
    }


def test_frequency_converter_state_rejects_invalid_values() -> None:
    assert (
        normalize_subdevice_state(
            PID_MODBUS_FREQUENCY_CONVERTER,
            {
                "pwr": 2,
                "pumpstate": 3,
                "run_status": 0,
                "voltage": 65_536,
                "frequency": -1,
                "freq_set": 6001,
                "address": 256,
                "elec_id": " ",
            },
        )
        == {}
    )


async def test_frequency_converter_set_state_encodes_and_confirms_controls() -> None:
    device = IbgSubDevice("0011223344550000f714010000000000", PID_MODBUS_FREQUENCY_CONVERTER, "Converter", True)

    async def exchange(_ip, _port, packet, _timeout, _accept):
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        assert frame.payload == {"did": device.did, "pwr": 1, "freq_set": 4500, "pump_type": 1}
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {
                    "did": device.did,
                    "pid": PID_MODBUS_FREQUENCY_CONVERTER,
                    "pwr": 1,
                    "freq_set": 4500,
                    "pump_type": 1,
                    "frequency": 4500,
                },
            ),
        )

    state = await IbgClient().set_subdevice_state(
        IbgSession(device=GATEWAY, session_key=SESSION_KEY),
        device,
        {"pwr": True, "freq_set": 45.0, "pump_type": 1},
        exchange=exchange,
    )

    assert state.values["pwr"] is True
    assert state.values["freq_set"] == 45.0
    assert state.values["pump_type"] == 1
    assert state.values["frequency"] == 45.0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"freq_set": 60.1}, "setpoint"),
        ({"freq_set": 1.001}, "0.01 Hz"),
        ({"maxrpm": 65536}, "speed limit"),
        ({"controlmethod": 2}, "control method"),
        ({"set_state": 3}, "mode must"),
        ({"Whetherenable": 1}, "boolean"),
        ({"devicename": "hidden"}, "unsupported writable"),
    ],
)
async def test_frequency_converter_rejects_unsafe_requests(changes: dict[str, object], message: str) -> None:
    device = IbgSubDevice("0011223344550000f714010000000000", PID_MODBUS_FREQUENCY_CONVERTER, "Converter", True)
    with pytest.raises(IbgProtocolError, match=message):
        await IbgClient().set_subdevice_state(
            IbgSession(device=GATEWAY, session_key=SESSION_KEY),
            device,
            changes,
            exchange=_unused_exchange,
        )


def test_modbus_occupancy_and_pressure_normalization() -> None:
    assert normalize_subdevice_state(
        PID_MODBUS_OCCUPANCY,
        {
            "humanDetected": 1,
            "address": 12,
            "devicename": " lobby ",
            "modbusreadresult": 0,
            "modbuswriteresult": 1,
        },
    ) == {
        "occupancy": True,
        "address": 12,
        "devicename": "lobby",
        "modbusreadresult": "success",
        "modbuswriteresult": "failure",
    }

    assert normalize_subdevice_state(
        PID_MODBUS_PRESSURE,
        {"pressure": -15, "address": 7, "modbusreadresult": 2, "devicename": "supply"},
    ) == {
        "pressure": -1.5,
        "address": 7,
        "modbusreadresult": "partial_success",
        "devicename": "supply",
    }


def test_modbus_occupancy_and_pressure_reject_invalid_values() -> None:
    assert (
        normalize_subdevice_state(
            PID_MODBUS_OCCUPANCY,
            {"humanDetected": 2, "address": 256, "devicename": " ", "modbusreadresult": 3},
        )
        == {}
    )
    assert (
        normalize_subdevice_state(
            PID_MODBUS_PRESSURE,
            {"pressure": 32768, "address": True, "modbuswriteresult": False},
        )
        == {}
    )
    assert normalize_subdevice_state(PID_MODBUS_PRESSURE, {"pressure": -32768}) == {"pressure": -3276.8}


def test_modbus_lighting_uses_feedback_state() -> None:
    assert normalize_subdevice_state(
        PID_MODBUS_LIGHTING,
        {
            "pwr": 0,
            "pwr_state": 1,
            "address": 8,
            "devicename": " lobby light ",
            "modbusreadresult": 0,
            "modbuswriteresult": 2,
        },
    ) == {
        "pwr_state": True,
        "address": 8,
        "devicename": "lobby light",
        "modbusreadresult": "success",
        "modbuswriteresult": "partial_success",
    }


def test_modbus_lighting_rejects_invalid_values() -> None:
    assert (
        normalize_subdevice_state(
            PID_MODBUS_LIGHTING,
            {"pwr": 1, "pwr_state": 2, "address": 256, "devicename": " ", "modbusreadresult": 3},
        )
        == {}
    )


async def test_valve_state_normalization_uses_documented_range() -> None:

    values = normalize_subdevice_state(
        PID_MODBUS_VALVE,
        {
            "opening_degree": 37,
            "opening_degreeset": 40,
            "modbusreadresult": 0,
            "modbuswriteresult": 2,
            "address": 65535,
            "devicename": " supply valve ",
        },
    )

    assert values == {
        "opening_degree": 37,
        "opening_degreeset": 40,
        "modbusreadresult": "success",
        "modbuswriteresult": "partial_success",
        "address": 65535,
        "devicename": "supply valve",
    }


def test_valve_state_rejects_invalid_values() -> None:
    assert (
        normalize_subdevice_state(
            PID_MODBUS_VALVE,
            {
                "opening_degree": 101,
                "opening_degreeset": True,
                "modbusreadresult": 3,
                "address": 65536,
                "devicename": " ",
            },
        )
        == {}
    )


async def test_valve_set_state_encodes_and_confirms_opening() -> None:
    device = IbgSubDevice("00112233445500000b16010000000000", PID_MODBUS_VALVE, "Valve", True)

    async def exchange(_ip, _port, packet, _timeout, _accept):
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        assert frame.payload == {"did": device.did, "opening_degreeset": 55}
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {
                    "did": device.did,
                    "pid": PID_MODBUS_VALVE,
                    "opening_degree": 54,
                    "opening_degreeset": 55,
                },
            ),
        )

    state = await IbgClient().set_subdevice_state(
        IbgSession(device=GATEWAY, session_key=SESSION_KEY),
        device,
        {"opening_degreeset": 55},
        exchange=exchange,
    )

    assert state.values["opening_degree"] == 54
    assert state.values["opening_degreeset"] == 55


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"opening_degreeset": 101}, "0 to 100"),
        ({"opening_degreeset": 10.5}, "whole number"),
        ({"opening_degree": 40}, "unsupported writable"),
        ({"opening_degreeset": True}, "whole number"),
    ],
)
async def test_valve_rejects_unsafe_requests(changes: dict[str, object], message: str) -> None:
    device = IbgSubDevice("00112233445500000b16010000000000", PID_MODBUS_VALVE, "Valve", True)
    with pytest.raises(IbgProtocolError, match=message):
        await IbgClient().set_subdevice_state(
            IbgSession(device=GATEWAY, session_key=SESSION_KEY),
            device,
            changes,
            exchange=_unused_exchange,
        )


def test_electric_valve_state_normalization_uses_documented_scaling() -> None:
    assert normalize_subdevice_state(
        PID_ELECTRIC_VALVE_CONTROLLER,
        {
            "valvepwr": 2,
            "motostatus": 1,
            "dataformat": 0,
            "lock": 2,
            "v2": 15,
            "v1": 240,
            "time1": 12000,
            "opening_degree": 37,
            "opening_degreeset": 40,
            "voltage": 123,
            "calibrationstatus": 2,
            "opening_degree1set": 90,
            "opening_degree2set": 10,
            "address": 6,
            "devicename": " valve 3 ",
            "modbusreadresult": 0,
            "modbuswriteresult": 1,
        },
    ) == {
        "valvepwr": "partially_open",
        "motostatus": "rotating",
        "dataformat": "voltage",
        "lock": "unlocked",
        "v2": 1.5,
        "v1": 24.0,
        "time1": 12000,
        "opening_degree": 37,
        "opening_degreeset": 40,
        "voltage": 12.3,
        "calibrationstatus": "success",
        "opening_degree1set": 90,
        "opening_degree2set": 10,
        "address": 6,
        "devicename": "valve 3",
        "modbusreadresult": "success",
        "modbuswriteresult": "failure",
    }


def test_electric_valve_rejects_invalid_values() -> None:
    assert (
        normalize_subdevice_state(
            PID_ELECTRIC_VALVE_CONTROLLER,
            {
                "valvepwr": 3,
                "motostatus": True,
                "lock": 0,
                "v1": 256,
                "time1": -1,
                "opening_degree": 101,
                "opening_degreeset": 10.5,
                "voltage": False,
                "calibrationstatus": 4,
                "opening_degree1set": 101,
                "address": 256,
                "devicename": " ",
                "modbusreadresult": 3,
            },
        )
        == {}
    )


async def test_electric_valve_set_state_confirms_opening_setpoint() -> None:
    device = IbgSubDevice("00112233445500000215010000000000", PID_ELECTRIC_VALVE_CONTROLLER, "Valve", True)

    async def exchange(_ip, _port, packet, _timeout, _accept):
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        assert frame.payload == {"did": device.did, "opening_degreeset": 55}
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {
                    "did": device.did,
                    "pid": PID_ELECTRIC_VALVE_CONTROLLER,
                    "opening_degree": 54,
                    "opening_degreeset": 55,
                },
            ),
        )

    state = await IbgClient().set_subdevice_state(
        IbgSession(device=GATEWAY, session_key=SESSION_KEY),
        device,
        {"opening_degreeset": 55},
        exchange=exchange,
    )

    assert state.values["opening_degree"] == 54
    assert state.values["opening_degreeset"] == 55


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"opening_degreeset": 101}, "0 to 100"),
        ({"opening_degreeset": 10.5}, "whole number"),
        ({"valvepwr": 1}, "unsupported writable"),
        ({"lock": 2}, "unsupported writable"),
        ({"calibrationstatus": 1}, "unsupported writable"),
        ({"opening_degree1set": 90}, "unsupported writable"),
    ],
)
async def test_electric_valve_rejects_unsafe_requests(changes: dict[str, object], message: str) -> None:
    device = IbgSubDevice("00112233445500000215010000000000", PID_ELECTRIC_VALVE_CONTROLLER, "Valve", True)
    with pytest.raises(IbgProtocolError, match=message):
        await IbgClient().set_subdevice_state(
            IbgSession(device=GATEWAY, session_key=SESSION_KEY),
            device,
            changes,
            exchange=_unused_exchange,
        )


def test_water_cooled_chiller_state_normalization_uses_documented_scaling() -> None:
    assert normalize_subdevice_state(
        PID_WATER_COOLED_CHILLER,
        {
            "pwr": 1,
            "Whetherenable": 0,
            "run_status1": 1,
            "run_status2": 0,
            "run_status3": 1,
            "run_status4": 0,
            "runningstate": 1,
            "remotestate": 5,
            "runtime": 120,
            "errcode": 7,
            "power": 1500,
            "dev_model": " chiller-a ",
            "count": 9,
            "sf_priority": 3,
            "elec_id": " meter-1 ",
            "ec1": 25,
            "ec2": 0,
            "ec3": 10000,
            "ec4": 10,
            "temperature_set": 75,
            "address": 12,
            "outtemp1": 68,
            "outtemp2": 320,
            "intemp1": 110,
            "intemp2": 300,
            "pinsp": -15,
            "Exhaust_pressure": 2400,
            "capacity1": 500,
            "capacity2": 0,
            "capacity3": 1000,
            "capacity4": 250,
            "differential_pressure": -20,
            "did1": " cooling ",
            "did2": " chilled ",
            "set_watertemp": 74,
            "maxpressure1": 100,
            "maxpressure2": 200,
            "minpressure1": -50,
            "minpressure2": -10,
            "pressurestate1": 1,
            "pressurestate2": 2,
            "maintenancestatus": 1,
            "vendor": " vendor ",
            "saturationtemp1": 55,
            "saturationtemp2": 450,
            "operatopening": 800,
            "group_load": 650,
            "number": 4,
            "set_groupload": 700,
            "differentialpressure": 30,
            "on_time": 90,
            "rated_power": 25000,
            "devicename": " chiller 1 ",
            "modbusreadresult": 2,
            "modbuswriteresult": 0,
        },
    ) == {
        "pwr": True,
        "Whetherenable": False,
        "run_status1": "running",
        "run_status2": "stopped",
        "run_status3": "running",
        "run_status4": "stopped",
        "runningstate": "running",
        "remotestate": "remote",
        "runtime": 12.0,
        "errcode": 7,
        "power": 150.0,
        "dev_model": "chiller-a",
        "count": 9,
        "sf_priority": 3,
        "elec_id": "meter-1",
        "ec1": 2.5,
        "ec2": 0.0,
        "ec3": 1000.0,
        "ec4": 1.0,
        "temperature_set": 7.5,
        "address": 12,
        "outtemp1": 6.8,
        "outtemp2": 32.0,
        "intemp1": 11.0,
        "intemp2": 30.0,
        "pinsp": -1.5,
        "Exhaust_pressure": 240.0,
        "capacity1": 50.0,
        "capacity2": 0.0,
        "capacity3": 100.0,
        "capacity4": 25.0,
        "differential_pressure": -2.0,
        "did1": "cooling",
        "did2": "chilled",
        "set_watertemp": 7.4,
        "maxpressure1": 10.0,
        "maxpressure2": 20.0,
        "minpressure1": -5.0,
        "minpressure2": -1.0,
        "pressurestate1": "high",
        "pressurestate2": "low",
        "maintenancestatus": "maintenance",
        "vendor": "vendor",
        "saturationtemp1": 5.5,
        "saturationtemp2": 45.0,
        "operatopening": 80.0,
        "group_load": 65.0,
        "number": 4,
        "set_groupload": 70.0,
        "differentialpressure": 3.0,
        "on_time": 90,
        "rated_power": 2500.0,
        "devicename": "chiller 1",
        "modbusreadresult": "partial_success",
        "modbuswriteresult": "success",
    }


def test_water_cooled_chiller_rejects_invalid_values() -> None:
    assert (
        normalize_subdevice_state(
            PID_WATER_COOLED_CHILLER,
            {
                "pwr": 2,
                "Whetherenable": True,
                "run_status1": 3,
                "remotestate": 1,
                "runtime": -1,
                "errcode": 65536,
                "power": False,
                "ec1": 10001,
                "temperature_set": 1001,
                "address": 256,
                "pinsp": 32768,
                "capacity1": 1001,
                "pressurestate1": 4,
                "maintenancestatus": 2,
                "number": 101,
                "on_time": -1,
                "saturationtemp1": 2001,
                "dev_model": " ",
                "modbusreadresult": 3,
            },
        )
        == {"Whetherenable": True}
    )


async def test_water_cooled_chiller_set_state_confirms_documented_writes() -> None:
    device = IbgSubDevice("00112233445500000815010000000000", PID_WATER_COOLED_CHILLER, "Chiller", True)

    async def exchange(_ip, _port, packet, _timeout, _accept):
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        assert frame.payload == {
            "did": device.did,
            "pwr": 1,
            "Whetherenable": 0,
            "temperature_set": 75,
        }
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {
                    "did": device.did,
                    "pid": PID_WATER_COOLED_CHILLER,
                    "pwr": 1,
                    "Whetherenable": 0,
                    "temperature_set": 75,
                    "set_watertemp": 74,
                },
            ),
        )

    state = await IbgClient().set_subdevice_state(
        IbgSession(device=GATEWAY, session_key=SESSION_KEY),
        device,
        {"pwr": True, "Whetherenable": False, "temperature_set": 7.5},
        exchange=exchange,
    )

    assert state.values["pwr"] is True
    assert state.values["Whetherenable"] is False
    assert state.values["temperature_set"] == 7.5
    assert state.values["set_watertemp"] == 7.4


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"temperature_set": 100.1}, "0 and 100"),
        ({"temperature_set": 7.55}, "0.1"),
        ({"pwr": 1}, "boolean"),
        ({"set_watertemp": 7.5}, "unsupported writable"),
        ({"runningstate": 1}, "unsupported writable"),
        ({"group_load": 50}, "unsupported writable"),
    ],
)
async def test_water_cooled_chiller_rejects_unsafe_requests(changes: dict[str, object], message: str) -> None:
    device = IbgSubDevice("00112233445500000815010000000000", PID_WATER_COOLED_CHILLER, "Chiller", True)
    with pytest.raises(IbgProtocolError, match=message):
        await IbgClient().set_subdevice_state(
            IbgSession(device=GATEWAY, session_key=SESSION_KEY),
            device,
            changes,
            exchange=_unused_exchange,
        )


async def _unused_exchange(*_args):
    raise AssertionError("invalid commands must be rejected before the network call")


def test_modbus_water_meter_state_normalization_uses_documented_scaling() -> None:
    values = normalize_subdevice_state(
        PID_MODBUS_WATER_METER,
        {
            "fm_positiflow": 1000,
            "fm_instanflow": 3600,
            "address": 1,
            "modbusreadresult": 0,
            "password": "must-not-be-exposed",
        },
    )

    assert values == {"total_water": 10.0, "water_flow_rate": 3600.0}


def test_modbus_water_meter_state_handles_missing_and_invalid_fields() -> None:
    assert normalize_subdevice_state(PID_MODBUS_WATER_METER, {"fm_positiflow": 1000}) == {"total_water": 10.0}
    assert (
        normalize_subdevice_state(
            PID_MODBUS_WATER_METER,
            {
                "fm_positiflow": 10_000_000,
                "fm_instanflow": 4_294_967_296,
            },
        )
        == {}
    )


def test_smart_breaker_state_uses_firmware_mapped_output() -> None:
    values = normalize_subdevice_state(
        PID_SMART_BREAKER,
        {
            "pwr": 0,
            "pwr_state": 1,
            "address": 27,
            "modbusreadresult": 0,
            "modbuswriteresult": 1,
            "devicename": "继电器1",
            "password": "must-not-be-exposed",
        },
    )

    assert values == {
        "state": True,
        "address": 27,
        "modbusreadresult": "success",
        "modbuswriteresult": "failure",
        "devicename": "继电器1",
    }


def test_smart_breaker_state_keeps_command_when_feedback_read_fails() -> None:
    values = normalize_subdevice_state(
        PID_SMART_BREAKER,
        {
            "pwr": 1,
            "state": 0,
            "address": 1,
            "modbusreadresult": 1,
            "modbuswriteresult": 0,
            "devicename": "继电器1",
        },
    )

    assert values["state"] is True
    assert values["modbusreadresult"] == "failure"
    assert values["modbuswriteresult"] == "success"


def test_smart_breaker_state_accepts_current_plc_state_field() -> None:
    values = normalize_subdevice_state(
        PID_SMART_BREAKER,
        {
            "pwr": 0,
            "state": 1,
            "address": 1,
            "modbusreadresult": 0,
            "modbuswriteresult": 0,
            "devicename": "继电器1",
        },
    )

    assert values["state"] is True
    assert values["modbusreadresult"] == "success"
    assert values["modbuswriteresult"] == "success"


def test_smart_breaker_state_rejects_unmapped_values() -> None:
    assert (
        normalize_subdevice_state(
            PID_SMART_BREAKER,
            {
                "pwr_state": 2,
                "address": 256,
                "modbusreadresult": 3,
                "devicename": " ",
            },
        )
        == {}
    )


def test_modbus_electricity_meter_state_normalization_uses_all_documented_fields() -> None:
    values = normalize_subdevice_state(
        PID_MODBUS_ELECTRICITY_METER,
        {
            "Combenergy": 123_456,
            "totalconsum": 883_048,
            "Reverenergy": 123,
            "Aphasevolt": 2_347,
            "Bphasevolt": 2_357,
            "Cphasevolt": 2_352,
            "Aphasecurrent": 9_283,
            "Bphasecurrent": -6_187,
            "Cphasecurrent": 11_901,
            "power": 50_524,
            "Aphasepower": 19_647,
            "Bphasepower": 9_995,
            "Cphasepower": 21_177,
            "Combpowerfactor": 812,
            "Apowerfactor": 901,
            "Bpowerfactor": 685,
            "Cpowerfactor": 756,
            "Aphasehmccurrent": 321,
            "Bphasehmccurrent": 654,
            "Cphasehmccurrent": 987,
            "elec_param": "three-phase",
            "address": 21,
            "Aphaseoverload": 0,
            "Bphaseoverload": 1,
            "Cphaseoverload": False,
            "transformerratio": 100,
            "modbusreadresult": 0,
            "modbuswriteresult": 2,
            "devicename": "第一路三相电表",
            "frequency": 5_001,
            "AB_linevoltage": 4_071,
            "BC_linevoltage": 4_080,
            "AC_linevoltage": 4_075,
            "Aphase_reactivepower": -1_250,
            "Bphase_reactivepower": 2_500,
            "Cphase_reactivepower": 3_750,
            "Total_reactivepower": 5_000,
            "password": "must-not-be-exposed",
        },
    )

    assert values == {
        "Combenergy": 123_456,
        "totalconsum": 883_048,
        "Reverenergy": 123,
        "Aphasevolt": 2_347,
        "Bphasevolt": 2_357,
        "Cphasevolt": 2_352,
        "Aphasecurrent": 9_283,
        "Bphasecurrent": -6_187,
        "Cphasecurrent": 11_901,
        "power": 50_524,
        "Aphasepower": 19_647,
        "Bphasepower": 9_995,
        "Cphasepower": 21_177,
        "Combpowerfactor": 812,
        "Apowerfactor": 901,
        "Bpowerfactor": 685,
        "Cpowerfactor": 756,
        "Aphasehmccurrent": 321,
        "Bphasehmccurrent": 654,
        "Cphasehmccurrent": 987,
        "frequency": 5_001,
        "AB_linevoltage": 4_071,
        "BC_linevoltage": 4_080,
        "AC_linevoltage": 4_075,
        "Aphase_reactivepower": -1_250,
        "Bphase_reactivepower": 2_500,
        "Cphase_reactivepower": 3_750,
        "Total_reactivepower": 5_000,
        "Aphaseoverload": False,
        "Bphaseoverload": True,
        "Cphaseoverload": False,
        "address": 21,
        "transformerratio": 100,
        "modbusreadresult": "success",
        "modbuswriteresult": "partial_success",
        "devicename": "第一路三相电表",
        "elec_param": "three-phase",
    }


def test_modbus_electricity_meter_state_rejects_invalid_values() -> None:
    assert (
        normalize_subdevice_state(
            PID_MODBUS_ELECTRICITY_METER,
            {
                "Combenergy": -1,
                "totalconsum": 4_294_967_296,
                "Aphasevolt": 65_536,
                "Aphasecurrent": 1_000_000,
                "power": 2_147_483_648,
                "Combpowerfactor": 10_000,
                "Aphasehmccurrent": -1,
                "frequency": 10_001,
                "Aphaseoverload": 2,
                "address": 256,
                "transformerratio": 301,
                "modbusreadresult": 3,
                "modbuswriteresult": True,
                "devicename": " ",
                "elec_param": "x" * 1_025,
            },
        )
        == {}
    )


def test_dlt645_electricity_meter_state_normalization_uses_documented_fields() -> None:
    values = normalize_subdevice_state(
        PID_DLT645_ELECTRICITY_METER,
        {
            "Combenergy": 123_456,
            "totalconsum": 883_048,
            "Reverenergy": 123,
            "Aphasevolt": 2_347,
            "Bphasevolt": 2_357,
            "Cphasevolt": 2_352,
            "Aphasecurrent": 9_283,
            "Bphasecurrent": -6_187,
            "Cphasecurrent": 11_901,
            "power": 50_524,
            "Aphasepower": 19_647,
            "Bphasepower": 9_995,
            "Cphasepower": 21_177,
            "Combpowerfactor": 812,
            "Apowerfactor": 901,
            "Bpowerfactor": 685,
            "Cpowerfactor": 756,
            "Aphasehmccurrent": 321,
            "Bphasehmccurrent": 654,
            "Cphasehmccurrent": 987,
            "elec_param": "645-address-configuration",
            "address": 21,
            "Aphaseoverload": 0,
            "Bphaseoverload": 1,
            "Cphaseoverload": False,
            "pwr": 1,
            "frequency": 5_001,
            "modbusreadresult": 0,
            "password": "must-not-be-exposed",
        },
    )

    assert values == {
        "Combenergy": 1234.56,
        "totalconsum": 8830.48,
        "Reverenergy": 1.23,
        "Aphasevolt": 234.7,
        "Bphasevolt": 235.7,
        "Cphasevolt": 235.2,
        "Aphasecurrent": 9.283,
        "Bphasecurrent": -6.187,
        "Cphasecurrent": 11.901,
        "power": 5052.4,
        "Aphasepower": 1964.7,
        "Bphasepower": 999.5,
        "Cphasepower": 2117.7,
        "Combpowerfactor": 0.812,
        "Apowerfactor": 0.901,
        "Bpowerfactor": 0.685,
        "Cpowerfactor": 0.756,
        "Aphasehmccurrent": 0.321,
        "Bphasehmccurrent": 0.654,
        "Cphasehmccurrent": 0.987,
        "Aphaseoverload": False,
        "Bphaseoverload": True,
        "Cphaseoverload": False,
        "address": 21,
        "elec_param": "645-address-configuration",
    }


def test_dlt645_electricity_meter_state_rejects_invalid_and_unreviewed_values() -> None:
    assert (
        normalize_subdevice_state(
            PID_DLT645_ELECTRICITY_METER,
            {
                "Combenergy": -1,
                "totalconsum": 4_294_967_296,
                "Aphasevolt": 65_536,
                "Aphasecurrent": 1_000_000,
                "power": 2_147_483_648,
                "Combpowerfactor": 10_000,
                "Aphasehmccurrent": -1,
                "Aphaseoverload": 2,
                "address": 256,
                "elec_param": "x" * 1_025,
                "pwr": 1,
                "frequency": 5_000,
            },
        )
        == {}
    )


def test_water_ac_panel_state_normalization_uses_documented_fields() -> None:
    values = normalize_subdevice_state(
        PID_WATER_AC_PANEL,
        {
            "pwr": 1,
            "ac_mark": 0,
            "ac_mode": 3,
            "temp": 25,
            "insidetemp": 29,
            "keylocked": 1,
            "acpanel_devtype": 0,
            "password": "must-not-be-exposed",
        },
    )

    assert values == {
        "pwr": True,
        "ac_mark": 0,
        "ac_mode": 3,
        "temp": 25,
        "insidetemp": 29,
    }


def test_water_ac_panel_state_normalization_rejects_invalid_values() -> None:
    assert (
        normalize_subdevice_state(
            PID_WATER_AC_PANEL,
            {
                "pwr": 2,
                "ac_mark": 4,
                "ac_mode": 2,
                "temp": 36,
                "insidetemp": 101,
            },
        )
        == {}
    )


def test_eac1_state_normalization_uses_all_documented_fields() -> None:
    values = normalize_subdevice_state(
        PID_EAC1_PANEL,
        {
            "pwr": 1,
            "ac_mark": 2,
            "ac_mode": 3,
            "temp": 24,
            "insidetemp": 23,
            "insidehumid": 58,
            "keylocked": 1,
            "acpanel_devtype": 0,
            "password": "must-not-be-exposed",
        },
    )

    assert values == {
        "pwr": True,
        "ac_mark": 2,
        "ac_mode": 3,
        "temp": 24,
        "insidetemp": 23,
        "insidehumid": 58,
        "keylocked": True,
        "acpanel_devtype": "water_cooled",
    }


def test_eac1_state_normalization_rejects_invalid_values() -> None:
    assert (
        normalize_subdevice_state(
            PID_EAC1_PANEL,
            {
                "pwr": 2,
                "ac_mark": 4,
                "ac_mode": 2,
                "temp": 31,
                "insidetemp": 101,
                "insidehumid": 101,
                "keylocked": -1,
                "acpanel_devtype": 2,
            },
        )
        == {}
    )


async def test_box7_set_state_sends_only_reviewed_boolean_control() -> None:
    device = IbgSubDevice(BOX7_DID, PID_BOX7_CONTROLLER, "BOX7", True)

    async def exchange(
        _ip: str,
        _port: int,
        packet: bytes,
        _timeout: float,
        _accept: dna.PacketAcceptor | None,
    ) -> bytes:
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        assert frame.command_type == gateway.CMD_SET_STATUS
        assert frame.payload == {"did": BOX7_DID, "pwr3": 1}
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {
                    "did": BOX7_DID,
                    "pid": PID_BOX7_CONTROLLER,
                    "pwr1": 0,
                    "pwr3": 1,
                    "power": 120,
                },
            ),
        )

    state = await IbgClient().set_subdevice_state(
        IbgSession(device=GATEWAY, session_key=SESSION_KEY),
        device,
        {"pwr3": True},
        exchange=exchange,
    )

    assert state.values == {"pwr1": False, "pwr3": True, "power": 12.0}


async def test_modbus_lighting_writes_command_and_confirms_feedback() -> None:
    device = IbgSubDevice(
        "00112233445500009415010001000000",
        PID_MODBUS_LIGHTING,
        "Light 1",
        True,
    )

    async def exchange(
        _ip: str,
        _port: int,
        packet: bytes,
        _timeout: float,
        _accept: dna.PacketAcceptor | None,
    ) -> bytes:
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        assert frame.command_type == gateway.CMD_SET_STATUS
        assert frame.payload == {"did": device.did, "pwr": 1}
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {
                    "did": device.did,
                    "pid": PID_MODBUS_LIGHTING,
                    "pwr": 1,
                    "pwr_state": 1,
                    "address": 8,
                },
            ),
        )

    state = await IbgClient().set_subdevice_state(
        IbgSession(device=GATEWAY, session_key=SESSION_KEY),
        device,
        {"pwr": True},
        exchange=exchange,
    )

    assert state.values["pwr_state"] is True
    assert state.values["address"] == 8


async def test_modbus_lighting_rejects_unconfirmed_feedback() -> None:
    device = IbgSubDevice(
        "00112233445500009415010001000000",
        PID_MODBUS_LIGHTING,
        "Light 1",
        True,
    )

    async def exchange(
        _ip: str,
        _port: int,
        packet: bytes,
        _timeout: float,
        _accept: dna.PacketAcceptor | None,
    ) -> bytes:
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {"did": device.did, "pid": PID_MODBUS_LIGHTING, "pwr": 1, "pwr_state": 0},
            ),
        )

    with pytest.raises(IbgProtocolError, match="did not confirm"):
        await IbgClient().set_subdevice_state(
            IbgSession(device=GATEWAY, session_key=SESSION_KEY),
            device,
            {"pwr": True},
            exchange=exchange,
        )


async def test_smart_breaker_accepts_queued_write_without_immediate_state() -> None:
    device = IbgSubDevice(
        "0011223344550000401601001b000000",
        PID_SMART_BREAKER,
        "PLC-27",
        True,
    )

    async def exchange(
        _ip: str,
        _port: int,
        packet: bytes,
        _timeout: float,
        _accept: dna.PacketAcceptor | None,
    ) -> bytes:
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        assert frame.command_type == gateway.CMD_SET_STATUS
        assert frame.payload == {"did": device.did, "pwr": 1}
        # dna-appframework answers with the previous snapshot plus the command.
        # The PLC service has not polled pwr_state yet.
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {
                    "did": device.did,
                    "pid": PID_SMART_BREAKER,
                    "pwr": 1,
                    "pwr_state": 0,
                    "devicename": "继电器1",
                },
            ),
        )

    state = await IbgClient().set_subdevice_state(
        IbgSession(device=GATEWAY, session_key=SESSION_KEY),
        device,
        {"pwr": True},
        exchange=exchange,
    )

    assert state.values["state"] is False
    assert state.values["devicename"] == "继电器1"


async def test_smart_breaker_rejects_failed_write_result() -> None:
    device = IbgSubDevice(
        "0011223344550000401601001b000000",
        PID_SMART_BREAKER,
        "PLC-27",
        True,
    )

    async def exchange(
        _ip: str,
        _port: int,
        packet: bytes,
        _timeout: float,
        _accept: dna.PacketAcceptor | None,
    ) -> bytes:
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {
                    "did": device.did,
                    "pid": PID_SMART_BREAKER,
                    "pwr": 1,
                    "modbuswriteresult": 1,
                },
            ),
        )

    with pytest.raises(IbgProtocolError, match="write was not successful"):
        await IbgClient().set_subdevice_state(
            IbgSession(device=GATEWAY, session_key=SESSION_KEY),
            device,
            {"pwr": True},
            exchange=exchange,
        )


async def test_8_channel_light_switch_sets_master_and_confirms_actual_circuits() -> None:
    device = IbgSubDevice(LIGHT8_DID, PID_8_CHANNEL_LIGHT_SWITCH, "RF-light8", True)

    async def exchange(
        _ip: str,
        _port: int,
        packet: bytes,
        _timeout: float,
        _accept: dna.PacketAcceptor | None,
    ) -> bytes:
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        assert frame.command_type == gateway.CMD_SET_STATUS
        assert frame.payload == {"did": LIGHT8_DID, "mpwr": 1}
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {
                    "did": LIGHT8_DID,
                    "pid": PID_8_CHANNEL_LIGHT_SWITCH,
                    "pwr1": 0,
                    "pwr2": 0,
                    "pwr3": 0,
                    "pwr4": 0,
                    "pwr5": 0,
                    "pwr6": 0,
                    "pwr7": 0,
                    "mpwr": 1,
                },
            ),
        )

    state = await IbgClient().set_subdevice_state(
        IbgSession(device=GATEWAY, session_key=SESSION_KEY),
        device,
        {"mpwr": True},
        exchange=exchange,
    )

    assert state.values == {
        "pwr1": False,
        "pwr2": False,
        "pwr3": False,
        "pwr4": False,
        "pwr5": False,
        "pwr6": False,
        "pwr7": False,
        "mpwr": True,
    }


async def test_single_channel_light_switch_sets_backlight_and_confirms() -> None:
    device = IbgSubDevice(
        SINGLE_CHANNEL_LIGHT_DID,
        PID_SINGLE_CHANNEL_LIGHT_SWITCH,
        "RF-single-light",
        True,
    )

    async def exchange(
        _ip: str,
        _port: int,
        packet: bytes,
        _timeout: float,
        _accept: dna.PacketAcceptor | None,
    ) -> bytes:
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        assert frame.command_type == gateway.CMD_SET_STATUS
        assert frame.payload == {"did": SINGLE_CHANNEL_LIGHT_DID, "bglight": 1}
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {
                    "did": SINGLE_CHANNEL_LIGHT_DID,
                    "pid": PID_SINGLE_CHANNEL_LIGHT_SWITCH,
                    "pwr1": 0,
                    "bglight": 1,
                    "scenarioswitch_1": 0,
                    "scenarioswitch_2": 0,
                },
            ),
        )

    state = await IbgClient().set_subdevice_state(
        IbgSession(device=GATEWAY, session_key=SESSION_KEY),
        device,
        {"bglight": True},
        exchange=exchange,
    )

    assert state.values["bglight"] is True


async def test_two_channel_light_switch_sets_master_and_confirms() -> None:
    device = IbgSubDevice(
        TWO_CHANNEL_LIGHT_DID,
        PID_TWO_CHANNEL_LIGHT_SWITCH,
        "RF-two-light",
        True,
    )

    async def exchange(
        _ip: str,
        _port: int,
        packet: bytes,
        _timeout: float,
        _accept: dna.PacketAcceptor | None,
    ) -> bytes:
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        assert frame.command_type == gateway.CMD_SET_STATUS
        assert frame.payload == {"did": TWO_CHANNEL_LIGHT_DID, "mpwr": 1}
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {
                    "did": TWO_CHANNEL_LIGHT_DID,
                    "pid": PID_TWO_CHANNEL_LIGHT_SWITCH,
                    "pwr1": 0,
                    "pwr2": 0,
                    "bglight": 0,
                    "mpwr": 1,
                },
            ),
        )

    state = await IbgClient().set_subdevice_state(
        IbgSession(device=GATEWAY, session_key=SESSION_KEY),
        device,
        {"mpwr": True},
        exchange=exchange,
    )

    assert state.values["mpwr"] is True


async def test_three_channel_light_switch_sets_master_and_confirms() -> None:
    device = IbgSubDevice(
        THREE_CHANNEL_LIGHT_DID,
        PID_THREE_CHANNEL_LIGHT_SWITCH,
        "RF-three-light",
        True,
    )

    async def exchange(
        _ip: str,
        _port: int,
        packet: bytes,
        _timeout: float,
        _accept: dna.PacketAcceptor | None,
    ) -> bytes:
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        assert frame.command_type == gateway.CMD_SET_STATUS
        assert frame.payload == {"did": THREE_CHANNEL_LIGHT_DID, "mpwr": 1}
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {
                    "did": THREE_CHANNEL_LIGHT_DID,
                    "pid": PID_THREE_CHANNEL_LIGHT_SWITCH,
                    "pwr1": 1,
                    "pwr2": 1,
                    "pwr3": 1,
                    "bglight": 0,
                    "mpwr": 1,
                },
            ),
        )

    state = await IbgClient().set_subdevice_state(
        IbgSession(device=GATEWAY, session_key=SESSION_KEY),
        device,
        {"mpwr": True},
        exchange=exchange,
    )

    assert state.values["mpwr"] is True


async def test_dtu_set_state_encodes_voltage_and_confirms_all_fields() -> None:
    device = IbgSubDevice(DTU_DID, PID_DTU, "DTU", True)

    async def exchange(
        _ip: str,
        _port: int,
        packet: bytes,
        _timeout: float,
        _accept: dna.PacketAcceptor | None,
    ) -> bytes:
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        assert frame.command_type == gateway.CMD_SET_STATUS
        assert frame.payload == {"did": DTU_DID, "pwr2": 1, "voltage": 75}
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {
                    "did": DTU_DID,
                    "pid": PID_DTU,
                    "pwr1": 0,
                    "pwr2": 1,
                    "voltage": 75,
                },
            ),
        )

    state = await IbgClient().set_subdevice_state(
        IbgSession(device=GATEWAY, session_key=SESSION_KEY),
        device,
        {"pwr2": True, "voltage": 7.5},
        exchange=exchange,
    )

    assert state.values == {"pwr1": False, "pwr2": True, "voltage": 7.5}


async def test_dtu_set_state_encodes_analog_input_modes() -> None:
    device = IbgSubDevice(DTU_DID, PID_DTU, "DTU", True)

    async def exchange(
        _ip: str,
        _port: int,
        packet: bytes,
        _timeout: float,
        _accept: dna.PacketAcceptor | None,
    ) -> bytes:
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        assert frame.command_type == gateway.CMD_SET_STATUS
        assert frame.payload == {
            "did": DTU_DID,
            "date1_type": 0,
            "date2_type": 1,
            "date3_type": 0,
        }
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {
                    "did": DTU_DID,
                    "pid": PID_DTU,
                    "date1_type": 0,
                    "d1": 1234,
                    "date2_type": 1,
                    "d2": 750,
                    "date3_type": 0,
                    "d3": 50,
                },
            ),
        )

    state = await IbgClient().set_subdevice_state(
        IbgSession(device=GATEWAY, session_key=SESSION_KEY),
        device,
        {"date1_type": 0, "date2_type": 1, "date3_type": 0},
        exchange=exchange,
    )

    assert state.values["date1_type"] == 0
    assert state.values["d1"] == 12.34
    assert state.values["date2_type"] == 1
    assert state.values["d2"] == 7.5
    assert state.values["date3_type"] == 0
    assert state.values["d3"] == 0.5


async def test_dtu_set_state_rejects_invalid_analog_input_mode() -> None:
    device = IbgSubDevice(DTU_DID, PID_DTU, "DTU", True)
    with pytest.raises(IbgProtocolError, match="analog input mode"):
        await IbgClient().set_subdevice_state(
            IbgSession(device=GATEWAY, session_key=SESSION_KEY),
            device,
            {"date1_type": 2},
        )


async def test_modbus_ac_set_state_encodes_and_confirms_all_fields() -> None:
    device = IbgSubDevice(MODBUS_AC_DID, PID_MODBUS_AC, "Air conditioner", True)

    async def exchange(
        _ip: str,
        _port: int,
        packet: bytes,
        _timeout: float,
        _accept: dna.PacketAcceptor | None,
    ) -> bytes:
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        assert frame.command_type == gateway.CMD_SET_STATUS
        assert frame.payload == {"did": MODBUS_AC_DID, "pwr": 1, "ac_mode": 1, "mark": 2, "temp": 24}
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {
                    "did": MODBUS_AC_DID,
                    "pid": PID_MODBUS_AC,
                    "pwr": 1,
                    "ac_mode": 1,
                    "mark": 2,
                    "temp": 24,
                    "envtemp": 235,
                    "errcode": 0,
                },
            ),
        )

    state = await IbgClient().set_subdevice_state(
        IbgSession(device=GATEWAY, session_key=SESSION_KEY),
        device,
        {"pwr": True, "ac_mode": 1, "mark": 2, "temp": 24.0},
        exchange=exchange,
    )

    assert state.values == {
        "pwr": True,
        "ac_mode": 1,
        "mark": 2,
        "temp": 24,
        "envtemp": 23.5,
        "errcode": 0,
    }


async def test_water_ac_panel_set_state_encodes_and_confirms_all_fields() -> None:
    device = IbgSubDevice(WATER_AC_PANEL_DID, PID_WATER_AC_PANEL, "RF-water-panel", True)

    async def exchange(
        _ip: str,
        _port: int,
        packet: bytes,
        _timeout: float,
        _accept: dna.PacketAcceptor | None,
    ) -> bytes:
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        assert frame.command_type == gateway.CMD_SET_STATUS
        assert frame.payload == {
            "did": WATER_AC_PANEL_DID,
            "pwr": 1,
            "ac_mode": 3,
            "ac_mark": 2,
            "temp": 24,
        }
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {
                    "did": WATER_AC_PANEL_DID,
                    "pid": PID_WATER_AC_PANEL,
                    "pwr": 1,
                    "ac_mode": 3,
                    "ac_mark": 2,
                    "temp": 24,
                    "insidetemp": 29,
                    "keylocked": 0,
                },
            ),
        )

    state = await IbgClient().set_subdevice_state(
        IbgSession(device=GATEWAY, session_key=SESSION_KEY),
        device,
        {"pwr": True, "ac_mode": 3, "ac_mark": 2, "temp": 24.0},
        exchange=exchange,
    )

    assert state.values == {
        "pwr": True,
        "ac_mode": 3,
        "ac_mark": 2,
        "temp": 24,
        "insidetemp": 29,
    }


async def test_eac1_set_state_encodes_and_confirms_all_writable_fields() -> None:
    device = IbgSubDevice(EAC1_DID, PID_EAC1_PANEL, "RF-eac1", True)

    async def exchange(
        _ip: str,
        _port: int,
        packet: bytes,
        _timeout: float,
        _accept: dna.PacketAcceptor | None,
    ) -> bytes:
        _header, body = dna.parse_blc_packet(packet)
        _aes, plain = dna.parse_blc_encrypted_payload(body, SESSION_KEY)
        frame = gateway.parse_gateway_frame(plain)
        assert frame.command_type == gateway.CMD_SET_STATUS
        assert frame.payload == {
            "did": EAC1_DID,
            "pwr": 1,
            "ac_mode": 1,
            "ac_mark": 3,
            "temp": 26,
            "keylocked": 1,
        }
        return _response_packet(
            packet,
            SESSION_KEY,
            gateway.build_gateway_frame(
                gateway.CMD_STATUS_RESPONSE,
                {
                    "did": EAC1_DID,
                    "pid": PID_EAC1_PANEL,
                    "pwr": 1,
                    "ac_mode": 1,
                    "ac_mark": 3,
                    "temp": 26,
                    "insidetemp": 23,
                    "insidehumid": 55,
                    "keylocked": 1,
                    "acpanel_devtype": 0,
                },
            ),
        )

    state = await IbgClient().set_subdevice_state(
        IbgSession(device=GATEWAY, session_key=SESSION_KEY),
        device,
        {"pwr": True, "ac_mode": 1, "ac_mark": 3, "temp": 26.0, "keylocked": True},
        exchange=exchange,
    )

    assert state.values == {
        "pwr": True,
        "ac_mode": 1,
        "ac_mark": 3,
        "temp": 26,
        "insidetemp": 23,
        "insidehumid": 55,
        "keylocked": True,
        "acpanel_devtype": "water_cooled",
    }


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"pwr": 1}, "boolean"),
        ({"mark": -1}, "between 0 and 3"),
        ({"mark": 4}, "between 0 and 3"),
        ({"mark": 1.0}, "mode values must be integers"),
        ({"ac_mode": 5}, "between 0 and 4"),
        ({"temp": 15}, "between 16 and 32"),
        ({"temp": 33}, "between 16 and 32"),
        ({"temp": 20.5}, "1 C steps"),
        ({"errcode": 0}, "field"),
    ],
)
async def test_modbus_ac_set_state_rejects_unsafe_requests(
    changes: dict[str, bool | int | float],
    message: str,
) -> None:
    device = IbgSubDevice(MODBUS_AC_DID, PID_MODBUS_AC, "Air conditioner", True)
    with pytest.raises(IbgProtocolError, match=message):
        await IbgClient().set_subdevice_state(
            IbgSession(device=GATEWAY, session_key=SESSION_KEY),
            device,
            changes,
        )


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"pwr": 1}, "boolean"),
        ({"ac_mark": -1}, "between 0 and 3"),
        ({"ac_mark": 4}, "between 0 and 3"),
        ({"ac_mark": 1.0}, "mode values must be integers"),
        ({"ac_mode": 2}, "one of 0, 1, or 3"),
        ({"ac_mode": 4}, "one of 0, 1, or 3"),
        ({"temp": 4}, "between 5 and 35"),
        ({"temp": 36}, "between 5 and 35"),
        ({"temp": 20.5}, "1 C steps"),
        ({"insidetemp": 20}, "field"),
    ],
)
async def test_water_ac_panel_set_state_rejects_unsafe_requests(
    changes: dict[str, bool | int | float],
    message: str,
) -> None:
    device = IbgSubDevice(WATER_AC_PANEL_DID, PID_WATER_AC_PANEL, "RF-water-panel", True)
    with pytest.raises(IbgProtocolError, match=message):
        await IbgClient().set_subdevice_state(
            IbgSession(device=GATEWAY, session_key=SESSION_KEY),
            device,
            changes,
        )


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"pwr": 1}, "boolean"),
        ({"keylocked": 1}, "boolean"),
        ({"ac_mark": -1}, "between 0 and 3"),
        ({"ac_mark": 4}, "between 0 and 3"),
        ({"ac_mode": 2}, "one of 0, 1, or 3"),
        ({"ac_mode": 4}, "one of 0, 1, or 3"),
        ({"temp": 15}, "between 16 and 30"),
        ({"temp": 31}, "between 16 and 30"),
        ({"temp": 20.5}, "1 C steps"),
        ({"insidehumid": 50}, "field"),
        ({"acpanel_devtype": 0}, "field"),
    ],
)
async def test_eac1_set_state_rejects_unsafe_requests(
    changes: dict[str, bool | int | float],
    message: str,
) -> None:
    device = IbgSubDevice(EAC1_DID, PID_EAC1_PANEL, "RF-eac1", True)
    with pytest.raises(IbgProtocolError, match=message):
        await IbgClient().set_subdevice_state(
            IbgSession(device=GATEWAY, session_key=SESSION_KEY),
            device,
            changes,
        )


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"pwr1": 1}, "boolean"),
        ({"voltage": -0.1}, "between 0 and 10"),
        ({"voltage": 10.1}, "between 0 and 10"),
        ({"voltage": 1.25}, "0.1 V steps"),
        ({"voltage": True}, "between 0 and 10"),
        ({"d1": 1.0}, "field"),
    ],
)
async def test_dtu_set_state_rejects_unsafe_requests(
    changes: dict[str, bool | int | float],
    message: str,
) -> None:
    device = IbgSubDevice(DTU_DID, PID_DTU, "DTU", True)
    with pytest.raises(IbgProtocolError, match=message):
        await IbgClient().set_subdevice_state(
            IbgSession(device=GATEWAY, session_key=SESSION_KEY),
            device,
            changes,
        )


@pytest.mark.parametrize(
    ("device", "changes", "message"),
    [
        (IbgSubDevice(BOX7_DID, PID_SR3_SENSOR, "Sensor", True), {"pwr1": True}, "unsupported writable"),
        (
            IbgSubDevice(BOX7_DID, PID_DLT645_ELECTRICITY_METER, "DLT645", True),
            {"pwr": True},
            "unsupported writable",
        ),
        (IbgSubDevice(BOX7_DID, PID_BOX7_CONTROLLER, "BOX7", False), {"pwr1": True}, "offline"),
        (IbgSubDevice(BOX7_DID, PID_BOX7_CONTROLLER, "BOX7", True), {}, "at least one"),
        (IbgSubDevice(BOX7_DID, PID_BOX7_CONTROLLER, "BOX7", True), {"alarm_state": True}, "field"),
        (IbgSubDevice(BOX7_DID, PID_BOX7_CONTROLLER, "BOX7", True), {"pwr1": 1}, "boolean"),
        (
            IbgSubDevice(LIGHT8_DID, PID_8_CHANNEL_LIGHT_SWITCH, "RF-light8", True),
            {"mpwr": 2},
            "boolean",
        ),
        (
            IbgSubDevice(
                SINGLE_CHANNEL_LIGHT_DID,
                PID_SINGLE_CHANNEL_LIGHT_SWITCH,
                "RF-single-light",
                True,
            ),
            {"scenarioswitch_1": True},
            "field",
        ),
        (
            IbgSubDevice(
                TWO_CHANNEL_LIGHT_DID,
                PID_TWO_CHANNEL_LIGHT_SWITCH,
                "RF-two-light",
                True,
            ),
            {"scenarioswitch_4": True},
            "field",
        ),
        (
            IbgSubDevice(
                TWO_CHANNEL_LIGHT_DID,
                PID_TWO_CHANNEL_LIGHT_SWITCH,
                "RF-two-light",
                True,
            ),
            {"mpwr": 2},
            "boolean",
        ),
        (
            IbgSubDevice(
                THREE_CHANNEL_LIGHT_DID,
                PID_THREE_CHANNEL_LIGHT_SWITCH,
                "RF-three-light",
                True,
            ),
            {"scenarioswitch_6": True},
            "field",
        ),
        (
            IbgSubDevice(
                THREE_CHANNEL_LIGHT_DID,
                PID_THREE_CHANNEL_LIGHT_SWITCH,
                "RF-three-light",
                True,
            ),
            {"mpwr": 2},
            "boolean",
        ),
    ],
)
async def test_box7_set_state_rejects_unsafe_requests(
    device: IbgSubDevice,
    changes: dict[str, bool],
    message: str,
) -> None:
    with pytest.raises((IbgConnectionError, IbgProtocolError), match=message):
        await IbgClient().set_subdevice_state(
            IbgSession(device=GATEWAY, session_key=SESSION_KEY),
            device,
            changes,
        )


async def test_unsupported_pid_is_not_queried() -> None:
    device = IbgSubDevice(SENSOR_DID, "0" * 32, "Unknown", True)
    with pytest.raises(IbgProtocolError, match="unsupported"):
        await IbgClient().get_subdevice_state(
            IbgSession(device=GATEWAY, session_key=SESSION_KEY),
            device,
        )


def test_gateway_frame_round_trip_and_validation() -> None:
    frame = gateway.build_gateway_frame(gateway.CMD_GATEWAY_LIST, {"count": 10, "index": 0})
    parsed = gateway.parse_gateway_frame(frame)
    assert parsed.command_type == gateway.CMD_GATEWAY_LIST
    assert parsed.payload == {"count": 10, "index": 0}

    corrupt = bytearray(frame)
    corrupt[-1] ^= 1
    with pytest.raises(gateway.GatewayProtocolError, match="checksum"):
        gateway.parse_gateway_frame(bytes(corrupt))

    non_object = json.dumps([1, 2]).encode()
    raw = bytearray(struct.pack("<IHHHH", gateway.UART_MAGIC, 0, 1, len(non_object), 1) + non_object)
    dna.write_checksum_le(raw, 4)
    with pytest.raises(gateway.GatewayProtocolError, match="object"):
        gateway.parse_gateway_frame(bytes(raw))
