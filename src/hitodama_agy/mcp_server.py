"""Shared MCP stdio server exposing the Antigravity Hive Mind and PC Actions."""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from hitodama_agy import pc_actions
from hitodama_agy.hivemind import HiveMindStore

mcp = MCPServer("hitodama_hivemind")


def _get_store() -> HiveMindStore:
    env_dir = os.environ.get("HITODAMA_HIVEMIND_DIR")
    return HiveMindStore(Path(env_dir) if env_dir else None)


@mcp.tool()
def hivemind_save(
    kind: str,
    title: str,
    content: str,
    tags: list[str] | None = None,
    image_path: str | None = None,
    source: str = "antigravity",
) -> str:
    """Save a note, circled screen capture, dictation, or fact into the shared Hive Mind."""
    entry = _get_store().save_memory(
        kind=kind,
        title=title,
        content=content,
        tags=tags or [],
        image_path=image_path,
        source=source,
    )
    return entry.model_dump_json()


@mcp.tool()
def hivemind_search(query: str, kind: str | None = None, limit: int = 10) -> str:
    """Search memories, notes, dictations, and circled captures in the shared Hive Mind."""
    entries = _get_store().search_memory(query=query, kind=kind, limit=limit)
    return json.dumps([e.model_dump() for e in entries], indent=2)


@mcp.tool()
def hivemind_recent(kind: str | None = None, limit: int = 10) -> str:
    """List the most recent entries stored in the shared Hive Mind."""
    entries = _get_store().recent_memories(kind=kind, limit=limit)
    return json.dumps([e.model_dump() for e in entries], indent=2)


@mcp.tool()
def todo_add(title: str, due_iso: str | None = None) -> str:
    """Add a to-do item to the shared Hive Mind."""
    return _get_store().add_todo(title=title, due_iso=due_iso).model_dump_json()


@mcp.tool()
def todo_list(include_done: bool = False) -> str:
    """List to-do items from the shared Hive Mind."""
    items = _get_store().list_todos(include_done=include_done)
    return json.dumps([i.model_dump() for i in items], indent=2)


@mcp.tool()
def todo_complete(todo_id: str) -> str:
    """Mark a to-do item completed by ID or prefix."""
    item = _get_store().complete_todo(todo_id)
    if item is None:
        return json.dumps({"error": f"Todo '{todo_id}' not found"})
    return item.model_dump_json()


@mcp.tool()
def routine_add(name: str, schedule_spec: str, action_type: str, target: str) -> str:
    """Schedule a recurring or timed PC routine ('app', 'search', 'thermal', or 'prompt')."""
    return (
        _get_store()
        .add_routine(name=name, schedule_spec=schedule_spec, action_type=action_type, target=target)
        .model_dump_json()
    )


@mcp.tool()
def routine_list(enabled_only: bool = True) -> str:
    """List scheduled PC routines from the shared Hive Mind."""
    items = _get_store().list_routines(enabled_only=enabled_only)
    return json.dumps([i.model_dump() for i in items], indent=2)


@mcp.tool()
def pc_launch_app(app_name: str, arguments: str = "") -> str:
    """Launch an installed Windows app (youtube, discord, apple_music, brave, vscode, etc.)."""
    return pc_actions.launch_app(app_name=app_name, arguments=arguments)


@mcp.tool()
def pc_web_search(query: str, site: str = "google") -> str:
    """Open a web search in Brave (google, youtube, amazon, github)."""
    return pc_actions.web_search_open(query=query, site=site)


@mcp.tool()
def pc_set_thermal_mode(mode: str) -> str:
    """Switch Dell G15 5530 thermal mode & OSD (quiet, balanced, performance, gmode)."""
    return pc_actions.set_thermal_mode(mode=mode)


@mcp.tool()
def pc_set_cool_pc(enabled: bool = True) -> str:
    """Cool the laptop via max-cooling Dell G15 fans (G-Mode) and 75% CPU boost cap."""
    return pc_actions.set_cool_pc_mode(enabled=enabled)


@mcp.tool()
def pc_type_text(text: str) -> str:
    """Paste text at the active Windows cursor."""
    return pc_actions.type_at_cursor(text=text)


@mcp.tool()
def pc_trigger_capture() -> str:
    """Ask the running Kitodama desktop app to open Circle-to-Ask on screen."""
    req = urllib.request.Request(
        "http://127.0.0.1:4790/trigger/circle",
        data=b"{}",
        method="POST",
    )
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=3) as resp:
        return str(resp.read().decode("utf-8"))


def main() -> None:
    """Run the Hive Mind MCP stdio server."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
