"""Bench tests need lab hardware; they are skipped on machines without a bench."""

import os

import pytest


@pytest.fixture
def bench():
    if "NETLAB_BENCH" not in os.environ:
        pytest.skip("needs a lab bench (set NETLAB_BENCH)")
    from netlab_bench import connect  # installed on lab machines only

    return connect(os.environ["NETLAB_BENCH"])
