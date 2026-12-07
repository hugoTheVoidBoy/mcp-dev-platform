"""Contract tests: talk to the test_data server through a real MCP client, in-process."""

import json
from pathlib import Path

import pytest
from mcp import Client

from scripts import make_data as md
from servers.test_data.server import mcp

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    md.generate(tmp_path, seed=7)
    monkeypatch.setenv("TEST_DATA_INBOX", str(tmp_path / "lab_inbox"))
    monkeypatch.setenv("TEST_DATA_DB", str(tmp_path / "db" / "testdata.db"))
    return tmp_path


def payload(result) -> dict:
    assert not result.is_error, result.content
    return result.structured_content or json.loads(result.content[0].text)


async def test_lists_tools_with_descriptions_and_hints() -> None:
    async with Client(mcp) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert set(tools) == {"ingest_inbox", "list_runs", "query_metrics", "compare_runs"}
    for tool in tools.values():
        assert len(tool.description) > 60
    assert tools["ingest_inbox"].annotations.read_only_hint is False
    for name in ("list_runs", "query_metrics", "compare_runs"):
        assert tools[name].annotations.read_only_hint is True


async def test_summary_prompt() -> None:
    async with Client(mcp) as client:
        prompts = [p.name for p in (await client.list_prompts()).prompts]
        result = await client.get_prompt("summary", {"scope": "this week"})
    assert prompts == ["summary"]
    text = result.messages[0].content.text
    assert "this week" in text and "compare_runs" in text


async def test_ingest_then_compare(data: Path) -> None:
    async with Client(mcp) as client:
        report = payload(await client.call_tool("ingest_inbox", {}))
        assert "lab_009" in report["rejected"]
        runs = payload(await client.call_tool("list_runs", {}))
        assert len(runs["runs"]) == md.N_LAB_RUNS - 1
        result = payload(await client.call_tool("compare_runs", {"run_id": "lab_007"}))
    assert result["deviation_starts_at_temp_c"] is not None
    assert result["source"].startswith("testdata.db")


async def test_expected_errors_reach_the_model(data: Path) -> None:
    async with Client(mcp) as client:
        before = await client.call_tool("list_runs", {})
        await client.call_tool("ingest_inbox", {})
        unknown = await client.call_tool("query_metrics", {"run_id": "lab_999"})
    assert before.is_error and "run ingest_inbox first" in before.content[0].text
    assert unknown.is_error and "loaded runs: lab_001" in unknown.content[0].text
