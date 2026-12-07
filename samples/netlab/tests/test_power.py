import pytest
from netlab.power import check_output_power, dbm_to_mw, link_margin_db, mw_to_dbm


def test_output_power_threshold(bench):
    """Heat-soak screening: output power must meet the threshold at 72.5 C."""
    bench.set_chamber_temp(72.5)
    reading = bench.read_port(1)
    check_output_power(reading.output_dbm, reading.temp_c)


def test_link_budget():
    assert link_margin_db(output_dbm=14.0, loss_db=6.0) == pytest.approx(22.0)


def test_dbm_mw_roundtrip():
    assert mw_to_dbm(dbm_to_mw(3.0)) == pytest.approx(3.0)
