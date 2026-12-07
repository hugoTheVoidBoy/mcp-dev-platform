"""Board temperature checks for the test bench: alarms, fan control and chamber ramp timing."""

WARN_TEMP_C = 85.0
"""Board temperature that raises a warning in the bench log."""

ALARM_TEMP_C = 100.0
"""Board temperature at which the bench shuts the port down to protect the optics."""

HYSTERESIS_C = 5.0
"""An alarm clears only after the board cools this far below the level that raised it."""

FAN_MIN_RPM = 2000
FAN_MAX_RPM = 9000
RAMP_C_PER_MIN = 2.0
"""How fast the chamber heats or cools."""


class OverTemperature(RuntimeError):
    """Raised when a board reaches the alarm threshold."""


def alarm_level(temp_c: float, previous: str = "ok") -> str:
    """Return ok, warning or alarm for a board temperature, with hysteresis on the way down."""
    if temp_c >= ALARM_TEMP_C:
        return "alarm"
    if previous == "alarm" and temp_c > ALARM_TEMP_C - HYSTERESIS_C:
        return "alarm"
    if temp_c >= WARN_TEMP_C:
        return "warning"
    if previous in ("warning", "alarm") and temp_c > WARN_TEMP_C - HYSTERESIS_C:
        return "warning"
    return "ok"


def check_board_temp(temp_c: float) -> None:
    """Raise OverTemperature if the board is at or above the alarm threshold."""
    if temp_c >= ALARM_TEMP_C:
        raise OverTemperature(f"board at {temp_c:.1f} C, alarm threshold {ALARM_TEMP_C:.1f} C")


def fan_speed_rpm(temp_c: float) -> int:
    """Fan speed for a board temperature: minimum at 25 C, rising linearly to maximum at 85 C."""
    fraction = min(max((temp_c - 25.0) / (WARN_TEMP_C - 25.0), 0.0), 1.0)
    return round(FAN_MIN_RPM + fraction * (FAN_MAX_RPM - FAN_MIN_RPM))


def ramp_minutes(from_c: float, to_c: float) -> float:
    """Minutes the chamber needs to move from one temperature to another."""
    return abs(to_c - from_c) / RAMP_C_PER_MIN
