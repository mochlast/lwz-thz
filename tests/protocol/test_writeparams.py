"""Write path tests: value codec and write-verify cycle."""

import pytest

from thzprotocol import client as client_module, framing
from thzprotocol.client import ThzClient
from thzprotocol.errors import ThzValueRejectedError, ThzWriteVerifyError
from thzprotocol.writeparams import (
    ALL_PARAMS,
    CLOCK_PARAMS,
    COOLING_PARAMS,
    SETTING_VALUES,
    STATUS_VALUES,
    WRITE_PARAMS,
    decode_value,
    encode_value,
    values_match,
)

from .fake_transport import FakeTransport


class TestEncodeValue:
    def test_temp5(self) -> None:
        param = WRITE_PARAMS["p01_room_temp_day"]
        assert encode_value(param, 22.0) == "00DC"
        assert encode_value(param, 12.5) == "007D"

    def test_temp5_range_check(self) -> None:
        param = WRITE_PARAMS["p01_room_temp_day"]
        with pytest.raises(ValueError):
            encode_value(param, 9.9)
        with pytest.raises(ValueError):
            encode_value(param, 32.1)

    def test_dhw_setpoint_reaches_manual_maximum(self) -> None:
        # The operating manuals allow 10..65 °C for WW-Soll-Tag/-Nacht; FHEM's
        # 55 was the temperature the unit reaches, not the settable range.
        for key in ("p04_dhw_temp_day", "p05_dhw_temp_night"):
            param = WRITE_PARAMS[key]
            assert encode_value(param, 65.0) == "028A"
            with pytest.raises(ValueError):
                encode_value(param, 65.1)

    def test_clean1(self) -> None:
        assert encode_value(WRITE_PARAMS["p07_fan_stage_day"], 2) == "0002"
        assert encode_value(WRITE_PARAMS["p43_unsched_vent_stage3"], 1000) == "03E8"

    def test_opmode(self) -> None:
        param = WRITE_PARAMS["op_mode"]
        assert encode_value(param, "automatic") == "0B"
        assert encode_value(param, "dhw") == "05"
        assert encode_value(param, "standby") == "01"
        with pytest.raises(ValueError):
            encode_value(param, "party")

    def test_gradient(self) -> None:
        param = WRITE_PARAMS["p13_gradient_hc1"]
        assert encode_value(param, 0.31) == "001F"
        assert encode_value(param, 5) == "01F4"
        with pytest.raises(ValueError):
            encode_value(param, 5.1)

    def test_room_influence_clean0(self) -> None:
        assert encode_value(WRITE_PARAMS["p15_room_influence_hc1"], 80) == "50"

    def test_clock_registers_match_fhem(self) -> None:
        commands = {key: param.command for key, param in CLOCK_PARAMS.items()}
        assert commands == {
            "clock_day": "0A0122",
            "clock_month": "0A0123",
            "clock_year": "0A0124",
            "clock_hour": "0A0125",
            "clock_minute": "0A0126",
        }

    def test_clock_year_beyond_fhem_cap(self) -> None:
        # FHEM's argMax 20 is stale; 2026 must be writable.
        param = CLOCK_PARAMS["clock_year"]
        assert encode_value(param, 26) == "1A"
        assert encode_value(param, 99) == "63"
        with pytest.raises(ValueError):
            encode_value(param, 100)

    def test_clock_ranges(self) -> None:
        assert encode_value(CLOCK_PARAMS["clock_hour"], 23) == "17"
        assert encode_value(CLOCK_PARAMS["clock_minute"], 0) == "00"
        with pytest.raises(ValueError):
            encode_value(CLOCK_PARAMS["clock_hour"], 24)
        with pytest.raises(ValueError):
            encode_value(CLOCK_PARAMS["clock_minute"], 60)
        with pytest.raises(ValueError):
            encode_value(CLOCK_PARAMS["clock_day"], 0)

    def test_clock_params_are_not_polled(self) -> None:
        # The clock is read as one sTimedate block; the registers are
        # write-only for the sync and must not join the params poll group.
        assert not set(CLOCK_PARAMS) & set(WRITE_PARAMS)
        assert ALL_PARAMS == (
            WRITE_PARAMS | CLOCK_PARAMS | STATUS_VALUES | SETTING_VALUES
        )


