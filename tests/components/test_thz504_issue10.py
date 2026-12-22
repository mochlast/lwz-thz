"""Issue #10: THZ 504 registers, the cooling option, unsupported registers."""

from unittest.mock import AsyncMock, patch

from custom_components.lwz_thz.const import (
    CONF_BAUDRATE,
    CONF_CONNECTION_TYPE,
    CONF_PORT,
    CONNECTION_SERIAL,
    DOMAIN,
    OPT_ENABLE_COOLING,
    OPT_MODEL,
    cooling_enabled,
)
from custom_components.lwz_thz.coordinator import build_groups
from custom_components.lwz_thz.diagnostics import async_get_config_entry_diagnostics
from custom_components.lwz_thz.thzprotocol.errors import (
    ThzTimeoutError,
    ThzUnknownCommandError,
    ThzUnknownRegisterError,
)
from custom_components.lwz_thz.thzprotocol.writeparams import COOLING_PARAMS
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

COOLING_ENTITIES = [
    ("switch", "p99_cooling_hc1_switch"),
    ("number", "p99_cooling_hc1_set_temp"),
    ("number", "p99_cooling_hc1_hyst_flow_temp"),
    ("number", "p99_cooling_hc1_hyst_room_temp"),
]

# What the THZ 504 in issue #10 answered (FHEM log, firmware 7.59).
THZ504_VALUES = {
    "op_mode": "automatic",
    "p01_room_temp_day_summer": 21.0,
    "p02_room_temp_night_summer": 30.0,
    "p99_cooling_hc1_switch": 0,
    "p99_cooling_hc1_set_temp": 19.0,
    "p99_cooling_hc1_hyst_flow_temp": 3.0,
    "p99_cooling_hc1_hyst_room_temp": 1.5,
    "heating_rel_power": 37,
    "compressor_rel_power": 16,
    "compressor_speed_069c": 38,
    "p37_airflow_inlet_stage1": 120,
    "p42_airflow_outlet_stage3": 260,
    "p89_dhw_eco": 1,
}


def _entry(model: str, **options) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="LWZ/THZ (7.59)",
        unique_id="serial:/dev/thz504",
        data={
            CONF_CONNECTION_TYPE: CONNECTION_SERIAL,
            CONF_PORT: "/dev/thz504",
            CONF_BAUDRATE: 115200,
        },
        options={OPT_MODEL: model, **options},
    )


async def _setup(hass: HomeAssistant, entry, mock_client, firmware="7.59") -> None:
    mock_client.get_firmware = AsyncMock(return_value=firmware)
    entry.add_to_hass(hass)
    with patch("custom_components.lwz_thz.ThzClient", return_value=mock_client):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()


def _entity_id(hass: HomeAssistant, domain: str, entry, suffix: str) -> str | None:
    return er.async_get(hass).async_get_entity_id(
        domain, DOMAIN, f"{entry.entry_id}_{suffix}"
    )


def _serve(mock_client, values: dict, unknown: dict | None = None) -> None:
    """read_param answers from ``values``; keys in ``unknown`` raise."""
    unknown = unknown or {}

    def read_param(key):
        if key in unknown:
            raise unknown[key]
        return values.get(key, 0)

    mock_client.read_param.side_effect = read_param


def _read_keys(mock_client) -> list[str]:
    return [call.args[0] for call in mock_client.read_param.await_args_list]


