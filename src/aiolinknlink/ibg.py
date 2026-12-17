"""Asynchronous local LAN client for LinknLink iBG gateways."""

from __future__ import annotations

import asyncio
import math
import secrets
import socket
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, TypeGuard

from .client import _discover_dna_devices
from .models import IbgDevice, IbgSession, IbgSubDevice, IbgSubDeviceState
from .protocol import dna, gateway

DISPLAY_MODEL_IBG2_SE = "iBG2 SE"
PID_SR3_SENSOR = "00000000000000000000000005000100"
PID_BOX7_CONTROLLER = "00000000000000000000000031130100"
PID_DTU = "0000000000000000000000000b150100"
PID_MODBUS_AC = "00000000000000000000000093150100"
PID_MODBUS_MULTI_SENSOR = "0000000000000000000000000f160100"
PID_MODBUS_AIR_QUALITY = "000000000000000000000000ff140100"
PID_GAS_BOILER_RESET = "00000000000000000000000035160100"
PID_GAS_BOILER = "00000000000000000000000023160100"
PID_MODBUS_FREQUENCY_CONVERTER = "000000000000000000000000f7140100"
PID_MODBUS_VALVE = "0000000000000000000000000b160100"
PID_MODBUS_OCCUPANCY = "0000000000000000000000009d170100"
PID_MODBUS_PRESSURE = "000000000000000000000000bd150100"
PID_MODBUS_LIGHTING = "00000000000000000000000094150100"
PID_ELECTRIC_VALVE_CONTROLLER = "00000000000000000000000002150100"
PID_WATER_COOLED_CHILLER = "00000000000000000000000008150100"
PID_MODBUS_WATER_METER = "00000000000000000000000034150100"
PID_MODBUS_ELECTRICITY_METER = "000000000000000000000000ed140100"
PID_DLT645_ELECTRICITY_METER = "000000000000000000000000d10f0100"
PID_WATER_AC_PANEL = "0000000000000000000000002b160100"
PID_EAC1_PANEL = "0000000000000000000000009b100100"
PID_ESENSOR_2000_GEN1 = "000000000000000000000000b5120100"
PID_ESENSOR_2000_GEN2 = "00000000000000000000000043160100"
PID_ESENSOR_2000 = PID_ESENSOR_2000_GEN2
PID_8_CHANNEL_LIGHT_SWITCH = "000000000000000000000000d7140100"
PID_SINGLE_CHANNEL_LIGHT_SWITCH = "00000000000000000000000020110100"
PID_TWO_CHANNEL_LIGHT_SWITCH = "00000000000000000000000021110100"
PID_THREE_CHANNEL_LIGHT_SWITCH = "00000000000000000000000022110100"
PID_SMART_BREAKER = "00000000000000000000000040160100"
SUPPORTED_SUBDEVICE_PIDS = frozenset(
    {
        PID_SR3_SENSOR,
        PID_BOX7_CONTROLLER,
        PID_DTU,
        PID_MODBUS_AC,
        PID_MODBUS_MULTI_SENSOR,
        PID_MODBUS_AIR_QUALITY,
        PID_GAS_BOILER_RESET,
        PID_GAS_BOILER,
        PID_MODBUS_FREQUENCY_CONVERTER,
        PID_MODBUS_VALVE,
        PID_MODBUS_OCCUPANCY,
        PID_MODBUS_PRESSURE,
        PID_MODBUS_LIGHTING,
        PID_ELECTRIC_VALVE_CONTROLLER,
        PID_WATER_COOLED_CHILLER,
        PID_MODBUS_WATER_METER,
        PID_MODBUS_ELECTRICITY_METER,
        PID_DLT645_ELECTRICITY_METER,
        PID_WATER_AC_PANEL,
        PID_EAC1_PANEL,
        PID_ESENSOR_2000_GEN1,
        PID_ESENSOR_2000_GEN2,
        PID_8_CHANNEL_LIGHT_SWITCH,
        PID_SINGLE_CHANNEL_LIGHT_SWITCH,
        PID_TWO_CHANNEL_LIGHT_SWITCH,
        PID_THREE_CHANNEL_LIGHT_SWITCH,
        PID_SMART_BREAKER,
    }
)
BOX7_POWER_FIELDS = frozenset(f"pwr{channel}" for channel in range(1, 8))
LIGHT8_POWER_FIELDS = frozenset(f"pwr{channel}" for channel in range(1, 8))
LIGHT8_MASTER_POWER_FIELD = "mpwr"
LIGHT8_WRITABLE_FIELDS = LIGHT8_POWER_FIELDS | {LIGHT8_MASTER_POWER_FIELD}
SINGLE_CHANNEL_LIGHT_POWER_FIELD = "pwr1"
SINGLE_CHANNEL_LIGHT_BACKLIGHT_FIELD = "bglight"
SINGLE_CHANNEL_LIGHT_SCENE_FIELDS = frozenset({"scenarioswitch_1", "scenarioswitch_2"})
SINGLE_CHANNEL_LIGHT_WRITABLE_FIELDS = frozenset(
    {SINGLE_CHANNEL_LIGHT_POWER_FIELD, SINGLE_CHANNEL_LIGHT_BACKLIGHT_FIELD}
)
TWO_CHANNEL_LIGHT_POWER_FIELDS = frozenset({"pwr1", "pwr2"})
TWO_CHANNEL_LIGHT_MASTER_POWER_FIELD = "mpwr"
TWO_CHANNEL_LIGHT_BACKLIGHT_FIELD = "bglight"
TWO_CHANNEL_LIGHT_SCENE_FIELDS = frozenset({f"scenarioswitch_{channel}" for channel in range(1, 5)})
TWO_CHANNEL_LIGHT_WRITABLE_FIELDS = TWO_CHANNEL_LIGHT_POWER_FIELDS | {
    TWO_CHANNEL_LIGHT_MASTER_POWER_FIELD,
    TWO_CHANNEL_LIGHT_BACKLIGHT_FIELD,
}
THREE_CHANNEL_LIGHT_POWER_FIELDS = frozenset({"pwr1", "pwr2", "pwr3"})
THREE_CHANNEL_LIGHT_MASTER_POWER_FIELD = "mpwr"
THREE_CHANNEL_LIGHT_BACKLIGHT_FIELD = "bglight"
THREE_CHANNEL_LIGHT_SCENE_FIELDS = frozenset({f"scenarioswitch_{channel}" for channel in range(1, 7)})
THREE_CHANNEL_LIGHT_WRITABLE_FIELDS = THREE_CHANNEL_LIGHT_POWER_FIELDS | {
    THREE_CHANNEL_LIGHT_MASTER_POWER_FIELD,
    THREE_CHANNEL_LIGHT_BACKLIGHT_FIELD,
}
SMART_BREAKER_POWER_FIELD = "pwr"
SMART_BREAKER_FEEDBACK_FIELDS = ("pwr_state", "state")
SMART_BREAKER_STATE_FIELDS = (*SMART_BREAKER_FEEDBACK_FIELDS, SMART_BREAKER_POWER_FIELD)
SMART_BREAKER_STATE_FIELD = "state"
SMART_BREAKER_WRITABLE_FIELDS = frozenset({SMART_BREAKER_POWER_FIELD})
MODBUS_LIGHTING_POWER_FIELD = "pwr"
MODBUS_LIGHTING_STATE_FIELD = "pwr_state"
MODBUS_LIGHTING_WRITABLE_FIELDS = frozenset({MODBUS_LIGHTING_POWER_FIELD})
DTU_POWER_FIELDS = frozenset(f"pwr{channel}" for channel in range(1, 3))
DTU_VOLTAGE_OUTPUT_FIELD = "voltage"
DTU_ANALOG_MODE_FIELDS = frozenset(f"date{channel}_type" for channel in range(1, 4))
DTU_WRITABLE_FIELDS = DTU_POWER_FIELDS | {DTU_VOLTAGE_OUTPUT_FIELD} | DTU_ANALOG_MODE_FIELDS
MODBUS_AC_POWER_FIELD = "pwr"
MODBUS_AC_FAN_FIELD = "mark"
MODBUS_AC_MODE_FIELD = "ac_mode"
MODBUS_AC_TARGET_TEMPERATURE_FIELD = "temp"
MODBUS_AC_WRITABLE_FIELDS = frozenset(
    {
        MODBUS_AC_POWER_FIELD,
        MODBUS_AC_FAN_FIELD,
        MODBUS_AC_MODE_FIELD,
        MODBUS_AC_TARGET_TEMPERATURE_FIELD,
    }
)
WATER_AC_PANEL_POWER_FIELD = "pwr"
WATER_AC_PANEL_FAN_FIELD = "ac_mark"
WATER_AC_PANEL_MODE_FIELD = "ac_mode"
WATER_AC_PANEL_TARGET_TEMPERATURE_FIELD = "temp"
WATER_AC_PANEL_CURRENT_TEMPERATURE_FIELD = "insidetemp"
WATER_AC_PANEL_WRITABLE_FIELDS = frozenset(
    {
        WATER_AC_PANEL_POWER_FIELD,
        WATER_AC_PANEL_FAN_FIELD,
        WATER_AC_PANEL_MODE_FIELD,
        WATER_AC_PANEL_TARGET_TEMPERATURE_FIELD,
    }
)
EAC1_POWER_FIELD = "pwr"
EAC1_FAN_FIELD = "ac_mark"
EAC1_MODE_FIELD = "ac_mode"
EAC1_TARGET_TEMPERATURE_FIELD = "temp"
EAC1_CURRENT_TEMPERATURE_FIELD = "insidetemp"
EAC1_HUMIDITY_FIELD = "insidehumid"
EAC1_KEY_LOCK_FIELD = "keylocked"
EAC1_DEVICE_TYPE_FIELD = "acpanel_devtype"
EAC1_WRITABLE_FIELDS = frozenset(
    {
        EAC1_POWER_FIELD,
        EAC1_FAN_FIELD,
        EAC1_MODE_FIELD,
        EAC1_TARGET_TEMPERATURE_FIELD,
        EAC1_KEY_LOCK_FIELD,
    }
)
GAS_BOILER_RESET_ON_FIELD = "vb_on"
GAS_BOILER_RESET_OFF_FIELD = "vb_off"
GAS_BOILER_RESET_WRITABLE_FIELDS = frozenset({GAS_BOILER_RESET_ON_FIELD, GAS_BOILER_RESET_OFF_FIELD})
GAS_BOILER_START_FIELD = "startstate"
GAS_BOILER_START_WRITABLE_FIELDS = frozenset({GAS_BOILER_START_FIELD})
GAS_BOILER_RUNNING_FIELD = "runningstate"
FREQUENCY_CONVERTER_POWER_FIELD = "pwr"
FREQUENCY_CONVERTER_ENABLED_FIELD = "Whetherenable"
FREQUENCY_CONVERTER_PUMP_TYPE_FIELD = "pump_type"
FREQUENCY_CONVERTER_SET_STATE_FIELD = "set_state"
FREQUENCY_CONVERTER_CONTROL_METHOD_FIELD = "controlmethod"
FREQUENCY_CONVERTER_FREQUENCY_SETPOINT_FIELD = "freq_set"
FREQUENCY_CONVERTER_MAXIMUM_RPM_FIELD = "maxrpm"
FREQUENCY_CONVERTER_MINIMUM_RPM_FIELD = "minrpm"
FREQUENCY_CONVERTER_SWITCH_FIELDS = frozenset({FREQUENCY_CONVERTER_POWER_FIELD, FREQUENCY_CONVERTER_ENABLED_FIELD})
FREQUENCY_CONVERTER_SELECT_FIELDS = frozenset(
    {
        FREQUENCY_CONVERTER_PUMP_TYPE_FIELD,
        FREQUENCY_CONVERTER_SET_STATE_FIELD,
        FREQUENCY_CONVERTER_CONTROL_METHOD_FIELD,
    }
)
FREQUENCY_CONVERTER_NUMBER_FIELDS = frozenset(
    {
        FREQUENCY_CONVERTER_FREQUENCY_SETPOINT_FIELD,
        FREQUENCY_CONVERTER_MAXIMUM_RPM_FIELD,
        FREQUENCY_CONVERTER_MINIMUM_RPM_FIELD,
    }
)
FREQUENCY_CONVERTER_WRITABLE_FIELDS = (
    FREQUENCY_CONVERTER_SWITCH_FIELDS | FREQUENCY_CONVERTER_SELECT_FIELDS | FREQUENCY_CONVERTER_NUMBER_FIELDS
)
FREQUENCY_CONVERTER_PUMP_STATE_FIELD = "pumpstate"
FREQUENCY_CONVERTER_RUN_STATUS_FIELD = "run_status"
VALVE_OPENING_FIELD = "opening_degree"
VALVE_OPENING_SETPOINT_FIELD = "opening_degreeset"
VALVE_WRITABLE_FIELDS = frozenset({VALVE_OPENING_SETPOINT_FIELD})
ELECTRIC_VALVE_STATE_FIELD = "valvepwr"
ELECTRIC_VALVE_MOTOR_FIELD = "motostatus"
ELECTRIC_VALVE_FEEDBACK_FIELD = "dataformat"
ELECTRIC_VALVE_LOCK_FIELD = "lock"
ELECTRIC_VALVE_LOWER_VOLTAGE_FIELD = "v2"
ELECTRIC_VALVE_UPPER_VOLTAGE_FIELD = "v1"
ELECTRIC_VALVE_TRAVEL_TIME_FIELD = "time1"
ELECTRIC_VALVE_VOLTAGE_FIELD = "voltage"
ELECTRIC_VALVE_CALIBRATION_FIELD = "calibrationstatus"
ELECTRIC_VALVE_UPPER_OPENING_FIELD = "opening_degree1set"
ELECTRIC_VALVE_LOWER_OPENING_FIELD = "opening_degree2set"
ELECTRIC_VALVE_STATES = {0: "closed", 1: "open", 2: "partially_open"}
ELECTRIC_VALVE_MOTOR_STATES = {0: "stopped", 1: "rotating"}
ELECTRIC_VALVE_FEEDBACK_TYPES = {0: "voltage", 1: "time"}
ELECTRIC_VALVE_LOCK_STATES = {1: "locked", 2: "unlocked"}
ELECTRIC_VALVE_CALIBRATION_STATES = {0: "idle", 1: "calibrating", 2: "success", 3: "failure"}
ELECTRIC_VALVE_WRITABLE_FIELDS = frozenset({VALVE_OPENING_SETPOINT_FIELD})
CHILLER_POWER_FIELD = "pwr"
CHILLER_ENABLED_FIELD = "Whetherenable"
CHILLER_TEMPERATURE_SETPOINT_FIELD = "temperature_set"
CHILLER_SWITCH_FIELDS = frozenset({CHILLER_POWER_FIELD, CHILLER_ENABLED_FIELD})
CHILLER_WRITABLE_FIELDS = CHILLER_SWITCH_FIELDS | {CHILLER_TEMPERATURE_SETPOINT_FIELD}
CHILLER_COMPRESSOR_RUN_FIELDS = tuple(f"run_status{index}" for index in range(1, 5))
CHILLER_COMPRESSOR_CURRENT_FIELDS = tuple(f"ec{index}" for index in range(1, 5))
CHILLER_COMPRESSOR_CAPACITY_FIELDS = tuple(f"capacity{index}" for index in range(1, 5))
CHILLER_REMOTE_STATES = {0: "local", 5: "remote"}
CHILLER_PRESSURE_STATES = {0: "normal", 1: "high", 2: "low"}
CHILLER_MAINTENANCE_STATES = {0: "normal", 1: "maintenance"}
CHILLER_RUN_STATES = {0: "stopped", 1: "running"}
MODBUS_RESULT_STATES = {0: "success", 1: "failure", 2: "partial_success"}
OCCUPANCY_FIELD = "humanDetected"
DEFAULT_TIMEOUT = 5.0
DEFAULT_AUTH_TIMEOUT = 10.0
PAGE_SIZE = 10


