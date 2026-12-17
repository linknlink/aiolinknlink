"""Tests for the BLE-M3 mini remote protocol and client."""

from __future__ import annotations

import builtins
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import bleak
import bleak_retry_connector
import pytest
from bleak.backends.device import BLEDevice
from bleak.exc import BleakError

from aiolinknlink import (
    PID_BLE_MINI_REMOTE,
    MiniRemoteClient,
    MiniRemoteConnectionError,
    MiniRemoteDependencyError,
    MiniRemoteDevice,
    MiniRemoteKey,
    MiniRemoteKeyEvent,
    MiniRemoteProtocolError,
)
from aiolinknlink.protocol.ble_remote import (
    HID_REPORT_CHAR_UUID,
    HID_REPORT_REF_DESC_UUID,
    HID_SERVICE_UUID,
    MIN_KEY_DOWN,
    MIN_KEY_LEFT,
    MIN_KEY_OK,
    MIN_KEY_POWER,
    MIN_KEY_PRE_OK,
    MIN_KEY_RIGHT,
    MIN_KEY_UP,
    MINI_REMOTE_APPEARANCE,
    MINI_REMOTE_NAME,
    MINI_REMOTE_RAW_ADV,
    REPORT_ID_MOUSE_BUTTON,
    REPORT_ID_MOUSE_MOTION,
    MiniRemoteKeyDecoder,
    is_mini_remote_advertisement,
    matches_mini_remote_raw_adv,
    normalize_uuid,
    parse_report_reference,
)


@dataclass
class _FakeDescriptor:
    handle: int
    uuid: str
    value: bytes = b""


@dataclass
class _FakeCharacteristic:
    handle: int
    uuid: str
    properties: list[str]
    descriptors: list[_FakeDescriptor] = field(default_factory=list)


@dataclass
class _FakeService:
    uuid: str
    characteristics: list[_FakeCharacteristic] = field(default_factory=list)


class _FakeBleakClient:
    def __init__(
        self,
        services: list[_FakeService],
        *,
        fail_connect: Exception | None = None,
        fail_start_notify: Exception | None = None,
        disconnect_handler: Callable[[Any], None] | None = None,
    ) -> None:
        self.services = services
        self._fail_connect = fail_connect
        self._fail_start_notify = fail_start_notify
        self._disconnect_handler = disconnect_handler
        self.is_connected = False
        self.notifications: dict[int, Callable[[Any, bytearray], None]] = {}
        self.stopped_handles: list[int] = []
        self.read_char_handles: list[int] = []
        self.disconnect_calls = 0
        self._desc_values: dict[int, bytes] = {
            desc.handle: desc.value for svc in services for ch in svc.characteristics for desc in ch.descriptors
        }

    async def connect(self) -> bool:
        if self._fail_connect is not None:
            raise self._fail_connect
        self.is_connected = True
        return True

    async def disconnect(self) -> bool:
        self.disconnect_calls += 1
        self.is_connected = False
        return True

    async def read_gatt_char(self, char_specifier: _FakeCharacteristic) -> bytearray:
        self.read_char_handles.append(char_specifier.handle)
        return bytearray(b"\x05\x01")

    async def read_gatt_descriptor(self, handle: int) -> bytearray:
        return bytearray(self._desc_values[handle])

    async def start_notify(
        self,
        char_specifier: _FakeCharacteristic,
        callback: Callable[[Any, bytearray], None],
    ) -> None:
        if self._fail_start_notify is not None:
            raise self._fail_start_notify
        self.notifications[char_specifier.handle] = callback

    async def stop_notify(self, char_specifier: _FakeCharacteristic) -> None:
        self.stopped_handles.append(char_specifier.handle)

    def emit(self, handle: int, payload: bytes) -> None:
        self.notifications[handle](handle, bytearray(payload))

    def trigger_disconnect(self) -> None:
        self.is_connected = False
        if self._disconnect_handler is not None:
            self._disconnect_handler(self)