class TestCoolingOption:
    @pytest.mark.parametrize(
        ("options", "expected"),
        [
            ({OPT_MODEL: "THZ 504"}, True),
            ({OPT_MODEL: "LWZ 504"}, True),
            ({OPT_MODEL: "LWZ 304 Trend"}, False),
            ({}, False),
            ({OPT_MODEL: "THZ 504", OPT_ENABLE_COOLING: False}, False),
            ({OPT_MODEL: "LWZ 304 Trend", OPT_ENABLE_COOLING: True}, True),
        ],
    )
    def test_default_follows_model_until_set(self, options, expected) -> None:
        assert cooling_enabled(options) is expected

    def test_cooling_registers_polled_only_with_option(self) -> None:
        def polled(options) -> set[str]:
            groups = {group.key: group for group in build_groups(options)}
            return {
                read.param_key
                for read in groups["params"].reads
                if hasattr(read, "param_key")
            }

        assert polled({OPT_MODEL: "THZ 504"}) >= COOLING_PARAMS
        assert not COOLING_PARAMS & polled({OPT_MODEL: "LWZ 304 Trend"})

    async def test_thz504_gets_cooling_entities(
        self, hass: HomeAssistant, mock_client
    ) -> None:
        _serve(mock_client, THZ504_VALUES)
        entry = _entry("THZ 504")
        await _setup(hass, entry, mock_client)
        for domain, key in COOLING_ENTITIES:
            assert _entity_id(hass, domain, entry, key), key
        set_temp = _entity_id(hass, "number", entry, "p99_cooling_hc1_set_temp")
        assert hass.states.get(set_temp).state == "19.0"
        hyst = _entity_id(hass, "number", entry, "p99_cooling_hc1_hyst_room_temp")
        assert hass.states.get(hyst).state == "1.5"
        switch = _entity_id(hass, "switch", entry, "p99_cooling_hc1_switch")
        assert hass.states.get(switch).state == "off"

    async def test_cooling_switch_writes_register(
        self, hass: HomeAssistant, mock_client
    ) -> None:
        _serve(mock_client, THZ504_VALUES)
        entry = _entry("THZ 504")
        await _setup(hass, entry, mock_client)
        switch = _entity_id(hass, "switch", entry, "p99_cooling_hc1_switch")
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": switch}, blocking=True
        )
        mock_client.write_param.assert_awaited_once_with("p99_cooling_hc1_switch", 1)

    async def test_no_cooling_entities_without_option(
        self, hass: HomeAssistant, mock_client
    ) -> None:
        entry = _entry("THZ 504", **{OPT_ENABLE_COOLING: False})
        await _setup(hass, entry, mock_client)
        for domain, key in COOLING_ENTITIES:
            assert _entity_id(hass, domain, entry, key) is None, key
        assert not COOLING_PARAMS & set(_read_keys(mock_client))


class TestNewEntities:
    async def test_summer_setpoints_and_relative_power(
        self, hass: HomeAssistant, mock_client
    ) -> None:
        _serve(mock_client, THZ504_VALUES)
        entry = _entry("THZ 504")
        await _setup(hass, entry, mock_client)
        day = _entity_id(hass, "number", entry, "p01_room_temp_day_summer")
        night = _entity_id(hass, "number", entry, "p02_room_temp_night_summer")
        assert hass.states.get(day).state == "21.0"
        assert hass.states.get(night).state == "30.0"
        power = _entity_id(hass, "sensor", entry, "heating_rel_power")
        state = hass.states.get(power)
        assert state.state == "37"
        assert state.attributes["unit_of_measurement"] == "%"


# A 5.09 unit that lacks two of the new registers (answers 01 04 / 01 03).
UNKNOWN = {
    "p01_room_temp_day_summer": ThzUnknownRegisterError("01 04"),
    "heating_rel_power": ThzUnknownCommandError("01 03"),
}


