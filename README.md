# Kitodama (人魂)

> **Pure-black, movable Windows Dynamic Island, continuous Voice Mode, Circle-to-Ask, and 8-tab Control Centre powered by an isolated Antigravity CLI (`gemini-4-hydrogen-medium`) and shared MCP Hive Mind.**

Kitodama brings a fluid, top-anchored `#000000` Dynamic Island and full Control Centre to Windows 11 with **zero API keys** — running against your signed-in Antigravity CLI account (`agy acp`), local `faster-whisper` speech-to-text, native WinRT/Win32 system telemetry, and a persistent SQLite + FTS5 + Markdown Hive Mind shared across desktop and IDE sessions.

---

## Highlights

- **Pure-Black Movable Dynamic Island (`#000000`)**
  - Sits flush at the top-center of your display (`y = 0`), with drag-to-reposition and persistent `(x, y)` coordinates.
  - **Edge Auto-Hide & Cursor-Proximity Reveal:** Automatically tucks into the top edge when idle and glides back into view when your cursor approaches; stays open whenever your cursor is inside Kitodama's area.
  - Smooth `OutExpo` geometry expansion (`320ms`) + `OutCubic` Control Centre fade-in.
- **Continuous Antigravity Voice Mode (`Alt+Shift+Space`)**
  - Hands-free conversational loop: stays active across turns until you click **Stop Voice**.
  - Local `faster-whisper` transcription with automatic `cublas64_12.dll` → CPU `int8` fallback, real-time silence VAD (`1.3s` pause auto-send), `gemini-4-hydrogen-medium` responses, and spoken Windows `SpeechSynthesizer` TTS playback.
- **Circle-to-Ask (`Ctrl+Shift+Space`) & Hold-to-Dictate (`Ctrl+Alt+Space`)**
  - Screen-freeze lasso overlay to circle any region on screen and ask Kitodama (with multimodal vision + Hive Mind capture persistence).
  - Global push-to-talk dictation that types/pastes directly at your cursor.
- **8-Tab Control Centre + Loadout Settings**
  - **Controls:** Crisp monochrome vector tiles (live Wi-Fi SSID & signal, Bluetooth status, Speakers/Audio device, Do Not Disturb, Night Light, Dark/Light mode), Dell G15 thermal switcher (`Quiet`, `Balanced`, `Perf`, `G-Mode`), battery/AC readout, master volume slider, and live Windows GSMTC System Media bar (track title, artist · app, album/video thumbnail, Playing/Paused pill, and session controls).
  - **Today:** Split digital clock, live local weather (`wttr.in`), 7-day week strip + next scheduled routine, circular Pomodoro timer (`1m`–`20m`), and Hive Mind To-Do list.
  - **Stats:** Zero-PowerShell Win32 + `nvidia-smi` telemetry — CPU cores & %, GPU % / temperature / VRAM, RAM GB, Top 5 apps with proportional RAM bars, Disk `C:` progress bar, and live Network ↓/↑ KB/s + Uptime.
  - **Clipboard:** Real-time clipboard history with search, `All / Text / Links` filters, preview, and one-click save to Hive Mind.
  - **Shelf:** Drag-and-drop quick file shelf with category filters and instant open.
  - **Apps:** Fast app launcher with real Windows `.exe` / `.lnk` icons (`QFileIconProvider`), `STARRED`, `RECENT`, and `APPLICATIONS`.
  - **Wallpaper:** Browse Windows wallpapers or your `Pictures` folder and apply in one click (`SystemParametersInfoW`).
  - **Power:** Clean 4-tile `Lock`, `Sleep`, `Restart`, and `Shut down` panel with confirmation prompts.
  - **Loadout & Settings (`✎`):** Shows your Kitodama loadout (`Soul`, `Model: gemini-4-hydrogen-medium`, `Personality`, `Whisper STT`), Antigravity CLI login/quota status, and **Re-center Top**.

---

## Architecture

