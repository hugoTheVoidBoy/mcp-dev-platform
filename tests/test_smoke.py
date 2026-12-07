import importlib

import pytest


@pytest.mark.parametrize(
    "module",
    ["gateway", "servers.knowledge", "servers.ci_triage", "servers.test_data"],
)
def test_packages_import(module: str) -> None:
    importlib.import_module(module)
