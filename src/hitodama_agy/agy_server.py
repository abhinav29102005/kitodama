"""Dedicated isolated Antigravity CLI (`agy acp`) server client and local trigger API."""

from __future__ import annotations

import base64
import json
import logging
import os
import queue
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from hitodama_agy.hivemind import HiveMindStore

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-4-hydrogen-medium"
DEFAULT_APP_DATA_DIR = "hitodama-agy-cli"
DEFAULT_HTTP_PORT = 4790


def find_agy_executable() -> str:
    """Locate the installed Antigravity CLI (`agy.exe`) binary."""
    in_path = shutil.which("agy")
    if in_path:
        return in_path
    candidates = [
        Path.home() / "AppData" / "Local" / "agy" / "bin" / "agy.exe",
        Path.home() / ".local" / "bin" / "agy.exe",
    ]
    for cand in candidates:
        if cand.exists():
            return str(cand)
    raise FileNotFoundError(
        "Antigravity CLI (agy.exe) not found. "
        "Install via: irm https://antigravity.google/cli/install.ps1 | iex"
    )


class AgyCliServer:
    """Manages an isolated persistent `agy acp` server on one signed-in account."""

    def __init__(
        self,
        store: HiveMindStore,
        model: str = DEFAULT_MODEL,
        app_data_dir: str = DEFAULT_APP_DATA_DIR,
    ) -> None:
        self.store = store
        self.model = model
        self.app_data_dir = app_data_dir
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self._req_id = 0
        self._pending: dict[int, queue.Queue[dict[str, Any]]] = {}
        self._session_id: str | None = None
        self._conversation_id: str | None = None
        self._reader_thread: threading.Thread | None = None
        self._active_stream_cb: Callable[[str], None] | None = None
        self._active_chunks: list[str] = []
        self._running = False

    def start(self) -> None:
        """Start the persistent `agy acp` subprocess and initialize an isolated session."""
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return
            agy_exe = find_agy_executable()
            cmd = [
                agy_exe,
                "acp",
                "--stdio",
                "--app-data-dir",
                self.app_data_dir,
                "--dangerously-skip-permissions",
                "--add-dir",
                str(self.store.base_dir),
            ]
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                cwd=str(self.store.cli_workspace_dir),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self._running = True
            self._reader_thread = threading.Thread(target=self._read_loop, daemon=True)
            self._reader_thread.start()
            self._initialize_acp()

    def stop(self) -> None:
        """Stop the persistent `agy acp` subprocess."""
        with self._lock:
            self._running = False
            if self._proc is not None:
                try:
                    self._proc.terminate()
                    self._proc.wait(timeout=3)
                except Exception:
                    self._proc.kill()
                finally:
                    self._proc = None
            self._session_id = None

    def _read_loop(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        for raw_line in self._proc.stdout:
            line = raw_line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue

            if "id" in msg and msg["id"] in self._pending:
                self._pending[msg["id"]].put(msg)
                continue

            if msg.get("method") == "session/update":
                params = msg.get("params", {})
                update = params.get("update", {})
                kind = update.get("sessionUpdate", "")
                if kind in {"agent_message_chunk", "agent_thought_chunk"}:
                    content = update.get("content", {})
                    text = content.get("text", "")
                    if text and kind == "agent_message_chunk":
                        self._active_chunks.append(text)
                        if self._active_stream_cb is not None:
                            self._active_stream_cb(text)

    def _rpc_call(
        self, method: str, params: dict[str, Any], timeout: float = 60.0
    ) -> dict[str, Any]:
        if self._proc is None or self._proc.poll() is not None or self._proc.stdin is None:
            raise RuntimeError("agy acp server is not running")

        self._req_id += 1
        req_id = self._req_id
        q: queue.Queue[dict[str, Any]] = queue.Queue()
        self._pending[req_id] = q
        payload = json.dumps({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
        try:
            self._proc.stdin.write(payload + "\n")
            self._proc.stdin.flush()
            reply = q.get(timeout=timeout)
        finally:
            self._pending.pop(req_id, None)

        if "error" in reply:
            raise RuntimeError(f"ACP error on {method}: {reply['error']}")
        result: dict[str, Any] = reply.get("result", {})
        return result

    def _initialize_acp(self) -> None:
        self._rpc_call(
            "initialize",
            {
                "protocolVersion": 1,
                "clientCapabilities": {},
                "clientInfo": {"name": "hitodama-agy", "version": "0.1.0"},
            },
            timeout=20.0,
        )
        mcp_exe = shutil.which("hitodama-mcp")
        mcp_servers: list[dict[str, Any]] = []
        if mcp_exe:
            mcp_servers.append(
                {
                    "name": "hitodama_hivemind",
                    "command": mcp_exe,
                    "args": [],
                    "env": [{"name": "HITODAMA_HIVEMIND_DIR", "value": str(self.store.base_dir)}],
                }
            )
        sess = self._rpc_call(
            "session/new",
            {
                "cwd": str(self.store.cli_workspace_dir),
                "mcpServers": mcp_servers,
            },
            timeout=20.0,
        )
        self._session_id = str(sess.get("sessionId", "")) or None
        if self._session_id:
            try:
                self._rpc_call(
                    "session/set_model",
                    {"sessionId": self._session_id, "modelId": self.model},
                    timeout=10.0,
                )
            except Exception as exc:
                logger.debug("session/set_model optional fallback: %s", exc)

    def ask(
        self,
        prompt: str,
        image_path: Path | None = None,
        on_chunk: Callable[[str], None] | None = None,
        save_kind: str = "capture",
    ) -> str:
        """Send a text or screenshot prompt to the isolated CLI server and save to Hive Mind."""
        system_prefix = (
            "You are Hitodama-AGY running in an isolated Antigravity CLI server. "
            "Use the hitodama_hivemind MCP tools when asked to launch apps, search web, "
            "switch thermal modes (quiet/balanced/performance/gmode), manage todos/routines, "
            "or recall/save memories. Keep answers concise and direct.\n\nUser request: "
        )
        full_prompt = system_prefix + prompt.strip()

        reply_text = ""
        try:
            self.start()
            if self._session_id:
                blocks: list[dict[str, Any]] = [{"type": "text", "text": full_prompt}]
                if image_path is not None and image_path.exists():
                    b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
                    blocks.append({"type": "image", "data": b64, "mimeType": "image/png"})

                self._active_chunks = []
                self._active_stream_cb = on_chunk
                try:
                    self._rpc_call(
                        "session/prompt",
                        {"sessionId": self._session_id, "prompt": blocks},
                        timeout=120.0,
                    )
                    reply_text = "".join(self._active_chunks).strip()
                finally:
                    self._active_stream_cb = None
        except Exception as exc:
            logger.warning("ACP prompt failed, falling back to headless agy -p: %s", exc)
            self.stop()

        if not reply_text:
            reply_text = self._run_headless_fallback(full_prompt, image_path=image_path)
            if on_chunk is not None and reply_text:
                on_chunk(reply_text)

        title = prompt.strip()[:64] or "Screen Capture"
        self.store.save_memory(
            kind=save_kind,
            title=title,
            content=f"Prompt: {prompt.strip()}\n\nAnswer: {reply_text}",
            tags=[save_kind, "hydrogen"],
            image_path=str(image_path) if image_path else None,
            source="hitodama-agy",
        )
        return reply_text

    def _run_headless_fallback(self, prompt: str, image_path: Path | None = None) -> str:
        agy_exe = find_agy_executable()
        effective_prompt = prompt
        if image_path is not None and image_path.exists():
            effective_prompt += f"\n\n[Attached screenshot file path: {image_path}]"

        cmd = [
            agy_exe,
            "-p",
            effective_prompt,
            "--model",
            self.model,
            "--output-format",
            "json",
            "--dangerously-skip-permissions",
            "--app-data-dir",
            self.app_data_dir,
        ]
        if self._conversation_id:
            cmd.extend(["--conversation", self._conversation_id])

        env = os.environ.copy()
        env["HITODAMA_HIVEMIND_DIR"] = str(self.store.base_dir)
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=str(self.store.cli_workspace_dir),
            env=env,
            timeout=120,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or "agy -p failed")
        data = json.loads(proc.stdout.strip())
        conv = str(data.get("conversation_id", "")).strip()
        if conv:
            self._conversation_id = conv
        return str(data.get("response", "")).strip()


class LocalTriggerServer:
    """Loopback HTTP server on 127.0.0.1:4790 for DroidDeck and MCP triggers."""

    def __init__(
        self,
        on_circle: Callable[[], None],
        on_dictate: Callable[[], None],
        on_command: Callable[[str | None], None],
        store: HiveMindStore,
        port: int = DEFAULT_HTTP_PORT,
    ) -> None:
        self.on_circle = on_circle
        self.on_dictate = on_dictate
        self.on_command = on_command
        self.store = store
        self.port = port
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Start the loopback HTTP trigger server in a daemon thread."""
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                del format, args

            def _send_json(self, code: int, payload: object) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                if self.path == "/health":
                    self._send_json(200, {"status": "ok", "service": "hitodama-agy"})
                elif self.path.startswith("/hivemind/recent"):
                    items = [m.model_dump() for m in parent.store.recent_memories(limit=10)]
                    self._send_json(200, {"items": items})
                else:
                    self._send_json(404, {"error": "not found"})

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    data = json.loads(raw.decode("utf-8")) if raw else {}
                except json.JSONDecodeError:
                    data = {}

                if self.path == "/trigger/circle":
                    parent.on_circle()
                    self._send_json(200, {"triggered": "circle"})
                elif self.path == "/trigger/dictate":
                    parent.on_dictate()
                    self._send_json(200, {"triggered": "dictate"})
                elif self.path == "/trigger/command":
                    prompt = data.get("prompt")
                    parent.on_command(str(prompt) if prompt else None)
                    self._send_json(200, {"triggered": "command"})
                else:
                    self._send_json(404, {"error": "not found"})

        self._server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        logger.info("LocalTriggerServer listening on http://127.0.0.1:%d", self.port)

    def stop(self) -> None:
        """Stop the loopback HTTP server."""
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        time.sleep(0.05)
