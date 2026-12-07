"""Real Windows device telemetry (Wi-Fi, Bluetooth, Audio, Battery, Theme) & GSMTC media info."""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wt
import subprocess
import tempfile
import winreg
from dataclasses import dataclass
from pathlib import Path

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class _SystemPowerStatus(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", wt.BYTE),
        ("BatteryFlag", wt.BYTE),
        ("BatteryLifePercent", wt.BYTE),
        ("SystemStatusFlag", wt.BYTE),
        ("BatteryLifeTime", wt.DWORD),
        ("BatteryFullLifeTime", wt.DWORD),
    ]


@dataclass
class DeviceMediaSnapshot:
    """Live snapshot of Windows media session and device states."""

    media_title: str = "Nothing Playing"
    media_artist: str = "No active media session"
    media_app: str = ""
    media_playing: bool = False
    media_thumb_path: str = ""
    wifi_ssid: str = "Disconnected"
    wifi_signal: str = ""
    wifi_connected: bool = False
    bt_on: bool = True
    bt_label: str = "On"
    audio_name: str = "Speakers"
    dark_mode: bool = True
    battery_pct: int | None = None
    battery_plugged: bool = False


def read_dark_mode() -> bool:
    """Return True if Windows AppsUseLightTheme is 0 (dark mode)."""
    try:
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(val) == 0
    except Exception:
        return True


def set_dark_mode(dark: bool) -> None:
    """Set Windows AppsUseLightTheme directly via winreg (zero subprocesses)."""
    try:
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "AppsUseLightTheme", 0, winreg.REG_DWORD, 0 if dark else 1)
    except Exception:
        pass


def _read_battery() -> tuple[int | None, bool]:
    try:
        st = _SystemPowerStatus()
        ok = ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st))
        if not ok or int(st.BatteryFlag) == 128 or int(st.BatteryLifePercent) > 100:
            return None, True
        return int(st.BatteryLifePercent), int(st.ACLineStatus) == 1
    except Exception:
        return None, False


# NOTE: PowerShell requires [Namespace.Type, Assembly, ContentType=WindowsRuntime] on ONE line.
_PS_PROBE = (
    "$ErrorActionPreference = 'SilentlyContinue'\n"
    "Add-Type -AssemblyName System.Runtime.WindowsRuntime\n"
    "$tMgr = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,"
    "Windows.Media.Control,ContentType=WindowsRuntime]\n"
    "$tProp = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties,"
    "Windows.Media.Control,ContentType=WindowsRuntime]\n"
    "$tStream = [Windows.Storage.Streams.IRandomAccessStreamWithContentType,"
    "Windows.Storage.Streams,ContentType=WindowsRuntime]\n"
    "$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { "
    "$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethod })[0]\n"
    "try {\n"
    "  $op = $tMgr::RequestAsync()\n"
    "  $mgr = $asTask.MakeGenericMethod($tMgr).Invoke($null, @($op)).GetAwaiter().GetResult()\n"
    "  $all = @($mgr.GetSessions())\n"
    "  $cur = $mgr.GetCurrentSession()\n"
    "  $picked = $null; $pickedProps = $null; $pickedStatus = ''\n"
    "  foreach ($cand in @($cur) + $all) {\n"
    "    if ($null -eq $cand) { continue }\n"
    "    $pOp = $cand.TryGetMediaPropertiesAsync()\n"
    "    $p = $asTask.MakeGenericMethod($tProp).Invoke($null, @($pOp)).GetAwaiter().GetResult()\n"
    "    if ([string]::IsNullOrWhiteSpace($p.Title)) { continue }\n"
    "    $st = '' + $cand.GetPlaybackInfo().PlaybackStatus\n"
    "    if ($null -eq $picked -or $st -eq 'Playing') {\n"
    "      $picked = $cand; $pickedProps = $p; $pickedStatus = $st\n"
    "      if ($st -eq 'Playing') { break }\n"
    "    }\n"
    "  }\n"
    "  if ($picked -and $pickedProps) {\n"
    "    $app = ($picked.SourceAppUserModelId -split '!')[0] -replace '\\.exe$',''\n"
    "    Write-Output ('MEDIA:' + $pickedProps.Title + '|' + $pickedProps.Artist + "
    "'|' + $pickedStatus + '|' + $app)\n"
    "    if ($pickedProps.Thumbnail) {\n"
    "      $thumbOut = '__THUMB_PATH__'\n"
    "      $sOp = $pickedProps.Thumbnail.OpenReadAsync()\n"
    "      $rs = $asTask.MakeGenericMethod($tStream).Invoke("
    "$null, @($sOp)).GetAwaiter().GetResult()\n"
    "      $ns = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($rs)\n"
    "      $fs = [System.IO.File]::Create($thumbOut)\n"
    "      $ns.CopyTo($fs); $fs.Close(); $ns.Close()\n"
    "      Write-Output ('THUMB:' + $thumbOut)\n"
    "    }\n"
    "  }\n"
    "} catch {}\n"
    "$wlan = netsh wlan show interfaces\n"
    "$ssid = ($wlan | Select-String '^\\s*SSID\\s*:\\s*(.+)$' | "
    "ForEach-Object { $_.Matches[0].Groups[1].Value.Trim() } | Select-Object -First 1)\n"
    "$sig = ($wlan | Select-String '^\\s*Signal\\s*:\\s*(.+)$' | "
    "ForEach-Object { $_.Matches[0].Groups[1].Value.Trim() } | Select-Object -First 1)\n"
    "Write-Output ('WIFI:' + $ssid + '|' + $sig)\n"
    "$bt = @(Get-PnpDevice -Class Bluetooth -Status OK)\n"
    "Write-Output ('BT:' + $bt.Count)\n"
    "$aud = (Get-CimInstance Win32_SoundDevice | "
    "Where-Object { $_.Status -eq 'OK' } | Select-Object -First 1).Name\n"
    "Write-Output ('AUDIO:' + $aud)\n"
)


