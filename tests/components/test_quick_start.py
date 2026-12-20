"""Quick start: stored probe results let setup skip all but the status group."""

import asyncio
from unittest.mock import AsyncMock, patch

from custom_components.lwz_thz.const import DOMAIN
from custom_components.lwz_thz.coordinator import (
    PROBE_STORAGE_VERSION,
    ParamRead,
    build_groups,
)
from custom_components.lwz_thz.thzprotocol.errors import (
    ThzUnknownCommandError,
    ThzUnknownRegisterError,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

UNSUPPORTED = ["param.p01_room_temp_day_summer", "value.heating_rel_power"]
STATUS_BLOCKS = {"sGlobal", "sHC1", "sDHW", "sControl", "sFan", "sDisplay"}


def _storage_key(entry) -> str:
    return f"{DOMAIN}.{entry.entry_id}"


def _all_param_keys(entry) -> list[str]:
    return sorted(
        read.data_key
        for group in build_groups(dict(entry.options))
        for read in group.reads
        if isinstance(read, ParamRead)
    )


def _store_probes(hass_storage, entry, *, firmware="5.09", probed=None) -> None:
    hass_storage[_storage_key(entry)] = {
        "version": PROBE_STORAGE_VERSION,
        "minor_version": 1,
        "key": _storage_key(entry),
        "data": {
            "firmware": firmware,
            "probed": _all_param_keys(entry) if probed is None else probed,
            "unsupported": UNSUPPORTED,
        },
    }


def _serve_unknown(mock_client) -> None:
    unknown = {
        "p01_room_temp_day_summer": ThzUnknownRegisterError("01 04"),
        "heating_rel_power": ThzUnknownCommandError("01 03"),
    }

    def read_param(key):
        if key in unknown:
            raise unknown[key]
        return 0

    mock_client.read_param = AsyncMock(side_effect=read_param)


async def _setup(hass: HomeAssistant, entry, mock_client) -> None:
    entry.add_to_hass(hass)
    with patch("custom_components.lwz_thz.ThzClient", return_value=mock_client):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()


def _entity_id(hass: HomeAssistant, domain: str, entry, suffix: str) -> str | None:
    return er.async_get(hass).async_get_entity_id(
        domain, DOMAIN, f"{entry.entry_id}_{suffix}"
    )


async def test_first_start_reads_everything_and_stores_probes(
    hass: HomeAssistant, hass_storage, mock_entry, mock_client
) -> None:
    _serve_unknown(mock_client)
    await _setup(hass, mock_entry, mock_client)
    coordinator = mock_entry.runtime_data

    # No stored probes: setup read every group, nothing left for later.
    assert not coordinator.initial_poll_deferred
    mock_client.read_energy.assert_awaited()
    assert _entity_id(hass, "sensor", mock_entry, "heating_rel_power") is None

    # Saved with a delay; Home Assistant's final write on stop flushes it.
    assert _storage_key(mock_entry) not in hass_storage
    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
    await hass.async_block_till_done()
    stored = hass_storage[_storage_key(mock_entry)]["data"]
    assert stored == {
        "firmware": "5.09",
        "probed": _all_param_keys(mock_entry),
        "unsupported": UNSUPPORTED,
    }


async def test_quick_start_does_not_wait_for_the_other_groups(
    hass: HomeAssistant, hass_storage, mock_entry, mock_client
) -> None:
    _store_probes(hass_storage, mock_entry)
    _serve_unknown(mock_client)
    release = asyncio.Event()

    async def slow_energy(key):
        await asyncio.wait_for(release.wait(), 5)  # fails fast if setup waits
        return 63355

    mock_client.read_energy = AsyncMock(side_effect=slow_energy)
    await _setup(hass, mock_entry, mock_client)
    coordinator = mock_entry.runtime_data

    # Setup finished while the background poll still waits for the energy read
    # (the clock group after it has not run yet).
    assert mock_entry.state is ConfigEntryState.LOADED
    assert coordinator.initial_poll_deferred
    assert coordinator.unsupported == set(UNSUPPORTED)
    read_blocks = {call.args[0] for call in mock_client.read_block.await_args_list}
    assert read_blocks >= STATUS_BLOCKS
    assert "sTimedate" not in read_blocks
    # Known-unsupported registers are neither probed again nor given entities.
    polled = {call.args[0] for call in mock_client.read_param.await_args_list}
    assert "heating_rel_power" not in polled
    assert _entity_id(hass, "sensor", mock_entry, "heating_rel_power") is None
    assert _entity_id(hass, "number", mock_entry, "p01_room_temp_day_summer") is None

    energy = _entity_id(hass, "sensor", mock_entry, "energy_heat_hc_total")
    assert hass.states.get(energy).state == "unavailable"
    outside = _entity_id(hass, "sensor", mock_entry, "outside_temp")
    assert hass.states.get(outside).state == "25.9"

    release.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(energy).state == "63355"
    assert "sTimedate" in {
        call.args[0] for call in mock_client.read_block.await_args_list
    }


async def test_firmware_change_probes_everything_again(
    hass: HomeAssistant, hass_storage, mock_entry, mock_client
) -> None:
    _store_probes(hass_storage, mock_entry, firmware="5.08")
    await _setup(hass, mock_entry, mock_client)
    coordinator = mock_entry.runtime_data

    assert not coordinator.initial_poll_deferred
    assert not coordinator.unsupported  # the 5.08 answers do not apply
    mock_client.read_energy.assert_awaited()
    assert _entity_id(hass, "sensor", mock_entry, "heating_rel_power")


async def test_unprobed_register_forces_a_full_first_read(
    hass: HomeAssistant, hass_storage, mock_entry, mock_client
) -> None:
    # A register added since the probe (new option or release) is unknown yet.
    probed = _all_param_keys(mock_entry)
    probed.remove("param.p04_dhw_temp_day")
    _store_probes(hass_storage, mock_entry, probed=probed)
    await _setup(hass, mock_entry, mock_client)

    assert not mock_entry.runtime_data.initial_poll_deferred
    mock_client.read_energy.assert_awaited()


async def test_removing_the_entry_deletes_the_probes(
    hass: HomeAssistant, hass_storage, mock_entry, mock_client
) -> None:
    _store_probes(hass_storage, mock_entry)
    await _setup(hass, mock_entry, mock_client)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert await hass.config_entries.async_remove(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert _storage_key(mock_entry) not in hass_storage