class IbgError(Exception):
    """Base iBG client error."""


class IbgConnectionError(IbgError):
    """An iBG gateway could not be reached or authenticated."""


class IbgProtocolError(IbgError):
    """An iBG gateway returned an invalid response."""


class IbgClient:
    """Asynchronous client for the iBG compact DNA LAN protocol."""

    def __init__(
        self,
        *,
        default_port: int = dna.DEFAULT_PORT,
        discovery_timeout: float = DEFAULT_TIMEOUT,
        command_timeout: float = DEFAULT_TIMEOUT,
        auth_timeout: float = DEFAULT_AUTH_TIMEOUT,
        broadcast_address: str = "255.255.255.255",
    ) -> None:
        self.default_port = default_port or dna.DEFAULT_PORT
        self.discovery_timeout = discovery_timeout
        self.command_timeout = command_timeout
        self.auth_timeout = auth_timeout
        self.broadcast_address = broadcast_address

    async def discover(self) -> list[IbgDevice]:
        """Discover iBG gateways on the local network."""
        raw_devices = await _discover_dna_devices(
            broadcast_address=self.broadcast_address,
            default_port=self.default_port,
            timeout=self.discovery_timeout,
        )
        devices: list[IbgDevice] = []
        seen: set[str] = set()
        for raw in raw_devices:
            if not raw.name.upper().startswith("IBG"):
                continue
            device = self._device_from_dna(raw)
            if device.id in seen:
                continue
            seen.add(device.id)
            devices.append(device)
        return devices

    async def discover_host(self, host: str) -> IbgDevice:
        """Discover a specific iBG gateway and return its reported identity."""
        host = host.strip()
        if not host:
            raise IbgConnectionError("host is required")
        loop = asyncio.get_running_loop()
        try:
            address_info = await loop.getaddrinfo(
                host,
                self.default_port,
                family=socket.AF_INET,
                type=socket.SOCK_DGRAM,
            )
        except OSError as err:
            raise IbgConnectionError(f"could not resolve host {host}: {err}") from err
        target_addresses = {str(info[4][0]) for info in address_info}
        client = IbgClient(
            default_port=self.default_port,
            discovery_timeout=self.discovery_timeout,
            command_timeout=self.command_timeout,
            auth_timeout=self.auth_timeout,
            broadcast_address=host,
        )
        for _attempt in range(2):
            for device in await client.discover():
                if device.ip in target_addresses:
                    return device
        raise IbgConnectionError(f"no iBG gateway found at {host}")

    async def connect(
        self,
        device: IbgDevice,
        *,
        local_key: bytes | None = None,
        exchange: dna.PacketExchange | None = None,
    ) -> IbgSession:
        """Authenticate locally and establish an iBG session."""
        mac = dna.mac_bytes(device.mac)
        if not mac:
            raise IbgConnectionError("iBG discovery response did not include a valid MAC")
        sequence = _random_sequence()
        if local_key is not None:
            if len(local_key) != 16:
                raise IbgConnectionError("iBG local key must contain exactly 16 bytes")
            now = datetime.now(UTC)
            return IbgSession(
                device=device,
                session_key=bytes(local_key),
                command_sequence=sequence,
                last_auth_at=now,
                last_seen=now,
            )
        try:
            response = await dna.send_encrypted(
                device.ip,
                device.port or self.default_port,
                dna.NetworkHeader(
                    device_type=device.type_id,
                    message_type=dna.MESSAGE_TYPE_AUTH,
                    sequence=sequence,
                    mac=mac,
                ),
                dna.build_auth_payload(mac, device.type_id, host=device.ip),
                dna.INITIAL_KEY,
                timeout=self.auth_timeout,
                exchange=exchange,
                compact=True,
            )
            session_key = dna.extract_session_key(response)
        except (OSError, dna.DNAError) as err:
            raise IbgConnectionError(str(err)) from err
        now = datetime.now(UTC)
        return IbgSession(
            device=device,
            session_key=session_key,
            command_sequence=sequence,
            last_auth_at=now,
            last_seen=now,
        )

    async def list_subdevices(
        self,
        session: IbgSession,
        *,
        exchange: dna.PacketExchange | None = None,
    ) -> list[IbgSubDevice]:
        """Read the complete paginated iBG subdevice list."""
        devices: list[IbgSubDevice] = []
        seen: set[str] = set()
        index = 0
        total: int | None = None
        while total is None or index < total:
            payload = await self._command(
                session,
                gateway.CMD_GATEWAY_LIST,
                {"count": PAGE_SIZE, "index": index},
                gateway.CMD_GATEWAY_LIST_RESPONSE,
                exchange=exchange,
            )
            _require_success(payload)
            raw_total = payload.get("total")
            entries = payload.get("list")
            if isinstance(raw_total, bool) or not isinstance(raw_total, int) or raw_total < 0:
                raise IbgProtocolError("gateway list response has invalid total")
            if not isinstance(entries, list):
                raise IbgProtocolError("gateway list response has invalid list")
            total = raw_total
            for entry in entries:
                device = _parse_subdevice(entry)
                if device.did in seen:
                    continue
                seen.add(device.did)
                devices.append(device)
            if not entries:
                if index < total:
                    raise IbgProtocolError("gateway list pagination stopped before total")
                break
            index += len(entries)
        return devices

    async def get_subdevice_state(
        self,
        session: IbgSession,
        device: IbgSubDevice,
        *,
        exchange: dna.PacketExchange | None = None,
    ) -> IbgSubDeviceState:
        """Read one supported subdevice and expose only reviewed safe fields."""
        if device.pid.lower() not in SUPPORTED_SUBDEVICE_PIDS:
            raise IbgProtocolError(f"unsupported iBG subdevice PID: {device.pid}")
        payload = await self._command(
            session,
            gateway.CMD_GET_STATUS,
            {"did": device.did},
            gateway.CMD_STATUS_RESPONSE,
            exchange=exchange,
        )
        _require_success(payload)
        _validate_state_identity(device, payload)
        return IbgSubDeviceState(
            device=device,
            values=normalize_subdevice_state(device.pid, payload),
            received_at=datetime.now(UTC),
        )

    async def read_supported_states(
        self,
        session: IbgSession,
        devices: list[IbgSubDevice],
        *,
        exchange: dna.PacketExchange | None = None,
    ) -> dict[str, IbgSubDeviceState | None]:
        """Read online supported sensors without failing the whole gateway refresh."""
        states: dict[str, IbgSubDeviceState | None] = {}
        for device in devices:
            if device.pid.lower() not in SUPPORTED_SUBDEVICE_PIDS:
                continue
            if not device.online:
                states[device.did] = None
                continue
            try:
                states[device.did] = await self.get_subdevice_state(
                    session,
                    device,
                    exchange=exchange,
                )
            except (IbgError, OSError, dna.DNAError):
                states[device.did] = None
        return states

    async def set_subdevice_state(
        self,
        session: IbgSession,
        device: IbgSubDevice,
        changes: Mapping[str, bool | int | float],
        *,
        exchange: dna.PacketExchange | None = None,
    ) -> IbgSubDeviceState:
        """Set reviewed writable fields and return the confirmed device state."""
        pid = device.pid.lower()
        if pid not in {
            PID_BOX7_CONTROLLER,
            PID_8_CHANNEL_LIGHT_SWITCH,
            PID_SINGLE_CHANNEL_LIGHT_SWITCH,
            PID_TWO_CHANNEL_LIGHT_SWITCH,
            PID_THREE_CHANNEL_LIGHT_SWITCH,
            PID_SMART_BREAKER,
            PID_DTU,
            PID_MODBUS_AC,
            PID_WATER_AC_PANEL,
            PID_EAC1_PANEL,
            PID_GAS_BOILER_RESET,
            PID_GAS_BOILER,
            PID_MODBUS_FREQUENCY_CONVERTER,
            PID_MODBUS_VALVE,
            PID_MODBUS_LIGHTING,
            PID_ELECTRIC_VALVE_CONTROLLER,
            PID_WATER_COOLED_CHILLER,
        }:
            raise IbgProtocolError(f"unsupported writable iBG subdevice PID: {device.pid}")
        if not device.online:
            raise IbgConnectionError(f"iBG subdevice is offline: {device.did}")
        if not changes:
            raise IbgProtocolError("at least one iBG subdevice change is required")
        if pid == PID_BOX7_CONTROLLER:
            writable_fields = BOX7_POWER_FIELDS
        elif pid == PID_8_CHANNEL_LIGHT_SWITCH:
            writable_fields = LIGHT8_WRITABLE_FIELDS
        elif pid == PID_SINGLE_CHANNEL_LIGHT_SWITCH:
            writable_fields = SINGLE_CHANNEL_LIGHT_WRITABLE_FIELDS
        elif pid == PID_TWO_CHANNEL_LIGHT_SWITCH:
            writable_fields = TWO_CHANNEL_LIGHT_WRITABLE_FIELDS
        elif pid == PID_THREE_CHANNEL_LIGHT_SWITCH:
            writable_fields = THREE_CHANNEL_LIGHT_WRITABLE_FIELDS
        elif pid == PID_SMART_BREAKER:
            writable_fields = SMART_BREAKER_WRITABLE_FIELDS
        elif pid == PID_DTU:
            writable_fields = DTU_WRITABLE_FIELDS
        elif pid == PID_MODBUS_AC:
            writable_fields = MODBUS_AC_WRITABLE_FIELDS
        elif pid == PID_WATER_AC_PANEL:
            writable_fields = WATER_AC_PANEL_WRITABLE_FIELDS
        elif pid == PID_GAS_BOILER_RESET:
            writable_fields = GAS_BOILER_RESET_WRITABLE_FIELDS
        elif pid == PID_GAS_BOILER:
            writable_fields = GAS_BOILER_START_WRITABLE_FIELDS
        elif pid == PID_MODBUS_FREQUENCY_CONVERTER:
            writable_fields = FREQUENCY_CONVERTER_WRITABLE_FIELDS
        elif pid == PID_MODBUS_VALVE:
            writable_fields = VALVE_WRITABLE_FIELDS
        elif pid == PID_MODBUS_LIGHTING:
            writable_fields = MODBUS_LIGHTING_WRITABLE_FIELDS
        elif pid == PID_ELECTRIC_VALVE_CONTROLLER:
            writable_fields = ELECTRIC_VALVE_WRITABLE_FIELDS
        elif pid == PID_WATER_COOLED_CHILLER:
            writable_fields = CHILLER_WRITABLE_FIELDS
        else:
            writable_fields = EAC1_WRITABLE_FIELDS
        invalid_fields = set(changes) - writable_fields
        if invalid_fields:
            raise IbgProtocolError(f"unsupported writable iBG subdevice field: {sorted(invalid_fields)[0]}")

        request_values: dict[str, int] = {}
        expected_values: dict[str, bool | int | float] = {}
        for key, value in changes.items():
            if (
                key in BOX7_POWER_FIELDS
                or key in LIGHT8_WRITABLE_FIELDS
                or key in SINGLE_CHANNEL_LIGHT_WRITABLE_FIELDS
                or key in TWO_CHANNEL_LIGHT_WRITABLE_FIELDS
                or key in THREE_CHANNEL_LIGHT_WRITABLE_FIELDS
                or key == SMART_BREAKER_POWER_FIELD
                or key in DTU_POWER_FIELDS
                or key in {MODBUS_AC_POWER_FIELD, WATER_AC_PANEL_POWER_FIELD, EAC1_POWER_FIELD}
                or key == EAC1_KEY_LOCK_FIELD
                or key in FREQUENCY_CONVERTER_SWITCH_FIELDS
                or key in CHILLER_SWITCH_FIELDS
            ):
                if not isinstance(value, bool):
                    raise IbgProtocolError("iBG subdevice power values must be boolean")
                request_values[key] = int(value)
                expected_values[key] = value
                continue
            if pid in {PID_MODBUS_AC, PID_WATER_AC_PANEL, PID_EAC1_PANEL}:
                fan_field = MODBUS_AC_FAN_FIELD if pid == PID_MODBUS_AC else WATER_AC_PANEL_FAN_FIELD
                mode_field = MODBUS_AC_MODE_FIELD if pid == PID_MODBUS_AC else WATER_AC_PANEL_MODE_FIELD
                if key in {fan_field, mode_field}:
                    if not isinstance(value, int) or isinstance(value, bool):
                        raise IbgProtocolError("air-conditioner mode values must be integers")
                    integer = value
                    if key == fan_field and not 0 <= integer <= 3:
                        raise IbgProtocolError("air-conditioner fan mode must be between 0 and 3")
                    if pid == PID_MODBUS_AC and key == mode_field and not 0 <= integer <= 4:
                        raise IbgProtocolError("Modbus AC mode must be between 0 and 4")
                    if pid == PID_WATER_AC_PANEL and key == mode_field and integer not in {0, 1, 3}:
                        raise IbgProtocolError("water AC panel mode must be one of 0, 1, or 3")
                    if pid == PID_EAC1_PANEL and key == mode_field and integer not in {0, 1, 3}:
                        raise IbgProtocolError("eAC1 mode must be one of 0, 1, or 3")
                else:
                    number = _number(value)
                    if number is None or not float(number).is_integer():
                        raise IbgProtocolError("air-conditioner target temperature must use 1 C steps")
                    integer = int(number)
                    if pid == PID_MODBUS_AC and not 16 <= integer <= 32:
                        raise IbgProtocolError("Modbus AC target temperature must be between 16 and 32 C")
                    if pid == PID_WATER_AC_PANEL and not 5 <= integer <= 35:
                        raise IbgProtocolError("water AC panel target temperature must be between 5 and 35 C")
                    if pid == PID_EAC1_PANEL and not 16 <= integer <= 30:
                        raise IbgProtocolError("eAC1 target temperature must be between 16 and 30 C")
                request_values[key] = integer
                expected_values[key] = integer
                continue
            if key in GAS_BOILER_RESET_WRITABLE_FIELDS:
                if not isinstance(value, int) or isinstance(value, bool) or value != 1:
                    raise IbgProtocolError("gas boiler reset commands only accept enable (1)")
                request_values[key] = value
                continue
            if key == GAS_BOILER_START_FIELD:
                if not isinstance(value, int) or isinstance(value, bool) or value not in {0, 1}:
                    raise IbgProtocolError("gas boiler start state must be 0 (start) or 1 (stop)")
                request_values[key] = value
                expected_values[key] = value
                continue
            if key in FREQUENCY_CONVERTER_SELECT_FIELDS:
                if not isinstance(value, int) or isinstance(value, bool):
                    raise IbgProtocolError("frequency converter mode values must be integers")
                if key == FREQUENCY_CONVERTER_CONTROL_METHOD_FIELD and value not in {0, 1}:
                    raise IbgProtocolError("frequency converter control method must be 0 (manual) or 1 (automatic)")
                if key != FREQUENCY_CONVERTER_CONTROL_METHOD_FIELD and value not in {0, 1, 2}:
                    raise IbgProtocolError("frequency converter mode must be between 0 and 2")
                request_values[key] = value
                expected_values[key] = value
                continue
            if key in FREQUENCY_CONVERTER_NUMBER_FIELDS:
                number = _number(value)
                if key == FREQUENCY_CONVERTER_FREQUENCY_SETPOINT_FIELD:
                    if number is None or not 0 <= number <= 60:
                        raise IbgProtocolError("frequency converter setpoint must be between 0 and 60 Hz")
                    scaled = number * 100
                    raw = round(scaled)
                    if not math.isclose(scaled, raw, abs_tol=1e-9):
                        raise IbgProtocolError("frequency converter setpoint must use 0.01 Hz steps")
                    request_values[key] = raw
                    expected_values[key] = raw / 100
                    continue
                if number is None or not float(number).is_integer() or not 0 <= number <= 65_535:
                    raise IbgProtocolError("frequency converter speed limit must be a whole number from 0 to 65535 rpm")
                request_values[key] = int(number)
                expected_values[key] = int(number)
                continue
            if key == VALVE_OPENING_SETPOINT_FIELD:
                number = _number(value)
                if number is None or not float(number).is_integer() or not 0 <= number <= 100:
                    raise IbgProtocolError("valve opening setpoint must be a whole number from 0 to 100 percent")
                request_values[key] = int(number)
                expected_values[key] = int(number)
                continue
            if key == CHILLER_TEMPERATURE_SETPOINT_FIELD:
                number = _number(value)
                if number is None or not 0 <= number <= 100:
                    raise IbgProtocolError("chiller temperature setpoint must be between 0 and 100 °C")
                scaled = number * 10
                raw = round(scaled)
                if not math.isclose(scaled, raw, abs_tol=1e-9):
                    raise IbgProtocolError("chiller temperature setpoint must use 0.1 °C steps")
                request_values[key] = raw
                expected_values[key] = raw / 10
                continue
            if key in DTU_ANALOG_MODE_FIELDS:
                if not isinstance(value, int) or isinstance(value, bool) or value not in {0, 1}:
                    raise IbgProtocolError("DTU analog input mode must be 0 (current) or 1 (voltage)")
                request_values[key] = value
                expected_values[key] = value
                continue
            number = _number(value)
            if key != DTU_VOLTAGE_OUTPUT_FIELD or number is None or not 0 <= number <= 10:
                raise IbgProtocolError("DTU voltage output must be between 0 and 10 V")
            scaled = number * 10
            raw = round(scaled)
            if not math.isclose(scaled, raw, abs_tol=1e-9):
                raise IbgProtocolError("DTU voltage output must use 0.1 V steps")
            request_values[key] = raw
            expected_values[key] = raw / 10

        request: dict[str, object] = {"did": device.did}
        request.update(request_values)
        payload = await self._command(
            session,
            gateway.CMD_SET_STATUS,
            request,
            gateway.CMD_STATUS_RESPONSE,
            exchange=exchange,
        )
        _require_success(payload)
        _validate_state_identity(device, payload)
        values = normalize_subdevice_state(device.pid, payload)
        if pid == PID_MODBUS_LIGHTING and MODBUS_LIGHTING_POWER_FIELD in expected_values:
            # The command field is pwr, while the documented feedback is the
            # read-only pwr_state. Confirm the physical state, not the command.
            expected = expected_values.pop(MODBUS_LIGHTING_POWER_FIELD)
            expected_values[MODBUS_LIGHTING_STATE_FIELD] = expected
        if pid == PID_SMART_BREAKER and SMART_BREAKER_POWER_FIELD in expected_values:
            # dna-mdbs queues the write and answers with the previous snapshot
            # plus the requested pwr field. This gateway's pwr_state read is
            # currently failing, so a successful command is the confirmation.
            write_result = values.get("modbuswriteresult")
            if write_result not in (None, "success"):
                raise IbgProtocolError("iBG smart breaker write was not successful")
            expected_values = {}
        if pid == PID_GAS_BOILER_RESET and request_values.keys() & GAS_BOILER_RESET_WRITABLE_FIELDS:
            # vb_on / vb_off are momentary enable pulses. The device does not
            # retain them as a readable state, so the Modbus write result is
            # the confirmation.
            write_result = values.get("modbuswriteresult")
            if write_result not in (None, "success"):
                raise IbgProtocolError("iBG gas boiler command was not successful")
        for key, expected in expected_values.items():
            confirmed = values.get(key)
            if (isinstance(expected, bool) and confirmed is not expected) or (
                not isinstance(expected, bool) and confirmed != expected
            ):
                raise IbgProtocolError(f"iBG subdevice did not confirm requested field: {key}")
        return IbgSubDeviceState(device=device, values=values, received_at=datetime.now(UTC))

    async def _command(
        self,
        session: IbgSession,
        command_type: int,
        payload: dict[str, object],
        response_type: int,
        *,
        exchange: dna.PacketExchange | None = None,
    ) -> dict[str, Any]:
        key = session.session_key
        if key is None:
            raise IbgConnectionError("iBG session is not authenticated")
        sequence = _next_sequence(session)
        mac = dna.mac_bytes(session.device.mac)
        try:
            response = await dna.send_encrypted(
                session.device.ip,
                session.device.port or self.default_port,
                dna.NetworkHeader(
                    device_type=session.device.type_id,
                    message_type=dna.MESSAGE_TYPE_COMMAND,
                    sequence=sequence,
                    mac=mac,
                ),
                gateway.build_gateway_frame(command_type, payload),
                key,
                timeout=self.command_timeout,
                exchange=exchange,
                compact=True,
            )
            frame = gateway.parse_gateway_frame(response)
        except gateway.GatewayProtocolError as err:
            raise IbgProtocolError(str(err)) from err
        except (OSError, dna.DNAError) as err:
            raise IbgConnectionError(str(err)) from err
        if frame.command_type != response_type:
            raise IbgProtocolError(f"unexpected gateway response command: 0x{frame.command_type:04x}")
        session.last_seen = datetime.now(UTC)
        return frame.payload

    def _device_from_dna(self, raw: dna.DiscoveredDevice) -> IbgDevice:
        return IbgDevice(
            id=(raw.mac or raw.id or raw.ip).replace(":", "").replace("-", "").lower(),
            ip=raw.ip,
            port=raw.port or self.default_port,
            mac=raw.mac,
            type_id=raw.device_type,
            name=raw.name or "iBG",
            model=DISPLAY_MODEL_IBG2_SE,
        )