```text
┌─────────────────────────────────────────────────────────────────────────┐
│                          Kitodama Desktop UI                            │
│  PySide6 Dynamic Island (#000000) · 8 Tabs · Circle Overlay · Tray      │
├───────────────────┬─────────────────────────┬───────────────────────────┤
│   Local Audio     │  Isolated Antigravity   │   Shared MCP Hive Mind    │
│ faster-whisper    │  agy acp --stdio        │  SQLite + FTS5 + Markdown │
│ (CPU int8 / VAD)  │  gemini-4-hydrogen-med  │  Memories, Todos, Cron    │
│ + SpeechSynth TTS │  No API key required    │  PC Actions (Win32/PS)    │
└───────────────────┴─────────────────────────┴───────────────────────────┘
```

- **Local HTTP Trigger API (`http://127.0.0.1:4790`):**
  - `GET /health` → `{"status": "ok", "service": "kitodama"}`
  - `POST /trigger` → Trigger `circle`, `dictate`, or `command` from external tools (e.g. DroidDeck).
- **Shared Hive Mind (`~/.gemini/antigravity/hivemind/`):**
  - Persistent SQLite database (`hivemind.db`) with FTS5 full-text search, Markdown mirrors under `notes/` and `captures/`, and settings in `kitodama_settings.json`.

---

## Requirements

- **OS:** Windows 11 / Windows 10
- **Python:** 3.12 (`uv` recommended)
- **Antigravity CLI:** `agy.exe` installed and signed in (`agy usage`)

---

## Quick Start

```powershell
# 1. Clone and enter the repository
git clone https://github.com/abhinav29102005/kitodama.git
cd kitodama

# 2. Create virtual environment & install dependencies
uv sync --extra dev

# 3. Verify Antigravity CLI sign-in
agy usage

# 4. Launch Kitodama
uv run kitodama
```

### Keyboard Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `Alt + Shift + Space` | Toggle **Kitodama Voice Mode** (stays active until stopped) |
| `Ctrl + Shift + Space` | Open **Circle-to-Ask** screen capture overlay |
| `Ctrl + Alt + Space` | **Hold-to-Dictate** at active cursor |
| `Scroll Down` on notch | Expand Control Centre |
| `Click` edge notch | Reveal / Expand Control Centre |

---

## Development & Verification

```powershell
uv run ruff format --check src tests
uv run ruff check src tests
uv run mypy src --strict
uv run pytest -v --tb=short
```

---

## Project Layout

```text
src/hitodama_agy/
├── app.py                 # Main Qt lifecycle, continuous Voice Mode & TTS
├── agy_server.py          # Isolated agy acp client (gemini-4-hydrogen-medium) & HTTP trigger API
├── hivemind.py            # SQLite + FTS5 + Markdown shared Hive Mind store
├── hotkeys.py             # Global Windows hotkeys (pynput)
├── mcp_server.py          # Shared MCP server (hitodama_hivemind)
├── pc_actions.py          # Safe app launching, web search, Dell G15 thermal modes
├── scheduler.py           # APScheduler recurring routines
├── stt.py                 # Local Whisper STT with CPU int8 fallback & silence VAD
└── ui/
    ├── island.py          # Movable pure-black Kitodama Dynamic Island & animations
    ├── overlay.py         # Circle-to-Ask screen-freeze overlay
    ├── theme.py           # Pure-black palette, monochrome vector icons & settings
    ├── tray.py            # System tray menu
    └── tabs/
        ├── controls_tab.py             # Quick tiles, volume, thermal & GSMTC media bar
        ├── device_media.py             # Live WinRT GSMTC media, thumbnails & device probe
        ├── today_tab.py                # Clock, weather, week calendar, Pomodoro & todos
        ├── stats_tab.py                # Win32 CPU/RAM/Network/Disk & nvidia-smi GPU
        ├── clipboard_shelf_tabs.py     # Clipboard history & drag-drop Shelf
        ├── apps_wallpaper_power_tabs.py# Apps (real icons), Wallpaper & Power
        └── settings_tab.py             # Loadout & Antigravity CLI login/quota card
```
