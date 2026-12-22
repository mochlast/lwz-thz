"""Golden tests against telegrams recorded from the real LWZ 304 Trend."""

from thzprotocol import framing
from thzprotocol.registers import BLOCKS, SFIRMWARE, SGLOBAL, parse_block

from .fixtures.telegrams import (
    REAL_SFIRMWARE_PAYLOAD,
    REAL_SGLOBAL_EXPECTED,
    REAL_SGLOBAL_PAYLOAD,
)


class TestRealSGlobal:
    def test_checksum_matches_device(self) -> None:
        # The device-sent checksum byte must match our own algorithm.
        assert REAL_SGLOBAL_PAYLOAD[0] == framing.checksum(
            framing.HEADER_GET, REAL_SGLOBAL_PAYLOAD[1:]
        )

    def test_command_echo(self) -> None:
        assert REAL_SGLOBAL_PAYLOAD[1] == 0xFB

    def test_all_values(self) -> None:
        assert parse_block(SGLOBAL, REAL_SGLOBAL_PAYLOAD) == REAL_SGLOBAL_EXPECTED


class TestRealSFirmware:
    def test_checksum_matches_device(self) -> None:
        assert REAL_SFIRMWARE_PAYLOAD[0] == framing.checksum(
            framing.HEADER_GET, REAL_SFIRMWARE_PAYLOAD[1:]
        )

    def test_version(self) -> None:
        assert parse_block(SFIRMWARE, REAL_SFIRMWARE_PAYLOAD) == {
            "firmware_version": "05.09"
        }


class TestRegistryCompleteness:
    def test_all_439_profile_blocks_present(self) -> None:
        expected = {
            "sGlobal",
            "sHC1",
            "sHC2",
            "sDHW",
            "sControl",
            "sFan",
            "sSol",
            "sHistory",
            "sLast10errors",
            "sTimedate",
            "sFirmware",
            "sFirmwareId",
            "sDisplay",
        }
        assert set(BLOCKS) == expected


class TestRealSControl:
    """F2 from a THZ 504 (7.59, heating) and a LWZ 304 Trend (5.09, idle)."""

    THZ504_HEATING = bytes.fromhex("c4f20202020002000000606008000100000000")
    LWZ304_IDLE = bytes.fromhex("fef20505000000000000000000000100000000")

    def test_checksums_match_device(self) -> None:
        for payload in (self.THZ504_HEATING, self.LWZ304_IDLE):
            assert payload[0] == framing.checksum(framing.HEADER_GET, payload[1:])

    def test_nibbles_22_23_mirror_20_21(self) -> None:
        # Why FHEM's actuator bits from nibbles 22-23 are not parsed.
        for payload in (self.THZ504_HEATING, self.LWZ304_IDLE):
            hex_ = payload.hex().upper()
            assert hex_[22:24] == hex_[20:22]

    def test_parsed_values(self) -> None:
        heating = parse_block(BLOCKS["sControl"], self.THZ504_HEATING)
        assert heating["heat_request"] == 2
        assert heating["hc_stage"] == 2
        assert heating["defrost_evaporator"] == "60"
        assert "compressor" not in heating
        idle = parse_block(BLOCKS["sControl"], self.LWZ304_IDLE)
        assert idle["heat_request"] == 5
        assert idle["comp_block_time"] == 0


class TestRealSGlobal7x:
    """FB from the THZ 504 in issue #10 (7.59, HA debug log 2026-12-19)."""

    PAYLOAD = bytes.fromhex(
        "7ffbfda80040010a00f6020f0155fda8fda8000f010e6008170000000002bc00"
        "00000000160025017c0000032606bc4551babc43d94ec006c100a800b0000000"
        "f3010e005b00410104000000000de9"
    )

    def test_checksum_matches_device(self) -> None:
        payload = self.PAYLOAD
        assert payload[0] == framing.checksum(framing.HEADER_GET, payload[1:])

    def test_dew_point_left_out_humidity_kept(self) -> None:
        from thzprotocol.registers import blocks_for

        values = parse_block(blocks_for("7.59")["sGlobal"], self.PAYLOAD)
        assert "dew_point" not in values
        assert values["rel_humidity"] == 38.0
        assert values["collector_temp"] is None  # FDA8, no sensor
        assert values["outside_temp"] == 6.4