def control_media_session(action: str) -> None:
    """Control active Windows GSMTC media session ('play_pause', 'next', 'prev')."""
    method = {
        "play_pause": "TryTogglePlayPauseAsync",
        "next": "TrySkipNextAsync",
        "prev": "TrySkipPreviousAsync",
    }.get(action)
    if method is None:
        return
    ps = (
        "$ErrorActionPreference = 'SilentlyContinue'\n"
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime\n"
        "$tMgr = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,"
        "Windows.Media.Control,ContentType=WindowsRuntime]\n"
        "$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { "
        "$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethod })[0]\n"
        "$op = $tMgr::RequestAsync()\n"
        "$mgr = $asTask.MakeGenericMethod($tMgr).Invoke($null, @($op)).GetAwaiter().GetResult()\n"
        "$s = $mgr.GetCurrentSession()\n"
        "if (-not $s) { $s = @($mgr.GetSessions()) | Select-Object -First 1 }\n"
        f"if ($s) {{ $null = $s.{method}() }}\n"
    )
    encoded = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        capture_output=True,
        timeout=5,
        check=False,
        creationflags=_NO_WINDOW,
    )


def collect_device_media() -> DeviceMediaSnapshot:
    """Query live Windows GSMTC media session, Wi-Fi, Bluetooth, audio, battery, and theme."""
    snap = DeviceMediaSnapshot()
    snap.dark_mode = read_dark_mode()
    snap.battery_pct, snap.battery_plugged = _read_battery()

    thumb_path = str(Path(tempfile.gettempdir()) / "kitodama_media_thumb.png")
    script = _PS_PROBE.replace("__THUMB_PATH__", thumb_path.replace("'", "''"))
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
            creationflags=_NO_WINDOW,
        )
        for raw in res.stdout.splitlines():
            line = raw.strip()
            if line.startswith("MEDIA:") and "|" in line:
                parts = line[6:].split("|", 3)
                if len(parts) == 4:
                    title, artist, status, app = parts
                    if title.strip():
                        snap.media_title = title.strip()
                        snap.media_app = app.strip()
                        artist_str = artist.strip()
                        snap.media_artist = (
                            f"{artist_str} · {snap.media_app}"
                            if artist_str and snap.media_app
                            else (artist_str or snap.media_app or "Active Media")
                        )
                        snap.media_playing = status.strip().lower() == "playing"
            elif line.startswith("THUMB:"):
                candidate = line[6:].strip()
                if candidate and Path(candidate).exists():
                    snap.media_thumb_path = candidate
            elif line.startswith("WIFI:") and "|" in line:
                ssid, sig = line[5:].split("|", 1)
                if ssid.strip():
                    snap.wifi_connected = True
                    snap.wifi_ssid = ssid.strip()
                    snap.wifi_signal = sig.strip()
            elif line.startswith("BT:"):
                count = int(line[3:].strip() or "0")
                snap.bt_on = count > 0
                snap.bt_label = f"{count} active" if count > 0 else "Off"
            elif line.startswith("AUDIO:"):
                name = line[6:].strip()
                if name:
                    snap.audio_name = name[:22]
    except Exception:
        pass

    return snap
