"""Contract tests: the knowledge server through a real MCP client, in-process."""

import json
import shutil
from pathlib import Path

import pytest
from mcp import Client

from servers.knowledge import server
from tests.fake_embedder import HashEmbedder

pytestmark = pytest.mark.anyio
NETLAB = Path(__file__).resolve().parents[1] / "samples" / "netlab"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "netlab"
    shutil.copytree(NETLAB, root, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setenv("KNOWLEDGE_REPOS", f"netlab={root}")
    monkeypatch.setenv("KNOWLEDGE_DB", str(tmp_path / "knowledge.db"))
    monkeypatch.setattr(server, "embedder", HashEmbedder())


def payload(result) -> dict:
    assert not result.is_error, result.content
    return result.structured_content or json.loads(result.content[0].text)


async def test_tools_listed() -> None:
    async with Client(server.mcp) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert set(tools) == {"search", "read_file", "reindex"}
    assert tools["search"].annotations.read_only_hint is True
    assert tools["reindex"].annotations.read_only_hint is False


async def test_search_then_read_traceback_line() -> None:
    async with Client(server.mcp) as client:  # the first call builds the index
        hits = payload(await client.call_tool("search", {"query": "check_output_power", "k": 3}))
        read = payload(
            await client.call_tool(
                "read_file", {"path": "netlab/power.py", "start_line": 45, "end_line": 51}
            )
        )
    assert hits["results"][0]["path"] == "netlab/power.py"
    assert any("limit = MIN_OUTPUT_DBM" in line for line in read["lines"])


async def test_reindex_and_repos_resource() -> None:
    async with Client(server.mcp) as client:
        first = payload(await client.call_tool("reindex", {}))
        second = payload(await client.call_tool("reindex", {}))
        res = await client.read_resource("knowledge://repos")
    assert first["files"] == second["unchanged"] > 0
    stats = json.loads(res.contents[0].text)
    assert stats["repos"][0]["repo"] == "netlab"


async def test_error_reaches_model() -> None:
    async with Client(server.mcp) as client:
        result = await client.call_tool("read_file", {"path": "../../secrets.yaml"})
    assert result.is_error
    assert "not an indexed file" in result.content[0].text
