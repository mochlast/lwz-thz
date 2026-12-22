"""Poll scheduler: one coordinator, per-group intervals, one serial line.

There is exactly one serial interface that must be served strictly
sequentially, so a single coordinator with a tick-based group scheduler is
used instead of one coordinator per interval. The coordinator keeps a
persistent data dict: groups retain their last values until they are due
again. Data keys are qualified as ``<block>.<field>`` / ``energy.<meter>``.

Program writes are staged: the new window is pushed into the data
immediately (optimistic, all three entities of a slot update at once) and
the ~10-telegram serial write runs debounced in the background, so rapid
UI clicks coalesce into one write. Verified read-backs are shielded
against poll ticks that read the register before the write finished.

The device clock is polled on its own interval; its offset to HA's wall
clock is computed at read time. Syncing it is an explicit action (button)
that writes only the clock fields that are off — never automatically.

Single-register reads (parameters, status values) the unit does not know
are answered with "unknown command/register". Such a register is recorded
as unsupported, dropped from polling and gets no entity; the rest of its
group keeps working. Register tables come from FHEM's 4.39/5.39 profile,
and not every firmware or model answers all of them.

Which single registers were probed, and which of them are unsupported, is
stored per config entry and firmware. Entity creation needs that answer, so
the first start reads every group during setup (~120 telegrams, about a
minute). Once every single register of the firmware has been probed, setup
reads only the status group and the other groups follow in the background,
so Home Assistant's startup does not wait for the serial line.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, time as dt_time, timedelta
from functools import partial
import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    DEFAULT_INTERVAL_CLOCK,
    DEFAULT_INTERVAL_ENERGY,
    DEFAULT_INTERVAL_HISTORY,
    DEFAULT_INTERVAL_PARAMS,
    DEFAULT_INTERVAL_STATUS,
    DOMAIN,
    OPT_ENABLE_HC2,
    OPT_ENABLE_SOLAR,
    OPT_INTERVAL_CLOCK,
    OPT_INTERVAL_ENERGY,
    OPT_INTERVAL_HISTORY,
    OPT_INTERVAL_PARAMS,
    OPT_INTERVAL_STATUS,
    TICK_INTERVAL,
    WRITE_DEBOUNCE,
    cooling_enabled,
)
from .thzprotocol import ThzClient, ThzError, ThzNotConnectedError
from .thzprotocol.clock import (
    clock_offset_minutes,
    device_clock,
    plan_clock_sync,
    safe_write_delay,
)
from .thzprotocol.errors import ThzUnknownCommandError, ThzUnknownRegisterError
from .thzprotocol.programs import PROGRAM_SLOTS, normalize_slot
from .thzprotocol.registers import COOLING_ENERGY, ENERGY
from .thzprotocol.timing import GROUP_ERROR_BACKOFF, MIN_POLL_INTERVAL
from .thzprotocol.writeparams import (
    COOLING_PARAMS,
    SETTING_VALUES,
    STATUS_VALUES,
    WRITE_PARAMS,
)

_LOGGER = logging.getLogger(__name__)

# Entities stay available (showing last values) through short outages; only a
# connection that stays down this long marks them unavailable.
STALE_CONNECTION_TIMEOUT = 900

# Probe results (probed and unsupported single registers) per config entry.
PROBE_STORAGE_VERSION = 1
PROBE_SAVE_DELAY = 10
# Groups read during setup once every single register has been probed.
QUICK_START_GROUPS = frozenset({"status"})

type ThzConfigEntry = ConfigEntry[ThzCoordinator]


@dataclass
class BlockRead:
    """Read one register block."""

    block_key: str

    async def execute(self, client: ThzClient) -> dict[str, Any]:
        values = await client.read_block(self.block_key)
        return {f"{self.block_key}.{key}": value for key, value in values.items()}


@dataclass
class EnergyRead:
    """Read one energy meter (two telegrams).

    ``probe``: the meter is optional (FHEM 5.39 table) and is retired like a
    single register when the unit does not know it.
    """

    meter_key: str
    probe: bool = False

    @property
    def data_key(self) -> str:
        return f"energy.{self.meter_key}"

    async def execute(self, client: ThzClient) -> dict[str, Any]:
        return {self.data_key: await client.read_energy(self.meter_key)}


def _is_probed_read(read: object) -> bool:
    """Single registers and optional meters: retired if the unit lacks them."""
    return isinstance(read, ParamRead) or (isinstance(read, EnergyRead) and read.probe)


# Answers meaning "this unit has no such register".
UNSUPPORTED_ERRORS = (ThzUnknownCommandError, ThzUnknownRegisterError)


@dataclass
class ParamRead:
    """Read one single-register value: a parameter or a status value."""

    param_key: str
    prefix: str = "param"

    @property
    def data_key(self) -> str:
        return f"{self.prefix}.{self.param_key}"

    async def execute(self, client: ThzClient) -> dict[str, Any]:
        return {self.data_key: await client.read_param(self.param_key)}


def _program_data(slot_key: str, start, end) -> dict[str, Any]:
    return {
        f"prog.{slot_key}.start": start.strftime("%H:%M") if start else None,
        f"prog.{slot_key}.end": end.strftime("%H:%M") if end else None,
    }


@dataclass
class ProgramRead:
    """Read one weekly program window (Mo-So, Monday register)."""

    slot_key: str

    async def execute(self, client: ThzClient) -> dict[str, Any]:
        start, end = await client.read_program(self.slot_key)
        return _program_data(self.slot_key, start, end)


# Derived from sTimedate at read time (offset in minutes, + = device ahead).
CLOCK_DEVICE_TIME = "clock.device_time"
CLOCK_OFFSET = "clock.offset"


def _clock_data(values: dict[str, Any]) -> dict[str, Any]:
    """sTimedate fields plus the device time and its offset to HA's clock."""
    data: dict[str, Any] = {f"sTimedate.{key}": value for key, value in values.items()}
    now = dt_util.now()
    device = device_clock(values)
    if device is None:
        data[CLOCK_DEVICE_TIME] = data[CLOCK_OFFSET] = None
    else:
        data[CLOCK_DEVICE_TIME] = device.replace(tzinfo=now.tzinfo)
        data[CLOCK_OFFSET] = clock_offset_minutes(device, now.replace(tzinfo=None))
    return data