def _standard_m3_services() -> list[_FakeService]:
    return [
        _FakeService(
            uuid="0000180a-0000-1000-8000-00805f9b34fb",
            characteristics=[_FakeCharacteristic(0x0D, "00002a50-0000-1000-8000-00805f9b34fb", ["read"])],
        ),
        _FakeService(
            uuid=HID_SERVICE_UUID,
            characteristics=[
                # Non-notify characteristic
                _FakeCharacteristic(0x26, "00002a4b-0000-1000-8000-00805f9b34fb", ["read"]),
                # Report without 0x2908 descriptor
                _FakeCharacteristic(0x12, HID_REPORT_CHAR_UUID, ["notify"], descriptors=[]),
                # Report with malformed 0x2908 descriptor
                _FakeCharacteristic(
                    0x1A,
                    HID_REPORT_CHAR_UUID,
                    ["notify"],
                    descriptors=[_FakeDescriptor(0x1D, HID_REPORT_REF_DESC_UUID, b"\x03")],
                ),
                # Non-input Report Type (Output = 2)
                _FakeCharacteristic(
                    0x22,
                    HID_REPORT_CHAR_UUID,
                    ["read", "notify"],
                    descriptors=[_FakeDescriptor(0x25, HID_REPORT_REF_DESC_UUID, b"\x04\x02")],
                ),
                # Input Report ID 1 (keyboard, subscribed for HID compatibility but ignored by key decoder)
                _FakeCharacteristic(
                    0x11,
                    HID_REPORT_CHAR_UUID,
                    ["notify"],
                    descriptors=[_FakeDescriptor(0x13, HID_REPORT_REF_DESC_UUID, b"\x01\x01")],
                ),
                # Report ID 5 (motion)
                _FakeCharacteristic(
                    0x1E,
                    HID_REPORT_CHAR_UUID,
                    ["notify"],
                    descriptors=[_FakeDescriptor(0x21, HID_REPORT_REF_DESC_UUID, b"\x05\x01")],
                ),
                # Report ID 4 (mouse button)
                _FakeCharacteristic(
                    0x16,
                    HID_REPORT_CHAR_UUID,
                    ["notify"],
                    descriptors=[_FakeDescriptor(0x19, HID_REPORT_REF_DESC_UUID, b"\x04\x01")],
                ),
            ],
        ),
    ]


def test_advertisement_matching() -> None:
    """Validate BLE-M3 advertisement detection and UUID normalization."""
    assert normalize_uuid(" 1812 ") == HID_SERVICE_UUID
    assert normalize_uuid(HID_SERVICE_UUID.upper()) == HID_SERVICE_UUID

    assert is_mini_remote_advertisement(
        local_name=MINI_REMOTE_NAME,
        service_uuids=["1812"],
        appearance=MINI_REMOTE_APPEARANCE,
    )
    assert is_mini_remote_advertisement(local_name="BLE-M3")
    assert not is_mini_remote_advertisement(local_name="BLE-M2", service_uuids=[HID_SERVICE_UUID])
    assert not is_mini_remote_advertisement(
        local_name="BLE-M3",
        service_uuids=[HID_SERVICE_UUID],
        appearance=0x03C0,
    )
    assert not is_mini_remote_advertisement(
        local_name="BLE-M3",
        service_uuids=["180f"],
    )

    assert matches_mini_remote_raw_adv(MINI_REMOTE_RAW_ADV)
    assert not matches_mini_remote_raw_adv(MINI_REMOTE_RAW_ADV[:-1])


def test_parse_report_reference() -> None:
    """Validate 0x2908 Report Reference parsing."""
    assert parse_report_reference(b"\x05\x01") == (5, 1)
    with pytest.raises(ValueError, match="expected 2-byte HID Report Reference"):
        parse_report_reference(b"\x05")


def test_decoder_direct_keys_and_invalid_lengths() -> None:
    """Decode direct motion keys and ignore unsupported payload sizes."""
    decoder = MiniRemoteKeyDecoder()
    assert decoder.decode(b"") is None
    assert decoder.decode(b"\x01") is None
    assert decoder.decode(b"\x01\x02\x03\x04\x05") is None

    assert decoder.decode(MIN_KEY_UP.to_bytes(3, "little"), report_id=REPORT_ID_MOUSE_MOTION) is MiniRemoteKey.UP
    assert decoder.decode(MIN_KEY_DOWN.to_bytes(3, "little"), report_id=REPORT_ID_MOUSE_MOTION) is MiniRemoteKey.DOWN
    assert decoder.decode(MIN_KEY_LEFT.to_bytes(3, "little"), report_id=REPORT_ID_MOUSE_MOTION) is MiniRemoteKey.LEFT
    assert decoder.decode(MIN_KEY_RIGHT.to_bytes(3, "little"), report_id=REPORT_ID_MOUSE_MOTION) is MiniRemoteKey.RIGHT
    assert decoder.decode(MIN_KEY_POWER.to_bytes(3, "little"), report_id=REPORT_ID_MOUSE_MOTION) is MiniRemoteKey.POWER
    assert decoder.decode(MIN_KEY_UP.to_bytes(4, "little"), report_id=REPORT_ID_MOUSE_MOTION) is MiniRemoteKey.UP
    assert decoder.decode(MIN_KEY_UP.to_bytes(3, "little"), report_id=REPORT_ID_MOUSE_BUTTON) is None