# Control parameters: FHEM %sets439539common name, register, the value
# Marc's FHEM logged for this unit (2022..2026, never changed) and its
# 4-nibble encoding.
CONTROL_CASES = [
    ("p11_dhw_temp_manual", "p11DHWsetManualTemp", "0A0580", 55.0, "0226"),
    ("p19_flow_proportion_hc1", "p19FlowProportionHC1", "0B059D", 30, "001E"),
    ("p21_hyst1", "p21Hyst1", "0A05C0", 4.0, "0028"),
    ("p22_hyst2", "p22Hyst2", "0A05C1", 3.0, "001E"),
    ("p23_hyst3", "p23Hyst3", "0A05C2", 3.0, "001E"),
    ("p24_hyst4", "p24Hyst4", "0A05C3", 2.0, "0014"),
    ("p25_hyst5", "p25Hyst5", "0A05C4", 2.0, "0014"),
    ("p29_hyst_asymmetry", "p29HystAsymmetry", "0A05C5", 2, "0002"),
    ("p30_integral_component", "p30integralComponent", "0A0162", 100, "0064"),
    ("p49_summer_mode_temp", "p49SummerModeTemp", "0A0116", 18.0, "00B4"),
    ("p50_summer_mode_hysteresis", "p50SummerModeHysteresis", "0A05A2", 4.0, "0028"),
]


class TestControlParams:
    @pytest.mark.parametrize(
        ("key", "fhem", "command", "value", "encoded"), CONTROL_CASES
    )
    def test_register_and_encoding(self, key, fhem, command, value, encoded) -> None:
        param = WRITE_PARAMS[key]
        assert param.command == command, fhem
        assert encode_value(param, value) == encoded

    @pytest.mark.parametrize(
        ("key", "fhem", "command", "value", "encoded"), CONTROL_CASES
    )
    def test_decoding(self, key, fhem, command, value, encoded) -> None:
        payload = bytes.fromhex("AB" + command + encoded)
        assert decode_value(WRITE_PARAMS[key], payload) == value

    @pytest.mark.parametrize(
        ("key", "low", "high", "below", "above"),
        [
            ("p11_dhw_temp_manual", 10, 55, 9.9, 55.1),
            ("p19_flow_proportion_hc1", 0, 100, -1, 101),
            ("p21_hyst1", 0, 10, -0.1, 10.1),
            ("p22_hyst2", 0, 10, -0.1, 10.1),
            ("p23_hyst3", 0, 5, -0.1, 5.1),
            ("p24_hyst4", 0, 5, -0.1, 5.1),
            ("p25_hyst5", 0, 5, -0.1, 5.1),
            ("p29_hyst_asymmetry", 1, 5, 0, 6),
            ("p30_integral_component", 10, 999, 9, 1000),
            ("p49_summer_mode_temp", 10, 24, 9.9, 24.1),
            ("p50_summer_mode_hysteresis", 1, 5, 0.9, 5.1),
        ],
    )
    def test_ranges(self, key, low, high, below, above) -> None:
        param = WRITE_PARAMS[key]
        encode_value(param, low)
        encode_value(param, high)
        with pytest.raises(ValueError):
            encode_value(param, below)
        with pytest.raises(ValueError):
            encode_value(param, above)

    def test_hysteresis_resolution(self) -> None:
        param = WRITE_PARAMS["p21_hyst1"]
        assert encode_value(param, 4.5) == "002D"
        assert values_match(param, 4.5, 4.5)
        assert not values_match(param, 4.5, 4.0)

    def test_integral_component_resolution(self) -> None:
        param = WRITE_PARAMS["p30_integral_component"]
        assert values_match(param, 150, 150)
        assert not values_match(param, 150, 100)


# Issue #5: passive cooling and solar. Same columns as CONTROL_CASES; the
# values are what Marc's FHEM logged for this unit (2022, never changed).
ISSUE5_CASES = [
    ("p75_passive_cooling", "p75passiveCooling", "0A0575", 0, "0000"),
    ("p80_enable_solar", "p80EnableSolar", "0A03C1", 0, "0000"),
    ("p83_dhw_temp_solar", "p83DHWsetSolarTemp", "0A05BE", 60.0, "0258"),
]


