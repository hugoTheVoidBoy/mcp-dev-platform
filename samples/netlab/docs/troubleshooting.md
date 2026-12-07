# Troubleshooting

## Port fails screening at room temperature

If a port is below the output power limit at 25 C, the cause is usually outside the laser:
clean the fiber connector, re-seat the optic and try a known-good patch cable. If the port still
fails, swap the optic into another port; if the failure moves with the optic, replace the optic.

## Over-temperature alarm

An `OverTemperature` alarm means the board, not the chamber, reached 100 C. Check that all fans
spin and that no slot cover is missing (it breaks the airflow). Let the board cool below 95 C
before re-enabling the port. See docs/thermal.md for the alarm and fan thresholds.

## Link does not come up

Check that both ends use the same speed and mode (`trunk` or `access`) in the port config, and
that the cable type matches the optic. A config file with an unknown speed is rejected by
`validate_ports`.

## Readings drift during a long run

Power meter readings drift slowly as the meter warms up. Let the meter warm up for 15 minutes
and zero it before a long run. Slow drift over minutes is the meter; fast swings within seconds
after enabling a port are the link settling (see docs/bench.md).

## Bench connection refused

If `NETLAB_BENCH` is set but connecting fails, the bench controller is probably busy with
another job or powered off. Check the bench booking calendar before restarting it.