def test_decoder_ok_sequence_and_real_capture_replay() -> None:
    """Replay real BLE-M3 notification sequences for all 6 keys without false OK triggers."""
    decoder = MiniRemoteKeyDecoder()
    captured: list[tuple[int, bytes]] = [
        # Wakeup sequence (must not emit OK)
        (5, bytes.fromhex("01f87f")),
        (5, bytes.fromhex("a030e8")),
        (4, bytes.fromhex("000000")),
        (4, bytes.fromhex("000000")),
        # POWER
        (5, bytes.fromhex("01f87f")),
        (5, bytes.fromhex("0a10fe")),
        (4, bytes.fromhex("010000")),
        (4, bytes.fromhex("000000")),
        # UP
        (5, bytes.fromhex("011880")),
        (5, bytes.fromhex("3c000f")),
        (4, bytes.fromhex("010000")),
        (5, bytes.fromhex("023000")),
        (5, bytes.fromhex("000005")),
        (4, bytes.fromhex("000000")),
        # DOWN
        (5, bytes.fromhex("01f87f")),
        (5, bytes.fromhex("a030e8")),
        (4, bytes.fromhex("000000")),
        (5, bytes.fromhex("01f87f")),
        (5, bytes.fromhex("3c40ec")),
        (4, bytes.fromhex("010000")),
        (4, bytes.fromhex("000000")),
        # LEFT
        (5, bytes.fromhex("011880")),
        (5, bytes.fromhex("288011")),
        (4, bytes.fromhex("010000")),
        (4, bytes.fromhex("000000")),
        # RIGHT
        (5, bytes.fromhex("ff1780")),
        (5, bytes.fromhex("ae8f11")),
        (4, bytes.fromhex("010000")),
        (4, bytes.fromhex("000000")),
        # OK
        (5, bytes.fromhex("01f87f")),
        (5, bytes.fromhex("a030e8")),
        (4, bytes.fromhex("010000")),
        (4, bytes.fromhex("010000")),  # repeated click without PRE_OK must not re-trigger
        (4, bytes.fromhex("000000")),
    ]
    decoded = [
        key for report_id, payload in captured if (key := decoder.decode(payload, report_id=report_id)) is not None
    ]
    assert decoded == [
        MiniRemoteKey.POWER,
        MiniRemoteKey.UP,
        MiniRemoteKey.DOWN,
        MiniRemoteKey.LEFT,
        MiniRemoteKey.RIGHT,
        MiniRemoteKey.OK,
    ]

    # Reset clears pending PRE_OK
    assert decoder.decode(MIN_KEY_PRE_OK.to_bytes(3, "little"), report_id=REPORT_ID_MOUSE_MOTION) is None
    decoder.reset()
    assert decoder.decode(MIN_KEY_OK.to_bytes(3, "little"), report_id=REPORT_ID_MOUSE_BUTTON) is None
    assert decoder.decode(MIN_KEY_PRE_OK.to_bytes(3, "little")) is None
    assert decoder.decode(MIN_KEY_OK.to_bytes(3, "little"), report_id=REPORT_ID_MOUSE_MOTION) is None


