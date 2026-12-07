"""Contract tests: talk to the ci_triage server through a real MCP client, in-process."""

import json
from pathlib import Path

import pytest
from mcp import Client

from scripts import make_data as md
from servers.ci_triage.server import mcp

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    md.generate(tmp_path, seed=7)
    monkeypatch.setenv("CI_RUNS_DIR", str(tmp_path / "ci_runs"))
    return tmp_path


def payload(result) -> dict:
    assert not result.is_error, result.content
    return result.structured_content or json.loads(result.content[0].text)


async def test_tools_are_listed_read_only() -> None:
    async with Client(mcp) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert set(tools) == {"list_runs", "get_failed_tests", "get_test_history", "get_run_log"}
    for tool in tools.values():
        assert tool.description
        assert tool.annotations.read_only_hint is True


async def test_triage_prompt() -> None:
    async with Client(mcp) as client:
        prompt = await client.get_prompt("triage", {"run_id": "run_006"})
    text = prompt.messages[0].content.text
    assert "run_006" in text and "get_test_history" in text


async def test_regression_end_to_end(data: Path) -> None:
    async with Client(mcp) as client:
        failed = payload(await client.call_tool("get_failed_tests", {"run_id": "run_006"}))
        name = failed["failed"][0]["name"]
        history = payload(await client.call_tool("get_test_history", {"test_name": name}))
        log = payload(
            await client.call_tool("get_run_log", {"run_id": "run_006", "test_name": name})
        )
    assert history["classification"] == "regression"
    assert history["first_failing_run"]["run_id"] == "run_006"
    assert any("PowerBelowThreshold" in line for line in log["lines"])


async def test_flaky(data: Path) -> None:
    async with Client(mcp) as client:
        history = payload(await client.call_tool("get_test_history", {"test_name": md.FLAKY_TEST}))
    assert history["classification"] == "flaky"


async def test_error_reaches_model(data: Path) -> None:
    async with Client(mcp) as client:
        result = await client.call_tool("get_failed_tests", {"run_id": "run_999"})
    assert result.is_error
    assert "valid: run_001..run_010" in result.content[0].text