class TestPassiveCoolingSolar:
    @pytest.mark.parametrize(
        ("key", "fhem", "command", "value", "encoded"), ISSUE5_CASES
    )
    def test_register_and_codec(self, key, fhem, command, value, encoded) -> None:
        param = WRITE_PARAMS[key]
        assert param.command == command, fhem
        assert encode_value(param, value) == encoded
        assert decode_value(param, bytes.fromhex("AB" + command + encoded)) == value

    @pytest.mark.parametrize(
        ("key", "low", "high", "below", "above"),
        [
            ("p75_passive_cooling", 0, 4, -1, 5),  # manual: five options
            ("p80_enable_solar", 0, 1, -1, 2),
            ("p83_dhw_temp_solar", 10, 75, 9.9, 75.1),  # FHEM
        ],
    )
    def test_ranges(self, key, low, high, below, above) -> None:
        param = WRITE_PARAMS[key]
        encode_value(param, low)
        encode_value(param, high)
        with pytest.raises(ValueError):
            encode_value(param, below)
        with pytest.raises(ValueError):
            encode_value(param, above)

    def test_passive_cooling_options_encode_in_manual_order(self) -> None:
        param = WRITE_PARAMS["p75_passive_cooling"]
        assert [encode_value(param, v) for v in range(5)] == [
            "0000",
            "0001",
            "0002",
            "0003",
            "0004",
        ]