async def test_discover_and_find_device(monkeypatch: pytest.MonkeyPatch) -> None:
    """Discover filters BLE-M3 devices and deduplicates by address."""
    dev_m3 = BLEDevice("2A:07:98:00:10:1E", "BLE-M3", {})
    dev_m3_dup = BLEDevice("2a:07:98:00:10:1e", "BLE-M3", {})
    dev_other = BLEDevice("AA:BB:CC:DD:EE:FF", "Other", {})
    adv_m3 = SimpleNamespace(local_name="BLE-M3", service_uuids=[HID_SERVICE_UUID], rssi=-46)
    adv_other = SimpleNamespace(local_name="Other", service_uuids=[HID_SERVICE_UUID], rssi=-70)

    monkeypatch.setattr(
        bleak.BleakScanner,
        "discover",
        AsyncMock(
            return_value={
                "1": (dev_m3, adv_m3),
                "2": (dev_m3_dup, adv_m3),
                "3": (dev_other, adv_other),
            }
        ),
    )
    monkeypatch.setattr(
        bleak.BleakScanner,
        "find_device_by_address",
        AsyncMock(return_value=dev_m3),
    )

    client = MiniRemoteClient()
    devices = await client.discover(timeout=2.0)
    assert devices == [
        MiniRemoteDevice(
            address="2A:07:98:00:10:1E",
            name="BLE-M3",
            rssi=-46,
            model="BLE-M3",
            pid=PID_BLE_MINI_REMOTE,
        )
    ]
    assert await client.find_device("2A:07:98:00:10:1E", timeout=2.0) is dev_m3

    with pytest.raises(ValueError, match="timeout"):
        await client.discover(timeout=0)
    with pytest.raises(ValueError, match="timeout"):
        await client.find_device("2A:07:98:00:10:1E", timeout=-1)


async def test_connect_and_receive_events() -> None:
    """Connect via client_factory, subscribe to reports 4 & 5, and emit key events."""
    fake_client = _FakeBleakClient(_standard_m3_services())
    received: list[MiniRemoteKeyEvent] = []
    disconnected = False

    async def _factory(
        device: BLEDevice,
        disconnect_cb: Callable[[Any], None],
        timeout: float,
        pair: bool,
    ) -> _FakeBleakClient:
        assert device.address == "2A:07:98:00:10:1E"
        assert timeout == 5.0
        assert pair is False
        fake_client._disconnect_handler = disconnect_cb
        await fake_client.connect()
        return fake_client

    def _on_key(event: MiniRemoteKeyEvent) -> None:
        received.append(event)
        if event.key is MiniRemoteKey.POWER:
            raise RuntimeError("boom")

    def _on_disconnect() -> None:
        nonlocal disconnected
        disconnected = True
        raise RuntimeError("disconnect boom")

    ble_device = BLEDevice("2A:07:98:00:10:1E", "BLE-M3", {})
    client = MiniRemoteClient(client_factory=_factory)

    async with await client.connect(
        ble_device,
        callback=_on_key,
        disconnected_callback=_on_disconnect,
        timeout=5.0,
    ) as conn:
        assert conn.address == "2A:07:98:00:10:1E"
        assert conn.is_connected is True
        assert conn.subscribed_report_ids == (1, 4, 5)
        assert fake_client.read_char_handles == [0x26]

        fake_client.emit(0x11, b"\x00\x00\x00")
        fake_client.emit(0x1E, MIN_KEY_UP.to_bytes(3, "little"))
        fake_client.emit(0x1E, MIN_KEY_PRE_OK.to_bytes(3, "little"))
        fake_client.emit(0x16, MIN_KEY_OK.to_bytes(3, "little"))
        fake_client.emit(0x1E, MIN_KEY_POWER.to_bytes(3, "little"))

    assert [event.key for event in received] == [
        MiniRemoteKey.UP,
        MiniRemoteKey.OK,
        MiniRemoteKey.POWER,
    ]
    assert received[0].report_id == REPORT_ID_MOUSE_MOTION
    assert received[1].report_id == REPORT_ID_MOUSE_BUTTON
    assert fake_client.stopped_handles == [0x11, 0x16, 0x1E]
    assert fake_client.disconnect_calls == 1

    # Simulate disconnect callback handling and redundant disconnect()
    fake_client.trigger_disconnect()
    assert disconnected is True
    await conn.disconnect()
    assert fake_client.disconnect_calls == 1


