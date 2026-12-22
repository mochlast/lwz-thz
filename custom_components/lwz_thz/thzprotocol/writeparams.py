"""Writable parameters (FHEM %sets439539common, practice subset).

Each parameter is a standalone 3-byte register: a GET on ``command`` returns
the current value at payload nibble 8 (after checksum + echo), a SET frame
carries ``command + encoded value`` with header 01 80 (FHEM THZ_Set: value
substituted at parse offset - 2). Adding a parameter later is one
``WriteParamDef`` line plus an entity description.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from .datatypes import hex2int
from .mappings import OP_MODE, OP_MODE_REVERSE


class WriteType(StrEnum):
    """Value codec, named after the FHEM set types."""

    TEMP5 = "5temp"  # value * 10, 4 nibbles, signed
    GRADIENT6 = "6gradient"  # value * 100, 4 nibbles, unsigned
    CLEAN1 = "1clean"  # integer, 4 nibbles
    CLEAN0 = "0clean"  # integer, 2 nibbles
    OPMODE2 = "2opmode"  # named operating mode, 2 nibbles
    TEMP4 = (
        "4temp"  # signed, 4 nibbles / 2560 (tenths of K in the high byte); read only
    )


_VALUE_NIBBLES = {
    WriteType.TEMP5: 4,
    WriteType.GRADIENT6: 4,
    WriteType.CLEAN1: 4,
    WriteType.CLEAN0: 2,
    WriteType.OPMODE2: 2,
    WriteType.TEMP4: 4,
}


@dataclass(frozen=True, slots=True)
class WriteParamDef:
    """One writable register."""

    key: str
    command: str  # 3-byte register address, hex
    type: WriteType
    min: float = 0
    max: float = 0
    step: float = 1
    # Read-only values (FHEM getsonly) share the register layout but are
    # never written.
    writable: bool = True


def encode_value(param: WriteParamDef, value: float | str) -> str:
    """Validate and encode a value into the hex field of a SET frame."""
    if not param.writable:
        raise ValueError(f"{param.key}: read-only register")
    if param.type is WriteType.OPMODE2:
        if not isinstance(value, str) or value not in OP_MODE_REVERSE:
            raise ValueError(
                f"{param.key}: unknown mode {value!r}, "
                f"expected one of {sorted(OP_MODE_REVERSE)}"
            )
        return f"{OP_MODE_REVERSE[value]:02X}"

    number = float(value)
    if not param.min <= number <= param.max:
        raise ValueError(
            f"{param.key}: value {number} outside range {param.min}..{param.max}"
        )
    if param.type is WriteType.TEMP5:
        return f"{round(number * 10) & 0xFFFF:04X}"
    if param.type is WriteType.GRADIENT6:
        return f"{round(number * 100) & 0xFFFF:04X}"
    if param.type is WriteType.CLEAN1:
        return f"{round(number) & 0xFFFF:04X}"
    if param.type is WriteType.TEMP4:
        raise ValueError(f"{param.key}: 4temp registers are read only here")
    return f"{round(number) & 0xFF:02X}"  # CLEAN0


def decode_value(param: WriteParamDef, payload: bytes) -> float | int | str:
    """Decode the current value from a GET response payload."""
    payload_hex = payload.hex().upper()
    raw = payload_hex[8 : 8 + _VALUE_NIBBLES[param.type]]
    if param.type is WriteType.OPMODE2:
        code = int(raw, 16)
        return OP_MODE.get(code, f"unknown_{code}")
    if param.type is WriteType.TEMP5:
        return hex2int(raw) / 10
    if param.type is WriteType.GRADIENT6:
        return int(raw, 16) / 100
    if param.type is WriteType.TEMP4:
        return round(hex2int(raw) / 2560, 2)
    if param.type is WriteType.CLEAN1:
        return hex2int(raw)
    return int(raw, 16)  # CLEAN0


def values_match(
    param: WriteParamDef, requested: float | str, readback: object
) -> bool:
    """Compare a requested value with the read-back at register resolution."""
    if param.type is WriteType.OPMODE2:
        return readback == requested
    if not isinstance(readback, int | float):
        return False
    if param.type is WriteType.TEMP5:
        return round(float(readback) * 10) == round(float(requested) * 10)
    if param.type is WriteType.GRADIENT6:
        return round(float(readback) * 100) == round(float(requested) * 100)
    return round(float(readback)) == round(float(requested))


# Practice set. Commands come from FHEM %sets439539common, but the min/max
# ranges follow the Stiebel Eltron operating manuals ("Menüstruktur" tables of
# LWZ 304 Integral/Trend, LWZ 304/404 SOL and LWZ 5/8 CS Premium — all three
# agree). FHEM's hand-set argMin/argMax are narrower in several places; its
# DHW cap of 55 °C is the temperature the unit reaches in normal operation,
# not the settable range, which is 10..65 °C on every documented model.
WRITE_PARAMS: dict[str, WriteParamDef] = {
    param.key: param
    for param in (
        WriteParamDef("op_mode", "0A0112", WriteType.OPMODE2),
        WriteParamDef("p01_room_temp_day", "0B0005", WriteType.TEMP5, 10, 32, 0.1),
        WriteParamDef("p02_room_temp_night", "0B0008", WriteType.TEMP5, 10, 32, 0.1),
        WriteParamDef("p04_dhw_temp_day", "0A0013", WriteType.TEMP5, 10, 65, 0.1),
        WriteParamDef("p05_dhw_temp_night", "0A05BF", WriteType.TEMP5, 10, 65, 0.1),
        WriteParamDef("p07_fan_stage_day", "0A056C", WriteType.CLEAN1, 0, 3),
        WriteParamDef("p08_fan_stage_night", "0A056D", WriteType.CLEAN1, 0, 3),
        WriteParamDef("p09_fan_stage_standby", "0A056F", WriteType.CLEAN1, 0, 3),
        # Watch the numbering twist: p43 = duration for stage 3 ... p46 = stage 0.
        WriteParamDef(
            "p43_unsched_vent_stage3", "0A0574", WriteType.CLEAN1, 0, 1000, 5
        ),
        WriteParamDef(
            "p44_unsched_vent_stage2", "0A0573", WriteType.CLEAN1, 0, 1000, 5
        ),
        WriteParamDef(
            "p45_unsched_vent_stage1", "0A0572", WriteType.CLEAN1, 0, 1000, 5
        ),
        WriteParamDef(
            "p46_unsched_vent_stage0", "0A0571", WriteType.CLEAN1, 0, 1000, 5
        ),
        WriteParamDef("p99_start_unsched_vent", "0A05DD", WriteType.CLEAN1, 0, 3),
        # Heating curve parameters (used by the heating-curve card).
        WriteParamDef("p13_gradient_hc1", "0B010E", WriteType.GRADIENT6, 0, 5, 0.01),
        WriteParamDef("p14_low_end_hc1", "0B059E", WriteType.TEMP5, 0, 20, 0.1),
        WriteParamDef("p15_room_influence_hc1", "0B010F", WriteType.CLEAN0, 0, 100, 1),
        # Control parameters: when the compressor starts and stops. Unlike
        # the setpoints above, FHEM and the manual (Bedienung LWZ 304 Integral/
        # Trend, 404 Trend, A 312030-38606-9039, "Menüstruktur") are both
        # consulted and the narrower range wins — these are not everyday
        # settings, and the firmware may refuse values its display offers.
        # Manual 10..65 °C, FHEM 10..55 °C like its other DHW setpoints.
        WriteParamDef("p11_dhw_temp_manual", "0A0580", WriteType.TEMP5, 10, 55, 0.1),
        # Weight of the flow (vs. return) temperature in the heating-circuit
        # actual value the hysteresis and integral work on. Both 0..100 %.
        WriteParamDef("p19_flow_proportion_hc1", "0B059D", WriteType.CLEAN1, 0, 100),
        # Below setpoint - Hyst1 the next stage switches on (stage 1 is the
        # compressor, then the boosters), - Hyst1 - Hyst2 one more. Manual
        # and FHEM agree: 0..10 K for 1..2, 0..5 K for 3..5.
        WriteParamDef("p21_hyst1", "0A05C0", WriteType.TEMP5, 0, 10, 0.1),
        WriteParamDef("p22_hyst2", "0A05C1", WriteType.TEMP5, 0, 10, 0.1),
        WriteParamDef("p23_hyst3", "0A05C2", WriteType.TEMP5, 0, 5, 0.1),
        WriteParamDef("p24_hyst4", "0A05C3", WriteType.TEMP5, 0, 5, 0.1),
        WriteParamDef("p25_hyst5", "0A05C4", WriteType.TEMP5, 0, 5, 0.1),
        # Divides the hysteresis above the setpoint (switch-off side). 1..5.
        WriteParamDef("p29_hyst_asymmetry", "0A05C5", WriteType.CLEAN1, 1, 5),
        # Threshold of the heating integral in K·min: when sHC1.integral_heat
        # reaches it, one stage switches up or down and the integral resets.
        # sHC1.integral_switch mirrors it. Manual 1..999, FHEM 10..999.
        WriteParamDef("p30_integral_component", "0A0162", WriteType.CLEAN1, 10, 999),
        # Manual 10..25 °C, FHEM 10..24 °C.
        WriteParamDef("p49_summer_mode_temp", "0A0116", WriteType.TEMP5, 10, 24, 0.1),
        # Manual 1..7 K; FHEM 0.5..5 K (set table) and 1..5 K (pHeat2).
        WriteParamDef(
            "p50_summer_mode_hysteresis", "0A05A2", WriteType.TEMP5, 1, 5, 0.1
        ),
        # Passive cooling: 0 off, 1 exhaust air, 2 supply air, 3 bypass module,
        # 4 summer cassette (manual LWZ 304/404 Trend, "Passivkühlung").
        # FHEM: 0..2 on the 4.39 profile, 0..4 on 5.39. Checked on a LWZ 304
        # Trend (5.09): 1 shows ABLÜFTEN and 2 ZULÜFTEN on the display.
        WriteParamDef("p75_passive_cooling", "0A0575", WriteType.CLEAN1, 0, 4),
        # Solar (issue #5). Both answer on units without a solar circuit too.
        WriteParamDef("p80_enable_solar", "0A03C1", WriteType.CLEAN1, 0, 1),
        WriteParamDef("p83_dhw_temp_solar", "0A05BE", WriteType.TEMP5, 10, 75, 0.1),
        # Room setpoints HC1 while the unit is in summer mode (issue #10).
        # FHEM %sets439539common, range 12..32 °C. Confirmed on a THZ 504
        # (7.59): 0B0569 -> 00D2 = 21.0 °C, 0B056B -> 012C = 30.0 °C.
        WriteParamDef(
            "p01_room_temp_day_summer", "0B0569", WriteType.TEMP5, 12, 32, 0.1
        ),
        WriteParamDef(
            "p02_room_temp_night_summer", "0B056B", WriteType.TEMP5, 12, 32, 0.1
        ),
        # Active cooling HC1 (FHEM %sets539only, issue #10). Only units that
        # can cool (THZ/LWZ 504 ...) use them; polled behind the cooling
        # option. Ranges are FHEM's. Read on a THZ 504 (7.59): switch 0,
        # setpoint 19.0 °C, flow hysteresis 3.0 K, room hysteresis 1.5 K.
        WriteParamDef("p99_cooling_hc1_switch", "0B0287", WriteType.CLEAN1, 0, 1),
        WriteParamDef(
            "p99_cooling_hc1_set_temp", "0B0582", WriteType.TEMP5, 12, 27, 0.1
        ),
        WriteParamDef(
            "p99_cooling_hc1_hyst_flow_temp", "0B0583", WriteType.TEMP5, 0.5, 5, 0.1
        ),
        WriteParamDef(
            "p99_cooling_hc1_hyst_room_temp", "0B0584", WriteType.TEMP5, 0.5, 3, 0.1
        ),
        # Issue #10, phase 2. p31: booster stages heating may use, FHEM 0..3
        # (THZ 504: 1). p32: DHW hysteresis; FHEM set table 0..10 K, its
        # pDHW block 2..10 K - the narrower wins (THZ 504: 3.0 K).
        WriteParamDef("p31_max_booster_stages_hc", "0A059F", WriteType.CLEAN1, 0, 3),
        WriteParamDef("p32_hyst_dhw", "0A0140", WriteType.TEMP5, 2, 10, 0.1),
        # DHW eco mode, 0/1 (THZ 504: 0).
        WriteParamDef("p89_dhw_eco", "0A058D", WriteType.CLEAN1, 0, 1),
    )
}

# Writable parameters that belong to the active cooling option.
COOLING_PARAMS: frozenset[str] = frozenset(
    {
        "p99_cooling_hc1_switch",
        "p99_cooling_hc1_set_temp",
        "p99_cooling_hc1_hyst_flow_temp",
        "p99_cooling_hc1_hyst_room_temp",
    }
)

# Read-only single-register values (FHEM %getsonly539), polled with the
# status blocks. FHEM types them 1clean, unit %.
STATUS_VALUES: dict[str, WriteParamDef] = {
    param.key: param
    for param in (
        # THZ 504 (7.59): 0A069A -> 0025 = 37 %.
        WriteParamDef("heating_rel_power", "0A069A", WriteType.CLEAN1, writable=False),
        # FHEM sComprRelPower. THZ 504: 0A069B -> 0010 = 16 %.
        WriteParamDef(
            "compressor_rel_power", "0A069B", WriteType.CLEAN1, writable=False
        ),
        # Compressor speed in Hz. FHEM calls 069C "sComprRotUnlimit" and 069D
        # "sComprRotLimit"; a THZ 504 user's charts suggest the names are
        # swapped (069D at times above 069C, 069C jumps to 50 Hz at start).
        # The keys stay neutral until that is settled.
        WriteParamDef(
            "compressor_speed_069c", "0A069C", WriteType.CLEAN1, writable=False
        ),
        WriteParamDef(
            "compressor_speed_069d", "0A069D", WriteType.CLEAN1, writable=False
        ),
        # FHEM sDewPointHC1 (getsonly539): the dew point the display shows
        # as "Taupunkttemp. HK1"; on 7.x sGlobal no longer carries it.
        WriteParamDef("dew_point_hc1", "0B0264", WriteType.TEMP5, writable=False),
        # Issue #10, phase 3 (FHEM sOutputIncrease / sOutputReduction, %).
        WriteParamDef("output_increase", "0A06A5", WriteType.CLEAN1, writable=False),
        WriteParamDef("output_reduction", "0A06A4", WriteType.CLEAN1, writable=False),
    )
}

# Read-only settings, polled hourly in their own group: setup values that
# rarely change. Shown, not written - no range research, no EEPROM writes.
# The fan stage airflows p37..p42 are commissioning values (set to the
# ducts by the installer). THZ 504 (7.59): 120/145/247 m3/h supply,
# 132/153/260 m3/h extract. The rest is FHEM's 4.39/5.39 set table
# (issue #10, phase 3); values in the comments are the THZ 504's.
SETTING_VALUES: dict[str, WriteParamDef] = {
    param.key: param
    for param in (
        WriteParamDef(
            "p37_airflow_inlet_stage1", "0A0576", WriteType.CLEAN1, writable=False
        ),
        WriteParamDef(
            "p38_airflow_inlet_stage2", "0A0577", WriteType.CLEAN1, writable=False
        ),
        WriteParamDef(
            "p39_airflow_inlet_stage3", "0A0578", WriteType.CLEAN1, writable=False
        ),
        WriteParamDef(
            "p40_airflow_outlet_stage1", "0A0579", WriteType.CLEAN1, writable=False
        ),
        WriteParamDef(
            "p41_airflow_outlet_stage2", "0A057A", WriteType.CLEAN1, writable=False
        ),
        WriteParamDef(
            "p42_airflow_outlet_stage3", "0A057B", WriteType.CLEAN1, writable=False
        ),
        *(
            WriteParamDef(key, command, write_type, writable=False)
            for key, command, write_type in (
                ("p03_room_temp_standby_hc1", "0B013D", WriteType.TEMP5),  # 10 °C
                ("p03_room_temp_standby_hc1_summer", "0B056A", WriteType.TEMP5),
                ("p06_dhw_temp_standby", "0A0581", WriteType.TEMP5),  # 10 °C
                ("p33_booster_timeout_dhw", "0A0588", WriteType.CLEAN1),  # 180 min
                ("p34_booster_dhw_temp", "0A0589", WriteType.TEMP5),  # -10 °C
                ("p35_pasteurisation_interval", "0A0586", WriteType.CLEAN1),  # 30 d
                ("p35_pasteurisation_temp", "0A0587", WriteType.TEMP5),  # 40 °C
                ("p36_dhw_max_time", "0A0180", WriteType.CLEAN1),  # 6 h
                ("p54_min_pump_cycles", "0A05B8", WriteType.CLEAN1),  # 1 /day
                ("p55_max_pump_cycles", "0A05B7", WriteType.CLEAN1),  # 48 /day
                ("p56_out_temp_max_pump_cycles", "0A05B9", WriteType.TEMP5),
                ("p57_out_temp_min_pump_cycles", "0A05BA", WriteType.TEMP5),
                ("p58_pump_start_suppress_temp", "0A0611", WriteType.CLEAN1),  # 90 s
                ("p76_room_sensor_correction", "0A0109", WriteType.TEMP4),  # 0 K
                ("p77_out_temp_filter_time", "0A010C", WriteType.CLEAN0),  # 6 h
                ("p78_dual_mode_point", "0A01AC", WriteType.TEMP5),  # -10 °C
                ("p79_booster_timeout_hc", "0A05A0", WriteType.CLEAN1),  # 20 min
                ("p85_defrost_start_threshold", "0A057E", WriteType.CLEAN1),  # 20 %
                ("p85_filter_speed", "0A057F", WriteType.CLEAN1),  # 20 %
                ("p85_max_defrost_duration", "0A057D", WriteType.CLEAN1),  # 60 min
                ("p86_out_temp_correction", "0A05A3", WriteType.TEMP5),  # 0 K
                ("p99_dhw_max_flow_temp", "0A058C", WriteType.TEMP5),  # 75 °C
                ("p99_fan_stage_party", "0A0570", WriteType.CLEAN1),  # 3
                ("p99_frost_protection_boost", "0A05B3", WriteType.TEMP5),  # 15 °C
                ("p99_frost_protection_cancel", "0A05B4", WriteType.TEMP5),  # 10 °C
                ("p99_hc1_max_flow_temp", "0A0027", WriteType.TEMP5),  # 40 °C
                ("p99_pump_rate_dhw", "0A02CC", WriteType.TEMP5),  # 80 % (x10)
                ("p99_pump_rate_hc", "0A02CB", WriteType.TEMP5),  # 80 % (x10)
                ("oven_fireplace_mode", "0A057C", WriteType.CLEAN1),  # 0..4
                ("hum_protection", "0A09D1", WriteType.CLEAN1),  # 0
                ("set_humidity_min", "0A09D2", WriteType.CLEAN1),  # 50 %
                ("set_humidity_max", "0A09D3", WriteType.CLEAN1),  # 60 %
            )
        ),
    )
}

# Device clock (FHEM pClockDay/Month/Year/Hour/Minutes). Not part of the
# polled practice set: the clock is read in one telegram via sTimedate (FC)
# and these registers are only written by the clock sync, field by field.
# FHEM caps the two-digit year at 20, a leftover from when the module was
# written; the register is a plain byte, so any 20xx year fits.
CLOCK_PARAMS: dict[str, WriteParamDef] = {
    param.key: param
    for param in (
        WriteParamDef("clock_day", "0A0122", WriteType.CLEAN0, 1, 31),
        WriteParamDef("clock_month", "0A0123", WriteType.CLEAN0, 1, 12),
        WriteParamDef("clock_year", "0A0124", WriteType.CLEAN0, 12, 99),
        WriteParamDef("clock_hour", "0A0125", WriteType.CLEAN0, 0, 23),
        WriteParamDef("clock_minute", "0A0126", WriteType.CLEAN0, 0, 59),
    )
}

# Everything the client can read (and, if writable, write) by key.
ALL_PARAMS: dict[str, WriteParamDef] = (
    WRITE_PARAMS | CLOCK_PARAMS | STATUS_VALUES | SETTING_VALUES
)