def normalize_subdevice_state(pid: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Return reviewed HA-safe fields, excluding all gateway configuration."""
    if pid.lower() == PID_BOX7_CONTROLLER:
        return _normalize_box7_state(payload)
    if pid.lower() == PID_DTU:
        return _normalize_dtu_state(payload)
    if pid.lower() == PID_MODBUS_AC:
        return _normalize_modbus_ac_state(payload)
    if pid.lower() == PID_MODBUS_MULTI_SENSOR:
        return _normalize_modbus_multi_sensor_state(payload)
    if pid.lower() == PID_MODBUS_AIR_QUALITY:
        return _normalize_modbus_air_quality_state(payload)
    if pid.lower() == PID_GAS_BOILER_RESET:
        return _normalize_gas_boiler_reset_state(payload)
    if pid.lower() == PID_GAS_BOILER:
        return _normalize_gas_boiler_state(payload)
    if pid.lower() == PID_MODBUS_FREQUENCY_CONVERTER:
        return _normalize_frequency_converter_state(payload)
    if pid.lower() == PID_MODBUS_VALVE:
        return _normalize_valve_state(payload)
    if pid.lower() == PID_MODBUS_OCCUPANCY:
        return _normalize_modbus_occupancy_state(payload)
    if pid.lower() == PID_MODBUS_PRESSURE:
        return _normalize_modbus_pressure_state(payload)
    if pid.lower() == PID_MODBUS_LIGHTING:
        return _normalize_modbus_lighting_state(payload)
    if pid.lower() == PID_ELECTRIC_VALVE_CONTROLLER:
        return _normalize_electric_valve_state(payload)
    if pid.lower() == PID_WATER_COOLED_CHILLER:
        return _normalize_water_cooled_chiller_state(payload)
    if pid.lower() == PID_MODBUS_WATER_METER:
        return _normalize_modbus_water_meter_state(payload)
    if pid.lower() == PID_MODBUS_ELECTRICITY_METER:
        return _normalize_modbus_electricity_meter_state(payload)
    if pid.lower() == PID_DLT645_ELECTRICITY_METER:
        return _normalize_dlt645_electricity_meter_state(payload)
    if pid.lower() == PID_WATER_AC_PANEL:
        return _normalize_water_ac_panel_state(payload)
    if pid.lower() == PID_EAC1_PANEL:
        return _normalize_eac1_state(payload)
    if pid.lower() == PID_ESENSOR_2000_GEN1:
        return _normalize_esensor_2000_gen1_state(payload)
    if pid.lower() == PID_ESENSOR_2000_GEN2:
        return _normalize_esensor_2000_gen2_state(payload)
    if pid.lower() == PID_8_CHANNEL_LIGHT_SWITCH:
        return _normalize_8_channel_light_switch_state(payload)
    if pid.lower() == PID_SINGLE_CHANNEL_LIGHT_SWITCH:
        return _normalize_single_channel_light_switch_state(payload)
    if pid.lower() == PID_TWO_CHANNEL_LIGHT_SWITCH:
        return _normalize_two_channel_light_switch_state(payload)
    if pid.lower() == PID_THREE_CHANNEL_LIGHT_SWITCH:
        return _normalize_three_channel_light_switch_state(payload)
    if pid.lower() == PID_SMART_BREAKER:
        return _normalize_smart_breaker_state(payload)
    if pid.lower() != PID_SR3_SENSOR:
        return {}
    values: dict[str, int | float | bool] = {}
    temperature = _number(payload.get("envtemp"))
    if temperature is not None and -1000 <= temperature <= 1000:
        values["temperature"] = temperature / 10
    humidity = _number(payload.get("envhumid"))
    if humidity is not None and 0 <= humidity <= 1000:
        values["humidity"] = humidity / 10
    illuminance = _number(payload.get("envlux"))
    if illuminance is not None and illuminance >= 0:
        values["illuminance"] = illuminance
    battery = _number(payload.get("battery"))
    if battery is not None and 0 <= battery <= 100:
        values["battery"] = round(battery)
    presence = payload.get("pir_detected")
    if isinstance(presence, bool):
        values["occupancy"] = presence
    elif isinstance(presence, int) and presence in {0, 1}:
        values["occupancy"] = bool(presence)
    keypressed = payload.get("keypressed")
    if isinstance(keypressed, int) and not isinstance(keypressed, bool) and keypressed in {1, 2}:
        values["keypressed"] = keypressed
    return values


def _normalize_box7_state(payload: dict[str, Any]) -> dict[str, int | float | bool]:
    """Normalize the reviewed seven-channel controller profile."""
    values: dict[str, int | float | bool] = {}
    for key in BOX7_POWER_FIELDS:
        raw = payload.get(key)
        if isinstance(raw, bool):
            values[key] = raw
        elif isinstance(raw, int) and raw in {0, 1}:
            values[key] = bool(raw)

    scaled_fields = {
        "power": (0, 5_000_000, 10),
        "totalconsum": (0, 999_999_999, 100),
        "envtemp1": (-50, 128, 1),
        "envtemp2": (-50, 128, 1),
        "envtemp3": (-50, 128, 1),
        "envtemp4": (-50, 128, 1),
        "Aphasevolt": (0, 5_000, 10),
        "Bphasevolt": (0, 5_000, 10),
        "Cphasevolt": (0, 5_000, 10),
        "Aphasecurrent": (0, 999_999, 1_000),
        "Bphasecurrent": (0, 999_999, 1_000),
        "Cphasecurrent": (0, 999_999, 1_000),
    }
    for key, (minimum, maximum, divisor) in scaled_fields.items():
        raw = _number(payload.get(key))
        if raw is not None and minimum <= raw <= maximum:
            values[key] = raw / divisor
    return values


def _normalize_8_channel_light_switch_state(payload: dict[str, Any]) -> dict[str, bool]:
    """Normalize seven light circuits plus their all-on/all-off control."""
    values: dict[str, bool] = {}
    for key in LIGHT8_POWER_FIELDS:
        raw = payload.get(key)
        if isinstance(raw, bool):
            values[key] = raw
        elif isinstance(raw, int) and raw in {0, 1}:
            values[key] = bool(raw)

    # A SET response returns the accepted 0/1 command before every pwr field
    # necessarily reflects the new output. Polls report 2 ("keep"), at which
    # point the seven actual circuit states are the source of truth.
    master = payload.get(LIGHT8_MASTER_POWER_FIELD)
    if isinstance(master, bool):
        values[LIGHT8_MASTER_POWER_FIELD] = master
    elif isinstance(master, int) and master in {0, 1}:
        values[LIGHT8_MASTER_POWER_FIELD] = bool(master)
    elif master == 2 and LIGHT8_POWER_FIELDS <= values.keys():
        values[LIGHT8_MASTER_POWER_FIELD] = all(values[key] for key in LIGHT8_POWER_FIELDS)
    return values


def _normalize_single_channel_light_switch_state(
    payload: dict[str, Any],
) -> dict[str, int | bool]:
    """Normalize one light circuit, panel backlight, and scene key states."""
    values: dict[str, int | bool] = {}
    for key in (
        SINGLE_CHANNEL_LIGHT_POWER_FIELD,
        SINGLE_CHANNEL_LIGHT_BACKLIGHT_FIELD,
    ):
        raw = payload.get(key)
        if isinstance(raw, bool):
            values[key] = raw
        elif isinstance(raw, int) and raw in {0, 1}:
            values[key] = bool(raw)

    for key in SINGLE_CHANNEL_LIGHT_SCENE_FIELDS:
        raw = payload.get(key)
        if isinstance(raw, int) and not isinstance(raw, bool) and raw in {0, 1}:
            values[key] = raw
    return values


def _normalize_two_channel_light_switch_state(
    payload: dict[str, Any],
) -> dict[str, int | bool]:
    """Normalize two light circuits, master/backlight controls, and scene keys."""
    values: dict[str, int | bool] = {}
    for key in TWO_CHANNEL_LIGHT_POWER_FIELDS | {TWO_CHANNEL_LIGHT_BACKLIGHT_FIELD}:
        raw = payload.get(key)
        if isinstance(raw, bool):
            values[key] = raw
        elif isinstance(raw, int) and raw in {0, 1}:
            values[key] = bool(raw)

    master = payload.get(TWO_CHANNEL_LIGHT_MASTER_POWER_FIELD)
    if isinstance(master, bool):
        values[TWO_CHANNEL_LIGHT_MASTER_POWER_FIELD] = master
    elif isinstance(master, int) and master in {0, 1}:
        values[TWO_CHANNEL_LIGHT_MASTER_POWER_FIELD] = bool(master)
    elif master == 2 and TWO_CHANNEL_LIGHT_POWER_FIELDS <= values.keys():
        values[TWO_CHANNEL_LIGHT_MASTER_POWER_FIELD] = all(values[key] for key in TWO_CHANNEL_LIGHT_POWER_FIELDS)

    for key in TWO_CHANNEL_LIGHT_SCENE_FIELDS:
        raw = payload.get(key)
        if isinstance(raw, int) and not isinstance(raw, bool) and raw in {0, 1}:
            values[key] = raw
    return values


def _normalize_three_channel_light_switch_state(
    payload: dict[str, Any],
) -> dict[str, int | bool]:
    """Normalize three light circuits, master/backlight controls, and scene keys."""
    values: dict[str, int | bool] = {}
    for key in THREE_CHANNEL_LIGHT_POWER_FIELDS | {THREE_CHANNEL_LIGHT_BACKLIGHT_FIELD}:
        raw = payload.get(key)
        if isinstance(raw, bool):
            values[key] = raw
        elif isinstance(raw, int) and raw in {0, 1}:
            values[key] = bool(raw)

    master = payload.get(THREE_CHANNEL_LIGHT_MASTER_POWER_FIELD)
    if isinstance(master, bool):
        values[THREE_CHANNEL_LIGHT_MASTER_POWER_FIELD] = master
    elif isinstance(master, int) and master in {0, 1}:
        values[THREE_CHANNEL_LIGHT_MASTER_POWER_FIELD] = bool(master)
    elif master == 2 and THREE_CHANNEL_LIGHT_POWER_FIELDS <= values.keys():
        values[THREE_CHANNEL_LIGHT_MASTER_POWER_FIELD] = all(values[key] for key in THREE_CHANNEL_LIGHT_POWER_FIELDS)

    for key in THREE_CHANNEL_LIGHT_SCENE_FIELDS:
        raw = payload.get(key)
        if isinstance(raw, int) and not isinstance(raw, bool) and raw in {0, 1}:
            values[key] = raw
    return values


def _normalize_dtu_state(payload: dict[str, Any]) -> dict[str, int | float | bool]:
    """Normalize the reviewed DTU profile and retain analog input modes."""
    values: dict[str, int | float | bool] = {}
    for key in DTU_POWER_FIELDS:
        raw = payload.get(key)
        if isinstance(raw, bool):
            values[key] = raw
        elif isinstance(raw, int) and raw in {0, 1}:
            values[key] = bool(raw)

    for channel in range(1, 4):
        mode_key = f"date{channel}_type"
        mode = payload.get(mode_key)
        if isinstance(mode, int) and not isinstance(mode, bool) and mode in {0, 1}:
            values[mode_key] = mode
            raw = _number(payload.get(f"d{channel}"))
            if raw is not None and 0 <= raw <= 65_535:
                values[f"d{channel}"] = raw / 100

        signal_key = f"signalinput{channel}"
        signal = payload.get(signal_key)
        if isinstance(signal, bool):
            values[signal_key] = signal
        elif isinstance(signal, int) and signal in {0, 1}:
            values[signal_key] = bool(signal)

    scaled_fields = {
        "voltage": (0, 100, 10),
        "power": (0, 16_777_215, 10),
        "totalconsum": (0, 4_294_967_295, 100),
        "Aphasevolt": (0, 255, 1),
        "Bphasevolt": (0, 255, 1),
        "Cphasevolt": (0, 255, 1),
        "Aphasecurrent": (0, 65_535, 100),
        "Bphasecurrent": (0, 65_535, 100),
        "Cphasecurrent": (0, 65_535, 100),
    }
    for key, (minimum, maximum, divisor) in scaled_fields.items():
        raw = _number(payload.get(key))
        if raw is not None and minimum <= raw <= maximum:
            values[key] = raw / divisor
    return values


def _normalize_modbus_ac_state(payload: dict[str, Any]) -> dict[str, int | float | bool]:
    """Normalize the reviewed Modbus air-conditioner profile."""
    values: dict[str, int | float | bool] = {}
    power = payload.get(MODBUS_AC_POWER_FIELD)
    if isinstance(power, bool):
        values[MODBUS_AC_POWER_FIELD] = power
    elif isinstance(power, int) and power in {0, 1}:
        values[MODBUS_AC_POWER_FIELD] = bool(power)

    enum_ranges = {
        MODBUS_AC_FAN_FIELD: (0, 3),
        MODBUS_AC_MODE_FIELD: (0, 4),
        MODBUS_AC_TARGET_TEMPERATURE_FIELD: (16, 32),
        "errcode": (0, 65_535),
    }
    for key, (minimum, maximum) in enum_ranges.items():
        raw = payload.get(key)
        if isinstance(raw, int) and not isinstance(raw, bool) and minimum <= raw <= maximum:
            values[key] = raw

    environment_temperature = _number(payload.get("envtemp"))
    if environment_temperature is not None and -200 <= environment_temperature <= 650:
        values["envtemp"] = environment_temperature / 10
    return values


def _normalize_modbus_multi_sensor_state(payload: dict[str, Any]) -> dict[str, int | float | bool]:
    """Normalize the reviewed Modbus multifunction-sensor profile."""
    values: dict[str, int | float | bool] = {}
    scaled_fields = {
        "envtemp": ("temperature", -4_000, 12_500, 100),
        "envhumid": ("humidity", 0, 10_000, 100),
        "envco2": ("carbon_dioxide", 0, 60_000, 1),
        "envlux": ("illuminance", 0, 65_535, 1),
    }
    for raw_key, (normalized_key, minimum, maximum, divisor) in scaled_fields.items():
        raw = _number(payload.get(raw_key))
        if raw is not None and minimum <= raw <= maximum:
            values[normalized_key] = raw / divisor
    return values


def _normalize_modbus_air_quality_state(payload: dict[str, Any]) -> dict[str, int | float]:
    """Normalize the documented read-only Modbus air-quality profile."""
    values: dict[str, int | float] = {}
    scaled_fields = {
        "envtemp": ("temperature", -200, 650, 10),
        "envhumid": ("humidity", 0, 1000, 10),
        "pm1": ("pm1", 0, 1000, 1),
        "pm25": ("pm25", 0, 1000, 1),
        "pm10": ("pm10", 0, 1000, 1),
        "envmethanal": ("formaldehyde", 0, 1000, 1),
        "vocvalue": ("volatile_organic_compounds", 0, 65_535, 1),
        "CO2": ("carbon_dioxide", 400, 60_000, 1),
        "cogas": ("carbon_monoxide", 0, 10_000, 1),
    }
    for raw_key, (normalized_key, minimum, maximum, divisor) in scaled_fields.items():
        raw = _number(payload.get(raw_key))
        if raw is not None and minimum <= raw <= maximum:
            values[normalized_key] = raw / divisor

    address = payload.get("address")
    if isinstance(address, int) and not isinstance(address, bool) and 0 <= address <= 255:
        values["address"] = address
    return values


def _normalize_gas_boiler_reset_state(payload: dict[str, Any]) -> dict[str, int | float | str]:
    """Normalize the documented gas hot-water boiler with momentary reset commands."""
    return _normalize_gas_boiler_common_state(payload, medium_temperature_maximum=1000)


def _normalize_gas_boiler_state(payload: dict[str, Any]) -> dict[str, int | float | str]:
    """Normalize the documented gas hot-water boiler start/stop profile."""
    values = _normalize_gas_boiler_common_state(payload, medium_temperature_maximum=10_000)
    start = payload.get(GAS_BOILER_START_FIELD)
    if isinstance(start, int) and not isinstance(start, bool) and start in {0, 1}:
        values[GAS_BOILER_START_FIELD] = start
    return values


def _normalize_gas_boiler_common_state(
    payload: dict[str, Any],
    *,
    medium_temperature_maximum: int,
) -> dict[str, int | float | str]:
    """Normalize shared gas-boiler measurements and diagnostics."""
    values: dict[str, int | float | str] = {}
    running = payload.get(GAS_BOILER_RUNNING_FIELD)
    if isinstance(running, int) and not isinstance(running, bool) and running in {0, 1}:
        values[GAS_BOILER_RUNNING_FIELD] = "stopped" if running == 0 else "running"

    scaled_fields = {
        "temp1": (0, medium_temperature_maximum, 10),
        "outtemp1": (-2000, 2000, 10),
        "intemp1": (-2000, 2000, 10),
        "time1": (0, 65_535, 1),
        "time2": (0, 65_535, 1),
        "pressure1": (-65_535, 65_535, 10),
        "temp2": (0, 10_000, 10),
    }
    for key, (minimum, maximum, divisor) in scaled_fields.items():
        raw = _number(payload.get(key))
        if raw is not None and minimum <= raw <= maximum:
            values[key] = raw / divisor

    for key in ("errcode", "errcode1", "errcode2", "errcode3"):
        raw = payload.get(key)
        if isinstance(raw, int) and not isinstance(raw, bool) and 0 <= raw <= 65_535:
            values[key] = raw

    _normalize_modbus_diagnostics(payload, values)
    return values


def _normalize_frequency_converter_state(payload: dict[str, Any]) -> dict[str, int | float | bool | str]:
    """Normalize the documented Modbus frequency-converter profile."""
    values: dict[str, int | float | bool | str] = {}
    for key in FREQUENCY_CONVERTER_SWITCH_FIELDS:
        raw = payload.get(key)
        if isinstance(raw, bool):
            values[key] = raw
        elif isinstance(raw, int) and not isinstance(raw, bool) and raw in {0, 1}:
            values[key] = bool(raw)

    for key, allowed in (
        (FREQUENCY_CONVERTER_PUMP_TYPE_FIELD, {0, 1, 2}),
        (FREQUENCY_CONVERTER_SET_STATE_FIELD, {0, 1, 2}),
        (FREQUENCY_CONVERTER_CONTROL_METHOD_FIELD, {0, 1}),
    ):
        raw = payload.get(key)
        if isinstance(raw, int) and not isinstance(raw, bool) and raw in allowed:
            values[key] = raw

    pump_states = {0: "normal", 1: "accelerating", 2: "decelerating"}
    pump_state = payload.get(FREQUENCY_CONVERTER_PUMP_STATE_FIELD)
    if isinstance(pump_state, int) and not isinstance(pump_state, bool) and pump_state in pump_states:
        values[FREQUENCY_CONVERTER_PUMP_STATE_FIELD] = pump_states[pump_state]
    rotation_states = {3: "stopped", 4: "rotating"}
    rotation = payload.get(FREQUENCY_CONVERTER_RUN_STATUS_FIELD)
    if isinstance(rotation, int) and not isinstance(rotation, bool) and rotation in rotation_states:
        values[FREQUENCY_CONVERTER_RUN_STATUS_FIELD] = rotation_states[rotation]

    scaled_fields = {
        "runtime": (0, 65_535, 1),
        "voltage": (0, 65_535, 10),
        "frequency": (0, 65_535, 100),
        "current": (0, 65_535, 10),
        "power": (0, 4_294_967_295, 10),
        "totalconsum": (0, 4_294_967_295, 100),
        FREQUENCY_CONVERTER_FREQUENCY_SETPOINT_FIELD: (0, 6_000, 100),
        FREQUENCY_CONVERTER_MAXIMUM_RPM_FIELD: (0, 65_535, 1),
        FREQUENCY_CONVERTER_MINIMUM_RPM_FIELD: (0, 65_535, 1),
        "rpm": (0, 65_535, 1),
        "fm_positiflow": (0, 4_294_967_295, 1),
        "freq_setback": (0, 65_535, 100),
    }
    for key, (minimum, maximum, divisor) in scaled_fields.items():
        raw = _number(payload.get(key))
        if raw is not None and minimum <= raw <= maximum:
            values[key] = raw / divisor

    fault = payload.get("errcode")
    if isinstance(fault, int) and not isinstance(fault, bool) and 0 <= fault <= 65_535:
        values["errcode"] = fault

    for key in ("elec_id", "address"):
        raw = payload.get(key)
        if key == "elec_id" and isinstance(raw, str):
            text = raw.strip()
            if text and len(text) <= 1_024:
                values[key] = text
            continue
        if isinstance(raw, int) and not isinstance(raw, bool) and 0 <= raw <= 255:
            values[key] = raw
    return values


def _normalize_valve_state(payload: dict[str, Any]) -> dict[str, int | float | str]:
    """Normalize the documented Modbus valve profile."""
    values: dict[str, int | float | str] = {}
    for key in (VALVE_OPENING_FIELD, VALVE_OPENING_SETPOINT_FIELD):
        raw = _number(payload.get(key))
        if raw is not None and float(raw).is_integer() and 0 <= raw <= 100:
            values[key] = int(raw)
    address = payload.get("address")
    if isinstance(address, int) and not isinstance(address, bool) and 0 <= address <= 65_535:
        values["address"] = address
    _normalize_modbus_diagnostics(payload, values)
    return values


def _normalize_modbus_occupancy_state(payload: dict[str, Any]) -> dict[str, int | bool | str]:
    """Normalize the documented read-only Modbus occupancy sensor."""
    values: dict[str, int | bool | str] = {}
    presence = payload.get(OCCUPANCY_FIELD)
    if isinstance(presence, bool):
        values["occupancy"] = presence
    elif isinstance(presence, int) and not isinstance(presence, bool) and presence in {0, 1}:
        values["occupancy"] = bool(presence)
    address = payload.get("address")
    if isinstance(address, int) and not isinstance(address, bool) and 0 <= address <= 255:
        values["address"] = address
    _normalize_modbus_diagnostics(payload, values)
    return values


def _normalize_modbus_pressure_state(payload: dict[str, Any]) -> dict[str, int | float | str]:
    """Normalize the documented read-only Modbus pressure sensor."""
    values: dict[str, int | float | str] = {}
    pressure = _number(payload.get("pressure"))
    if pressure is not None and -32_768 <= pressure <= 32_767:
        values["pressure"] = pressure / 10
    address = payload.get("address")
    if isinstance(address, int) and not isinstance(address, bool) and 0 <= address <= 255:
        values["address"] = address
    _normalize_modbus_diagnostics(payload, values)
    return values


def _normalize_modbus_lighting_state(payload: dict[str, Any]) -> dict[str, int | bool | str]:
    """Normalize the documented Modbus lighting profile."""
    values: dict[str, int | bool | str] = {}
    state = payload.get(MODBUS_LIGHTING_STATE_FIELD)
    if isinstance(state, bool):
        values[MODBUS_LIGHTING_STATE_FIELD] = state
    elif isinstance(state, int) and not isinstance(state, bool) and state in {0, 1}:
        values[MODBUS_LIGHTING_STATE_FIELD] = bool(state)
    address = payload.get("address")
    if isinstance(address, int) and not isinstance(address, bool) and 0 <= address <= 255:
        values["address"] = address
    _normalize_modbus_diagnostics(payload, values)
    return values


def _normalize_electric_valve_state(payload: dict[str, Any]) -> dict[str, int | float | str]:
    """Normalize the documented seven-channel electric-valve controller."""
    values: dict[str, int | float | str] = {}
    enums = (
        (ELECTRIC_VALVE_STATE_FIELD, ELECTRIC_VALVE_STATES),
        (ELECTRIC_VALVE_MOTOR_FIELD, ELECTRIC_VALVE_MOTOR_STATES),
        (ELECTRIC_VALVE_FEEDBACK_FIELD, ELECTRIC_VALVE_FEEDBACK_TYPES),
        (ELECTRIC_VALVE_LOCK_FIELD, ELECTRIC_VALVE_LOCK_STATES),
        (ELECTRIC_VALVE_CALIBRATION_FIELD, ELECTRIC_VALVE_CALIBRATION_STATES),
    )
    for key, allowed in enums:
        raw = payload.get(key)
        if isinstance(raw, int) and not isinstance(raw, bool) and raw in allowed:
            values[key] = allowed[raw]

    for key in (
        VALVE_OPENING_FIELD,
        VALVE_OPENING_SETPOINT_FIELD,
        ELECTRIC_VALVE_UPPER_OPENING_FIELD,
        ELECTRIC_VALVE_LOWER_OPENING_FIELD,
    ):
        raw = _number(payload.get(key))
        if raw is not None and float(raw).is_integer() and 0 <= raw <= 100:
            values[key] = int(raw)

    travel = _number(payload.get(ELECTRIC_VALVE_TRAVEL_TIME_FIELD))
    if travel is not None and float(travel).is_integer() and 0 <= travel <= 4_294_967_295:
        values[ELECTRIC_VALVE_TRAVEL_TIME_FIELD] = int(travel)

    for key in (
        ELECTRIC_VALVE_LOWER_VOLTAGE_FIELD,
        ELECTRIC_VALVE_UPPER_VOLTAGE_FIELD,
        ELECTRIC_VALVE_VOLTAGE_FIELD,
    ):
        raw = _number(payload.get(key))
        if raw is not None and float(raw).is_integer() and 0 <= raw <= 255:
            values[key] = int(raw) / 10

    address = payload.get("address")
    if isinstance(address, int) and not isinstance(address, bool) and 0 <= address <= 255:
        values["address"] = address
    _normalize_modbus_diagnostics(payload, values)
    return values


def _normalize_water_cooled_chiller_state(payload: dict[str, Any]) -> dict[str, int | float | bool | str]:
    """Normalize the documented Modbus water-cooled chiller profile."""
    values: dict[str, int | float | bool | str] = {}
    for key in CHILLER_SWITCH_FIELDS:
        raw = payload.get(key)
        if isinstance(raw, bool):
            values[key] = raw
        elif isinstance(raw, int) and not isinstance(raw, bool) and raw in {0, 1}:
            values[key] = bool(raw)

    for key in CHILLER_COMPRESSOR_RUN_FIELDS:
        raw = payload.get(key)
        if isinstance(raw, int) and not isinstance(raw, bool) and raw in CHILLER_RUN_STATES:
            values[key] = CHILLER_RUN_STATES[raw]
    running = payload.get("runningstate")
    if isinstance(running, int) and not isinstance(running, bool) and running in CHILLER_RUN_STATES:
        values["runningstate"] = CHILLER_RUN_STATES[running]

    remote = payload.get("remotestate")
    if isinstance(remote, int) and not isinstance(remote, bool) and remote in CHILLER_REMOTE_STATES:
        values["remotestate"] = CHILLER_REMOTE_STATES[remote]
    for key in ("pressurestate1", "pressurestate2"):
        raw = payload.get(key)
        if isinstance(raw, int) and not isinstance(raw, bool) and raw in CHILLER_PRESSURE_STATES:
            values[key] = CHILLER_PRESSURE_STATES[raw]
    maintenance = payload.get("maintenancestatus")
    if isinstance(maintenance, int) and not isinstance(maintenance, bool) and maintenance in CHILLER_MAINTENANCE_STATES:
        values["maintenancestatus"] = CHILLER_MAINTENANCE_STATES[maintenance]

    scaled_fields = {
        "runtime": (0, 4_294_967_295, 10),
        "power": (0, 4_294_967_295, 10),
        **{key: (0, 10_000, 10) for key in CHILLER_COMPRESSOR_CURRENT_FIELDS},
        CHILLER_TEMPERATURE_SETPOINT_FIELD: (0, 1_000, 10),
        "outtemp1": (0, 1_000, 10),
        "outtemp2": (0, 1_000, 10),
        "intemp1": (0, 1_000, 10),
        "intemp2": (0, 1_000, 10),
        "pinsp": (-32_768, 32_767, 10),
        "Exhaust_pressure": (-32_768, 32_767, 10),
        **{key: (0, 1_000, 10) for key in CHILLER_COMPRESSOR_CAPACITY_FIELDS},
        "differential_pressure": (-32_768, 32_767, 10),
        "set_watertemp": (0, 1_000, 10),
        "maxpressure1": (-32_768, 32_767, 10),
        "maxpressure2": (-32_768, 32_767, 10),
        "minpressure1": (-32_768, 32_767, 10),
        "minpressure2": (-32_768, 32_767, 10),
        "saturationtemp1": (0, 2_000, 10),
        "saturationtemp2": (0, 2_000, 10),
        "operatopening": (0, 1_000, 10),
        "group_load": (0, 1_000, 10),
        "set_groupload": (0, 1_000, 10),
        "differentialpressure": (-32_768, 32_767, 10),
        "rated_power": (0, 4_294_967_295, 10),
    }
    for key, (minimum, maximum, divisor) in scaled_fields.items():
        raw = _number(payload.get(key))
        if raw is not None and minimum <= raw <= maximum:
            values[key] = raw / divisor

    integers = {
        "errcode": (0, 65_535),
        "count": (0, 65_535),
        "sf_priority": (0, 999),
        "address": (0, 255),
        "number": (0, 100),
        "on_time": (0, 4_294_967_295),
    }
    for key, (minimum, maximum) in integers.items():
        raw = payload.get(key)
        if isinstance(raw, int) and not isinstance(raw, bool) and minimum <= raw <= maximum:
            values[key] = raw

    for key in ("dev_model", "elec_id", "did1", "did2", "vendor"):
        raw = payload.get(key)
        if isinstance(raw, str):
            text = raw.strip()
            if text and len(text) <= 1_024:
                values[key] = text

    _normalize_modbus_diagnostics(payload, values)
    return values


def _normalize_modbus_diagnostics(payload: dict[str, Any], values: dict[str, Any]) -> None:
    """Copy reviewed Modbus result and device-name diagnostics."""
    for key in ("modbusreadresult", "modbuswriteresult"):
        raw = payload.get(key)
        if isinstance(raw, int) and not isinstance(raw, bool) and raw in MODBUS_RESULT_STATES:
            values[key] = MODBUS_RESULT_STATES[raw]
    name = payload.get("devicename")
    if isinstance(name, str):
        text = name.strip()
        if text:
            values["devicename"] = text


def _normalize_modbus_water_meter_state(payload: dict[str, Any]) -> dict[str, int | float | bool]:
    """Normalize the reviewed Modbus water-meter profile."""
    values: dict[str, int | float | bool] = {}
    scaled_fields = {
        "fm_positiflow": ("total_water", 0, 9_999_999, 100),
        "fm_instanflow": ("water_flow_rate", 0, 4_294_967_295, 1),
    }
    for raw_key, (normalized_key, minimum, maximum, divisor) in scaled_fields.items():
        raw = _number(payload.get(raw_key))
        if raw is not None and minimum <= raw <= maximum:
            values[normalized_key] = raw / divisor
    return values


def _normalize_smart_breaker_state(payload: dict[str, Any]) -> dict[str, bool | int | str]:
    """Normalize a Modbus smart breaker after firmware mapping."""
    values: dict[str, bool | int | str] = {}
    # Writes and the retained command both use pwr. A successful physical
    # feedback read (pwr_state, then legacy state) replaces it. A failed poll
    # leaves those fields at their default and must not override pwr.
    for key in SMART_BREAKER_STATE_FIELDS:
        state = payload.get(key)
        if isinstance(state, bool):
            values[SMART_BREAKER_STATE_FIELD] = state
            break
        if isinstance(state, int) and not isinstance(state, bool) and state in {0, 1}:
            values[SMART_BREAKER_STATE_FIELD] = bool(state)
            break

    address = payload.get("address")
    if isinstance(address, int) and not isinstance(address, bool) and 0 <= address <= 255:
        values["address"] = address

    result_states = {0: "success", 1: "failure", 2: "partial_success"}
    read_result: str | None = None
    for key in ("modbusreadresult", "modbuswriteresult"):
        raw = payload.get(key)
        if isinstance(raw, int) and not isinstance(raw, bool) and raw in result_states:
            result = result_states[raw]
            values[key] = result
            if key == "modbusreadresult":
                read_result = result

    # A failed physical-state poll leaves pwr_state/state at their default.
    # Restore the last confirmed command instead of reporting the breaker as off.
    if read_result == "failure" and "pwr" in payload:
        command = payload.get("pwr")
        if isinstance(command, bool):
            values[SMART_BREAKER_STATE_FIELD] = command
        elif isinstance(command, int) and not isinstance(command, bool) and command in {0, 1}:
            values[SMART_BREAKER_STATE_FIELD] = bool(command)

    name = payload.get("devicename")
    if isinstance(name, str):
        text = name.strip()
        if text and len(text) <= 1_024:
            values["devicename"] = text
    return values


def _normalize_modbus_electricity_meter_state(
    payload: dict[str, Any],
) -> dict[str, int | float | bool | str]:
    """Normalize a Modbus electricity meter after firmware scaling."""
    values: dict[str, int | float | bool | str] = {}
    # The iBG PLC service applies each field multiplier before publishing the
    # DNA status. HA therefore keeps engineering units instead of dividing the
    # generic profile scale a second time.
    scaled_fields = {
        "Combenergy": (0, 999_999_999),
        "totalconsum": (0, 4_294_967_295),
        "Reverenergy": (0, 999_999_999),
        "Aphasevolt": (0, 65_535),
        "Bphasevolt": (0, 65_535),
        "Cphasevolt": (0, 65_535),
        "Aphasecurrent": (-999_999, 999_999),
        "Bphasecurrent": (-999_999, 999_999),
        "Cphasecurrent": (-999_999, 999_999),
        "power": (-2_147_483_648, 2_147_483_647),
        "Aphasepower": (-2_147_483_648, 2_147_483_647),
        "Bphasepower": (-2_147_483_648, 2_147_483_647),
        "Cphasepower": (-2_147_483_648, 2_147_483_647),
        "Combpowerfactor": (-9_999, 9_999),
        "Apowerfactor": (-9_999, 9_999),
        "Bpowerfactor": (-9_999, 9_999),
        "Cpowerfactor": (-9_999, 9_999),
        "Aphasehmccurrent": (0, 999_999),
        "Bphasehmccurrent": (0, 999_999),
        "Cphasehmccurrent": (0, 999_999),
        "frequency": (0, 10_000),
        "AB_linevoltage": (0, 65_535),
        "BC_linevoltage": (0, 65_535),
        "AC_linevoltage": (0, 65_535),
        "Aphase_reactivepower": (-2_147_483_648, 2_147_483_647),
        "Bphase_reactivepower": (-2_147_483_648, 2_147_483_647),
        "Cphase_reactivepower": (-2_147_483_648, 2_147_483_647),
        "Total_reactivepower": (-2_147_483_648, 2_147_483_647),
    }
    for key, (minimum, maximum) in scaled_fields.items():
        raw = _number(payload.get(key))
        if raw is not None and minimum <= raw <= maximum:
            values[key] = raw

    for key in ("Aphaseoverload", "Bphaseoverload", "Cphaseoverload"):
        raw = payload.get(key)
        if isinstance(raw, bool):
            values[key] = raw
        elif isinstance(raw, int) and raw in {0, 1}:
            values[key] = bool(raw)

    integer_ranges = {
        "address": (0, 255),
        "transformerratio": (0, 300),
    }
    for key, (minimum, maximum) in integer_ranges.items():
        raw = payload.get(key)
        if isinstance(raw, int) and not isinstance(raw, bool) and minimum <= raw <= maximum:
            values[key] = raw

    result_states = {0: "success", 1: "failure", 2: "partial_success"}
    for key in ("modbusreadresult", "modbuswriteresult"):
        raw = payload.get(key)
        if isinstance(raw, int) and not isinstance(raw, bool) and raw in result_states:
            values[key] = result_states[raw]

    for key in ("devicename", "elec_param"):
        raw = payload.get(key)
        if isinstance(raw, str):
            text = raw.strip()
            if text and len(text) <= 1_024:
                values[key] = text
    return values


def _normalize_dlt645_electricity_meter_state(
    payload: dict[str, Any],
) -> dict[str, int | float | bool | str]:
    """Normalize the documented read-only DLT645 electricity-meter profile."""
    values: dict[str, int | float | bool | str] = {}
    scaled_fields = {
        "Combenergy": (0, 999_999_999, 100),
        "totalconsum": (0, 4_294_967_295, 100),
        "Reverenergy": (0, 999_999_999, 100),
        "Aphasevolt": (0, 65_535, 10),
        "Bphasevolt": (0, 65_535, 10),
        "Cphasevolt": (0, 65_535, 10),
        "Aphasecurrent": (-999_999, 999_999, 1_000),
        "Bphasecurrent": (-999_999, 999_999, 1_000),
        "Cphasecurrent": (-999_999, 999_999, 1_000),
        "power": (-2_147_483_648, 2_147_483_647, 10),
        "Aphasepower": (-2_147_483_648, 2_147_483_647, 10),
        "Bphasepower": (-2_147_483_648, 2_147_483_647, 10),
        "Cphasepower": (-2_147_483_648, 2_147_483_647, 10),
        "Combpowerfactor": (-9_999, 9_999, 1_000),
        "Apowerfactor": (-9_999, 9_999, 1_000),
        "Bpowerfactor": (-9_999, 9_999, 1_000),
        "Cpowerfactor": (-9_999, 9_999, 1_000),
        "Aphasehmccurrent": (0, 999_999, 1_000),
        "Bphasehmccurrent": (0, 999_999, 1_000),
        "Cphasehmccurrent": (0, 999_999, 1_000),
    }
    for key, (minimum, maximum, divisor) in scaled_fields.items():
        raw = _number(payload.get(key))
        if raw is not None and minimum <= raw <= maximum:
            values[key] = raw / divisor

    for key in ("Aphaseoverload", "Bphaseoverload", "Cphaseoverload"):
        raw = payload.get(key)
        if isinstance(raw, bool):
            values[key] = raw
        elif isinstance(raw, int) and raw in {0, 1}:
            values[key] = bool(raw)

    address = payload.get("address")
    if isinstance(address, int) and not isinstance(address, bool) and 0 <= address <= 255:
        values["address"] = address

    electrical_parameters = payload.get("elec_param")
    if isinstance(electrical_parameters, str):
        text = electrical_parameters.strip()
        if text and len(text) <= 1_024:
            values["elec_param"] = text
    return values


def _normalize_water_ac_panel_state(payload: dict[str, Any]) -> dict[str, int | float | bool]:
    """Normalize the reviewed RF water-cooled air-conditioner panel profile."""
    values: dict[str, int | float | bool] = {}
    power = payload.get(WATER_AC_PANEL_POWER_FIELD)
    if isinstance(power, bool):
        values[WATER_AC_PANEL_POWER_FIELD] = power
    elif isinstance(power, int) and power in {0, 1}:
        values[WATER_AC_PANEL_POWER_FIELD] = bool(power)

    fan = payload.get(WATER_AC_PANEL_FAN_FIELD)
    if isinstance(fan, int) and not isinstance(fan, bool) and 0 <= fan <= 3:
        values[WATER_AC_PANEL_FAN_FIELD] = fan

    mode = payload.get(WATER_AC_PANEL_MODE_FIELD)
    if isinstance(mode, int) and not isinstance(mode, bool) and mode in {0, 1, 3}:
        values[WATER_AC_PANEL_MODE_FIELD] = mode

    target_temperature = payload.get(WATER_AC_PANEL_TARGET_TEMPERATURE_FIELD)
    if (
        isinstance(target_temperature, int)
        and not isinstance(target_temperature, bool)
        and 5 <= target_temperature <= 35
    ):
        values[WATER_AC_PANEL_TARGET_TEMPERATURE_FIELD] = target_temperature

    current_temperature = _number(payload.get(WATER_AC_PANEL_CURRENT_TEMPERATURE_FIELD))
    if current_temperature is not None and -10 <= current_temperature <= 100:
        values[WATER_AC_PANEL_CURRENT_TEMPERATURE_FIELD] = current_temperature
    return values


def _normalize_eac1_state(payload: dict[str, Any]) -> dict[str, int | float | bool | str]:
    """Normalize the reviewed 433 MHz eAC1 air-conditioner panel profile."""
    values: dict[str, int | float | bool | str] = {}
    for key in (EAC1_POWER_FIELD, EAC1_KEY_LOCK_FIELD):
        raw = payload.get(key)
        if isinstance(raw, bool):
            values[key] = raw
        elif isinstance(raw, int) and raw in {0, 1}:
            values[key] = bool(raw)

    fan = payload.get(EAC1_FAN_FIELD)
    if isinstance(fan, int) and not isinstance(fan, bool) and 0 <= fan <= 3:
        values[EAC1_FAN_FIELD] = fan

    mode = payload.get(EAC1_MODE_FIELD)
    if isinstance(mode, int) and not isinstance(mode, bool) and mode in {0, 1, 3}:
        values[EAC1_MODE_FIELD] = mode

    target_temperature = payload.get(EAC1_TARGET_TEMPERATURE_FIELD)
    if (
        isinstance(target_temperature, int)
        and not isinstance(target_temperature, bool)
        and 16 <= target_temperature <= 30
    ):
        values[EAC1_TARGET_TEMPERATURE_FIELD] = target_temperature

    current_temperature = _number(payload.get(EAC1_CURRENT_TEMPERATURE_FIELD))
    if current_temperature is not None and -10 <= current_temperature <= 100:
        values[EAC1_CURRENT_TEMPERATURE_FIELD] = current_temperature

    humidity = _number(payload.get(EAC1_HUMIDITY_FIELD))
    if humidity is not None and 0 <= humidity <= 100:
        values[EAC1_HUMIDITY_FIELD] = humidity

    device_type = payload.get(EAC1_DEVICE_TYPE_FIELD)
    if isinstance(device_type, int) and not isinstance(device_type, bool):
        if device_type == 0:
            values[EAC1_DEVICE_TYPE_FIELD] = "water_cooled"
        elif device_type == 1:
            values[EAC1_DEVICE_TYPE_FIELD] = "vrv"
    return values


def _normalize_esensor_2000_gen1_state(payload: dict[str, Any]) -> dict[str, int | float | bool]:
    """Normalize the reviewed eSensor-2000 first-generation profile."""
    values: dict[str, int | float | bool] = {}
    temperature = _number(payload.get("envtemp"))
    if temperature is not None and -400 <= temperature <= 1_000:
        values["temperature"] = temperature / 10
    humidity = _number(payload.get("envhumid"))
    if humidity is not None and 0 <= humidity <= 1_000:
        values["humidity"] = humidity / 10
    battery = _number(payload.get("battery"))
    if battery is not None and 0 <= battery <= 100:
        values["battery"] = round(battery)

    presence = payload.get("pir_detected")
    if isinstance(presence, bool):
        values["occupancy"] = presence
    elif isinstance(presence, int) and not isinstance(presence, bool) and presence in {0, 1}:
        values["occupancy"] = bool(presence)

    keypressed = payload.get("keypressed")
    if isinstance(keypressed, int) and not isinstance(keypressed, bool) and keypressed in {0, 1, 3}:
        values["keypressed"] = keypressed
    return values


def _normalize_esensor_2000_gen2_state(payload: dict[str, Any]) -> dict[str, int | float | bool]:
    """Normalize the reviewed eSensor-2000 second-generation profile."""
    values: dict[str, int | float | bool] = {}
    temperature = _number(payload.get("envtemp"))
    if temperature is not None and -400 <= temperature <= 12_500:
        values["temperature"] = temperature / 10
    humidity = _number(payload.get("envhumid"))
    if humidity is not None and 0 <= humidity <= 10_000:
        values["humidity"] = humidity / 100
    battery = _number(payload.get("battery"))
    if battery is not None and 0 <= battery <= 100:
        values["battery"] = round(battery)
    illuminance = _number(payload.get("envlux"))
    if illuminance is not None and 0 <= illuminance <= 65_535:
        values["illuminance"] = illuminance

    presence = payload.get("pir_detected")
    if isinstance(presence, bool):
        values["occupancy"] = presence
    elif isinstance(presence, int) and not isinstance(presence, bool) and presence in {0, 1}:
        values["occupancy"] = bool(presence)

    keypressed = payload.get("keypressed")
    if isinstance(keypressed, int) and not isinstance(keypressed, bool) and keypressed in {0, 1, 3, 4}:
        values["keypressed"] = keypressed
    return values


def _validate_state_identity(device: IbgSubDevice, payload: dict[str, Any]) -> None:
    """Ensure a status response belongs to the requested subdevice."""
    returned_did = payload.get("did")
    if returned_did is not None and returned_did != device.did:
        raise IbgProtocolError("subdevice status identity does not match request")
    returned_pid = payload.get("pid")
    if returned_pid is not None and (not isinstance(returned_pid, str) or returned_pid.lower() != device.pid.lower()):
        raise IbgProtocolError("subdevice status product identity does not match request")


def _parse_subdevice(value: object) -> IbgSubDevice:
    if not isinstance(value, dict):
        raise IbgProtocolError("gateway list entry must be an object")
    did = value.get("did")
    pid = value.get("pid")
    if not _is_hex_identifier(did) or not _is_hex_identifier(pid):
        raise IbgProtocolError("gateway list entry has invalid did or pid")
    name = value.get("name")
    if not isinstance(name, str) or not name.strip():
        name = f"iBG device {did[-8:]}"
    offline = value.get("offline", 1)
    if isinstance(offline, bool):
        online = not offline
    elif isinstance(offline, int):
        online = offline == 0
    else:
        online = False
    return IbgSubDevice(did=did.lower(), pid=pid.lower(), name=name.strip(), online=online)


def _is_hex_identifier(value: object) -> TypeGuard[str]:
    if not isinstance(value, str) or len(value) != 32:
        return False
    try:
        bytes.fromhex(value)
    except ValueError:
        return False
    return True


def _require_success(payload: dict[str, Any]) -> None:
    status = payload.get("status", 0)
    if isinstance(status, bool) or not isinstance(status, int):
        raise IbgProtocolError("gateway response has invalid status")
    if status != 0:
        raise IbgProtocolError(f"gateway command failed with status {status}")


def _number(value: object) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(float(value)):
        return None
    return value


def _random_sequence() -> int:
    return secrets.randbelow(0xFFFF) + 1


def _next_sequence(session: IbgSession) -> int:
    session.command_sequence = session.command_sequence % 0xFFFF + 1
    return session.command_sequence
