# Hitodama-AGY

Hitodama-style Windows desktop companion (**Circle to Ask**, **Hold-to-Dictate**, **Voice PC Control**, **Dynamic Island Control Centre**, **To-Dos**, and **Scheduled Routines**) powered by an isolated **Antigravity CLI (`agy acp`)** server (`gemini-4-hydrogen-high`, no API key required) and a shared **Hive Mind MCP server**.

## Hotkeys
- `Ctrl + Shift + Space` — **Circle to Ask** (freeze screen, draw around any area, ask with text or voice)
- `Ctrl + Alt + Space` — **Hold-to-Dictate** (push-to-talk local `faster-whisper` transcription pasted at cursor)
- `Alt + Shift + Space` — **Voice Command** (speak a command to control apps, web search, thermal modes, to-dos, or routines)
- Scroll down on the top-center **Hitodama Island** to open the Control Centre.

## Run
```powershell
uv sync --extra dev
uv run hitodama-agy
```

## Verify
```powershell
uv run ruff format --check src tests
uv run ruff check src tests
uv run mypy src --strict
uv run pytest -v --tb=short
```
