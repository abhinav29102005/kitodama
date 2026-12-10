"""Safe Windows PC actions executed by Kitodama and the shared MCP server."""

from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

from pynput.keyboard import Controller, Key

BRAVE_EXE = Path(r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe")
GMODE_SCRIPT = Path.home() / "AppData" / "Roaming" / "DroidDeck" / "Scripts" / "gmode_toggle.ps1"

KNOWN_APPS: dict[str, tuple[str, list[str]]] = {
    "youtube": (str(BRAVE_EXE), ["--app=https://www.youtube.com"]),
    "brave": (str(BRAVE_EXE), []),
    "discord": (
        str(Path.home() / "AppData" / "Local" / "Discord" / "Update.exe"),
        ["--processStart", "Discord.exe"],
    ),
    "apple_music": (
        "explorer.exe",
        [r"shell:AppsFolder\AppleInc.AppleMusicWin_nzyj5cx40ttqa!App"],
    ),
    "antigravity": (
        str(Path.home() / "AppData" / "Local" / "Programs" / "Antigravity" / "Antigravity.exe"),
        [],
    ),
    "antigravity_ide": (
        str(
            Path.home()
            / "AppData"
            / "Local"
            / "Programs"
            / "Antigravity IDE"
            / "Antigravity IDE.exe"
        ),
        [],
    ),
    "vscode": (
        str(Path.home() / "AppData" / "Local" / "Programs" / "Microsoft VS Code" / "Code.exe"),
        [],
    ),
    "settings": ("explorer.exe", ["ms-settings:"]),
    "files": ("explorer.exe", []),
    "steam": ("explorer.exe", ["steam://open/main"]),
    "calculator": ("calc.exe", []),
    "edge": ("msedge.exe", []),
    "powershell": ("powershell.exe", []),
}

SEARCH_TEMPLATES: dict[str, str] = {
    "google": "https://www.google.com/search?q={q}",
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "amazon": "https://www.amazon.in/s?k={q}",
    "github": "https://github.com/search?q={q}",
}


def launch_app(app_name: str, arguments: str = "") -> str:
    """Launch a known Windows app by alias or explicit executable path."""
    key = app_name.strip().lower().replace(" ", "_")
    if key in KNOWN_APPS:
        exe, base_args = KNOWN_APPS[key]
        cmd = [exe, *base_args]
        if arguments.strip():
            cmd.append(arguments.strip())
    else:
        candidate = Path(app_name.strip())
        if not candidate.exists() or candidate.suffix.lower() not in {".exe", ".lnk"}:
            supported = ", ".join(sorted(KNOWN_APPS))
            raise ValueError(f"Unknown app '{app_name}'. Supported aliases: {supported}")
        cmd = [str(candidate)]
        if arguments.strip():
            cmd.append(arguments.strip())

    subprocess.Popen(cmd, close_fds=True)
    return f"Launched {app_name}"


def web_search_open(query: str, site: str = "google") -> str:
    """Open a web search query in Brave (or default browser)."""
    site_key = site.strip().lower()
    template = SEARCH_TEMPLATES.get(site_key, SEARCH_TEMPLATES["google"])
    url = template.format(q=urllib.parse.quote_plus(query.strip()))
    if BRAVE_EXE.exists():
        subprocess.Popen([str(BRAVE_EXE), url], close_fds=True)
    else:
        os.startfile(url)
    return f"Opened {site_key} search for '{query}'"


def set_thermal_mode(mode: str) -> str:
    """Switch Dell G15 5530 thermal mode & animated OSD via gmode_toggle.ps1."""
    normalized = mode.strip().lower()
    if normalized not in {"quiet", "balanced", "performance", "gmode"}:
        raise ValueError("Mode must be one of: quiet, balanced, performance, gmode")
    if not GMODE_SCRIPT.exists():
        raise FileNotFoundError(f"Thermal script not found: {GMODE_SCRIPT}")
    subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(GMODE_SCRIPT),
            "-Mode",
            normalized,
        ],
        close_fds=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return f"Triggered thermal mode: {normalized}"


def droiddeck_press(profile_id: str, button_label: str) -> str:
    """Trigger a button on the local DroidDeck server by profile ID and button label."""
    base = "http://127.0.0.1:4787"
    with urllib.request.urlopen(f"{base}/api/pairing/local-key", timeout=3) as resp:
        api_key = str(json.loads(resp.read().decode("utf-8"))["key"])

    req = urllib.request.Request(f"{base}/api/StreamDeck/profiles")
    req.add_header("X-Api-Key", api_key)
    with urllib.request.urlopen(req, timeout=3) as resp:
        profiles = json.loads(resp.read().decode("utf-8"))

    target_btn_id: str | None = None
    for prof in profiles:
        if prof.get("id") == profile_id:
            for btn in prof.get("buttons", []):
                if str(btn.get("label", "")).strip().lower() == button_label.strip().lower():
                    target_btn_id = str(btn["id"])
                    break

    if target_btn_id is None:
        raise ValueError(f"Button '{button_label}' not found in profile '{profile_id}'")

    payload = json.dumps(
        {"profileId": profile_id, "buttonId": target_btn_id, "gesture": "tap"}
    ).encode("utf-8")
    press_req = urllib.request.Request(f"{base}/api/StreamDeck/press", data=payload, method="POST")
    press_req.add_header("X-Api-Key", api_key)
    press_req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(press_req, timeout=10) as resp:
        return f"DroidDeck pressed '{button_label}' (HTTP {resp.status})"


def type_at_cursor(text: str) -> str:
    """Copy text to the Windows clipboard and paste it into the active window."""
    cleaned = text.strip()
    if not cleaned:
        return "Empty text; nothing pasted"
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", "Set-Clipboard -Value $input"],
        input=cleaned,
        text=True,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    time.sleep(0.08)
    kb = Controller()
    with kb.pressed(Key.ctrl):
        kb.press("v")
        kb.release("v")
    return f"Pasted {len(cleaned)} characters at cursor"


def set_cool_pc_mode(enabled: bool) -> str:
    """Cool the laptop via max-cooling Dell G15 fans (G-Mode) and CPU boost cap (75%/100%)."""
    max_pct = "75" if enabled else "100"
    no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    cmds = [
        [
            "powercfg",
            "/setacvalueindex",
            "SCHEME_CURRENT",
            "SUB_PROCESSOR",
            "PROCTHROTTLEMAX",
            max_pct,
        ],
        [
            "powercfg",
            "/setdcvalueindex",
            "SCHEME_CURRENT",
            "SUB_PROCESSOR",
            "PROCTHROTTLEMAX",
            max_pct,
        ],
        ["powercfg", "/setactive", "SCHEME_CURRENT"],
    ]
    for cmd in cmds:
        subprocess.run(cmd, capture_output=True, timeout=5, check=False, creationflags=no_win)

    if GMODE_SCRIPT.exists():
        set_thermal_mode("gmode" if enabled else "balanced")

    return (
        "Cool PC engaged: max cooling fans + 75% CPU cap"
        if enabled
        else "Cool PC disengaged: restored balanced fans + 100% CPU"
    )