# Issue #10: real GET answers from a THZ 504 (firmware 7.59), taken from
# the FHEM log "Parse message: ..." lines (checksum, echo, value). The
# decoded value is what FHEM printed for the same answer.
ISSUE10_PAYLOADS = [
    ("p01_room_temp_day_summer", "p01RoomTempDayHC1SummerMode", "4C0B056900D2", 21.0),
    (
        "p02_room_temp_night_summer",
        "p02RoomTempNightHC1SummerMode",
        "A90B056B012C",
        30.0,
    ),
    ("p99_cooling_hc1_switch", "p99CoolingHC1Switch", "950B02870000", 0),
    ("p99_cooling_hc1_set_temp", "p99CoolingHC1SetTemp", "510B058200BE", 19.0),
    (
        "p99_cooling_hc1_hyst_flow_temp",
        "p99CoolingHC1HysterFlowTemp",
        "B20B0583001E",
        3.0,
    ),
    (
        "p99_cooling_hc1_hyst_room_temp",
        "p99CoolingHC1HysterRoomTemp",
        "A40B0584000F",
        1.5,
    ),
    ("heating_rel_power", "sHeatingRelPower", "D00A069A0025", 37),
    # Phase 2. On the wire the 0010 of sComprRelPower arrived DLE-escaped
    # (00 10 10); this is the unescaped payload FHEM parsed.
    ("compressor_rel_power", "sComprRelPower", "BC0A069B0010", 16),
    ("p31_max_booster_stages_hc", "p31MaxBoosterStgHtg", "B00A059F0001", 1),
    ("p32_hyst_dhw", "p32HystDHW", "6A0A0140001E", 3.0),
    ("p89_dhw_eco", "p89DHWeco", "9D0A058D0000", 0),
    ("p37_airflow_inlet_stage1", "p37Fanstage1AirflowInlet", "FE0A05760078", 120),
    ("p38_airflow_inlet_stage2", "p38Fanstage2AirflowInlet", "180A05770091", 145),
    ("p39_airflow_inlet_stage3", "p39Fanstage3AirflowInlet", "7F0A057800F7", 247),
    ("p40_airflow_outlet_stage1", "p40Fanstage1AirflowOutlet", "0D0A05790084", 132),
    ("p41_airflow_outlet_stage2", "p41Fanstage2AirflowOutlet", "230A057A0099", 153),
    ("p42_airflow_outlet_stage3", "p42Fanstage3AirflowOutlet", "900A057B0104", 260),
    # Phase 3: read-only setup values, FHEM's parsed value as reference.
    ("p03_room_temp_standby_hc1", "p03RoomTempStandbyHC1", "AE0B013D0064", 10.0),
    (
        "p03_room_temp_standby_hc1_summer",
        "p03RoomTempStandbyHC1SummerMode",
        "A80B056A012C",
        30.0,
    ),
    ("p06_dhw_temp_standby", "p06DHWsetStandbyTemp", "F50A05810064", 10.0),
    ("p33_booster_timeout_dhw", "p33BoosterTimeoutDHW", "4C0A058800B4", 180),
    ("p34_booster_dhw_temp", "p34BoosterDHWTempAct", "340A0589FF9C", -10.0),
    ("p35_pasteurisation_interval", "p35PasteurisationInterval", "B40A0586001E", 30),
    ("p35_pasteurisation_temp", "p35PasteurisationTemp", "280A05870190", 40.0),
    ("p36_dhw_max_time", "p36DHWMaxTime", "920A01800006", 6),
    ("p54_min_pump_cycles", "p54MinPumpCycles", "C90A05B80001", 1),
    ("p55_max_pump_cycles", "p55MaxPumpCycles", "F70A05B70030", 48),
    ("p56_out_temp_max_pump_cycles", "p56OutTempMaxPumpCycles", "C90A05B90000", 0.0),
    ("p57_out_temp_min_pump_cycles", "p57OutTempMinPumpCycles", "600A05BA0096", 15.0),
    (
        "p58_pump_start_suppress_temp",
        "p58SuppressTempCaptPumpStart",
        "7C0A0611005A",
        90,
    ),
    ("p76_room_sensor_correction", "p76RoomThermCorrection", "150A01090000", 0.0),
    ("p77_out_temp_filter_time", "p77OutThermFilterTime", "1E0A010C0600", 6),
    ("p78_dual_mode_point", "p78DualModePoint", "530A01ACFF9C", -10.0),
    ("p79_booster_timeout_hc", "p79BoosterTimeoutHC", "C40A05A00014", 20),
    ("p85_defrost_start_threshold", "p85DefrStartThreshold", "A20A057E0014", 20),
    ("p85_filter_speed", "p85FilterSpeed", "A30A057F0014", 20),
    ("p85_max_defrost_duration", "p85MaxDefrostDur", "C90A057D003C", 60),
    ("p86_out_temp_correction", "p86OutTempCorrection", "B30A05A30000", 0.0),
    ("p99_dhw_max_flow_temp", "p99DHWmaxFlowTemp", "8C0A058C02EE", 75.0),
    ("p99_fan_stage_party", "p99FanStageParty", "830A05700003", 3),
    ("p99_frost_protection_boost", "p99FrostProtectionBoost", "590A05B30096", 15.0),
    ("p99_frost_protection_cancel", "p99FrostProtectionCancel", "280A05B40064", 10.0),
    ("p99_hc1_max_flow_temp", "p99HC1maxFlowTemp", "C30A00270190", 40.0),
    ("p99_pump_rate_dhw", "p99PumpRateDHW", "FC0A02CC0320", 80.0),
    ("p99_pump_rate_hc", "p99PumpRateHC", "FB0A02CB0320", 80.0),
    ("oven_fireplace_mode", "pOvenFireplace", "8C0A057C0000", 0),
    ("hum_protection", "sHumProtection", "E50A09D10000", 0),
    ("set_humidity_min", "sSetHumidityMin", "180A09D20032", 50),
    ("set_humidity_max", "sSetHumidityMax", "230A09D3003C", 60),
    ("output_increase", "sOutputIncrease", "B60A06A50000", 0),
    ("output_reduction", "sOutputReduction", "B50A06A40000", 0),
]