async def test_connect_by_address_and_connection_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Resolve string addresses and exercise retry-connector and direct BleakClient paths."""
    ble_device = BLEDevice("2A:07:98:00:10:1E", "BLE-M3", {})
    fake_client = _FakeBleakClient(_standard_m3_services())

    monkeypatch.setattr(
        bleak.BleakScanner,
        "find_device_by_address",
        AsyncMock(return_value=None),
    )
    with pytest.raises(MiniRemoteConnectionError, match="not found"):
        await MiniRemoteClient().connect("2A:07:98:00:10:1E", callback=lambda _e: None)

    with pytest.raises(ValueError, match="timeout"):
        await MiniRemoteClient().connect(ble_device, callback=lambda _e: None, timeout=0)

    # use_retry_connector=True
    monkeypatch.setattr(
        bleak.BleakScanner,
        "find_device_by_address",
        AsyncMock(return_value=ble_device),
    )

    async def _fake_establish(_cls: Any, _dev: BLEDevice, _name: str, **_kwargs: Any) -> _FakeBleakClient:
        await fake_client.connect()
        return fake_client

    monkeypatch.setattr(bleak_retry_connector, "establish_connection", _fake_establish)
    conn = await MiniRemoteClient().connect("2A:07:98:00:10:1E", callback=lambda _e: None)
    assert conn.is_connected is True
    await conn.disconnect()

    # use_retry_connector=False
    fake_direct = _FakeBleakClient(_standard_m3_services())
    monkeypatch.setattr(bleak, "BleakClient", lambda *_a, **_kw: fake_direct)
    conn2 = await MiniRemoteClient().connect(
        ble_device,
        callback=lambda _e: None,
        use_retry_connector=False,
    )
    assert conn2.is_connected is True
    await conn2.disconnect()


async def test_connect_error_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    """Handle missing HID characteristics and bleak connection/notify failures cleanly."""
    ble_device = BLEDevice("2A:07:98:00:10:1E", "BLE-M3", {})

    # Missing 0x1812 HID service
    no_hid_client = _FakeBleakClient([_FakeService("0000180a-0000-1000-8000-00805f9b34fb")])

    async def _no_hid_factory(*_args: Any) -> _FakeBleakClient:
        await no_hid_client.connect()
        return no_hid_client

    with pytest.raises(MiniRemoteProtocolError, match="0x1812"):
        await MiniRemoteClient(client_factory=_no_hid_factory).connect(ble_device, callback=lambda _e: None)
    assert no_hid_client.disconnect_calls == 1

    # BleakError during connect
    async def _fail_connect_factory(*_args: Any) -> _FakeBleakClient:
        raise BleakError("connect failed")

    with pytest.raises(MiniRemoteConnectionError, match="Failed to connect"):
        await MiniRemoteClient(client_factory=_fail_connect_factory).connect(ble_device, callback=lambda _e: None)

    # BleakError during start_notify
    notify_fail_client = _FakeBleakClient(
        _standard_m3_services(),
        fail_start_notify=BleakError("notify failed"),
    )

    async def _notify_fail_factory(*_args: Any) -> _FakeBleakClient:
        await notify_fail_client.connect()
        return notify_fail_client

    with pytest.raises(MiniRemoteConnectionError, match="Failed to subscribe"):
        await MiniRemoteClient(client_factory=_notify_fail_factory).connect(ble_device, callback=lambda _e: None)
    assert notify_fail_client.disconnect_calls == 1


async def test_missing_optional_ble_dependencies(monkeypatch: pytest.MonkeyPatch) -> None:
    """Raise MiniRemoteDependencyError when optional bleak packages are absent."""
    real_import = builtins.__import__

    def _blocked_import(
        name: str,
        globals: dict[str, Any] | None = None,
        locals: dict[str, Any] | None = None,
        fromlist: tuple[str, ...] = (),
        level: int = 0,
    ) -> Any:
        if name in {"bleak", "bleak_retry_connector"}:
            raise ImportError(f"blocked {name}")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.delitem(sys.modules, "bleak", raising=False)
    monkeypatch.delitem(sys.modules, "bleak_retry_connector", raising=False)
    monkeypatch.setattr(builtins, "__import__", _blocked_import)

    with pytest.raises(MiniRemoteDependencyError, match="bleak is required"):
        await MiniRemoteClient().discover()

    ble_device = BLEDevice("2A:07:98:00:10:1E", "BLE-M3", {})
    with pytest.raises(MiniRemoteDependencyError, match="bleak-retry-connector"):
        # Bypass _import_bleak to hit _import_bleak_retry_connector directly
        await MiniRemoteClient()._open_ble_client(
            ble_device,
            lambda _c: None,
            timeout=5.0,
            pair=False,
            use_retry_connector=True,
            bleak_mod=SimpleNamespace(BleakClient=object),
        )
