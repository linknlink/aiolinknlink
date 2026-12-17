"""Bluetooth coordinator for LinknLink BLE-M3 mini remotes."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothCallbackMatcher,
    BluetoothChange,
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from aiolinknlink import (
    MiniRemoteClient,
    MiniRemoteConnection,
    MiniRemoteError,
    MiniRemoteKeyEvent,
)

if TYPE_CHECKING:
    from bleak.backends.device import BLEDevice

_LOGGER = logging.getLogger(__name__)
_INITIAL_FRESH_ADV_MAX_AGE_SECONDS = 30.0
_CONNECT_TIMEOUT_SECONDS = 10.0
_CONNECT_FAILURE_COOLDOWN_SECONDS = 3.0
_DUPLICATE_KEY_DEBOUNCE_SECONDS = 0.08


@dataclass(frozen=True, slots=True)
class MiniRemoteData:
    """Latest runtime state of one BLE-M3 mini remote."""

    connected: bool = False
    rssi: int | None = None
    event_count: int = 0
    last_event: MiniRemoteKeyEvent | None = None


class MiniRemoteCoordinator(DataUpdateCoordinator[MiniRemoteData]):
    """Manage BLE connection and key event streaming for one BLE-M3 remote."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        address: str,
        device_name: str,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"LinknLink BLE-M3 {address}",
            update_interval=None,
        )
        self.address = address
        self.device_name = device_name
        self.client = MiniRemoteClient(connect_timeout=_CONNECT_TIMEOUT_SECONDS)
        self.data = MiniRemoteData()
        self._connection: MiniRemoteConnection | None = None
        self._connect_lock = asyncio.Lock()
        self._connect_task: asyncio.Task[None] | None = None
        self._cancel_bt_callback: Callable[[], None] | None = None
        self._cancel_adv_callback: Callable[[], None] | None = None
        self._last_key_signature: tuple[str, int] | None = None
        self._last_key_at: float = 0.0
        self._last_connect_failure_at: float = 0.0
        self._connect_failure_logged = False
        self._stopped = False

    async def _async_update_data(self) -> MiniRemoteData:
        """Return the latest event-driven BLE-M3 state."""
        return self.data

    async def async_start(self) -> None:
        """Register Bluetooth wakeup listeners and connect if freshly seen."""
        self._stopped = False
        # Keep an active scan request registered while listening for sleeping remotes.
        self._cancel_bt_callback = bluetooth.async_register_callback(
            self.hass,
            self._handle_bluetooth_change,
            BluetoothCallbackMatcher(address=self.address, connectable=True),
            BluetoothScanningMode.ACTIVE,
        )
        # Fires on every advertisement even when payload/RSSI did not change.
        self._cancel_adv_callback = bluetooth.async_register_advertisement_callback(
            self.hass,
            self._handle_advertisement,
            self.address,
        )
        last_info = bluetooth.async_last_service_info(
            self.hass,
            self.address,
            connectable=True,
        )
        if (
            last_info is not None
            and last_info.rssi != -127
            and (time.monotonic() - last_info.time) <= _INITIAL_FRESH_ADV_MAX_AGE_SECONDS
        ):
            self._handle_advertisement(last_info)

    @callback
    def _handle_bluetooth_change(
        self,
        service_info: BluetoothServiceInfoBleak,
        change: BluetoothChange,
    ) -> None:
        """Forward active-scanner change events to the advertisement handler."""
        del change
        self._handle_advertisement(service_info)

    @callback
    def _handle_advertisement(self, service_info: BluetoothServiceInfoBleak) -> None:
        """Handle BLE-M3 wakeup advertisements and maintain GATT subscription."""
        if self._stopped or not service_info.connectable or service_info.rssi == -127:
            return
        if self.data.rssi != service_info.rssi:
            self.async_set_updated_data(replace(self.data, rssi=service_info.rssi))
        if self._connection is None or not self._connection.is_connected:
            _LOGGER.debug(
                "BLE-M3 %s wakeup advertisement via %s (rssi=%s)",
                self.address,
                service_info.source,
                service_info.rssi,
            )
            self._schedule_connect(service_info.device)

    def _schedule_connect(self, ble_device: BLEDevice) -> None:
        """Schedule a single background connection attempt when needed."""
        if self._stopped or self.config_entry is None:
            return
        if self._connect_task is not None and not self._connect_task.done():
            return
        if (
            self._last_connect_failure_at
            and (time.monotonic() - self._last_connect_failure_at) < _CONNECT_FAILURE_COOLDOWN_SECONDS
        ):
            return
        self._connect_task = self.config_entry.async_create_background_task(
            self.hass,
            self._async_connect(ble_device),
            f"linknlink_ble_m3_connect_{self.address}",
        )

    async def _async_connect(self, ble_device: BLEDevice) -> None:
        """Connect to BLE-M3 and subscribe to HID key notifications."""
        async with self._connect_lock:
            if self._stopped:
                return
            if self._connection is not None and self._connection.is_connected:
                return
            try:
                connection = await self.client.connect(
                    ble_device,
                    callback=self._handle_key_event,
                    disconnected_callback=self._handle_disconnect,
                    pair=False,
                    timeout=_CONNECT_TIMEOUT_SECONDS,
                    use_retry_connector=True,
                )
            except MiniRemoteError as err:
                self._last_connect_failure_at = time.monotonic()
                if not self._connect_failure_logged:
                    _LOGGER.warning("Failed to connect to BLE-M3 %s: %s", self.address, err)
                    self._connect_failure_logged = True
                else:
                    _LOGGER.debug("BLE-M3 %s connection attempt did not succeed: %s", self.address, err)
                return
            except Exception:  # noqa: BLE001
                self._last_connect_failure_at = time.monotonic()
                self._connect_failure_logged = True
                _LOGGER.exception("Unexpected error connecting to BLE-M3 %s", self.address)
                return

            if self._stopped:
                await connection.disconnect()
                return
            self._last_connect_failure_at = 0.0
            self._connect_failure_logged = False
            self._connection = connection
            _LOGGER.info(
                "Connected to BLE-M3 %s (reports=%s)",
                self.address,
                connection.subscribed_report_ids,
            )
            self.async_set_updated_data(replace(self.data, connected=True))

    @callback
    def _handle_key_event(self, event: MiniRemoteKeyEvent) -> None:
        """Publish one decoded key press from BLE-M3."""
        if self._stopped:
            return
        now = time.monotonic()
        signature = (event.key.value, event.raw_value)
        if self._last_key_signature == signature and (now - self._last_key_at) < _DUPLICATE_KEY_DEBOUNCE_SECONDS:
            return
        self._last_key_signature = signature
        self._last_key_at = now
        _LOGGER.info(
            "BLE-M3 %s key event: %s (report=%s raw=0x%06X)",
            self.address,
            event.key.value,
            event.report_id,
            event.raw_value,
        )
        self.async_set_updated_data(
            replace(
                self.data,
                connected=True,
                event_count=self.data.event_count + 1,
                last_event=event,
            )
        )

    @callback
    def _handle_disconnect(self) -> None:
        """Reset connection state when BLE-M3 sleeps or disconnects."""
        self._connection = None
        self._last_key_signature = None
        self._last_key_at = 0.0
        self._last_connect_failure_at = 0.0
        self._connect_failure_logged = False
        if not self._stopped:
            bluetooth.async_clear_advertisement_history(self.hass, self.address)
            _LOGGER.info("Disconnected from BLE-M3 %s; waiting for next wakeup", self.address)
            self.async_set_updated_data(replace(self.data, connected=False))

    async def async_shutdown(self) -> None:
        """Stop Bluetooth callbacks and close any active GATT connection."""
        self._stopped = True
        if self._cancel_adv_callback is not None:
            self._cancel_adv_callback()
            self._cancel_adv_callback = None
        if self._cancel_bt_callback is not None:
            self._cancel_bt_callback()
            self._cancel_bt_callback = None
        if self._connect_task is not None and not self._connect_task.done():
            self._connect_task.cancel()
        if self._connection is not None:
            await self._connection.disconnect()
            self._connection = None
        await super().async_shutdown()
