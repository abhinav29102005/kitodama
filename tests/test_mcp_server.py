"""Tests for the shared MCP stdio server."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


@pytest.mark.asyncio
async def test_mcp_stdio_roundtrip(tmp_path: Path) -> None:
    env = os.environ.copy()
    env["HITODAMA_HIVEMIND_DIR"] = str(tmp_path)
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "hitodama_agy.mcp_server"],
        env=env,
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        listed = await session.list_tools()
        names = {t.name for t in listed.tools}
        assert {"hivemind_save", "hivemind_search", "todo_add", "pc_set_thermal_mode"} <= names

        await session.call_tool(
            "hivemind_save",
            {
                "kind": "note",
                "title": "MCP Roundtrip",
                "content": "Shared memory verified over stdio MCP.",
                "tags": ["mcp"],
            },
        )
        res = await session.call_tool("hivemind_search", {"query": "stdio"})
        text = res.content[0].text  # type: ignore[union-attr]
        parsed = json.loads(text)
        assert len(parsed) == 1
        assert parsed[0]["title"] == "MCP Roundtrip"