class TestUnsupportedRegisters:
    async def test_unknown_registers_are_skipped_not_fatal(
        self, hass: HomeAssistant, mock_client
    ) -> None:
        _serve(mock_client, {"p01_room_temp_day": 21.0}, UNKNOWN)
        entry = _entry("LWZ 304 Trend")
        await _setup(hass, entry, mock_client, firmware="5.09")
        coordinator = entry.runtime_data

        # The rest of both groups still delivered their values.
        groups = {group.key: group for group in coordinator._groups}
        assert groups["params"].consecutive_errors == 0
        assert groups["status"].consecutive_errors == 0
        assert coordinator.data["param.p01_room_temp_day"] == 21.0
        assert coordinator.unsupported == {
            "param.p01_room_temp_day_summer",
            "value.heating_rel_power",
        }

        # No entity for what the unit does not know; the sibling exists.
        assert _entity_id(hass, "number", entry, "p01_room_temp_day_summer") is None
        assert _entity_id(hass, "sensor", entry, "heating_rel_power") is None
        assert _entity_id(hass, "number", entry, "p02_room_temp_night_summer")

        diagnostics = await async_get_config_entry_diagnostics(hass, entry)
        assert diagnostics["unsupported_registers"] == [
            "param.p01_room_temp_day_summer",
            "value.heating_rel_power",
        ]

    async def test_unknown_registers_are_not_polled_again(
        self, hass: HomeAssistant, mock_client
    ) -> None:
        _serve(mock_client, {}, UNKNOWN)
        entry = _entry("LWZ 304 Trend")
        await _setup(hass, entry, mock_client, firmware="5.09")
        coordinator = entry.runtime_data

        mock_client.read_param.reset_mock()
        for group in coordinator._groups:
            group.next_due = 0.0
        await coordinator._async_update_data()
        polled = _read_keys(mock_client)
        assert "p01_room_temp_day_summer" not in polled
        assert "heating_rel_power" not in polled
        assert "p02_room_temp_night_summer" in polled

    async def test_other_errors_still_fail_the_group(
        self, hass: HomeAssistant, mock_client
    ) -> None:
        # A timeout says nothing about the register: retry later, keep it.
        _serve(
            mock_client,
            {},
            {"p01_room_temp_day_summer": ThzTimeoutError("no answer")},
        )
        entry = _entry("LWZ 304 Trend")
        await _setup(hass, entry, mock_client, firmware="5.09")
        coordinator = entry.runtime_data
        groups = {group.key: group for group in coordinator._groups}
        assert groups["params"].consecutive_errors == 1
        assert not coordinator.unsupported

    async def test_phase2_entities(self, hass: HomeAssistant, mock_client) -> None:
        _serve(mock_client, THZ504_VALUES)
        entry = _entry("THZ 504")
        await _setup(hass, entry, mock_client)
        speed = hass.states.get(
            _entity_id(hass, "sensor", entry, "compressor_speed_069c")
        )
        assert speed.state == "38"
        assert speed.attributes["unit_of_measurement"] == "Hz"
        power = _entity_id(hass, "sensor", entry, "compressor_rel_power")
        assert hass.states.get(power).state == "16"
        airflow = _entity_id(hass, "sensor", entry, "p42_airflow_outlet_stage3")
        assert hass.states.get(airflow).state == "260"
        registry = er.async_get(hass)
        assert registry.async_get(airflow).entity_category == "diagnostic"
        eco = _entity_id(hass, "switch", entry, "p89_dhw_eco")
        assert hass.states.get(eco).state == "on"
        # Control parameters stay disabled until someone opts in.
        p32 = _entity_id(hass, "number", entry, "p32_hyst_dhw")
        assert registry.async_get(p32).disabled_by is not None


class TestDewPoint:
    """7.59 leaves the sGlobal dew point at 0; 0B0264 carries it (issue #10)."""

    async def test_7x_uses_hc1_register(self, hass: HomeAssistant, mock_client) -> None:
        _serve(mock_client, {**THZ504_VALUES, "dew_point_hc1": 8.6})
        entry = _entry("THZ 504")
        await _setup(hass, entry, mock_client)
        assert _entity_id(hass, "sensor", entry, "dew_point") is None
        hc1 = _entity_id(hass, "sensor", entry, "dew_point_hc1")
        assert hass.states.get(hc1).state == "8.6"

    async def test_5x_keeps_sglobal_dew_point(
        self, hass: HomeAssistant, mock_client
    ) -> None:
        _serve(mock_client, {}, unknown={"dew_point_hc1": ThzUnknownRegisterError()})
        entry = _entry("LWZ 304 Trend")
        await _setup(hass, entry, mock_client, firmware="5.09")
        assert _entity_id(hass, "sensor", entry, "dew_point")
        assert _entity_id(hass, "sensor", entry, "dew_point_hc1") is None


