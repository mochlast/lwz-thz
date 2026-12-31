"""Every entity description must reference an existing register key."""

from custom_components.lwz_thz.coordinator import CLOCK_DEVICE_TIME, CLOCK_OFFSET
from custom_components.lwz_thz.descriptions import (
    BINARY_SENSORS,
    NUMBERS,
    SELECTS,
    SENSORS,
    SWITCHES,
)
from custom_components.lwz_thz.thzprotocol.mappings import OP_MODE_REVERSE
from custom_components.lwz_thz.thzprotocol.registers import BLOCKS, ENERGY
from custom_components.lwz_thz.thzprotocol.writeparams import (
    SETTING_VALUES,
    STATUS_VALUES,
    WRITE_PARAMS,
)


def _registry_keys() -> set[str]:
    keys = {
        f"{block.key}.{field.key}"
        for block in BLOCKS.values()
        for field in block.fields
    }
    keys.update(f"energy.{meter}" for meter in ENERGY)
    keys.update((CLOCK_DEVICE_TIME, CLOCK_OFFSET))
    keys.update(f"value.{key}" for key in STATUS_VALUES | SETTING_VALUES)
    return keys


def test_sensor_value_keys_exist() -> None:
    valid = _registry_keys()
    missing = [d.key for d in SENSORS if d.value_key not in valid]
    assert not missing, f"sensor descriptions with unknown value_key: {missing}"


def test_binary_sensor_value_keys_exist() -> None:
    valid = _registry_keys()
    missing = [d.key for d in BINARY_SENSORS if d.value_key not in valid]
    missing += [
        d.key
        for d in BINARY_SENSORS
        for _, value_key in d.firmware_value_keys
        if value_key not in valid
    ]
    assert not missing, f"binary sensor descriptions with unknown value_key: {missing}"


def test_fan_speeds_are_in_hertz() -> None:
    # The unit reports revolutions per second (FHEM: "actual fan speed in 1/s").
    units = {
        d.key: d.native_unit_of_measurement
        for d in SENSORS
        if d.key.endswith("_ventilator_speed")
    }
    assert units == {
        "output_ventilator_speed": "Hz",
        "input_ventilator_speed": "Hz",
        "main_ventilator_speed": "Hz",
    }


def test_description_keys_unique() -> None:
    keys = [d.key for d in SENSORS] + [d.key for d in BINARY_SENSORS]
    keys += [d.key for d in NUMBERS] + [d.key for d in SELECTS]
    keys += [d.key for d in SWITCHES]
    duplicates = {key for key in keys if keys.count(key) > 1}
    assert not duplicates, f"duplicate description keys: {duplicates}"


def test_number_select_param_keys_exist() -> None:
    missing = [d.key for d in NUMBERS if d.param_key not in WRITE_PARAMS]
    missing += [d.key for d in SELECTS if d.param_key not in WRITE_PARAMS]
    missing += [d.key for d in SWITCHES if d.param_key not in WRITE_PARAMS]
    assert not missing, f"descriptions with unknown param_key: {missing}"


def test_every_write_param_has_exactly_one_entity() -> None:
    used = [d.param_key for d in NUMBERS] + [d.param_key for d in SELECTS]
    used += [d.param_key for d in SWITCHES]
    assert sorted(used) == sorted(WRITE_PARAMS)


def test_select_options_match_mapping() -> None:
    for description in SELECTS:
        assert set(description.options) == set(description.option_to_value)
        for _, options in description.firmware_options:
            assert set(options) <= set(description.options), description.key
        if description.key == "op_mode":
            unknown = set(description.option_to_value.values()) - set(OP_MODE_REVERSE)
            assert not unknown, f"op_mode options without protocol code: {unknown}"


def test_translations_cover_all_entities() -> None:
    import json
    from pathlib import Path

    translations_dir = (
        Path(__file__).resolve().parents[2]
        / "custom_components"
        / "lwz_thz"
        / "translations"
    )
    for language_file in ("en.json", "de.json"):
        translations = json.loads((translations_dir / language_file).read_text())
        entity_names = translations["entity"]
        missing = [d.key for d in SENSORS if d.key not in entity_names["sensor"]]
        missing += [
            d.key for d in BINARY_SENSORS if d.key not in entity_names["binary_sensor"]
        ]
        missing += [d.key for d in NUMBERS if d.key not in entity_names["number"]]
        missing += [d.key for d in SELECTS if d.key not in entity_names["select"]]
        missing += [d.key for d in SWITCHES if d.key not in entity_names["switch"]]
        missing += [k for k in ("sync_clock",) if k not in entity_names["button"]]
        assert not missing, f"{language_file} missing entity names: {missing}"

        for description in SELECTS:
            states = entity_names["select"][description.key].get("state", {})
            missing_states = [o for o in description.options if o not in states]
            assert not missing_states, (
                f"{language_file} select {description.key} missing states: "
                f"{missing_states}"
            )


def test_compressor_start_sensors_enabled() -> None:
    # They show how a compressor start builds up and cost no extra telegram
    # (all from sHC1, which the status group reads anyway).
    by_key = {d.key: d for d in SENSORS}
    for key in ("hc1_integral_heat", "hc1_on_hysteresis_no", "hc1_off_hysteresis_no"):
        assert by_key[key].entity_registry_enabled_default, key


def test_control_params_disabled_by_default() -> None:
    control = (
        "p11_dhw_temp_manual",
        "p19_flow_proportion_hc1",
        "p21_hyst1",
        "p22_hyst2",
        "p23_hyst3",
        "p24_hyst4",
        "p25_hyst5",
        "p29_hyst_asymmetry",
        "p30_integral_component",
        "p49_summer_mode_temp",
        "p50_summer_mode_hysteresis",
        "p31_max_booster_stages_hc",
        "p32_hyst_dhw",
    )
    by_key = {d.key: d for d in NUMBERS}
    for key in control:
        assert not by_key[key].entity_registry_enabled_default, key


def test_stb_bit_is_booster_supply_not_a_fault() -> None:
    """The FHEM "STB" bit tracks booster_stage_1; it must not show as a problem."""
    from homeassistant.components.binary_sensor import BinarySensorDeviceClass

    [stb] = [d for d in BINARY_SENSORS if d.key == "stb"]
    assert stb.device_class is BinarySensorDeviceClass.POWER
    assert stb.translation_key == "stb"  # keeps unique_id and entity_id stable


def test_compressor_block_time_is_seconds() -> None:
    """The register counts seconds on 5.09 and 7.59 (FHEM logs, issue #10)."""
    from homeassistant.const import UnitOfTime

    [block] = [d for d in SENSORS if d.key == "comp_block_time"]
    assert block.native_unit_of_measurement == UnitOfTime.SECONDS
