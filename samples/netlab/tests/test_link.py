import pytest
from netlab.link import LinkTimeout, wait_for_link


def test_link_stable(bench):
    """After enabling a port, its output power must settle within 5 s."""
    bench.enable_port(1)
    settled = wait_for_link(bench.read_output_power)
    assert settled > 0


def test_wait_for_link_timeout():
    readings = iter([10.0, 12.0] * 20)
    now = iter(range(100))
    with pytest.raises(LinkTimeout):
        wait_for_link(
            lambda: next(readings),
            timeout_s=5,
            clock=lambda: next(now),
            sleep=lambda _: None,
        )
