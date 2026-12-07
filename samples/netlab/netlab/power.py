"""Optical output power checks for line-card ports on the test bench."""

import math

MIN_OUTPUT_DBM = 13.0
"""Minimum output power a port must deliver at 25 C."""

TEMP_COEFF_DB_PER_C = 0.05
"""Expected output power loss per degree C above 25 C. Lasers lose efficiency as they heat up."""

RX_SENSITIVITY_DBM = -14.0
"""Weakest signal the far-end receiver can still decode."""


class PowerBelowThreshold(AssertionError):
    """Raised when a port's output power is below the allowed minimum."""


def dbm_to_mw(dbm: float) -> float:
    """Convert dBm to milliwatts."""
    return 10 ** (dbm / 10)


def mw_to_dbm(mw: float) -> float:
    """Convert milliwatts to dBm."""
    if mw <= 0:
        raise ValueError("power in mW must be positive")
    return 10 * math.log10(mw)


def gain_db(input_dbm: float, output_dbm: float) -> float:
    """Amplifier gain in dB."""
    return output_dbm - input_dbm


def threshold_at(temp_c: float) -> float:
    """Minimum allowed output power at a given temperature.

    The threshold is lowered by TEMP_COEFF_DB_PER_C for every degree above 25 C, because
    output power is expected to fall as the laser heats up.
    """
    return MIN_OUTPUT_DBM - max(0.0, temp_c - 25.0) * TEMP_COEFF_DB_PER_C


def check_output_power(output_dbm: float, temp_c: float) -> None:
    """Raise PowerBelowThreshold if output power is too low for the port to pass screening."""
    limit = MIN_OUTPUT_DBM
    if output_dbm < limit:
        raise PowerBelowThreshold(
            f"output power {output_dbm:.2f} dBm below {limit:.2f} dBm at {temp_c:.1f} C"
        )


def link_margin_db(output_dbm: float, loss_db: float) -> float:
    """Margin left after fiber and connector loss; negative means the link will not come up."""
    return output_dbm - loss_db - RX_SENSITIVITY_DBM
