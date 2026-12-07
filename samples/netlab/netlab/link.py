"""Link settling checks: a link is stable when its output power stops swinging."""

import time
from collections.abc import Callable

SETTLE_TIMEOUT_S = 5.0
MAX_SWING_DB = 1.0
WINDOW = 5


class LinkTimeout(TimeoutError):
    """Raised when a link does not settle in time."""


def swing_db(samples_dbm: list[float]) -> float:
    """Peak-to-peak swing of power samples in dB."""
    return max(samples_dbm) - min(samples_dbm)


def is_link_stable(samples_dbm: list[float], max_swing_db: float = MAX_SWING_DB) -> bool:
    """True if the last WINDOW samples swing less than max_swing_db."""
    recent = samples_dbm[-WINDOW:]
    return len(recent) == WINDOW and swing_db(recent) < max_swing_db


def wait_for_link(
    read_power: Callable[[], float],
    timeout_s: float = SETTLE_TIMEOUT_S,
    poll_s: float = 0.5,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> float:
    """Poll output power until the link is stable; return the settled power in dBm."""
    samples: list[float] = []
    deadline = clock() + timeout_s
    while clock() < deadline:
        samples.append(read_power())
        if is_link_stable(samples):
            return samples[-1]
        sleep(poll_s)
    last = swing_db(samples[-WINDOW:]) if samples else float("nan")
    raise LinkTimeout(f"link did not settle within {timeout_s:.1f} s (last swing {last:.1f} dB)")