def _serve_energy(mock_client, values: dict, unknown: dict | None = None) -> None:
    """read_energy answers from ``values``; keys in ``unknown`` raise."""
    unknown = unknown or {}

    def read_energy(key):
        if key in unknown:
            raise unknown[key]
        return values.get(key, 0)

    mock_client.read_energy.side_effect = read_energy


def _energy_keys(mock_client) -> list[str]:
    return [call.args[0] for call in mock_client.read_energy.await_args_list]


class TestCoolingEnergy:
    """sCoolHCTotal (0A0648/0A0649), FHEM 5.39 table (issue #10)."""

    async def test_thz504_reads_cooling_meter(
        self, hass: HomeAssistant, mock_client
    ) -> None:
        _serve_energy(mock_client, {"cool_hc_total": 1579})
        entry = _entry("THZ 504")
        await _setup(hass, entry, mock_client)
        state = hass.states.get(
            _entity_id(hass, "sensor", entry, "energy_cool_hc_total")
        )
        assert state.state == "1579"
        assert state.attributes["unit_of_measurement"] == "kWh"

    async def test_not_polled_without_cooling(
        self, hass: HomeAssistant, mock_client
    ) -> None:
        entry = _entry("LWZ 304 Trend")
        await _setup(hass, entry, mock_client, firmware="5.09")
        assert "cool_hc_total" not in _energy_keys(mock_client)
        assert _entity_id(hass, "sensor", entry, "energy_cool_hc_total") is None

    async def test_unknown_meter_is_retired_not_fatal(
        self, hass: HomeAssistant, mock_client
    ) -> None:
        _serve_energy(
            mock_client,
            {"heat_hc_total": 3456},
            {"cool_hc_total": ThzUnknownRegisterError("01 04")},
        )
        entry = _entry("THZ 504")
        await _setup(hass, entry, mock_client)
        coordinator = entry.runtime_data
        groups = {group.key: group for group in coordinator._groups}
        assert groups["energy"].consecutive_errors == 0
        assert coordinator.data["energy.heat_hc_total"] == 3456
        assert "energy.cool_hc_total" in coordinator.unsupported
        assert _entity_id(hass, "sensor", entry, "energy_cool_hc_total") is None

        mock_client.read_energy.reset_mock()
        for group in coordinator._groups:
            group.next_due = 0.0
        await coordinator._async_update_data()
        polled = _energy_keys(mock_client)
        assert "cool_hc_total" not in polled
        assert "heat_hc_total" in polled

    async def test_other_meters_still_fail_the_group(
        self, hass: HomeAssistant, mock_client
    ) -> None:
        # Only the optional meter is probed; the others keep failing loudly.
        _serve_energy(
            mock_client, {}, {"heat_hc_total": ThzUnknownRegisterError("01 04")}
        )
        entry = _entry("THZ 504")
        await _setup(hass, entry, mock_client)
        groups = {group.key: group for group in entry.runtime_data._groups}
        assert groups["energy"].consecutive_errors == 1


class TestHeatTemp:
    async def test_hc1_actual_temperature(
        self, hass: HomeAssistant, mock_client
    ) -> None:
        mock_client.block_data["sHC1"]["heat_temp"] = 25.4
        entry = _entry("THZ 504")
        await _setup(hass, entry, mock_client)
        state = hass.states.get(_entity_id(hass, "sensor", entry, "hc1_heat_temp"))
        assert state.state == "25.4"
