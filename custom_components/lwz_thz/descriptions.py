"""Entity descriptions — HA presentation only, protocol facts live in thzprotocol.

Each description references a coordinator data key (``value_key``, format
``<block>.<field>``, ``energy.<meter>``, ``param.<key>``, ``value.<key>`` or
a derived ``clock.*`` key). A
consistency test asserts that every referenced key exists.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntityDescription,
)
from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.components.select import SelectEntityDescription
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.components.switch import SwitchEntityDescription
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfEnergy,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfPressure,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolumeFlowRate,
)

from .const import FEATURE_COOLING, FEATURE_HC2, FEATURE_SOLAR
from .thzprotocol.registers import ENERGY
from .thzprotocol.writeparams import WRITE_PARAMS

HC_OP_MODE_OPTIONS = ["normal", "setback", "standby", "restart"]
SEASON_OPTIONS = ["winter", "summer"]
OP_MODE_OPTIONS = [
    "automatic",
    "day",
    "setback",
    "dhw",
    "standby",
    "manual",
    "emergency",
]
FAN_STAGE_OPTIONS = ["stage_0", "stage_1", "stage_2", "stage_3"]
# p75 values 0..4 in this order; 3 and 4 need an optional module.
PASSIVE_COOLING_OPTIONS = [
    "off",
    "exhaust_air",
    "supply_air",
    "bypass",
    "summer_cassette",
]


@dataclass(frozen=True, kw_only=True)
class ThzSensorDescription(SensorEntityDescription):
    """Sensor description bound to a coordinator data key."""

    value_key: str
    feature: str | None = None


@dataclass(frozen=True, kw_only=True)
class ThzBinarySensorDescription(BinarySensorEntityDescription):
    """Binary sensor description bound to a coordinator data key."""

    value_key: str
    feature: str | None = None
    # (firmware prefix, value_key) pairs that replace value_key on that firmware.
    firmware_value_keys: tuple[tuple[str, str], ...] = ()

    def for_firmware(self, firmware: str) -> ThzBinarySensorDescription:
        """This description with the value key that fits the firmware."""
        for prefix, value_key in self.firmware_value_keys:
            if firmware.startswith(prefix):
                return replace(self, value_key=value_key)
        return self


def _temp(
    key: str,
    value_key: str,
    *,
    enabled: bool = True,
    feature: str | None = None,
) -> ThzSensorDescription:
    return ThzSensorDescription(
        key=key,
        translation_key=key,
        value_key=value_key,
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=enabled,
        feature=feature,
    )


def _compressor_speed(key: str) -> ThzSensorDescription:
    return ThzSensorDescription(
        key=key,
        translation_key=key,
        value_key=f"value.{key}",
        device_class=SensorDeviceClass.FREQUENCY,
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
        state_class=SensorStateClass.MEASUREMENT,
    )


def _airflow_setting(key: str) -> ThzSensorDescription:
    return ThzSensorDescription(
        key=key,
        translation_key=key,
        value_key=f"value.{key}",
        device_class=SensorDeviceClass.VOLUME_FLOW_RATE,
        native_unit_of_measurement=UnitOfVolumeFlowRate.CUBIC_METERS_PER_HOUR,
        entity_category=EntityCategory.DIAGNOSTIC,
    )


def _setting(
    key: str, unit: str | None = None, *, prefix: str = "value"
) -> ThzSensorDescription:
    """Read-only setup value: diagnostic, disabled until someone wants it."""
    device_class = None
    if unit == UnitOfTemperature.CELSIUS:
        device_class = SensorDeviceClass.TEMPERATURE
    elif unit in (
        UnitOfTime.SECONDS,
        UnitOfTime.MINUTES,
        UnitOfTime.HOURS,
        UnitOfTime.DAYS,
    ):
        device_class = SensorDeviceClass.DURATION
    return ThzSensorDescription(
        key=key,
        translation_key=key,
        value_key=f"{prefix}.{key}",
        device_class=device_class,
        native_unit_of_measurement=unit,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    )


_C = UnitOfTemperature.CELSIUS

# Issue #10, phase 3: FHEM's remaining setup values, read only.
_PHASE3_SETTINGS = (
    _setting("p03_room_temp_standby_hc1", _C),
    _setting("p03_room_temp_standby_hc1_summer", _C),
    _setting("p06_dhw_temp_standby", _C),
    _setting("p33_booster_timeout_dhw", UnitOfTime.MINUTES),
    _setting("p34_booster_dhw_temp", _C),
    _setting("p35_pasteurisation_interval", UnitOfTime.DAYS),
    _setting("p35_pasteurisation_temp", _C),
    _setting("p36_dhw_max_time", UnitOfTime.HOURS),
    _setting("p54_min_pump_cycles", "/d"),
    _setting("p55_max_pump_cycles", "/d"),
    _setting("p56_out_temp_max_pump_cycles", _C),
    _setting("p57_out_temp_min_pump_cycles", _C),
    _setting("p58_pump_start_suppress_temp", UnitOfTime.SECONDS),
    _setting("p76_room_sensor_correction", "K"),
    _setting("p77_out_temp_filter_time", UnitOfTime.HOURS),
    _setting("p78_dual_mode_point", _C),
    _setting("p79_booster_timeout_hc", UnitOfTime.MINUTES),
    _setting("p85_defrost_start_threshold", PERCENTAGE),
    _setting("p85_filter_speed", PERCENTAGE),
    _setting("p85_max_defrost_duration", UnitOfTime.MINUTES),
    _setting("p86_out_temp_correction", "K"),
    _setting("p99_dhw_max_flow_temp", _C),
    _setting("p99_fan_stage_party"),
    _setting("p99_frost_protection_boost", _C),
    _setting("p99_frost_protection_cancel", _C),
    _setting("p99_hc1_max_flow_temp", _C),
    _setting("p99_pump_rate_dhw", PERCENTAGE),
    _setting("p99_pump_rate_hc", PERCENTAGE),
    _setting("oven_fireplace_mode"),
    _setting("hum_protection"),
    _setting("set_humidity_min", PERCENTAGE),
    _setting("set_humidity_max", PERCENTAGE),
    _setting("output_increase", PERCENTAGE),
    _setting("output_reduction", PERCENTAGE),
)


def _pressure(key: str, value_key: str) -> ThzSensorDescription:
    return ThzSensorDescription(
        key=key,
        translation_key=key,
        value_key=value_key,
        device_class=SensorDeviceClass.PRESSURE,
        native_unit_of_measurement=UnitOfPressure.BAR,
        state_class=SensorStateClass.MEASUREMENT,
    )


def _power_kw(key: str, value_key: str) -> ThzSensorDescription:
    return ThzSensorDescription(
        key=key,
        translation_key=key,
        value_key=value_key,
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    )


def _percent(key: str, value_key: str, *, enabled: bool = True) -> ThzSensorDescription:
    return ThzSensorDescription(
        key=key,
        translation_key=key,
        value_key=value_key,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=enabled,
    )


def _fan_speed(
    key: str, value_key: str, *, enabled: bool = True
) -> ThzSensorDescription:
    # The unit reports revolutions per second, not per minute.
    return ThzSensorDescription(
        key=key,
        translation_key=key,
        value_key=value_key,
        device_class=SensorDeviceClass.FREQUENCY,
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=enabled,
    )


def _enum(
    key: str, value_key: str, options: list[str], *, feature: str | None = None
) -> ThzSensorDescription:
    return ThzSensorDescription(
        key=key,
        translation_key=key,
        value_key=value_key,
        device_class=SensorDeviceClass.ENUM,
        options=options,
        feature=feature,
    )


def _hours(key: str, value_key: str, *, enabled: bool = True) -> ThzSensorDescription:
    return ThzSensorDescription(
        key=key,
        translation_key=key,
        value_key=value_key,
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.HOURS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=enabled,
    )


def _diag(
    key: str, value_key: str, *, enabled: bool = False, unit: str | None = None
) -> ThzSensorDescription:
    return ThzSensorDescription(
        key=key,
        translation_key=key,
        value_key=value_key,
        native_unit_of_measurement=unit,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=enabled,
    )


def _energy(key: str, meter_key: str) -> ThzSensorDescription:
    unit = (
        UnitOfEnergy.KILO_WATT_HOUR
        if ENERGY[meter_key].unit == "kWh"
        else UnitOfEnergy.WATT_HOUR
    )
    return ThzSensorDescription(
        key=key,
        translation_key=key,
        value_key=f"energy.{meter_key}",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=unit,
        state_class=SensorStateClass.TOTAL_INCREASING,
    )


SENSORS: tuple[ThzSensorDescription, ...] = (
    # sGlobal — temperatures
    _temp("outside_temp", "sGlobal.outside_temp"),
    _temp("outside_temp_filtered", "sGlobal.outside_temp_filtered"),
    _temp("flow_temp", "sGlobal.flow_temp"),
    _temp("return_temp", "sGlobal.return_temp"),
    _temp("hot_gas_temp", "sGlobal.hot_gas_temp"),
    _temp("dhw_temp", "sGlobal.dhw_temp"),
    _temp("evaporator_temp", "sGlobal.evaporator_temp"),
    _temp("condenser_temp", "sGlobal.condenser_temp"),
    _temp("dew_point", "sGlobal.dew_point"),  # not on 7.x, see SGLOBAL_7X
    _temp("dew_point_hc1", "value.dew_point_hc1"),
    _temp("inside_temp", "sGlobal.inside_temp", enabled=False),
    _temp("collector_temp", "sGlobal.collector_temp", enabled=False),
    _temp("flow_temp_hc2", "sGlobal.flow_temp_hc2", enabled=False, feature=FEATURE_HC2),
    # sGlobal — humidity / pressure / power / flow
    ThzSensorDescription(
        key="rel_humidity",
        translation_key="rel_humidity",
        value_key="sGlobal.rel_humidity",
        device_class=SensorDeviceClass.HUMIDITY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    ThzSensorDescription(
        key="humidity_air_out",
        translation_key="humidity_air_out",
        value_key="sGlobal.humidity_air_out",
        device_class=SensorDeviceClass.HUMIDITY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    _pressure("pressure_low", "sGlobal.pressure_low"),
    _pressure("pressure_high", "sGlobal.pressure_high"),
    _pressure("pressure_hc_water", "sGlobal.pressure_hc_water"),
    _power_kw("actual_power_qc", "sGlobal.actual_power_qc"),
    _power_kw("actual_power_pel", "sGlobal.actual_power_pel"),
    # FHEM sHeatingRelPower (5.39 profile, issue #10): rises while a heating
    # demand builds up and falls once the compressor covers it.
    ThzSensorDescription(
        key="heating_rel_power",
        translation_key="heating_rel_power",
        value_key="value.heating_rel_power",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    ThzSensorDescription(
        key="compressor_rel_power",
        translation_key="compressor_rel_power",
        value_key="value.compressor_rel_power",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    _compressor_speed("compressor_speed_069c"),
    _compressor_speed("compressor_speed_069d"),
    ThzSensorDescription(
        key="flow_rate",
        translation_key="flow_rate",
        value_key="sGlobal.flow_rate",
        device_class=SensorDeviceClass.VOLUME_FLOW_RATE,
        native_unit_of_measurement=UnitOfVolumeFlowRate.LITERS_PER_MINUTE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    # sGlobal — ventilation
    _percent("output_ventilator_power", "sGlobal.output_ventilator_power"),
    _percent("input_ventilator_power", "sGlobal.input_ventilator_power"),
    _percent("main_ventilator_power", "sGlobal.main_ventilator_power", enabled=False),
    _fan_speed("output_ventilator_speed", "sGlobal.output_ventilator_speed"),
    _fan_speed("input_ventilator_speed", "sGlobal.input_ventilator_speed"),
    _fan_speed("main_ventilator_speed", "sGlobal.main_ventilator_speed", enabled=False),
    # sHC1
    _temp("hc1_heat_set_temp", "sHC1.heat_set_temp"),
    # Actual HC temperature the controller compares with heat_set_temp, a mix
    # of return and flow temperature weighted by p19 (issue #10).
    _temp("hc1_heat_temp", "sHC1.heat_temp"),
    _temp("hc1_room_set_temp", "sHC1.room_set_temp"),
    _temp("hc1_inside_temp_rc", "sHC1.inside_temp_rc"),
    _enum("hc1_season_mode", "sHC1.season_mode", SEASON_OPTIONS),
    _enum("hc1_op_mode", "sHC1.hc_op_mode", HC_OP_MODE_OPTIONS),
    # How a compressor start builds up: the integral runs towards minus or
    # plus p30 (= sHC1.integral_switch, so no entity of its own) and resets
    # when a stage switches; the hysteresis steps flip at start and stop.
    ThzSensorDescription(
        key="hc1_integral_heat",
        translation_key="hc1_integral_heat",
        value_key="sHC1.integral_heat",
        native_unit_of_measurement="K·min",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    _diag("hc1_on_hysteresis_no", "sHC1.on_hysteresis_no", enabled=True),
    _diag("hc1_off_hysteresis_no", "sHC1.off_hysteresis_no", enabled=True),
    _diag("hc1_booster_stage", "sHC1.hc_booster_stage"),
    # sDHW
    _temp("dhw_set_temp", "sDHW.dhw_set_temp"),
    _enum("dhw_op_mode", "sDHW.dhw_op_mode", HC_OP_MODE_OPTIONS),
    _diag("dhw_booster_stage", "sDHW.dhw_booster_stage"),
    # sControl
    _diag("heat_request", "sControl.heat_request", enabled=True),
    _diag("hc_stage", "sControl.hc_stage"),
    _diag("dhw_stage", "sControl.dhw_stage"),
    # Seconds, not minutes: FHEM logs of a LWZ 304 Trend (5.09) count down
    # 1199 -> 899 -> 599 -> 299 at 5-minute polls; a THZ 504 (7.59) the same.
    ThzSensorDescription(
        key="comp_block_time",
        translation_key="comp_block_time",
        value_key="sControl.comp_block_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.MINUTES,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
    # sFan
    ThzSensorDescription(
        key="airflow_inlet",
        translation_key="airflow_inlet",
        value_key="sFan.fanstage_airflow_inlet",
        device_class=SensorDeviceClass.VOLUME_FLOW_RATE,
        native_unit_of_measurement=UnitOfVolumeFlowRate.CUBIC_METERS_PER_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    ThzSensorDescription(
        key="airflow_outlet",
        translation_key="airflow_outlet",
        value_key="sFan.fanstage_airflow_outlet",
        device_class=SensorDeviceClass.VOLUME_FLOW_RATE,
        native_unit_of_measurement=UnitOfVolumeFlowRate.CUBIC_METERS_PER_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    # Fan stage airflows p37..p42 (read-only commissioning values)
    _airflow_setting("p37_airflow_inlet_stage1"),
    _airflow_setting("p38_airflow_inlet_stage2"),
    _airflow_setting("p39_airflow_inlet_stage3"),
    _airflow_setting("p40_airflow_outlet_stage1"),
    _airflow_setting("p41_airflow_outlet_stage2"),
    _airflow_setting("p42_airflow_outlet_stage3"),
    *_PHASE3_SETTINGS,
    # sHistory — operating hours
    _hours("hours_compressor_heating", "sHistory.compressor_heating"),
    _hours("hours_compressor_cooling", "sHistory.compressor_cooling", enabled=False),
    _hours("hours_compressor_dhw", "sHistory.compressor_dhw"),
    _hours("hours_booster_dhw", "sHistory.booster_dhw"),
    _hours("hours_booster_heating", "sHistory.booster_heating"),
    # sLast10errors
    _diag("number_of_faults", "sLast10errors.number_of_faults", enabled=True),
    _diag("last_fault", "sLast10errors.fault0_code", enabled=True),
    # sTimedate — device clock (the time programs run on it)
    ThzSensorDescription(
        key="device_clock",
        translation_key="device_clock",
        value_key="clock.device_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ThzSensorDescription(
        key="clock_offset",
        translation_key="clock_offset",
        value_key="clock.offset",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # sHC2 (feature-gated; flow temp comes from sGlobal.flow_temp_hc2)
    _temp("hc2_heat_set_temp", "sHC2.heat_set_temp", feature=FEATURE_HC2),
    _temp("hc2_heat_temp", "sHC2.heat_temp", feature=FEATURE_HC2),
    _enum("hc2_op_mode", "sHC2.hc_op_mode", HC_OP_MODE_OPTIONS, feature=FEATURE_HC2),
    # sSol (feature-gated)
    _temp("solar_collector_temp", "sSol.collector_temp", feature=FEATURE_SOLAR),
    _temp("solar_dhw_temp", "sSol.dhw_temp", feature=FEATURE_SOLAR),
    _temp("solar_flow_temp", "sSol.flow_temp", feature=FEATURE_SOLAR),
    # Energy / heat meters (energy dashboard: use the electricity totals)
    _energy("energy_heat_hc_day", "heat_hc_day"),
    _energy("energy_heat_hc_total", "heat_hc_total"),
    _energy("energy_heat_dhw_day", "heat_dhw_day"),
    _energy("energy_heat_dhw_total", "heat_dhw_total"),
    _energy("energy_heat_recovered_day", "heat_recovered_day"),
    _energy("energy_heat_recovered_total", "heat_recovered_total"),
    _energy("energy_electr_hc_day", "electr_hc_day"),
    _energy("energy_electr_hc_total", "electr_hc_total"),
    _energy("energy_electr_dhw_day", "electr_dhw_day"),
    _energy("energy_electr_dhw_total", "electr_dhw_total"),
    _energy("energy_boost_dhw_total", "boost_dhw_total"),
    _energy("energy_boost_hc_total", "boost_hc_total"),
    replace(_energy("energy_cool_hc_total", "cool_hc_total"), feature=FEATURE_COOLING),
)


def _binary(
    key: str,
    value_key: str,
    *,
    device_class: BinarySensorDeviceClass | None = None,
    enabled: bool = True,
    diagnostic: bool = False,
    feature: str | None = None,
    firmware_value_keys: tuple[tuple[str, str], ...] = (),
) -> ThzBinarySensorDescription:
    return ThzBinarySensorDescription(
        key=key,
        translation_key=key,
        value_key=value_key,
        device_class=device_class,
        entity_registry_enabled_default=enabled,
        entity_category=EntityCategory.DIAGNOSTIC if diagnostic else None,
        feature=feature,
        firmware_value_keys=firmware_value_keys,
    )


_RUNNING = BinarySensorDeviceClass.RUNNING
_PROBLEM = BinarySensorDeviceClass.PROBLEM

BINARY_SENSORS: tuple[ThzBinarySensorDescription, ...] = (
    # sGlobal — actuator bits
    # The sGlobal layout is FHEM's 4.39/5.39 profile. Firmware 7.x (Tecalor
    # THZ 5.5 eco, issue #3) keeps bit 47.3 set while the compressor stands
    # still; the front-display bit follows it there. On 5.09 both bits agree
    # with the electrical power, so 4.x/5.x stay on sGlobal.
    _binary(
        "compressor",
        "sGlobal.compressor",
        device_class=_RUNNING,
        firmware_value_keys=(("7.", "sDisplay.compressor"),),
    ),
    _binary(
        "heating_circuit_pump", "sGlobal.heating_circuit_pump", device_class=_RUNNING
    ),
    _binary("dhw_pump", "sGlobal.dhw_pump", device_class=_RUNNING),
    _binary(
        "solar_pump", "sGlobal.solar_pump", device_class=_RUNNING, feature=FEATURE_SOLAR
    ),
    _binary("booster_stage_1", "sGlobal.booster_stage_1", device_class=_RUNNING),
    _binary(
        "booster_stage_2",
        "sGlobal.booster_stage_2",
        device_class=_RUNNING,
        enabled=False,
    ),
    _binary(
        "booster_stage_3",
        "sGlobal.booster_stage_3",
        device_class=_RUNNING,
        enabled=False,
    ),
    _binary("diverter_valve", "sGlobal.diverter_valve", enabled=False),
    _binary("heat_pipe_valve", "sGlobal.heat_pipe_valve", enabled=False),
    _binary("mixer_open", "sGlobal.mixer_open", enabled=False),
    _binary("mixer_closed", "sGlobal.mixer_closed", enabled=False),
    _binary("evu_release", "sGlobal.evu_release"),
    _binary(
        "window_open",
        "sGlobal.window_open",
        device_class=BinarySensorDeviceClass.WINDOW,
    ),
    _binary("quick_air_vent", "sGlobal.quick_air_vent", enabled=False),
    _binary("oven_fireplace", "sGlobal.oven_fireplace", enabled=False),
    # FHEM calls this bit "STB" (Sicherheitstemperaturbegrenzer), but it is not a
    # fault flag: it follows booster_stage_1 to the poll (2026-11-15: both on
    # 13:31:39-16:16:30) while the booster drew power. It reads as "the booster
    # circuit behind the STB is supplied". A tripped STB would show up as a
    # booster stage on with this bit off.
    _binary(
        "stb",
        "sGlobal.stb",
        device_class=BinarySensorDeviceClass.POWER,
        diagnostic=True,
    ),
    _binary(
        "high_pressure_sensor",
        "sGlobal.high_pressure_sensor",
        diagnostic=True,
        enabled=False,
    ),
    _binary(
        "low_pressure_sensor",
        "sGlobal.low_pressure_sensor",
        diagnostic=True,
        enabled=False,
    ),
    _binary(
        "evaporator_ice_monitor",
        "sGlobal.evaporator_ice_monitor",
        device_class=BinarySensorDeviceClass.COLD,
        diagnostic=True,
    ),
    _binary("signal_anode", "sGlobal.signal_anode", diagnostic=True, enabled=False),
    # sDisplay — front panel indicators
    _binary("display_filter", "sDisplay.filter_both", device_class=_PROBLEM),
    _binary(
        "display_filter_up",
        "sDisplay.filter_up",
        device_class=_PROBLEM,
        diagnostic=True,
        enabled=False,
    ),
    _binary(
        "display_filter_down",
        "sDisplay.filter_down",
        device_class=_PROBLEM,
        diagnostic=True,
        enabled=False,
    ),
    _binary("display_service", "sDisplay.service", device_class=_PROBLEM),
    _binary("display_defrost", "sDisplay.defrost", device_class=_RUNNING),
    _binary(
        "display_cooling", "sDisplay.cooling", device_class=_RUNNING, enabled=False
    ),
    _binary("display_heating_hc", "sDisplay.heating_hc", device_class=_RUNNING),
    _binary("display_heating_dhw", "sDisplay.heating_dhw", device_class=_RUNNING),
    _binary(
        "display_booster_hc",
        "sDisplay.booster_hc",
        device_class=_RUNNING,
        enabled=False,
    ),
    _binary("display_vent_stage", "sDisplay.vent_stage", enabled=False),
    _binary(
        "display_switching_prog",
        "sDisplay.switching_prog",
        diagnostic=True,
        enabled=False,
    ),
)


@dataclass(frozen=True, kw_only=True)
class ThzNumberDescription(NumberEntityDescription):
    """Number description bound to a writable parameter."""

    param_key: str
    value_key: str
    feature: str | None = None


@dataclass(frozen=True, kw_only=True)
class ThzSelectDescription(SelectEntityDescription):
    """Select description bound to a writable parameter.

    ``option_to_value`` maps the HA option string to the raw value the
    protocol layer expects (and returns on read-back).
    """

    param_key: str
    value_key: str
    option_to_value: dict[str, float | str]
    feature: str | None = None
    # (firmware prefix, options) pairs that narrow the options on that firmware.
    firmware_options: tuple[tuple[str, tuple[str, ...]], ...] = ()

    def for_firmware(self, firmware: str) -> ThzSelectDescription:
        """This description with the options the firmware accepts."""
        for prefix, options in self.firmware_options:
            if firmware.startswith(prefix):
                return replace(
                    self,
                    options=list(options),
                    option_to_value={
                        option: self.option_to_value[option] for option in options
                    },
                )
        return self


@dataclass(frozen=True, kw_only=True)
class ThzSwitchDescription(SwitchEntityDescription):
    """On/off parameter (register value 0/1) exposed as a switch."""

    param_key: str
    value_key: str
    feature: str | None = None


def _setpoint(
    key: str,
    *,
    category: EntityCategory | None = None,
    feature: str | None = None,
) -> ThzNumberDescription:
    param = WRITE_PARAMS[key]
    return ThzNumberDescription(
        key=key,
        translation_key=key,
        param_key=key,
        value_key=f"param.{key}",
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=param.min,
        native_max_value=param.max,
        native_step=param.step,
        mode=NumberMode.BOX,
        entity_category=category,
        feature=feature,
    )


def _duration_number(key: str) -> ThzNumberDescription:
    param = WRITE_PARAMS[key]
    return ThzNumberDescription(
        key=key,
        translation_key=key,
        param_key=key,
        value_key=f"param.{key}",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        native_min_value=param.min,
        native_max_value=param.max,
        native_step=param.step,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
    )


def _stage_select(
    key: str, *, category: EntityCategory | None = None
) -> ThzSelectDescription:
    return ThzSelectDescription(
        key=key,
        translation_key=key,
        param_key=key,
        value_key=f"param.{key}",
        options=FAN_STAGE_OPTIONS,
        option_to_value={
            option: index for index, option in enumerate(FAN_STAGE_OPTIONS)
        },
        entity_category=category,
    )


def _curve_param(
    key: str, *, unit: str | None = None, feature: str | None = None
) -> ThzNumberDescription:
    param = WRITE_PARAMS[key]
    return ThzNumberDescription(
        key=key,
        translation_key=key,
        param_key=key,
        value_key=f"param.{key}",
        native_unit_of_measurement=unit,
        native_min_value=param.min,
        native_max_value=param.max,
        native_step=param.step,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        feature=feature,
    )


def _control_param(
    key: str,
    *,
    unit: str | None = None,
    device_class: NumberDeviceClass | None = None,
) -> ThzNumberDescription:
    """Control parameter: polled, but disabled until someone opts in to write."""
    param = WRITE_PARAMS[key]
    return ThzNumberDescription(
        key=key,
        translation_key=key,
        param_key=key,
        value_key=f"param.{key}",
        device_class=device_class,
        native_unit_of_measurement=unit,
        native_min_value=param.min,
        native_max_value=param.max,
        native_step=param.step,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
    )


_CELSIUS = {
    "unit": UnitOfTemperature.CELSIUS,
    "device_class": NumberDeviceClass.TEMPERATURE,
}

NUMBERS: tuple[ThzNumberDescription, ...] = (
    _setpoint("p01_room_temp_day"),
    _setpoint("p02_room_temp_night"),
    _setpoint("p04_dhw_temp_day"),
    _setpoint("p05_dhw_temp_night"),
    # Room setpoints HC1 in summer mode (issue #10)
    _setpoint("p01_room_temp_day_summer", category=EntityCategory.CONFIG),
    _setpoint("p02_room_temp_night_summer", category=EntityCategory.CONFIG),
    _duration_number("p43_unsched_vent_stage3"),
    _duration_number("p44_unsched_vent_stage2"),
    _duration_number("p45_unsched_vent_stage1"),
    _duration_number("p46_unsched_vent_stage0"),
    # Heating curve
    _curve_param("p13_gradient_hc1"),
    _curve_param("p14_low_end_hc1", unit="K"),
    _curve_param("p15_room_influence_hc1", unit=PERCENTAGE),
    # Control parameters (disabled by default)
    _control_param("p11_dhw_temp_manual", **_CELSIUS),
    _control_param("p19_flow_proportion_hc1", unit=PERCENTAGE),
    _control_param("p21_hyst1", unit="K"),
    _control_param("p22_hyst2", unit="K"),
    _control_param("p23_hyst3", unit="K"),
    _control_param("p24_hyst4", unit="K"),
    _control_param("p25_hyst5", unit="K"),
    _control_param("p29_hyst_asymmetry"),
    _control_param("p30_integral_component", unit="K·min"),
    _control_param("p49_summer_mode_temp", **_CELSIUS),
    _control_param("p50_summer_mode_hysteresis", unit="K"),
    _control_param("p31_max_booster_stages_hc"),
    _control_param("p32_hyst_dhw", unit="K"),
    # Active cooling HC1 (issue #10)
    _setpoint("p99_cooling_hc1_set_temp", feature=FEATURE_COOLING),
    _curve_param("p99_cooling_hc1_hyst_flow_temp", unit="K", feature=FEATURE_COOLING),
    _curve_param("p99_cooling_hc1_hyst_room_temp", unit="K", feature=FEATURE_COOLING),
    # Solar
    ThzNumberDescription(
        key="p83_dhw_temp_solar",
        translation_key="p83_dhw_temp_solar",
        param_key="p83_dhw_temp_solar",
        value_key="param.p83_dhw_temp_solar",
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=WRITE_PARAMS["p83_dhw_temp_solar"].min,
        native_max_value=WRITE_PARAMS["p83_dhw_temp_solar"].max,
        native_step=WRITE_PARAMS["p83_dhw_temp_solar"].step,
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        feature=FEATURE_SOLAR,
    ),
)

SELECTS: tuple[ThzSelectDescription, ...] = (
    ThzSelectDescription(
        key="op_mode",
        translation_key="op_mode",
        param_key="op_mode",
        value_key="param.op_mode",
        options=OP_MODE_OPTIONS,
        option_to_value={mode: mode for mode in OP_MODE_OPTIONS},
    ),
    _stage_select("p07_fan_stage_day"),
    _stage_select("p08_fan_stage_night"),
    _stage_select("p09_fan_stage_standby", category=EntityCategory.CONFIG),
    _stage_select("p99_start_unsched_vent"),
    ThzSelectDescription(
        key="p75_passive_cooling",
        translation_key="p75_passive_cooling",
        param_key="p75_passive_cooling",
        value_key="param.p75_passive_cooling",
        options=PASSIVE_COOLING_OPTIONS,
        option_to_value={
            option: index for index, option in enumerate(PASSIVE_COOLING_OPTIONS)
        },
        entity_category=EntityCategory.CONFIG,
        # FHEM's 4.39 profile stops at 2 (no bypass / summer cassette).
        firmware_options=(("4.", tuple(PASSIVE_COOLING_OPTIONS[:3])),),
    ),
)

SWITCHES: tuple[ThzSwitchDescription, ...] = (
    ThzSwitchDescription(
        key="p80_enable_solar",
        translation_key="p80_enable_solar",
        param_key="p80_enable_solar",
        value_key="param.p80_enable_solar",
        entity_category=EntityCategory.CONFIG,
        feature=FEATURE_SOLAR,
    ),
    ThzSwitchDescription(
        key="p89_dhw_eco",
        translation_key="p89_dhw_eco",
        param_key="p89_dhw_eco",
        value_key="param.p89_dhw_eco",
        entity_category=EntityCategory.CONFIG,
    ),
    ThzSwitchDescription(
        key="p99_cooling_hc1_switch",
        translation_key="p99_cooling_hc1_switch",
        param_key="p99_cooling_hc1_switch",
        value_key="param.p99_cooling_hc1_switch",
        feature=FEATURE_COOLING,
    ),
)