@dataclass
class ClockRead:
    """Read the device clock (one telegram)."""

    async def execute(self, client: ThzClient) -> dict[str, Any]:
        return _clock_data(await client.read_block("sTimedate"))


@dataclass
class PollGroup:
    """A set of reads sharing one poll interval."""

    key: str
    interval: int
    reads: tuple[BlockRead | EnergyRead | ParamRead | ProgramRead | ClockRead, ...]
    next_due: float = 0.0  # monotonic; 0 = due immediately
    consecutive_errors: int = field(default=0, compare=False)


def build_groups(options: dict[str, Any]) -> list[PollGroup]:
    """Build the poll groups from config entry options."""
    status_blocks = ["sGlobal", "sHC1", "sDHW", "sControl", "sFan", "sDisplay"]
    if options.get(OPT_ENABLE_HC2, False):
        status_blocks.append("sHC2")
    if options.get(OPT_ENABLE_SOLAR, False):
        status_blocks.append("sSol")
    with_cooling = cooling_enabled(options)
    param_keys = [
        key for key in WRITE_PARAMS if with_cooling or key not in COOLING_PARAMS
    ]

    def interval(option_key: str, default: int) -> int:
        return max(int(options.get(option_key, default)), MIN_POLL_INTERVAL)

    return [
        PollGroup(
            key="status",
            interval=interval(OPT_INTERVAL_STATUS, DEFAULT_INTERVAL_STATUS),
            reads=tuple(BlockRead(key) for key in status_blocks)
            + tuple(ParamRead(key, prefix="value") for key in STATUS_VALUES),
        ),
        PollGroup(
            key="params",
            interval=interval(OPT_INTERVAL_PARAMS, DEFAULT_INTERVAL_PARAMS),
            reads=tuple(ParamRead(key) for key in param_keys)
            + tuple(ProgramRead(key) for key in PROGRAM_SLOTS),
        ),
        PollGroup(
            key="history",
            interval=interval(OPT_INTERVAL_HISTORY, DEFAULT_INTERVAL_HISTORY),
            reads=(BlockRead("sHistory"), BlockRead("sLast10errors")),
        ),
        # Read-only setup values (~40 telegrams): they rarely change, so they
        # share the history interval instead of the 10-minute parameters.
        PollGroup(
            key="settings",
            interval=interval(OPT_INTERVAL_HISTORY, DEFAULT_INTERVAL_HISTORY),
            reads=tuple(ParamRead(key, prefix="value") for key in SETTING_VALUES),
        ),
        PollGroup(
            key="energy",
            interval=interval(OPT_INTERVAL_ENERGY, DEFAULT_INTERVAL_ENERGY),
            reads=tuple(
                EnergyRead(key, probe=key in COOLING_ENERGY)
                for key in ENERGY
                if with_cooling or key not in COOLING_ENERGY
            ),
        ),
        PollGroup(
            key="clock",
            interval=interval(OPT_INTERVAL_CLOCK, DEFAULT_INTERVAL_CLOCK),
            reads=(ClockRead(),),
        ),
    ]


class ThzCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Single coordinator driving all reads over the shared client."""

    config_entry: ThzConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ThzConfigEntry,
        client: ThzClient,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=TICK_INTERVAL),
        )
        self.client = client
        self.firmware: str = "unknown"
        self._groups = build_groups(dict(config_entry.options))
        self._disconnected_since: float | None = None
        # Staged program writes: slot -> target window, debounce timer, lock.
        self._prog_pending: dict[str, tuple[dt_time | None, dt_time | None]] = {}
        self._prog_flush_cancel: dict[str, CALLBACK_TYPE] = {}
        self._prog_locks: dict[str, asyncio.Lock] = {}
        # Verified write results, shielded against in-flight poll ticks.
        self._write_overrides: dict[str, tuple[float, Any]] = {}
        # Last enabled window per slot ("HH:MM" strings), for turn_on restore.
        self._last_windows: dict[str, tuple[str, str]] = {}
        self._clock_lock = asyncio.Lock()
        # Data keys of single registers the unit answered "unknown" for.
        self.unsupported: set[str] = set()
        # Data keys of single registers answered at all (value or "unknown").
        self._probed: set[str] = set()
        self._probe_store: Store[dict[str, Any]] = Store(
            hass, PROBE_STORAGE_VERSION, f"{DOMAIN}.{config_entry.entry_id}"
        )
        # Next tick reads only QUICK_START_GROUPS (set by _async_setup).
        self._quick_start = False
        # Groups the quick first tick left for the background poll.
        self.initial_poll_deferred = False

    async def _async_setup(self) -> None:
        try:
            await self.client.connect()
            self.firmware = await self.client.get_firmware()
        except ThzError as err:
            raise UpdateFailed(f"cannot reach heat pump: {err}") from err
        _LOGGER.info("Connected to heat pump, firmware %s", self.firmware)
        await self._async_load_probes()

    def _param_reads(self) -> list[ParamRead | EnergyRead]:
        """Reads whose register may be unknown to the unit (probed once)."""
        return [
            read
            for group in self._groups
            for read in group.reads
            if _is_probed_read(read)
        ]

    async def _async_load_probes(self) -> None:
        """Restore the probe results stored for this firmware.

        Arms the quick start only when every single register polled with the
        current options has been probed on this firmware; otherwise the first
        tick reads everything, so no entity is created for an unknown register.
        """
        stored = await self._probe_store.async_load()
        if not stored or stored.get("firmware") != self.firmware:
            return
        self._probed = set(stored.get("probed", ()))
        self.unsupported = set(stored.get("unsupported", ()))
        self._quick_start = all(
            read.data_key in self._probed for read in self._param_reads()
        )

    def _record_probe(self, data_key: str) -> None:
        if data_key in self._probed:
            return
        self._probed.add(data_key)
        self._probe_store.async_delay_save(self._probe_data, PROBE_SAVE_DELAY)

    def _probe_data(self) -> dict[str, Any]:
        return {
            "firmware": self.firmware,
            "probed": sorted(self._probed),
            "unsupported": sorted(self.unsupported),
        }

    async def _async_update_data(self) -> dict[str, Any]:
        tick_start = time.monotonic()
        data = dict(self.data or {})
        now = time.monotonic()
        any_success = False
        quick_start, self._quick_start = self._quick_start, False

        for group in self._groups:
            if now < group.next_due:
                continue
            if quick_start and group.key not in QUICK_START_GROUPS:
                self.initial_poll_deferred = True
                continue  # stays due: the next refresh reads it
            try:
                for read in group.reads:
                    await self._execute_read(read, data)
            except ThzNotConnectedError:
                # Reconnect backoff active — skip the whole tick quietly.
                break
            except ThzError as err:
                group.consecutive_errors += 1
                group.next_due = time.monotonic() + GROUP_ERROR_BACKOFF
                _LOGGER.warning(
                    "Poll group '%s' failed (%d in a row, retry in %ds): %s",
                    group.key,
                    group.consecutive_errors,
                    GROUP_ERROR_BACKOFF,
                    err,
                )
            else:
                group.next_due = time.monotonic() + group.interval
                group.consecutive_errors = 0
                any_success = True

        if any_success or self.client.is_connected:
            self._disconnected_since = None
        elif self._disconnected_since is None:
            self._disconnected_since = time.monotonic()

        if not data:
            raise UpdateFailed("no data received from heat pump yet")
        if (
            self._disconnected_since is not None
            and time.monotonic() - self._disconnected_since > STALE_CONNECTION_TIMEOUT
        ):
            raise UpdateFailed("connection to heat pump lost")

        # A write that finished while this tick was collecting reads is newer
        # than whatever the tick read before it — the read-back wins.
        for key, (stamp, value) in list(self._write_overrides.items()):
            if stamp >= tick_start:
                data[key] = value
            else:
                del self._write_overrides[key]
        # Staged-but-unwritten program changes always win over polled state.
        for slot_key, (start, end) in self._prog_pending.items():
            data.update(_program_data(slot_key, start, end))
        self._remember_windows(data)
        return data

    async def _execute_read(self, read: Any, data: dict[str, Any]) -> None:
        """Run one read into ``data``; retire single registers the unit lacks."""
        if not _is_probed_read(read):
            data.update(await read.execute(self.client))
            return
        if read.data_key in self.unsupported:
            return
        try:
            data.update(await read.execute(self.client))
        except UNSUPPORTED_ERRORS as err:
            self.unsupported.add(read.data_key)
            data.pop(read.data_key, None)
            _LOGGER.info(
                "%s is not supported by this unit (firmware %s): %s; no longer polled",
                read.data_key,
                self.firmware,
                err,
            )
        self._record_probe(read.data_key)

    async def async_shutdown(self) -> None:
        for cancel in self._prog_flush_cancel.values():
            cancel()
        self._prog_flush_cancel.clear()
        if self._prog_pending:
            _LOGGER.warning(
                "shutdown drops unwritten program changes: %s",
                ", ".join(self._prog_pending),
            )
            self._prog_pending.clear()
        await super().async_shutdown()

    def _push_write_data(self, updates: dict[str, Any]) -> None:
        """Push verified values and shield them from in-flight poll merges."""
        stamp = time.monotonic()
        for key, value in updates.items():
            self._write_overrides[key] = (stamp, value)
        self._remember_windows(updates)
        data = dict(self.data or {})
        data.update(updates)
        self.async_set_updated_data(data)

    def _remember_windows(self, data: dict[str, Any]) -> None:
        for slot_key in PROGRAM_SLOTS:
            start = data.get(f"prog.{slot_key}.start")
            end = data.get(f"prog.{slot_key}.end")
            if start and end:
                self._last_windows[slot_key] = (start, end)

    def last_window(self, slot_key: str) -> tuple[str, str] | None:
        """Last known enabled window of a slot as ``HH:MM`` strings."""
        return self._last_windows.get(slot_key)

    async def async_write_param(self, param_key: str, value: float | str) -> None:
        """Write a parameter and push the verified read-back into the data."""
        try:
            readback = await self.client.write_param(param_key, value)
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        except ThzError as err:
            raise HomeAssistantError(
                f"writing {param_key} = {value!r} failed: {err}"
            ) from err
        self._push_write_data({f"param.{param_key}": readback})

    async def async_sync_clock(self) -> None:
        """Set the device clock to HA's wall clock, writing only what is off.

        Reads the clock fresh, writes nothing below the sync threshold, waits
        (at most ~20 s) until neither clock is near a minute rollover, then
        writes the differing fields with read-back and re-reads the clock.
        """
        async with self._clock_lock:
            try:
                values = await self.client.read_block("sTimedate")
                device = device_clock(values)
                if device is None:
                    raise HomeAssistantError(f"device clock unreadable: {values}")
                now = dt_util.now().replace(tzinfo=None)
                if plan_clock_sync(device, now):
                    if delay := safe_write_delay(device, now):
                        await asyncio.sleep(delay)
                        device += timedelta(seconds=delay)
                        now = dt_util.now().replace(tzinfo=None)
                    for param_key, value in plan_clock_sync(device, now):
                        await self.client.write_param(param_key, value)
                    values = await self.client.read_block("sTimedate")
            except (ThzError, ValueError) as err:
                raise HomeAssistantError(f"clock sync failed: {err}") from err
            data = _clock_data(values)
            _LOGGER.info(
                "device clock %s, offset %s min",
                data[CLOCK_DEVICE_TIME],
                data[CLOCK_OFFSET],
            )
            self._push_write_data(data)

    def stage_program(
        self, slot_key: str, start: dt_time | None, end: dt_time | None
    ) -> None:
        """Apply a program window optimistically and debounce the write.

        All entities of the slot (switch, start, end) update immediately;
        the ~10-telegram serial write starts after WRITE_DEBOUNCE seconds
        of click silence, so rapid changes coalesce into one write.
        """
        start, end = normalize_slot(start, end)
        self._prog_pending[slot_key] = (start, end)
        data = dict(self.data or {})
        data.update(_program_data(slot_key, start, end))
        self.async_set_updated_data(data)
        if (cancel := self._prog_flush_cancel.pop(slot_key, None)) is not None:
            cancel()
        self._prog_flush_cancel[slot_key] = async_call_later(
            self.hass, WRITE_DEBOUNCE, partial(self._async_flush_program, slot_key)
        )

    async def _async_flush_program(self, slot_key: str, _now: datetime) -> None:
        self._prog_flush_cancel.pop(slot_key, None)
        lock = self._prog_locks.setdefault(slot_key, asyncio.Lock())
        async with lock:
            target = self._prog_pending.get(slot_key)
            if target is None:
                return
            try:
                readback = await self.client.write_program(slot_key, *target)
            except ThzError as err:
                _LOGGER.warning("Writing program %s failed: %s", slot_key, err)
                if self._prog_pending.get(slot_key) != target:
                    return  # a newer change is staged; its flush will retry
                self._prog_pending.pop(slot_key, None)
                await self._async_reread_program(slot_key)
                return
            if self._prog_pending.get(slot_key) != target:
                return  # superseded while writing; the newer flush follows
            self._prog_pending.pop(slot_key, None)
            self._push_write_data(_program_data(slot_key, *readback))

    async def _async_reread_program(self, slot_key: str) -> None:
        """Revert optimistic state to device truth after a failed write."""
        try:
            start, end = await self.client.read_program(slot_key)
        except ThzError:
            return  # stays optimistic until the next params poll corrects it
        self._push_write_data(_program_data(slot_key, start, end))
