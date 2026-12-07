# Thermal

## Chamber profiles

The bench chamber runs three profiles: ambient (25 C), heat soak (72.5 C) and cold start (-5 C).
The chamber ramps at 2 C per minute (`RAMP_C_PER_MIN`), so reaching heat soak from ambient takes
about 24 minutes; `ramp_minutes()` in `netlab/thermal.py` computes it. Wait for the ramp to finish
before taking readings.

## Board temperature alarms

Board temperature is separate from chamber temperature: the board runs 10-20 C hotter. At 85 C
(`WARN_TEMP_C`) the bench logs a warning; at 100 C (`ALARM_TEMP_C`) it shuts the port down and
`check_board_temp` raises `OverTemperature`. Alarms clear only after the board cools 5 C below
the level that raised them (`HYSTERESIS_C`), so a board hovering near a threshold does not flap.

## Fan control

Fans run at 2000 rpm up to 25 C and rise linearly to 9000 rpm at 85 C (`fan_speed_rpm`). A
"fan speed high" warning in the bench log during heat soak is expected, not a fault.

## Derating

Above 70 C the bench power supply limits its current, so do not enable more than 16 ports at
once during heat soak. This limits supply load only; it does not change port screening limits.
