# Bench tests

## Running bench tests

Tests that take the `bench` fixture need lab hardware. Set `NETLAB_BENCH` to the bench name
(for example `bench-03`); without it they are skipped.

## Heat soak

`test_output_power_threshold` sets the chamber to 72.5 C and checks port 1 output power. Expect
output around 12.1 dBm at that temperature on a healthy port (14.5 dBm at 25 C, minus
0.05 dB per degree C).

## Link settling

`test_link_stable` enables a port and waits up to 5 s for output power to settle (less than
1 dB swing over the last 5 samples, see `netlab/link.py`). Settling can be slow while the
chamber fans ramp up.

## Port configuration

Port configs use `[port N]` sections with `speed` and `mode`. Valid speeds: 10G, 25G, 100G, 400G.
See `netlab/config.py`.