class TestIssue10Thz504:
    @pytest.mark.parametrize(("key", "fhem", "payload", "value"), ISSUE10_PAYLOADS)
    def test_real_answer_checksum(self, key, fhem, payload, value) -> None:
        raw = bytes.fromhex(payload)
        assert raw[0] == framing.checksum(framing.HEADER_GET, raw[1:]), fhem

    @pytest.mark.parametrize(("key", "fhem", "payload", "value"), ISSUE10_PAYLOADS)
    def test_register_and_decoding(self, key, fhem, payload, value) -> None:
        param = ALL_PARAMS[key]
        assert payload[2:8] == param.command, fhem
        assert decode_value(param, bytes.fromhex(payload)) == value

    @pytest.mark.parametrize(
        ("key", "low", "high", "below", "above"),
        [  # FHEM argMin/argMax
            ("p01_room_temp_day_summer", 12, 32, 11.9, 32.1),
            ("p02_room_temp_night_summer", 12, 32, 11.9, 32.1),
            ("p99_cooling_hc1_switch", 0, 1, -1, 2),
            ("p99_cooling_hc1_set_temp", 12, 27, 11.9, 27.1),
            ("p99_cooling_hc1_hyst_flow_temp", 0.5, 5, 0.4, 5.1),
            ("p99_cooling_hc1_hyst_room_temp", 0.5, 3, 0.4, 3.1),
            ("p31_max_booster_stages_hc", 0, 3, -1, 4),
            ("p32_hyst_dhw", 2, 10, 1.9, 10.1),  # FHEM pDHW, narrower
            ("p89_dhw_eco", 0, 1, -1, 2),
        ],
    )
    def test_ranges(self, key, low, high, below, above) -> None:
        param = WRITE_PARAMS[key]
        encode_value(param, low)
        encode_value(param, high)
        with pytest.raises(ValueError):
            encode_value(param, below)
        with pytest.raises(ValueError):
            encode_value(param, above)

    def test_cooling_params_are_writable_params(self) -> None:
        assert set(WRITE_PARAMS) >= COOLING_PARAMS

    def test_status_values_are_read_only_and_not_params(self) -> None:
        read_only = STATUS_VALUES | SETTING_VALUES
        assert not set(read_only) & set(WRITE_PARAMS)
        assert not set(STATUS_VALUES) & set(SETTING_VALUES)
        for param in read_only.values():
            assert not param.writable
            with pytest.raises(ValueError, match="read-only"):
                encode_value(param, 0)


class TestDecodeValue:
    def test_temp5(self) -> None:
        payload = bytes.fromhex("AB" + "0B0005" + "00DC")
        assert decode_value(WRITE_PARAMS["p01_room_temp_day"], payload) == 22.0

    def test_opmode(self) -> None:
        payload = bytes.fromhex("AB" + "0A0112" + "0B")
        assert decode_value(WRITE_PARAMS["op_mode"], payload) == "automatic"

    def test_clean1(self) -> None:
        payload = bytes.fromhex("AB" + "0A056C" + "0002")
        assert decode_value(WRITE_PARAMS["p07_fan_stage_day"], payload) == 2

    def test_clock_minute(self) -> None:
        payload = bytes.fromhex("AB" + "0A0126" + "1B")
        assert decode_value(CLOCK_PARAMS["clock_minute"], payload) == 27


class TestValuesMatch:
    def test_temp_resolution(self) -> None:
        param = WRITE_PARAMS["p01_room_temp_day"]
        assert values_match(param, 22.0, 22.0)
        assert not values_match(param, 22.0, 22.1)

    def test_opmode(self) -> None:
        param = WRITE_PARAMS["op_mode"]
        assert values_match(param, "dhw", "dhw")
        assert not values_match(param, "dhw", "automatic")


def _get_response(command: bytes, data: bytes) -> bytes:
    chk = framing.checksum(framing.HEADER_GET, command + data)
    return (
        framing.HEADER_GET
        + framing.escape(bytes((chk,)) + command + data)
        + framing.FOOTER
    )


_SET_OK = b"\x01\x80\x00\x00\x10\x03"


