import pytest
from netlab.thermal import (
    FAN_MAX_RPM,
    FAN_MIN_RPM,
    OverTemperature,
    alarm_level,
    check_board_temp,
    fan_speed_rpm,
    ramp_minutes,
)


def test_alarm_hysteresis():
    assert alarm_level(101.0) == "alarm"
    assert alarm_level(97.0, previous="alarm") == "alarm"
    assert alarm_level(94.0, previous="alarm") == "warning"
    assert alarm_level(70.0, previous="warning") == "ok"


def test_board_over_temperature():
    with pytest.raises(OverTemperature):
        check_board_temp(100.0)


def test_fan_curve():
    assert fan_speed_rpm(20.0) == FAN_MIN_RPM
    assert fan_speed_rpm(90.0) == FAN_MAX_RPM


def test_heat_soak_ramp():
    assert ramp_minutes(25.0, 72.5) == pytest.approx(23.75)
