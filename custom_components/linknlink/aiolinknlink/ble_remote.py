"""Direct BLE GATT client for LinknLink BLE-M3 mini remotes."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterable
from contextlib import suppress
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Protocol, TypeAlias

from .models import PID_BLE_MINI_REMOTE, MiniRemoteDevice, MiniRemoteKeyEvent
from .protocol.ble_remote import (
    HID_REPORT_CHAR_UUID,
    HID_REPORT_REF_DESC_UUID,
    HID_REPORT_TYPE_INPUT,
    HID_SERVICE_UUID,
    MINI_REMOTE_NAME,
    TARGET_INPUT_REPORT_IDS,
    MiniRemoteKeyDecoder,
    is_mini_remote_advertisement,
    normalize_uuid,
    parse_report_reference,
)

if TYPE_CHECKING:
    from bleak.backends.device import BLEDevice  # type: ignore[import-not-found]
else:
    BLEDevice = Any

_LOGGER = logging.getLogger(__name__)

DEFAULT_DISCOVERY_TIMEOUT = 5.0
DEFAULT_CONNECT_TIMEOUT = 15.0
HID_REPORT_MAP_CHAR_UUID = "00002a4b-0000-1000-8000-00805f9b34fb"

KeyEventCallback: TypeAlias = Callable[[MiniRemoteKeyEvent], None]
NotifyCallback: TypeAlias = Callable[[Any, bytearray], None]


class MiniRemoteError(Exception):
    """Base BLE-M3 mini remote error."""


class MiniRemoteDependencyError(MiniRemoteError):
    """Optional BLE dependencies are not installed."""


class MiniRemoteConnectionError(MiniRemoteError):
    """BLE-M3 mini remote could not be reached or subscribed."""


class MiniRemoteProtocolError(MiniRemoteError):
    """BLE-M3 device did not expose expected HID GATT characteristics."""


class GATTDescriptorLike(Protocol):
    """Minimal GATT descriptor interface required by MiniRemoteClient."""

    @property
    def handle(self) -> int:
        """Return descriptor attribute handle."""

    @property
    def uuid(self) -> str:
        """Return descriptor UUID string."""


class GATTCharacteristicLike(Protocol):
    """Minimal GATT characteristic interface required by MiniRemoteClient."""

    @property
    def handle(self) -> int:
        """Return characteristic attribute handle."""

    @property
    def uuid(self) -> str:
        """Return characteristic UUID string."""

    @property
    def properties(self) -> Iterable[str]:
        """Return supported GATT property names."""

    @property
    def descriptors(self) -> Iterable[GATTDescriptorLike]:
        """Return descriptors attached to this characteristic."""


class GATTServiceLike(Protocol):
    """Minimal GATT service interface required by MiniRemoteClient."""

    @property
    def uuid(self) -> str:
        """Return service UUID string."""

    @property
    def characteristics(self) -> Iterable[GATTCharacteristicLike]:
        """Return characteristics exposed by this service."""


class BleakClientLike(Protocol):
    """Minimal BleakClient interface used by MiniRemoteClient."""

    @property
    def is_connected(self) -> bool:
        """Return True while connected to the remote."""

    @property
    def services(self) -> Iterable[GATTServiceLike]:
        """Return discovered GATT services."""

    async def connect(self) -> bool:
        """Establish the BLE connection."""

    async def disconnect(self) -> bool:
        """Close the BLE connection."""

    async def read_gatt_descriptor(self, handle: int) -> bytearray:
        """Read a GATT descriptor value by handle."""

    async def start_notify(self, char_specifier: Any, callback: NotifyCallback) -> None:
        """Subscribe to GATT notifications on a characteristic."""

    async def stop_notify(self, char_specifier: Any) -> None:
        """Unsubscribe from GATT notifications on a characteristic."""


ClientFactory: TypeAlias = Callable[
    ["BLEDevice", Callable[[Any], None], float, bool],
    Awaitable[BleakClientLike],
]


class MiniRemoteConnection:
    """Active BLE GATT notification connection to a BLE-M3 mini remote."""

    def __init__(
        self,
        address: str,
        client: BleakClientLike,
        report_chars: list[tuple[int, GATTCharacteristicLike]],
        decoder: MiniRemoteKeyDecoder,
    ) -> None:
        self._address = address
        self._client = client
        self._report_chars = report_chars
        self._decoder = decoder

    @property
    def address(self) -> str:
        """Return the remote Bluetooth MAC address."""
        return self._address

    @property
    def is_connected(self) -> bool:
        """Return True while the underlying BLE link is active."""
        return self._client.is_connected

    @property
    def subscribed_report_ids(self) -> tuple[int, ...]:
        """Return the HID Input Report IDs currently subscribed."""
        return tuple(report_id for report_id, _ in self._report_chars)

    async def disconnect(self) -> None:
        """Stop HID notifications and disconnect from the remote."""
        self._decoder.reset()
        if self._client.is_connected:
            for _, char in self._report_chars:
                with suppress(Exception):
                    await self._client.stop_notify(char)
            with suppress(Exception):
                await self._client.disconnect()

    async def __aenter__(self) -> MiniRemoteConnection:
        """Enter the async context manager."""
        return self

    async def __aexit__(self, *args: object) -> None:
        """Disconnect when exiting the async context manager."""
        await self.disconnect()


class MiniRemoteClient:
    """Asynchronous client for discovering and subscribing to BLE-M3 remotes."""

    def __init__(
        self,
        *,
        discovery_timeout: float = DEFAULT_DISCOVERY_TIMEOUT,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
        client_factory: ClientFactory | None = None,
    ) -> None:
        self.discovery_timeout = discovery_timeout
        self.connect_timeout = connect_timeout
        self._client_factory = client_factory

    async def discover(self, *, timeout: float | None = None) -> list[MiniRemoteDevice]:
        """Scan for nearby advertising BLE-M3 mini remotes."""
        bleak_mod = _import_bleak()
        scan_timeout = self.discovery_timeout if timeout is None else timeout
        if scan_timeout <= 0:
            raise ValueError("timeout must be greater than zero")

        discovered = await bleak_mod.BleakScanner.discover(timeout=scan_timeout, return_adv=True)
        devices: list[MiniRemoteDevice] = []
        seen: set[str] = set()
        for ble_device, adv_data in discovered.values():
            local_name = adv_data.local_name or ble_device.name
            if not is_mini_remote_advertisement(
                local_name=local_name,
                service_uuids=adv_data.service_uuids,
            ):
                continue
            key = ble_device.address.lower()
            if key in seen:
                continue
            seen.add(key)
            devices.append(
                MiniRemoteDevice(
                    address=ble_device.address,
                    name=local_name or MINI_REMOTE_NAME,
                    rssi=adv_data.rssi,
                    model=MINI_REMOTE_NAME,
                    pid=PID_BLE_MINI_REMOTE,
                )
            )
        return devices

    async def find_device(self, address: str, *, timeout: float | None = None) -> BLEDevice | None:
        """Find a specific BLE-M3 device by Bluetooth address."""
        bleak_mod = _import_bleak()
        scan_timeout = self.discovery_timeout if timeout is None else timeout
        if scan_timeout <= 0:
            raise ValueError("timeout must be greater than zero")
        device: BLEDevice | None = await bleak_mod.BleakScanner.find_device_by_address(
            address,
            timeout=scan_timeout,
        )
        return device

    async def connect(
        self,
        target: BLEDevice | str,
        *,
        callback: KeyEventCallback,
        disconnected_callback: Callable[[], None] | None = None,
        pair: bool = False,
        timeout: float | None = None,
        use_retry_connector: bool = True,
    ) -> MiniRemoteConnection:
        """Connect to a BLE-M3 remote and subscribe to its HID key reports."""
        bleak_mod = _import_bleak()
        connect_timeout = self.connect_timeout if timeout is None else timeout
        if connect_timeout <= 0:
            raise ValueError("timeout must be greater than zero")

        if isinstance(target, str):
            resolved = await self.find_device(target, timeout=connect_timeout)
            if resolved is None:
                raise MiniRemoteConnectionError(f"BLE-M3 device not found at {target}")
            ble_device = resolved
        else:
            ble_device = target

        decoder = MiniRemoteKeyDecoder()

        def _handle_disconnect(_client: Any) -> None:
            decoder.reset()
            if disconnected_callback is not None:
                try:
                    disconnected_callback()
                except Exception:  # noqa: BLE001
                    _LOGGER.exception("Unhandled BLE-M3 disconnected callback error")

        try:
            ble_client = await self._open_ble_client(
                ble_device,
                _handle_disconnect,
                timeout=connect_timeout,
                pair=pair,
                use_retry_connector=use_retry_connector,
                bleak_mod=bleak_mod,
            )
        except MiniRemoteError:
            raise
        except (bleak_mod.BleakError, OSError, TimeoutError) as err:
            raise MiniRemoteConnectionError(f"Failed to connect to BLE-M3 {ble_device.address}: {err}") from err

        try:
            await _prime_hid_service(ble_client)
            report_chars = await _discover_target_report_characteristics(ble_client)
            if not any(report_id in TARGET_INPUT_REPORT_IDS for report_id, _ in report_chars):
                raise MiniRemoteProtocolError(
                    "BLE-M3 HID Input Report characteristics (0x2A4D Report IDs 4/5) not found; "
                    "ensure BlueZ input/hog plugin is not hiding service 0x1812"
                )
            for report_id, char in report_chars:
                await ble_client.start_notify(
                    char,
                    _make_notify_handler(
                        address=ble_device.address,
                        report_id=report_id,
                        decoder=decoder,
                        callback=callback,
                    ),
                )
        except MiniRemoteError:
            await _safe_disconnect(ble_client)
            raise
        except (bleak_mod.BleakError, OSError, TimeoutError, ValueError) as err:
            await _safe_disconnect(ble_client)
            raise MiniRemoteConnectionError(
                f"Failed to subscribe to BLE-M3 {ble_device.address} notifications: {err}"
            ) from err

        return MiniRemoteConnection(ble_device.address, ble_client, report_chars, decoder)

    async def _open_ble_client(
        self,
        ble_device: BLEDevice,
        disconnect_handler: Callable[[Any], None],
        *,
        timeout: float,
        pair: bool,
        use_retry_connector: bool,
        bleak_mod: Any,
    ) -> BleakClientLike:
        if self._client_factory is not None:
            return await self._client_factory(ble_device, disconnect_handler, timeout, pair)
        if use_retry_connector:
            retry_mod = _import_bleak_retry_connector()
            client: BleakClientLike = await retry_mod.establish_connection(
                bleak_mod.BleakClient,
                ble_device,
                ble_device.name or MINI_REMOTE_NAME,
                disconnected_callback=disconnect_handler,
                pair=pair,
                timeout=timeout,
            )
            return client
        raw_client: BleakClientLike = bleak_mod.BleakClient(
            ble_device,
            disconnected_callback=disconnect_handler,
            timeout=timeout,
            pair=pair,
        )
        await raw_client.connect()
        return raw_client


def _make_notify_handler(
    *,
    address: str,
    report_id: int,
    decoder: MiniRemoteKeyDecoder,
    callback: KeyEventCallback,
) -> NotifyCallback:
    def _on_notify(_sender: Any, data: bytearray) -> None:
        raw = bytes(data)
        if report_id not in TARGET_INPUT_REPORT_IDS:
            return
        key = decoder.decode(raw, report_id=report_id)
        if key is None:
            return
        event = MiniRemoteKeyEvent(
            address=address,
            key=key,
            raw_value=int.from_bytes(raw, "little"),
            report_id=report_id,
            received_at=datetime.now(UTC),
        )
        try:
            callback(event)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Unhandled BLE-M3 key event callback error")

    return _on_notify


async def _discover_target_report_characteristics(
    client: BleakClientLike,
) -> list[tuple[int, GATTCharacteristicLike]]:
    found: list[tuple[int, GATTCharacteristicLike]] = []
    for service in client.services:
        if normalize_uuid(service.uuid) != HID_SERVICE_UUID:
            continue
        for char in service.characteristics:
            if normalize_uuid(char.uuid) != HID_REPORT_CHAR_UUID:
                continue
            if "notify" not in {prop.lower() for prop in char.properties}:
                continue
            report_id = await _read_input_report_id(client, char)
            if report_id is not None:
                found.append((report_id, char))
    found.sort(key=lambda item: item[0])
    return found


async def _read_input_report_id(
    client: BleakClientLike,
    char: GATTCharacteristicLike,
) -> int | None:
    for descriptor in char.descriptors:
        if normalize_uuid(descriptor.uuid) != HID_REPORT_REF_DESC_UUID:
            continue
        raw = bytes(await client.read_gatt_descriptor(descriptor.handle))
        try:
            report_id, report_type = parse_report_reference(raw)
        except ValueError:
            return None
        if report_type == HID_REPORT_TYPE_INPUT:
            return report_id
        return None
    return None


async def _prime_hid_service(client: BleakClientLike) -> None:
    """Read HID Report Map (0x2A4B) before subscribing so encryption/HID state initializes."""
    read_char = getattr(client, "read_gatt_char", None)
    if read_char is None:
        return
    for service in client.services:
        if normalize_uuid(service.uuid) != HID_SERVICE_UUID:
            continue
        for char in service.characteristics:
            if normalize_uuid(char.uuid) == HID_REPORT_MAP_CHAR_UUID:
                with suppress(Exception):
                    await read_char(char)
                return


async def _safe_disconnect(client: BleakClientLike) -> None:
    if client.is_connected:
        with suppress(Exception):
            await client.disconnect()


def _import_bleak() -> Any:
    try:
        import bleak  # type: ignore[import-not-found]
    except ImportError as err:
        raise MiniRemoteDependencyError("bleak is required for BLE-M3 support; install aiolinknlink[ble]") from err
    return bleak


def _import_bleak_retry_connector() -> Any:
    try:
        import bleak_retry_connector  # type: ignore[import-not-found]
    except ImportError as err:
        raise MiniRemoteDependencyError(
            "bleak-retry-connector is required for retry connections; install aiolinknlink[ble]"
        ) from err
    return bleak_retry_connector