@pytest.fixture(autouse=True)
def _fast_timing(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(client_module, "SET_READBACK_DELAY", 0)
    monkeypatch.setattr(client_module, "INTER_REQUEST_GAP", 0)


class TestWriteParam:
    async def test_write_and_verify(self) -> None:
        # SET cycle, then read-back GET cycle answering with the new value.
        transport = FakeTransport(
            [
                *(b"\x10", b"\x10\x02", _SET_OK),
                *(
                    b"\x10",
                    b"\x10\x02",
                    _get_response(bytes.fromhex("0A056C"), b"\x00\x02"),
                ),
            ]
        )
        client = ThzClient(lambda: transport)
        await client.connect()

        assert await client.write_param("p07_fan_stage_day", 2) == 2
        # The SET frame must carry header 01 80 and command + encoded value.
        assert transport.writes[1] == framing.encode_frame(
            bytes.fromhex("0A056C0002"), is_set=True
        )

    async def test_write_verify_mismatch_raises(self) -> None:
        transport = FakeTransport(
            [
                *(b"\x10", b"\x10\x02", _SET_OK),
                *(
                    b"\x10",
                    b"\x10\x02",
                    _get_response(bytes.fromhex("0A056C"), b"\x00\x01"),
                ),
            ]
        )
        client = ThzClient(lambda: transport)
        await client.connect()

        with pytest.raises(ThzWriteVerifyError):
            await client.write_param("p07_fan_stage_day", 2)

    async def test_write_clock_minute(self) -> None:
        # FHEM's monthly "set pClockMinutes 27", through the same verify path.
        transport = FakeTransport(
            [
                *(b"\x10", b"\x10\x02", _SET_OK),
                *(
                    b"\x10",
                    b"\x10\x02",
                    _get_response(bytes.fromhex("0A0126"), b"\x1b"),
                ),
            ]
        )
        client = ThzClient(lambda: transport)
        await client.connect()

        assert await client.write_param("clock_minute", 27) == 27
        assert transport.writes[1] == framing.encode_frame(
            bytes.fromhex("0A01261B"), is_set=True
        )

    async def test_write_control_param_and_verify(self) -> None:
        transport = FakeTransport(
            [
                *(b"\x10", b"\x10\x02", _SET_OK),
                *(
                    b"\x10",
                    b"\x10\x02",
                    _get_response(bytes.fromhex("0A0162"), b"\x00\x96"),
                ),
            ]
        )
        client = ThzClient(lambda: transport)
        await client.connect()

        assert await client.write_param("p30_integral_component", 150) == 150
        assert transport.writes[1] == framing.encode_frame(
            bytes.fromhex("0A01620096"), is_set=True
        )

    async def test_refused_control_param_is_reported(self) -> None:
        # Same answer shape as the refused DHW setpoint in test_framing:
        # header 01 05, valid checksum, register echoed without a value.
        command = bytes.fromhex("0A05C0")
        refused = (
            b"\x01\x05"
            + bytes((framing.checksum(b"\x01\x05", command),))
            + command
            + framing.FOOTER
        )
        transport = FakeTransport([b"\x10", b"\x10\x02", refused])
        client = ThzClient(lambda: transport)
        await client.connect()

        with pytest.raises(ThzValueRejectedError, match="refused this value"):
            await client.write_param("p21_hyst1", 9.0)

    async def test_out_of_range_sends_nothing(self) -> None:
        transport = FakeTransport()
        client = ThzClient(lambda: transport)
        await client.connect()

        with pytest.raises(ValueError):
            await client.write_param("p07_fan_stage_day", 4)
        assert transport.writes == []

    async def test_read_only_value_sends_nothing(self) -> None:
        transport = FakeTransport()
        client = ThzClient(lambda: transport)
        await client.connect()

        with pytest.raises(ValueError, match="read-only"):
            await client.write_param("heating_rel_power", 40)
        assert transport.writes == []


class TestTemp4:
    """FHEM 4temp: signed 4 nibbles / 2560 (p76 room sensor correction)."""

    @pytest.mark.parametrize(
        ("raw", "value"), [("0000", 0.0), ("0A00", 1.0), ("FF00", -0.1), ("CE00", -5.0)]
    )
    def test_decode(self, raw, value) -> None:
        param = ALL_PARAMS["p76_room_sensor_correction"]
        payload = bytes.fromhex("000A0109" + raw)
        assert decode_value(param, payload) == value

    def test_not_writable(self) -> None:
        with pytest.raises(ValueError, match="read-only"):
            encode_value(ALL_PARAMS["p76_room_sensor_correction"], 1.0)
